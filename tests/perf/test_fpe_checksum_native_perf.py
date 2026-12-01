"""FPE-CHECKSUM-NATIVE S2b performance gate (performance.md), predeclared in the plan.

Run explicitly (`pytest -m benchmark tests/perf/test_fpe_checksum_native_perf.py -s`) on a box
with the abi-4 companion. It is an acceptance gate, not part of the default loop. Native and
oracle each run in their own process, so peak RSS is per mode.

Predeclared acceptance, set from the plan's expectation "close to the non-checksum 0.8 s per
120,000 rows" and the audit's 39.8 s oracle figure:
- the native 120,000-row probe stays under 5 s per run (a 6x margin on 0.8 s);
- native output is byte-identical to the oracle's at 120,000 rows;
- native is at least 5x faster than the oracle at 120,000 rows;
- native peak RSS stays within 110% of the oracle's.
The 1,000,000-row native run records wall time and peak RSS; its oracle counterpart takes minutes,
so the plan's "before" figure for it comes from `python -m tests.perf._fpe_checksum_bench
--mode oracle --rows 1000000` run once by path.
"""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError
from decoy_engine.execution.native._fpe_ext import load_compiled_fpe_kernel

REPO = Path(__file__).parents[2]
NATIVE_PROBE_CEILING_SECONDS = 5.0
MIN_SPEEDUP = 5.0
RSS_RATIO_CEILING = 1.10


def _companion_loads() -> bool:
    try:
        load_compiled_fpe_kernel()
    except CryptoExtensionUnavailableError:
        return False
    return True


def _run(mode: str, rows: int, rounds: int = 3) -> dict[str, Any]:
    env = {**os.environ, "PYTHONPATH": f"{REPO / 'src'}{os.pathsep}{REPO}"}
    done = subprocess.run(  # noqa: S603 - fixed argv: this interpreter running our own module
        [
            sys.executable,
            "-m",
            "tests.perf._fpe_checksum_bench",
            "--mode",
            mode,
            "--rows",
            str(rows),
            "--rounds",
            str(rounds),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.benchmark
@pytest.mark.skipif(not _companion_loads(), reason="needs the abi-4 companion")
def test_native_checksum_fpe_beats_the_oracle_within_the_memory_envelope() -> None:
    native = _run("native", 120_000)
    oracle = _run("oracle", 120_000)
    million = _run("native", 1_000_000)
    report = json.dumps(
        {"native_120k": native, "oracle_120k": oracle, "native_1m": million}, indent=2
    )
    print(report)
    assert native["output_digest"] == oracle["output_digest"], "native and oracle outputs differ"
    assert max(native["wall_seconds"]) < NATIVE_PROBE_CEILING_SECONDS
    assert statistics.median(oracle["wall_seconds"]) >= MIN_SPEEDUP * statistics.median(
        native["wall_seconds"]
    )
    assert native["peak_rss_mib"] <= oracle["peak_rss_mib"] * RSS_RATIO_CEILING
