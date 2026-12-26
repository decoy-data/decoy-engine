"""The clinical-vocabulary negative corpus for the md NER rate check (seeded, downloaded).

Cells are free-text description values from Synthea's April 2020 sample CSV bundle (Apache-2.0):
drugs, vaccines, lab and observation terms, procedures, conditions, devices, encounters and care
plans. They are vocabulary, not PII. A column holds no person and no place, so it is a negative for
every NER detector id.

Some of the terms come from licensed catalogues (SNOMED CT, LOINC, RxNorm), so none is committed
(decided 2026-12-26). The bundle is downloaded from a fixed commit when a test asks for it, checked
against its SHA-256 and read in memory; nothing is written to disk. Tests that use it must not put a
cell in a failure message.

Each column draws `N` cells from its distinct values, weighted by how often each occurs, with a
seeded RNG. The digest of the cells is pinned by `test_ner_clinical_corpus_frozen.py`. Like
`_ner_corpus.py`, the corpus is never edited after a measurement.

This is not the sample that set `NER_MIN_RATES["en_core_web_md"]`: that one was measured in
November 2026 and is no longer in this repo.
"""

from __future__ import annotations

import csv
import hashlib
import io
import random
import zipfile
from collections import Counter
from functools import cache

import pytest
from scripts.codeset_etl._errors import CodesetFetchError
from scripts.codeset_etl._fetch import fetch_url

from tests._ner import REQUIRE_NER
from tests.unit.detection_verification import _ner_corpus as nc

SAMPLE_URL = (
    "https://raw.githubusercontent.com/synthetichealth/synthea-sample-data/"
    "84f59805d481b9f01f3141ef39e68bdbbeb80132/downloads/synthea_sample_data_csv_apr2020.zip"
)
SAMPLE_SHA256 = "4194b18c11eaedcf0d5d5dd448d8ac9661f14381e2ef9f109215dc42266cd38a"
N = nc.N
SEED = 20261116
# `table.COLUMN` -> seed offset. The offsets are the column positions of the November 2026 corpus.
# Its other four columns are absent because they cannot be scored here: `supplies` has no rows, and
# the REASONDESCRIPTION of encounters (6), medications (9) and procedures (12) is not free text.
COLUMNS = {
    "allergies.DESCRIPTION": 0,
    "careplans.DESCRIPTION": 1,
    "careplans.REASONDESCRIPTION": 2,
    "conditions.DESCRIPTION": 3,
    "devices.DESCRIPTION": 4,
    "encounters.DESCRIPTION": 5,
    "immunizations.DESCRIPTION": 7,
    "medications.DESCRIPTION": 8,
    "observations.DESCRIPTION": 10,
    "procedures.DESCRIPTION": 11,
}


def checked(data: bytes) -> bytes:
    """`data`, or a failure when it is not the pinned bundle. A wrong hash is never a skip."""
    actual = hashlib.sha256(data).hexdigest()
    if actual != SAMPLE_SHA256:
        pytest.fail(f"the Synthea sample has SHA-256 {actual}, not {SAMPLE_SHA256}")
    return data


def _download() -> bytes:
    try:
        data = fetch_url(SAMPLE_URL)
    except CodesetFetchError:
        # The same rule as a missing model: ner-gate must run the test, a dev machine may skip it.
        if REQUIRE_NER:
            raise
        pytest.skip("the Synthea sample could not be downloaded")
    return checked(data)


@cache
def corpus() -> tuple[nc.Negative, ...]:
    columns = []
    with zipfile.ZipFile(io.BytesIO(_download())) as bundle:
        for name, offset in COLUMNS.items():
            table, field = name.split(".")
            with bundle.open(f"csv/{table}.csv") as raw:
                rows = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
                counts = sorted(Counter(row[field] for row in rows if row[field]).items())
            rng = random.Random(SEED + offset)
            cells = rng.choices([t for t, _ in counts], weights=[c for _, c in counts], k=N)
            columns.append(nc.Negative(f"clinical_{name}", nc.BOTH, tuple(cells)))
    return tuple(columns)
