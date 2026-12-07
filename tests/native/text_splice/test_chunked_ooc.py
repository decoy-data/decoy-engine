"""TRS S1t: out-of-core consumers and FK staging carry chunked text results (AT-3 capacity).

A stub helper cuts today's output into aligned pieces. Each driver must store every piece, stage
the raw child keys at the same row offsets, and give the same tables and vault entries as a run
on the unsplit helper. `run_chain` gives the three drivers (resident rewrite pass, sink batch
route, sink reorder route); the vault fixture calls the reorder driver directly because the
route refuses a vault beside a sink.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.out_of_core import _mask, _text_mask_native, _text_redact_native
from decoy_engine.plan._types import SeedEnvelope, TableSeed
from tests.native._c6b_i_support import CORPUS
from tests.native.text_splice._chunked_support import (
    ChunkingHelper,
    ChunkingMaskHelper,
    attempt,
)
from tests.native.text_splice._ooc_fk_support import (
    expected_keys,
    expected_vault,
    reorder_run,
    rewrite_run,
)
from tests.parity._d1a_hash_data import (
    JOB_SEED,
    column_seed,
    run_chain,
)
from tests.parity._ooc_text_mask_data import tm_seed
from tests.parity._ooc_text_redact_data import (
    SOURCE,
    install_text_redact_gate,
    tr_seed,
)
from tests.parity.test_phase_d_d1a_hash_baseline import mode_kwargs

MODES = ["resident", "sink-batch", "sink-reorder"]
LONG_TOKEN = "[REDACTED-LONG-TOKEN]"


def _payload() -> pa.Table:
    return pa.table({"a": pa.array(SOURCE, pa.string())})


def _tables(run: Any) -> dict[str, pa.Table]:
    return run.tables


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("batch_rows", [None, 5])
def test_text_redact_pieces_give_the_unsplit_tables(
    mode: str, batch_rows: int | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeds = (("a", tr_seed(token=LONG_TOKEN)),)
    install_text_redact_gate(monkeypatch)
    plain = run_chain(_payload(), seeds, batch_rows=batch_rows, **mode_kwargs(mode, tmp_path / "p"))
    helper = ChunkingHelper(2)
    monkeypatch.setattr(_text_redact_native, "splice_text_redact", helper)
    split, error = attempt(
        run_chain, _payload(), seeds, batch_rows=batch_rows, **mode_kwargs(mode, tmp_path / "s")
    )
    assert error is None
    assert helper.calls  # the stub ran, so pieces reached the driver
    for name, table in _tables(plain).items():
        assert _tables(split)[name].equals(table, check_metadata=True), name


@pytest.mark.parametrize("mode", MODES)
def test_text_mask_pieces_give_the_unsplit_tables_ooc(
    mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeds = (("a", tm_seed(unmatched_span_policy="passthrough")),)
    payload = pa.table({"a": pa.array(list(CORPUS), pa.string())})
    install_text_redact_gate(monkeypatch)  # the text_mask plan reads the same companion gate
    plain = run_chain(payload, seeds, batch_rows=5, **mode_kwargs(mode, tmp_path / "p"))
    helper = ChunkingMaskHelper(2)
    monkeypatch.setattr(_text_mask_native, "native_text_mask", helper)
    split, error = attempt(
        run_chain, payload, seeds, batch_rows=5, **mode_kwargs(mode, tmp_path / "s")
    )
    assert error is None
    assert helper.calls
    for name, table in _tables(plain).items():
        assert _tables(split)[name].equals(table, check_metadata=True), name


# ---- aligned pieces -------------------------------------------------------------------------


def test_aligned_pieces_cut_the_raw_batch_at_the_masked_boundaries() -> None:
    raw = pa.record_batch({"a": pa.array(["w", "x", "y", "z"], pa.string())})
    masked_cols = pa.table({"a": pa.chunked_array([["1", "2"], ["3", "4"]], pa.string())})
    pairs = _mask.aligned_pieces(raw, masked_cols)
    assert [(r.to_pydict(), m.to_pydict()) for r, m in pairs] == [
        ({"a": ["w", "x"]}, {"a": ["1", "2"]}),
        ({"a": ["y", "z"]}, {"a": ["3", "4"]}),
    ]


def test_aligned_pieces_keep_a_single_batch_whole_and_an_empty_one() -> None:
    raw = pa.record_batch({"a": pa.array(["w", "x"], pa.string())})
    assert _mask.aligned_pieces(raw, raw) == [(raw, raw)]
    empty = pa.record_batch({"a": pa.array([], pa.string())})
    assert _mask.aligned_pieces(empty, empty) == [(empty, empty)]


def test_mask_batch_returns_one_batch_when_the_masked_text_is_one_piece() -> None:
    raw = pa.record_batch({"a": pa.array(["w", "x"], pa.string())})
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=JOB_SEED,
            per_table=(
                (
                    "t",
                    TableSeed(
                        per_column=(("a", column_seed("passthrough", namespace=None)),),
                        per_group=(),
                    ),
                ),
            ),
        )
    )
    out = _mask.mask_batch(plan, "t", raw)
    assert isinstance(out, pa.RecordBatch)


# ---- FK staging and the vault on the reorder driver -----------------------------------------


def _a_seed() -> Any:
    return tr_seed(token=LONG_TOKEN)


def test_the_reorder_driver_stores_and_stages_each_piece(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_text_redact_gate(monkeypatch)
    oracle, oracle_writer, oracle_stored, _ = reorder_run(tmp_path / "plain", _a_seed())
    assert oracle_stored == [4]
    helper = ChunkingHelper(2)
    monkeypatch.setattr(_text_redact_native, "splice_text_redact", helper)
    run, error = attempt(reorder_run, tmp_path / "split", _a_seed())
    assert error is None
    table, writer, stored, resolved = run
    assert helper.calls == [4]  # counted once for the original batch
    assert stored == [2, 2]  # both stored boundaries
    assert [k for piece in resolved for k in piece[0]] == expected_keys()
    assert [len(piece[0]) for piece in resolved] == [2, 2]
    assert table.equals(oracle)
    assert table.column("fk").to_pylist() == expected_keys()
    assert set(writer._entries) == set(oracle_writer._entries) == expected_vault()
    assert len(writer._entries) == 4


def test_the_rewrite_pass_joins_and_vaults_each_piece(monkeypatch: pytest.MonkeyPatch) -> None:
    install_text_redact_gate(monkeypatch)
    oracle, oracle_writer, oracle_joined = rewrite_run(monkeypatch, _a_seed())
    assert oracle_joined == [4]
    helper = ChunkingHelper(2)
    monkeypatch.setattr(_text_redact_native, "splice_text_redact", helper)
    run, error = attempt(rewrite_run, monkeypatch, _a_seed())
    assert error is None
    table, writer, joined = run
    assert helper.calls == [4]
    assert joined == [2, 2]
    assert table.equals(oracle)
    assert table.column("fk").to_pylist() == expected_keys()
    assert set(writer._entries) == set(oracle_writer._entries) == expected_vault()
