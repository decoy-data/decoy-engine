"""The checked constructor path of the coded families (`ExecutionError`, `PlanCompileError`).

Code resolution, the exact-type text rule, the subclass guard and the family round trips. Every
family class is imported by name, so a class that is never loaded still gets its round trip.
"""

from __future__ import annotations

import pickle
from typing import Any

import pytest

from decoy_engine import reason_adapter, reasons
from decoy_engine._error_base import safe_text_of
from decoy_engine._safe_text import SafeText
from decoy_engine.execution._errors import (
    DeclaredCastRouteError,
    DeclaredCastValueError,
    ExecutionError,
    PricedCapacity,
    QuarantineError,
    StrategyError,
    fk_capacity_refusal,
)
from decoy_engine.execution.native._chunk_schema import NativeChunkSchemaDriftError
from decoy_engine.execution.pipeline._cgroup import CgroupMappingError
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.relationships._namespace import NamespaceConfigError
from decoy_engine.transforms.date_shift import DateShiftWindowError

URL = "postgres://svc:Hunter2pw@db.internal:5432/x"
MARKERS = (URL, "Hunter2pw")
_LITERAL: Any = SafeText.const("The run stopped.")


def _copy(exc: BaseException) -> Any:
    return pickle.loads(pickle.dumps(exc))  # noqa: S301 - the test builds the exception


def _summary(namespace: str, code: str) -> str:
    return reasons.get(namespace, code).summary


# Resolution.
def test_a_registered_symbol_keeps_its_own_namespace_in_any_family() -> None:
    code = reasons.config.MASK_FORMULA_INVALID
    for exc in (PlanCompileError(code=code), ExecutionError(code=code)):
        assert (exc.code.namespace, str(exc.code)) == ("config", "mask.formula_invalid")


def test_a_wire_string_in_two_namespaces_resolves_by_the_raising_family() -> None:
    wire = "mask.formula_invalid"  # registered under config and runtime, not under plan
    assert ExecutionError(code=wire).code.namespace == "runtime"
    assert PlanCompileError(code=wire).code == "unregistered_reason"


def test_a_route_string_resolves_under_the_route_family() -> None:
    route = str(reasons.route.DECLARED_CAST_ROUTE_UNSUPPORTED)
    assert DeclaredCastRouteError(code=route).code.namespace == "route"
    value = DeclaredCastValueError(code=str(reasons.runtime.DECLARED_DATE_INVALID))
    assert value.code.namespace == "runtime"


def test_an_unknown_credential_shaped_code_gives_the_typed_fallback() -> None:
    for exc in (ExecutionError(code=URL), PlanCompileError(code=URL, path="a.b")):
        assert exc.code == "unregistered_reason" and exc.code.namespace == "decoy"
        for text in (str(exc), repr(exc), exc.message, *map(str, exc.args)):
            assert all(marker not in text for marker in MARKERS)


def test_a_forged_symbol_is_looked_up_again() -> None:
    forged = reasons.ReasonCode("not_a_code", "runtime")
    assert ExecutionError(code=forged).code == "unregistered_reason"


# Text.
def test_the_text_is_the_summary_and_free_text_is_dropped() -> None:
    exc = ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING, message=URL)
    expected = _summary("runtime", "cyclic_work_ordering")
    assert str(exc) == exc.message == exc.args[0] == expected
    assert type(safe_text_of(exc)) is SafeText
    exc = PlanCompileError("unknown_provider", "tables.t", URL)
    assert str(exc) == _summary("plan", "unknown_provider")


def test_only_an_exact_safe_text_replaces_the_summary() -> None:
    class Lookalike(str):
        pass

    for bad in (URL, Lookalike(URL)):
        exc = ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING, text=bad)  # type: ignore[arg-type]
        assert URL not in str(exc)
    exc = ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING, text=_LITERAL)
    assert str(exc) == "The run stopped." and safe_text_of(exc) is _LITERAL


