"""A-10 and MD-1: md by name, end to end, and the default stays sm.

A-10: a config that names `en_core_web_md` on every surface (a `text_redact` column, the
pre-scan and the post-scan) loads md, records md 3.8.0 in the pre-scan and post-scan records and
masks with it. MD-1: a config that names no model loads sm and records sm. MD-1 passes on main by
design; mutation MM-D (flip `DEFAULT_NER_MODEL` to md) turns it red.
Mutation MM-10 (read `NER_MIN_RATES["en_core_web_sm"]` for every model) turns the md post-scan
cell red: a 1-in-5 notes column sits between md's bar and sm's.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig, PostScanConfig, PreScanConfig
from decoy_engine.detection import _ner_rate as nr
from decoy_engine.detection.ner import DEFAULT_NER_MODEL, NER_MODEL_WHEELS, resolve_ner_model
from decoy_engine.execution import run_pipeline
from decoy_engine.profiling import scan_sources
from tests._ner import model_marks, needs_ner
from tests.unit.detection_verification import _scanml_m4_support as s
from tests.unit.detection_verification.ner import _md_support as md

ROWS = 400
MD_VERSION = "3.8.0"
# One cell in N names a person. 1-in-4 clears sm's bar; 1-in-5 clears only md's.
EVERY = {md.SM: 4, md.MD: 5}
BOTH = [pytest.param(m, marks=model_marks(m), id=m) for m in md.MODELS]


def test_the_default_is_still_sm() -> None:
    assert DEFAULT_NER_MODEL == md.SM
    assert resolve_ner_model(None) == resolve_ner_model("") == md.SM
    assert PreScanConfig().ner_model == PostScanConfig().ner_model == md.SM
    assert (DEFAULT_NER_MODEL, MD_VERSION) in NER_MODEL_WHEELS
    assert nr.ner_min_rate(DEFAULT_NER_MODEL) is not None


def test_the_detection_package_exports_the_model_names() -> None:
    import decoy_engine.detection as detection

    for name in ("DEFAULT_NER_MODEL", "NER_MODEL_WHEELS", "NerSurface", "resolve_ner_model"):
        assert name in detection.__all__, name
        assert getattr(detection, name) is not None


def _table(every: int) -> pa.Table:
    notes = s.notes_column(every, n=ROWS)
    frame = pd.DataFrame({"notes": notes, "kept": notes})
    return pa.Table.from_pandas(frame, preserve_index=False)


def _cfg(tmp_path: Path, table: pa.Table, ner: Any, post_scan: dict[str, Any]) -> dict[str, Any]:
    path = tmp_path / "t.csv"
    table.to_pandas().to_csv(path, index=False)
    raw = {
        "version": 2,
        "global_settings": {"seed": 11},
        "post_scan": {"integrity": True, "detectors": ["regex", "ner"], **post_scan},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": str(path)}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "notes", "strategy": "text_redact", "provider_config": {"ner": ner}},
                    {"name": "kept", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _models(report: dict[str, Any]) -> list[tuple[str, str]]:
    return [(d["model"]["id"], d["model"]["version"]) for d in report["detectors"] if d["model"]]


@pytest.mark.parametrize("model", BOTH)
def test_a_named_model_is_the_one_every_surface_records(model: str, tmp_path: Path) -> None:
    table = _table(every=EVERY[model])
    cfg = _cfg(tmp_path, table, {"model": model}, {"ner_model": model})
    result = run_pipeline(cfg, sources={"t": table}, engine_version="md-by-name")
    report = result.quality_metrics["post_scan_integrity"]
    assert _models(report) == [(model, MD_VERSION)]
    # The passthrough copy still holds the names, so the model flagged them; the redacted one did not.
    (kept,) = s.rows(report, "ner", column="kept", detector_id="person_name")
    bar = nr.ner_min_rate(model)
    assert bar is not None and kept["match_rate"] >= bar, kept
    redacted = s.rows(report, "ner", column="notes", detector_id="person_name")
    assert all(r["match_rate"] < bar for r in redacted), redacted
    out = result.outputs["t"].to_pandas()
    source = table.to_pandas()
    assert (out["notes"] != source["notes"]).any()
    # The pre-scan of the same source records the same model.
    path = tmp_path / "scan.csv"
    source.to_csv(path, index=False)
    sources = {"t": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}
    scan = scan_sources(
        sources, pre_scan=PreScanConfig(detectors=("regex", "ner"), ner_model=model)
    )
    assert [(r.model.id, r.model.version) for r in scan.detectors if r.model] == [
        (model, MD_VERSION)
    ]


@needs_ner
def test_a_config_that_names_no_model_records_sm(tmp_path: Path) -> None:
    table = _table(every=4)
    cfg = _cfg(tmp_path, table, True, {})
    result = run_pipeline(cfg, sources={"t": table}, engine_version="md-by-name")
    report = result.quality_metrics["post_scan_integrity"]
    assert _models(report) == [(md.SM, MD_VERSION)]
    path = tmp_path / "scan.csv"
    table.to_pandas().to_csv(path, index=False)
    sources = {"t": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}
    scan = scan_sources(sources, pre_scan=PreScanConfig(detectors=("regex", "ner")))
    assert [r.model.id for r in scan.detectors if r.model] == [md.SM]


def test_md_catches_a_one_in_five_notes_column_that_sm_misses() -> None:
    """The bars differ by model: the case a user names md for, stated without loading a model."""
    md_bar, sm_bar = nr.ner_min_rate(md.MD), nr.ner_min_rate(md.SM)
    assert md_bar is not None and sm_bar is not None
    assert md_bar < 0.2 < sm_bar
