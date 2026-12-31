"""`unmask` brings vault values back when the caller knows the vault is the file's own.

Without that statement only a column that a full-length `hash` alone can have made comes back,
marked as not verified. Any other vaulted column that holds a value refuses the whole call.
"""

from __future__ import annotations

import pickle
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import unmask_pipeline
from decoy_engine._arrow_types import valid_cells
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan._checks_correctness import check_vault_columns
from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.vault import collect_vault_entries, vault_writer_for_config
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.unmask._vault_cases import (
    CASES,
    Run,
    cells,
    mask,
    mask_case,
    recorded,
    unmask,
)

UNPROVEN = "vault_origin_unproven"
NOT_VERIFIED = "vault_reversed_unverified"


def _accepts_vault(strategy: str) -> bool:
    entry = {"name": "v", "strategy": strategy, "namespace": "ns", "vault": True}
    try:
        check_vault_columns({"tables": [{"name": "t", "columns": [entry]}]})
    except PlanCompileError:
        return False
    return True


def test_every_strategy_that_takes_a_vault_has_a_case() -> None:
    assert {name for name in SCALAR_HANDLERS if _accepts_vault(name)} == set(CASES)


def _report(result: Any, column: str, table: str = "t") -> Any:
    return next(r for r in result.columns if (r.table, r.column) == (table, column))


def _refused(call: Any) -> ExecutionError:
    with pytest.raises(ExecutionError) as caught:
        call()
    assert caught.value.code == UNPROVEN
    return caught.value


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_vault_of_another_run_gives_no_original_of_that_run(tmp_path: Path, name: str) -> None:
    case = CASES[name]
    a = mask_case(tmp_path / "a", case, case.a)
    b = mask_case(tmp_path / "b", case, case.b)
    if name == "redact":
        assert cells(a.masked["t"], case.name) == cells(b.masked["t"], case.name)
    if not case.is_full_hash:
        _refused(lambda: unmask(b, a.vault))
        return
    result = unmask(b, a.vault)
    own = cells(b.source["t"], case.name)
    masked = cells(b.masked["t"], case.name)
    for got, source, was in zip(cells(result.outputs["t"], case.name), own, masked, strict=True):
        assert got in (source, was)


