"""E2a: `RunTuning` holds the six rollout switches of `run_pipeline` (pre-freeze plan 4.3).

AT-E2a: a `tuning=` field reaches the run exactly as its old keyword does.
AT-E2b: a non-default old keyword together with `tuning=` is a `TypeError` naming both.
AT-E2c: the stability census places `RunTuning` in the experimental tier.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import decoy_engine
from decoy_engine import reasons
from decoy_engine.contracts import stability
from decoy_engine.execution import ExecutionError, _pipeline_context, run_pipeline
from decoy_engine.execution.pipeline import RunTuning, route_summary
from tests.unit.execution import _auto_chunk_support as support

pytestmark = pytest.mark.filterwarnings("ignore")

# (RunTuning field, old run_pipeline keyword, build_run_context keyword, non-default value)
SWITCHES: tuple[tuple[str, str, str, bool], ...] = (
    ("chunked_dispatcher", "chunked_dispatcher_enabled", "chunked_dispatcher_enabled", False),
    ("multi_table_dispatch", "multi_table_dispatch_enabled", "multi_table_dispatch_enabled", False),
    ("unified_slice", "unified_slice_enabled", "unified_slice_enabled", False),
    ("byte_estimate_routing", "use_byte_estimate_routing", "use_byte_estimate_routing", False),
    ("probe_routing", "use_probe_routing", "use_probe_routing", False),
    ("resident_fallback", "resident_fallback", "resident_fallback", True),
)
CONTEXT_KEYWORDS = tuple(row[2] for row in SWITCHES)
# Written out by hand, not derived from SWITCHES, so a wrong mapping cannot agree with itself.
DEFAULT_CONTEXT: dict[str, bool] = {
    "chunked_dispatcher_enabled": True,
    "multi_table_dispatch_enabled": True,
    "unified_slice_enabled": True,
    "use_byte_estimate_routing": True,
    "use_probe_routing": True,
    "resident_fallback": False,
}


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    table = pa.table({"r": pa.array([f"v{i}" for i in range(support.ROWS)])})
    path = support.write_source(table, tmp_path / "t.parquet")
    return support.make_cfg([support.redact_col("r")], path=path), {support.TABLE: table}


def _run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **switches: Any
) -> tuple[dict[str, Any], Any]:
    """Run the fixture; return the switch values the context builder got and the route summary."""
    seen: dict[str, Any] = {}
    real = _pipeline_context.build_run_context

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.update({name: kwargs[name] for name in CONTEXT_KEYWORDS})
        return real(*args, **kwargs)

    cfg, sources = _job(tmp_path)
    with monkeypatch.context() as scope:
        scope.setattr(_pipeline_context, "build_run_context", spy)
        result = run_pipeline(cfg, sources, **support.run_kwargs(**switches))
    return seen, route_summary(result.quality_metrics)


def test_default_tuning_is_the_default_switches() -> None:
    tuning = RunTuning()
    assert {row[0]: getattr(tuning, row[0]) for row in SWITCHES} == {
        "chunked_dispatcher": True,
        "multi_table_dispatch": True,
        "unified_slice": True,
        "byte_estimate_routing": True,
        "probe_routing": True,
        "resident_fallback": False,
    }
    assert [f.name for f in dataclasses.fields(RunTuning)] == [row[0] for row in SWITCHES]


def test_run_tuning_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        RunTuning().probe_routing = False  # type: ignore[misc]


@pytest.mark.parametrize(("field", "keyword", "context_keyword", "value"), SWITCHES)
def test_at_e2a_tuning_field_equals_the_old_keyword(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
    keyword: str,
    context_keyword: str,
    value: bool,
) -> None:
    via_keyword, summary_keyword = _run(monkeypatch, tmp_path, **{keyword: value})
    via_tuning, summary_tuning = _run(monkeypatch, tmp_path, tuning=RunTuning(**{field: value}))
    baseline, _ = _run(monkeypatch, tmp_path)
    expected = {**DEFAULT_CONTEXT, context_keyword: value}
    assert via_keyword == expected
    assert via_tuning == expected
    assert baseline == DEFAULT_CONTEXT
    assert summary_tuning == summary_keyword


def test_at_e2a_no_tuning_runs_as_before(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen, _ = _run(monkeypatch, tmp_path, tuning=None)
    assert seen == DEFAULT_CONTEXT


@pytest.mark.parametrize(("field", "keyword", "context_keyword", "value"), SWITCHES)
def test_at_e2b_tuning_with_a_non_default_old_keyword_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
    keyword: str,
    context_keyword: str,
    value: bool,
) -> None:
    cfg, sources = _job(tmp_path)
    with pytest.raises(TypeError) as err:
        run_pipeline(cfg, sources, tuning=RunTuning(), **support.run_kwargs(**{keyword: value}))
    assert "tuning" in str(err.value)
    assert keyword in str(err.value)
    assert str(value) not in str(err.value)


@pytest.mark.parametrize(("field", "keyword", "context_keyword", "value"), SWITCHES)
def test_tuning_with_a_default_valued_old_keyword_is_allowed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    field: str,
    keyword: str,
    context_keyword: str,
    value: bool,
) -> None:
    """The six old keywords cannot tell "unset" from "default"; only a non-default value conflicts."""
    seen, _ = _run(
        monkeypatch, tmp_path, tuning=RunTuning(**{field: value}), **{keyword: not value}
    )
    assert seen[context_keyword] is value


def test_the_refusal_names_every_conflicting_keyword(tmp_path: Path) -> None:
    cfg, sources = _job(tmp_path)
    with pytest.raises(TypeError) as err:
        run_pipeline(
            cfg,
            sources,
            tuning=RunTuning(),
            **support.run_kwargs(unified_slice_enabled=False, resident_fallback=True),
        )
    assert "unified_slice_enabled" in str(err.value)
    assert "resident_fallback" in str(err.value)


def test_tuning_of_the_wrong_type_is_refused(tmp_path: Path) -> None:
    cfg, sources = _job(tmp_path)
    with pytest.raises(TypeError, match="tuning"):
        run_pipeline(cfg, sources, tuning={"unified_slice": False}, **support.run_kwargs())  # type: ignore[arg-type]


def test_a_run_tuning_subclass_instance_is_accepted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Narrowed(RunTuning):
        pass

    seen, _ = _run(monkeypatch, tmp_path, tuning=Narrowed(probe_routing=False))
    assert seen == {**DEFAULT_CONTEXT, "use_probe_routing": False}


def test_a_non_bool_switch_is_refused_without_echoing_its_value(tmp_path: Path) -> None:
    marker = "private-marker-7f3a"
    cfg, sources = _job(tmp_path)
    with pytest.raises(ExecutionError) as err:
        run_pipeline(
            cfg,
            sources,
            tuning=RunTuning(probe_routing=marker),  # type: ignore[arg-type]
            **support.run_kwargs(),
        )
    assert err.value.code == reasons.runtime.INVALID_EXECUTION_KNOB
    assert str(err.value) == str(
        reasons.safe_reason_summary(err.value.code.namespace, err.value.code)
    )
    assert marker not in str(err.value)
    assert marker not in repr(err.value)


def test_at_e2c_run_tuning_is_in_the_experimental_tier() -> None:
    assert ("decoy_engine.execution.pipeline._run_tuning", "RunTuning") in (
        stability.EXPERIMENTAL_OBJECTS
    )
    assert decoy_engine.RunTuning is RunTuning
    assert (RunTuning.__doc__ or "").startswith("Experimental:")


def test_from_json_builds_a_run_tuning_from_known_boolean_fields() -> None:
    assert RunTuning.from_json({}) == RunTuning()
    assert RunTuning.from_json({"probe_routing": False}) == RunTuning(probe_routing=False)


@pytest.mark.parametrize(
    "bad",
    [
        {"no-such-field": True},
        {"probe_routing": 0},
        {"probe_routing": "no-such-value"},
        [True],
        None,
    ],
    ids=repr,
)
def test_from_json_refuses_anything_else_without_echoing_it(bad: Any) -> None:
    with pytest.raises(ValueError) as caught:
        RunTuning.from_json(bad)
    assert "no-such" not in str(caught.value)
