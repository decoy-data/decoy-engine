"""DATE-SHIFT-TYPED T2: which typed `date_shift` columns the sequential route admits, and why not.

The admission reads the plan's native date shape of the column. A `date32` resident under a `DATE`
shape needs no format. Anything else typed declines with a coded reason that names the column and
the Arrow type, never a cell value. A caller that passes no shape (the unified slice and the
chunked route, until a later slice) keeps the text rules, so it still declines a typed column.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.declared_casting import _boundary
from decoy_engine.declared_casting._boundary import plan_native_date_shapes
from decoy_engine.execution._sequential_native_ops import date_shift_op, with_date_shape
from decoy_engine.execution.native._operator_config_rejections import date_shift_config_rejection
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode as Decline
from decoy_engine.plan._types import PlanColumnShape
from tests.parity._d2c_date_shift_data import DS_NS, date_shift_seed

DATE = ColumnShape.DATE
MARKER = "2031-07-19"


def _plan(*shapes: ColumnShape) -> Any:
    return SimpleNamespace(column_shapes=tuple(PlanColumnShape("t", "d", s) for s in shapes))


def _admit(seed: Any, typ: pa.DataType, plan: Any = None) -> str | None:
    """The sequential admission of column `d`, with the plan's shape bound as `prepare_table` does."""
    op = with_date_shape(date_shift_op(lambda _t: None), plan or _plan(DATE), "t", "d")
    return op.admit("d", typ, seed)


def _gate(typ: pa.DataType | None, shape: ColumnShape | None, **config: Any) -> Any:
    resident = None if typ is None else {"t": pa.schema([pa.field("d", typ)]).empty_table()}
    return date_shift_config_rejection(
        "d",
        "t",
        None,
        namespace=DS_NS,
        provider_config={"min_days": -30, "max_days": 30, **config},
        resident_sources=resident,
        shape=shape,
    )


def test_a_date32_column_is_admitted_without_a_format() -> None:
    assert _admit(date_shift_seed(date_format=None), pa.date32()) is None
    sentinel = date_shift_seed(date_format=None, extra=(("preserve_values", [MARKER]),))
    assert _admit(sentinel, pa.date32()) is None


@pytest.mark.parametrize("typ", [pa.date64(), pa.timestamp("us", tz="UTC"), pa.string(), None])
def test_a_typed_column_needs_a_resolved_date32_resident(typ: pa.DataType | None) -> None:
    """Kills: the config gate skipping the resident check."""
    rejection = _gate(typ, DATE)
    assert rejection is not None and rejection.code is Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE
    shown = "None" if typ is None else str(typ)
    assert rejection.reason == f"date_shift_typed_type_not_native:d:{shown}"
    assert _gate(pa.date32(), DATE) is None


def test_the_other_config_checks_still_apply_to_a_typed_column() -> None:
    grouped = _gate(pa.date32(), DATE, group_by="g")
    assert grouped is not None and grouped.code is Decline.DATE_SHIFT_GROUP_BY_NOT_NATIVE
    bad = _gate(pa.date32(), DATE, preserve_values=["not-a-date"])
    assert bad is not None and bad.code is Decline.DATE_SHIFT_PRESERVE_VALUES_INVALID
    window = _gate(pa.date32(), DATE, max_days=200_000)
    assert window is not None and window.code is Decline.DATE_SHIFT_MAX_DAYS_OUT_OF_RANGE


def test_a_typed_when_predicate_declines() -> None:
    """Kills: dropping the typed `when:` decline."""
    seed = dataclasses.replace(date_shift_seed(date_format=None), when="p == 1")
    assert _admit(seed, pa.date32()) == "when_predicate_not_native:d"
    assert _admit(dataclasses.replace(seed, when=None), pa.date32()) is None


def test_no_shape_keeps_the_text_rules() -> None:
    """Control: the unified slice and the chunked route pass no shape and still decline."""
    rejection = _gate(pa.date32(), None, date_format="%Y-%m-%d")
    assert rejection is not None and rejection.code is Decline.SOURCE_TYPE_NOT_STRING
    assert rejection.reason == "date_shift_source_not_string:d:date32[day]"
    missing = _gate(pa.date32(), None)
    assert missing is not None and missing.code is Decline.DATE_SHIFT_REQUIRES_DATE_FORMAT
    assert _admit(date_shift_seed(date_format=None), pa.date32(), _plan()) == (
        "date_shift_requires_date_format:d"
    )


def test_a_declared_date_column_keeps_the_text_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kills: the shape lookup reading `plan_column_shapes` and ignoring `declared_date_shift_columns`."""
    plan = _plan(DATE)
    assert plan_native_date_shapes(plan) == {("t", "d"): DATE}
    monkeypatch.setattr(
        _boundary, "declared_date_shift_columns", lambda _p: frozenset({("t", "d")})
    )
    assert plan_native_date_shapes(plan) == {}
    seed = date_shift_seed(date_format="%Y-%m-%d")
    assert _admit(seed, pa.date32(), plan) == "date_shift_source_not_string:d:date32[day]"


def test_decline_reasons_hold_no_value() -> None:
    """The reason names the column and the type. A preserved date in the config never reaches it."""
    seed = date_shift_seed(date_format=None, extra=(("preserve_values", [MARKER]),))
    reasons = [
        _admit(seed, pa.date64()),
        _admit(dataclasses.replace(seed, when="p == 1"), pa.date32()),
        _admit(dataclasses.replace(seed, provider_config=(("group_by", "g"),)), pa.date32()),
    ]
    assert reasons == [
        "date_shift_typed_type_not_native:d:date64[ms]",
        "when_predicate_not_native:d",
        "date_shift_group_by_not_native:d",
    ]
    assert not any(MARKER in str(r) or "2031" in str(r) for r in reasons)
