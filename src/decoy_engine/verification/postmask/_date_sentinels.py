"""Declared date sentinels in the post-mask identity count (DATE-RANGE-SENTINEL S6).

A `date_shift` or `bucket_perturb` column that declares `preserve_values` keeps those dates
unmasked on purpose. Read as identity, every such row would count as a mask that did not fire, so a
column made of sentinels would grade `fail`. This module finds the declared columns from the
config and leaves their sentinel rows out of the comparison, counting them so the report can say
how many rows the declaration kept.

The mask comes from the source batch, by the calendar day, through `DateDomain.sentinel_mask`
(matching only: the run already refused any other far date). A column with a `when` gate is not
declared here: a gated-out row is unmasked without being a declared sentinel, so excluding it by
value would hide a leak. Holds counts only; no date reaches a message.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.internal.cell_identity import Column, IdentityFacts, IdentityFailure
from decoy_engine.profiling import passes_through
from decoy_engine.transforms.date_preserve import (
    STRATEGIES,
    DateDomain,
    date_domain_from_config,
    has_preserve_values,
)

if TYPE_CHECKING:
    from decoy_engine.verification.postmask._column_facts import ColumnFacts
    from decoy_engine.verification.postmask.types import ResidualPIIFinding

Compare = Callable[[Column, Column], IdentityFacts | IdentityFailure]


@dataclass(frozen=True)
class DeclaredSentinels:
    """One column's strategy and `provider_config`, with a declaration of sentinel dates."""

    strategy: str
    config: Mapping[str, Any]

    def mask(self, source: Column) -> np.ndarray[Any, Any]:
        """Which rows of the source column are on a declared date."""
        if (
            len(source) == source.null_count
            if isinstance(source, pa.Array | pa.ChunkedArray)
            else source.isna().all()
        ):
            return np.zeros(len(source), dtype=bool)  # no cell to read: no shape to guess
        if isinstance(source, pa.ChunkedArray):
            source = source.combine_chunks()
        typed = isinstance(source, pa.Array) and (
            pa.types.is_date(source.type) or pa.types.is_timestamp(source.type)
        )
        series = (
            pd.Series(source.to_pylist(), dtype=object) if isinstance(source, pa.Array) else source
        )
        if not typed:
            typed = bool(pd.api.types.is_datetime64_any_dtype(series.dtype)) or _holds_dates(series)
        shape = ColumnShape.DATE if typed else None
        domain = self._domain(shape)
        return domain.sentinel_mask(series.reset_index(drop=True))

    def _domain(self, shape: ColumnShape | None) -> DateDomain:
        return date_domain_from_config(self.config, strategy=self.strategy, shape=shape)


def _holds_dates(series: pd.Series) -> bool:
    cells = series.dropna()
    return len(cells) > 0 and not isinstance(cells.iloc[0], str)


def declared_sentinels(config: Mapping[str, Any]) -> dict[tuple[str, str], DeclaredSentinels]:
    """The (table, column) entries of `config` that declare `preserve_values` on a date strategy
    and select every row (no `when` gate)."""
    found: dict[tuple[str, str], DeclaredSentinels] = {}
    for table in config.get("tables") or []:
        name = table.get("name") if isinstance(table, Mapping) else None
        for column in (table.get("columns") or []) if isinstance(table, Mapping) else []:
            if not isinstance(column, Mapping) or not isinstance(name, str):
                continue
            provider = column.get("provider_config")
            if (
                column.get("strategy") in STRATEGIES
                and isinstance(column.get("name"), str)
                and column.get("when") is None
                and isinstance(provider, Mapping)
                and has_preserve_values(provider)
            ):
                found[(name, column["name"])] = DeclaredSentinels(column["strategy"], provider)
    return found


def _keep(column: Column, keep: np.ndarray[Any, Any]) -> Column:
    if isinstance(column, pd.Series):
        return column.iloc[keep]
    return column.filter(pa.array(keep))


def compare_without_sentinels(
    compare: Compare, src: Column, out: Column, declared: DeclaredSentinels | None
) -> IdentityFacts | IdentityFailure:
    """`compare(src, out)` over the rows that are not declared sentinels in `src`.

    The result counts the left-out rows in `excluded`. A column that is not declared compares as
    it always did. A read that fails is the column's own failure, by class name.
    """
    if declared is None:
        return compare(src, out)
    try:
        sentinel = declared.mask(src)
    except Exception as exc:
        if passes_through(exc):
            raise
        return IdentityFailure(type(exc).__name__)
    # Whole-column equality (`all_same`) is read from the full columns, never the filtered ones.
    whole = compare(src, out)
    facts = compare(_keep(src, ~sentinel), _keep(out, ~sentinel))
    if isinstance(whole, IdentityFailure):
        return whole
    if isinstance(facts, IdentityFacts):
        return replace(facts, all_same=whole.all_same, excluded=int(sentinel.sum()))
    return facts


def annotate_findings(
    findings: Sequence[ResidualPIIFinding], facts: Mapping[str, Mapping[str, ColumnFacts]]
) -> list[ResidualPIIFinding]:
    """The findings of columns that declare sentinel dates, with the count of rows the source
    comparison left out, in the finding and in its message."""
    # A function-level import: `types` reaches `_column_facts`, which imports this module.
    from decoy_engine.verification.postmask.types import SentinelResidualPIIFinding

    out: list[ResidualPIIFinding] = []
    for finding in findings:
        fact = facts.get(finding.table, {}).get(finding.column)
        excluded = (
            None if fact is None or finding.source != "regex" else fact.declared_sentinel_rows
        )
        if excluded is not None:
            note = (
                f"{excluded} row(s) on a declared sentinel date in preserve_values were left "
                "out of the source comparison."
            )
            fields = {f.name: getattr(finding, f.name) for f in dataclasses.fields(finding)}
            fields["message"] = f"{finding.message} {note}"
            finding = SentinelResidualPIIFinding(**fields, declared_sentinel_rows=excluded)
        out.append(finding)
    return out


__all__ = [
    "DeclaredSentinels",
    "annotate_findings",
    "compare_without_sentinels",
    "declared_sentinels",
]
