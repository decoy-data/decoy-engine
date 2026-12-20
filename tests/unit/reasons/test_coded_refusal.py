"""The closed refusal text and the synchronous refusal boundary (F31)."""

from __future__ import annotations

import logging
import pickle

import pytest

from decoy_engine import reasons
from decoy_engine._error_base import DecoyError
from decoy_engine.reasons import CodedRefusal, ReasonCode, _refusal, refusal_boundary

_URL = "https://u:F31PASSWORD@example.invalid/x"
# The package logger keeps whatever level an earlier `_create_logger` set, so pin this one.
_REFUSAL_LOG = _refusal.__name__
_CODE = reasons.quality.DP_CARRIER_UNKNOWN


class _Family(CodedRefusal):
    HINTS = {"dp_carrier_unknown": "Pick a known carrier."}


def _summary(code: ReasonCode) -> str:
    return reasons.catalog_summary(code.namespace, str(code))


def test_the_base_cannot_be_raised_directly():
    with pytest.raises(TypeError):
        CodedRefusal(_CODE)


def test_text_is_built_from_the_registry_the_column_and_the_hint():
    err = _Family(_CODE, column="age")
    expected = f"[dp_carrier_unknown] column 'age': {_summary(_CODE)} Pick a known carrier."
    assert err.message == str(err) == err.args[0] == expected
    assert len(err.args) == 1 and err.code == _CODE and err.column == "age"
    assert vars(err) == {"code": _CODE, "column": "age", "message": expected}


def test_a_code_without_a_hint_has_only_the_summary():
    err = _Family(reasons.quality.DP_CARRIER_BOUNDS_ORDER)
    assert (
        err.message
        == f"[dp_carrier_bounds_order] {_summary(reasons.quality.DP_CARRIER_BOUNDS_ORDER)}"
    )


@pytest.mark.parametrize("column", [_URL, "a\nb", "x" * 500, 5, None])
def test_an_unapproved_column_is_dropped(column):
    err = _Family(_CODE, column=column)
    assert err.column is None
    assert "column" not in err.message
    assert "F31PASSWORD" not in err.message


@pytest.mark.parametrize(
    "code", ["dp_carrier_unknown", ReasonCode("no_such_code", "quality"), ReasonCode("x", _URL)]
)
def test_an_unregistered_code_is_replaced_by_the_registered_symbol(code):
    err = _Family(code, column="age")
    assert err.code == reasons.decoy.UNREGISTERED_REASON
    assert err.column is None
    assert "no_such_code" not in err.message and "F31PASSWORD" not in err.message
    assert err.message == f"[unregistered_reason] {_summary(reasons.decoy.UNREGISTERED_REASON)}"


def test_strict_mode_refuses_an_unregistered_code(monkeypatch):
    monkeypatch.setattr(_refusal, "STRICT", True)
    with pytest.raises(TypeError):
        _Family(ReasonCode("no_such_code", "quality"))


@pytest.mark.parametrize("column", ["age", None])
def test_pickle_round_trips_without_a_dict(column):
    err = _Family(_CODE, column=column)
    back = pickle.loads(pickle.dumps(err))  # noqa: S301
    assert type(back) is _Family and back.message == err.message and vars(back) == vars(err)
    fallback = _Family(ReasonCode("zzz", "quality"))
    again = pickle.loads(pickle.dumps(fallback))  # noqa: S301
    assert again.code == reasons.decoy.UNREGISTERED_REASON and again.column is None


def test_a_family_may_only_declare_hints():
    with pytest.raises(TypeError):

        class _Bad(CodedRefusal):  # type: ignore[no-redef]
            def __init__(self, code):
                super().__init__(code)

    with pytest.raises(TypeError):

        class _Bad2(CodedRefusal):
            def __str__(self):
                return "x"

    with pytest.raises(TypeError):

        class _Sub(_Family):
            pass


