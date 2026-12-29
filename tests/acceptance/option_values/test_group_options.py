"""An option of a composite group counts on whichever column of the group it stands."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import source_facts_of
from decoy_engine.execution import run_pipeline, run_pipeline_isolated
from decoy_engine.plan import PlanCompileError, compile_plan, run_config_only_checks
from decoy_engine.plan._seed_envelope import _seeded_entries
from decoy_engine.plan.checks._relationship_child_rules import check_relationship_child_rules
from decoy_engine.profile import profile_source
from decoy_engine.validation.post._checks._composite_coherence import _audit
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.option_values.test_provider_runs import CITY, NAME, SOURCE, _job, _ran

PERSON = pa.table({n: ["a", "b"] for n in ("first_name", "last_name", "email")})
PARENT = pa.table({"id": ["1", "2"]})
RELATED = PERSON.append_column("id", PARENT.column("id"))
A, B = {"domain_pool": ["a.test"]}, {"domain_pool": ["b.test"]}
FORMAT = {"email_format": "{last}@{domain}"}
DEFAULT = {"email_format": "{first}.{last}@{domain}"}
LAST = {"column": "c", "provider": "person_last_name"}


def _config(folder: Path, provider: str, source: pa.Table, *options: Any) -> dict[str, Any]:
    """One group over the first columns of `source`, with these options on its columns."""
    names = source.column_names[: len(options)]
    columns = [
        {
            "name": name,
            "strategy": "faker",
            "provider": provider,
            "coherent_with": [other for other in names if other != name],
            **({} if written is None else {"provider_config": written}),
        }
        for name, written in zip(names, options, strict=True)
    ]
    return _job(folder, columns, source)


def _person(folder: Path, *options: Any) -> dict[str, Any]:
    return _config(folder, "composite_name_email", PERSON, *options)


def _custom(folder: Path, *bundles: Any) -> dict[str, Any]:
    options = [None if bundle is None else {"bundle": bundle} for bundle in bundles]
    return _config(folder, "composite_custom", SOURCE, *options)


def _run(config: dict[str, Any], source: pa.Table) -> pa.Table:
    return run_pipeline(
        config,
        {"t": source},
        engine_version="0.0.0-test",
        key_provider=THROWAWAY_KEY_PROVIDER,
    ).outputs["t"]


def _plan(config: dict[str, Any]) -> Any:
    profile = profile_source(config, seed=7)
    return compile_plan(
        config, profile, decoy_engine_version="0.0.0-test", sources=source_facts_of({"t": PERSON})
    )


@pytest.mark.parametrize(
    "options",
    [
        (A, None, None),
        (None, None, A),
        (None, A, None),
        (A, A, A),
        (A, None, A),
        (A, {"domain_pool": None}, None),
        ({"domain_pool": None}, None, A),
        (A, None, DEFAULT),
        (A, None, {"domain_pool": ("a.test",)}),
    ],
    ids=[
        "first",
        "last",
        "middle",
        "all",
        "two",
        "null later",
        "null first",
        "default later",
        "a tuple",
    ],
)
def test_an_option_gives_the_same_cells_on_whichever_column_it_stands(
    tmp_path: Path, options: tuple[Any, ...]
) -> None:
    cells = _run(_person(tmp_path, *options), PERSON)
    assert all(cell.endswith("@a.test") for cell in cells.column("email").to_pylist())
    assert cells.equals(_run(_person(tmp_path, A, None, None), PERSON))


def test_two_columns_may_write_two_options(tmp_path: Path) -> None:
    split = _run(_person(tmp_path, None, FORMAT, A), PERSON)
    assert split.equals(_run(_person(tmp_path, {**FORMAT, **A}, None, None), PERSON))
    assert all("." not in cell.split("@")[0] for cell in split.column("email").to_pylist())


@pytest.mark.parametrize(
    "bundles",
    [
        ([NAME, CITY], None),
        (None, [NAME, CITY]),
        ([NAME, CITY], [NAME, CITY]),
        ([NAME, CITY], [{**CITY, "config": {}}, NAME]),
    ],
    ids=["first", "last", "both", "another order"],
)
def test_a_bundle_counts_on_either_column(tmp_path: Path, bundles: tuple[Any, ...]) -> None:
    cells = _run(_custom(tmp_path, *bundles), SOURCE)
    assert cells.equals(_run(_custom(tmp_path, [NAME, CITY], None), SOURCE))
    assert not cells.column("c").equals(SOURCE.column("c"))


@pytest.mark.parametrize(
    ("config", "path", "first"),
    [
        (lambda f: _person(f, A, None, B), "email", "first_name"),
        (lambda f: _person(f, None, A, B), "email", "last_name"),
        (lambda f: _person(f, DEFAULT, FORMAT, None), "last_name", "first_name"),
        (lambda f: _custom(f, [NAME, CITY], [LAST, CITY]), "d", "c"),
        (
            lambda f: _custom(f, [NAME, CITY], [NAME, {**CITY, "config": {"locale": "de_DE"}}]),
            "d",
            "c",
        ),
    ],
    ids=["values", "later values", "default and value", "bundles", "item options"],
)
def test_two_values_for_one_option_are_refused_with_both_columns(
    tmp_path: Path, config: Any, path: str, first: str
) -> None:
    job = config(tmp_path)
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(job)
    assert exc.value.code == "composite_wiring_inconsistent"
    assert exc.value.path == f"tables.t.columns.{path}.provider_config"
    assert exc.value.reference == first
    assert "Write the option on one column" in str(exc.value)
    assert ".test" not in str(exc.value)
    assert _ran(job) == "composite_wiring_inconsistent"


def test_the_plan_holds_the_option_and_changes_with_it(tmp_path: Path) -> None:
    first, last, none = (
        _plan(_person(tmp_path, *options))
        for options in ((A, None, None), (None, None, A), (None, None, None))
    )

    def head(plan: Any) -> dict[str, Any]:
        return dict(dict(plan.seed_envelope.per_table)["t"].per_column[0][1].provider_config)

    assert head(first) == head(last) == A
    assert head(none) == {}
    assert first.seed_envelope != none.seed_envelope


def test_a_group_with_its_options_on_the_first_column_keeps_its_seeds(tmp_path: Path) -> None:
    seeds = dict(_plan(_person(tmp_path, A, None, None)).seed_envelope.per_table)["t"].per_column
    assert [dict(seed.provider_config) for _, seed in seeds] == [A, {}, {}]


def _related(folder: Path, *options: Any) -> dict[str, Any]:
    """The person job beside a parent table, so the sequential route takes it."""
    config = _config(folder, "composite_name_email", RELATED, *options)
    file = config["sources"]["t"]
    pq.write_table(PARENT, folder / "p.parquet")
    config["sources"]["p"] = {**file, "path": str(folder / "p.parquet")}
    config["targets"]["p"] = {**config["targets"]["t"], "path": str(folder / "p_out.parquet")}
    config["tables"].insert(
        0, {"name": "p", "columns": [{"name": "id", "strategy": "passthrough"}]}
    )
    config["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["id"]},
            "children": [{"table": "t", "columns": ["id"]}],
            "orphan_policy": "preserve",
            "namespace": "ids",
        }
    ]
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("mode", ["full_frame", "sequential"])
def test_each_route_reads_the_joined_options(tmp_path: Path, mode: str) -> None:
    last, first = (
        run_pipeline(
            _related(tmp_path, *options),
            {"t": RELATED, "p": PARENT},
            engine_version="0.0.0-test",
            key_provider=THROWAWAY_KEY_PROVIDER,
            execution_mode=mode,
        ).outputs["t"]
        for options in ((None, None, A), (A, None, None))
    )
    assert last.equals(first)
    assert all(cell.endswith("@a.test") for cell in last.column("email").to_pylist())


def test_an_isolated_run_reads_the_joined_options(tmp_path: Path) -> None:
    config = _person(tmp_path, None, None, A)
    config["global_settings"]["mask_secret_ref"] = f"file:{tmp_path / 'secret'}?encoding=hex"
    (tmp_path / "secret").write_text("ab" * 32)
    (tmp_path / "secret").chmod(0o600)
    found = run_pipeline_isolated(config, {"t": PERSON}, engine_version="0.0.0-test")
    assert found.outputs is not None, found.error
    assert all(c.endswith("@a.test") for c in found.outputs["t"].column("email").to_pylist())


def test_a_group_whose_first_column_is_a_foreign_key_runs_from_the_next_one() -> None:
    names = ("first_name", "last_name", "email")
    columns = [
        {"name": n, "provider": "composite_name_email", "coherent_with": [*{*names} - {n}]}
        for n in names
    ]
    columns[0]["provider_config"] = A
    entries = _seeded_entries({"columns": columns}, {"first_name"})
    assert [e["name"] for e in entries] == ["last_name", "email", "first_name"]
    assert [e.get("provider_config") for e in entries] == [A, None, A]


SHORT, THIRD_LETTER = {"domain_pool": ["x"]}, {"email_format": "{first}@{domain[2]}"}
LONG = {"domain_pool": ["abcdefghijklmnopqrstuvwxyz"]}
FAR_LETTER = {"email_format": "{first}@{domain[20]}"}


@pytest.mark.parametrize(
    ("options", "column"),
    [
        ((THIRD_LETTER, None, SHORT), "first_name"),
        ((SHORT, None, THIRD_LETTER), "email"),
        ((FAR_LETTER, None, LONG), None),
        ((FAR_LETTER, None, None), "first_name"),
    ],
    ids=["format first", "format last", "the group's domain has it", "no built-in domain has it"],
)
def test_a_value_is_judged_beside_the_options_of_its_group(
    tmp_path: Path, options: tuple[Any, ...], column: str | None
) -> None:
    config = _person(tmp_path, *options)
    if column is None:
        run_config_only_checks(config)
        assert _run(config, PERSON).num_rows == 2
        return
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(config)
    assert exc.value.path == f"tables.t.columns.{column}.provider_config.email_format"
    with pytest.raises(PlanCompileError) as in_a_run:
        _run(config, PERSON)
    assert in_a_run.value.code == exc.value.code == "strategy_option_value_invalid"


def _linked(folder: Path, parent: tuple[Any, ...], child: tuple[Any, ...]) -> dict[str, Any]:
    """Two person groups. The email of `t` is the foreign key of the email of `p`."""
    config, other = (_person(folder, *options) for options in (child, parent))
    for part in ("sources", "targets"):
        config[part]["p"] = {**other[part]["t"], "path": str(folder / f"p_{part}.parquet")}
    config["tables"].insert(0, {**other["tables"][0], "name": "p"})
    config["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["email"]},
            "children": [{"table": "t", "columns": ["email"]}],
            "orphan_policy": "preserve",
        }
    ]
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize(
    ("parent", "child", "agree"),
    [
        ((A, None, None), (A, None, None), True),
        ((A, None, None), (None, None, A), True),
        ((None, None, A), (A, None, None), True),
        ((A, None, None), ({"domain_pool": ("a.test",)}, None, None), True),
        ((A, None, None), (B, None, None), False),
        ((A, None, None), (None, None, None), False),
    ],
    ids=["equal", "child on email", "parent on email", "a tuple", "two values", "parent only"],
)
def test_a_foreign_key_compares_the_rules_of_the_two_groups(
    tmp_path: Path, parent: Any, child: Any, agree: bool
) -> None:
    config = _linked(tmp_path, parent, child)
    if agree:
        check_relationship_child_rules(config)
        return
    with pytest.raises(PlanCompileError) as exc:
        check_relationship_child_rules(config)
    assert exc.value.code == "relationship_child_rule_differs"


WHOLE = PERSON.append_column("dob", pa.array(["1990-01-01", "1980-01-01"]))


@pytest.mark.parametrize(
    ("provider", "source"), [("composite_name_email", PERSON), ("composite_person", WHOLE)]
)
@pytest.mark.parametrize(
    "later",
    [
        FORMAT,
        {"email_format": "{first[0]}{last}@{domain}"},
        {**A, **THIRD_LETTER},
        {"email_format": ""},
    ],
    ids=["last name", "first letter", "a letter of the domain", "an empty text"],
)
def test_the_check_after_masking_knows_the_format_of_the_group(
    tmp_path: Path, provider: str, source: pa.Table, later: dict[str, Any]
) -> None:
    options: list[Any] = [None] * source.num_columns
    options[source.column_names.index("email")] = later
    config = _config(tmp_path, provider, source, *options)
    result = run_pipeline(
        config,
        {"t": source},
        engine_version="0.0.0-test",
        key_provider=THROWAWAY_KEY_PROVIDER,
        post_validation=True,
    )
    report = result.quality_metrics["quality_summary"]["composite_coherence"][f"t:{provider}"]
    assert (report["total_rows"], report["incoherent_rows"]) == (2, 0)


def test_the_check_after_masking_still_finds_an_address_of_another_person() -> None:
    table = pa.table({"first_name": ["Al"], "last_name": ["Le"], "email": ["le@a.test"]})
    report = _audit("composite_name_email", table, options=FORMAT)
    assert report is not None and report.incoherent_rows == 0
    foreign = table.set_column(2, "email", pa.array(["le@another.test"]))
    report = _audit("composite_name_email", foreign, options=FORMAT)
    assert report is not None and report.incoherent_rows == 0  # the domain is no part of it
    other = table.set_column(1, "last_name", pa.array(["Ray"]))
    report = _audit("composite_name_email", other, options=FORMAT)
    assert report is not None and report.incoherent_rows == 1
