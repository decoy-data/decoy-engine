"""With post-scan integrity on, a typed column's source is compared by its declared type on every
way through a route. A value a mask left unchanged is then found however the source spells it.
All values are made up."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import DeclaredCastRun, profile_descriptors
from decoy_engine.execution import _pipeline_auto_chunk, run_pipeline
from decoy_engine.execution._strategies._bucketize import BucketizeStrategyHandler
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._strategies._top_code import TopCodeStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.native import _operator_step
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.acceptance._f06_support import PROTECTED_QUARANTINE
from tests.acceptance.test_f06_route_parity import _runtime as quarantine_runtime

ROWS = 40
_NEEDS_COMPANION = pytest.mark.skipif(
    importlib.util.find_spec("decoy_engine_native") is None,
    reason="decoy-engine-native companion not installed; the companion-present CI job covers this",
)
# `collected` is the chunked run a caller with no sink gets: the automatic chunked lane, its
# output gathered before it is handed back.
WAYS = ("chunked", "collected", "resident-file", "resident-table")
HANDLERS = (
    HashStrategyHandler,
    DateShiftStrategyHandler,
    TopCodeStrategyHandler,
    BucketizeStrategyHandler,
)
INTEGER: dict[str, Any] = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
MASKS: dict[str, dict[str, Any]] = {
    "n": {"strategy": "hash", "namespace": "n", **INTEGER},
    "d": {
        "strategy": "date_shift",
        "namespace": "d",
        "provider_config": {"min_days": 1, "max_days": 9},
        "logical_type": "date",
        "parse_format": {"id": "date/strptime/v1", "format": "%m/%d/%Y"},
    },
    "s": {"strategy": "hash", "namespace": "s"},
}


def _texts() -> dict[str, list[str]]:
    return {
        "n": [f"{i:06d}" for i in range(ROWS)],
        "d": [f"01/{1 + i % 28:02d}/2020" for i in range(ROWS)],
        "s": [f"name{i}" for i in range(ROWS)],
    }


def _config(
    folder: Path,
    texts: dict[str, list[str]],
    *,
    masks: dict[str, dict[str, Any]] = MASKS,
    policy: str = "fail",
    distribution: bool = False,
    protected: bool = False,
) -> dict[str, Any]:
    path = folder / "t.csv"
    rows = [",".join(row) for row in zip(*texts.values(), strict=True)]
    path.write_text("\n".join([",".join(texts), *rows]) + "\n", encoding="utf-8")
    columns = [
        {"name": n, **mask, **({"error_policy": policy} if "logical_type" in mask else {})}
        for n, mask in masks.items()
    ]
    post: dict[str, Any] = {"integrity": True}
    if distribution:
        post["distribution"] = {"tolerance_pct": 5}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": post,
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": str(path)}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    if protected:
        raw["protected_quarantine"] = PROTECTED_QUARANTINE
    return PipelineConfig.model_validate(raw).model_dump()


def _python_handlers() -> dict[str, Any]:
    """The run knobs that turn the compiled lane off, so a stubbed Python handler is what masks."""
    return {"tuning": RunTuning(unified_slice=False)}


def _run(
    config: dict[str, Any], way: str, folder: Path, texts: dict[str, list[str]], **extra: Any
) -> Any:
    folder.mkdir(exist_ok=True)
    if way == "resident-table":
        sources: Any = {"t": pa.table(texts)}
    else:
        sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    if way == "chunked":
        knobs: dict[str, Any] = {
            "sink": ParquetTransactionalSink(folder / "out"),
            "execution_mode": "stream",
            "chunk_size_rows": 7,
        }
    elif way == "collected":
        knobs = {"auto_chunk_threshold_rows": 10, "chunk_size_rows": 7}
    else:
        knobs = {
            "execution_mode": "full_frame",
            "auto_chunk": False,
            "tuning": RunTuning(unified_slice=False),
        }
    result = run_pipeline(config, sources, engine_version="cast-gate", **{**knobs, **extra})
    if way == "collected":
        assert result.quality_metrics["auto_chunk"]["output"]["mode"] == "resident"
        assert result.quality_metrics["auto_chunk"]["mode"] != "full_frame"
    return result


def _unchanged(monkeypatch: pytest.MonkeyPatch, column: str) -> None:
    """The mask of `column` does not fire: its handler hands the column back as it got it."""
    for handler in HANDLERS:

        def run(self: Any, df: Any, name: str, plan: Any, ctx: Any, real: Any = handler.run) -> Any:
            return (df, []) if name == column else real(self, df, name, plan, ctx)

        monkeypatch.setattr(handler, "run", run)


def _lane_spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The tables a chunk lane cast chunk by chunk."""
    lanes: list[str] = []
    real = _pipeline_auto_chunk._declared_wrap

    def spy(cast_run: Any, table: str, chunks: Any) -> Any:
        lanes.append(table)
        return real(cast_run, table, chunks)

    monkeypatch.setattr(_pipeline_auto_chunk, "_declared_wrap", spy)
    return lanes


