"""The delivery choke point: one module runs jobs and reads output, and its checks can fail.

T2 (plan 7.3): a handler that writes row 2's source value into row 1's target is caught by Rule A
in `run_case` on its own, with no value-keying assertion involved. The same holds for one
composite member and one nested path, and for a nested rule that skips its second matched write.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.execution._strategies._composite import CompositeHandler
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.execution._strategies._formula import FormulaStrategyHandler
from decoy_engine.execution._strategies.nested._handler import NestedStrategyHandler
from tests.acceptance.mask_value_keyed._cases import CASES, Case, cleartext_forms
from tests.acceptance.mask_value_keyed._delivery import DeliveryError, refusal, run_case

PACKAGE = Path(__file__).parent
WRITER = "_delivery.py"


def test_only_the_delivery_module_runs_jobs_or_reads_output():
    offenders: list[str] = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name == WRITER:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = {getattr(node, "attr", None), getattr(node, "id", None)}
            names |= {a.name for a in getattr(node, "names", []) if hasattr(a, "name")}
            if "run_pipeline" in names or "outputs" in names:
                offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, offenders


def test_every_case_declares_its_domain_and_none_accepts_a_source_value():
    for case in CASES.values():
        assert callable(case.allowed), case.id
        for kind in case.types:
            if kind == "bool":
                continue  # "True" is a letters-only text form; Rule A, not the domain, rejects it
            keys, _ = case.keys(kind, 3)
            for key in keys:
                for target in case.targets:
                    assert not any(case.allowed(target, f) for f in cleartext_forms(key)), (
                        case.id,
                        kind,
                    )


def _leak_row_two_into_row_one(monkeypatch: pytest.MonkeyPatch, handler: Any, pick: Any) -> None:
    real = handler.run

    def run(self: Any, df: Any, subject: Any, *rest: Any) -> Any:
        column = pick(subject)
        before = df[column].copy()
        out, warnings = real(self, df, subject, *rest)
        out.iloc[0, out.columns.get_loc(column)] = before.iloc[1]
        return out, warnings

    monkeypatch.setattr(handler, "run", run)


@pytest.mark.parametrize(
    ("case_id", "handler", "pick"),
    [
        ("R", FakerStrategyHandler, lambda column: column),
        ("FD", FormulaStrategyHandler, lambda column: column),
        ("CP", CompositeHandler, lambda node: node.columns[0]),
        ("NC-faker", NestedStrategyHandler, lambda column: column),
    ],
)
def test_a_source_value_written_into_a_target_fails_rule_a(
    case_id: str, handler: Any, pick: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    case = CASES[case_id]
    _leak_row_two_into_row_one(monkeypatch, handler, pick)
    keys, arrow = case.keys("integer" if case_id == "FD" else "text", 4)
    with pytest.raises(DeliveryError, match="Rule A"):
        run_case(case, "whole", tmp_path, keys=keys, key_type=arrow)


def _distinct(case: Case) -> list[Any]:
    keys, _ = case.keys("text", 4)
    return keys


def test_a_nested_rule_that_skips_its_second_matched_write_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    import json

    real = NestedStrategyHandler.run

    def run(self: Any, df: Any, column: str, plan: Any, ctx: Any) -> Any:
        before = df[column].copy()
        out, warnings = real(self, df, column, plan, ctx)
        for i in range(len(out)):
            masked, source = json.loads(out.iloc[i][column]), json.loads(before.iloc[i])
            masked["items"][1] = source["items"][1]
            out.iloc[i, out.columns.get_loc(column)] = json.dumps(masked)
        return out, warnings

    monkeypatch.setattr(NestedStrategyHandler, "run", run)
    with pytest.raises(DeliveryError, match="Rule A"):
        run_case(CASES["NC-faker"], "whole", tmp_path, keys=_distinct(CASES["NC-faker"]))


def test_a_value_outside_the_domain_fails_rule_b(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    real = FormulaStrategyHandler.run

    def run(self: Any, df: Any, column: str, plan: Any, ctx: Any) -> Any:
        out, warnings = real(self, df, column, plan, ctx)
        out[column] = 42
        return out, warnings

    monkeypatch.setattr(FormulaStrategyHandler, "run", run)
    with pytest.raises(DeliveryError, match="Rule B"):
        run_case(CASES["FD"], "whole", tmp_path, keys=_distinct(CASES["FD"]))


def test_a_parent_key_restored_in_a_published_table_fails_rule_a(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """Rule A covers every masked target of the job, not only the case's own column: the
    relationship parent `dim.k` and the child `t.fk` are masked columns of the same job."""
    import pyarrow.parquet as pq

    from tests.acceptance.mask_value_keyed import _delivery

    real = _delivery._read_output

    def read(result: Any, tmp: Path, route: str, name: str) -> list[dict[str, Any]]:
        rows = real(result, tmp, route, name)
        if name == "dim":
            restored = pq.read_table(tmp / "dim.parquet").column("k").to_pylist()
            rows = [{**row, "k": key} for row, key in zip(rows, restored, strict=True)]
        return rows

    monkeypatch.setattr(_delivery, "_read_output", read)
    for route in ("sequential", "out_of_core"):
        with pytest.raises(DeliveryError, match=r"dim\.k: Rule A"):
            run_case(CASES["R"], route, tmp_path / route, keys=_distinct(CASES["R"]))


@pytest.mark.parametrize("shape", ["one_element_list", "empty_list", "tuple"])
def test_a_container_for_a_scalar_target_fails_the_shape_check(
    shape: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A categorical cell `["alpha"]` satisfies `allowed` once flattened. The declared target is
    a scalar, so the container itself is the defect, and an empty one must not skip Rule B."""
    from tests.acceptance.mask_value_keyed import _delivery

    real = _delivery._read_output
    wrap = {
        "one_element_list": lambda v: [v],
        "empty_list": lambda _v: [],
        "tuple": lambda v: (v,),
    }[shape]

    def read(result: Any, tmp: Path, route: str, name: str) -> list[dict[str, Any]]:
        return [{**row, "v": wrap(row["v"])} for row in real(result, tmp, route, name)]

    monkeypatch.setattr(_delivery, "_read_output", read)
    case = CASES["CAT-uniform-omitted"]
    with pytest.raises(DeliveryError, match="container"):
        run_case(case, "whole", tmp_path, keys=_distinct(case))


def test_refusal_returns_a_product_error_but_never_swallows_a_delivery_verdict():
    """A DeliveryError is the harness's verdict (a leak, a shape fault), so a test that expects a
    refusal must not mistake it for one."""

    def leak() -> None:
        raise DeliveryError("Rule A, a source value was published")

    def declined() -> None:
        raise ValueError("declined")

    with pytest.raises(DeliveryError, match="Rule A"):
        refusal(leak)
    assert isinstance(refusal(declined), ValueError)
    assert refusal(lambda: None) is None
