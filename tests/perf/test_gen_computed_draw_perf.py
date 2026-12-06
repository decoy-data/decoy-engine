"""GEN-NONFAKER-DRAWS S3 (AT-10): the generate-side uuid4 draw runs at or under 100 ns per row.

Run explicitly (`pytest -m benchmark tests/perf/test_gen_computed_draw_perf.py -s`) on a Linux
node. Best of seven passes over 1,000,000 rows in 65,536-row batches.
"""

from __future__ import annotations

import time

import pytest

from decoy_engine.generation.stream._computed_draw import open_faker_type_stream
from decoy_engine.generators.derivation import GenDeriveContext, with_table

ROWS = 1_000_000
BATCH = 65_536
CEILING_NS_PER_ROW = 100


@pytest.mark.benchmark
def test_uuid4_draw_stays_under_the_per_row_ceiling() -> None:
    col = {"name": "v", "type": "faker", "faker_type": "uuid4"}
    ctx = GenDeriveContext.for_column(
        derive_key=None, column_config=with_table(col, "t"), fallback_seed=7
    )
    stream = open_faker_type_stream(col, ctx, numeric=False, provider_snapshot=None)
    assert stream is not None
    best = float("inf")
    for _ in range(7):
        start = time.perf_counter()
        for offset in range(0, ROWS, BATCH):
            stream.next_array(offset, min(BATCH, ROWS - offset))
        best = min(best, time.perf_counter() - start)
    assert best / ROWS * 1e9 <= CEILING_NS_PER_ROW
