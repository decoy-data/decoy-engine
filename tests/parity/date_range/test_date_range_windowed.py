"""DATE-RANGE-SENTINEL S3: ``preserve_values`` on a ``windowed_date`` anchor, on every route.

AT-W1: a declared far anchor gives the derived cell the anchor's own sentinel, never the derived
column's source value, and the row is still counted. AT-W2: an undeclared far anchor is refused
with the shared range code. AT-W3: the offset check keeps its own code. Each runs on the pandas
routes, the sequential route and both chunked routes, for text and for typed date anchors.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.reason_adapter import reason_from_exception
from tests.native._chunked_entry_support import key_provider
from tests.parity.date_range import _routes
from tests.parity.date_range._routes import CODE, ROUTES, run_route

FAR = "9999-12-31"
LEAK = "1999-09-09"  # the derived column's own source value: it must never reach the output
ANCHORS = [FAR, "2020-01-10", "2021-05-01", FAR, "2022-07-04"]
KINDS = {
    "text": (ANCHORS, pa.string()),
    "date32": ([dt.date.fromisoformat(a) for a in ANCHORS], pa.date32()),
}
ADM = {"name": "adm", "strategy": "passthrough"}


def _table(values: list[Any], typ: pa.DataType) -> pa.Table:
    return pa.table(
        {
            "d": pa.array([LEAK] * len(values), pa.string()),
            "adm": pa.array(values, typ),
            "ref": pa.array([f"r{i}" for i in range(len(values))]),
        }
    )


def _job(tmp_path: Path, table: pa.Table, route: str, **extra: Any) -> dict[str, Any]:
    pc = {"anchor": "adm", "min_days": 1, "max_days": 30, **extra}
    cfg = _routes.config(
        tmp_path,
        table,
        strategy="windowed_date",
        provider_config=pc,
        parent=route == "sequential",
        extra_columns=(ADM,),
    )
    if route == "sequential":  # the parent/child layout drops extra columns
        child = next(t for t in cfg["tables"] if t["name"] == "t")
        child["columns"].append(dict(ADM))
    return cfg


def _ymd(cell: Any) -> str:
    return cell.isoformat() if isinstance(cell, dt.date) else str(cell)


def _preserved_rows(route: str, cfg: dict[str, Any], table: pa.Table) -> int:
    """The `date_preserve` count for ``t.d`` on ``route``, summed over a chunked run's chunks."""
    provider = key_provider()
    if route in ("chunked", "native_chunked"):
        chunks = [table.slice(i, 2) for i in range(0, table.num_rows, 2)]
        sink: list[Any] = []
        if route == "chunked":
            out = run_mask_pipeline_chunked(
                cfg,
                chunks,
                table="t",
                engine_version=_routes.ENGINE_VERSION,
                source_schema=table.schema,
                key_provider=provider,
                chunk_result_sink=sink,
            )
        else:
            out = run_mask_chunked(
                cfg,
                chunks,
                table="t",
                engine_version=_routes.ENGINE_VERSION,
                key_provider=provider,
                chunk_result_sink=sink,
            )
        list(out)
        metrics = [r.quality_metrics for r in sink]
    else:
        sources = {"t": table}
        if route == "sequential":
            sources["parent"] = pa.table({"id": table.column("ref")})
        result = run_pipeline(
            cfg,
            sources,
            engine_version=_routes.ENGINE_VERSION,
            execution_mode=route,  # type: ignore[arg-type]
            key_provider=provider,
        )
        metrics = [result.quality_metrics]
    return sum(
        entry["preserved_rows"]
        for m in metrics
        for entry in m.get("date_preserve", [])
        if (entry["table"], entry["column"]) == ("t", "d")
    )


@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize("route", ROUTES)
def test_at_w1_the_preserved_rows_are_counted(tmp_path: Path, route: str, kind: str) -> None:
    values, typ = KINDS[kind]
    table = _table(values, typ)
    cfg = _job(tmp_path, table, route, preserve_values=[FAR])
    assert _preserved_rows(route, cfg, table) == 2


@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize("route", ROUTES)
def test_at_w1_a_declared_anchor_gives_its_sentinel(tmp_path: Path, route: str, kind: str) -> None:
    values, typ = KINDS[kind]
    table = _table(values, typ)
    got = run_route(route, _job(tmp_path, table, route, preserve_values=[FAR]), table)
    derived = got.column("d").to_pylist()
    assert got.num_rows == len(ANCHORS)  # the row is kept
    assert [derived[i] for i in (0, 3)] == [FAR, FAR]
    assert LEAK not in derived
    for i in (1, 2, 4):
        shifted = dt.date.fromisoformat(derived[i]) - dt.date.fromisoformat(ANCHORS[i])
        assert 1 <= shifted.days <= 30


@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize("route", ROUTES)
def test_at_w1_the_other_rows_draw_as_without_the_sentinels(
    tmp_path: Path, route: str, kind: str
) -> None:
    """A sentinel row consumes no draw: the rest is the run with no declaration at all."""
    values, typ = KINDS[kind]
    table = _table(values, typ)
    got = run_route(route, _job(tmp_path, table, route, preserve_values=[FAR]), table)
    keep = [1, 2, 4]
    # positions matter: draw the same rows by keeping the sentinel rows as in-range stand-ins
    filler: Any = dt.date(2000, 1, 1) if kind == "date32" else "2000-01-01"
    stand = [v if i in keep else filler for i, v in enumerate(values)]
    (tmp_path / "ref").mkdir()
    ref_table = _table(stand, typ)
    expected = run_route(route, _job(tmp_path / "ref", ref_table, route), ref_table)
    assert [got.column("d")[i].as_py() for i in keep] == [
        expected.column("d")[i].as_py() for i in keep
    ]


@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize("route", ROUTES)
def test_at_w2_an_undeclared_far_anchor_is_refused(tmp_path: Path, route: str, kind: str) -> None:
    values, typ = KINDS[kind]
    table = _table(values, typ)
    cfg = _job(tmp_path, table, route, preserve_values=["0001-01-01"])
    with pytest.raises(Exception) as caught:
        run_route(route, cfg, table)
    record = reason_from_exception(caught.value)
    assert (record.namespace, record.code) == ("runtime", CODE)


@pytest.mark.parametrize("route", ROUTES)
def test_at_w3_the_offset_check_keeps_its_code(tmp_path: Path, route: str) -> None:
    table = _table(["2200-12-30", "2020-01-10"], pa.string())
    cfg = _job(tmp_path, table, route, min_days=5, max_days=5, preserve_values=[FAR])
    with pytest.raises(Exception) as caught:
        run_route(route, cfg, table)
    record = reason_from_exception(caught.value)
    assert (record.namespace, record.code) == ("runtime", "windowed_date_offset_out_of_range")
