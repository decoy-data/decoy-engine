"""An undecodable `b"pandas"` footer: carried by `effective_meta`, refused by `checked_meta`.

pyarrow reads the footer as UTF-8 JSON and raises when it cannot. Every reader that must fail
where pyarrow fails (index discovery, output assembly, resident pricing) takes `checked_meta`,
which refuses with one fixed engine error. Conversion preparation takes `effective_meta` and
drops the footer. The 0xff byte below must never reach a message or a chained exception."""

from __future__ import annotations

import json

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine._pandas_meta import (
    arrow_columns,
    checked_meta,
    decode_pandas_blob,
    effective_meta,
    stored_index_fields,
)
from decoy_engine.execution.pipeline import resident_spec
from decoy_engine.internal.arrow_meta_prep import _label_free_meta
from decoy_engine.profile._declared_columns import _admitted_columns

_USABLE = {"columns": [], "index_columns": []}
_FIXED_TEXT = reasons.get("runtime", reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE).summary
UNDECODABLE = {
    "not_json": b"{not json",
    "utf16": json.dumps(_USABLE).encode("utf-16"),
    "invalid_utf8_byte": b'{"name":"\xff"}',
    "latin1_index_name": '{"columns":[],"index_columns":["\xe9"]}'.encode("latin-1"),
}


def _table(raw: bytes | None) -> pa.Table:
    table = pa.table({"x": [1]})
    return table if raw is None else table.replace_schema_metadata({b"pandas": raw})


def _chain(exc: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    cur: BaseException | None = exc
    while cur is not None and cur not in seen:
        seen.append(cur)
        cur = cur.__cause__ or cur.__context__
    return seen


def _assert_value_free(exc: BaseException) -> None:
    assert str(exc) == _FIXED_TEXT
    for link in _chain(exc):
        assert "0xff" not in str(link).lower() and "0xff" not in repr(link).lower()
    assert exc.__cause__ is None
    assert exc.__context__ is None


@pytest.mark.parametrize("raw", UNDECODABLE.values(), ids=UNDECODABLE)
def test_effective_meta_carries_the_undecodable_state(raw: bytes) -> None:
    meta = effective_meta(_table(raw).schema)
    assert meta.undecodable is True
    assert meta.blob is None
    assert meta.index_entries == ()
    assert meta.index_names == ()  # the property never re-decodes


def test_effective_meta_utf16_is_undecodable_though_json_loads_accepts_it() -> None:
    raw = UNDECODABLE["utf16"]
    assert json.loads(raw) == _USABLE
    assert decode_pandas_blob(_table(raw).schema) is None


@pytest.mark.parametrize("raw", [None, json.dumps(_USABLE).encode(), b'{"columns": 3}', b"[]"])
def test_decodable_or_absent_footers_are_not_undecodable(raw: bytes | None) -> None:
    schema = _table(raw).schema
    assert effective_meta(schema).undecodable is False
    assert checked_meta(schema).undecodable is False  # no refusal: unusable is not undecodable


@pytest.mark.parametrize("raw", UNDECODABLE.values(), ids=UNDECODABLE)
def test_checked_meta_refuses_with_a_fixed_value_free_error(raw: bytes) -> None:
    with pytest.raises(ExecutionError) as caught:
        checked_meta(_table(raw).schema)
    _assert_value_free(caught.value)


def test_resident_spec_refuses_an_unstripped_malformed_footer() -> None:
    with pytest.raises(ExecutionError) as caught:
        resident_spec(_table(b"{not json"))
    _assert_value_free(caught.value)


def test_arrow_columns_refuse_a_utf16_footer() -> None:
    with pytest.raises(ExecutionError) as caught:
        arrow_columns(_table(UNDECODABLE["utf16"]).schema)
    _assert_value_free(caught.value)


def test_arrow_columns_refuse_an_invalid_utf8_byte_without_the_byte() -> None:
    with pytest.raises(ExecutionError) as caught:
        arrow_columns(_table(UNDECODABLE["invalid_utf8_byte"]).schema)
    _assert_value_free(caught.value)


def test_stored_index_fields_refuse() -> None:
    with pytest.raises(ExecutionError):
        stored_index_fields(_table(b"{not json").schema)


def test_source_admission_message_is_pinned() -> None:
    """The profile source door reads the schema through `arrow_columns`."""
    with pytest.raises(ExecutionError) as caught:
        _admitted_columns(
            _table(UNDECODABLE["invalid_utf8_byte"]).schema, table="t", date_read=None
        )
    assert str(caught.value) == _FIXED_TEXT
    assert caught.value.message == _FIXED_TEXT
    _assert_value_free(caught.value)


@pytest.mark.parametrize("raw", UNDECODABLE.values(), ids=UNDECODABLE)
def test_conversion_preparation_still_drops_the_footer(raw: bytes) -> None:
    prepared = _label_free_meta(_table(raw))
    assert b"pandas" not in (prepared.schema.metadata or {})