def test_hints_are_frozen_at_definition():
    table = {"dp_carrier_unknown": "Hint."}

    class _Frozen(CodedRefusal):
        HINTS = table

    table["dp_carrier_unknown"] = "changed"
    assert _Frozen(_CODE).message.endswith("Hint.")
    with pytest.raises(TypeError):
        _Frozen.HINTS["x"] = "y"  # type: ignore[index]


# -- the boundary ------------------------------------------------------------------------------


def _fallback():
    return _Family(reasons.quality.DP_CARRIER_TYPE_MISMATCH)


def test_success_returns_the_result_unchanged(caplog):
    @refusal_boundary(_fallback, entry="t")
    def ok(a, *, b=1):
        return (a, b)

    with caplog.at_level(logging.DEBUG, logger=_REFUSAL_LOG):
        assert ok(1, b=2) == (1, 2)
    assert caplog.records == []
    assert ok.__name__ == "ok" and ok.__decoy_refusal_boundary__ is True


def test_a_foreign_failure_becomes_the_fallback_with_no_chain(caplog):
    @refusal_boundary(_fallback, entry="entry_x")
    def bad(value):
        raise ValueError(f"cannot use {value}")

    with caplog.at_level(logging.DEBUG, logger=_REFUSAL_LOG):
        try:
            raise RuntimeError("caller is handling this")
        except RuntimeError:
            with pytest.raises(_Family) as exc:
                bad(_URL)
    assert exc.value.code == reasons.quality.DP_CARRIER_TYPE_MISMATCH
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    assert exc.value.__suppress_context__ is True
    logged = [r for r in caplog.records if r.name == _REFUSAL_LOG]
    assert len(logged) == 1 and logged[0].exc_info is None
    assert _URL not in logged[0].getMessage() and "entry_x" in logged[0].getMessage()
    assert all(_URL not in str(a) for a in (logged[0].args or ()))


def test_a_coded_refusal_is_rebuilt_from_its_fields_only():
    @refusal_boundary(_fallback, entry="t")
    def bad():
        err = _Family(_CODE, column="age")
        err.add_note(_URL)
        err.args = (_URL,)
        raise err

    with pytest.raises(_Family) as exc:
        bad()
    assert exc.value.code == _CODE and exc.value.column == "age"
    assert _URL not in str(exc.value) and not getattr(exc.value, "__notes__", None)


def test_an_engine_domain_refusal_passes_with_its_chain_cleared():
    class DomainError(DecoyError):
        pass

    @refusal_boundary(_fallback, entry="t")
    def bad():
        try:
            raise KeyError(_URL)
        except KeyError as inner:
            raise DomainError("fixed") from inner

    with pytest.raises(DomainError) as exc:
        bad()
    assert str(exc.value) == "fixed"
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_a_resource_classifier_supplies_a_fresh_exception():
    fresh = MemoryError("fixed")

    @refusal_boundary(
        _fallback, entry="t", resource=lambda e: fresh if isinstance(e, MemoryError) else None
    )
    def bad():
        raise MemoryError(_URL)

    with pytest.raises(MemoryError) as exc:
        bad()
    assert exc.value is fresh and exc.value.__context__ is None


def test_process_control_is_not_caught():
    @refusal_boundary(_fallback, entry="t")
    def stop():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        stop()


def test_generators_and_coroutines_are_refused_at_decoration():
    def gen():
        yield 1

    async def co():
        return 1

    for fn in (gen, co):
        with pytest.raises(TypeError):
            refusal_boundary(_fallback, entry="t")(fn)


def test_the_wrapper_frame_holds_no_argument_value():
    import traceback

    @refusal_boundary(_fallback, entry="t")
    def bad(secret):
        raise ValueError("x")

    try:
        bad(_URL)
    except _Family as exc:
        rendered = "".join(
            traceback.TracebackException.from_exception(exc, capture_locals=True).format()
        )
    assert _URL not in rendered
