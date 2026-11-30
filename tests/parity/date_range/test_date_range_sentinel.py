"""DATE-RANGE-SENTINEL S1: a date a strategy cannot compute is refused unless the column declares it.

AT-R1 to AT-R12 through the public entry of every route (full_frame, auto, sequential, chunked,
native chunked, out of core, isolated). Expected values are literals or the output of a run on
in-range rows only, never the output under test.
"""

from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.reason_adapter import reason_from_exception
from tests.native._chunked_entry_support import key_provider
from tests.parity.date_range._routes import (
    CODE,
    ENGINE_VERSION,
    ISO,
    ROUTES,
    column,
    config,
    run_route,
    source_table,
)

DMY = "%d/%m/%Y"
STRATEGY_CONFIG = {
    "date_shift": {"min_days": -30, "max_days": 30},
    "bucket_perturb": {"bucket": "month"},
}
# (typed Arrow type, text format) per source shape. A zoned timestamp is date_shift only.
SHAPES = {
    "text_iso": (pa.string(), ISO),
    "text_dmy": (pa.string(), DMY),
    "date32": (pa.date32(), None),
    "timestamp_tz": (pa.timestamp("us", tz="UTC"), None),
}
CASES = [
    (strategy, shape)
    for strategy in STRATEGY_CONFIG
    for shape in SHAPES
    if not (strategy == "bucket_perturb" and shape == "timestamp_tz")
]
IN_RANGE = ["2024-03-05", None, "2023-11-14", "2021-01-09"]


def cell(shape: str, iso: str | None) -> Any:
    """The source cell for an ISO date in the given shape."""
    if iso is None:
        return None
    if shape.startswith("text") and not iso[:1].isdigit():
        return iso  # not a date at all: the unparseable-cell fixtures
    day = dt.date.fromisoformat(iso) if iso else None
    if day is None:
        return iso
    if shape == "text_iso":
        return f"{day.year:04d}-{day.month:02d}-{day.day:02d}"  # strftime drops the zeros on Linux
    if shape == "text_dmy":
        return f"{day.day:02d}/{day.month:02d}/{day.year:04d}"
    if shape == "date32":
        return day
    return dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)


def table_for(shape: str, isos: list[str | None]) -> pa.Table:
    return source_table([cell(shape, v) for v in isos], SHAPES[shape][0])


def provider_config(strategy: str, shape: str, **extra: Any) -> dict[str, Any]:
    base = dict(STRATEGY_CONFIG[strategy])
    if SHAPES[shape][1] is not None:
        base["date_format"] = SHAPES[shape][1]
    return {**base, **extra}


def job(
    tmp_path: Path,
    strategy: str,
    shape: str,
    isos: list[str | None],
    route: str = "full_frame",
    **extra: Any,
) -> Any:
    """The (config, table) pair for one cell of the matrix; `extra` overrides provider_config.

    The sequential route needs a parent table, so its config carries one.
    """
    table = table_for(shape, isos)
    pc = provider_config(strategy, shape, **extra)
    cfg = config(
        tmp_path, table, strategy=strategy, provider_config=pc, parent=route == "sequential"
    )
    return cfg, table


def refusal(route: str, cfg: dict[str, Any], table: pa.Table, **kwargs: Any) -> Exception:
    with pytest.raises(Exception) as excinfo:
        run_route(route, cfg, table, **kwargs)
    return excinfo.value  # type: ignore[no-any-return]


def assert_refused(exc: Exception, *, strategy: str, count: int | None = 1) -> None:
    record = reason_from_exception(exc)
    assert (record.namespace, record.code) == ("runtime", CODE)
    assert exc.table == "t" and exc.column == "d" and exc.strategy == strategy  # type: ignore[attr-defined]
    if count is not None:
        assert exc.count == count  # type: ignore[attr-defined]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(("strategy", "shape"), CASES)
def test_at_r1_in_range_cells_mask_and_every_route_agrees(
    tmp_path: Path, strategy: str, shape: str, route: str
) -> None:
    cfg, table = job(tmp_path, strategy, shape, IN_RANGE, route)
    got = column(run_route(route, cfg, table))
    # The sequential job carries a parent table, so the reference is its own plain config.
    (tmp_path / "ref").mkdir()
    plain_cfg, plain = job(tmp_path / "ref", strategy, shape, IN_RANGE)
    reference = column(run_route("full_frame", plain_cfg, plain))
    assert got == reference
    assert got[1] is None
    assert any(g != s for g, s in zip(got, column(table), strict=True) if s is not None)


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(("strategy", "shape"), CASES)
def test_at_r2_declared_sentinels_come_out_unchanged(
    tmp_path: Path, strategy: str, shape: str, route: str
) -> None:
    isos = ["2024-03-05", "9999-12-31", None, "0001-01-01", "2023-11-14"]
    cfg, table = job(
        tmp_path, strategy, shape, isos, route, preserve_values=["9999-12-31", "0001-01-01"]
    )
    got = column(run_route(route, cfg, table))
    src = column(table)
    assert got[1] == src[1] and got[3] == src[3] and got[2] is None
    plain_cfg, plain = job(tmp_path, strategy, shape, ["2024-03-05", "2023-11-14"], route)
    plain_out = column(run_route(route, plain_cfg, plain))
    assert [got[0], got[4]] == plain_out


