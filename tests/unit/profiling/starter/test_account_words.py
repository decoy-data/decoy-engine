"""An account column of words is not a record number, from a file to the starter and the checks."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from decoy_engine import scan_set_to_dict, scan_sources
from decoy_engine.profiling import starter_config
from decoy_engine.verification import check_unmasked_columns
from decoy_engine.verification.postmask.residual_pii import check_residual_pii

ROWS = 60
COLUMNS = {
    "account_status": ["active" if i % 3 else "lapsed" for i in range(ROWS)],
    "account_number": [f"AC-{4512 + i:06d}" for i in range(ROWS)],
    "customer_id": [f"KLM{chr(65 + i % 26)}{chr(65 + i // 26)}" for i in range(ROWS)],
}


def test_only_the_identifiers_are_record_numbers(tmp_path: Path) -> None:
    path = tmp_path / "people.csv"
    pd.DataFrame(COLUMNS).to_csv(path, index=False)
    scan = scan_sources(
        {"people": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}
    )

    chosen = {s.column: (s.detector_id, s.strategy) for s in starter_config(scan).suggestions}
    # The starter never keeps a column by itself: one that nothing flags is redacted for review.
    assert chosen == {
        "account_status": ("", "redact"),
        "account_number": ("mrn", "hash"),
        "customer_id": ("mrn", "hash"),
    }

    kept = {
        "version": 2,
        "tables": [
            {
                "name": "people",
                "columns": [{"name": name, "strategy": "passthrough"} for name in COLUMNS],
            }
        ],
    }
    verdict = check_unmasked_columns(kept, scan_set_to_dict(scan, detail=False))
    assert sorted(f.column for f in verdict.findings) == ["account_number", "customer_id"]

    frames = {"people": pd.DataFrame(COLUMNS)}
    left = check_residual_pii(frames, kept, source_frames=frames)
    assert sorted({f.column for f in left}) == ["account_number", "customer_id"]
