"""F31: every public DP and carrier entry refuses a foreign failure with a coded, value-free error.

A marker string rides inside each injected foreign exception. None of it may reach `str`, `repr`,
`args`, `message`, an attribute, a log record, the chain or the traceback locals, and the exception
class and code must be the entry's documented ones. Each case also has an ordinary neighbour that
succeeds, so the boundary is shown to leave the normal path alone.
"""

from __future__ import annotations

import ast
import logging
import pickle
import traceback
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.quality import carrier_adapter, carriers, check_dp_fit_request
from decoy_engine.quality import dp as dp_mod
from decoy_engine.quality.carriers import (
    CarrierError,
    CarrierTable,
    NumberColumn,
    decode_number,
    decode_number_in_bounds,
    released_values,
    sanitize_carrier_table,
)
from decoy_engine.quality.dp import DpError, fit_dp_snapshot
from decoy_engine.quality.dp_budget import (
    DpBudgetError,
    _FakeMeasurement,
    check_epsilon_supported,
)
from decoy_engine.quality.dp_ledger import ReleaseLedger
from decoy_engine.quality.dp_schedule import CategoricalQuerySpec, NumericQuerySpec, Schedule
from decoy_engine.quality.dp_session import OpenDpReleaseSession

_MARK = "F31MARKER-https://u:F31PASSWORD@example.invalid/x"
_SCHEMA = {"age": {"kind": "numeric", "carrier": "number", "bounds": (0.0, 100.0)}}
_FAMILIES = (CarrierError, DpError, DpBudgetError)


def _table(n: int = 3) -> CarrierTable:
    return CarrierTable(n, {"age": NumberColumn(np.arange(n, dtype=np.float64), np.ones(n, bool))})


def _clean(exc: BaseException) -> None:
    texts = [str(exc), repr(exc), *(str(a) for a in exc.args)]
    texts += [str(v) for v in vars(exc).values()]
    assert all("F31MARKER" not in t and "F31PASSWORD" not in t for t in texts)
    assert exc.__cause__ is None and exc.__context__ is None
    rendered = "".join(
        traceback.TracebackException.from_exception(exc, capture_locals=True).format()
    )
    assert "F31MARKER" not in rendered


def _boom(*_a, **_k):
    raise ValueError(_MARK)


# -- the constructor contract ------------------------------------------------------------------


@pytest.mark.parametrize("family", _FAMILIES)
def test_families_take_a_code_and_a_column_only(family):
    err = family(reasons.quality.DP_INPUT_MALFORMED, column="age")
    assert err.column == "age" and err.message == str(err) == err.args[0]
    with pytest.raises(TypeError):
        family(code=reasons.quality.DP_INPUT_MALFORMED)
    with pytest.raises(TypeError):
        family(reasons.quality.DP_INPUT_MALFORMED, message="free text")
    with pytest.raises(TypeError):
        family(reasons.quality.DP_INPUT_MALFORMED, expected="free text")
    back = pickle.loads(pickle.dumps(err))  # noqa: S301
    assert type(back) is family and back.message == err.message and vars(back) == vars(err)


def test_no_call_site_passes_free_text_to_a_refusal_family():
    """By construction: the only argument is a code, the only keywords are `column` and `problem`
    (the constructor keeps a `TypeProblem` and drops anything else), no unpacking, under any alias
    or qualified spelling."""
    root = Path(__file__).resolve().parents[4] / "src" / "decoy_engine"
    names = {"CarrierError", "DpError", "DpBudgetError", "TransformError"}
    offenders = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases = set(names)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                aliases |= {a.asname for a in node.names if a.name in names and a.asname}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = (
                f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            )
            if name not in aliases:
                continue
            bad = (
                len(node.args) != 1
                or isinstance(node.args[0], ast.Starred)
                or any(k.arg not in ("column", "problem") for k in node.keywords)
            )
            if bad:
                offenders.append(f"{path.relative_to(root)}:{node.lineno}")
    assert not offenders, offenders


