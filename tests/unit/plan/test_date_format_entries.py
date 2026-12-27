"""The `date_format` rules on every compile and run entry, and in the handlers behind them."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
import yaml

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.detection import detectors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution.native._operator_config_rejections import (
    bucket_perturb_config_rejection,
    date_shift_config_rejection,
)
from decoy_engine.execution.out_of_core._mask_group_c import (
    _bucket_perturb_array,
    group_c_output_type,
)
from decoy_engine.plan import PlanCompileError, _compile, compile_plan, run_config_only_checks
from decoy_engine.profile import Profile, TableProfile
from decoy_engine.profiling.recommendations import DETECTOR_DESCRIPTORS
from decoy_engine.transforms.dates._format_rule import date_format_problem
from tests.parity.date_range._routes import ENGINE_VERSION, config, key_provider, run_route
from tests.unit.plan.conftest import _col

_ROOT = Path(__file__).resolve().parents[3]
_DATES = [f"2024-03-{day:02d}" for day in range(1, 13)]
_ENTRIES = ("config_only", "compile", "full_frame", "chunked", "native_chunked")
_CODES = {
    "date_shift": "date_shift_date_format_unsupported",
    "bucket_perturb": "bucket_perturb_date_format_unsupported",
}
_RUNTIME_CODES = {
    "date_shift": "date_shift_requires_date_format",
    "bucket_perturb": "bucket_perturb_invalid_config",
}

_REFUSED: list[tuple[str, dict[str, Any]]] = [
    ("date_shift", {"date_format": "%Y-W%W"}),
    ("date_shift", {"date_format": "%G-%m-%d"}),
    ("date_shift", {"date_format": "%Y-%m"}),
    ("date_shift", {"date_format": "%m-%d"}),  # accepted by a week bucket, not by date_shift
    ("bucket_perturb", {"bucket": "month", "date_format": "%Y-W%W"}),
    ("bucket_perturb", {"bucket": "month", "date_format": "%G-%m-%d"}),
    ("bucket_perturb", {"bucket": "quarter", "date_format": "%Y"}),
    ("bucket_perturb", {"bucket": "week", "date_format": "%Y-%m"}),
    ("bucket_perturb", {"bucket": "month", "date_format": "%Y-%m"}),
    ("bucket_perturb", {"date_format": "%Y-%m"}),
    ("date_shift", {"date_format": "%Y %y %m %d"}),
    ("date_shift", {"date_format": "%Y %x"}),
    ("date_shift", {"date_format": "%Y %Y-%m-%d"}),
    ("date_shift", {"date_format": "%Y-%j %m-%d"}),
    ("bucket_perturb", {"bucket": "month", "date_format": "%Y %y %j"}),
    ("bucket_perturb", {"bucket": "week", "date_format": "%Y %y %U %w"}),
    ("bucket_perturb", {"bucket": "month", "date_format": "%Y %U %w %m-%d"}),
]
_IDS = [f"{s}-{c.get('bucket', 'nobucket')}-{c['date_format']}" for s, c in _REFUSED]


def _column_values(shape: str) -> pa.Array:
    days = [dt.date.fromisoformat(text) for text in _DATES]
    if shape == "date32":
        return pa.array(days, pa.date32())
    if shape == "zoned":
        stamps = [dt.datetime(d.year, d.month, d.day) for d in days]
        return pa.array(stamps, pa.timestamp("us", tz="UTC"))
    if shape == "json":
        return pa.array([json.dumps({"dob": text}) for text in _DATES], pa.string())
    return pa.array(_DATES, pa.string())


def _job(
    tmp_path: Path,
    strategy: str,
    provider_config: dict[str, Any],
    *,
    shape: str = "text",
    nested: bool = False,
) -> tuple[dict[str, Any], pa.Table]:
    table = pa.table(
        {
            "d": _column_values("json" if nested else shape),
            "ref": pa.array([f"r{i}" for i in range(12)]),
        }
    )
    cfg = config(tmp_path, table, strategy=strategy, provider_config=provider_config)
    if nested:
        cfg["tables"][0]["columns"][0].update(
            strategy="nested",
            provider_config={
                "target": "$.dob",
                "strategy": strategy,
                "strategy_config": provider_config,
            },
        )
    return cfg, table


def _profile() -> Profile:
    columns = tuple(_col(name, row_count=12, distinct_count=12) for name in ("d", "ref"))
    return Profile(
        schema_version=1,
        tables=(TableProfile(name="t", row_count=12, columns=columns),),
        relationships=(),
        profiled_at=datetime(2026, 1, 1),
        decoy_engine_version="0.1.0",
    )


def _enter(entry: str, cfg: dict[str, Any], table: pa.Table) -> Any:
    if entry == "config_only":
        return run_config_only_checks(cfg)
    if entry == "compile":
        return compile_plan(cfg, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    return run_route(entry, cfg, table)


def _assert_refused_at_compile(
    entry: str, cfg: dict[str, Any], table: pa.Table, strategy: str, key: str
) -> None:
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, table)
    assert exc.value.code == _CODES[strategy]
    assert exc.value.path == f"tables.t.columns.d.{key}.date_format"


# --- every entry refuses -----------------------------------------------------------------


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize(("strategy", "provider_config"), _REFUSED, ids=_IDS)
def test_each_entry_refuses_a_column(
    tmp_path: Path, entry: str, strategy: str, provider_config: dict[str, Any]
) -> None:
    cfg, table = _job(tmp_path, strategy, provider_config)
    _assert_refused_at_compile(entry, cfg, table, strategy, "provider_config")


# The chunked entries refuse a nested column as not chunk safe, so they are not listed here.
@pytest.mark.parametrize("entry", ["config_only", "compile", "full_frame"])
@pytest.mark.parametrize(("strategy", "provider_config"), _REFUSED, ids=_IDS)
def test_each_entry_refuses_a_nested_child(
    tmp_path: Path, entry: str, strategy: str, provider_config: dict[str, Any]
) -> None:
    cfg, table = _job(tmp_path, strategy, provider_config, nested=True)
    _assert_refused_at_compile(entry, cfg, table, strategy, "provider_config.strategy_config")


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize(
    ("strategy", "shape"),
    [
        ("date_shift", "date32"),
        ("date_shift", "zoned"),
        ("bucket_perturb", "date32"),
    ],
)
def test_each_entry_refuses_on_a_typed_column(
    tmp_path: Path, entry: str, strategy: str, shape: str
) -> None:
    cfg, table = _job(tmp_path, strategy, {"date_format": "%Y-%m"}, shape=shape)
    _assert_refused_at_compile(entry, cfg, table, strategy, "provider_config")


@pytest.mark.parametrize("mode", ["auto", "stream", "out_of_core"])
@pytest.mark.parametrize("strategy", list(_CODES))
def test_each_execution_mode_refuses(tmp_path: Path, mode: str, strategy: str) -> None:
    table = pa.table({"d": _DATES, "ref": [f"r{i}" for i in range(12)]})
    provider_config = {"date_format": "%Y-%m"}
    cfg = config(
        tmp_path,
        table,
        strategy=strategy,
        provider_config=provider_config,
        parent=mode == "out_of_core",
    )
    sources = {"t": table}
    if mode == "out_of_core":
        sources["parent"] = pa.table({"id": table.column("ref")})
    with pytest.raises(PlanCompileError) as exc:
        run_pipeline(
            cfg,
            sources,
            engine_version=ENGINE_VERSION,
            execution_mode=mode,  # type: ignore[arg-type]
            key_provider=key_provider(),
        )
    assert exc.value.code == _CODES[strategy]
    assert exc.value.path == "tables.t.columns.d.provider_config.date_format"


# --- the handlers refuse the same formats without compile --------------------------------


@pytest.fixture
def _no_plan_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_compile, "check_date_shift_window", lambda *_a, **_k: None)
    monkeypatch.setattr(_compile, "check_bucket_perturb_config", lambda *_a, **_k: None)


# `chunked` is `run_mask_pipeline_chunked`, the oracle entry, so no companion can admit
# date_shift natively there.
@pytest.mark.usefixtures("_no_plan_checks")
@pytest.mark.parametrize(
    ("route", "nested"),
    [("full_frame", False), ("chunked", False), ("full_frame", True)],
    ids=["full_frame", "chunked", "nested"],
)
@pytest.mark.parametrize(("strategy", "provider_config"), _REFUSED, ids=_IDS)
def test_the_handler_refuses_without_compile(
    tmp_path: Path, route: str, nested: bool, strategy: str, provider_config: dict[str, Any]
) -> None:
    cfg, table = _job(tmp_path, strategy, provider_config, nested=nested)
    with pytest.raises(StrategyError) as exc:
        run_route(route, cfg, table)
    assert exc.value.code == _RUNTIME_CODES[strategy]


_BUCKET_REFUSED = [c for s, c in _REFUSED if s == "bucket_perturb"]


@pytest.mark.parametrize("provider_config", _BUCKET_REFUSED)
def test_the_out_of_core_handler_refuses_without_compile(
    provider_config: dict[str, Any],
) -> None:
    seed: Any = SimpleNamespace(strategy="bucket_perturb", namespace="ns")
    with pytest.raises(StrategyError) as preflight:
        group_c_output_type(seed, provider_config)
    assert preflight.value.code == "bucket_perturb_invalid_config"
    with pytest.raises(StrategyError) as masked:
        _bucket_perturb_array(
            pa.array(_DATES), job_seed=b"0" * 32, namespace="ns", cfg=provider_config
        )
    assert masked.value.code == "bucket_perturb_invalid_config"


@pytest.mark.parametrize("provider_config", _BUCKET_REFUSED)
def test_native_admission_declines(provider_config: dict[str, Any]) -> None:
    rejection = bucket_perturb_config_rejection(
        "d", "t", None, namespace="ns", provider_config=provider_config
    )
    assert rejection is not None
    assert rejection.reason == "bucket_perturb_date_format_unsupported:d"


@pytest.mark.parametrize("provider_config", [c for s, c in _REFUSED if s == "date_shift"])
def test_native_admission_declines_a_date_shift_format(provider_config: dict[str, Any]) -> None:
    rejection = date_shift_config_rejection(
        "d", "t", None, namespace="ns", provider_config=provider_config
    )
    assert rejection is not None
    assert rejection.reason == "date_shift_requires_date_format:d"


def test_native_admission_accepts_a_month_format_with_a_quarter_bucket() -> None:
    provider_config = {"bucket": "quarter", "date_format": "%Y-%m"}
    rejection = bucket_perturb_config_rejection(
        "d", "t", None, namespace="ns", provider_config=provider_config
    )
    assert rejection is None


# --- accepted formats compile and run ----------------------------------------------------

_SHIFT_ACCEPTED = ["%x", "%Y-%j", "%Y-%m-%d", "%Y-W%W-%w", "%y-%U-%a", "%G-W%V-%u"]
_WINDOWS = [(1, 5), (7, 7), (-30, 30), (365, 365)]
_BUCKET_ACCEPTED = [
    *[(bucket, fmt) for bucket in ("week", "month", "quarter") for fmt in ("%Y-%m-%d", "%Y-%j")],
    ("quarter", "%Y-%m"),
    ("quarter", "%B %Y"),
]


def _run_accepted(tmp_path: Path, entry: str, strategy: str, provider_config: dict) -> None:
    fmt = provider_config["date_format"]
    values = [dt.date.fromisoformat(text).strftime(fmt) for text in _DATES]
    table = pa.table({"d": values, "ref": [f"r{i}" for i in range(12)]})
    cfg = config(tmp_path, table, strategy=strategy, provider_config=provider_config)
    result = _enter(entry, cfg, table)
    if entry in ("full_frame", "chunked", "native_chunked"):
        out = result.column("d").to_pylist()
        assert len(out) == len(values) and None not in out


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize("window", _WINDOWS)
@pytest.mark.parametrize("fmt", _SHIFT_ACCEPTED)
def test_an_accepted_date_shift_format_runs(
    tmp_path: Path, entry: str, window: tuple[int, int], fmt: str
) -> None:
    provider_config = {"date_format": fmt, "min_days": window[0], "max_days": window[1]}
    _run_accepted(tmp_path, entry, "date_shift", provider_config)


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize(("bucket", "fmt"), _BUCKET_ACCEPTED)
def test_an_accepted_bucket_perturb_format_runs(
    tmp_path: Path, entry: str, bucket: str, fmt: str
) -> None:
    _run_accepted(tmp_path, entry, "bucket_perturb", {"bucket": bucket, "date_format": fmt})


# --- what the repository ships and documents ---------------------------------------------


def _entries(node: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    if isinstance(node, dict):
        strategy = node.get("strategy", node.get("mask"))
        if strategy in _CODES:
            key = "strategy_config" if "target" in node else "provider_config"
            yield strategy, node.get(key) or node.get("params") or {}
        for value in node.values():
            yield from _entries(value)
    elif isinstance(node, list):
        for value in node:
            yield from _entries(value)


def _documents() -> Iterator[Any]:
    for folder in ("src/decoy_engine/disguises", "testflight/jobs"):
        for path in sorted((_ROOT / folder).rglob("*.yaml")):
            yield from yaml.safe_load_all(path.read_text(encoding="utf-8"))
    for path in sorted((_ROOT / "docs").rglob("*.md")):
        for block in re.findall(r"```(?:yaml|yml|json)\n(.*?)```", path.read_text("utf-8"), re.S):
            try:
                yield yaml.safe_load(block)
            except yaml.YAMLError:
                continue  # a fragment with placeholders, not a config


def test_shipped_and_documented_formats_are_accepted() -> None:
    found = [entry for document in _documents() for entry in _entries(document)]
    for descriptor in DETECTOR_DESCRIPTORS.values():
        if descriptor.default is not None and descriptor.default[0] in _CODES:
            found.append((descriptor.default[0], dict(descriptor.default[1])))
        if descriptor.starter is not None and descriptor.starter.strategy in _CODES:
            found.append((descriptor.starter.strategy, dict(descriptor.starter.provider_config)))
    detected = [
        label
        for variants in (
            detectors._ISO_DATE_VARIANTS,
            detectors._US_DATE_VARIANTS,
            detectors._EU_DATE_VARIANTS,
        )
        for label, _ in variants
    ]
    assert len(detected) == 12
    found += [("date_shift", {"date_format": label}) for label in detected]
    judged = [(s, c) for s, c in found if "date_format" in c]
    assert len(judged) > len(detected)
    refused = [
        (strategy, cfg)
        for strategy, cfg in judged
        if date_format_problem(
            cfg["date_format"],
            bucket=str(cfg.get("bucket", "month")) if strategy == "bucket_perturb" else None,
        )
    ]
    assert not refused
