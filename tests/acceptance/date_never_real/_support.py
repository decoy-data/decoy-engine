"""Made-up dates run through `run_pipeline` on each in-memory route."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa

from tests.acceptance.key_purposes._run import ROUTE_KWARGS, run

FORMAT = "%Y-%m-%d"
FIRST_DAY = dt.date(1990, 1, 1)
ROUTES = ("full_frame", "sequential", "chunked")


def route_kwargs(route: str, chunk_rows: int = 1_000) -> dict[str, Any]:
    kwargs = dict(ROUTE_KWARGS[route])
    if route == "chunked":
        kwargs["chunk_size_rows"] = chunk_rows
    return kwargs


def days(count: int, step: int = 1) -> list[dt.date]:
    return [FIRST_DAY + dt.timedelta(days=step * i) for i in range(count)]


def text(dates: list[dt.date]) -> list[str]:
    return [day.strftime(FORMAT) for day in dates]


def column(name: str, strategy: str, /, **config: Any) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": strategy,
        "namespace": "visits",
        "provider_config": config,
    }


def masked(
    folder: Path, table: pa.Table, columns: list[dict[str, Any]], route: str = "full_frame"
) -> pa.Table:
    return result(folder, table, columns, route).outputs["t"]


def result(
    folder: Path, table: pa.Table, columns: list[dict[str, Any]], route: str = "full_frame"
) -> Any:
    folder.mkdir(parents=True, exist_ok=True)
    return run(folder, {"t": (table, columns)}, **route_kwargs(route))


def moved(source: list[str], out: list[str]) -> list[int]:
    """How many days each cell moved."""
    return [
        (dt.date.fromisoformat(after) - dt.date.fromisoformat(before)).days
        for before, after in zip(source, out, strict=True)
    ]
