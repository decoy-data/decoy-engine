"""Unmask returns the source value or leaves the masked one and says so, on every mask route."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import unmask_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.vault import VaultWriter
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import build_config
from tests.unit.unmask._cases import (
    CASES,
    MIXED,
    ONE_WAY,
    REVERSED,
    UNTOUCHED,
    A,
    B,
    C,
    Case,
    D,
    edge,
    fpe,
    other,
)
from tests.unit.unmask._run import masked_and_unmasked, texts

CELLS = [(name, route) for name, case in CASES.items() for route in case.routes]


@pytest.mark.parametrize(("name", "route"), CELLS)
def test_every_column_is_the_source_or_is_reported(name: str, route: str, tmp_path: Path) -> None:
    case = CASES[name]
    _, masked, result = masked_and_unmasked(tmp_path, case, route)
    reports = {f"{r.table}.{r.column}": r for r in result.columns}
    for key, want in case.expected.items():
        table, column = key.split(".")
        status, cause = want if isinstance(want, tuple) else (want, "")
        assert (reports[key].status, reports[key].cause) == (status, cause), key
        got = texts(result.outputs[table], column)
        source = texts(case.tables[table][0], column)
        still_masked = texts(masked[table], column)
        assert still_masked != source, key
        assert got == (source if status == REVERSED else still_masked), key
    mixed = [key for key, want in case.expected.items() if want[0] == MIXED]
    assert len(result.warnings) == len(mixed)


def test_a_partly_null_composite_key_is_counted_and_the_rest_reversed(tmp_path: Path) -> None:
    case = Case(
        {
            "p": (pa.table({"a": [A, B], "b": [C, D]}), [fpe("a"), fpe("b")]),
            "c": (pa.table({"x": [A, None], "y": [C, D]}), [fpe("x"), fpe("y")]),
        },
        {},
        [edge("p", ["a", "b"], "c", ["x", "y"], "fail")],
    )
    for route in ("full_frame", "sequential"):
        folder = tmp_path / route
        folder.mkdir()
        _, _, result = masked_and_unmasked(folder, case, route)
        assert texts(result.outputs["c"], "x") == [A, None]
        assert texts(result.outputs["c"], "y") == [C, None]  # D was not kept by the mask run
        reports = {r.column: r for r in result.columns if r.table == "c"}
        for column in ("x", "y"):
            assert reports[column].status == REVERSED
            assert reports[column].detail.startswith("1 row(s) have a null key")
        assert len(result.warnings) == 2
        assert D not in " ".join(result.warnings)


@pytest.mark.parametrize(
    ("parent", "child", "status"),
    [
        ("passthrough", "fpe", "irreversible"),
        ("passthrough", "passthrough", "irreversible"),
        ("passthrough", "from_parent", "irreversible"),
        ("hash", "fpe", ONE_WAY),
    ],
)
def test_a_lost_composite_key_is_counted_whatever_the_column_rule(
    parent: str, child: str, status: str, tmp_path: Path
) -> None:
    """A key with one null part is nulls in every part, also when nothing else masks the key."""

    def rule(name: str, strategy: str) -> dict[str, Any]:
        if strategy == "fpe":
            return fpe(name)
        return other(name, strategy, namespace="ns")

    differs = child == "fpe"
    case = Case(
        {
            "p": (pa.table({"a": [A, B], "b": [C, D]}), [rule("a", parent), rule("b", parent)]),
            "c": (
                pa.table({"x": [A, None], "y": [C, D]}),
                [rule("x", child), rule("y", child)],
            ),
        },
        {},
        [edge("p", ["a", "b"], "c", ["x", "y"], "fail")],
        # A mask run refuses fpe under a parent key it does not match; a config can still say it.
        masked_as_from_parent=("x", "y") if differs else (),
    )
    _, masked, result = masked_and_unmasked(tmp_path, case, "full_frame")
    assert texts(masked["c"], "y")[1] is None
    reports = {r.column: r for r in result.columns if r.table == "c"}
    for column in ("x", "y"):
        assert reports[column].status == status
        assert reports[column].detail.startswith("1 row(s) have a null key")
    assert len(result.warnings) == 2
    assert all("1 row(s) have a null key" in line for line in result.warnings)
    assert D not in " ".join(result.warnings)


@pytest.mark.parametrize("held", [True, False], ids=["vault_hit", "vault_miss"])
def test_a_lost_composite_key_is_counted_beside_a_vault_outcome(held: bool, tmp_path: Path) -> None:
    """The vault branch settles a column without the rule, and the loss still has to show."""
    names = ("x", "y")
    columns = [other(n, "hash", namespace="ns", vault=True) for n in names]
    config: dict[str, Any] = {
        "global_settings": {"seed": 7},
        "tables": [{"name": "p", "columns": []}, {"name": "c", "columns": columns}],
        "relationships": [edge("p", ["a", "b"], "c", list(names), "fail")],
    }
    writer = VaultWriter(THROWAWAY_KEY_PROVIDER.mask_key())
    writer.add([("ns", "masked" if held else "other", "source")])
    writer.write(tmp_path / "v.bin")
    table = pa.table({"x": ["masked", None], "y": ["masked", None]})
    result = unmask_pipeline(
        config,
        {"c": table},
        vault_path=str(tmp_path / "v.bin"),
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    for report in (r for r in result.columns if r.table == "c"):
        assert report.status == ("vault_reversed" if held else "vault_miss")
        assert report.detail.startswith("1 row(s) have a null key")
    assert len(result.warnings) == 2


def test_an_unlisted_key_of_a_masked_parent_says_it_may_hold_the_masked_value(
    tmp_path: Path,
) -> None:
    """The out-of-core join writes the parent's masked value into the child key. A config that no
    longer lists the key cannot say whether the run did that."""
    case = Case(
        {
            "p": (pa.table({"id": [A, B]}), [other("id", "hash", namespace="ns")]),
            "c": (
                pa.table({"fk": [B, A], "x": [A, B]}),
                [other("fk", "hash", namespace="ns"), fpe("x")],
            ),
        },
        {},
        [edge("p", ["id"], "c", ["fk"], "fail")],
    )
    config, masked, _ = masked_and_unmasked(tmp_path, case, "out_of_core")
    assert texts(masked["c"], "fk") == list(reversed(texts(masked["p"], "id")))
    del config["tables"][1]["columns"][0]
    result = unmask_pipeline(config, masked, key_provider=THROWAWAY_KEY_PROVIDER)
    (report,) = [r for r in result.columns if r.column == "fk"]
    assert report.status == UNTOUCHED
    assert report.detail == (
        "not listed in the config; left as it is. It is a foreign key, so it may still hold its "
        "parent's masked value."
    )
    assert texts(result.outputs["c"], "fk") == texts(masked["c"], "fk")


@pytest.mark.parametrize(
    ("parent", "may_hold"),
    [("hash", True), ("fpe", True), ("passthrough", False), (None, False)],
)
def test_the_masked_value_note_follows_what_the_parent_key_holds(
    parent: str | None, may_hold: bool
) -> None:
    """A chain of unlisted keys carries the value down. A parent nothing masked has none."""
    entry = [] if parent is None else [other("id", parent, namespace="ns")]
    config = {
        "global_settings": {"seed": 7},
        "tables": [
            {"name": "p", "columns": entry},
            {"name": "c", "columns": []},
            {"name": "g", "columns": []},
        ],
        "relationships": [
            edge("p", ["id"], "c", ["fk"], "fail"),
            edge("c", ["fk"], "g", ["fk"], "fail"),
        ],
    }
    tables = {name: pa.table({"fk": [A]}) for name in ("c", "g")}
    result = unmask_pipeline(config, tables, key_provider=THROWAWAY_KEY_PROVIDER)
    for report in (r for r in result.columns if r.column == "fk"):
        assert report.status == UNTOUCHED
        assert ("parent's masked value" in report.detail) is may_hold, report


def test_a_column_whose_every_key_was_lost_is_irreversible(tmp_path: Path) -> None:
    case = Case(
        {
            "p": (pa.table({"a": [A, B], "b": [C, D]}), [fpe("a"), fpe("b")]),
            "c": (pa.table({"x": pa.array([None], pa.string()), "y": [C]}), [fpe("x"), fpe("y")]),
        },
        {},
        [edge("p", ["a", "b"], "c", ["x", "y"], "fail")],
    )
    _, _, result = masked_and_unmasked(tmp_path, case, "full_frame")
    for report in (r for r in result.columns if r.table == "c"):
        assert (report.status, report.cause) == (ONE_WAY, "")
        assert report.detail.startswith("1 row(s) have a null key")
    assert len(result.warnings) == 2


def test_a_vaulted_column_whose_every_key_was_lost_is_irreversible(tmp_path: Path) -> None:
    columns = [other(n, "hash", namespace="ns", vault=True) for n in ("x", "y")]
    config: dict[str, Any] = {
        "global_settings": {"seed": 7},
        "tables": [{"name": "p", "columns": []}, {"name": "c", "columns": columns}],
        "relationships": [edge("p", ["a", "b"], "c", ["x", "y"], "fail")],
    }
    writer = VaultWriter(THROWAWAY_KEY_PROVIDER.mask_key())
    writer.add([("ns", "masked", "source")])
    writer.write(tmp_path / "v.bin")
    empty = pa.array([None, None], pa.string())
    result = unmask_pipeline(
        config,
        {"c": pa.table({"x": empty, "y": empty})},
        vault_path=str(tmp_path / "v.bin"),
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    for report in (r for r in result.columns if r.table == "c"):
        assert report.status == ONE_WAY
        assert report.detail.startswith("2 row(s) have a null key")


def test_an_ordinary_null_below_a_composite_key_is_not_a_loss(tmp_path: Path) -> None:
    """Only the relationship that writes a column decides what its null means. The keys are not
    masked: a mask run refuses a masked composite key that a second relationship reads."""

    def kept(*names: str) -> list[dict[str, Any]]:
        return [other(name, "passthrough") for name in names]

    case = Case(
        {
            "p": (pa.table({"a": [A, B], "b": [C, D]}), kept("a", "b")),
            "c": (pa.table({"x": [A, B], "y": [C, D]}), kept("x", "y")),
            "g": (pa.table({"fk": [A, None]}), kept("fk")),
        },
        {},
        [
            edge("p", ["a", "b"], "c", ["x", "y"], "fail"),
            edge("c", ["x"], "g", ["fk"], "fail"),
        ],
    )
    _, _, result = masked_and_unmasked(tmp_path, case, "full_frame")
    assert texts(result.outputs["g"], "fk") == [A, None]
    (report,) = [r for r in result.columns if r.table == "g"]
    assert "null key" not in report.detail
    assert result.warnings == ()


def test_a_null_single_column_key_is_not_a_loss(tmp_path: Path) -> None:
    _, _, result = masked_and_unmasked(tmp_path, CASES["child_fail"], "full_frame")
    assert None in texts(result.outputs["c"], "fk")
    assert result.warnings == ()


def test_the_fail_hint_reverses_a_preserve_run_with_no_orphans(tmp_path: Path) -> None:
    case = Case(
        {
            "p": (pa.table({"id": [A, B]}), [fpe("id")]),
            "c": (pa.table({"fk": [B, A]}), [fpe("fk")]),
        },
        {},
        [edge("p", ["id"], "c", ["fk"], "preserve")],
    )
    config, masked, left = masked_and_unmasked(tmp_path, case, "full_frame")
    (report,) = [r for r in left.columns if r.column == "fk"]
    assert (report.status, "orphan_policy: fail" in report.detail) == (MIXED, True)
    config["relationships"][0]["orphan_policy"] = "fail"
    result = unmask_pipeline(config, masked, key_provider=THROWAWAY_KEY_PROVIDER)
    assert texts(result.outputs["c"], "fk") == [B, A]


def test_the_gate_hint_reverses_the_gated_rows(tmp_path: Path) -> None:
    config, masked, _ = masked_and_unmasked(tmp_path, CASES["when_short"], "full_frame")
    del config["tables"][0]["columns"][0]["when"]
    gated = masked["t"].filter(pa.array([True, False, True, False]))
    result = unmask_pipeline(config, {"t": gated}, key_provider=THROWAWAY_KEY_PROVIDER)
    assert texts(result.outputs["t"], "x") == [A, C]


@pytest.mark.parametrize("strategy", ["passthrough", "from_parent"])
def test_a_child_of_an_unmasked_parent_is_not_decrypted(tmp_path: Path, strategy: str) -> None:
    """An unmasked key stays as it is, also under a hand-written config whose child says fpe."""
    case = Case(
        {
            "p": (pa.table({"id": [A, B]}), [other("id", "passthrough")]),
            "c": (pa.table({"fk": [A, "7"]}), [other("fk", strategy)]),
        },
        {},
        [edge("p", ["id"], "c", ["fk"], "preserve")],
    )
    config, masked, _ = masked_and_unmasked(tmp_path, case, "full_frame")
    config["tables"][1]["columns"][0] = fpe("fk")
    result = unmask_pipeline(config, masked, key_provider=THROWAWAY_KEY_PROVIDER)
    (report,) = [r for r in result.columns if r.column == "fk"]
    assert report.status == UNTOUCHED
    assert texts(result.outputs["c"], "fk") == [A, "7"]


def test_a_child_of_a_generated_parent_is_not_decrypted(tmp_path: Path) -> None:
    child = pa.table({"fk": ["1000001", "1000002"], "x": [A, B]})
    config = build_config(tmp_path, {"c": (child, [other("fk", "from_parent"), fpe("x")])})
    config["tables"].append(
        {
            "name": "p",
            "row_count": 3,
            "generate_columns": [{"name": "id", "type": "sequence", "start": 1000001}],
        }
    )
    config["targets"]["p"] = {**config["targets"]["c"], "path": str(tmp_path / "p.parquet")}
    config["relationships"] = [edge("p", ["id"], "c", ["fk"], "preserve")]
    dump = PipelineConfig.model_validate(config).model_dump()
    masked = dict(
        run_pipeline(
            dump, sources={"c": child}, engine_version="u", key_provider=THROWAWAY_KEY_PROVIDER
        ).outputs
    )
    before = texts(masked["c"], "fk")
    as_run = unmask_pipeline(dump, masked, key_provider=THROWAWAY_KEY_PROVIDER)
    assert texts(as_run.outputs["c"], "x") == [A, B]
    dump["tables"][0]["columns"][0] = fpe("fk")
    result = unmask_pipeline(dump, masked, key_provider=THROWAWAY_KEY_PROVIDER)
    assert texts(result.outputs["c"], "fk") == before == ["1000001", "1000002"]
    assert texts(result.outputs["c"], "x") == [A, B]


def test_quarantined_rows_are_absent_and_the_rest_reverse(tmp_path: Path) -> None:
    source = pa.table({"x": [A, B, C], "d": ["2020-01-01", "not a date", "2021-01-01"]})
    shift = other(
        "d",
        "date_shift",
        namespace="d",
        provider_config={"date_format": "%Y-%m-%d", "min_days": 1, "max_days": 9},
    )
    for route in ("full_frame", "sequential"):
        config = build_config(tmp_path, {"t": (source, [fpe("x"), shift])})
        config["quarantine"] = {
            "enabled": True,
            "output_path": str(tmp_path / f"{route}.jsonl"),
            "triggers": ["format_error"],
        }
        dump = PipelineConfig.model_validate(config).model_dump()
        kwargs = {"execution_mode": "full_frame"} if route == "full_frame" else {}
        masked = dict(
            run_pipeline(
                dump,
                sources={"t": source},
                engine_version="u",
                key_provider=THROWAWAY_KEY_PROVIDER,
                **kwargs,
            ).outputs
        )
        result = unmask_pipeline(dump, masked, key_provider=THROWAWAY_KEY_PROVIDER)
        assert texts(result.outputs["t"], "x") == [A, C]


def test_a_column_a_joint_mask_group_also_writes_is_left(tmp_path: Path) -> None:
    source = pa.table(
        {
            "zip": ["78701", "02108"],
            "city": ["Austin", "Boston"],
            "state": ["TX", "MA"],
            "y": [A, B],
        }
    )
    group = {"columns": ["zip", "city", "state"], "reference": "us_zip5_city_state", "key_by": "y"}
    columns = [
        fpe("city", charset="ALPHANUM"),
        other("zip", "joint_mask", provider_config=group),
        other("state", "passthrough"),
        fpe("y"),
    ]
    _, masked, result = masked_and_unmasked(
        tmp_path, Case({"t": (source, columns)}, {}), "full_frame"
    )
    reports = {r.column: (r.status, r.cause) for r in result.columns}
    assert reports["city"] == (MIXED, "written_by_joint_mask")
    assert reports["zip"] == (ONE_WAY, "")
    assert reports["y"] == (REVERSED, "")
    assert texts(result.outputs["t"], "city") == texts(masked["t"], "city")
    assert texts(result.outputs["t"], "y") == [A, B]


def test_a_vaulted_child_reverses_from_its_parent_without_the_vault(tmp_path: Path) -> None:
    child = other("fk", "hash", namespace="ns", vault=True)
    case = Case(
        {
            "p": (pa.table({"id": [A, B]}), [fpe("id")]),
            "c": (pa.table({"fk": [B, A]}), [child]),
        },
        {},
        [edge("p", ["id"], "c", ["fk"], "fail")],
        masked_as_from_parent=("fk",),
    )
    config, masked, result = masked_and_unmasked(tmp_path, case, "full_frame")
    assert texts(result.outputs["c"], "fk") == [B, A]
    config["relationships"][0]["orphan_policy"] = "preserve"
    left = unmask_pipeline(config, masked, key_provider=THROWAWAY_KEY_PROVIDER)
    (report,) = [r for r in left.columns if r.column == "fk"]
    assert (report.status, report.cause) == (MIXED, "orphan_policy")
    assert "vault file" in report.detail
    assert len(left.warnings) == 1


def test_an_unlisted_key_follows_its_parent_only_as_a_composite_member() -> None:
    """A single-column key with no entry has no step in the run, so it keeps its source value. A
    member of a composite key is written with the rest of the key."""
    config: dict[str, Any] = {
        "global_settings": {"seed": 7},
        "tables": [
            {"name": "p", "columns": [fpe("a"), fpe("b")]},
            {"name": "c", "columns": [fpe("y")]},
        ],
    }
    tables = {"c": pa.table({"x": [A, B], "y": [C, D]})}

    def status_of_x(columns: list[str], keys: list[str]) -> str:
        config["relationships"] = [edge("p", columns, "c", keys, "fail")]
        result = unmask_pipeline(config, tables, key_provider=THROWAWAY_KEY_PROVIDER)
        return next(r.status for r in result.columns if r.column == "x")

    assert status_of_x(["a"], ["x"]) == UNTOUCHED
    assert status_of_x(["a", "b"], ["x", "y"]) == REVERSED
    # The config holds no rule for the column, so a one-way parent key claims nothing about it.
    config["tables"][0]["columns"][0] = other("a", "hash", namespace="ns")
    assert status_of_x(["a"], ["x"]) == UNTOUCHED
    assert status_of_x(["a", "b"], ["x", "y"]) == ONE_WAY


@pytest.mark.parametrize("strategy", ["hash", "fpe"])
def test_an_unlisted_self_reference_is_left_with_a_neutral_report(strategy: str) -> None:
    config = {
        "global_settings": {"seed": 7},
        "tables": [{"name": "e", "columns": [other("id", strategy, namespace="ns")]}],
        "relationships": [edge("e", ["id"], "e", ["manager"], "fail")],
    }
    table = pa.table({"id": [A, B], "manager": [None, A]})
    result = unmask_pipeline(config, {"e": table}, key_provider=THROWAWAY_KEY_PROVIDER)
    (report,) = [r for r in result.columns if r.column == "manager"]
    assert (report.status, report.detail) == (UNTOUCHED, "not listed in the config; left as it is")
    assert texts(result.outputs["e"], "manager") == [None, A]


def _long_chain(listed: bool) -> ValueOrigins:
    tables = [{"name": f"t{i}", "columns": [other("id", "from_parent")]} for i in range(1500)]
    tables[0]["columns"] = [fpe("id")]
    if not listed:
        tables[1:] = [{"name": f"t{i}", "columns": []} for i in range(1, 1500)]
    edges = {(f"t{i}", ("id",), f"t{i + 1}", ("id",)): "fail" for i in range(1499)}
    return ValueOrigins({"tables": tables}, edges, get_default_registry())


def test_a_long_chain_of_keys_is_settled() -> None:
    origin = _long_chain(listed=True).of("t1499", "id")
    assert origin.fpe is not None
    assert origin.fpe.column == "id"
    assert _long_chain(listed=False).of("t1499", "id").fpe is None


def test_a_key_that_leads_back_to_itself_is_not_reversed() -> None:
    config = {"tables": [{"name": t, "columns": [fpe("id")]} for t in ("a", "b")]}
    edges = {("a", ("id",), "b", ("id",)): "fail", ("b", ("id",), "a", ("id",)): "fail"}
    origins = ValueOrigins(config, edges, get_default_registry())
    assert [origins.of(t, "id").fpe for t in ("a", "b")] == [None, None]


@pytest.mark.parametrize(
    ("sources", "noted"),
    [
        (["7", "-12", "3.5", "1e+20"], True),
        (["2024-01-31", "2024-01-31 10:00:00"], True),
        (["7", "Anna"], False),
        (["12 Main St", "2024-01-31x"], False),
    ],
)
def test_a_column_restored_from_a_vault_says_that_it_is_text(
    sources: list[str], noted: bool, tmp_path: Path
) -> None:
    config: dict[str, Any] = {
        "global_settings": {"seed": 7},
        "tables": [{"name": "t", "columns": [other("x", "hash", namespace="ns", vault=True)]}],
    }
    writer = VaultWriter(THROWAWAY_KEY_PROVIDER.mask_key())
    writer.add([("ns", f"m{i}", source) for i, source in enumerate(sources)])
    writer.write(tmp_path / "v.bin")
    table = pa.table({"x": [f"m{i}" for i in range(len(sources))]})
    result = unmask_pipeline(
        config,
        {"t": table},
        vault_path=str(tmp_path / "v.bin"),
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    assert result.outputs["t"].column("x").to_pylist() == sources
    assert result.outputs["t"].column("x").type == pa.string()
    report = next(r for r in result.columns if r.column == "x")
    assert report.status == "vault_reversed"
    assert ("the restored values are text" in report.detail) is noted
