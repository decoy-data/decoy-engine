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
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import _mask, _text_mask_native, _text_redact_native
from decoy_engine.execution.out_of_core._payload_store import SpillPayloadStore
from decoy_engine.execution.out_of_core._route_policy import _edge_indexes, _table_order
from decoy_engine.execution.out_of_core._stream_driver import stream_table
from decoy_engine.execution.out_of_core._stream_join import StreamFkJoiner
from decoy_engine.kernel import hash_array
from decoy_engine.plan._types import SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from tests.native._c6b_i_support import CORPUS
from tests.native.text_splice._chunked_support import (
    ChunkingHelper,
    ChunkingMaskHelper,
    attempt,
)
from tests.parity._d1a_hash_data import (
    JOB_SEED,
    MASK_KEY,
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
from tests.unit.vault._support import vault_writer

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
    monkeypatch.setattr(_text_redact_native, "native_text_redact", helper)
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

KEYS = ["p2", "p0", "p3", "p1"]
TEXTS = ["mail a@b.com", "mail c@d.org", "call e@f.net", "see g@h.io"]
SECRETS = ["s-one", "s-two", "s-three", "s-four"]
VAULT_CONFIG = {
    "tables": [{"name": "t", "columns": [{"name": "v", "namespace": "vns", "vault": True}]}]
}


def _fk_plan() -> Any:
    tables = (
        ("up", TableSeed(per_column=(("pk", column_seed(namespace="ns_up")),), per_group=())),
        (
            "t",
            TableSeed(
                per_column=(
                    ("a", tr_seed(token=LONG_TOKEN)),
                    ("v", column_seed(namespace="vns")),
                    ("fk", column_seed("passthrough", namespace=None)),
                ),
                per_group=(),
            ),
        ),
    )
    return SimpleNamespace(seed_envelope=SeedEnvelope(job_seed=JOB_SEED, per_table=tables))


def _fk_graph() -> RelationshipGraph:
    edge = RelationshipEdge("up", ("pk",), "t", ("fk",), "ns_up", OrphanPolicy.PRESERVE)
    return RelationshipGraph(edges=(edge,), ordering=())


def _fk_sources() -> dict[str, pa.Table]:
    return {
        "up": pa.table({"pk": pa.array(sorted(KEYS), pa.string())}),
        "t": pa.table(
            {
                "a": pa.array(TEXTS, pa.string()),
                "v": pa.array(SECRETS, pa.string()),
                "fk": pa.array(KEYS, pa.string()),
            }
        ),
    }


def _expected_keys() -> list[str | None]:
    return hash_array(pa.array(KEYS, pa.string()), seed=MASK_KEY, namespace="ns_up").to_pylist()


def _expected_vault() -> set[tuple[str, str, str]]:
    masked = hash_array(pa.array(SECRETS, pa.string()), seed=MASK_KEY, namespace="vns")
    return {("vns", m, s) for m, s in zip(masked.to_pylist(), SECRETS, strict=True)}


def _reorder_run(tmp_path: Path) -> tuple[pa.Table, Any, list[int], list[list[Any]]]:
    plan, graph, sources = _fk_plan(), _fk_graph(), _fk_sources()
    incoming, outgoing = _edge_indexes(graph)
    writer = vault_writer(MASK_KEY)
    sink = ParquetTransactionalSink(tmp_path / "out")
    relations: dict[Any, Any] = {}
    stored: list[int] = []
    resolved: list[list[Any]] = []
    real_append, real_resolve = SpillPayloadStore.append, StreamFkJoiner.resolve_batch

    def append(self: Any, batch: pa.RecordBatch) -> None:
        if "a" in batch.schema.names:  # the child table's payload, not the parent's
            stored.append(batch.num_rows)
        real_append(self, batch)

    def resolve(self: Any, *args: Any, **kwargs: Any) -> Any:
        out = real_resolve(self, *args, **kwargs)
        resolved.append([a.to_pylist() for a in out] if isinstance(out, (list, tuple)) else out)
        return out

    SpillPayloadStore.append = append  # type: ignore[method-assign]
    StreamFkJoiner.resolve_batch = resolve  # type: ignore[method-assign]
    try:
        for name in _table_order(plan, graph, sources):
            stream_table(
                plan,
                name,
                sources[name],
                incoming_edges=tuple(incoming[name]),
                outgoing_edges=tuple(outgoing[name]),
                parent_relations=relations,
                temp_dir=tmp_path / "joins" / name,
                relation_dir=tmp_path / "relations" / name,
                staging_path=tmp_path / "staged" / name / "keys.parquet",
                memory_limit=None,
                batch_rows=4,
                run_bytes_cap=8 << 20,
                merge_fan_in=4,
                sink=sink,
                outputs={},
                warnings=[],
                mask_key=MASK_KEY,
                vault_writer=writer if name == "t" else None,
                vault_config=VAULT_CONFIG if name == "t" else None,
            )
        sink.commit()
    finally:
        SpillPayloadStore.append = real_append  # type: ignore[method-assign]
        StreamFkJoiner.resolve_batch = real_resolve  # type: ignore[method-assign]
    return pq.read_table(tmp_path / "out" / "t.parquet"), writer, stored, resolved


def test_the_reorder_driver_stores_and_stages_each_piece(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_text_redact_gate(monkeypatch)
    oracle, oracle_writer, oracle_stored, _ = _reorder_run(tmp_path / "plain")
    assert oracle_stored == [4]
    helper = ChunkingHelper(2)
    monkeypatch.setattr(_text_redact_native, "native_text_redact", helper)
    run, error = attempt(_reorder_run, tmp_path / "split")
    assert error is None
    table, writer, stored, resolved = run
    assert helper.calls == [4]  # counted once for the original batch
    assert stored == [2, 2]  # both stored boundaries
    assert [k for piece in resolved for k in piece[0]] == _expected_keys()
    assert [len(piece[0]) for piece in resolved] == [2, 2]
    assert table.equals(oracle)
    assert table.column("fk").to_pylist() == _expected_keys()
    assert set(writer._entries) == set(oracle_writer._entries) == _expected_vault()
    assert len(writer._entries) == 4


def _rewrite_run(monkeypatch: pytest.MonkeyPatch) -> tuple[pa.Table, Any, list[int]]:
    from decoy_engine.execution.out_of_core import run_fk_out_of_core
    from decoy_engine.execution.out_of_core._batch_join import ChildFkBatchJoiner
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

    joined: list[int] = []
    real_join = ChildFkBatchJoiner.join_batch

    def join(self: Any, out: pa.RecordBatch, **kwargs: Any) -> Any:
        joined.append(out.num_rows)
        return real_join(self, out, **kwargs)

    monkeypatch.setattr(ChildFkBatchJoiner, "join_batch", join)
    writer = vault_writer(MASK_KEY)
    result = run_fk_out_of_core(
        _fk_plan(),
        _fk_sources(),
        config=VAULT_CONFIG,
        registry=get_default_registry(),
        relationship_graph=_fk_graph(),
        vault_writer=writer,
        key_provider=THROWAWAY_KEY_PROVIDER,
        batch_rows=4,
    )
    return result.outputs["t"], writer, joined


def test_the_rewrite_pass_joins_and_vaults_each_piece(monkeypatch: pytest.MonkeyPatch) -> None:
    install_text_redact_gate(monkeypatch)
    oracle, oracle_writer, oracle_joined = _rewrite_run(monkeypatch)
    assert oracle_joined == [4]
    helper = ChunkingHelper(2)
    monkeypatch.setattr(_text_redact_native, "native_text_redact", helper)
    run, error = attempt(_rewrite_run, monkeypatch)
    assert error is None
    table, writer, joined = run
    assert helper.calls == [4]
    assert joined == [2, 2]
    assert table.equals(oracle)
    assert table.column("fk").to_pylist() == _expected_keys()
    assert set(writer._entries) == set(oracle_writer._entries) == _expected_vault()
