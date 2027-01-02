"""A leaking column never leaves a clean report because nothing judged it. For each route, source
kind and sink, a run ends blocked by the check, or refused with one exact code, or (the three
known gaps) returns deferred. Each blocked case asserts the route that ran and that the planted
mask really ran; no case is skipped and no broad exception class passes. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import _mask
from decoy_engine.profile import build_lazy_source
from tests._declared_schema import file_schemas
from tests.unit.execution._r3_scenarios import without_companion
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _texts, _unchanged
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job
from tests.unit.execution.post_scan.test_loader_tee import _Routes

BLOCKED = ("blocked", "finding_blocked")
UNREADABLE = ("refused", "post_scan_integrity_sink_unreadable")
NO_STREAM = ("refused", "streaming_unavailable")
# The route returns the leaking table with the deferred stamp: a loader on a route that keeps no
# key scratch copy is only reported. Known gap, listed in the release notes of the check.
DEFERRED = ("deferred", None)

EXPECTED: dict[tuple[str, str, bool], tuple[str, str | None]] = {}
RAN_AS = {
    "full-frame": "full_frame",
    "mixed": "mixed",
    "out-of-core": "out_of_core",
    "sequential": "sequential",
    "chunked": "full_frame",  # the chunked lane runs inside the full-frame route
}
for _route in ROUTES:
    for _kind in ("lazy", "resident", "loader"):
        for _sink in (True, False):
            if _route == "chunked" and not _sink:
                continue  # a stream run needs a sink
            if _kind == "loader" and _route != "sequential":
                outcome = UNREADABLE if _sink else DEFERRED
                if _route == "chunked":
                    outcome = NO_STREAM
            elif _route == "chunked" and _kind == "resident":
                outcome = NO_STREAM
            else:
                outcome = BLOCKED
            EXPECTED[(_route, _kind, _sink)] = outcome

GAPS = [k for k, v in EXPECTED.items() if v == DEFERRED]


def _leak(monkeypatch: pytest.MonkeyPatch, fired: list[str]) -> None:
    """The mask of `s` does not fire, in the handlers and in the out-of-core masker."""
    _unchanged(monkeypatch, "s")
    real_run = HashStrategyHandler.run

    def run(self: Any, df: Any, name: str, plan: Any, ctx: Any) -> Any:
        if name == "s":
            fired.append(name)
        return real_run(self, df, name, plan, ctx)

    monkeypatch.setattr(HashStrategyHandler, "run", run)
    real_column = _mask.mask_column

    def column(values: Any, seed: Any, mask_key: bytes, **kwargs: Any) -> Any:
        if kwargs.get("column") == "s":
            fired.append("s")
            return values
        return real_column(values, seed, mask_key, **kwargs)

    monkeypatch.setattr(_mask, "mask_column", column)


def _table(config: dict[str, Any], schemas: dict[str, pa.Schema], name: str) -> pa.Table:
    types = pacsv.ConvertOptions(column_types=schemas[name])
    return pacsv.read_csv(config["sources"][name]["path"], convert_options=types)


def _inputs(config: dict[str, Any], kind: str) -> dict[str, Any]:
    schemas = file_schemas(config)
    if kind == "lazy":
        return {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    if kind == "resident":
        return {n: _table(config, schemas, n) for n in config["sources"]}
    return {}


def _go(key: tuple[str, str, bool], folder: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    route, kind, sink = key
    fired: list[str] = []
    _leak(monkeypatch, fired)
    config = _job(folder, route, _texts())
    routes = _Routes()
    knobs = {**ROUTES[route], "progress": routes}
    if sink:
        knobs["sink"] = ParquetTransactionalSink(folder / "out")
    if kind == "loader":
        schemas = file_schemas(config)
        knobs["source_loader"] = lambda name: _table(config, schemas, name)
        knobs["source_loader_schemas"] = schemas
    try:
        with without_companion():  # the leak is a stubbed Python handler
            result = run_pipeline(config, _inputs(config, kind), engine_version="judged", **knobs)
    except Exception as exc:
        return exc, fired, routes.seen
    return result, fired, routes.seen


@pytest.mark.parametrize("key", [k for k in EXPECTED if k not in GAPS], ids=str)
def test_a_leaking_column_is_blocked_or_refused_by_name(
    key: tuple[str, str, bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    what, fired, seen = _go(key, tmp_path, monkeypatch)
    kind, code = EXPECTED[key]

    assert isinstance(what, Exception), "a leaking run returned its output"
    assert getattr(what, "code", None) is not None or kind == "blocked"
    if kind == "blocked":
        assert type(what).__name__ == "PostScanBlockedError"
        assert what.report["verdict"]["codes"] == [{"namespace": "post_scan", "code": code}]
        assert fired, "the planted mask did not run"
        assert RAN_AS[key[0]] in seen
    else:
        assert getattr(what.code, "code", what.code) == code


@pytest.mark.parametrize("key", GAPS, ids=str)
def test_a_deferred_loader_run_says_it_was_not_judged(
    key: tuple[str, str, bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    what, _fired, _seen = _go(key, tmp_path, monkeypatch)
    assert not isinstance(what, Exception)
    assert "post_scan_gate_deferred" in what.quality_metrics


@pytest.mark.xfail(
    strict=True,
    reason="a loader on full frame, mixed and out of core is deferred and returns its output",
)
@pytest.mark.parametrize("key", GAPS, ids=str)
def test_a_deferred_loader_run_returns_no_leaking_output(
    key: tuple[str, str, bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    what, _fired, _seen = _go(key, tmp_path, monkeypatch)
    assert isinstance(what, Exception), "the leaking output crossed the API before the verdict"
