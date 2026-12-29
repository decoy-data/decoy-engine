"""Judging the key types opens no file: it takes the schemas that its caller has read."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import plan as engine_plan
from decoy_engine import profile as engine_profile
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _pipeline_generate_mask, run_pipeline
from decoy_engine.execution.out_of_core import _preflight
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


def _text_job(folder: Path) -> dict[str, Any]:
    keys = [str(i) for i in IDS]
    parent = pa.table({"cust_id": keys, "who": list("abc")})
    child = pa.table({"cust_id": keys, "item": list("xyz")})
    return _job(folder, "parquet", "parquet", tables=(parent, child))


def _subset(config: dict[str, Any]) -> dict[str, Any]:
    seed = {
        "table": "customers",
        "mode": "keys",
        "key_columns": ["cust_id"],
        "keys": [[str(IDS[0])]],
    }
    config["subset"] = {"seeds": [seed]}
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("mode", ["auto", "full_frame", "out_of_core", "sequential", "subset"])
def test_a_run_opens_each_file_as_often_as_without_the_judge(
    mode: str, tmp_path: Path, opens: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _text_job(tmp_path)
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
    monkeypatch.setattr(_pipeline_generate_mask, "refuse_unmatchable_keys", lambda *_args: None)
    monkeypatch.setattr(_pipeline_generate_mask, "edge_schemas", lambda *_tables: {})
    assert judged == run()


def test_a_capture_opens_no_file_between_the_profile_and_the_plan(
    tmp_path: Path, opens: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _text_job(tmp_path)
    at: dict[str, int] = {}
    profile, compiled = engine_profile.profile_source, engine_plan.compile_plan

    def profiled(*args: Any, **kwargs: Any) -> Any:
        found = profile(*args, **kwargs)
        at["profile"] = len(opens)
        return found

    def planned(*args: Any, **kwargs: Any) -> Any:
        at["plan"] = len(opens)
        return compiled(*args, **kwargs)

    monkeypatch.setattr(engine_profile, "profile_source", profiled)
    monkeypatch.setattr(engine_plan, "compile_plan", planned)
    _snapshot.capture_physical_plan_inputs(config, _sources(config), engine_version="e")
    assert at["profile"] == at["plan"] > 0


def test_the_out_of_core_preflight_hands_over_the_schemas_it_has_read(
    tmp_path: Path, opens: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _text_job(tmp_path)
    at: dict[str, int] = {}
    admit, judge = _preflight.check_out_of_core_compatibility, _preflight.refuse_unmatchable_keys

    def admitted(*args: Any, **kwargs: Any) -> Any:
        found = admit(*args, **kwargs)
        at["admitted"] = len(opens)
        return found

    def judged(*args: Any) -> None:
        at["judged"] = len(opens)
        judge(*args)

    monkeypatch.setattr(_preflight, "check_out_of_core_compatibility", admitted)
    monkeypatch.setattr(_preflight, "refuse_unmatchable_keys", judged)
    run_pipeline(
        config,
        sources=_sources(config),
        engine_version="e",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode="out_of_core",
    )
    assert at["admitted"] == at["judged"] > 0