@pytest.mark.parametrize("vault_origin", ["proven", "stated"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_the_own_vault_gives_back_every_value_with_one_source(
    tmp_path: Path, name: str, vault_origin: str
) -> None:
    case = CASES[name]
    run = mask_case(tmp_path, case, case.a)
    result = unmask(run, vault_origin=vault_origin)
    found = recorded(run)
    restored = left = 0
    want: list[str | None] = []
    for source, was in zip(
        cells(run.source["t"], case.name), cells(run.masked["t"], case.name), strict=True
    ):
        if was is None:
            want.append(None)
            continue
        sources = found.get(("ns", was), set())
        if len(sources) == 1 and None not in sources:
            assert sources == {source}
            want.append(source)
            restored += 1
        else:
            want.append(was)
            left += 1
    assert cells(result.outputs["t"], case.name) == want
    report = _report(result, case.name)
    assert (report.restored, report.left_masked) == (restored, left)
    if restored or not left:
        word = "vault_reversed" if vault_origin == "proven" else NOT_VERIFIED
    else:
        word = "vault_miss"
    assert report.status == word


@pytest.mark.parametrize("vault_origin", [None, "stated", "proven"])
def test_a_full_hash_column_needs_no_statement(tmp_path: Path, vault_origin: str | None) -> None:
    run = mask_case(tmp_path, CASES["hash"], CASES["hash"].a)
    result = unmask(run, vault_origin=vault_origin)
    assert cells(result.outputs["t"], "v") == cells(run.source["t"], "v")
    report = _report(result, "v")
    assert report.status == ("vault_reversed" if vault_origin == "proven" else NOT_VERIFIED)
    assert (report.restored, report.left_masked) == (8, 0)


def test_a_cut_hash_needs_a_statement(tmp_path: Path) -> None:
    hashed = CASES["hash"]
    case = replace(hashed, column={**hashed.column, "provider_config": {"truncate": 8}})
    run = mask_case(tmp_path, case, case.a)
    _refused(lambda: unmask(run))


def test_the_refusal_names_the_columns_and_no_value(tmp_path: Path) -> None:
    redact = {"strategy": "redact", "vault": True}
    hashed = {"name": "h", "strategy": "hash", "namespace": "h", "vault": True}
    run = mask(
        tmp_path,
        {
            "t": (
                {"h": ["heidi-secret"], "r": ["ivan-secret"], "s": ["judy-secret"]},
                [
                    hashed,
                    {"name": "r", "namespace": "r", **redact},
                    {"name": "s", "namespace": "s", **redact},
                ],
            )
        },
    )
    error = _refused(lambda: unmask(run))
    assert error.columns == (("t", "r"), ("t", "s"))
    copy = pickle.loads(pickle.dumps(error))  # noqa: S301 - a round trip of this process's own error
    assert copy.columns == error.columns
    shown = f"{error} {error!r} {vars(error)}"
    masked = [value for column in ("h", "r", "s") for value in cells(run.masked["t"], column)]
    for value in ["heidi-secret", "ivan-secret", "judy-secret", *masked]:
        assert value not in shown


def test_a_refusal_in_a_later_table_stops_the_earlier_one(tmp_path: Path) -> None:
    run = mask(
        tmp_path,
        {
            "one": ({"v": ["heidi"]}, [{**CASES["hash"].column, "namespace": "one"}]),
            "two": ({"v": ["ivan"]}, [{**CASES["redact"].column, "namespace": "two"}]),
        },
    )
    assert _refused(lambda: unmask(run)).columns == (("two", "v"),)


def _with_fpe(folder: Path) -> Run:
    fpe = {
        "name": "card",
        "strategy": "fpe",
        "namespace": "card",
        "provider_config": {"charset": "digits"},
    }
    faker = {**CASES["faker"].column, "namespace": "who"}
    data = {"card": ["4111111111", "5500005555"], "v": ["heidi", "ivan"]}
    return mask(folder, {"t": (data, [fpe, faker])})


def test_a_refusal_stops_the_fpe_column_too(tmp_path: Path) -> None:
    run = _with_fpe(tmp_path)
    _refused(lambda: unmask(run))
    without = unmask_pipeline(run.config, run.masked, key_provider=THROWAWAY_KEY_PROVIDER)
    assert cells(without.outputs["t"], "card") == cells(run.source["t"], "card")
    assert _report(without, "v").status == "irreversible"
    assert _report(without, "v").restored is None
    assert _report(without, "card").restored is None


@pytest.mark.parametrize(
    "other",
    [
        {"strategy": "truncate", "provider_config": {"length": 3}},
        {"strategy": "hash", "provider_config": {"truncate": 8}},
    ],
    ids=["truncate", "cut_hash"],
)
def test_a_hash_column_that_shares_its_namespace(tmp_path: Path, other: dict[str, Any]) -> None:
    columns = [CASES["hash"].column, {"name": "w", "namespace": "ns", "vault": True, **other}]
    run = mask(tmp_path, {"t": ({"v": ["heidi"], "w": ["ivan-secret"]}, columns)})
    assert _refused(lambda: unmask(run)).columns == (("t", "v"), ("t", "w"))
    # The column that made the other entries need not be in the file.
    run.masked["t"] = run.masked["t"].select(["v"])
    assert _refused(lambda: unmask(run)).columns == (("t", "v"),)


def test_another_table_that_shares_the_namespace_counts(tmp_path: Path) -> None:
    run = mask(
        tmp_path,
        {
            "t": ({"v": ["heidi"]}, [CASES["hash"].column]),
            "u": ({"v": ["ivan"]}, [CASES["redact"].column]),
        },
    )
    del run.masked["u"]
    assert _refused(lambda: unmask(run)).columns == (("t", "v"),)


def _edge(parent: str, child: str, policy: str) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": ["v"]},
        "children": [{"table": child, "columns": ["v"]}],
        "orphan_policy": policy,
        "namespace": "ns",
    }


def _from_parent(**more: Any) -> dict[str, Any]:
    return {"name": "v", "strategy": "from_parent", "namespace": "ns", **more}


def _keyed(folder: Path, parent: dict[str, Any], policy: str) -> Run:
    """A parent key and a vaulted child key, which holds the parent's masked values."""
    orphan = [] if policy == "fail" else ["zoe"]
    return mask(
        folder,
        {
            "p": ({"v": ["heidi", "ivan"]}, [parent]),
            "c": ({"v": ["ivan", "heidi", *orphan]}, [_from_parent(vault=True)]),
        },
        relationships=[_edge("p", "c", policy)],
    )


def _declare(run: Run, table: str, **changes: Any) -> None:
    """What `unmask` reads of a column, when its config says more than the run needed."""
    next(t for t in run.config["tables"] if t["name"] == table)["columns"][0].update(changes)


@pytest.mark.parametrize("policy", ["preserve", "warn"])
def test_a_key_that_keeps_orphans_needs_a_statement(tmp_path: Path, policy: str) -> None:
    run = _keyed(tmp_path, CASES["hash"].column, policy)
    assert _refused(lambda: unmask(run)).columns == (("p", "v"), ("c", "v"))


@pytest.mark.parametrize("declared", ["from_parent", "redact"])
@pytest.mark.parametrize("policy", ["fail", "remap"])
def test_a_child_of_a_hash_key_comes_back(tmp_path: Path, policy: str, declared: str) -> None:
    # A child's own strategy never runs: its values are its parent's.
    run = _keyed(tmp_path, CASES["hash"].column, policy)
    _declare(run, "c", strategy=declared)
    result = unmask(run)
    for table in ("p", "c"):
        assert cells(result.outputs[table], "v") == cells(run.source[table], "v")
        assert _report(result, "v", table).status == NOT_VERIFIED


@pytest.mark.parametrize("declared", ["from_parent", "hash"])
@pytest.mark.parametrize("policy", ["fail", "preserve", "remap"])
def test_a_child_of_a_faker_key_is_refused(tmp_path: Path, policy: str, declared: str) -> None:
    run = _keyed(tmp_path, {**CASES["faker"].column, "vault": False}, policy)
    _declare(run, "c", strategy=declared)
    assert _refused(lambda: unmask(run)).columns == (("c", "v"),)


def test_a_remapped_orphan_takes_the_rule_of_the_key_above_it(tmp_path: Path) -> None:
    """The middle key holds its parent's hash, but an orphan below it is made by its own rule."""
    run = mask(
        tmp_path,
        {
            "a": ({"v": ["heidi"]}, [CASES["hash"].column]),
            "b": ({"v": ["heidi"]}, [{**CASES["hash"].column, "vault": False}]),
            "c": ({"v": ["heidi", "zoe"]}, [_from_parent(vault=True)]),
        },
        relationships=[_edge("a", "b", "fail"), _edge("b", "c", "remap")],
    )
    assert cells(unmask(run).outputs["c"], "v")[0] == "heidi"
    _declare(run, "b", strategy="redact")
    assert _refused(lambda: unmask(run)).columns == (("a", "v"), ("c", "v"))


def _gated(folder: Path, values: list[str]) -> Run:
    gated = {**CASES["hash"].column, "when": "keep == 'n'"}
    columns = [gated, {"name": "keep", "strategy": "passthrough"}]
    return mask(folder, {"t": ({"v": values, "keep": ["n", "y"]}, columns)})


def test_a_when_gate_on_a_hash_column_needs_a_statement(tmp_path: Path) -> None:
    run = _gated(tmp_path, ["heidi", "ivan"])
    assert _refused(lambda: unmask(run)).columns == (("t", "v"),)
    stated = unmask(run, vault_origin="stated")
    assert cells(stated.outputs["t"], "v") == ["heidi", "ivan"]


def test_a_raw_cell_that_holds_another_runs_token_is_not_looked_up(tmp_path: Path) -> None:
    a = _gated(tmp_path / "a", ["heidi", "ivan"])
    token = cells(a.masked["t"], "v")[0]
    b = _gated(tmp_path / "b", ["judy", token])
    assert cells(b.masked["t"], "v")[1] == token
    _refused(lambda: unmask(b, a.vault))


def test_a_child_of_a_passthrough_key_needs_a_statement(tmp_path: Path) -> None:
    run = _keyed(tmp_path, {"name": "v", "strategy": "passthrough", "namespace": "ns"}, "fail")
    _declare(run, "c", strategy="hash")
    assert _refused(lambda: unmask(run)).columns == (("c", "v"),)


@pytest.mark.parametrize("data", [[None, None], []], ids=["all_null", "no_rows"])
def test_a_column_that_holds_no_value_is_not_refused(tmp_path: Path, data: list[None]) -> None:
    run = mask_case(tmp_path, CASES["redact"], {"v": ["heidi"]})
    run.masked["t"] = pa.table({"v": pa.array(data, type=pa.string())})
    report = _report(unmask(run), "v")
    assert (report.status, report.restored, report.left_masked) == (NOT_VERIFIED, 0, 0)


@pytest.mark.parametrize(
    "column",
    [
        pa.DictionaryArray.from_arrays(pa.array([0, 0], pa.int8()), pa.array([None], pa.string())),
        pa.DictionaryArray.from_arrays(pa.array([None], pa.int8()), pa.array(["x"], pa.string())),
    ],
    ids=["null_value", "null_index"],
)
def test_an_encoded_column_of_nulls_holds_no_value(tmp_path: Path, column: pa.Array) -> None:
    run = mask_case(tmp_path, CASES["redact"], {"v": ["heidi"]})
    run.masked["t"] = pa.table({"v": column})
    report = _report(unmask(run), "v")
    assert (report.restored, report.left_masked) == (0, 0)


def test_a_date_outside_the_python_range_reaches_the_refusal(tmp_path: Path) -> None:
    run = mask_case(tmp_path, CASES["redact"], {"v": ["heidi"]})
    run.masked["t"] = pa.table({"v": pa.array([2**31 - 1], pa.date32())})
    _refused(lambda: unmask(run))


def _encoded(values: list[str | None]) -> pa.Array:
    """A dictionary array whose null cells are valid indices of a null entry."""
    entries = list(dict.fromkeys(values))
    return pa.DictionaryArray.from_arrays(
        pa.array([entries.index(v) for v in values], pa.int8()), pa.array(entries, pa.string())
    )


def test_a_composite_key_lost_in_an_encoded_column_is_counted(tmp_path: Path) -> None:
    names = ("x", "y")
    columns = [{"name": n, "strategy": "hash", "namespace": "ns", "vault": True} for n in names]
    edge = {
        "parent": {"table": "p", "columns": ["a", "b"]},
        "children": [{"table": "c", "columns": list(names)}],
        "orphan_policy": "fail",
        "namespace": "ns",
    }
    run = mask_case(tmp_path, CASES["hash"], {"v": ["heidi"]})
    config = {
        "global_settings": {"seed": 7},
        "tables": [{"name": "p", "columns": []}, {"name": "c", "columns": columns}],
        "relationships": [edge],
    }
    lost = Run(config, {}, {"c": pa.table({n: _encoded([None, None]) for n in names})}, run.vault)
    result = unmask(lost)
    for report in (r for r in result.columns if r.table == "c"):
        assert report.status == "irreversible"
        assert report.detail.startswith("2 row(s) have a null key")


def test_an_empty_text_is_a_value(tmp_path: Path) -> None:
    run = mask_case(tmp_path, CASES["redact"], {"v": ["heidi"]})
    run.masked["t"] = pa.table({"v": [""]})
    _refused(lambda: unmask(run))


def test_a_vault_that_knows_no_value_leaves_the_file_masked(tmp_path: Path) -> None:
    case = CASES["hash"]
    a = mask_case(tmp_path / "a", case, case.a)
    b = mask_case(tmp_path / "b", case, case.b)
    result = unmask(b, a.vault)
    report = _report(result, "v")
    assert (report.status, report.restored, report.left_masked) == ("vault_miss", 0, 8)
    assert result.outputs["t"] == b.masked["t"]


@pytest.mark.parametrize("value", ["", "same", "Proven", True, 1])
def test_vault_origin_takes_three_values(tmp_path: Path, value: Any) -> None:
    run = mask_case(tmp_path, CASES["redact"], {"v": ["heidi"]})
    with pytest.raises(ValueError, match="vault_origin"):
        unmask(run, vault_origin=value)


def _one_writer_over(folder: Path, runs: list[Run]) -> str:
    writer = vault_writer_for_config(runs[0].config, key_provider=THROWAWAY_KEY_PROVIDER)
    for run in runs:
        writer.add(collect_vault_entries(run.config, run.source, run.masked))
    path = str(folder / "both.bin")
    writer.write(path)
    return path


@pytest.mark.parametrize("vault_origin", ["stated", None])
def test_one_writer_over_two_jobs(tmp_path: Path, vault_origin: str | None) -> None:
    case = CASES["faker"]
    a = mask_case(tmp_path / "a", case, {"v": ["heidi", "ivan"]})
    b = mask_case(tmp_path / "b", case, {"v": ["judy", "niaj"]})
    path = _one_writer_over(tmp_path, [a, b])
    for run in (a, b):
        if vault_origin is None:
            _refused(lambda run=run: unmask(run, path))
        else:
            result = unmask(run, path, vault_origin=vault_origin)
            assert cells(result.outputs["t"], "v") == cells(run.source["t"], "v")


def test_a_conflict_between_two_jobs_stays_masked(tmp_path: Path) -> None:
    case = CASES["redact"]
    a = mask_case(tmp_path / "a", case, case.a)
    b = mask_case(tmp_path / "b", case, case.b)
    path = _one_writer_over(tmp_path, [a, b])
    result = unmask(a, path, vault_origin="stated")
    assert result.outputs["t"] == a.masked["t"]
    report = _report(result, "v")
    assert (report.status, report.restored, report.left_masked) == ("vault_miss", 0, 1)
    assert "dropped 1 ambiguous key" in report.detail
    assert "wrong vault" not in report.detail


def _hash_only(*columns: dict[str, Any]) -> bool:
    config = {"tables": [{"name": "t", "columns": list(columns)}]}
    return ValueOrigins.from_config(config, get_default_registry()).of("t", "v").hash_only


@pytest.mark.parametrize(
    ("options", "full"),
    [
        ({}, True),
        ({"truncate": 64}, True),
        ({"truncate": 100}, True),
        ({"truncate": 0}, True),
        ({"truncate": 63}, False),
        ({"truncate": True}, False),
    ],
)
def test_which_hash_is_full_length(options: dict[str, Any], full: bool) -> None:
    assert _hash_only({**CASES["hash"].column, "provider_config": options}) is full


@pytest.mark.parametrize(
    "other",
    [
        {"name": "w", "strategy": "joint_mask", "provider_config": {"columns": ["w", "v"]}},
        {
            "name": "w",
            "strategy": "faker",
            "provider": "composite_custom",
            "coherent_with": ["v"],
            "provider_config": {"bundle": [{"column": "w"}, {"column": "v"}]},
        },
    ],
    ids=["joint_mask", "composite"],
)
def test_a_column_that_another_rule_writes_is_not_hash_only(other: dict[str, Any]) -> None:
    assert not _hash_only(CASES["hash"].column, other)


@pytest.mark.parametrize(
    ("column", "held"),
    [
        (_encoded([None, "x", None]), 1),
        (pa.chunked_array([_encoded(["x"]), _encoded([None])]), 1),
        (pa.RunEndEncodedArray.from_arrays([2, 3], pa.array([None, "x"])), 1),
        (pa.chunked_array([], type=pa.string()), 0),
        (pa.array([None, None]), 0),
        (pa.array([2**31 - 1, None], pa.date32()), 1),
    ],
    ids=["dictionary", "chunked", "run_end", "no_chunks", "null_type", "far_date"],
)
def test_how_many_cells_hold_a_value(column: Any, held: int) -> None:
    assert valid_cells(column) == held
