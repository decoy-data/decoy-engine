"""N8: a read keeps the proven type of a gated nested write (EXACT-PRODUCED-INTS E3).

A gated write proves the complete nested column. A later node that only reads it must not lose
that type: the final frame supplies the values and the proof supplies the Arrow type. Values are
synthetic. The `test_n8_parent_` tests need no new symbol, so they run on the parent commit.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
from decoy_engine.execution.work_order.exact_outputs import ExactOutputs
from tests.unit.execution.work_order.test_exact_outputs import op

U64 = 2**64 - 1
_NAMED_READ: dict[str, Any] = {"writes": frozenset({"d"}), "named_reads": frozenset({"c"})}


def _proved_then_read(proven: pa.Array, cells: list[Any], later: dict[str, Any]) -> pa.Table:
    """The store-to-assembler handoff of a gated write of `c` followed by a node doing `later`."""
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), len(proven))
    store.record_column("t", "c", pa.chunked_array([proven]))
    store.end_node()
    store.begin_node(op(**later), len(proven))
    store.end_node()
    column = pd.Series(cells, dtype=object)
    frame = pd.DataFrame({"c": column, "d": [0] * len(cells)})
    source = pa.table({"c": pa.array([[1]] * len(cells), proven.type), "d": [0] * len(cells)})
    return table_from_pandas_keeping_source_types(
        frame,
        source,
        set(),
        arrow_columns=store.take_arrow_columns("t", source, frame.columns),
    )


def test_n8_parent_a_read_keeps_the_unsigned_maximum_beside_a_null_child_and_a_null_row() -> None:
    cells = [[U64, None], [5], None]
    proven = pa.array(cells, pa.list_(pa.uint64()))
    out = _proved_then_read(proven, cells, _NAMED_READ).column("c")
    values = out.to_pylist()
    assert out.type == pa.list_(pa.uint64())
    assert values == [[U64, None], [5], None]
    assert type(values[0][0]) is int
    assert [v is None for v in values] == [False, False, True]
    assert [v is None for v in values[0]] == [False, True]


def test_n8_parent_a_read_keeps_a_narrow_width() -> None:
    cells = [[7, None], [5], None]
    proven = pa.array(cells, pa.list_(pa.int32()))
    out = _proved_then_read(proven, cells, _NAMED_READ).column("c")
    assert out.type == pa.list_(pa.int32())
    assert out.to_pylist() == [[7, None], [5], None]
