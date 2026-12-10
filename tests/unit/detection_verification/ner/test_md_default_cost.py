"""A-4: what naming `en_core_web_md` costs, measured and recorded.

The record `docs/records/2026-12-10-ner-md-cost-evidence.json` holds, per model, the `location`
and `person_name` rate on the organization-name fixture and, from a fresh process per model, the
load time, peak RSS and scoring time of 2,000 cells (median of three). The rates are asserted
against the record; the timings are recorded, not asserted, because they depend on the machine.

Regenerate the record on a machine with both wheels:
`python -m tests.unit.detection_verification.ner.test_md_default_cost > <record path>`.
Mutation MM-4 (read the fixture without the digest check) turns the digest test red.
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

from decoy_engine.detection import _ner_rate as nr
from tests._ner import needs_model
from tests.unit.detection_verification.ner import _md_support as md

RECORD = (
    Path(__file__).resolve().parents[4]
    / "docs"
    / "records"
    / "2026-12-10-ner-md-cost-evidence.json"
)
TIMING_CELLS = 2000
REPEATS = 3
_PROBE = """
import json, resource, sys, time
from decoy_engine.detection import _ner_rate as nr
from decoy_engine.detection import ner
from tests.unit.detection_verification import _scanml_m4_support as m4
model = sys.argv[1]
cells = m4.notes_column(4, n={cells})
t0 = time.perf_counter()
ner._pipeline(model)
load = time.perf_counter() - t0
t1 = time.perf_counter()
nr.ner_rates(cells, model=model)
score = time.perf_counter() - t1
rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(json.dumps({{"load_seconds": load, "score_seconds": score, "peak_rss_kb": rss_kb}}))
"""


def org_rates(model: str) -> dict[str, dict[str, Any]]:
    rates = nr.ner_rates(md.org_name_cells(), model=model)
    return {
        i: {"hits": r.hit_cells, "cells": r.scanned_cells, "rate": round(r.rate, 4)}
        for i, r in rates.items()
        if i in ("location", "person_name")
    }


def timings(model: str) -> dict[str, float]:
    runs = []
    for _ in range(REPEATS):
        out = subprocess.run(  # noqa: S603 - our own interpreter and script
            [sys.executable, "-c", _PROBE.format(cells=TIMING_CELLS), model],
            check=True,
            cwd=RECORD.parents[2],
            capture_output=True,
            text=True,
        ).stdout
        runs.append(json.loads(out))
    return {k: statistics.median(r[k] for r in runs) for k in runs[0]}


def measure() -> dict[str, Any]:
    import platform

    import spacy

    return {
        "python": platform.python_version(),
        "spacy": spacy.__version__,
        "machine": platform.machine(),
        "timing_cells": TIMING_CELLS,
        "repeats": REPEATS,
        "models": {
            m: {"organization_names": org_rates(m), "timings": timings(m)} for m in md.MODELS
        },
    }


def test_the_organization_name_fixture_is_the_pinned_one() -> None:
    assert md.org_file_digest() == md.ORG_SHA256
    assert len(md.org_name_cells()) == 284


def test_the_record_covers_every_calibrated_model_and_the_pinned_fixture() -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert set(record["models"]) == set(nr.NER_MIN_RATES) == set(md.pinned_models())
    for body in record["models"].values():
        assert set(body["organization_names"]) == {"location", "person_name"}
        assert set(body["timings"]) == {"load_seconds", "score_seconds", "peak_rss_kb"}


def _rates_equal_the_record(model: str) -> None:
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    assert org_rates(model) == record["models"][model]["organization_names"]


@needs_model(md.SM)
def test_the_sm_organization_name_rates_equal_the_record() -> None:
    _rates_equal_the_record(md.SM)


@needs_model(md.MD)
def test_the_md_organization_name_rates_equal_the_record() -> None:
    _rates_equal_the_record(md.MD)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=1, sort_keys=True))