# -- carrier entries ---------------------------------------------------------------------------


def test_sanitize_refuses_a_foreign_failure_below_it(monkeypatch):
    monkeypatch.setattr(carriers, "_sanitize_number", _boom)
    with pytest.raises(CarrierError) as exc:
        sanitize_carrier_table(_table(), _SCHEMA)
    assert exc.value.code == reasons.quality.DP_INPUT_MALFORMED
    _clean(exc.value)


def test_sanitize_neighbour_succeeds():
    out = sanitize_carrier_table(_table(), _SCHEMA)
    assert out.row_count == 3


def test_released_values_refuses_a_foreign_failure(monkeypatch):
    table = _table()
    monkeypatch.setattr(NumberColumn, "validity", property(_boom), raising=False)
    with pytest.raises(CarrierError) as exc:
        released_values(table)
    assert exc.value.code == reasons.quality.DP_INPUT_MALFORMED
    _clean(exc.value)


def test_released_values_neighbour_succeeds():
    assert released_values(_table()) == {"age": [0.0, 1.0, 2.0]}


def test_adapter_refuses_a_foreign_failure(monkeypatch):
    monkeypatch.setattr(carrier_adapter, "_build_number", _boom)
    with pytest.raises(CarrierError) as exc:
        carrier_adapter.dataframe_to_carrier_table(pd.DataFrame({"age": [1.0]}), _SCHEMA)
    assert exc.value.code == reasons.quality.DP_INPUT_MALFORMED
    _clean(exc.value)


def test_schema_helpers_refuse_a_foreign_failure():
    class Hostile(dict):
        def items(self):
            raise ValueError(_MARK)

    from decoy_engine.quality.dp_fit_schema import freeze_column_schema, parse_column_schema

    for fn in (freeze_column_schema, parse_column_schema):
        with pytest.raises(CarrierError) as exc:
            fn(Hostile(age={"carrier": "text"}))
        assert exc.value.code == reasons.quality.DP_INPUT_MALFORMED
        _clean(exc.value)


@pytest.mark.parametrize(
    ("lower", "upper", "code"),
    [
        (float("nan"), 1.0, "dp_carrier_bounds_nonfinite"),
        (0.0, float("inf"), "dp_carrier_bounds_nonfinite"),
        ("x", 1.0, "dp_carrier_bounds_type"),
        (10**400, 1.0, "dp_carrier_bounds_type"),
        (2.0, 1.0, "dp_carrier_bounds_order"),
        (1.0, 1.0, "dp_carrier_bounds_order"),
    ],
)
def test_the_exported_number_codec_checks_its_bounds(lower, upper, code):
    with pytest.raises(CarrierError) as exc:
        decode_number(5.0, lower=lower, upper=upper)
    assert exc.value.code == code
    _clean(exc.value)
    assert decode_number(5.0, lower=0.0, upper=10.0) == (5.0, True)


def test_the_bound_check_runs_once_per_column_not_per_row(monkeypatch):
    calls = []
    real = carriers._validate_bound
    monkeypatch.setattr(carriers, "_validate_bound", lambda *a: calls.append(1) or real(*a))
    sanitize_carrier_table(_table(3), _SCHEMA)
    small = len(calls)
    calls.clear()
    sanitize_carrier_table(_table(300), _SCHEMA)
    assert len(calls) == small
    assert decode_number_in_bounds(1.0, lower=0.0, upper=2.0) == (1.0, True)


# -- fit entries -------------------------------------------------------------------------------


def test_fit_refuses_a_foreign_failure_with_the_fit_code(monkeypatch):
    monkeypatch.setattr(dp_mod, "released_values", _boom)
    with pytest.raises(DpError) as exc:
        fit_dp_snapshot(_table(), _SCHEMA, epsilon=1.0, delta=1e-6)
    assert exc.value.code == reasons.quality.DP_FIT_FAILED
    _clean(exc.value)


