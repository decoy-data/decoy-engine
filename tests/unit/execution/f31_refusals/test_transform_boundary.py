"""F31: every public transform entry refuses a foreign failure with a coded, value-free error."""

from __future__ import annotations

import pandas as pd
import pyarrow as pa
import pytest

import decoy_engine
from decoy_engine import apply_table_transforms, reasons
from decoy_engine.config import DeriveOp, LimitOp, SortOp
from decoy_engine.execution import _transforms, _transforms_table
from decoy_engine.execution._guards import refuse_duplicate_field_names
from decoy_engine.execution._transforms import TransformError
from decoy_engine.internal import arrow_widening
from tests.unit.execution._transform_testkit import single_table_config

_MARK = "F31MARKER-https://u:F31PASSWORD@example.invalid/x"


def _boom(*_a, **_k):
    raise ValueError(_MARK)


def _clean(exc: BaseException) -> None:
    texts = [str(exc), repr(exc), *(str(a) for a in exc.args)]
    texts += [str(v) for v in vars(exc).values()]
    assert all("F31MARKER" not in t and "F31PASSWORD" not in t for t in texts)
    assert exc.__cause__ is None and exc.__context__ is None


def _table() -> pa.Table:
    return pa.table({"age": pa.array([7, 7, 8], pa.int64())})


def _cfg(tmp_path, *ops):
    return single_table_config(tmp_path, _table(), transforms=list(ops))


_LIMIT = {"op": "limit", "n": 2}


def test_the_root_entry_is_the_wrapped_entry_point():
    fn = decoy_engine.apply_table_transforms
    assert fn is _transforms_table.apply_table_transforms
    assert fn.__decoy_refusal_boundary__ is True and fn.__decoy_entry_point__ is True


def test_apply_table_transforms_refuses_a_foreign_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(_transforms_table, "_apply_ops", _boom)
    with pytest.raises(TransformError) as exc:
        apply_table_transforms(_cfg(tmp_path, _LIMIT), "t", _table())
    assert exc.value.code == reasons.runtime.TRANSFORM_FAILED
    _clean(exc.value)


def test_a_successful_neighbour_is_unchanged(tmp_path):
    out = apply_table_transforms(_cfg(tmp_path, _LIMIT), "t", _table())
    assert out.column("age").to_pylist() == [7, 7]


def test_the_resident_and_lazy_entries_refuse_a_foreign_failure(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, _LIMIT)
    monkeypatch.setattr(_transforms_table, "_apply_ops", _boom)
    for call in (
        lambda: _transforms_table.apply_resident_table(cfg, "t", _table()),
        lambda: _transforms_table.transform_resolved_source(cfg, "t", _table()),
    ):
        with pytest.raises(TransformError) as exc:
            call()
        assert exc.value.code == reasons.runtime.TRANSFORM_FAILED
        _clean(exc.value)


def test_the_frame_conversion_entries_refuse_a_foreign_failure(monkeypatch):
    monkeypatch.setattr(_transforms_table, "to_pandas_fk_safe", _boom)
    with pytest.raises(TransformError) as exc:
        _transforms_table.to_transform_frame(_table())
    assert exc.value.code == reasons.runtime.TRANSFORM_FAILED
    _clean(exc.value)
    monkeypatch.setattr(arrow_widening, "stored_index_fields", _boom)
    with pytest.raises(TransformError):
        _transforms_table.null_bearing_int_columns(_table())


@pytest.mark.parametrize("entry", ["apply_transform", "apply_transforms"])
def test_the_frame_entries_refuse_a_foreign_failure(entry, monkeypatch):
    monkeypatch.setattr(_transforms, "_apply_limit", _boom)
    frame = pd.DataFrame({"a": [1, 2, 3]})
    arg = LimitOp(op="limit", n=1)
    call = getattr(_transforms, entry)
    with pytest.raises(TransformError) as exc:
        call(frame, arg if entry == "apply_transform" else [arg])
    assert exc.value.code == reasons.runtime.TRANSFORM_FAILED
    _clean(exc.value)


def test_the_schema_guards_refuse_a_foreign_failure():
    class Hostile:
        @property
        def names(self):
            raise ValueError(_MARK)

    with pytest.raises(TransformError) as exc:
        _transforms.check_transform_source_schema({}, "t", Hostile())  # type: ignore[arg-type]
    assert exc.value.code == reasons.runtime.TRANSFORM_FAILED
    _clean(exc.value)


