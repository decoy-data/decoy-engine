"""Judging the key types opens no file: it takes the schemas that its caller has read."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _pipeline_generate_mask, run_pipeline
from decoy_engine.execution.physical import _snapshot
from decoy_engine.plan.checks import _relationship_keys
from decoy_engine.profile import LazySource, build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.mixed_keys.test_refusals import IDS, _job


@pytest.fixture
def opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The table of each open of a lazy source."""
    seen: list[str] = []
    opened = LazySource._handle

    def counted(self: LazySource) -> Any:
        seen.append(self.field_key)
        return opened(self)

    monkeypatch.setattr(LazySource, "_handle", counted)
    return seen


def _sources(config: dict[str, Any]) -> dict[str, Any]:
    return {n: build_lazy_source(n, spec) for n, spec in config["sources"].items()}


def _subset(config: dict[str, Any]) -> dict[str, Any]:
    seed = {"table": "customers", "mode": "keys", "key_columns": ["cust_id"], "keys": [[IDS[0]]]}
    config["subset"] = {"seeds": [seed]}
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("mode", ["auto", "full_frame", "out_of_core", "sequential", "subset"])
def test_a_run_opens_each_file_as_often_as_without_the_judge(
    mode: str, tmp_path: Path, opens: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _job(tmp_path, "parquet", "parquet")
    route = {} if mode == "subset" else {"execution_mode": mode}
    config = _subset(config) if mode == "subset" else config

    def run() -> list[str]:
        opens.clear()
        run_pipeline(
            config,
            sources=_sources(config),
            engine_version="e",
            key_provider=THROWAWAY_KEY_PROVIDER,
            **route,
        )
        return sorted(opens)

    judged = run()
    monkeypatch.setattr(_relationship_keys, "_pairs", lambda _config: iter(()))
    monkeypatch.setattr(_relationship_keys, "edge_schemas", lambda *_tables: {})
    monkeypatch.setattr(_pipeline_generate_mask, "edge_schemas", lambda *_tables: {})
    assert judged == run()


def test_a_capture_opens_no_file_between_the_profile_and_the_plan(
    tmp_path: Path, opens: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _job(tmp_path, "parquet", "parquet")
    at: dict[str, int] = {}
    profile, compiled = _snapshot.profile_source, _snapshot.compile_plan

    def profiled(*args: Any, **kwargs: Any) -> Any:
        found = profile(*args, **kwargs)
        at["profile"] = len(opens)
        return found

    def planned(*args: Any, **kwargs: Any) -> Any:
        at["plan"] = len(opens)
        return compiled(*args, **kwargs)

    monkeypatch.setattr(_snapshot, "profile_source", profiled)
    monkeypatch.setattr(_snapshot, "compile_plan", planned)
    _snapshot.capture_physical_plan_inputs(config, _sources(config), engine_version="e")
    assert at["profile"] == at["plan"] > 0
