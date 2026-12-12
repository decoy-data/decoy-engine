"""Shared cells for the md-by-name tests: the organization-name fixture and the model pair.

`organization_names.tsv` is `organizations.NAME` from the Synthea sample bundle (Apache-2.0, zip
sha256 `9ffed7cd...0250d`): 284 facility names, 268 distinct, as `column`, count, value rows. The
names hold no person. They are real-looking text that md reads as locations at a measurable rate,
so they are the cost the docs state for md. The file is pinned by digest and never regenerated on
load, so a later run cannot drift from the measured record.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from decoy_engine.detection.ner import NER_MODEL_WHEELS

SM = "en_core_web_sm"
MD = "en_core_web_md"
MODELS = (SM, MD)
ORG_PATH = (
    Path(__file__).resolve().parents[3] / "fixtures" / "ner_clinical" / "organization_names.tsv"
)
ORG_SHA256 = "08289d3002fd46434aba07218528f5091308afaf31ff8d34c5f2964df3815b9f"
MARKER = "Zorvath Quillenbeck"


def org_file_digest() -> str:
    return hashlib.sha256(ORG_PATH.read_bytes()).hexdigest()


def org_name_cells() -> list[str]:
    """The 284 names in file order, each repeated by its count."""
    cells: list[str] = []
    for line in ORG_PATH.read_text(encoding="ascii").splitlines():
        _column, count, name = line.split("\t")
        cells.extend([name] * int(count))
    return cells


def pinned_models() -> tuple[str, ...]:
    return tuple(sorted({name for name, _version in NER_MODEL_WHEELS}))
