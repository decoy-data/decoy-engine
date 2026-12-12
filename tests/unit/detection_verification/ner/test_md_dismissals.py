"""A-6: a post-scan dismissal is keyed by the model that made the finding.

md reads some organization names as locations (rate 0.137 on the fixture, over its 0.122 bar), so
the post-scan reports an md `location` finding on that column. A dismissal that names md silences
it. The same entry naming sm does not match and counts as stale, because the finding's model is
part of the key. Characterization for the sm half; the md cell is the new one.
Mutation MM-6 (match on table, column and detector id only) turns the sm-entry cell red.
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd
import pytest

from decoy_engine.detection import _ner_rate as nr
from tests._ner import needs_model
from tests.unit.detection_verification import _scanml_m4_support as s
from tests.unit.detection_verification.ner import _md_support as md

_LOG = logging.getLogger("decoy_engine").getChild("detectors").name


def _frame() -> pd.DataFrame:
    cells = md.org_name_cells()
    return pd.DataFrame({"orgs": [cells[i % len(cells)] for i in range(s.CELLS)]})


def _entry(ref: Any) -> dict[str, Any]:
    return {
        "table": "t",
        "column": "orgs",
        "detector_id": "location",
        "source": "ner",
        "model_id": ref.id,
        "model_version": ref.version,
        "strategy": None,
    }


def _run(dismissed: list[dict[str, Any]], caplog: pytest.LogCaptureFixture) -> dict[str, Any]:
    frame = _frame()
    post_scan = {"detectors": ["regex", "ner"], "ner_model": md.MD, "dismissed": dismissed}
    cfg = s.config([s.table_config("t", [])], post_scan=post_scan)
    with caplog.at_level(logging.INFO, logger=_LOG):
        return s.run_post_mask(
            {"t": frame}, {"t": frame.copy()}, cfg, s.detector_set("ner", model=md.MD)
        )


def _stale(caplog: pytest.LogCaptureFixture) -> str:
    lines = [r.getMessage() for r in caplog.records if r.name == _LOG]
    (line,) = [x for x in lines if x.startswith("post_scan.models table=t ")]
    return line


@needs_model(md.MD)
def test_the_md_dismissal_silences_the_md_organization_finding(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert nr.NER_MIN_RATES[md.MD] <= 0.1373  # the fixture rate the record holds is over the bar
    ref = s.detector_set("ner", model=md.MD).ner
    base = _run([], caplog)
    (before,) = s.rows(base, "ner", column="orgs", detector_id="location")
    assert (before["severity"], before["dismissed"]) == ("warning", False)
    caplog.clear()
    (after,) = s.rows(_run([_entry(ref)], caplog), "ner", column="orgs", detector_id="location")
    assert (after["severity"], after["dismissed"]) == ("info", True)
    assert "dismissed=1 dismissed_stale=0" in _stale(caplog)


@needs_model(md.MD)
@needs_model(md.SM)
def test_the_same_entry_naming_sm_does_not_apply_and_counts_as_stale(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sm_ref = s.detector_set("ner", model=md.SM).ner
    (finding,) = s.rows(
        _run([_entry(sm_ref)], caplog), "ner", column="orgs", detector_id="location"
    )
    assert (finding["severity"], finding["dismissed"]) == ("warning", False)
    assert "dismissed=0 dismissed_stale=1" in _stale(caplog)
