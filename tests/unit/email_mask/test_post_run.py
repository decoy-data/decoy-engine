"""T12: the post-run checks read `email_mask` as a substitution strategy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.validation.post._sample_filter import FRESH_TEXT_STRATEGIES
from decoy_engine.validators import validate
from decoy_engine.verification.postmask.residual_pii import check_residual_pii
from tests.unit.email_mask import _run as r

SOURCE = [f"user{i}@acme.com" for i in range(40)]
CONFIG = {"tables": [{"name": "t", "columns": [r.column()]}]}


def _severities(output: list[Any]) -> list[str]:
    findings = check_residual_pii(
        {"t": pd.DataFrame({"email": output})},
        CONFIG,
        source_frames={"t": pd.DataFrame({"email": SOURCE})},
    )
    return [f.severity for f in findings if f.column == "email"]


def test_the_residual_pii_check_grades_a_masked_column_as_expected() -> None:
    assert _severities(r.run_column(SOURCE)[0]) == ["info"]


@pytest.mark.parametrize("unchanged", [30, 40])
def test_the_residual_pii_check_fails_a_column_that_mostly_did_not_change(unchanged: int) -> None:
    masked = r.run_column(SOURCE)[0]
    assert _severities(SOURCE[:unchanged] + masked[unchanged:]) == ["fail"]


def _leak_findings(output: list[Any]) -> list[Any]:
    entry = {"name": "leak_check"}
    cfg = {"validators": [entry], **CONFIG, "relationships": []}
    result = validate(
        {"t": pa.table({"email": output})}, cfg, sources={"t": pa.table({"email": SOURCE})}
    )
    return list(result.findings)


def test_leak_check_passes_a_masked_column_and_fails_an_unchanged_one() -> None:
    assert not _leak_findings(r.run_column(SOURCE)[0])
    assert _leak_findings(SOURCE)


@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_the_leakage_scan_passes_with_free_mail_domains_kept_and_shows_no_sample(
    keep: str, tmp_path: Path
) -> None:
    values = [f"user{i}@gmail.com" for i in range(20)] + [f"u{i}@acme.com" for i in range(20)]
    cfg, source = r.single_table(values, tmp_path, keep)
    result = run_pipeline(
        cfg,
        sources={"t": source},
        engine_version=r.ENGINE_VERSION,
        post_validation=True,
        post_validation_enforce=True,
    )
    assert not set(result.outputs["t"].column("email").to_pylist()) & set(values)
    summary = result.quality_metrics["quality_summary"]
    assert "leakage" not in summary["failed_checks"]
    assert "t.email" not in summary["sampled_values"]


def test_the_strategy_is_not_on_the_fresh_text_list() -> None:
    assert "email_mask" not in FRESH_TEXT_STRATEGIES
