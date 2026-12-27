"""The delivery choke point: one module runs jobs and reads output, and its checks can fail.

T2 (plan 7.3): a handler that writes row 2's source value into row 1's target is caught by Rule A
in `run_case` on its own, with no value-keying assertion involved. The same holds for one
composite member and one nested path, and for a nested rule that skips its second matched write.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from decoy_engine import RunTuning
from decoy_engine.execution._strategies._composite import CompositeHandler
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.execution._strategies._formula import FormulaStrategyHandler
from decoy_engine.execution._strategies.nested._handler import NestedStrategyHandler
from decoy_engine.generation.pool._errors import GenerationError
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.mask_value_keyed import _delivery, test_refusals, test_same_value
from tests.acceptance.mask_value_keyed._cases import CASES, Case, cleartext_forms
from tests.acceptance.mask_value_keyed._delivery import DeliveryError, run_case
from tests.acceptance.mask_value_keyed._routes import DECLINES, ROUTE_TABLE, assert_route

PACKAGE = Path(__file__).parent
WRITER = "_delivery.py"
# This file patches `_delivery.run_pipeline` to prove the boundary; it never runs a job itself.
SELF = Path(__file__).name


def test_only_the_delivery_module_runs_jobs_or_reads_output():
    offenders: list[str] = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name in {WRITER, SELF}:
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
    # The leak is planted in a Python handler, so the run must go through the handlers and not the
    # native unified slice.
    with pytest.raises(DeliveryError, match="Rule A"):
        run_case(
            case,
            "whole",
            tmp_path,
            keys=keys,
            key_type=arrow,
            tuning=RunTuning(unified_slice=False),
        )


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


@pytest.mark.parametrize("which", ["first", "last"])
def test_a_refusal_that_names_a_source_key_fails_before_the_mark(
    which: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """R1: the privacy scan covers every source key and runs before the mark, so a refusal that
    names any key is a FAILED test, never an expected one."""
    keys, _ = CASES["U"].keys("text", 40)
    key = keys[0] if which == "first" else keys[-1]

    def run_pipeline(*_a: Any, **_k: Any) -> Any:
        raise GenerationError(code="uniqueness_impossible", message=f"pool too small near {key}")

    monkeypatch.setattr(_delivery, "run_pipeline", run_pipeline)
    marks = test_same_value._MarkRecorder()
    with pytest.raises(DeliveryError, match="refusal text"):
        test_refusals.test_at9_a_pool_smaller_than_the_column_refuses_before_output(
            CASES["U"],
            marks,  # type: ignore[arg-type]
            tmp_path,
        )
    assert marks.marks == []


def test_a_refusal_that_shows_a_typed_source_value_as_its_repr_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A declared refusal whose message carries the repr of a source timestamp is a leak, not a
    passing AT-3 refusal."""
    case = CASES["CAT-weighted-true"]
    values, _ = case.keys("naive_timestamp", 3)

    def run_pipeline(*_a: Any, **_k: Any) -> Any:
        raise GenerationError(code="timezone_naive_datetime", message=f"naive {values[0]!r}")

    monkeypatch.setattr(_delivery, "run_pipeline", run_pipeline)
    with pytest.raises(DeliveryError, match="refusal text"):
        test_same_value.test_at3_typed_source_delivers(
            case,
            "naive_timestamp",
            None,  # type: ignore[arg-type]
            tmp_path,
        )


@pytest.mark.no_default_secret
def test_at13_with_the_published_target_dropped_fails_before_the_mark(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """R2: an output read that loses the target column is the harness failing, not a refusal."""
    real_run = _delivery.run_pipeline
    real_read = _delivery._read_output

    def run_pipeline(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("key_provider") is None:
            kwargs["key_provider"] = THROWAWAY_KEY_PROVIDER
        return real_run(*args, **kwargs)

    def read(result: Any, tmp: Path, route: str, name: str) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in row.items() if k != "v"}
            for row in real_read(result, tmp, route, name)
        ]

    monkeypatch.setattr(_delivery, "run_pipeline", run_pipeline)
    monkeypatch.setattr(_delivery, "_read_output", read)
    marks = test_same_value._MarkRecorder()
    with pytest.raises(DeliveryError, match="target column is missing"):
        test_refusals.test_at13_no_mask_secret_refuses_before_a_row_is_read(
            CASES["U"],
            marks,  # type: ignore[arg-type]
            tmp_path,
        )
    assert marks.marks == []


