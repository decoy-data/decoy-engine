"""PF-1: a dictionary with unsigned 64-bit indices is refused on every pyarrow.

pyarrow 24 raised `ArrowTypeError` while converting such a column to pandas, so the source read
refused it with a coded, value-free error. pyarrow 26 converts it, which would turn a refusal into a
silent acceptance for the same input. The conversion boundary now owns the refusal.
"""

from __future__ import annotations

from typing import NoReturn

import pyarrow as pa
import pytest

from decoy_engine.internal.pandas_compat import arrow_to_frame, arrow_to_series


class _RefusedError(Exception):
    def __init__(self, column: str | None) -> None:
        super().__init__("refused")
        self.column = column


def _refuse(column: str | None) -> NoReturn:
    raise _RefusedError(column) from None


def _dictionary(index_type: pa.DataType) -> pa.Array:
    return pa.DictionaryArray.from_arrays(pa.array([0, 1, None], index_type), pa.array(["a", "b"]))


def test_a_table_with_a_uint64_dictionary_names_the_column() -> None:
    table = pa.table({"ok": [1, 2, 3], "x": _dictionary(pa.uint64())})
    with pytest.raises(_RefusedError) as caught:
        arrow_to_frame(table, on_unrepresentable=_refuse)
    assert caught.value.column == "x"


def test_a_uint64_dictionary_series_is_refused() -> None:
    with pytest.raises(_RefusedError) as caught:
        arrow_to_series(_dictionary(pa.uint64()), on_unrepresentable=_refuse, name="x")
    assert caught.value.column == "x"


@pytest.mark.parametrize("index_type", [pa.int8(), pa.int32(), pa.uint8(), pa.uint32()])
def test_other_index_types_still_convert(index_type: pa.DataType) -> None:
    frame = arrow_to_frame(pa.table({"x": _dictionary(index_type)}), on_unrepresentable=_refuse)
    assert list(frame["x"].astype(object).where(frame["x"].notna(), None)) == ["a", "b", None]
