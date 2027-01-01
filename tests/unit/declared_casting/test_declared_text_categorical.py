"""A categorical (dictionary) column of strings is text: a declared type reads it as it reads the
same strings in a plain text column. All values are made up."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine._arrow_types import holds_text
from tests.native._declared_casting_support import CASES, both


# A typed date cannot be hashed, so that pair is not a case.
_PAIRS = [
    (logical, strategy)
    for logical in CASES
    for strategy in ("passthrough", "hash")
    if (logical, strategy) != ("date", "hash")
]


@pytest.mark.parametrize(("logical", "strategy"), _PAIRS)
@pytest.mark.parametrize("source", ["resident", "lazy"])
@pytest.mark.parametrize("lane", ["full_frame", "chunked"])
def test_a_categorical_column_reads_like_its_plain_text_twin(
    tmp_path: Path, logical: str, strategy: str, source: str, lane: str
) -> None:
    plain, categorical = both(tmp_path, logical, strategy, source, lane)

    assert categorical == plain
    assert any(value is not None for value in categorical[1])


@pytest.mark.parametrize("writer", ["pyarrow", "pandas"])
def test_a_written_categorical_never_has_a_missing_value_in_its_dictionary(
    tmp_path: Path, writer: str
) -> None:
    cells = ["a", None, "b", "a"]
    path = tmp_path / "t.parquet"
    if writer == "pyarrow":
        pq.write_table(pa.table({"x": pa.array(cells).dictionary_encode()}), path)
    else:
        pd.DataFrame({"x": pd.Categorical(cells)}).to_parquet(path, index=False)
    read = pq.read_table(path).column("x")

    assert pa.types.is_dictionary(read.type)
    assert all(chunk.dictionary.null_count == 0 for chunk in read.chunks)
    assert read.null_count == 1


@pytest.mark.parametrize(
    ("kind", "is_text_column"),
    [
        (pa.string(), True),
        (pa.large_string(), True),
        (pa.dictionary(pa.int32(), pa.string()), True),
        (pa.dictionary(pa.int32(), pa.large_string()), True),
        (pa.dictionary(pa.int32(), pa.int64()), False),
        (pa.dictionary(pa.int32(), pa.binary()), False),
        (pa.int64(), False),
    ],
)
def test_text_is_plain_or_dictionary_encoded_text(kind: pa.DataType, is_text_column: bool) -> None:
    assert holds_text(kind) is is_text_column