def test_fit_keeps_a_specific_refusal(monkeypatch):
    with pytest.raises(DpError) as exc:
        fit_dp_snapshot(_table(), _SCHEMA, epsilon=-1.0, delta=1e-6)
    assert exc.value.code == reasons.quality.DP_EPSILON_INVALID


def test_fit_passes_a_resource_failure_as_a_fresh_exception(monkeypatch):
    def oom(*_a, **_k):
        raise MemoryError(_MARK)

    monkeypatch.setattr(dp_mod, "released_values", oom)
    with pytest.raises(MemoryError) as exc:
        fit_dp_snapshot(_table(), _SCHEMA, epsilon=1.0, delta=1e-6)
    assert _MARK not in str(exc.value) and exc.value.__context__ is None


def test_check_request_refuses_a_foreign_failure(monkeypatch):
    monkeypatch.setattr(dp_mod, "_prepare_dp_fit_request", _boom)
    with pytest.raises(CarrierError) as exc:
        check_dp_fit_request(_SCHEMA, epsilon=1.0, delta=1e-6)
    assert exc.value.code == reasons.quality.DP_INPUT_MALFORMED
    _clean(exc.value)


def test_fit_logs_nothing_of_the_failure(monkeypatch, caplog):
    monkeypatch.setattr(dp_mod, "released_values", _boom)
    with caplog.at_level(logging.DEBUG), pytest.raises(DpError):
        fit_dp_snapshot(_table(), _SCHEMA, epsilon=1.0, delta=1e-6)
    for record in caplog.records:
        assert record.exc_info is None
        assert "F31MARKER" not in record.getMessage()
        assert all("F31MARKER" not in str(a) for a in (record.args or ()))


def test_fit_boundary_works_with_an_active_caller_exception(monkeypatch):
    monkeypatch.setattr(dp_mod, "released_values", _boom)
    try:
        raise KeyError(_MARK)
    except KeyError:
        with pytest.raises(DpError) as exc:
            fit_dp_snapshot(_table(), _SCHEMA, epsilon=1.0, delta=1e-6)
    _clean(exc.value)


# -- budget, session and ledger ----------------------------------------------------------------


def test_epsilon_check_refuses_a_malformed_operand():
    for bad in ("x", None, [1]):
        with pytest.raises(DpBudgetError) as exc:
            check_epsilon_supported(bad)
        assert exc.value.code == reasons.quality.DP_EPSILON_UNSUPPORTED
        _clean(exc.value)
    check_epsilon_supported(1.0)


def _schedule() -> Schedule:
    return Schedule(
        row_count_name="rc",
        numeric=(NumericQuerySpec(name="n", interior_edges=(1.0,)),),
        categorical=(CategoricalQuerySpec(grouped_name="g", total_name="t"),),
    )


class _Backend:
    def __init__(self, fail_on: str | None = None):
        self.invoked: list[str] = []
        self._fail_on = fail_on

    def _m(self, label, cert, released):
        def run(_values):
            self.invoked.append(label)
            if label == self._fail_on:
                raise ValueError(_MARK)
            return released

        return _FakeMeasurement(certificate=cert, released_fn=run)

    def count_measurement(self, eps_q):
        return self._m("count", 0.01, 0)

    def numeric_measurement(self, eps_q, interior_edges):
        return self._m("numeric", 0.01, [0] * (len(interior_edges) + 1))

    def categorical_measurements(self, eps_q, delta_alloc):
        return self._m("grouped", (0.01, delta_alloc), {}), self._m("total", 0.01, 0)


def test_a_direct_release_refuses_a_foreign_backend_failure_once():
    backend = _Backend(fail_on="numeric")
    session = OpenDpReleaseSession(_schedule(), epsilon=1.0, delta=1e-6, backend=backend)
    with pytest.raises(DpError) as exc:
        session.release_numeric("n", [1.0])
    assert exc.value.code == reasons.quality.DP_FIT_FAILED
    assert backend.invoked == ["numeric"]
    _clean(exc.value)


