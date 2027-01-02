"""The source spellings a check compares are kept when the route collects its output, whether or
not a sink is bound: a clean chunked hash with the fidelity report on passes, and a mask that writes
the source spelling back blocks, with and without a sink. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.unit.execution._r3_scenarios import without_companion
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _config, _run, _texts
from tests.unit.execution.post_scan.test_gate_source_spelling import _repadded


def _go(folder: Path, sink: bool) -> Any:
    texts = _texts()
    extra: dict[str, Any] = {"fidelity_report": True}
    if sink:
        extra["sink"] = ParquetTransactionalSink(folder / "out")
    with without_companion():  # the written-back spelling is a stubbed Python handler
        return _run(_config(folder, texts), "collected", folder, texts, **extra)


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_a_clean_chunked_hash_with_fidelity_publishes(sink: bool, tmp_path: Path) -> None:
    report = _go(tmp_path, sink).quality_metrics["post_scan_integrity"]
    assert report.get("pass_failed_with") is None and not report["verdict"]["blocking"]


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_a_spelling_written_back_blocks_with_fidelity(
    sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repadded(monkeypatch)
    with pytest.raises(PostScanBlockedError):
        _go(tmp_path, sink)
