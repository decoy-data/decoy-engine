"""One clean record per writable kind, for the export parity rows (X17) and the kind guard (G1).

The builders are deterministic, so the golden lines in ``export_parity/`` stay valid. They
were captured on the base engine with ``tests/unit/records/_capture_export_parity.py``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from decoy_engine import records
from tests.unit.records._helpers import (
    PRODUCER,
    T0,
    corpus,
    evidence_corpus,
    make,
    raw_of,
    sample_payload,
    seal,
)

PARITY = Path(__file__).resolve().parent / "export_parity"
_RUN_RESULT_DIR = (
    Path(__file__).resolve().parents[2] / "integration" / "compat_corpus" / "run_result"
)
# What today's writer accepts, and the same document as an older writer stored it.
RUN_RESULT_CORPUS = _RUN_RESULT_DIR / "run-result-v1-current.json"
RUN_RESULT_HISTORICAL = _RUN_RESULT_DIR / "run-result-v1.json"
DEV_VERSION = "0.4.0.dev3+g1a2b3c"


def evidence_record() -> dict[str, Any]:
    """The evidence corpus as an old cli-local-1 record stored (``data\\out\\ledger.txt``) with a fixed-width pad."""
    payload = evidence_corpus("evidence-cli-local-1.json")
    payload["output_fingerprints"]["ledger"]["layout"]["columns"][0]["pad"] = " "
    raw = raw_of(make("evidence", payload))
    # The golden line was captured when the writer stamped cli-local-1; the record stays that old
    # envelope, so the parity row also covers the read-alias export path.
    raw["payload_schema"] = "cli-local-1"
    raw["payload"]["schema_version"] = "cli-local-1"
    return seal(raw)


def scan_set_record() -> dict[str, Any]:
    """The scan-set corpus read from a TSV file."""
    payload = corpus("scan-set-v1-core.json")
    descriptor = payload["tables"][0]["descriptor"]
    descriptor.update(path="/work/data/claims.tsv", delimiter="\t")
    return raw_of(make("scan-set", payload))


def run_result_record() -> dict[str, Any]:
    """A sealed run-result from a development build, with no sample marker.

    The historical corpus document keeps the native state it was written with (`pandas`),
    which the current writer refuses, so the record is made with today's word and re-sealed as stored."""
    payload = json.loads(RUN_RESULT_CORPUS.read_text(encoding="utf-8"))
    payload["producer"]["cli_version"] = DEV_VERSION
    producer = {**PRODUCER, "version": DEV_VERSION}
    stored = json.loads(RUN_RESULT_HISTORICAL.read_text(encoding="utf-8"))["route"]["native"][
        "state"
    ]
    assert stored == "pandas"
    raw = raw_of(make("run-result", payload, producer=producer))
    raw["payload"]["route"]["native"]["state"] = stored
    return seal(raw)


def sample_run_record() -> dict[str, Any]:
    return raw_of(make("sample-run", sample_payload()))


BUILDERS: dict[str, Callable[[], dict[str, Any]]] = {
    "evidence": evidence_record,
    "run-result": run_result_record,
    "sample-run": sample_run_record,
    "scan-set": scan_set_record,
}


def export(recs: list[dict[str, Any]], **kw: Any) -> list[bytes]:
    return list(records.export_lines(recs, producer=PRODUCER, exported_at=T0, **kw))
