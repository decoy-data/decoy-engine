"""S3-M measurement worker (throwaway, never merged). Row-CMAC vs row-HMAC index draw, end to end.

  prepare --rows N --path P
  run     --rows N --source P --threads T --workdir D --out J [--keep]
  verify  --base BASE.parquet --cand CAND.parquet --calls CALLS.json

`run` is one `run_pipeline` call, Parquet to Parquet through a LazySource and a
ParquetTransactionalSink, three keyed columns: a pooled faker, a categorical and a date shift.
Candidate = DECOY_S3M_CMAC=1 in the environment. Evidence: per-column executed backend, count of
columns that did not run on the compiled companion, wall time, peak RSS.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import time
from pathlib import Path
from typing import Any

SEED = 20261206
TABLE = "t"
POOL = 10_000
CATS = ["free", "pro", "team"]
GROUP_ROWS = 1_048_576
MASK_KEY_NS = {"first": "s3m_first", "cat": "s3m_cat", "d": "s3m_d"}


def build_chunk(rng: Any, rows: int, base: int) -> Any:
    import numpy
    import pyarrow as pa

    ks = rng.integers(0, 10**9, size=rows, dtype=numpy.int64)
    days = rng.integers(0, 9000, size=rows, dtype=numpy.int64)
    dates = (numpy.datetime64("2000-01-01") + days.astype("timedelta64[D]")).astype(str)
    return pa.table(
        {
            "id": pa.array(range(base, base + rows), pa.int64()),
            "first": pa.array([f"n{v:09d}" for v in ks.tolist()], pa.string()),
            "cat": pa.array([f"c{v:09d}" for v in (ks // 7).tolist()], pa.string()),
            "d": pa.array(dates.tolist(), pa.string()),
        }
    )


def build_config(source_path: str) -> dict[str, Any]:
    from decoy_engine.config import PipelineConfig

    columns = [
        {"name": "id", "strategy": "passthrough"},
        {
            "name": "first",
            "strategy": "faker",
            "provider": "person_first_name",
            "deterministic": True,
            "namespace": MASK_KEY_NS["first"],
            "pool_size": POOL,
        },
        {
            "name": "cat",
            "strategy": "categorical",
            "deterministic": True,
            "namespace": MASK_KEY_NS["cat"],
            "provider_config": {"categories": CATS},
        },
        {
            "name": "d",
            "strategy": "date_shift",
            "namespace": MASK_KEY_NS["d"],
            "provider_config": {"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d"},
        },
    ]
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {TABLE: {"type": "file", "format": "parquet", "path": source_path}},
            "tables": [{"name": TABLE, "columns": columns}],
            "targets": {TABLE: {"type": "file", "format": "parquet", "path": "/dev/null"}},
        }
    ).model_dump()


def prepare(args: argparse.Namespace) -> int:
    import numpy
    import pyarrow.parquet as pq

    rng = numpy.random.default_rng(SEED)
    writer = None
    done = 0
    try:
        while done < args.rows:
            size = min(GROUP_ROWS, args.rows - done)
            table = build_chunk(rng, size, done)
            if writer is None:
                writer = pq.ParquetWriter(args.path, table.schema)
            writer.write_table(table, row_group_size=GROUP_ROWS)
            done += size
    finally:
        if writer is not None:
            writer.close()
    print(json.dumps({"path": args.path, "rows": args.rows}))
    return 0


def run(args: argparse.Namespace) -> int:
    import pyarrow.parquet as pq

    from decoy_engine.execution import run_pipeline
    from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
    from decoy_engine.execution.native import _index_ext
    from decoy_engine.execution.native._companion_status import native_companion_status
    from decoy_engine.keyprovider import SecretKeyProvider
    from decoy_engine.profile._readers import LazySource

    status = native_companion_status()
    # Record every index-kernel call (namespace, pool size, mask key) so verify can recompute draws.
    calls: list[dict[str, Any]] = []
    real = _index_ext._CompiledIndexKernel.derive_index_batch

    def spy(self: Any, values: Any, *, mask_key: Any, namespace: str, pool_size: int, **kw: Any) -> Any:
        entry: dict[str, Any] = {"ns": namespace, "pool": pool_size}
        if args.record_calls and len(calls) < 64:
            entry["key"] = bytes(mask_key).hex()
        calls.append(entry)
        return real(self, values, mask_key=mask_key, namespace=namespace, pool_size=pool_size, **kw)

    _index_ext._CompiledIndexKernel.derive_index_batch = spy  # type: ignore[method-assign]
    config = build_config(args.source)
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    staging = workdir / "out"
    sink = ParquetTransactionalSink(staging)
    started = time.perf_counter()
    result = run_pipeline(
        config,
        sources={TABLE: LazySource(Path(args.source))},
        sink=sink,
        engine_version="s3m",
        native_threads=args.threads,
        key_provider=SecretKeyProvider(secret=bytes.fromhex("a1b2c3d4e5f60718293a4b5c6d7e8f90" * 2), key_version="v1"),
    )
    sink.commit()
    wall_s = time.perf_counter() - started
    route = result.quality_metrics.get("chunked_route") or {}
    cols = {c["column"]: c["executed_backend"] for c in route.get("columns", [])}
    keyed = {k: cols.get(k) for k in ("first", "cat", "d")}
    from decoy_engine.execution._operator_registry import COMPILED_BACKENDS

    fallbacks = sum(1 for v in keyed.values() if v not in COMPILED_BACKENDS)
    out_path = sink.committed_table_path(TABLE)
    out_rows = pq.ParquetFile(out_path).metadata.num_rows
    evidence = {
        "wall_s": wall_s,
        "rows": args.rows,
        "out_rows": out_rows,
        "threads_requested": args.threads,
        "knee_env": os.environ.get("DECOY_NATIVE_MASK_THREAD_KNEE"),
        "cmac": os.environ.get("DECOY_S3M_CMAC") == "1",
        "companion": {"ok": status.ok, "reason": status.reason, "version": status.version},
        "native_admitted": route.get("native_admitted"),
        "reroute_reason": route.get("reroute_reason"),
        "backends": keyed,
        "fallbacks": fallbacks,
        "index_calls": len(calls),
        "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "columns": [k for k in cols],
    }
    Path(args.out).write_text(json.dumps(evidence, indent=1))
    if args.record_calls:
        Path(args.out + ".calls").write_text(json.dumps(calls))
    if args.keep:
        os.replace(out_path, args.keep)
    return 0


def verify(args: argparse.Namespace) -> int:
    """CMAC spot check on a small run: categorical and date_shift exactly, faker via pool lookup."""
    import datetime

    import pyarrow.parquet as pq
    from cryptography.hazmat.primitives.ciphers import algorithms
    from cryptography.hazmat.primitives.cmac import CMAC
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    from decoy_engine.determinism import derive_index
    from decoy_engine.generation.pool._canonicalize import _canonicalize_source

    src = pq.read_table(args.source).to_pydict()
    base = pq.read_table(args.base).to_pydict()
    cand = pq.read_table(args.cand).to_pydict()
    calls = json.loads(Path(args.calls).read_text())
    keys = {c["ns"]: bytes.fromhex(c["key"]) for c in calls if "key" in c}

    def cmac_idx(ns: str, value: str, pool: int) -> int:
        k = HKDF(
            algorithm=SHA256(),
            length=32,
            salt=b"decoy-engine/row-cmac/v1",
            info=len(ns.encode()).to_bytes(4, "big") + ns.encode(),
        ).derive(keys[ns])
        canon = _canonicalize_source(value)
        frame = (
            bytes([7])
            + len(ns.encode()).to_bytes(4, "big")
            + ns.encode()
            + len(canon).to_bytes(4, "big")
            + canon
        )
        c = CMAC(algorithms.AES(k))
        c.update(frame)
        return int.from_bytes(c.finalize()[:8], "big") % pool

    n = len(src["id"])
    report: dict[str, Any] = {"rows_checked": 0}
    first_n = min(1000, n)
    bad_cat = sum(
        cand["cat"][i] != CATS[cmac_idx(MASK_KEY_NS["cat"], src["cat"][i], len(CATS))]
        for i in range(first_n)
    )
    bad_d = 0
    for i in range(first_n):
        off = -30 + cmac_idx(MASK_KEY_NS["d"], src["d"][i], 61)
        want = (datetime.date.fromisoformat(src["d"][i]) + datetime.timedelta(days=off)).isoformat()
        bad_d += cand["d"][i] != want
    # faker: rebuild the pool from the HMAC run (pool[hmac_idx] = base value), then check every row
    # whose CMAC index the HMAC rows cover.
    pool: dict[int, str] = {}
    for i in range(n):
        h = derive_index(keys[MASK_KEY_NS["first"]], MASK_KEY_NS["first"], _canonicalize_source(src["first"][i]), pool_size=POOL)
        pool[h] = base["first"][i]
    checked = bad_f = 0
    for i in range(min(n, 20000)):
        idx = cmac_idx(MASK_KEY_NS["first"], src["first"][i], POOL)
        if idx in pool:
            checked += 1
            bad_f += cand["first"][i] != pool[idx]
    differs = sum(base["first"][i] != cand["first"][i] for i in range(first_n))
    report.update(
        rows_checked=first_n,
        cat_mismatch=bad_cat,
        date_mismatch=bad_d,
        faker_checked=checked,
        faker_mismatch=bad_f,
        faker_differs_from_hmac=differs,
        schema_equal=pq.read_schema(args.base).equals(pq.read_schema(args.cand)),
        rows_equal=len(base["id"]) == len(cand["id"]) == n,
    )
    report["pass"] = (
        bad_cat == 0
        and bad_d == 0
        and bad_f == 0
        and checked > 1000
        and report["schema_equal"]
        and report["rows_equal"]
    )
    Path(args.out).write_text(json.dumps(report, indent=1))
    print(json.dumps(report))
    return 0 if report["pass"] else 1


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="verb", required=True)
    a = sub.add_parser("prepare")
    a.add_argument("--rows", type=int, required=True)
    a.add_argument("--path", required=True)
    a.set_defaults(func=prepare)
    b = sub.add_parser("run")
    b.add_argument("--rows", type=int, required=True)
    b.add_argument("--source", required=True)
    b.add_argument("--threads", type=int, required=True)
    b.add_argument("--workdir", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--keep", default=None)
    b.add_argument("--record-calls", action="store_true")
    b.set_defaults(func=run)
    c = sub.add_parser("verify")
    c.add_argument("--source", required=True)
    c.add_argument("--base", required=True)
    c.add_argument("--cand", required=True)
    c.add_argument("--calls", required=True)
    c.add_argument("--out", required=True)
    c.set_defaults(func=verify)
    args = p.parse_args(argv)
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