def _out_of_core_cat_metrics(delivered: Any, how: str) -> Any:
    metrics = copy.deepcopy(delivered.result.quality_metrics)
    if how == "no_entry":
        del metrics["out_of_core_categorical"]
        return metrics
    value = metrics["out_of_core_categorical"]
    for entry in value["columns"] if isinstance(value, dict) else value:
        if entry.get("column") == "v":
            entry["executed_backend"] = "pandas_oracle"
    return metrics


@pytest.mark.parametrize("how", ["wrong_backend", "no_entry"])
def test_an_out_of_core_categorical_fallback_fails_assert_route(how: str, tmp_path: Path):
    """R3: the out-of-core categorical cell has an evidence row, so a missing or wrong entry fails."""
    case = CASES["CAT-weighted-true"]
    base, _ = case.keys("text", 8)
    delivered = run_case(case, "out_of_core", tmp_path, keys=[*base[:6], base[0]], ledger=True)
    assert_route(delivered, "out_of_core")
    changed = dataclasses.replace(
        delivered,
        result=SimpleNamespace(quality_metrics=_out_of_core_cat_metrics(delivered, how)),
    )
    with pytest.raises(AssertionError):
        assert_route(changed, "out_of_core")


@pytest.mark.parametrize("error", [KeyError("v"), TypeError("x")])
def test_a_harness_error_is_never_a_refusal(
    error: Exception, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """R4: only a declared product error becomes a Refused; an error of the harness propagates."""

    def read(*_a: Any, **_k: Any) -> Any:
        raise error

    monkeypatch.setattr(_delivery, "_read_output", read)
    with pytest.raises(type(error)):
        _delivery.attempt_case(CASES["R"], "whole", tmp_path)


def test_a_builtin_error_from_the_pipeline_is_not_a_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    def run_pipeline(*_a: Any, **_k: Any) -> Any:
        raise ValueError("x")

    monkeypatch.setattr(_delivery, "run_pipeline", run_pipeline)
    with pytest.raises(ValueError, match="x"):
        _delivery.attempt_case(CASES["R"], "whole", tmp_path)


_PRODUCERS = {"run_case", "attempt_case", "_run", "_supported", "assert_route"}
_READERS = {"_check", "_check_companion", "_read_output", "_product_validation"}


def _called_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fn = sub.func
            names.add(fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", ""))
    return names


def test_s1_one_try_in_the_package_and_it_catches_only_declared_refusals():
    """S1: the one capture point is in `_delivery.py`, around the pipeline run only."""
    tries: dict[str, list[ast.Try]] = {}
    for path in sorted(PACKAGE.glob("*.py")):
        found = [n for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Try)]
        if found:
            tries[path.name] = found
    assert list(tries) == [WRITER], tries.keys()
    (only,) = tries[WRITER]
    assert [getattr(h.type, "id", None) for h in only.handlers] == ["PRODUCT_REFUSALS"]
    body_calls: set[str] = set()
    for stmt in only.body:
        body_calls |= _called_names(stmt)
    assert not body_calls & _READERS, body_calls & _READERS


def test_s2_one_mark_point_and_no_producer_after_it():
    """S2: `xfail` and `applymarker` are used only by `_expect.py`, and in a test that calls
    `expect`, every producer call comes before the first `expect`."""
    late: list[str] = []
    marks: list[str] = []
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            used = {getattr(node, "attr", None), getattr(node, "id", None)}
            if path.name != "_expect.py" and used & {"xfail", "applymarker"}:
                marks.append(f"{path.name}:{node.lineno}")
        if not path.name.startswith("test_"):
            continue
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            calls = [
                (c.lineno, name)
                for c in ast.walk(fn)
                if isinstance(c, ast.Call)
                for name in _called_names(c) & (_PRODUCERS | {"expect"})
            ]
            first = min((ln for ln, name in calls if name == "expect"), default=None)
            late += [
                f"{path.name}:{ln} {name}"
                for ln, name in calls
                if first is not None and name in _PRODUCERS and ln > first
            ]
    assert not marks, marks
    assert not late, late


def test_s3_every_admitted_route_cell_declares_its_operator_evidence():
    """S3: a route cell is either a listed decline or has an evidence row for its family."""
    for route, spec in ROUTE_TABLE.items():
        assert bool(spec.operator) == (route != "whole"), route
        if route == "whole":
            continue
        for case in CASES.values():
            if case.family in {"R", "CAT"}:
                assert (route, case.id) in DECLINES or case.family in spec.operator, (
                    route,
                    case.id,
                )
