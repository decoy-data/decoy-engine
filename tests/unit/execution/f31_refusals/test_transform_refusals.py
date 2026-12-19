"""F31: a failed transform never quotes the customer's expression.

The expression embeds literal data values. These tests reach the refusal through the
exported `apply_table_transforms`, plant a credential URL and an email as literals, and
check every place a caller can read text from the exception.
"""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine import apply_table_transforms, reasons
from decoy_engine.execution._transforms import TransformError
from tests.unit.execution._transform_testkit import single_table_config

_URL = "https://u:F31PASSWORD@example.invalid/x"
_EMAIL = "f31.customer@example.invalid"
_MARKERS = ("F31PASSWORD", _URL, _EMAIL, "f31.customer")


def _table() -> pa.Table:
    return pa.table({"age": pa.array([1, 2, 3], pa.int64()), "s": ["x", "y", "z"]})


def _texts(exc: BaseException) -> list[str]:
    texts = [str(exc), repr(exc), *(str(a) for a in exc.args)]
    texts += [str(v) for v in vars(exc).values()]
    return texts


def _assert_clean(exc: BaseException) -> None:
    for text in _texts(exc):
        for marker in _MARKERS:
            assert marker not in text
    assert exc.__cause__ is None
    assert exc.__context__ is None


def _run(tmp_path, transform):
    table = _table()
    cfg = single_table_config(tmp_path, table, transforms=[transform])
    return apply_table_transforms(cfg, "t", table)


@pytest.mark.parametrize("literal", [_URL, _EMAIL])
def test_filter_on_missing_column_withholds_the_literal(tmp_path, literal):
    with pytest.raises(TransformError) as exc:
        _run(tmp_path, {"op": "filter", "expression": f"missing_col == '{literal}'"})
    assert exc.value.code == reasons.runtime.FILTER_EXPRESSION_ERROR
    _assert_clean(exc.value)


@pytest.mark.parametrize("literal", [_URL, _EMAIL])
def test_failed_derive_withholds_the_literal(tmp_path, literal):
    with pytest.raises(TransformError) as exc:
        _run(
            tmp_path,
            {"op": "derive", "column": "d", "expression": f"missing_col == '{literal}'"},
        )
    assert exc.value.code == reasons.runtime.DERIVE_EXPRESSION_ERROR
    _assert_clean(exc.value)
    assert "'d'" in str(exc.value)


def test_non_boolean_filter_withholds_the_literal(tmp_path):
    # `age + 731942` is a real numeric Series, so the evaluator itself returns a non-boolean.
    with pytest.raises(TransformError) as exc:
        _run(tmp_path, {"op": "filter", "expression": "age + 731942"})
    assert exc.value.code == reasons.runtime.FILTER_EXPRESSION_NOT_BOOLEAN
    _assert_clean(exc.value)
    assert "731942" not in str(exc.value)


def test_fallback_warning_is_logged_as_a_fixed_diagnostic(caplog):
    import warnings

    import pandas as pd

    from decoy_engine.execution import _transforms

    class _Fake(pd.DataFrame):
        def eval(self, expression, **kwargs):
            warnings.warn(f"fell back on {expression}", RuntimeWarning, stacklevel=1)
            return 1

    with caplog.at_level("WARNING", logger=_transforms.__name__):
        _transforms._eval_clamped(_Fake({"a": [1]}), f"a == '{_URL}'", label="filter")
    rendered = [r.getMessage() for r in caplog.records]
    assert rendered == ["transform filter: numexpr fell back to the python engine"]


def test_the_exception_text_is_a_function_of_code_and_column():
    for expr_code in (
        reasons.runtime.FILTER_EXPRESSION_ERROR,
        reasons.runtime.FILTER_EXPRESSION_NOT_BOOLEAN,
        reasons.runtime.DERIVE_EXPRESSION_ERROR,
    ):
        err = TransformError(expr_code, column="d")
        _assert_clean(err)
        assert err.code == expr_code and err.column == "d"
        assert err.message == str(err) and err.args == (str(err),)
        assert reasons.catalog_summary("runtime", expr_code) in err.message


def test_derive_result_conversion_failure_chains_nothing(tmp_path, monkeypatch):
    """Arrow's own error text can describe the rejected value, so the refusal carries no chain."""
    real = pa.array

    def fail_on_derived(values, *args, **kwargs):
        if kwargs.get("from_pandas"):
            raise pa.ArrowInvalid(f"could not convert {_EMAIL}")
        return real(values, *args, **kwargs)

    monkeypatch.setattr(pa, "array", fail_on_derived)
    with pytest.raises(TransformError) as exc:
        _run(tmp_path, {"op": "derive", "column": "d", "expression": "age + 1"})
    assert exc.value.code == reasons.runtime.DERIVE_RESULT_NOT_CONVERTIBLE
    _assert_clean(exc.value)


def test_f31_boundary_regression_derive_length_mismatch(tmp_path):
    """`unique()` returns an array shorter than the frame; pandas rejects the assignment with a
    ValueError that quotes the lengths. The refusal is coded and carries none of it."""
    table = pa.table({"age": pa.array([7, 7, 8], pa.int64())})
    cfg = single_table_config(
        tmp_path, table, transforms=[{"op": "derive", "column": "d", "expression": "age.unique()"}]
    )
    with pytest.raises(TransformError) as exc:
        apply_table_transforms(cfg, "t", table)
    assert exc.value.code == "derive_result_length_mismatch"
    _assert_clean(exc.value)
    assert exc.value.args == (str(exc.value),)
