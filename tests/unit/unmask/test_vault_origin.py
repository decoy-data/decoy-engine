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
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan._checks_correctness import check_vault_columns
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
        assert cells(a.masked["t"], "v") == cells(b.masked["t"], "v")
    if not case.is_full_hash:
        _refused(lambda: unmask(b, a.vault))
        return
    result = unmask(b, a.vault)
    own = cells(b.source["t"], "v")
    masked = cells(b.masked["t"], "v")
    for got, source, was in zip(cells(result.outputs["t"], "v"), own, masked, strict=True):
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
    for source, was in zip(cells(run.source["t"], "v"), cells(run.masked["t"], "v"), strict=True):
        if was is None:
            want.append(None)
            continue
        sources = found.get(("ns", was), set())
        if len(sources) == 1:
            assert sources == {source}
            want.append(source)
            restored += 1
        else:
            want.append(was)
            left += 1
    assert cells(result.outputs["t"], "v") == want
    report = _report(result, "v")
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
    assert pickle.loads(pickle.dumps(error)).columns == error.columns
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


def _keyed(folder: Path, parent: dict[str, Any], policy: str, child: dict[str, Any]) -> Run:
    relationships = [
        {
            "parent": {"table": "p", "columns": ["v"]},
            "children": [{"table": "c", "columns": ["v"]}],
            "orphan_policy": policy,
        }
    ]
    orphan = [] if policy == "fail" else ["zoe"]
    return mask(
        folder,
        {
            "p": ({"v": ["heidi", "ivan"]}, [parent]),
            "c": ({"v": ["ivan", "heidi", *orphan]}, [child]),
        },
        relationships=relationships,
    )


@pytest.mark.parametrize("policy", ["fail", "preserve", "remap"])
def test_a_child_of_a_hash_key_comes_back(tmp_path: Path, policy: str) -> None:
    # The child declares another strategy, which never runs: its values are its parent's.
    parent = {**CASES["hash"].column, "namespace": "p"}
    child = {**CASES["redact"].column, "namespace": "c"}
    run = _keyed(tmp_path, parent, policy, child)
    result = unmask(run)
    for table in ("p", "c"):
        assert cells(result.outputs[table], "v") == cells(run.source[table], "v")
        assert _report(result, "v", table).status == NOT_VERIFIED


@pytest.mark.parametrize("policy", ["fail", "preserve", "remap"])
def test_a_child_of_a_faker_key_is_refused(tmp_path: Path, policy: str) -> None:
    parent = {**CASES["faker"].column, "vault": False, "namespace": "p"}
    child = {**CASES["hash"].column, "namespace": "c"}
    run = _keyed(tmp_path, parent, policy, child)
    assert _refused(lambda: unmask(run)).columns == (("c", "v"),)


def test_a_remapped_orphan_takes_the_rule_of_the_key_above_it(tmp_path: Path) -> None:
    """A middle key holds its parent's hash, but orphans below it are made by its own `redact`."""
    top = {**CASES["hash"].column, "namespace": "top"}
    mid = {**CASES["redact"].column, "vault": False, "namespace": "mid"}
    low = {**CASES["hash"].column, "namespace": "low"}
    run = mask(
        tmp_path,
        {
            "a": ({"v": ["heidi"]}, [top]),
            "b": ({"v": ["heidi"]}, [mid]),
            "c": ({"v": ["heidi", "zoe"]}, [low]),
        },
        relationships=[
            {
                "parent": {"table": "a", "columns": ["v"]},
                "children": [{"table": "b", "columns": ["v"]}],
                "orphan_policy": "fail",
            },
            {
                "parent": {"table": "b", "columns": ["v"]},
                "children": [{"table": "c", "columns": ["v"]}],
                "orphan_policy": "remap",
            },
        ],
    )
    assert _refused(lambda: unmask(run)).columns == (("c", "v"),)


def test_a_when_gate_on_a_hash_column_needs_no_statement(tmp_path: Path) -> None:
    gated = {**CASES["hash"].column, "when": "keep == 'n'"}
    columns = [gated, {"name": "keep", "strategy": "passthrough"}]
    run = mask(tmp_path, {"t": ({"v": ["heidi", "ivan"], "keep": ["n", "y"]}, columns)})
    assert cells(unmask(run).outputs["t"], "v") == ["heidi", "ivan"]


@pytest.mark.parametrize("data", [[None, None], []], ids=["all_null", "no_rows"])
def test_a_column_that_holds_no_value_is_not_refused(tmp_path: Path, data: list[None]) -> None:
    run = mask_case(tmp_path, CASES["redact"], {"v": ["heidi"]})
    run.masked["t"] = pa.table({"v": pa.array(data, type=pa.string())})
    report = _report(unmask(run), "v")
    assert (report.status, report.restored, report.left_masked) == (NOT_VERIFIED, 0, 0)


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
