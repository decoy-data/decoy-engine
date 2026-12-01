"""Build a `DatePartition` for a test: the one way a test hands a series to a date primitive.

A primitive takes a partition, never a bare series, so a test that calls one directly goes
through the column's domain like a route does.
"""

from __future__ import annotations

import datetime
from typing import Any

import pandas as pd

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.transforms.date_preserve import (
    DateDomain,
    DatePartition,
    date_domain_from_config,
)


def domain_for(
    strategy: str,
    cfg: dict[str, Any] | None = None,
    *,
    shape: ColumnShape | None = None,
    **config: Any,
) -> DateDomain:
    """The domain of ``strategy`` with ``cfg`` and keyword config merged (keywords win)."""
    return date_domain_from_config({**(cfg or {}), **config}, strategy=strategy, shape=shape)


def bucket_partition(
    series: pd.Series,
    bucket: str = "month",
    date_format: str | None = "%Y-%m-%d",
    *,
    shape: ColumnShape | None = None,
    table: str = "t",
    column: str = "d",
    arrow: Any = None,
    **config: Any,
) -> DatePartition:
    cfg: dict[str, Any] = {"bucket": bucket, **config}
    if date_format is not None:
        cfg["date_format"] = date_format
    return domain_for("bucket_perturb", cfg, shape=shape).partition(
        series, table=table, column=column, arrow=arrow
    )


def shift_partition(
    series: pd.Series,
    *,
    min_days: int = -30,
    max_days: int = 30,
    date_format: str | None = "%Y-%m-%d",
    shape: ColumnShape | None = None,
    table: str = "t",
    column: str = "d",
    arrow: Any = None,
    **config: Any,
) -> DatePartition:
    cfg: dict[str, Any] = {"min_days": min_days, "max_days": max_days, **config}
    if date_format is not None:
        cfg["date_format"] = date_format
    return domain_for("date_shift", cfg, shape=shape).partition(
        series, table=table, column=column, arrow=arrow
    )


def widened_bucket_partition(
    series: pd.Series,
    bucket: str = "month",
    arrow: Any = None,
    date_format: str = "%Y-%m-%d",
) -> DatePartition:
    """A partition whose domain spans the whole calendar, so a date the real text range refuses
    reaches a native kernel. Only the native range invariant tests use it."""
    base = domain_for("bucket_perturb", {"bucket": bucket, "date_format": date_format})
    wide = DateDomain(
        base.strategy,
        base.shape,
        base.sentinels,
        base.date_format,
        datetime.date(1, 1, 1),
        datetime.date(9999, 12, 31),
        base.window,
        base.bucket,
    )
    return wide.partition(series, arrow=arrow)
