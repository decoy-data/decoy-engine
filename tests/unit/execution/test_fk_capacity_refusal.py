"""`fk_capacity_refusal`: the one builder of a linked job's capacity refusal (memlimit M1).

Each case type picks its code and its text. The text holds the code's registered summary,
integers and registered codes only. Codes did not change when the four raises moved behind the
factory, so each case is held to the code the old raise used.
"""

from __future__ import annotations

import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import (
    ExecutionError,
    PricedCapacity,
    RowThresholdCapacity,
    UnpricedCapacity,
    fk_capacity_refusal,
)
from decoy_engine.reason_adapter import reason_from_exception

_OOM = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED
_OOM_EST = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED
_REASON = "generate_plus_mask"
_OOC = "out_of_core_faker_pool_unsupported"


def _summary(code: str) -> str:
    return reasons.get("runtime", code).summary


def _build(case: object, ooc: str | None = _OOC) -> ExecutionError:
    return fk_capacity_refusal(case, sequential_reason=_REASON, ooc_code=ooc)  # type: ignore[arg-type]


CASES = [
    pytest.param(UnpricedCapacity(_OOM, "lazy_transform"), _OOM, id="unpriced-lazy-transform"),
    pytest.param(UnpricedCapacity(_OOM, "byte_estimate"), _OOM, id="unpriced-byte-estimate"),
    pytest.param(RowThresholdCapacity(12_345, 10_000, "exact"), _OOM, id="rows-exact"),
    pytest.param(RowThresholdCapacity(12_345, 10_000, "estimated"), _OOM_EST, id="rows-estimated"),
    pytest.param(PricedCapacity(100, 130, 120, 500, "full_frame"), _OOM, id="priced-full-frame"),
]


@pytest.mark.parametrize(("case", "code"), CASES)
def test_each_case_gets_its_code_and_text(case: object, code: str) -> None:
    err = _build(case)
    assert isinstance(err, ExecutionError)
    assert err.code == code
    # The figures, the basis and the route detail rode in the old prose; the text is now the
    # registered summary of the case's code and nothing else.
    assert err.message == _summary(code)
    assert "docs/plans" not in err.message


@pytest.mark.parametrize(("case", "code"), CASES)
def test_refusal_has_no_exception_context(case: object, code: str) -> None:
    err = _build(case)
    assert err.__cause__ is None
    assert err.__context__ is None


def test_estimated_count_uses_the_estimated_code_and_exact_does_not() -> None:
    assert _build(RowThresholdCapacity(5, 4, "exact")).code == _OOM
    assert _build(RowThresholdCapacity(5, 4, "estimated")).code == _OOM_EST


def test_missing_out_of_core_code_never_claims_an_impure_recipe() -> None:
    err = _build(RowThresholdCapacity(5, 4, "exact"), ooc=None)
    assert err.code == _OOM
    # The `not_admitted` stand-in rode in the old prose; the text is now the summary alone.
    assert err.message == _summary(_OOM)
    assert "not_a_pure_mask_fk_recipe" not in err.message


def test_unpriced_case_takes_only_a_registered_code() -> None:
    with pytest.raises(TypeError):
        UnpricedCapacity("fk_full_frame_oom_risk_rejected", "lazy_transform")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        UnpricedCapacity("free text with a table name", "lazy_transform")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        UnpricedCapacity(reasons.runtime.CYCLIC_WORK_ORDERING, "lazy_transform")
    with pytest.raises(TypeError):
        UnpricedCapacity(_OOM, "free text")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [True, -1, 1.5, "7"])
def test_figures_are_non_negative_ints(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        RowThresholdCapacity(bad, 10, "exact")  # type: ignore[arg-type]
    with pytest.raises((TypeError, ValueError)):
        RowThresholdCapacity(10, bad, "exact")  # type: ignore[arg-type]
    with pytest.raises((TypeError, ValueError)):
        PricedCapacity(bad, 1, 1, 1, "full_frame")  # type: ignore[arg-type]


def test_unknown_kinds_are_refused() -> None:
    with pytest.raises(TypeError):
        RowThresholdCapacity(1, 1, "guessed")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        PricedCapacity(1, 1, 1, 1, "chunked")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        _build("not a case")


def test_at_11_the_sequential_priced_case_gets_its_code_and_three_integers() -> None:
    code = getattr(
        reasons.runtime, "FK_SEQUENTIAL_CAPACITY_EXCEEDED", "fk_sequential_capacity_exceeded"
    )
    err = _build(PricedCapacity(1, 1, 3, 4, "sequential"), ooc=None)
    assert isinstance(err, ExecutionError)
    assert err.code == code
    # The three figures are carried by the record (see test_ea_1); the text is the summary alone.
    assert err.message == _summary(code)
    assert dict(reason_from_exception(err).context.counts) == {
        "lower_bound_bytes": 1,
        "budget_bytes": 3,
        "host_limit_bytes": 4,
    }
    assert err.__cause__ is None
    assert err.__context__ is None
    with pytest.raises(TypeError):
        ExecutionError(code=code, message="built outside the factory")


@pytest.mark.parametrize(
    "unknown", ["customer_secret_123", "has space", "Upper", "a;b", "", "MARKER_TABLE_ZZ", "x (y)"]
)
def test_an_unregistered_reason_is_never_echoed(unknown: str) -> None:
    case = RowThresholdCapacity(5, 4, "exact")
    for kwargs in (
        {"sequential_reason": unknown, "ooc_code": _OOC},
        {"sequential_reason": _REASON, "ooc_code": unknown},
    ):
        err = fk_capacity_refusal(case, **kwargs)  # type: ignore[arg-type]
        for text in (str(err), repr(err), err.message):
            assert "customer_secret_123" not in text
            assert "MARKER_TABLE_ZZ" not in text
        assert err.code == _OOM
        assert err.message == _summary(_OOM)


def test_marker_names_never_reach_a_message() -> None:
    # The factory has no field a table or column name could ride in; the marker strings stand for
    # names a caller holds. Every message is checked for them.
    markers = ("MARKER_TABLE_ZZ", "MARKER_COLUMN_ZZ", "MARKER_PATH_ZZ")
    for param in CASES:
        err = _build(param.values[0])
        assert not any(m in err.message for m in markers)


# ---- MEMLIMIT-REFUSE M5e: the refusal's record names its counts ------------------------------


def test_ea_1_the_sequential_refusal_record_holds_its_three_counts_in_phase_resolve() -> None:
    err = _build(PricedCapacity(104, 104, 25, 100, "sequential"), ooc=None)
    record = reason_from_exception(err)
    assert str(record.code) == "fk_sequential_capacity_exceeded"
    assert dict(record.context.counts) == {
        "lower_bound_bytes": 104,
        "budget_bytes": 25,
        "host_limit_bytes": 100,
    }
    assert record.phase.value == "resolve"
    assert record.to_payload()["phase"] == "resolve"


def test_ea_2_the_full_frame_refusal_record_has_no_counts() -> None:
    """Scope guard, green on main: only the sequential branch gained a context."""
    err = _build(PricedCapacity(100, 130, 120, 500, "full_frame"))
    record = reason_from_exception(err)
    assert str(record.code) == "fk_full_frame_oom_risk_rejected"
    assert dict(record.context.counts) == {}
    assert record.phase.value != "resolve"
