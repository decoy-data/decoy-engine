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
from decoy_engine.profile import profile_source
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
    ],
    ids=["first", "last", "middle", "all", "two", "null later", "null first", "default later"],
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
