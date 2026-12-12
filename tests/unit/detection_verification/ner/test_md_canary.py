"""A-5: the value-free canaries run once per calibrated NER model.

Each cell loads one model, seeds marker cells (a person name spaCy tags as PERSON, a token, an
email) and an organization-name column, and first proves the pass scored the canary column, then
proves no marker reached the report, a log record, the engine log file, a scan-set dict or a
refusal. The organization names are markers too: a span of one would carry its text.
Characterization for sm (it already holds there); the md cell is the new one.
Mutation MM-5 (put the first span text into `ModelHit`) turns every cell red.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
import pytest

from decoy_engine.config import PreScanConfig
from decoy_engine.detection import ModelUnavailableError, ner
from decoy_engine.detection import _ner_rate as nr
from decoy_engine.profiling import scan_set_to_dict, scan_sources
from tests._ner import model_marks
from tests.unit.detection_verification import _scanml_m4_support as s
from tests.unit.detection_verification.ner import _md_support as md
from tests.unit.detection_verification.test_scanml_m4_canary import _EngineLogFile

_LOG = logging.getLogger("decoy_engine").getChild("detectors").name
MODELS = [pytest.param(m, marks=model_marks(m), id=m) for m in md.MODELS]


def _org_cells(n: int = s.CELLS) -> list[str]:
    cells = md.org_name_cells()
    return [cells[i % len(cells)] for i in range(n)]


def _markers() -> tuple[str, ...]:
    distinct = sorted(set(_org_cells()), key=len, reverse=True)
    return (*s.CANARIES, *distinct[:5])


def _frame() -> pd.DataFrame:
    notes = s.canary_notes()
    emails = [s.CANARY_EMAIL if i % 3 == 0 else f"user{i}@example.com" for i in range(len(notes))]
    return pd.DataFrame({"notes": notes, "email": emails, "orgs": _org_cells(len(notes))})


def _assert_clean(where: str, text: str) -> None:
    for marker in _markers():
        assert marker not in text, (where, marker)


def _org_scored_hit(model: str) -> bool:
    return nr.ner_rates(_org_cells(), model=model)["location"].hit


@pytest.mark.parametrize("model", MODELS)
def test_the_post_scan_leaves_no_canary_anywhere(
    model: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    frame = _frame()
    text = "\n".join(frame["notes"]) + "\n" + "\n".join(frame["orgs"])
    for marker in _markers():
        assert marker in text, marker
    post_scan = {"detectors": ["regex", "ner"], "ner_model": model}
    cfg = s.config([s.table_config("t", [])], post_scan=post_scan)
    detectors = s.detector_set("ner", model=model)
    with _EngineLogFile(tmp_path) as log, caplog.at_level(logging.DEBUG):
        report = s.run_post_mask({"t": frame}, {"t": frame.copy()}, cfg, detectors)
    assert detectors.ner is not None and detectors.ner.id == model
    # Non-vacuity: the notes column was scored, and the org column as the model's rate says.
    assert s.rows(report, "ner", column="notes", detector_id="person_name"), report
    bar = nr.ner_min_rate(model)
    assert bar is not None
    (org,) = s.rows(report, "ner", column="orgs", detector_id="location")
    assert (org["match_rate"] >= bar) == _org_scored_hit(model), org
    assert any(
        r.name == _LOG and r.getMessage().startswith("post_scan.models ") for r in caplog.records
    ), "no post_scan.models record"
    _assert_clean("report", json.dumps(report))
    _assert_clean("records", "\n".join(f"{r.name} {r.getMessage()}" for r in caplog.records))
    _assert_clean("log file", log.text())


@pytest.mark.parametrize("model", MODELS)
def test_the_pre_scan_leaves_no_canary_anywhere(
    model: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    frame = _frame()
    path = tmp_path / "t.csv"
    frame.to_csv(path, index=False)
    sources = {"t": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}
    pre_scan = PreScanConfig(detectors=("regex", "ner"), ner_model=model)
    with _EngineLogFile(tmp_path) as log, caplog.at_level(logging.DEBUG):
        scan = scan_sources(sources, pre_scan=pre_scan)
    (table,) = scan.tables
    notes = [h for h in table.model_hits.get("notes", ()) if h.detector_id == "person_name"]
    assert [(h.source, h.model.id) for h in notes] == [("ner", model)]
    org_hits = [h for h in table.model_hits.get("orgs", ()) if h.detector_id == "location"]
    assert bool(org_hits) == _org_scored_hit(model)
    lines = [r.getMessage() for r in caplog.records if r.name == _LOG]
    assert any(line.startswith("pre_scan.models ") for line in lines), lines
    _assert_clean("records", "\n".join(f"{r.name} {r.getMessage()}" for r in caplog.records))
    _assert_clean("log file", log.text())
    _assert_clean("scan set", json.dumps(scan_set_to_dict(scan, detail=False)))
    _assert_clean("hits", repr(table.model_hits))


@pytest.mark.parametrize("model", MODELS)
def test_a_refused_model_leaves_no_canary_in_the_error(
    model: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal for a model that is not installed names the model and nothing from the data."""
    monkeypatch.setattr(ner, "installed_model_version", lambda *_a, **_k: None)
    frame = _frame()
    path = tmp_path / "t.csv"
    frame.to_csv(path, index=False)
    sources = {"t": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}
    pre_scan = PreScanConfig(detectors=("regex", "ner"), ner_model=model)
    with pytest.raises(ModelUnavailableError) as caught:
        scan_sources(sources, pre_scan=pre_scan)
    err = caught.value
    shown = f"{err} {err!r} {err.args}"
    _assert_clean("refusal", shown)
    assert err.reason == "provider.ner_model_not_installed"
    assert model in shown
    assert err.__cause__ is None and err.__context__ is None