def _normalized(report: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in report.items() if k != "generated_at"}


def _blocked_report(
    config: dict[str, Any], way: str, folder: Path, texts: dict[str, list[str]], **extra: Any
) -> dict[str, Any]:
    with pytest.raises(PostScanBlockedError) as blocked:
        _run(config, way, folder, texts, **extra)
    assert not list((folder / "out").glob("*.parquet"))
    return _normalized(blocked.value.report)


def _failed(report: dict[str, Any]) -> set[str]:
    return {f["column"] for f in report["policy_validation"] if f["severity"] == "fail"}


def _reports_by_way(
    config: dict[str, Any],
    ways: tuple[str, ...],
    folder: Path,
    texts: dict[str, list[str]],
    monkeypatch: pytest.MonkeyPatch,
    **extra: Any,
) -> list[dict[str, Any]]:
    """One blocked report per way, each way checked to have taken its own lane."""
    lanes = _lane_spy(monkeypatch)
    reports = []
    for way in ways:
        lanes.clear()
        reports.append(_blocked_report(config, way, folder / way, texts, **extra))
        assert bool(lanes) is (way in ("chunked", "collected")), way
    return reports


@pytest.mark.parametrize("column", ["n", "d"])
def test_an_unchanged_typed_value_blocks_however_the_source_spells_it(
    column: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = _texts()
    config = _config(tmp_path, texts)
    _unchanged(monkeypatch, column)

    reports = _reports_by_way(config, WAYS, tmp_path, texts, monkeypatch, **_python_handlers())

    assert _failed(reports[0]) == {column}
    assert all(report == reports[0] for report in reports[1:])


@pytest.mark.parametrize(
    ("mask", "ways"),
    [
        ({"strategy": "top_code", "provider_config": {"cap": 1000, "over_label": "over"}}, WAYS),
        # `bucketize` has no lane that streams into a sink.
        ({"strategy": "bucketize", "provider_config": {"width": 10}}, WAYS[1:]),
    ],
    ids=["top_code", "bucketize"],
)
def test_the_other_integer_masks_are_checked_the_same_way(
    mask: dict[str, Any],
    ways: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    texts = _texts()
    masks = {**MASKS, "n": {**mask, **INTEGER}}
    config = _config(tmp_path, texts, masks=masks)
    _unchanged(monkeypatch, "n")

    reports = [_blocked_report(config, way, tmp_path / way, texts) for way in ways]

    assert _failed(reports[0]) == {"n"}
    assert all(report == reports[0] for report in reports[1:])


@pytest.mark.parametrize("distribution", [False, True], ids=["plain", "distribution"])
@pytest.mark.parametrize("policy", ["fail", "null"])
def test_a_clean_job_has_one_report_on_every_way_through(
    policy: str, distribution: bool, tmp_path: Path
) -> None:
    texts = _texts()
    if policy == "null":
        texts["n"][3], texts["d"][5] = "x", "13/45/2020"
    config = _config(tmp_path, texts, policy=policy, distribution=distribution)
    reports = []
    for way in WAYS:
        result = _run(config, way, tmp_path / way, texts)
        report = dict(result.quality_metrics["post_scan_integrity"])
        report.pop("generated_at", None)
        reports.append(report)

    assert all(report == reports[0] for report in reports[1:])
    assert not reports[0]["verdict"]["blocking"]


def _mixed_report(
    folder: Path, texts: dict[str, list[str]], **extra: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The blocked report of a run that also generates a table, and of the resident run of the
    masked table alone."""
    config = _config(folder, texts)
    config["tables"].append(
        {
            "name": "g",
            "row_count": 5,
            "generate_columns": [{"name": "k", "type": "sequence", "start": 1}],
        }
    )
    config["targets"]["g"] = {"type": "file", "format": "parquet", "path": "/dev/null.g"}
    config = PipelineConfig.model_validate(config).model_dump()
    sources = {"t": build_lazy_source("t", profile_descriptors(config)["t"])}
    routes: list[str] = []
    progress = SimpleNamespace(
        on_event=lambda event: routes.append(event.route) if event.kind == "route" else None
    )
    with pytest.raises(PostScanBlockedError) as blocked:
        run_pipeline(
            config,
            sources,
            engine_version="cast-gate",
            auto_chunk_threshold_rows=10,
            progress=progress,
            **extra,
        )
    assert routes == ["mixed"]
    return _normalized(blocked.value.report), _resident_report(folder / "alone", texts)


def _resident_report(folder: Path, texts: dict[str, list[str]]) -> dict[str, Any]:
    folder.mkdir()
    return _blocked_report(
        _config(folder, texts), "resident-file", folder / "run", texts, **_python_handlers()
    )


def test_the_mixed_route_checks_its_masked_table_by_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unchanged(monkeypatch, "n")

    got, want = _mixed_report(tmp_path, _texts(), **_python_handlers())

    assert got == want


def _unchanged_in_the_kernel(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The compiled hash of column `n` does not fire: it hands the column back as it got it."""
    taken: list[str] = []
    real = _operator_step.native_keyed_hash

    def kernel(array: Any, **kwargs: Any) -> Any:
        if kwargs["namespace"] != MASKS["n"]["namespace"]:
            return real(array, **kwargs)
        taken.append("n")
        return array

    monkeypatch.setattr(_operator_step, "native_keyed_hash", kernel)
    return taken


@_NEEDS_COMPANION
def test_a_typed_value_the_compiled_lane_leaves_unchanged_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same report as the resident run, which the Python handler masks."""
    texts = _texts()
    _unchanged(monkeypatch, "n")
    want = _resident_report(tmp_path / "resident", texts)
    taken = _unchanged_in_the_kernel(monkeypatch)
    config = _config(tmp_path, texts)

    for way in ("chunked", "collected"):
        taken.clear()
        assert _reports_by_way(config, (way,), tmp_path, texts, monkeypatch) == [want], way
        assert taken, way

    mixed = tmp_path / "mixed"
    mixed.mkdir()
    taken.clear()
    assert _mixed_report(mixed, texts)[0] == want
    assert taken


def _one_dropped_row(tmp_path: Path, way: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A job where quarantine takes one row and the mask of another column does not fire."""
    texts = {"n": [f"{i:06d}" for i in range(ROWS)], "s": [f"name{i}" for i in range(ROWS)]}
    texts["n"][3] = "x"
    masks = {"n": MASKS["n"], "s": MASKS["s"]}
    folder = tmp_path / way
    folder.mkdir()
    config = _config(folder, texts, masks=masks, policy="quarantine", protected=True)
    _unchanged(monkeypatch, "s")
    sources = {"t": build_lazy_source("t", profile_descriptors(config)["t"])}
    knobs: dict[str, Any] = {"execution_mode": "full_frame", "auto_chunk": False}
    knobs["tuning"] = RunTuning(unified_slice=False)
    with pytest.raises(PostScanBlockedError) as blocked:
        run_pipeline(
            config,
            sources,
            engine_version="cast-gate",
            quarantine_runtime=quarantine_runtime(folder / "q"),
            **knobs,
        )
    return _normalized(blocked.value.report)


def test_a_quarantined_row_does_not_stop_the_comparison_of_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _one_dropped_row(tmp_path, "resident", monkeypatch)
    assert _failed(report) == {"s"}


def _linked_config(folder: Path) -> dict[str, Any]:
    ids = [f"{i:06d}" for i in range(ROWS)]
    child = {"pid": list(ids), "d": list(ids), "s": [f"name{i}" for i in range(ROWS)]}
    child["d"][3] = "x"
    for name, texts in (("p", {"id": ids}), ("c", child)):
        rows = [",".join(row) for row in zip(*texts.values(), strict=True)]
        (folder / f"{name}.csv").write_text("\n".join([",".join(texts), *rows]) + "\n")
    key = {"strategy": "hash", "namespace": "k", "error_policy": "fail", **INTEGER}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "protected_quarantine": PROTECTED_QUARANTINE,
        "sources": {
            n: {"type": "file", "format": "csv", "has_header": True, "path": f"{folder}/{n}.csv"}
            for n in ("p", "c")
        },
        "tables": [
            {"name": "p", "columns": [{"name": "id", **key}]},
            {
                "name": "c",
                "columns": [
                    {"name": "pid", **key},
                    {
                        "name": "d",
                        "strategy": "hash",
                        "namespace": "d",
                        "error_policy": "quarantine",
                        **INTEGER,
                    },
                    {"name": "s", "strategy": "hash", "namespace": "s"},
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"/dev/null.{n}"} for n in ("p", "c")
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def test_a_staged_sequential_child_with_a_quarantined_row_blocks_as_the_resident_run_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unchanged(monkeypatch, "s")
    reports = {}
    for way in ("full_frame", "sequential"):
        folder = tmp_path / way
        folder.mkdir()
        config = _linked_config(folder)
        sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
        knobs: dict[str, Any] = {
            "execution_mode": way,
            "auto_chunk": False,
            "tuning": RunTuning(unified_slice=False),
        }
        if way == "sequential":
            knobs["sink"] = ParquetTransactionalSink(folder / "out")
        with pytest.raises(PostScanBlockedError) as blocked:
            run_pipeline(
                config,
                sources,
                engine_version="cast-gate",
                quarantine_runtime=quarantine_runtime(folder / "q"),
                **knobs,
            )
        assert not list((folder / "out").glob("*.parquet"))
        reports[way] = _normalized(blocked.value.report)

    assert _failed(reports["sequential"]) == {"s"}
    assert reports["sequential"] == reports["full_frame"]


@pytest.mark.parametrize("error", [ValueError, pa.ArrowInvalid], ids=["value", "arrow"])
@pytest.mark.parametrize("way", ["collected", "chunked"])
def test_a_typed_reread_that_fails_blocks_without_the_text_of_its_error(
    way: str,
    error: type[Exception],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    planted = "PLANTED-9d41c7"
    texts = _texts()
    config = _config(tmp_path, texts)
    calls: list[str] = []

    def fail(self: Any, table: str, src: Any, *, offset: int = 0) -> Any:
        calls.append(table)
        raise error(f"cannot read {planted}")

    monkeypatch.setattr(DeclaredCastRun, "reread", fail)

    with caplog.at_level(logging.DEBUG), pytest.raises(PostScanBlockedError) as blocked:
        _run(config, way, tmp_path / way, texts)

    assert calls
    exc = blocked.value
    assert exc.__cause__ is None and exc.__context__ is None
    assert planted not in str(exc) + repr(exc) + repr(exc.report) + caplog.text
    assert not list((tmp_path / way / "out").glob("*.parquet"))
