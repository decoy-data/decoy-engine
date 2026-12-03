"""Cross-process determinism fingerprint (TH-2.2 / P1-5a).

The in-process determinism check (`check_determinism` in `_determinism.py`)
calls `run_pipeline` twice inside the SAME Python process
(`_runner.run_pipeline_twice`), so both calls share one PYTHONHASHSEED. Any
nondeterminism that depends on dict/set iteration order under hash
randomization -- the classic silent Python nondeterminism bug class -- is
invisible to that check: both calls see the identical seed and therefore
agree with each other even if a DIFFERENT process (a different hash seed)
would produce different output. That gap only resurfaces later, across CI
runs, when someone happens to notice a nightly diff.

This module gives that gap a mechanical, always-on check: a stable SHA-256
fingerprint of each job's masked output tables (schema + data), compared
against a committed golden fingerprint per job
(`testflight/golden_fingerprints.json`). A mismatch means the SAME seeded
pipeline config produced DIFFERENT output in a DIFFERENT process -- exactly
the cross-process nondeterminism class the in-process double-run cannot see.

Updating the golden file is a deliberate, reviewable action
(`python scripts/test_flight.py --update-fingerprints`), never an automatic
overwrite -- a silent auto-update would defeat the point of a golden check.
A first-time-missing golden file is reported as a NOTE, not a failure, so
adding a new job does not require touching this file by hand before its
first green run; running --update-fingerprints once records it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa

# Tests redirect this module attribute; no environment variable can move it.
GOLDEN_PATH = Path(__file__).parent / "golden_fingerprints.json"

# Data-only digests live in the same file under "<job>.data" keys, beside the combined digest.
DATA_SUFFIX = ".data"


def fingerprint_outputs(outputs: dict[str, pa.Table]) -> str:
    """Return a stable SHA-256 hex digest of a job's output tables.

    Canonicalizes each table's arrow schema (str) and data (to_pydict()) into
    one JSON document, sorted by table name and by json.dumps(sort_keys=True),
    so the digest depends only on CONTENT -- not on this process's dict/table
    iteration order -- while still catching any content or schema difference
    across processes (a hash-seed-dependent ordering bug would change the
    canonicalized JSON and therefore the digest).

    Args:
        outputs: dict[table_name, pa.Table], e.g. ExecutionResult.outputs.

    Returns:
        64-character lowercase hex SHA-256 digest.
    """
    parts: dict[str, Any] = {}
    for name in sorted(outputs):
        tbl = outputs[name]
        parts[name] = {"schema": str(tbl.schema), "data": tbl.to_pydict()}
    return _canonical_digest(parts)


def _canonical_digest(payload: Any) -> str:
    """SHA-256 hex of the sorted-key JSON encoding (default=str) of `payload`."""
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _normalize_numbers(value: Any) -> Any:
    """Make equal numbers encode alike: an integral float becomes the int.

    Lossless: a non-integral float, NaN or infinity is left as it is, so
    only values that are numerically equal share an encoding. Without this a
    double-to-int64 cast (7.0 -> 7) would read as a value change.
    """
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, list):
        return [_normalize_numbers(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalize_numbers(v) for k, v in value.items()}
    return value


def data_only_digest(outputs: dict[str, pa.Table]) -> str:
    """Return a SHA-256 hex digest of a job's output VALUES only (no schema).

    Hashes `to_pydict()` per table, so a type-only change (for example an
    all-null column cast from null to string) leaves it fixed while any cell
    change moves it. It lets a re-record of the combined digest prove that
    no value changed.
    """
    parts = {name: _normalize_numbers(outputs[name].to_pydict()) for name in sorted(outputs)}
    return _canonical_digest(parts)


def _load_raw() -> dict[str, str]:
    if not GOLDEN_PATH.exists():
        return {}
    loaded: dict[str, str] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return loaded


def load_golden() -> dict[str, str]:
    """Load the committed golden fingerprint map (job_name -> sha256 hex).

    Returns an empty dict (not an error) when the file does not exist yet --
    callers report that as a bootstrap NOTE, not a suite failure. Data-only
    entries are excluded; see `load_golden_data`.
    """
    return {k: v for k, v in _load_raw().items() if not k.endswith(DATA_SUFFIX)}


def load_golden_data() -> dict[str, str]:
    """Load the recorded data-only digests (job_name -> sha256 hex)."""
    return {k[: -len(DATA_SUFFIX)]: v for k, v in _load_raw().items() if k.endswith(DATA_SUFFIX)}


def write_golden(fingerprints: dict[str, str], data_digests: dict[str, str] | None = None) -> None:
    """Write the golden map (combined plus data-only digests), sorted for a stable diff."""
    merged = dict(fingerprints)
    for job, digest in (data_digests or {}).items():
        merged[job + DATA_SUFFIX] = digest
    GOLDEN_PATH.write_text(
        json.dumps(dict(sorted(merged.items())), indent=2) + "\n",
        encoding="utf-8",
    )


def check_data_digests(current: dict[str, str], golden_data: dict[str, str]) -> list[str]:
    """Return one message per job whose data-only digest differs from the record.

    Jobs with no recorded data digest are skipped (first recording). Messages
    carry job names only, never values.
    """
    return [
        f"{job}: data-only digest changed. The output VALUES differ from the record, "
        f"so this is not a type-only change and the golden was not rewritten."
        for job, digest in sorted(current.items())
        if job in golden_data and golden_data[job] != digest
    ]


def check_fingerprints(current: dict[str, str], golden: dict[str, str]) -> list[str]:
    """Return human-readable problem messages; empty list means all match.

    A job present in `current` but absent from `golden` is reported (a new
    job needs its fingerprint recorded via --update-fingerprints), not
    silently accepted -- a missing golden entry must not read as a pass.

    Args:
        current: job_name -> fingerprint computed by THIS run.
        golden: job_name -> fingerprint committed by a PRIOR (necessarily
            different) process invocation.

    Returns:
        List of mismatch/missing-entry messages, one per problem job.
    """
    problems: list[str] = []
    for job_name, fp in sorted(current.items()):
        golden_fp = golden.get(job_name)
        if golden_fp is None:
            problems.append(
                f"{job_name}: no golden fingerprint on record. Run "
                f"'python scripts/test_flight.py --update-fingerprints' to record one "
                f"deliberately, after confirming this run's output is correct."
            )
        elif golden_fp != fp:
            problems.append(
                f"{job_name}: cross-process fingerprint drift. golden={golden_fp} "
                f"current={fp}. The SAME seeded config produced DIFFERENT output in "
                f"a DIFFERENT process -- e.g. a PYTHONHASHSEED-dependent dict/set "
                f"iteration-order bug that the in-process double-run cannot see. If "
                f"this drift is an intentional fixture/engine change, re-run with "
                f"--update-fingerprints after confirming the new output is correct."
            )
    return problems


def coverage_problems(
    golden: dict[str, str],
    golden_data: dict[str, str],
    current: dict[str, str],
    current_data: dict[str, str],
) -> list[str]:
    """Jobs already on record that this run did not fingerprint (failed or missing).

    A re-record must not drop a job's recorded digests, so every job in the
    golden needs a fresh combined and data digest.
    """
    return [
        f"{job}: no fresh digest from this run, so its recorded entry would be lost."
        for job in sorted(set(golden) | set(golden_data))
        if job not in current or job not in current_data
    ]


def missing_data_jobs(
    golden: dict[str, str], golden_data: dict[str, str], current: dict[str, str]
) -> list[str]:
    """Jobs with a combined golden but no recorded data digest yet."""
    return sorted(j for j in current if j in golden and j not in golden_data)
