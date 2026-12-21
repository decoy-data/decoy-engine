"""Shared job builders for the E6b row-error tests: a code_set column that fails on a big integer,
a derived copy of it, and the run helpers over the stock adapter."""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.execution import ExecutionResult, PandasExecutionAdapter
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests._code_set_memo import customer_corpus

BIG = 2**53 + 1
FITS = 2**53 + 2  # a failed cell that already fits a nullable int64 column
NS = NamespaceRegistry(bindings=())


def code_col(tmp_path: Path, name: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "code_set",
        "provider_config": {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": customer_corpus(tmp_path, ["101", "102"], ["A", "A"]),
            "mode": "mask",
        },
        **extra,
    }


def derived_col(name: str, expression: str, **config: Any) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "derived",
        "provider_config": {"expression": expression, **config},
    }


def run_job(
    tmp_path: Path,
    columns: list[dict[str, Any]],
    table: pa.Table,
    *,
    compile_table: pa.Table | None = None,
    single: bool = False,
    adapter: PandasExecutionAdapter | None = None,
) -> ExecutionResult:
    """Compile `columns` over `compile_table` (default `table`) and run `table` through the adapter."""
    from tests.unit.execution import _c8_iii_c_support as sup
    from tests.unit.execution import _multi_table_support as mt

    cfg, _ = mt.build_job(tmp_path, {"t": (columns, compile_table or table)})
    plan, graph, _ns, registry = sup.compile_job(cfg)
    adapter = adapter or PandasExecutionAdapter()
    kw = {"registry": registry, "relationship_graph": graph, "namespace_registry": NS}
    if single:
        return adapter.run_single(plan, table, **kw)
    return adapter.run(plan, {"t": table}, **kw)


def table_bytes(table: pa.Table) -> bytes:
    """Every serialization of `table` a caller can take: the pickle and the IPC stream."""
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return pickle.dumps(table) + sink.getvalue().to_pybytes()


def holds_no_trace_of(blob: bytes, number: int) -> bool:
    """True when neither the decimal text nor the 8-byte little-endian form of `number` is in `blob`."""
    return str(number).encode() not in blob and number.to_bytes(8, "little") not in blob