# The subclass guard.
@pytest.mark.parametrize("name", ["__str__", "__repr__", "__reduce__", "__reduce_ex__", "args"])
@pytest.mark.parametrize("base", [ExecutionError, PlanCompileError])
def test_a_family_subclass_may_not_override_the_text_or_reducer(name: str, base: type) -> None:
    with pytest.raises(TypeError):
        type("Override", (base,), {name: lambda self, *a: URL})


# Fields.
def test_fields_keep_only_checked_values() -> None:
    assert StrategyError(code="x", strategy="hash").strategy == "hash"
    assert StrategyError(code="x", strategy=URL).strategy is None
    assert QuarantineError(code="x", cleanup_state="confirmed").cleanup_state == "confirmed"
    assert QuarantineError(code="x", cleanup_state=URL).cleanup_state is None
    assert ExecutionError(code="x", column=URL).column is None
    drift = NativeChunkSchemaDriftError(URL, table=URL, chunk_index=True, detail=URL)  # type: ignore[arg-type]
    assert (drift.table, drift.chunk_index, drift.detail) == (None, None, None)
    assert PlanCompileError("x", f"tables.{URL}").path is None
    assert PlanCompileError("x", "tables.orders.columns.id").path == "tables.orders.columns.id"


# Round trips.
_FAMILY = [
    ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING, column="orders"),
    StrategyError(code=reasons.runtime.WHEN_EXPRESSION_ERROR, strategy="hash", message=URL),
    DeclaredCastRouteError(code=reasons.route.DECLARED_CAST_ROUTE_UNSUPPORTED, message=URL),
    DeclaredCastValueError(code=reasons.runtime.DECLARED_DATE_INVALID, counts={"rows": 3}),
    QuarantineError(
        code=reasons.runtime.PROTECTED_QUARANTINE_WRITE_FAILED, cleanup_state="confirmed"
    ),
    NativeChunkSchemaDriftError(URL, table="w", chunk_index=2, detail="columns"),
    CgroupMappingError(URL),
    PlanCompileError(reasons.plan.UNKNOWN_PROVIDER, "tables.t.columns.c", URL),
    NamespaceConfigError(code=reasons.config.NAMESPACE_MISSING, path="tables.t", message=URL),
    DateShiftWindowError(code=reasons.plan.DATE_SHIFT_WINDOW_INVALID, path="a.b", message=URL),
    ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING, text=_LITERAL),
]


@pytest.mark.parametrize("exc", _FAMILY, ids=lambda e: type(e).__name__)
def test_a_pickled_copy_keeps_code_text_and_fields(exc: Any) -> None:
    copy = _copy(exc)
    assert type(copy) is type(exc)
    assert (copy.code, copy.code.namespace) == (exc.code, exc.code.namespace)
    assert (str(copy), copy.message, copy.args) == (str(exc), exc.message, exc.args)
    assert safe_text_of(copy) == safe_text_of(exc)
    for name in ("column", "strategy", "declared_casting_counts", "cleanup_state", "path"):
        assert getattr(copy, name, None) == getattr(exc, name, None)
    for name in ("table", "chunk_index", "detail"):
        assert getattr(copy, name, None) == getattr(exc, name, None)
    assert all(marker not in str(copy) for marker in MARKERS)


def test_the_sealed_capacity_refusal_keeps_its_seal_and_three_counts() -> None:
    case = PricedCapacity(
        estimate_bytes=10, banded_bytes=13, budget_bytes=5, host_limit_bytes=8, route="sequential"
    )
    exc = fk_capacity_refusal(case, sequential_reason="x", ooc_code=None)
    copy = _copy(exc)
    assert copy._sealed is True and copy.code == exc.code
    before, after = reason_adapter.captured_record(exc), reason_adapter.captured_record(copy)
    assert before is not None and after == before
    with pytest.raises(TypeError):
        ExecutionError(code=reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED)


def test_a_crafted_record_is_not_restored() -> None:
    exc = ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING)
    reason_adapter.restore_capture(exc, {"code": URL})
    assert reason_adapter.captured_record(exc) is None
