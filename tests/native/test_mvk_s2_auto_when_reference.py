"""MASK-VALUE-KEYED S2 round cap: auto-chunking and the chunk guard share one `when` reference rule.

A value-keyed categorical under `when: p == 1` over a non-null int64 `p` used to qualify for
auto-chunking (the planner accepted an integer reference with a known zero null count) and then
fail on the first chunk (the guard holds references to text). The guard now owns the rule, the
planner consults it, and the job runs whole-frame.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa

from tests.native._chunked_entry_support import passthrough
from tests.native.test_c8_iii_b_numeric_refs import TABLE, _auto, _full, _setup, _table
from tests.native.test_c8_iii_d2_native_positional_when import pos_cat


def test_a_non_null_int_reference_runs_whole_frame_and_equals_the_forced_whole_frame_run(
    tmp_path: Path,
) -> None:
    source = _table({"p": pa.array([0, 1] * 13, type=pa.int64())})
    columns = [pos_cat("s", deterministic=True, when="p == 1"), passthrough("p")]
    cfg, resident, oracle = _setup(tmp_path, columns, source, "resident")

    whole = _full(cfg, oracle)
    auto = _auto(cfg, resident)  # 26 rows, threshold 5: eligible to chunk

    assert whole.quality_metrics["auto_chunk"]["mode"] == "full_frame"
    assert auto.quality_metrics["auto_chunk"]["mode"] == "full_frame"
    assert auto.outputs[TABLE].equals(whole.outputs[TABLE])
    # The predicate selected some rows, so the equality is not two untouched copies.
    masked = auto.outputs[TABLE].column("s").to_pylist()
    assert masked != source.column("s").to_pylist()
