"""The audit probe's oracle leg with the native companion (PF-E2c-1a).

A unified-eligible cell runs twice: once as asked, once with only `unified_slice` off. The cell
only activates the unified slice with the companion present, so these cases live under
`tests/native/`, which the companion CI lane runs. The adapter's own cases are in
`tests/unit/scripts/audit/test_run_kwargs.py`.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import RunTuning

_AUDIT = Path(__file__).resolve().parents[3] / "scripts" / "audit"
sys.path.insert(0, str(_AUDIT))

import probe  # noqa: E402
import run_cells  # noqa: E402

pytest.importorskip("decoy_engine_native")


class _Spy:
    """Wraps the real `run_pipeline` and records the kwargs of every call."""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(dict(kwargs))
        return self._real(*args, **kwargs)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> _Spy:
    import decoy_engine.execution as execution

    wrapped = _Spy(execution.run_pipeline)
    monkeypatch.setattr(execution, "run_pipeline", wrapped)
    return wrapped


@pytest.fixture
def scratch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(probe, "_mk_tmp_dir", lambda: tmp_path)
    return tmp_path


def _handoff(spec: dict[str, Any]) -> dict[str, Any]:
    """The real run_cells -> probe hop: a spec crosses as JSON text."""
    decoded: dict[str, Any] = json.loads(json.dumps(spec))
    return decoded


def _unified_cell(**run_kwargs_json: Any) -> dict[str, Any]:
    return {
        "id": "T_unified_eligible",
        "kind": "single_strategy",
        "strategy": "hash",
        "rows": 2000,
        "run_kwargs": run_kwargs_json,
    }


@pytest.mark.parametrize(
    "run_kwargs_json",
    [{"use_probe_routing": False}, {"tuning": {"probe_routing": False}}],
    ids=["legacy_switch", "json_tuning"],
)
def test_probe_oracle_disables_only_unified_slice(
    spy: _Spy, scratch: Path, run_kwargs_json: dict[str, Any]
) -> None:
    spec = _handoff(_unified_cell(**run_kwargs_json))

    record = probe.run_cell(spec)

    assert len(spy.calls) == 2, "the active leg and the oracle leg both ran"
    active, oracle = (call["tuning"] for call in spy.calls)
    assert active == RunTuning(probe_routing=False)
    assert oracle == RunTuning(probe_routing=False, unified_slice=False)
    assert all("use_probe_routing" not in call for call in spy.calls)
    assert record["params"]["run_kwargs"] == run_kwargs_json  # evidence keeps the JSON as read
    assert record["parity_vs_pandas_oracle"]["checked"] is True
    assert json.loads(json.dumps(record))["params"]["run_kwargs"] == run_kwargs_json


def test_probe_oracle_starts_from_the_defaults_when_tuning_is_absent(
    spy: _Spy, scratch: Path
) -> None:
    probe.run_cell(_handoff(_unified_cell()))

    assert [call.get("tuning") for call in spy.calls[:1]] == [None]
    assert spy.calls[1]["tuning"] == RunTuning(unified_slice=False)


def test_the_launcher_hands_run_kwargs_to_the_probe_through_its_argv(
    spy: _Spy, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One cell through `run_cells.main` into `probe.main`, the JSONL written under `tmp_path`.

    The launcher's subprocess is replaced by an in-process call that reads the same argv slot the
    real child reads, so a launcher that stopped passing `run_kwargs` fails here.
    """
    kwargs_json = {"use_probe_routing": False}
    runs_log = scratch / "runs.jsonl"

    def _in_process(argv: list[str], **_: Any) -> types.SimpleNamespace:
        monkeypatch.setattr(sys, "argv", ["probe.py", argv[2]])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            probe.main()
        return types.SimpleNamespace(returncode=0, stdout=out.getvalue(), stderr="")

    monkeypatch.setattr(run_cells, "CELLS", [_unified_cell(**kwargs_json)])
    monkeypatch.setattr(run_cells, "RUNS_LOG", runs_log)
    monkeypatch.setattr(run_cells.subprocess, "run", _in_process)

    run_cells.main()

    active, oracle = (call["tuning"] for call in spy.calls)
    assert active == RunTuning(probe_routing=False)
    assert oracle == RunTuning(probe_routing=False, unified_slice=False)
    (line,) = runs_log.read_text().splitlines()
    assert json.loads(line)["params"]["run_kwargs"] == kwargs_json
