"""Every route of a run hands the column checks typed sources, and the collected sequential
route judges them as the others do. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.pipeline.post_scan import _gate, _judge
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _failed, _texts
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job


def _run(folder: Path, route: str, texts: dict[str, list[str]], *, sink: bool) -> Any:
    config = _job(folder, route, texts)
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs = dict(ROUTES[route])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(folder / "out")
    return run_pipeline(config, sources, engine_version="typed", **knobs)


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
@pytest.mark.parametrize("route", ROUTES)
def test_the_gate_hands_the_checks_typed_sources(
    route: str, sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if route == "chunked" and not sink:
        pytest.skip("a stream run needs a sink")
    seen: list[Any] = []

    def spy_on(module: Any, name: str, keyword: str) -> None:
        real = getattr(module, name)

        def spy(*args: Any, **kwargs: Any) -> Any:
            if "_judged" not in kwargs:  # the report of judged tables holds no source
                seen.append(kwargs.get(keyword))
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, spy)

    # A run that judged its tables one by one hands the typed source to `judge_frames`; the report
    # it puts together after reads none.
    spy_on(_judge, "judge_frames", "typed")
    spy_on(_gate, "run_post_mask", "_typed")
    spy_on(_gate, "run_post_mask_tables", "_typed")

    _run(tmp_path, route, _texts(), sink=sink)

    assert seen and None not in seen


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_a_padded_string_left_unchanged_blocks_on_the_sequential_route(
    sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = HashStrategyHandler.run

    def run(self: Any, df: Any, name: str, plan: Any, ctx: Any) -> Any:
        return (df, []) if name == "s" else real(self, df, name, plan, ctx)

    monkeypatch.setattr(HashStrategyHandler, "run", run)
    texts = _texts()
    texts["s"] = [f"  name{i} " for i in range(len(texts["s"]))]

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(tmp_path, "sequential", texts, sink=sink)

    assert "s" in _failed(blocked.value.report)