def test_sort_failure_chains_nothing():
    frame = pd.DataFrame({"a": pd.Series([1, "x", 2.5], dtype=object)})
    with pytest.raises(TransformError) as exc:
        _transforms.apply_transform(frame, SortOp(op="sort", by=["a"]))
    assert exc.value.code == reasons.runtime.SORT_UNSUPPORTED_TYPE
    _clean(exc.value)


def test_a_missing_numexpr_chains_nothing(monkeypatch):
    def missing(*_a, **_k):
        raise ImportError(_MARK)

    monkeypatch.setattr(_transforms, "_eval_guarded", missing)
    frame = pd.DataFrame({"a": [1]})
    for op in (
        {"op": "filter", "expression": "a > 0"},
        {"op": "derive", "column": "d", "expression": "a + 1"},
    ):
        from decoy_engine.config import FilterOp

        parsed = FilterOp(**op) if op["op"] == "filter" else DeriveOp(**op)
        with pytest.raises(TransformError) as exc:
            _transforms.apply_transform(frame, parsed)
        assert exc.value.code == reasons.runtime.NUMEXPR_REQUIRED
        _clean(exc.value)


def test_derive_scalar_and_aligned_results_still_succeed(tmp_path):
    for expr, expected in (("age + 1", [8, 8, 9]), ("5", [5, 5, 5])):
        cfg = _cfg(tmp_path, {"op": "derive", "column": "d", "expression": expr})
        out = apply_table_transforms(cfg, "t", _table())
        assert out.column("d").to_pylist() == expected


def test_a_length_mismatch_names_the_derived_column(tmp_path):
    cfg = _cfg(tmp_path, {"op": "derive", "column": "d", "expression": "age.unique()"})
    with pytest.raises(TransformError) as exc:
        apply_table_transforms(cfg, "t", _table())
    assert exc.value.code == reasons.runtime.DERIVE_RESULT_LENGTH_MISMATCH
    assert exc.value.column == "d"
    _clean(exc.value)


def test_the_duplicate_name_guard_has_no_context_inside_an_active_handler():
    try:
        raise KeyError(_MARK)
    except KeyError:
        with pytest.raises(TransformError) as exc:
            refuse_duplicate_field_names("t", ["a", "a"])
    assert exc.value.code == reasons.runtime.DUPLICATE_SOURCE_FIELD_NAMES
    assert exc.value.column == "t"
    _clean(exc.value)
    refuse_duplicate_field_names("t", ["a", "b"])


@pytest.mark.parametrize(
    "raised", [MemoryError(_MARK), pa.ArrowCapacityError(_MARK)], ids=["memory", "capacity"]
)
def test_a_resource_failure_keeps_its_class_and_loses_its_text(tmp_path, monkeypatch, raised):
    def fail(*_a, **_k):
        raise raised

    monkeypatch.setattr(_transforms_table, "_apply_ops", fail)
    with pytest.raises(type(raised)) as exc:
        apply_table_transforms(_cfg(tmp_path, _LIMIT), "t", _table())
    assert _MARK not in str(exc.value) and exc.value.__context__ is None


def test_an_fk_conversion_refusal_keeps_its_class_code_and_text(tmp_path, monkeypatch):
    """The conversion seam beneath `to_transform_frame` raises the ExecutionError the FK route
    owns; the boundary leaves it as it is, with the config column name and nothing chained."""
    from decoy_engine.execution import _fk_keys
    from decoy_engine.execution._errors import ExecutionError

    def seam(*_a, on_unconvertible, **_k):
        on_unconvertible("k")

    monkeypatch.setattr(_fk_keys, "table_to_pandas_exact_ints", seam)
    table = pa.table({"k": pa.array([1, None, 3], pa.int64())})
    cfg = single_table_config(tmp_path, table, transforms=[_LIMIT])
    with pytest.raises(ExecutionError) as exc:
        apply_table_transforms(cfg, "t", table)
    assert exc.value.code == reasons.runtime.OUT_OF_CORE_FK_KEY_DTYPE_UNSUPPORTED
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    assert "F31MARKER" not in str(exc.value)


def test_a_file_denial_passes_the_transform_boundary(tmp_path, monkeypatch):
    from decoy_engine.fileaccess import FileAccessDenied

    denied = FileAccessDenied("field")

    def deny(*_a, **_k):
        raise denied

    monkeypatch.setattr(_transforms_table, "_apply_ops", deny)
    with pytest.raises(FileAccessDenied) as exc:
        apply_table_transforms(_cfg(tmp_path, _LIMIT), "t", _table())
    assert str(exc.value) == str(denied)


