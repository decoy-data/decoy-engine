"""A `passthrough` column that still matches a detector is a warning until the config dismisses it.

Mutations: grade a passthrough hit `info` again; drop the dismissal advice; offer the advice for a
hit that a source comparison shows cannot be dismissed; promote a passthrough NER warning under
`ner_findings: fail`; keep passthrough among the strategies where a model hit is expected.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from decoy_engine.detection.types import ModelRef
from decoy_engine.verification.postmask import _model_findings
from decoy_engine.verification.postmask.residual_pii import check_residual_pii, dismissible
from decoy_engine.verification.postmask.runner import run_post_mask
from decoy_engine.verification.postmask.types import ResidualPIIFinding

_EMAILS = [f"user{i}@realmail.com" for i in range(100)]
_SSNS = [f"{501 + i % 100}-22-{3000 + i}" for i in range(100)]
_DATES = [f"19{50 + i % 40}-0{1 + i % 9}-1{i % 10}" for i in range(100)]
_CONFIRM = "add a post_scan.dismissed entry"


def _config(*columns: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"version": 2, "tables": [{"name": "t", "columns": list(columns)}], **extra}


def _passthrough(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "passthrough"}


@pytest.mark.parametrize(
    ("column", "values"),
    [("ssn", _SSNS), ("email", _EMAILS), ("birth_date", _DATES)],
    ids=["direct identifier", "contact", "quasi identifier"],
)
def test_a_kept_column_that_matches_a_detector_is_a_warning(column, values) -> None:
    frame = pd.DataFrame({column: values})
    config = _config(_passthrough(column))
    for source in (None, {"t": frame.copy()}):
        (finding,) = check_residual_pii({"t": frame}, config, source_frames=source)
        assert finding.severity == "warning"
        assert "stays unmasked" in finding.message
        assert _CONFIRM in finding.message
        assert "integrity" not in finding.message
        assert not [v for v in values if v in finding.message]
        assert dismissible(finding)


def _dismissal(column: str, detector_id: str) -> dict[str, Any]:
    return {
        "table": "t",
        "column": column,
        "detector_id": detector_id,
        "source": "regex",
        "model_id": None,
        "model_version": None,
        "strategy": "passthrough",
    }


def test_a_dismissal_turns_the_warning_into_info_and_the_report_agrees_with_itself() -> None:
    frame = pd.DataFrame({"ssn": _SSNS})
    before = run_post_mask(
        {"t": frame.copy()},
        {"t": frame},
        config=_config(_passthrough("ssn"), post_scan={"integrity": True}),
    )
    (finding,) = before["residual_pii"]
    (policy,) = before["policy_validation"]
    assert (finding["severity"], finding["dismissed"]) == ("warning", False)
    assert (policy["severity"], policy["strategy"]) == ("info", "passthrough")
    assert (before["pass_count"], before["warning_count"], before["fail_count"]) == (1, 1, 0)

    dismissed = [_dismissal("ssn", finding["detector_id"])]
    after = run_post_mask(
        {"t": frame.copy()},
        {"t": frame},
        config=_config(_passthrough("ssn"), post_scan={"integrity": True, "dismissed": dismissed}),
    )
    (finding,) = after["residual_pii"]
    assert (finding["severity"], finding["dismissed"]) == ("info", True)
    assert (after["pass_count"], after["warning_count"], after["fail_count"]) == (2, 0, 0)


def _written_config() -> dict[str, Any]:
    """`zip` is `passthrough`, and the joint mask on `city` writes it too."""
    joint = {
        "name": "city",
        "strategy": "joint_mask",
        "provider_config": {
            "columns": ["email", "city", "state"],
            "reference": "us_zip5_city_state",
            "key_by": "pid",
        },
    }
    return _config(joint, _passthrough("email"))


@pytest.mark.parametrize("with_source", [False, True], ids=["no source", "values replaced"])
def test_a_kept_column_that_another_rule_writes_is_not_called_unmasked(with_source) -> None:
    out = pd.DataFrame({"email": _EMAILS})
    source = {"t": pd.DataFrame({"email": _SSNS})} if with_source else None
    (finding,) = check_residual_pii({"t": out}, _written_config(), source_frames=source)
    assert finding.severity == "warning"
    assert "another rule" in finding.message
    assert "stays unmasked" not in finding.message
    assert _CONFIRM in finding.message
    assert dismissible(finding)


def test_no_dismissal_is_offered_when_values_still_equal_their_source() -> None:
    out = pd.DataFrame({"email": _EMAILS})
    source = pd.DataFrame({"email": _EMAILS[:50] + _SSNS[50:]})
    (finding,) = check_residual_pii({"t": out}, _written_config(), source_frames={"t": source})
    assert finding.severity == "warning"
    assert not dismissible(finding)
    assert "still equal their source" in finding.message
    assert "post_scan.dismissed" not in finding.message


def _ner_row(strategy: str) -> ResidualPIIFinding:
    return ResidualPIIFinding(
        table="t",
        column="notes",
        detector_id="person_name",
        match_rate=0.5,
        severity="warning",
        configured_strategy=strategy,
        message="m",
        source="ner",
        model=ModelRef("en_core_web_sm", "3.8.0"),
    )


@pytest.mark.parametrize(
    ("strategy", "severity"), [("passthrough", "warning"), ("hash", "fail")], ids=["kept", "hash"]
)
def test_ner_fail_mode_does_not_fail_a_kept_column(strategy, severity) -> None:
    config = {"post_scan": {"integrity": True, "ner_findings": "fail"}}
    (finding,), _ = _model_findings.review([_ner_row(strategy)], config)
    assert (finding.severity, finding.promoted) == (severity, severity == "fail")


def test_an_ner_hit_on_a_kept_column_warns_and_says_how_to_confirm_it(monkeypatch) -> None:
    """The NER score is stubbed, so the grade is checked without a spaCy model."""
    score = SimpleNamespace(hit_cells=3, rate=0.6, bucket="most", hit=True)
    monkeypatch.setattr(_model_findings, "ner_rates", lambda series, model: {"person_name": score})
    monkeypatch.setattr(_model_findings, "pipeline_version", lambda model: "3.8.0")
    ner = ModelRef("en_core_web_sm", "3.8.0")
    detectors = SimpleNamespace(sources=("regex", "ner"), classifier_pack=None, ner=ner)
    frame = pd.DataFrame({"notes": ["Ask Ada to confirm."] * 3})
    (finding,) = _model_findings.model_findings(
        {"t": frame}, _config(_passthrough("notes")), detectors
    )
    assert (finding.severity, finding.source) == ("warning", "ner")
    assert finding.message.startswith("ner found person_name in most of the scanned cells.")
    assert _CONFIRM in finding.message
    assert "Ada" not in finding.message
