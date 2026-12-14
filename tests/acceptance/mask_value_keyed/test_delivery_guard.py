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
from tests.acceptance.mask_value_keyed._delivery import DeliveryError, run_case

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
