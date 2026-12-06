"""One FK child with a text column and a vaulted column, run through the out-of-core drivers.

Shared by the stub-helper cases (S1t) and the real-helper capacity cases (S2b). `a_seed` is the
text column's seed (text_redact or text_mask), so one fixture serves both strategies. The child
has an incoming FK with four distinct raw keys and a separate vaulted column with four distinct
values, so a run shows both stored boundaries, the resolved keys and the vault pairs.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution.out_of_core._payload_store import SpillPayloadStore
from decoy_engine.execution.out_of_core._route_policy import _edge_indexes, _table_order
from decoy_engine.execution.out_of_core._stream_driver import stream_table
from decoy_engine.execution.out_of_core._stream_join import StreamFkJoiner
from decoy_engine.kernel import hash_array
from decoy_engine.plan._types import SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from tests.parity._d1a_hash_data import JOB_SEED, MASK_KEY, column_seed
from tests.unit.vault._support import vault_writer

KEYS = ["p2", "p0", "p3", "p1"]
TEXTS = ["mail a@b.com", "mail c@d.org", "call e@f.net", "see g@h.io"]
SECRETS = ["s-one", "s-two", "s-three", "s-four"]
VAULT_CONFIG = {
    "tables": [{"name": "t", "columns": [{"name": "v", "namespace": "vns", "vault": True}]}]
}


def fk_plan(a_seed: Any) -> Any:
    tables = (
        ("up", TableSeed(per_column=(("pk", column_seed(namespace="ns_up")),), per_group=())),
        (
            "t",
            TableSeed(
                per_column=(
                    ("a", a_seed),
                    ("v", column_seed(namespace="vns")),
                    ("fk", column_seed("passthrough", namespace=None)),
                ),
                per_group=(),
            ),
        ),
    )
    return SimpleNamespace(seed_envelope=SeedEnvelope(job_seed=JOB_SEED, per_table=tables))


def fk_graph() -> RelationshipGraph:
    edge = RelationshipEdge("up", ("pk",), "t", ("fk",), "ns_up", OrphanPolicy.PRESERVE)
    return RelationshipGraph(edges=(edge,), ordering=())


def fk_sources(texts: list[str] = TEXTS) -> dict[str, pa.Table]:
    return {
        "up": pa.table({"pk": pa.array(sorted(KEYS), pa.string())}),
        "t": pa.table(
            {
                "a": pa.array(texts, pa.string()),
                "v": pa.array(SECRETS, pa.string()),
                "fk": pa.array(KEYS, pa.string()),
            }
        ),
    }


def expected_keys() -> list[str | None]:
    return hash_array(pa.array(KEYS, pa.string()), seed=MASK_KEY, namespace="ns_up").to_pylist()


def expected_vault() -> set[tuple[str, str, str]]:
    masked = hash_array(pa.array(SECRETS, pa.string()), seed=MASK_KEY, namespace="vns")
    return {("vns", m, s) for m, s in zip(masked.to_pylist(), SECRETS, strict=True)}


def reorder_run(
    tmp_path: Path, a_seed: Any, texts: list[str] = TEXTS
) -> tuple[pa.Table, Any, list[int], list[list[Any]]]:
    plan, graph, sources = fk_plan(a_seed), fk_graph(), fk_sources(texts)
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


def rewrite_run(
    monkeypatch: pytest.MonkeyPatch, a_seed: Any, texts: list[str] = TEXTS
) -> tuple[pa.Table, Any, list[int]]:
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
        fk_plan(a_seed),
        fk_sources(texts),
        config=VAULT_CONFIG,
        registry=get_default_registry(),
        relationship_graph=fk_graph(),
        vault_writer=writer,
        key_provider=THROWAWAY_KEY_PROVIDER,
        batch_rows=4,
    )
    return result.outputs["t"], writer, joined
