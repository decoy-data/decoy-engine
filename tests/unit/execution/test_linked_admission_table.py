"""What the engine answers to each linked job, beside what it answered without the rule that
runs a readable job no estimate confirms (27ca38408). A job that engine ran keeps its route,
reason and notice count. A job it refused on an estimate runs with the notice.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.execution import ExecutionError, RunTuning
from decoy_engine.execution import _pipeline_routing_signals as signals
from decoy_engine.execution.pipeline import _memory_notice
from decoy_engine.profile import build_lazy_source
from decoy_engine.vault import vault_writer_for_config
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution.test_memory_notice import (
    GIB,
    ROWS,
    _ceiling,
    _linked,
    _run,
    _secret,  # noqa: F401 - the autouse mask secret of the linked jobs
    _small_machine,
)

_SMALL = 64 * 1024 * 1024  # a routing budget no estimate fits
_NO_PROBE = RunTuning(probe_routing=False)
_ROWS_ONLY = RunTuning(byte_estimate_routing=False, probe_routing=False)
_LAZY_READ = RunTuning(resident_fallback=True, probe_routing=False)

_JOBS: dict[str, dict[str, Any]] = {
    "cycle": {"cycle": True},
    "cycle_fits": {"cycle": True, "budget": None},
    "cycle_lazy": {"cycle": True, "lazy": True},
    "cycle_lazy_read_whole": {"cycle": True, "lazy": True, "tuning": _LAZY_READ},
    "cycle_sink": {"cycle": True, "sink": True},
    "fidelity": {"run": {"fidelity_report": True}},
    "post_validation": {"run": {"post_validation": True}},
    "plain": {},
    "plain_lazy": {"lazy": True},
    "plain_filter": {"filter": True, "lazy": True},
    "vault_fits": {"vault": True, "budget": None},
    "vault_no_fit": {"vault": True},
    "vault_cycle": {"cycle": True, "vault": True},
    "vault_recovered_by_probe": {"vault": True, "tuning": RunTuning(), "recovered": True},
    "vault_cycle_rows_only": {"cycle": True, "vault": True, "tuning": _ROWS_ONLY},
    "cycle_rows_only": {"cycle": True, "tuning": _ROWS_ONLY},
    "cycle_rows_only_reject_set": {
        "cycle": True,
        "tuning": _ROWS_ONLY,
        "run": {"full_frame_reject_rows": ROWS + 1},
    },
    "cycle_rows_only_over_the_rows": {
        "cycle": True,
        "tuning": _ROWS_ONLY,
        "run": {"full_frame_reject_rows": ROWS},
    },
    "cycle_lazy_filter": {"cycle": True, "lazy": True, "filter": True},
    "fidelity_lazy_filter": {"lazy": True, "filter": True, "run": {"fidelity_report": True}},
    "vault_cycle_lazy_filter": {"cycle": True, "vault": True, "lazy": True, "filter": True},
}


def _outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, job: dict[str, Any]
) -> tuple[Any, ...]:
    config, tables = _linked(tmp_path, cycle=job.get("cycle", False))
    if job.get("vault"):
        config["tables"][0]["columns"][0]["vault"] = True
    if job.get("filter"):
        config["tables"][1]["transforms"] = [{"op": "limit", "n": ROWS}]
    _ceiling(monkeypatch, 64 * GIB)
    if job.get("recovered"):
        monkeypatch.setattr(signals, "resolve_probe_recovery", lambda *a, **k: True)
    sources: Any = tables
    if job.get("lazy"):
        sources = {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}
    extra = dict(job.get("run", {}))
    if job.get("vault"):
        extra["vault_writer"] = vault_writer_for_config(config)
    if job.get("sink"):
        extra["sink"] = b6a.real_sink(tmp_path, "out")[0]
    try:
        result, events = _run(
            config,
            sources,
            out_of_core_budget_bytes=job.get("budget", _SMALL),
            tuning=job.get("tuning", _NO_PROBE),
            **extra,
        )
    except Exception as exc:
        return ("refused", str(getattr(exc, "code", type(exc).__name__)))
    block = result.quality_metrics["execution"]
    return (block["execution_mode"], block.get("route_reason"), len(events.notices()))


_REFUSED = ("refused", reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED)
_OOC = ("out_of_core", "byte_estimate_bounded_out_of_core", 0)


def _held(reason: str, notices: int = 1) -> tuple[str, str, int]:
    return ("full_frame", reason, notices)


# What 27ca38408 answers, recorded by running this table on it.
_BEFORE: dict[str, tuple[Any, ...]] = {
    "cycle": _held("cross_table_cycle"),
    "cycle_fits": _held("byte_estimate_full_frame_fits", 0),
    "cycle_lazy": _REFUSED,
    "cycle_lazy_read_whole": _held("cross_table_cycle"),
    "cycle_sink": _held("cross_table_cycle"),
    "fidelity": _held("fidelity_report_requested"),
    "post_validation": _held("post_validation_requested"),
    "plain": _OOC,
    "plain_lazy": _OOC,
    "plain_filter": ("sequential", "pure_mask_fk", 0),
    "vault_fits": _OOC,
    "vault_no_fit": _REFUSED,
    "vault_cycle": _REFUSED,
    "vault_recovered_by_probe": _held("probe_recovered_full_frame", 0),
    "vault_cycle_rows_only": _held("vault_writer_requested", 0),
    "cycle_rows_only": _held("cross_table_cycle", 0),
    "cycle_rows_only_reject_set": _held("cross_table_cycle", 0),
    "cycle_rows_only_over_the_rows": _REFUSED,
    "cycle_lazy_filter": _REFUSED,
    "fidelity_lazy_filter": _REFUSED,
    "vault_cycle_lazy_filter": _REFUSED,
}
# The estimate refusals, which now run and say so.
_NOW: dict[str, tuple[Any, ...]] = {
    "cycle_lazy": _held("cross_table_cycle"),
    "vault_no_fit": _held("vault_writer_requested"),
    "vault_cycle": _held("vault_writer_requested"),
    "cycle_lazy_filter": _held("cross_table_cycle"),
    "fidelity_lazy_filter": _held("fidelity_report_requested"),
    "vault_cycle_lazy_filter": _held("vault_writer_requested"),
}


@pytest.mark.parametrize("name", list(_JOBS))
def test_only_an_estimate_refusal_changes_its_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    assert _outcome(tmp_path, monkeypatch, _JOBS[name]) == _NOW.get(name, _BEFORE[name])


@pytest.mark.parametrize("over", ["one_input", "only_their_sum"])
def test_a_job_no_estimate_confirms_is_refused_only_for_one_input_over_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, over: str
) -> None:
    config, _ = _linked(tmp_path, cycle=True)
    sources = {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}
    each = max(_memory_notice.proven_floor({n: s}) or 0 for n, s in sources.items())
    assert (_memory_notice.proven_floor(sources) or 0) > each
    _small_machine(monkeypatch, each - 1 if over == "one_input" else each)
    try:
        result, _events = _run(config, sources, tuning=_NO_PROBE, out_of_core_budget_bytes=_SMALL)
    except ExecutionError as exc:
        assert (over, exc.code) == ("one_input", reasons.runtime.FK_INPUT_EXCEEDS_MEMORY)
    else:
        assert over == "only_their_sum"
        assert result.outputs["c"].num_rows == ROWS