def test_a_provenance_refusal_is_not_relabelled_by_the_transform_boundary(monkeypatch):
    from decoy_engine.quality.dp_provenance import ProvenanceError

    err = ProvenanceError(code=reasons.quality.DP_STACK_UNCERTIFIED, message="fixed")

    def raise_it(*_a, **_k):
        raise err

    monkeypatch.setattr(_transforms, "_apply_limit", raise_it)
    with pytest.raises(ProvenanceError) as exc:
        _transforms.apply_transform(pd.DataFrame({"a": [1]}), LimitOp(op="limit", n=1))
    assert exc.value.code == reasons.quality.DP_STACK_UNCERTIFIED


def test_an_unexpected_evaluator_error_reaches_the_boundary_as_the_fallback(monkeypatch):
    """Only the named expression failures become an expression refusal; any other class is not
    swallowed in `_eval_guarded` and the entry boundary turns it into `transform_failed`."""

    class OddError(Exception):
        pass

    def odd(*_a, **_k):
        raise OddError(_MARK)

    monkeypatch.setattr(_transforms, "_eval_clamped", odd)
    frame = pd.DataFrame({"a": [1]})
    from decoy_engine.config import FilterOp

    with pytest.raises(TransformError) as exc:
        _transforms.apply_transform(frame, FilterOp(op="filter", expression="a * 2.5 > 0"))
    assert exc.value.code == reasons.runtime.TRANSFORM_FAILED
    _clean(exc.value)

    def named(*_a, **_k):
        raise NameError(_MARK)

    monkeypatch.setattr(_transforms, "_eval_clamped", named)
    with pytest.raises(TransformError) as exc:
        _transforms.apply_transform(frame, FilterOp(op="filter", expression="a * 2.5 > 0"))
    assert exc.value.code == reasons.runtime.FILTER_EXPRESSION_ERROR
    _clean(exc.value)


def test_coded_refusal_is_exported_by_reasons_and_is_the_base_of_the_four_families():
    from decoy_engine.quality.carriers import CarrierError
    from decoy_engine.quality.dp import DpError
    from decoy_engine.quality.dp_budget import DpBudgetError

    assert reasons.CodedRefusal.__module__ == "decoy_engine.reasons._refusal"
    assert all(
        issubclass(c, reasons.CodedRefusal)
        for c in (TransformError, CarrierError, DpError, DpBudgetError)
    )


_UNALIGNED_NS = 45_296_123_456_789  # 12:34:56.123456789 as time64[ns]: pandas cannot represent it
_HEADER = "postgres://h/db?password=F31PASSWORD"  # hidden by display, let in by the entry check


def _physical_name_texts(exc: BaseException) -> list[str]:
    import pickle

    texts = [
        str(exc),
        repr(exc),
        *(str(a) for a in exc.args),
        *(str(v) for v in vars(exc).values()),
    ]
    texts.append(pickle.dumps(exc).decode("latin-1"))
    return texts


def test_an_unrepresentable_value_never_names_a_credential_shaped_physical_column(tmp_path):
    from decoy_engine.execution._errors import ExecutionError

    table = pa.table({_HEADER: pa.array([_UNALIGNED_NS], pa.time64("ns")), "age": [1]})
    cfg = single_table_config(tmp_path, table, transforms=[_LIMIT])
    with pytest.raises(ExecutionError) as exc:
        apply_table_transforms(cfg, "t", table)
    assert exc.value.code == reasons.runtime.FULL_FRAME_VALUE_UNREPRESENTABLE
    assert exc.value.column is None
    assert all(
        "F31PASSWORD" not in t and "postgres://" not in t for t in _physical_name_texts(exc.value)
    )


def test_an_unrepresentable_value_still_names_an_ordinary_column(tmp_path):
    from decoy_engine.execution._errors import ExecutionError

    table = pa.table({"tod": pa.array([_UNALIGNED_NS], pa.time64("ns")), "age": [1]})
    cfg = single_table_config(tmp_path, table, transforms=[_LIMIT])
    with pytest.raises(ExecutionError) as exc:
        apply_table_transforms(cfg, "t", table)
    assert exc.value.code == reasons.runtime.FULL_FRAME_VALUE_UNREPRESENTABLE
    assert exc.value.column == "tod"
    assert "tod" not in str(exc.value)
