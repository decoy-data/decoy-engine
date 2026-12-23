"""Audit replay of the six run switches (PF-E2c-1a).

The audit specs are JSON and stay JSON. Each runner reads a spec's `run_kwargs` through one
adapter (`scripts/audit/run_kwargs.py`) that turns the legacy switches or a JSON `tuning` object
into one `RunTuning` call kwarg. The evidence a runner writes keeps the original JSON kwargs.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import RunTuning

_REPO = Path(__file__).resolve().parents[4]
_AUDIT = _REPO / "scripts" / "audit"
_RECORDS = _REPO / "docs" / "records" / "audit-2026-09-30" / "runs.jsonl"
sys.path.insert(0, str(_AUDIT))

import probe  # noqa: E402
import run_kwargs  # noqa: E402
import stage2c_fk_shapes  # noqa: E402
import stage2d_faker_compiled  # noqa: E402
import stage2d_fk_backend  # noqa: E402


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
    """Every runner writes under the test's own directory, never the audit's /dev/shm scratch."""
    monkeypatch.setattr(probe, "_mk_tmp_dir", lambda: tmp_path)
    for module in (stage2c_fk_shapes, stage2d_fk_backend, stage2d_faker_compiled):
        monkeypatch.setattr(module, "SCRATCH", tmp_path)
    return tmp_path


def _handoff(spec: dict[str, Any]) -> dict[str, Any]:
    """The real run_cells -> probe hop: a spec crosses as JSON text."""
    decoded: dict[str, Any] = json.loads(json.dumps(spec))
    return decoded


# ---------------------------------------------------------------- the adapter itself


def test_legacy_switches_become_one_run_tuning_and_other_kwargs_stay() -> None:
    raw = {"use_probe_routing": False, "auto_chunk": False, "unified_slice_enabled": True}
    call = run_kwargs.normalize_run_kwargs(raw)
    assert call == {"auto_chunk": False, "tuning": RunTuning(probe_routing=False)}
    assert raw == {"use_probe_routing": False, "auto_chunk": False, "unified_slice_enabled": True}


def test_a_json_tuning_object_becomes_a_run_tuning() -> None:
    call = run_kwargs.normalize_run_kwargs({"tuning": {"probe_routing": False}, "auto_chunk": 1})
    assert call == {"tuning": RunTuning(probe_routing=False), "auto_chunk": 1}


def test_no_switch_leaves_the_kwargs_alone() -> None:
    assert run_kwargs.normalize_run_kwargs({"auto_chunk": False}) == {"auto_chunk": False}
    assert run_kwargs.normalize_run_kwargs({}) == {}


def test_a_switch_beside_a_tuning_object_is_refused() -> None:
    with pytest.raises(ValueError, match="not both"):
        run_kwargs.normalize_run_kwargs({"tuning": {}, "use_probe_routing": False})


def test_a_null_tuning_beside_legacy_switches_is_the_switches_alone() -> None:
    call = run_kwargs.normalize_run_kwargs({"tuning": None, "use_probe_routing": False})
    assert call == {"tuning": RunTuning(probe_routing=False)}


def test_a_null_tuning_alone_is_dropped() -> None:
    assert run_kwargs.normalize_run_kwargs({"tuning": None, "auto_chunk": 1}) == {"auto_chunk": 1}


def test_the_null_tuning_replay_reaches_the_engine_and_the_evidence(
    spy: _Spy, scratch: Path
) -> None:
    kwargs_json = {"tuning": None, "use_probe_routing": False}
    spec = _handoff(
        {"id": "T_null", "kind": "generate_only", "rows": 500, "run_kwargs": kwargs_json}
    )

    record = probe.run_generate_only(spec)

    (call,) = spy.calls
    assert call["tuning"] == RunTuning(probe_routing=False)
    assert record["params"]["run_kwargs"] == kwargs_json  # evidence keeps the original null


def test_the_fk_shapes_module_loads_without_the_tuning_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The platform runner imports this module for its fixture builders on an engine without
    # RunTuning, so the adapter (which needs it) must load only inside the engine-direct run.
    monkeypatch.setitem(sys.modules, "run_kwargs", None)  # a blocked import raises ImportError
    monkeypatch.delitem(sys.modules, "stage2c_fk_shapes")
    import importlib

    module = importlib.import_module("stage2c_fk_shapes")
    assert callable(module.run_cell)
    monkeypatch.setitem(sys.modules, "stage2c_fk_shapes", stage2c_fk_shapes)


@pytest.mark.parametrize(
    "bad", [{"no_such_field": True}, {"probe_routing": "no"}, [1], "x"], ids=repr
)
def test_a_malformed_tuning_object_is_refused_without_its_values(bad: Any) -> None:
    with pytest.raises(ValueError) as caught:
        run_kwargs.normalize_run_kwargs({"tuning": bad})
    assert "no_such_field" not in str(caught.value)
    assert "'no'" not in str(caught.value)


def test_a_non_boolean_legacy_switch_is_refused() -> None:
    with pytest.raises(ValueError):
        run_kwargs.normalize_run_kwargs({"use_probe_routing": "sentinel-value"})


def test_the_oracle_turns_only_unified_slice_off_and_keeps_the_rest() -> None:
    base = {"auto_chunk": False, "tuning": RunTuning(probe_routing=False)}
    oracle = run_kwargs.oracle_run_kwargs(base)
    assert oracle["tuning"] == dataclasses.replace(base["tuning"], unified_slice=False)
    assert oracle["auto_chunk"] is False
    assert base["tuning"].unified_slice is True  # the active leg is not touched
    assert run_kwargs.oracle_run_kwargs({})["tuning"] == RunTuning(unified_slice=False)


# ------------------------------- the four readers with the recorded R057-R059 switch


def _recorded(cell_id_prefix: str) -> dict[str, Any]:
    for line in _RECORDS.read_text().splitlines():
        row = json.loads(line)
        if row["cell_id"].startswith(cell_id_prefix):
            return row
    raise AssertionError("recorded cell missing")


def _records_digest() -> str:
    return hashlib.sha256(_RECORDS.read_bytes()).hexdigest()


@pytest.mark.parametrize("prefix", ["R057", "R058", "R059"])
def test_stage2c_reader_hands_the_engine_the_recorded_false_switch(
    spy: _Spy, scratch: Path, prefix: str
) -> None:
    before = _records_digest()
    row = _recorded(prefix)
    kwargs_json = row["params"]["run_kwargs"]
    assert kwargs_json["use_byte_estimate_routing"] is False
    spec = _handoff(
        {
            "id": row["cell_id"],
            "shape": row["shape"],
            "sizes": [int(n) // 50 for n in row["params"]["sizes"]],
            "run_kwargs": kwargs_json,
        }
    )

    record = stage2c_fk_shapes.run_cell(spec)

    (call,) = spy.calls
    assert call["tuning"].byte_estimate_routing is False
    assert "use_byte_estimate_routing" not in call
    assert record["params"]["run_kwargs"] == kwargs_json
    assert json.loads(json.dumps(record))["params"]["run_kwargs"] == kwargs_json
    assert _records_digest() == before


def test_stage2d_fk_backend_reader_hands_the_engine_the_false_switch(
    spy: _Spy, scratch: Path
) -> None:
    from decoy_engine.execution._pandas_adapter import PandasExecutionAdapter

    adapter_run = PandasExecutionAdapter.run
    kwargs_json = {"use_byte_estimate_routing": False}
    spec = _handoff({"id": "T_fk", "sizes": [200, 800], "run_kwargs": kwargs_json})

    record = stage2d_fk_backend.run_cell(spec)  # the real runner, its call counters installed

    (call,) = spy.calls
    assert call["tuning"] == RunTuning(byte_estimate_routing=False)
    assert "use_byte_estimate_routing" not in call
    assert record["params"]["run_kwargs"] == kwargs_json
    assert sum(record["adapter_call_counts"].values()) > 0, "the counters saw the run"
    assert PandasExecutionAdapter.run is adapter_run, "the counters are removed after the run"
    json.dumps(record)


def test_stage2d_faker_reader_hands_the_engine_the_false_switch(spy: _Spy, scratch: Path) -> None:
    import decoy_engine.generation.pool._sampler as sampler

    selector = sampler.compiled_index_kernel
    kwargs_json = {"use_byte_estimate_routing": False}
    spec = _handoff(
        {"id": "T_faker", "variant": "r023_generate_only", "rows": 500, "run_kwargs": kwargs_json}
    )

    record = stage2d_faker_compiled.run_cell(spec)

    (call,) = spy.calls
    assert call["tuning"] == RunTuning(byte_estimate_routing=False)
    assert "use_byte_estimate_routing" not in call
    assert record["params"]["run_kwargs"] == kwargs_json
    assert sampler.compiled_index_kernel is selector, "the kernel counter is removed after the run"
    json.dumps(record)


@pytest.mark.parametrize("kind", ["generate_only", "mask_generate"])
def test_probe_generate_records_keep_the_replay_kwargs(spy: _Spy, scratch: Path, kind: str) -> None:
    kwargs_json = {"use_probe_routing": False}
    spec = _handoff({"id": f"T_{kind}", "kind": kind, "rows": 500, "run_kwargs": kwargs_json})

    runner = probe.run_generate_only if kind == "generate_only" else probe.run_mask_generate
    record = runner(spec)

    (call,) = spy.calls
    assert call["tuning"] == RunTuning(probe_routing=False)
    assert record["params"]["run_kwargs"] == kwargs_json
    assert json.loads(json.dumps(record))["params"]["run_kwargs"] == kwargs_json
