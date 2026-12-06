"""TRS S2b: the out-of-core capacity case with the real helper (AT-3 capacity, rev 9.2 D10, N5).

S1t ran the drivers with a stub that cuts pieces after the call. Here the real helper makes the
split itself: a lowered `_arrow_types._OFFSET_LIMIT` plus one expanding declined (non-ASCII) row
makes the scatter cut the output into several pieces. Each driver must store every piece, stage
the raw child keys at the same row offsets, resolve the FK keys in row order and give the same
tables and vault pairs as a run on the unsplit output. Both strategies run through the same
fixtures. Without a companion that has `text_span_splice` every case skips.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native._text_redact_kernel import load_text_span_splice
from decoy_engine.execution.out_of_core import _text_mask_native, _text_redact_native
from tests.native.text_splice._chunked_support import attempt, ceiling, chunks_of, payload_bytes
from tests.native.text_splice._ooc_fk_support import (
    expected_keys,
    expected_vault,
    reorder_run,
    rewrite_run,
)
from tests.parity._d1a_hash_data import run_chain
from tests.parity._ooc_text_mask_data import tm_seed
from tests.parity._ooc_text_redact_data import install_text_redact_gate, tr_seed
from tests.parity.test_phase_d_d1a_hash_baseline import mode_kwargs

pytestmark = pytest.mark.skipif(
    load_text_span_splice() is None, reason="companion without text_span_splice"
)

LONG_TOKEN = "[REDACTED-LONG-TOKEN]"
# Row 1 is non-ASCII, so Rust declines it and Python repairs it: 13 bytes in, 27 bytes out.
TEXTS = ["mail a@b.com", "café c@d.org", "call e@f.net", "see g@h.io"]
CEILING = 30  # below the 4-row output (106 bytes), above any one row (27 bytes at most)
STRATEGIES = ["text_redact", "text_mask"]
MODES = ["resident", "sink-batch", "sink-reorder"]


def a_seed(strategy: str) -> Any:
    if strategy == "text_redact":
        return tr_seed(token=LONG_TOKEN)
    return tm_seed(
        detectors=["email"],
        per_detector_strategy={"email": "redact"},
        unmatched_span_policy="passthrough",
        token=LONG_TOKEN,
    )


class PieceRecorder:
    """Runs the real helper and records its call sizes and the row count of each output piece."""

    def __init__(self, strategy: str, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[int] = []
        self.pieces: list[list[int]] = []
        self.sizes: list[list[int]] = []
        module, name = (
            (_text_redact_native, "splice_text_redact")
            if strategy == "text_redact"
            else (_text_mask_native, "native_text_mask")
        )
        self._real = getattr(module, name)
        monkeypatch.setattr(module, name, self)

    def __call__(self, array: Any, **kwargs: Any) -> Any:
        self.calls.append(len(array))
        result = self._real(array, **kwargs)
        self.pieces.append([len(c) for c in chunks_of(result[0])])
        self.sizes.append([payload_bytes(c) for c in chunks_of(result[0])])
        return result


@pytest.fixture(params=STRATEGIES)
def strategy(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    install_text_redact_gate(monkeypatch)
    return str(request.param)


def test_the_reorder_driver_stores_and_stages_each_real_piece(
    strategy: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed = a_seed(strategy)
    oracle, oracle_writer, oracle_stored, _ = reorder_run(tmp_path / "plain", seed, TEXTS)
    assert oracle_stored == [4]
    recorder = PieceRecorder(strategy, monkeypatch)
    ceiling(monkeypatch, CEILING)
    run, error = attempt(reorder_run, tmp_path / "split", seed, TEXTS)
    assert error is None
    table, writer, stored, resolved = run
    assert recorder.calls == [4]  # counted once for the original batch
    (pieces,) = recorder.pieces
    assert len(pieces) > 1 and sum(pieces) == 4  # the real scatter made the split
    assert pieces == [1, 1, 1, 1]  # the rows are 26, 27, 26, 26 bytes against a 30-byte ceiling
    assert all(size <= CEILING for size in recorder.sizes[0])
    assert stored == pieces  # every piece reached the spill store
    assert [len(piece[0]) for piece in resolved] == pieces
    assert [k for piece in resolved for k in piece[0]] == expected_keys()  # FK order
    assert table.equals(oracle)
    assert table.column("fk").to_pylist() == expected_keys()
    assert set(writer._entries) == set(oracle_writer._entries) == expected_vault()
    assert len(writer._entries) == 4


def test_the_rewrite_pass_joins_and_vaults_each_real_piece(
    strategy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed = a_seed(strategy)
    oracle, oracle_writer, oracle_joined = rewrite_run(monkeypatch, seed, TEXTS)
    assert oracle_joined == [4]
    recorder = PieceRecorder(strategy, monkeypatch)
    ceiling(monkeypatch, CEILING)
    run, error = attempt(rewrite_run, monkeypatch, seed, TEXTS)
    assert error is None
    table, writer, joined = run
    assert recorder.calls == [4]
    (pieces,) = recorder.pieces
    assert pieces == [1, 1, 1, 1]
    assert all(size <= CEILING for size in recorder.sizes[0])
    assert joined == pieces
    assert table.equals(oracle)
    assert table.column("fk").to_pylist() == expected_keys()
    assert set(writer._entries) == set(oracle_writer._entries) == expected_vault()


@pytest.mark.parametrize("mode", MODES)
def test_the_three_drivers_give_the_unsplit_tables_with_the_real_helper(
    strategy: str, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeds = (("a", a_seed(strategy)),)
    payload = pa.table({"a": pa.array(TEXTS * 2, pa.string())})
    plain = run_chain(payload, seeds, batch_rows=4, **mode_kwargs(mode, tmp_path / "p"))
    recorder = PieceRecorder(strategy, monkeypatch)
    ceiling(monkeypatch, CEILING)
    split, error = attempt(
        run_chain, payload, seeds, batch_rows=4, **mode_kwargs(mode, tmp_path / "s")
    )
    assert error is None
    assert recorder.calls and all(len(p) > 1 for p in recorder.pieces)
    assert all(size <= CEILING for sizes in recorder.sizes for size in sizes)
    for name, table in plain.tables.items():
        assert split.tables[name].equals(table, check_metadata=True), name
