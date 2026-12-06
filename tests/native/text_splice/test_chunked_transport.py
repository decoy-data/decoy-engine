"""TRS S1t: the in-memory consumers carry chunked text results (AT-3 capacity and admission).

No byte changes. A stub helper returns aligned multi-piece output (`ChunkingHelper`), and each
consumer must hand the pieces on without combining them into one 32-bit-offset array. Byte
parity comes from running today's helper through the same seams. The ceiling is lowered with
`_OFFSET_LIMIT`, the one limit the consumers read.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import _arrow_types
from decoy_engine.execution import _sequential_native_ops as seq_ops
from decoy_engine.execution import _unified_slice_admission as admission
from decoy_engine.execution.native import _operator_step
from decoy_engine.execution.native._operator_params import TextRedactParams
from decoy_engine.execution.native._operator_step import run_kernel_step, run_kernel_step_masked
from decoy_engine.execution.physical._shadow_assembly import assemble_column
from tests.native.text_splice._chunked_support import (
    REAL_TEXT_REDACT,
    ChunkingHelper,
    attempt,
    ceiling,
    chunks_of,
    cut,
    payload_bytes,
)
from tests.physical.test_unified_slice_admission import _build, _cheap_ok, _profile_and_plan

TOKEN = "<X>"
PARAMS = TextRedactParams(detectors=None, token=TOKEN, label_token=False)
LIMIT = 30

CHUNKS = [
    ["mail a@b.com now", None, "plain one"],
    ["x c@d.org y", "keep e@f.net"],
    ["g@h.io", "", "tail i@j.com end"],
]
SOURCE_VALUES = [v for chunk in CHUNKS for v in chunk]
MASK = [True, True, False, True, False, True, False, True]


def _chunked(chunks: list[list[str | None]]) -> pa.ChunkedArray:
    return pa.chunked_array([pa.array(c, pa.string()) for c in chunks], type=pa.string())


def _expected(values: list[str | None], mask: list[bool], token: str = TOKEN) -> list[str | None]:
    chosen = pa.array([v for v, m in zip(values, mask, strict=True) if m], pa.string())
    redacted = iter(
        REAL_TEXT_REDACT(chosen, detectors=None, token=token, label_token=False).to_pylist()
    )
    return [next(redacted) if m else v for v, m in zip(values, mask, strict=True)]


def _masked(source: Any, mask: list[bool], params: TextRedactParams = PARAMS) -> Any:
    return attempt(
        run_kernel_step_masked,
        params,
        source,
        pa.array(mask),
        mask_key=None,
        native_threads=None,
    )


def test_the_step_hands_back_the_helper_pieces(monkeypatch: pytest.MonkeyPatch) -> None:
    # Characterization: the step already passes the helper's result through untouched.
    monkeypatch.setattr(_operator_step, "splice_text_redact", ChunkingHelper(2))
    result = run_kernel_step(
        PARAMS, pa.array(SOURCE_VALUES, pa.string()), mask_key=None, native_threads=None
    )
    assert isinstance(result.out, pa.ChunkedArray)
    assert result.out.num_chunks == 4
    assert result.out.to_pylist() == _expected(SOURCE_VALUES, [True] * len(SOURCE_VALUES))


@pytest.mark.parametrize("piece_rows", [1, 2, 100])
def test_a_when_gate_scatters_pieces_over_aligned_source_chunks(
    monkeypatch: pytest.MonkeyPatch, piece_rows: int
) -> None:
    ceiling(monkeypatch, LIMIT)
    monkeypatch.setattr(_operator_step, "splice_text_redact", ChunkingHelper(piece_rows))
    result, error = _masked(_chunked(CHUNKS), MASK)
    assert error is None
    out = result.out
    assert isinstance(out, pa.ChunkedArray)
    assert out.type == pa.string()
    assert out.to_pylist() == _expected(SOURCE_VALUES, MASK)
    assert out.num_chunks > 1
    assert all(payload_bytes(c) <= LIMIT for c in out.chunks)


def test_a_when_gate_sizes_pieces_by_replacements_plus_retained_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two emails expand from 7 to 21 bytes around a retained row: 21 + 4 fits, the third row does not.
    long_token = "[REDACTED:LONG-TOKEN]"
    values = ["a@b.com", "keep", "c@d.org"]
    mask = [True, False, True]
    ceiling(monkeypatch, LIMIT)
    params = TextRedactParams(detectors=None, token=long_token, label_token=False)
    result, error = _masked(pa.array(values, pa.string()), mask, params)
    assert error is None
    assert result.out.to_pylist() == _expected(values, mask, long_token)
    assert [payload_bytes(c) for c in chunks_of(result.out)] == [25, 21]


def test_a_row_larger_than_the_ceiling_takes_its_own_piece(monkeypatch: pytest.MonkeyPatch) -> None:
    token = "T" * 40
    values = ["a@b.com", "c@d.org"]
    ceiling(monkeypatch, LIMIT)
    params = TextRedactParams(detectors=None, token=token, label_token=False)
    result, error = _masked(pa.array(values, pa.string()), [True, True], params)
    assert error is None
    assert result.out.to_pylist() == [token, token]
    assert [len(c) for c in chunks_of(result.out)] == [1, 1]


def test_a_when_gate_with_no_selected_row_returns_the_source_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _chunked(CHUNKS)
    result, error = _masked(source, [False] * len(SOURCE_VALUES))
    assert error is None
    assert result.ran is False
    assert result.out.to_pylist() == SOURCE_VALUES
    assert isinstance(result.out, pa.Array)  # the text fits, so it is one array as before
    # Over the ceiling the source chunks stay separate: nothing combines them.
    ceiling(monkeypatch, LIMIT)
    result, error = _masked(source, [False] * len(SOURCE_VALUES))
    assert error is None
    assert isinstance(result.out, pa.ChunkedArray)
    assert result.out.num_chunks == source.num_chunks


def test_a_when_gate_over_one_array_keeps_unselected_nulls_and_order() -> None:
    values = [None, "a@b.com", None, "keep c@d.org", "e@f.net"]
    mask = [False, True, True, False, True]
    result, error = _masked(pa.array(values, pa.string()), mask)
    assert error is None
    assert result.out.to_pylist() == _expected(values, mask)


# ---- unified assembly -----------------------------------------------------------------------


def _parts() -> tuple[list[Any], list[str | None]]:
    first = cut(pa.array(["aaaaaaaaaa", "b", None, "cc"], pa.string()), 2)
    second = pa.array(["dddddddddd", "e"], pa.string())
    third = cut(pa.array(["f", None, "ggggggggg"], pa.string()), 1)
    flat = ["aaaaaaaaaa", "b", None, "cc", "dddddddddd", "e", "f", None, "ggggggggg"]
    return [first, second, third], flat


def test_assembly_keeps_chunks_when_the_total_exceeds_the_ceiling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ceiling(monkeypatch, 20)
    parts, flat = _parts()
    out, error = attempt(assemble_column, "text_redact", parts)
    assert error is None
    assert isinstance(out, pa.ChunkedArray)
    assert out.to_pylist() == flat
    assert out.num_chunks == 2 + 1 + 3
    assert out.type == pa.string()


def test_assembly_returns_one_array_when_the_total_fits() -> None:
    parts, flat = _parts()
    out, error = attempt(assemble_column, "text_redact", parts)
    assert error is None
    assert isinstance(out, pa.Array)
    assert out.to_pylist() == flat


def test_assembly_keeps_the_empty_and_all_null_schema_rules() -> None:
    nulls, error = attempt(
        assemble_column, "text_redact", [cut(pa.array([None, None], pa.string()), 1)]
    )
    assert error is None
    assert nulls.type == pa.null()
    assert len(nulls) == 2
    empty, error = attempt(assemble_column, "text_redact", [cut(pa.array([], pa.string()), 1)])
    assert error is None
    assert empty.type == pa.null()
    assert len(empty) == 0


# ---- unified admission ----------------------------------------------------------------------


def test_the_comparison_seam_accepts_other_chunk_boundaries_and_refuses_drift() -> None:
    left = _chunked([["a", "b"], ["c", None]])
    assert _arrow_types.columns_equal(left, _chunked([["a"], ["b", "c", None]]))
    assert not _arrow_types.columns_equal(left, _chunked([["a", "b"], ["c", "d"]]))
    assert not _arrow_types.columns_equal(left, left.cast(pa.large_string()))


def test_admission_compares_both_logical_columns_without_combining_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[type, type]] = []
    real = admission.columns_equal

    def spy(resident: Any, rebuilt: Any) -> bool:
        seen.append((type(resident), type(rebuilt)))
        return bool(real(resident, rebuilt))

    monkeypatch.setattr(admission, "columns_equal", spy)
    source = pa.table({"c": _chunked([["a", "b", None], ["c", "d"], ["e"]])})
    config, source = _build(tmp_path, [{"name": "c", "strategy": "redact"}], source)
    profile, _ = _profile_and_plan(config, source)
    assert isinstance(_cheap_ok(config, profile, source), admission.CheapCandidate)
    assert seen == [(pa.ChunkedArray, pa.ChunkedArray)]


# ---- sequential -----------------------------------------------------------------------------


def test_the_sequential_result_carries_the_helper_pieces(monkeypatch: pytest.MonkeyPatch) -> None:
    # Characterization: the sequential seam reads the result with `.to_pylist()`, chunked or not.
    monkeypatch.setattr(seq_ops, "splice_text_redact", ChunkingHelper(2))
    values = pa.array(SOURCE_VALUES, pa.string())
    result = seq_ops._text_redact_apply(None, values, seq_ops.TextRedactCall(None, TOKEN, False))
    assert isinstance(result.values, pa.ChunkedArray)
    assert result.values.to_pylist() == _expected(SOURCE_VALUES, [True] * len(SOURCE_VALUES))


def test_a_zero_chunk_column_keeps_its_type_through_assembly_and_an_idle_gate() -> None:
    empty = pa.chunked_array([], type=pa.string())
    out, error = attempt(assemble_column, "text_redact", [empty])
    assert error is None
    assert out.type == pa.null()
    result, error = _masked(empty, [])
    assert error is None
    assert result.ran is False
    assert result.out.type == pa.string()
    assert len(result.out) == 0


def test_the_capacity_check_counts_the_bytes_behind_null_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A null row can sit over a nonempty span; concatenation copies it, so it counts.
    struct = pa.StructArray.from_arrays(
        [pa.array(["abc", "def"], pa.string())], names=["s"], mask=pa.array([False, True])
    )
    values = struct.flatten()[0]
    assert values.to_pylist() == ["abc", None]
    ceiling(monkeypatch, 8)  # 6 logical bytes in two parts, 12 in their spans
    out, error = attempt(_arrow_types.join_text_parts, [values, values])
    assert error is None
    assert isinstance(out, pa.ChunkedArray)


def test_the_capacity_check_reads_only_the_offsets_when_the_buffer_has_extra_bytes() -> None:
    import struct

    offsets = pa.py_buffer(struct.pack("=ii", 0, 1) + b"!")
    one = pa.Array.from_buffers(pa.string(), 1, [None, offsets, pa.py_buffer(b"x")])
    one.validate(full=True)
    out, error = attempt(_arrow_types.join_text_parts, [one])
    assert error is None
    assert out.to_pylist() == ["x"]
