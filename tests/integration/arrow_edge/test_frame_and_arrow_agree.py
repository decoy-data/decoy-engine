"""A frame converted once with the resolved schema holds the same Arrow data as direct
construction, and the run cannot tell the two apart.

The engine converts no frame itself: `_converted` is the recipe a caller at the API edge uses.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.source_schema import (
    SourceSchemaResolution,
    resolve_source_schema,
    typed_source_table,
)
from tests.acceptance._f06_support import INT64, column, config, run, write_csv

_BIG = 2**53 + 1
_WHEN = [datetime(2020, 1, 2, 3, 4, 5, tzinfo=UTC)] * 2 + [datetime(2021, 6, 7, tzinfo=UTC)]

# One row per source column: its config entry, three rows of values, and its frame dtype.
_COLUMNS: tuple[tuple[dict[str, Any], list[Any], str], ...] = (
    ({"name": "id", "strategy": "passthrough"}, [1, 2, 3], "int64"),
    (
        {"name": "who", "strategy": "hash", "namespace": "ns", "dtype": "string"},
        ["ann", None, "cy"],
        "object",
    ),
    (
        {"name": "amount", "strategy": "passthrough", "dtype": "decimal128(10, 2)"},
        [Decimal("1.50"), None, Decimal("-20.25")],
        "object",
    ),
    (
        {"name": "day", "strategy": "passthrough", "dtype": "date32"},
        [date(2020, 2, 29), None, date(1999, 12, 31)],
        "object",
    ),
    ({"name": "at", "strategy": "passthrough"}, _WHEN, "datetime64[ns, UTC]"),
    ({"name": "big", "strategy": "passthrough"}, [_BIG, 0, 2**64 - 1], "uint64"),
    ({"name": "note", "strategy": "passthrough", "dtype": "string"}, [None] * 3, "object"),
)


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {entry["name"]: pd.Series(values, dtype=dtype) for entry, values, dtype in _COLUMNS}
    )


def _zero_row_schema(frame: pd.DataFrame) -> pa.Schema:
    return pa.Schema.from_pandas(frame.iloc[:0], preserve_index=False)


def _converted(frame: pd.DataFrame, resolved: pa.Schema) -> pa.Table:
    table = pa.Table.from_pandas(frame, schema=resolved, preserve_index=False, safe=True)
    metadata = dict(table.schema.metadata or {})
    metadata.pop(b"pandas", None)
    return table.replace_schema_metadata(metadata or None)


def _resolved(columns: Sequence[dict[str, Any]], frame: pd.DataFrame) -> pa.Schema:
    resolution = resolve_source_schema(columns, _zero_row_schema(frame))
    assert resolution.schema is not None, resolution.unresolved
    return resolution.schema


def _config(tmp_path: Path, table: pa.Table) -> dict[str, Any]:
    source = str(tmp_path / "t.parquet")
    pq.write_table(table, source)
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": source, "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "out.parquet"), "format": "parquet"}
        },
        "tables": [{"name": "t", "columns": [entry for entry, _, _ in _COLUMNS]}],
    }
    return PipelineConfig.model_validate(config).model_dump()


def _ipc_bytes(table: pa.Table) -> bytes:
    combined = table.combine_chunks()
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, combined.schema) as writer:
        writer.write_table(combined)
    return sink.getvalue().to_pybytes()


def _parquet_bytes(table: pa.Table) -> bytes:
    sink = pa.BufferOutputStream()
    pq.write_table(table.combine_chunks(), sink)
    return sink.getvalue().to_pybytes()


@pytest.mark.parametrize(
    "cells",
    [["a", "b"], [1, 2], ["a", 2.5], [None, None]],
    ids=["text", "ints", "mixed", "all-null"],
)
def test_cells_do_not_change_the_resolved_schema(cells: list[Any]) -> None:
    columns = [{"name": "v", "dtype": "string"}, {"name": "n"}]

    def frame(values: list[Any]) -> pd.DataFrame:
        return pd.DataFrame({"v": pd.Series(values, dtype="object"), "n": [1, 2]})

    baseline = _zero_row_schema(frame(["x", "y"]))
    other = _zero_row_schema(frame(cells))

    assert other.equals(baseline, check_metadata=True)
    expected = SourceSchemaResolution(pa.schema([("v", pa.string()), ("n", pa.int64())]), ())
    assert resolve_source_schema(columns, other) == expected


def test_a_categorical_takes_its_type_from_its_categories() -> None:
    frame = pd.DataFrame({"c": pd.Categorical(["a", "b"])})

    assert pa.types.is_dictionary(_resolved([{"name": "c"}], frame).field("c").type)
    assert _resolved([{"name": "c"}], frame).field("c").type.value_type == pa.string()
    # The one case where the zero-row call reads values (the categories), so a caller wraps it.
    with pytest.raises(pa.ArrowException):
        _zero_row_schema(pd.DataFrame({"c": pd.Categorical([1, "X"])}))


def _both_builds(when: list[datetime | None]) -> tuple[pa.Table, pa.Table]:
    """The frame-converted table and the same values built directly, in three chunks."""
    values = {entry["name"]: cells for entry, cells, _ in _COLUMNS} | {"at": when}
    frame = _frame().assign(at=pd.Series(when, dtype="datetime64[ns, UTC]"))
    resolved = _resolved([entry for entry, _, _ in _COLUMNS], frame)
    direct = pa.table(values, schema=resolved)
    by_hand = pa.concat_tables([direct.slice(row, 1) for row in range(3)])
    assert by_hand.column("id").num_chunks == 3
    return _converted(frame, resolved), by_hand


def _outputs(
    tmp_path: Path, tables: Sequence[pa.Table], mode: Literal["auto", "full_frame"]
) -> list[pa.Table]:
    config = _config(tmp_path, tables[-1])
    return [
        run_pipeline(config, {"t": table}, engine_version="0.1.0", execution_mode=mode).outputs["t"]
        for table in tables
    ]


@pytest.mark.parametrize("mode", ["auto", "full_frame"])
def test_frame_built_and_hand_built_tables_agree(
    tmp_path: Path, mode: Literal["auto", "full_frame"]
) -> None:
    from_frame, by_hand = _both_builds(_WHEN)

    assert from_frame.equals(by_hand, check_metadata=True)

    first, second = _outputs(tmp_path, [from_frame, by_hand], mode)

    assert first.equals(second, check_metadata=True)
    assert _ipc_bytes(first) == _ipc_bytes(second)
    assert first.column("who").to_pylist() != by_hand.column("who").to_pylist()


@pytest.mark.parametrize("mode", ["auto", "full_frame"])
def test_a_null_timestamp_agrees_by_value(
    tmp_path: Path, mode: Literal["auto", "full_frame"]
) -> None:
    # No IPC byte check: Arrow leaves a null slot's bytes undefined, and a converted frame can
    # keep pandas' filler there. The same holds for timedelta64, float32/64, nullable Int64 and
    # Float64, and category columns. The written file bytes do not depend on it.
    from_frame, by_hand = _both_builds([_WHEN[0], None, _WHEN[2]])

    assert from_frame.equals(by_hand, check_metadata=True)

    first, second = _outputs(tmp_path, [from_frame, by_hand], mode)

    assert first.equals(second, check_metadata=True)
    assert first.column("at").null_count == 1
    assert _parquet_bytes(first) == _parquet_bytes(second)


def test_mixed_object_column_fails_closed_under_a_declared_type() -> None:
    frame = pd.DataFrame({"v": pd.Series(["a", 3], dtype="object")})
    resolved = _resolved([{"name": "v", "dtype": "string"}], frame)

    with pytest.raises(pa.ArrowTypeError):
        _converted(frame, resolved)


@pytest.mark.parametrize("mode", ["auto", "full_frame"])
def test_a_contracted_column_with_a_dtype_runs_and_parses(
    tmp_path: Path, mode: Literal["auto", "full_frame"]
) -> None:
    entry = column("n", logical_type="integer", parse_format=INT64, dtype="int64")
    source = write_csv(tmp_path / "people.csv", ["n"], [["5"], ["6"]])
    frame = pd.DataFrame({"n": pd.Series(["5", "6"], dtype="object")})
    untyped = pa.table({"n": pa.nulls(2)})
    tables = [
        (_converted(frame, _resolved([entry], frame)), [5, 6]),
        (typed_source_table(untyped, _resolved([entry], frame)), [None, None]),
    ]

    for table, parsed in tables:
        result = run(config([entry], source_path=source), {"people": table}, execution_mode=mode)

        assert result.outputs["people"].column("n").to_pylist() == parsed


def test_arrow_out_round_trips_types(tmp_path: Path) -> None:
    frame = _frame()
    table = _converted(frame, _resolved([entry for entry, _, _ in _COLUMNS], frame))

    output = run_pipeline(_config(tmp_path, table), {"t": table}, engine_version="0.1.0").outputs[
        "t"
    ]

    kept = ["amount", "day", "at", "big", "note"]
    assert [output.schema.field(name).type for name in kept] == [
        pa.decimal128(10, 2),
        pa.date32(),
        pa.timestamp("ns", tz="UTC"),
        pa.uint64(),
        pa.string(),
    ]
    for name in kept:
        assert output.column(name).to_pylist() == table.column(name).to_pylist(), name
    assert output.column("big")[0].as_py() == _BIG
