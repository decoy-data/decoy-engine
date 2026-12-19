"""F31: a failed transform never quotes the customer's expression.

The expression embeds literal data values. These tests reach the refusal through the
exported `apply_table_transforms`, plant a credential URL and an email as literals, and
check every place a caller can read text from the exception.
"""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine import apply_table_transforms, reasons
from decoy_engine.execution import _transforms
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


def test_non_boolean_filter_withholds_the_literal(tmp_path, monkeypatch):
    monkeypatch.setattr(_transforms, "_eval_clamped", lambda df, expression, *, label: 7)
    with pytest.raises(TransformError) as exc:
        _run(tmp_path, {"op": "filter", "expression": f"age + 0 > 0 or s == '{_URL}'"})
    assert exc.value.code == reasons.runtime.FILTER_EXPRESSION_NOT_BOOLEAN
    _assert_clean(exc.value)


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
