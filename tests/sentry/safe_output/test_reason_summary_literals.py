"""F31 AE1b2 R1: every summary ``safe_reason_summary`` can seal is a literal in ``reasons/``.

The set checked is the import-time catalog snapshot, the same copy the function reads. A reason
declared later is outside both. Each summary must equal a string constant in a file under
``src/decoy_engine/reasons/``, be printable and fit 512 characters. An f-string is not a
constant, so a summary built at run time is a finding. The baseline ``reason-summary-literals``
is empty.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from decoy_engine.reasons import _catalog, _registry
from tests.sentry import _baseline_sources
from tests.sentry.safe_output import _closed_scan as scan

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy_engine"
BASELINE = _baseline_sources.baseline_path("reason-summary-literals")


def snapshot_summaries() -> dict[str, object]:
    return {f"{ns}.{code}": s.summary for (ns, code), s in _registry.catalog_snapshot().items()}


def test_every_snapshot_summary_is_a_literal_in_reasons() -> None:
    constants = scan.string_constants(SRC / "reasons")
    assert scan.summary_findings(snapshot_summaries(), constants) == []


def test_the_baseline_is_empty() -> None:
    assert json.loads(BASELINE.read_text(encoding="utf-8"))["entries"] == {}


def test_the_sentry_reads_a_real_snapshot() -> None:
    assert len(snapshot_summaries()) > 1000
    assert len(scan.string_constants(SRC / "reasons")) > 1000


def test_a_summary_built_at_run_time_is_a_finding() -> None:
    constants = scan.string_constants(SRC / "reasons")
    planted = snapshot_summaries()
    planted["runtime.PLANTED"] = "".join(["built at", " run time ", "9931"])
    assert scan.summary_findings(planted, constants) == ["runtime.PLANTED"]


def test_a_constant_from_outside_reasons_does_not_count() -> None:
    """Mutation: compare against the constants of all of ``src/``. This text exists in
    ``src/`` outside ``reasons/`` only, so the planted entry must still be a finding."""
    inside = scan.string_constants(SRC / "reasons")
    outside = sorted(
        c for c in scan.string_constants(SRC) - inside if 8 <= len(c) <= 60 and c.isprintable()
    )
    assert outside, "no constant outside reasons/ to plant"
    planted = {"runtime.PLANTED": outside[0]}
    assert scan.summary_findings(planted, inside) == ["runtime.PLANTED"]


@pytest.mark.parametrize("summary", ["", "x" * 513, "two\nlines", 5, b"bytes", None], ids=str)
def test_a_summary_that_cannot_be_sealed_is_a_finding(summary: object) -> None:
    assert scan.summary_findings({"a.b": summary}, frozenset({summary})) == ["a.b"]  # type: ignore[arg-type]


def test_a_reason_declared_after_import_is_not_in_the_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sentry reads the snapshot, not ``_SPECS``: a later declaration is neither reported
    nor sealable."""
    monkeypatch.setattr(_registry, "_SPECS", dict(_registry._SPECS))
    monkeypatch.setattr(_registry, "_BY_CODE", {k: list(v) for k, v in _registry._BY_CODE.items()})
    _catalog.runtime("test")("late_planted_code", "".join(["late ", "summary 4471"]))
    assert _registry.find("runtime", "late_planted_code") is not None
    assert "runtime.late_planted_code" not in snapshot_summaries()
    constants = scan.string_constants(SRC / "reasons")
    assert scan.summary_findings(snapshot_summaries(), constants) == []


def test_a_planted_snapshot_entry_with_a_built_summary_is_a_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    some = next(iter(_registry.catalog_snapshot().values()))
    planted = dataclasses.replace(some, summary="".join(["built ", "text 7782"]))
    patched = dict(_registry.catalog_snapshot())
    patched[planted.identity] = planted
    monkeypatch.setattr(_registry, "_SNAPSHOT", patched)
    found = scan.summary_findings(snapshot_summaries(), scan.string_constants(SRC / "reasons"))
    assert found == [f"{planted.namespace}.{planted.code}"]
