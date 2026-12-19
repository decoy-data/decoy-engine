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


@pytest.mark.parametrize(
    "code",
    [
        reasons.runtime.FILTER_EXPRESSION_ERROR,
        reasons.runtime.FILTER_EXPRESSION_NOT_BOOLEAN,
        reasons.runtime.DERIVE_EXPRESSION_ERROR,
    ],
)
def test_the_exception_refuses_to_store_text_for_an_expression_code(code):
    err = TransformError(code, f"expression {_URL!r} failed")
    _assert_clean(err)
    assert err.code == code and err.message == str(err) and err.args == (str(err),)
    assert err.message == reasons.catalog_summary("runtime", code)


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