@pytest.mark.parametrize("far", ["9999-12-31", "0001-01-01"])
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(("strategy", "shape"), CASES)
def test_at_r3_an_undeclared_far_date_is_refused_on_every_route(
    tmp_path: Path, strategy: str, shape: str, route: str, far: str
) -> None:
    cfg, table = job(tmp_path, strategy, shape, ["2024-03-05", far, "2023-11-14"], route)
    assert_refused(refusal(route, cfg, table), strategy=strategy)


NEAR_TOP = "2262-04-10"
WINDOWS = {
    "explicit": {"min_days": -30, "max_days": 30},
    "jitter": {"jitter_days": 30},
    "default": {},
    "reversed": {"min_days": 30, "max_days": -30},
}


@pytest.mark.parametrize("secret", [b"k" * 32, b"j" * 32])
@pytest.mark.parametrize("window", sorted(WINDOWS))
@pytest.mark.parametrize("route", ["full_frame", "auto", "chunked", "native_chunked"])
@pytest.mark.parametrize("shape", ["text_iso", "timestamp_tz"])
def test_at_r4_a_date_within_reach_of_the_bound_is_refused_under_any_key(
    tmp_path: Path, shape: str, route: str, window: str, secret: bytes
) -> None:
    table = table_for(shape, ["2024-03-05", NEAR_TOP])
    pc = {k: v for k, v in WINDOWS[window].items()}
    if SHAPES[shape][1] is not None:
        pc["date_format"] = SHAPES[shape][1]
    cfg = config(tmp_path, table, strategy="date_shift", provider_config=pc)
    assert_refused(refusal(route, cfg, table, secret=secret), strategy="date_shift")


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("strategy", sorted(STRATEGY_CONFIG))
def test_at_r5_a_historic_typed_date_still_masks(tmp_path: Path, strategy: str, route: str) -> None:
    cfg, table = job(tmp_path, strategy, "date32", ["1600-01-01", "2024-03-05"], route)
    got = column(run_route(route, cfg, table))
    assert got[0] != dt.date(1600, 1, 1)
    assert abs((got[0] - dt.date(1600, 1, 1)).days) <= 93


@pytest.mark.parametrize("bad", ["not-a-date", ""])
@pytest.mark.parametrize("route", ["full_frame", "auto", "chunked", "native_chunked"])
@pytest.mark.parametrize("strategy", sorted(STRATEGY_CONFIG))
def test_at_r6_an_unparseable_cell_is_still_a_format_error(
    tmp_path: Path, strategy: str, route: str, bad: str
) -> None:
    cfg, table = job(tmp_path, strategy, "text_iso", ["2024-03-05", bad], route)
    exc = refusal(route, cfg, table)
    assert isinstance(exc, RowErrorsFailedError)


def _sink_files(directory: Path) -> list[str]:
    return sorted(str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file())


def test_at_r7a_a_refusal_in_a_later_chunk_publishes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "out"
    cfg, table = job(tmp_path, "date_shift", "text_iso", ["2024-03-05", "2023-11-14", "9999-12-31"])
    sink = ParquetTransactionalSink(out)
    with pytest.raises(Exception) as excinfo:
        run_pipeline(
            cfg,
            {"t": table},
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            sink=sink,
            auto_chunk=True,
            auto_chunk_threshold_rows=2,
            chunk_size_rows=2,
        )
    assert_refused(excinfo.value, strategy="date_shift")  # type: ignore[arg-type]
    assert _sink_files(out) == []


def test_at_r7b_a_sequential_job_publishes_neither_table(tmp_path: Path) -> None:
    out = tmp_path / "out"
    cfg = config(
        tmp_path,
        table := table_for("text_iso", ["2024-03-05", "9999-12-31"]),
        strategy="bucket_perturb",
        provider_config=provider_config("bucket_perturb", "text_iso"),
        parent=True,
    )
    with pytest.raises(Exception) as excinfo:
        run_pipeline(
            cfg,
            {"t": table, "parent": pa.table({"id": table.column("ref")})},
            engine_version=ENGINE_VERSION,
            execution_mode="sequential",
            key_provider=key_provider(),
            sink=ParquetTransactionalSink(out),
        )
    assert_refused(excinfo.value, strategy="bucket_perturb")  # type: ignore[arg-type]
    assert _sink_files(out) == []