def test_a_direct_release_keeps_its_budget_refusal():
    session = OpenDpReleaseSession(_schedule(), epsilon=1.0, delta=1e-6, backend=_Backend())
    with pytest.raises(DpBudgetError) as exc:
        session.release_numeric("nope", [1.0])
    assert exc.value.code == reasons.quality.DP_UNSCHEDULED_RELEASE


def test_session_construction_refuses_a_hostile_request():
    for kwargs in ({"epsilon": "x", "delta": 1e-6}, {"epsilon": 1e9, "delta": 1e-6}):
        with pytest.raises((DpError, DpBudgetError)) as exc:
            OpenDpReleaseSession(_schedule(), backend=_Backend(), **kwargs)
        _clean(exc.value)


def test_ledger_charge_uses_fixed_text_and_keeps_state():
    ledger = ReleaseLedger()
    ledger.charge("a", epsilon=0.5, delta=0.0)
    for kwargs in ({"epsilon": -731942.5}, {"epsilon": 1.0, "delta": -731942.5}):
        with pytest.raises(ValueError, match="epsilon") as exc:
            ledger.charge("b", **kwargs)
        assert "731942" not in str(exc.value)
    with pytest.raises(ValueError) as exc:
        ledger.charge("c", epsilon="x")  # type: ignore[arg-type]
    assert str(exc.value) == "a ledger charge needs epsilon >= 0 and delta >= 0"
    assert ledger.total_epsilon() == 0.5
    ledger.charge("z", epsilon=0.0)


def test_fit_preflight_keeps_a_memory_error_from_the_distribution_scan(monkeypatch):
    """An inner boundary (`installed_distribution_set`) must not turn memory exhaustion into the
    uncertified-stack refusal: every boundary applies the resource rule before its fallback."""
    import importlib.metadata

    def oom(*_a, **_k):
        raise MemoryError(_MARK)

    monkeypatch.setattr(importlib.metadata, "distributions", oom)
    with pytest.raises(MemoryError) as exc:
        fit_dp_snapshot(_table(), _SCHEMA, epsilon=1.0, delta=1e-6)
    assert type(exc.value) is MemoryError
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    assert _MARK not in str(exc.value) and _MARK not in repr(exc.value)
    assert all(_MARK not in str(a) for a in exc.value.args)


def test_a_caller_already_handling_a_memory_error_gets_the_fixed_ledger_refusal():
    """Python links the caller's active exception as `__context__` of whatever the operation
    raises. That link is not the operation's failure, so the resource rule must not read it."""
    ledger = ReleaseLedger()
    try:
        raise MemoryError(_MARK)
    except MemoryError:
        with pytest.raises(ValueError) as exc:
            ledger.charge("x", epsilon=-1)
    assert type(exc.value) is ValueError
    assert str(exc.value) == "a ledger charge needs epsilon >= 0 and delta >= 0"


def test_a_memory_error_raised_inside_the_operation_is_still_a_fresh_memory_error(monkeypatch):
    ledger = ReleaseLedger()
    monkeypatch.setattr(
        "decoy_engine.quality.dp_ledger._LedgerCharge",
        lambda *_a: (_ for _ in ()).throw(MemoryError(_MARK)),
    )
    try:
        raise ValueError("caller context")
    except ValueError:
        with pytest.raises(MemoryError) as exc:
            ledger.charge("x", epsilon=1.0)
    assert type(exc.value) is MemoryError
    assert _MARK not in str(exc.value) and _MARK not in repr(exc.value)


def test_an_explicit_cause_that_is_the_callers_memory_error_still_counts():
    from decoy_engine._safe_text._resource import fresh_resource_failure

    try:
        raise MemoryError(_MARK)
    except MemoryError as held:
        try:
            raise ValueError("wrapped") from held
        except ValueError as outer:
            assert type(fresh_resource_failure(outer, inherited_id=id(held))) is MemoryError
            implicit = outer
    # the same link reached only through `__context__` is ignored
    implicit.__cause__ = None
    implicit.__suppress_context__ = False
    assert fresh_resource_failure(implicit, inherited_id=id(implicit.__context__)) is None
