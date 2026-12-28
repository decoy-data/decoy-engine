"""`letter_case` on the native chunked route: the kernel draws slots and the cased pool is read.

In the companion-present directory because these cases drive the compiled companion.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import run_pipeline
from decoy_engine.contracts.letter_case import LETTER_CASES, apply_letter_case
from tests.acceptance.no_own_value._cases import native_pool_output
from tests.native._b8_support import run_one
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    key_provider,
    make_config,
    split,
)


@NEEDS_COMPANION
def test_the_native_route_delivers_the_whole_frame_cased_values(tmp_path: Path) -> None:
    columns = [
        {
            "name": word,
            "strategy": "faker",
            "provider": "person_last_name",
            "namespace": "last",
            "pool_size": 30,
            "provider_config": {"letter_case": word},
        }
        for word in LETTER_CASES
    ]
    values = [None if i % 9 == 4 else f"Source {i % 40}" for i in range(200)]
    table = pa.table({word: pa.array(values, pa.string()) for word in LETTER_CASES})
    native = native_pool_output(run_one(make_config(columns), split(table, 37)))
    cfg = make_config(columns)
    path = str(tmp_path / "in.parquet")
    pq.write_table(table, path)
    cfg["sources"][TABLE] = {"type": "file", "format": "parquet", "path": path}
    cfg["targets"][TABLE] = {"type": "file", "format": "parquet", "path": path + ".out"}
    whole = run_pipeline(
        cfg,
        {TABLE: table},
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        auto_chunk=False,
    ).outputs[TABLE]
    assert native.equals(whole)
    for word in LETTER_CASES:
        delivered = [v for v in native.column(word).to_pylist() if v is not None]
        assert delivered == [apply_letter_case(v, word) for v in delivered]