@pytest.mark.parametrize("route", ["full_frame", "chunked", "native_chunked"])
@pytest.mark.parametrize("strategy", sorted(STRATEGY_CONFIG))
def test_at_r8_a_row_the_when_gate_skips_is_not_checked(
    tmp_path: Path, strategy: str, route: str
) -> None:
    table = table_for("text_iso", ["2024-03-05", "9999-12-31"]).append_column(
        "k", pa.array([1, 0], pa.int64())
    )
    cfg = config(
        tmp_path,
        table,
        strategy=strategy,
        provider_config=provider_config(strategy, "text_iso"),
        when="k > 0",
        extra_columns=({"name": "k", "strategy": "passthrough"},),
    )
    got = column(run_route(route, cfg, table))
    assert got[1] == "9999-12-31" and got[0] != "2024-03-05"


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
@pytest.mark.parametrize("strategy", sorted(STRATEGY_CONFIG))
def test_at_r9_quarantine_does_not_absorb_a_refusal(
    tmp_path: Path, strategy: str, route: str
) -> None:
    quarantine = tmp_path / "quarantine.jsonl"
    table = table_for("text_iso", ["2024-03-05", "9999-12-31"])
    cfg = config(
        tmp_path,
        table,
        strategy=strategy,
        provider_config=provider_config(strategy, "text_iso"),
        quarantine=quarantine,
    )
    assert_refused(refusal(route, cfg, table), strategy=strategy)
    assert not quarantine.exists()


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(("strategy", "shape"), CASES)
def test_at_r10_the_refusal_names_no_value_and_keeps_no_context(
    tmp_path: Path, strategy: str, shape: str, route: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    # A typed date is refused only near year 9999, so its marker is that year.
    far, marker = ("9999-12-31", "9999") if shape == "date32" else ("9876-05-04", "9876")
    cfg, table = job(tmp_path, strategy, shape, ["2024-03-05", far], route)
    exc = refusal(route, cfg, table)
    for text in (str(exc), repr(exc), caplog.text):
        assert marker not in text and "05-04" not in text and "04/05" not in text
    assert exc.__cause__ is None and exc.__context__ is None
    assert_refused(exc, strategy=strategy)


def _reach_cases() -> list[tuple[str, dict[str, Any], int, int]]:
    return [
        ("minus5_plus7", {"min_days": -5, "max_days": 7}, 5, 7),
        ("reversed", {"min_days": 7, "max_days": -5}, 5, 7),
        ("jitter", {"jitter_days": 30}, 30, 30),
        ("default", {}, 365, 365),
    ]


@pytest.mark.parametrize("route", ["full_frame", "native_chunked"])
@pytest.mark.parametrize(("name", "window", "down", "up"), _reach_cases())
def test_at_r11_the_reach_edges_follow_the_resolved_window(
    tmp_path: Path, route: str, name: str, window: dict[str, Any], down: int, up: int
) -> None:
    first, last = dt.date(1677, 9, 22), dt.date(2262, 4, 10)
    low, high = first + dt.timedelta(days=down), last - dt.timedelta(days=up)
    pc = {**window, "date_format": ISO}
    inside = table_for("text_iso", [high.isoformat(), low.isoformat()])
    cfg = config(tmp_path, inside, strategy="date_shift", provider_config=pc)
    assert len(column(run_route(route, cfg, inside))) == 2
    for beyond in (high + dt.timedelta(days=1), low - dt.timedelta(days=1)):
        table = table_for("text_iso", [beyond.isoformat()])
        cfg = config(tmp_path, table, strategy="date_shift", provider_config=pc)
        assert_refused(refusal(route, cfg, table), strategy="date_shift")


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
@pytest.mark.parametrize(("bucket", "reach"), [("week", 8), ("month", 32), ("quarter", 93)])
def test_at_r12_a_bucket_reach_edge_masks_and_one_day_further_is_refused(
    tmp_path: Path, route: str, bucket: str, reach: int
) -> None:
    low = dt.date(1677, 9, 22) + dt.timedelta(days=reach)
    high = dt.date(2262, 4, 10) - dt.timedelta(days=reach)
    pc = {"bucket": bucket, "date_format": ISO}
    inside = table_for("text_iso", [low.isoformat(), high.isoformat()])
    cfg = config(tmp_path, inside, strategy="bucket_perturb", provider_config=pc)
    assert len(column(run_route(route, cfg, inside))) == 2
    for beyond in (low - dt.timedelta(days=1), high + dt.timedelta(days=1)):
        table = table_for("text_iso", [beyond.isoformat()])
        cfg = config(tmp_path, table, strategy="bucket_perturb", provider_config=pc)
        assert_refused(refusal(route, cfg, table), strategy="bucket_perturb")
