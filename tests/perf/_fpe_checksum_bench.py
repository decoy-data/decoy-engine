"""Benchmark for checksum-mode fpe (FPE-CHECKSUM-NATIVE S2b): one mode per process.

Workload: one string `fpe` column of valid NPI identifiers (`checksum: npi`, digits charset),
run through `run_pipeline` on one table. `native` takes the unified slice (the compiled kernel);
`oracle` is the pinned pandas route (`full_frame`, no auto chunking, unified slice off) that the
audit measured at 39.8 s per 120,000 rows. Each mode runs in its own process so peak RSS belongs to that mode.

`python -m tests.perf._fpe_checksum_bench --mode native|oracle --rows N [--rounds R]` prints one
JSON object: per-round wall seconds, peak RSS and a digest of the masked column.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import tempfile
import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import RunTuning

SEED = 20261130


def _config(tmp: Path, source: Path) -> dict[str, Any]:
    from decoy_engine.config import PipelineConfig
    from tests._declared_schema import declare_rest

    column = {
        "name": "c",
        "strategy": "fpe",
        "namespace": "people.npi",
        "provider_config": {"charset": "digits", "checksum": "npi"},
    }
    raw = {
        "version": 2,
        "global_settings": {"seed": SEED},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(source)}},
        "targets": {"t": {"type": "file", "format": "parquet", "path": str(tmp / "t.out.parquet")}},
        "tables": [{"name": "t", "columns": [column]}],
    }
    return PipelineConfig.model_validate(declare_rest(raw)).model_dump()


def _peak_rss_mib() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KiB on Linux


def run(mode: str, rows: int, rounds: int) -> dict[str, Any]:
    from decoy_engine.execution import run_pipeline
    from decoy_engine.keyprovider import SecretKeyProvider
    from tests.parity.native._fpe_checksum_ids import valid_ids

    ids = valid_ids("npi", rows)
    walls: list[float] = []
    digest = ""
    with tempfile.TemporaryDirectory() as raw_tmp:
        tmp = Path(raw_tmp)
        source = tmp / "t.parquet"
        pq.write_table(pa.table({"c": pa.array(ids, type=pa.string())}), source)
        config = _config(tmp, source)
        provider = SecretKeyProvider(secret=bytes(range(32)), key_version="v1")
        for _ in range(rounds):
            table = pq.read_table(source)
            start = time.perf_counter()
            # The oracle is the pinned pandas route; any other setting lets an eligible column
            # reach the compiled kernel through the chunked or sequential routes.
            route: dict[str, Any] = (
                {} if mode == "native" else {"execution_mode": "full_frame", "auto_chunk": False}
            )
            result = run_pipeline(
                config,
                {"t": table},
                engine_version="fpe-checksum-bench",
                key_provider=provider,
                tuning=RunTuning(unified_slice=mode == "native"),
                **route,
            )
            walls.append(time.perf_counter() - start)
            masked = result.outputs["t"].column("c").to_pylist()
            digest = hashlib.sha256("\x1f".join(masked).encode()).hexdigest()
    return {
        "mode": mode,
        "rows": rows,
        "wall_seconds": walls,
        "peak_rss_mib": round(_peak_rss_mib(), 1),
        "output_digest": digest,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["native", "oracle"], required=True)
    parser.add_argument("--rows", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(run(args.mode, args.rows, args.rounds)))


if __name__ == "__main__":
    main()
