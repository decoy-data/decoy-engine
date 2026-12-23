"""Task 4.5 D9 + route activation (2026-09-20): ISOLATED-WORKER.

`_isolated_worker.py`'s spawned child ALWAYS hands `run_pipeline` a
`ParquetTransactionalSink` (`_isolated_worker.py:225`). Before activation the
unified slice declined on `sink is not None`; after activation the sink is no
longer a decline (it is inert on the full-frame route), so admission is decided
by the rest of the predicate.

Two shapes are exercised over a REAL spawned child (not the in-process
`isolate=False` fallback, which never sets a sink):

- A CSV source, plain string column, resident and profiled the same way (Track
  A Option 2 widened admission to {parquet, csv, fixed_width}): the flag-on arm
  ACTIVATES; the flag-off arm never does (the lane is off entirely); the
  resident-vs-streamed staging classification is byte-for-byte unchanged either
  way, since that is a staging question, not a masking-route one.
- A Parquet source in the admitted domain now ACTIVATES when the flag is omitted
  (the new default) and matches the explicit-`False` legacy run exactly, staged
  through `_finalize_outputs` (never the sink). This is the sink-present
  certification extension: the D9 parity arms carry no sink, so this is the first
  proof the sink-bearing worker path is output-equivalent.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import (
    IsolatedRunResult,
    _isolated_run,
    _isolated_worker,
    run_pipeline_isolated,
)

ENGINE_VERSION = "unified-slice-isolated-worker-test"


def _config(tmp_path) -> dict:
    raw = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "t": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / "t.csv"),
            },
        },
        "tables": [{"name": "t", "columns": [{"name": "c", "strategy": "passthrough"}]}],
        "targets": {
            "t": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")},
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _sources(tmp_path) -> dict[str, pa.Table]:
    df = pd.DataFrame({"c": [f"v{i}" for i in range(20)]})
    df.to_csv(tmp_path / "t.csv", index=False)
    return {"t": pa.Table.from_pandas(df, preserve_index=False)}


@pytest.mark.parametrize("unified_slice_enabled", [False, True])
def test_isolated_worker_csv_classification_unchanged_by_the_flag(
    tmp_path, unified_slice_enabled: bool
) -> None:
    cfg = _config(tmp_path)
    sources = _sources(tmp_path)

    result = run_pipeline_isolated(
        cfg,
        sources,
        engine_version=ENGINE_VERSION,
        tuning=RunTuning(unified_slice=unified_slice_enabled),
    )

    assert isinstance(result, IsolatedRunResult)
    assert result.outcome == "completed"
    assert result.isolated is True
    execution = result.quality_metrics.get("execution") or {}
    # A CSV source is now admissible (Track A Option 2 widened the format check
    # to {parquet, csv, fixed_width}); this plain string column is resident- and
    # profile-agreeing either way, so it activates when the flag is on. The
    # resident-vs-streamed STAGING classification is a separate question from
    # the masking route and reads identically regardless of the flag.
    assert execution.get("outputs_streamed") is False
    assert execution.get("loaded_fully_in_memory") is True
    if unified_slice_enabled:
        assert "unified_slice_activation" in result.quality_metrics
        leaf = result.quality_metrics["unified_slice_activation"]
        assert leaf["activated"] is True
        assert all(evidence["executed"] is True for evidence in leaf["nodes"].values())
    else:
        assert "unified_slice_activation" not in result.quality_metrics
    assert result.outputs is not None
    assert result.outputs["t"].column("c").to_pylist() == [f"v{i}" for i in range(20)]


def _parquet_config(tmp_path) -> dict:
    raw = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")},
        },
        "tables": [{"name": "t", "columns": [{"name": "c", "strategy": "passthrough"}]}],
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")},
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _parquet_sources(tmp_path) -> dict[str, pa.Table]:
    table = pa.table({"c": pa.array([f"v{i}" for i in range(20)], type=pa.string())})
    pq.write_table(table, tmp_path / "t.parquet")
    return {"t": table}


def test_isolated_worker_parquet_activates_and_matches_legacy(tmp_path) -> None:
    # The sink-present certification extension. A Parquet source in the admitted
    # domain, run through a REAL spawned worker (which always attaches a
    # ParquetTransactionalSink): the omitted-flag arm takes the new default (the
    # unified lane activates), the explicit-False arm takes the legacy route, and
    # the two are output-equivalent. Staging goes through `_finalize_outputs` in
    # both (outputs resident, not streamed through the sink).
    cfg = _parquet_config(tmp_path)
    sources = _parquet_sources(tmp_path)

    on = run_pipeline_isolated(cfg, sources, engine_version=ENGINE_VERSION)
    off = run_pipeline_isolated(
        cfg, sources, engine_version=ENGINE_VERSION, tuning=RunTuning(unified_slice=False)
    )

    for result in (on, off):
        assert isinstance(result, IsolatedRunResult)
        assert result.outcome == "completed"
        assert result.isolated is True
        execution = result.quality_metrics.get("execution") or {}
        # Both stage the resident outputs via `_finalize_outputs`, not the sink.
        assert execution.get("outputs_streamed") is False
        assert execution.get("loaded_fully_in_memory") is True

    expected = [f"v{i}" for i in range(20)]
    assert on.outputs["t"].column("c").to_pylist() == expected
    assert off.outputs["t"].column("c").to_pylist() == expected
    # Staged-output schema + values are identical across the two routes.
    assert on.outputs["t"].schema.equals(off.outputs["t"].schema, check_metadata=True)
    assert on.outputs["t"].equals(off.outputs["t"])
    assert on.table_kinds == off.table_kinds

    # The omitted-flag (default-on) arm carries the activation leaf; the explicit-
    # False arm does not. Every other quality_metrics key matches.
    assert "unified_slice_activation" in on.quality_metrics
    assert "unified_slice_activation" not in off.quality_metrics
    assert "unified_slice_decline" not in on.quality_metrics
    assert "unified_slice_decline" not in off.quality_metrics
    leaf = on.quality_metrics["unified_slice_activation"]
    assert leaf["activated"] is True
    # The activation leaf covers the admitted node(s), each executed.
    assert leaf["nodes"], "activation evidence must cover at least one node"
    assert all(evidence["executed"] is True for evidence in leaf["nodes"].values())
    # plan_hash is an observable identity: it must survive the worker's
    # quality_metrics serialization (round-trips through the spawned child's
    # result envelope) as a well-formed non-empty string. Task 4.7 removed the
    # `native_route_enabled` hash input, which shifts plan_hash by a constant
    # but must not drop it.
    assert isinstance(leaf["plan_hash"], str) and leaf["plan_hash"]
    # Every other quality_metrics entry is value-identical to the legacy route:
    # the D9 parity contract (`_assert_quality_metrics_parity`) drops ONLY the
    # activation leaf and then asserts full equality, so the same holds here.
    on_without_leaf = {
        k: v for k, v in on.quality_metrics.items() if k != "unified_slice_activation"
    }
    assert on_without_leaf == off.quality_metrics


# ----------------------------------------------------------------- tuning= over the worker hop


@dataclasses.dataclass(frozen=True, slots=True)
class _TunedWithExtra(RunTuning):
    """A caller subclass: only the base fields may cross the process boundary."""

    extra_note: str = "caller-only"


def test_isolated_worker_honours_tuning_over_the_real_hop(tmp_path) -> None:
    cfg = _parquet_config(tmp_path)
    sources = _parquet_sources(tmp_path)

    default = run_pipeline_isolated(cfg, sources, engine_version=ENGINE_VERSION)
    tuned = run_pipeline_isolated(
        cfg,
        sources,
        engine_version=ENGINE_VERSION,
        tuning=_TunedWithExtra(unified_slice=False),
    )

    assert default.outcome == "completed"
    assert tuned.outcome == "completed"
    assert default.outputs["t"].equals(tuned.outputs["t"])
    assert "unified_slice_activation" in default.quality_metrics
    assert "unified_slice_activation" not in tuned.quality_metrics


def _payload_kwargs(tmp_path: Path, **kwargs: Any) -> dict[str, Any]:
    sources = _parquet_sources(tmp_path)
    work_root = tmp_path / f"work{len(list(tmp_path.glob('work*')))}"
    work_root.mkdir()
    path = _isolated_run._write_payload(
        work_root,
        _parquet_config(tmp_path),
        sources,
        {"engine_version": ENGINE_VERSION, **kwargs},
        None,
        "data",
        work_root / "out",
    )
    payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return payload


def test_payload_tells_a_missing_tuning_from_an_explicit_none(tmp_path) -> None:
    assert "tuning" not in _payload_kwargs(tmp_path)["kwargs"]
    explicit = _payload_kwargs(tmp_path, tuning=None)["kwargs"]
    assert "tuning" in explicit
    assert explicit["tuning"] is None


def test_payload_carries_the_base_fields_of_a_run_tuning_only(tmp_path) -> None:
    kwargs = _payload_kwargs(tmp_path, tuning=_TunedWithExtra(unified_slice=False))["kwargs"]

    assert kwargs["tuning"] == {
        "chunked_dispatcher": True,
        "multi_table_dispatch": True,
        "unified_slice": False,
        "byte_estimate_routing": True,
        "probe_routing": True,
        "resident_fallback": False,
    }


def test_a_caller_dict_for_tuning_is_refused_before_any_spawn(tmp_path) -> None:
    with pytest.raises(ValueError):
        run_pipeline_isolated(
            _parquet_config(tmp_path),
            _parquet_sources(tmp_path),
            engine_version=ENGINE_VERSION,
            tuning={"unified_slice": False},
        )


_SENTINEL = "SENTINEL-value-7f3a"


@pytest.mark.parametrize(
    "bad_tuning",
    [{"unified_slice": _SENTINEL}, {"unified_slice": 0}, {_SENTINEL: True}, [True], _SENTINEL, 1],
    ids=["non_boolean", "falsy_integer", "unknown_field", "list", "string", "number"],
)
def test_the_worker_fails_closed_on_a_bad_tuning_payload_without_the_value(
    tmp_path, bad_tuning: Any
) -> None:
    payload = _payload_kwargs(tmp_path, tuning=RunTuning())
    payload["kwargs"]["tuning"] = bad_tuning
    payload["staging_output_dir"] = str(tmp_path / "staged")

    envelope = _isolated_worker._run(payload)

    assert envelope["outcome"] == "crashed"
    assert _SENTINEL not in json.dumps(envelope)


def test_the_worker_completes_the_same_payload_with_a_valid_tuning(tmp_path) -> None:
    # The control for the refusals above: the payload is sound, so only the tuning decides.
    payload = _payload_kwargs(tmp_path, tuning=RunTuning(unified_slice=False))
    payload["staging_output_dir"] = str(tmp_path / "staged")

    envelope = _isolated_worker._run(payload)

    assert envelope["outcome"] == "completed"
    assert "unified_slice_activation" not in envelope["quality_metrics"]


@pytest.mark.parametrize(
    "bad_tuning",
    [{"unified_slice": _SENTINEL}, {"unified_slice": 0}, {_SENTINEL: True}, [True], _SENTINEL],
    ids=["non_boolean", "falsy_integer", "unknown_field", "list", "string"],
)
def test_the_decoder_refuses_a_bad_tuning_before_the_run_starts(
    tmp_path, monkeypatch: pytest.MonkeyPatch, bad_tuning: Any
) -> None:
    # The engine's own strict-bool check would also refuse these later, so assert here that the
    # decode step is what stops them: the decoder raises fixed text and `run_pipeline` is never
    # entered.
    with pytest.raises(ValueError) as caught:
        _isolated_worker._decode_kwargs({"tuning": bad_tuning})
    assert _SENTINEL not in str(caught.value)

    entered: list[bool] = []
    monkeypatch.setattr(_isolated_worker, "run_pipeline", lambda *a, **k: entered.append(True))
    payload = _payload_kwargs(tmp_path, tuning=RunTuning())
    payload["kwargs"]["tuning"] = bad_tuning
    payload["staging_output_dir"] = str(tmp_path / "staged")

    envelope = _isolated_worker._run(payload)

    assert envelope["outcome"] == "crashed"
    assert _SENTINEL not in json.dumps(envelope)
    assert entered == []
