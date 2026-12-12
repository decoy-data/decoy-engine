"""Which sampled output values may reach `quality_summary.sampled_values` (R18).

`sampled_values` is read from the masked OUTPUT, on the assumption that it is synthetic. A column
keeps its samples only when that assumption can be shown from facts the run already holds:

1. the source and output Arrow types are equal, so a cell equals its source cell by value and
   not by a rendering the scan would have to guess;
2. the type is hashable and not text, or the strategy is on `FRESH_TEXT_STRATEGIES`, whose text
   output is new by construction (a text column under any other strategy, such as `date_shift`
   on text or `top_code`, can echo a source cell as text);
3. the column is not rendered by a declared `output_format` afterwards (`output_formatted`);
4. no row of the table was removed by a parse or format quarantine, because a dropped row's
   source value is then missing from the source the filter reads.

Any other column drops its samples and adds one count-only note. A kept column still loses any
sample equal to a source value of that column. No value reaches a message.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.generation.pool import QualityWarning
from decoy_engine.validation.post._scan import masked_columns

FRESH_TEXT_STRATEGIES: frozenset[str] = frozenset({"faker", "hash", "tokenize", "fpe"})


def _is_text(kind: pa.DataType) -> bool:
    return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind))


def _unhashable(kind: pa.DataType) -> bool:
    return bool(pa.types.is_nested(kind) or pa.types.is_dictionary(kind))


def _withheld_reason(
    strategy: str,
    table: str,
    src: pa.DataType,
    out: pa.DataType,
    dropped: Collection[str],
    formatted: bool = False,
) -> str | None:
    if table in dropped:
        return "rows_removed"
    if formatted:
        return "output_formatted"  # the declared format renders the cell after the strategy
    if src != out:
        return "types_differ"
    if _unhashable(out):
        return "not_hashable"
    if _is_text(out) and strategy not in FRESH_TEXT_STRATEGIES:
        return "text_not_fresh"
    return None


def filter_samples(
    sampled: Mapping[str, list[Any]],
    *,
    plan: Any,
    outputs: Mapping[str, pa.Table],
    sources: Mapping[str, pa.Table],
    dropped_tables: Collection[str] = (),
    formatted_columns: Collection[tuple[str, str]] = (),
) -> tuple[dict[str, list[Any]], tuple[QualityWarning, ...]]:
    """The samples a column may keep, and one count-only note per column that lost them.

    ``sources`` is the FULL pre-quarantine source. Keys are looked up from the real
    (table, column) pairs of the plan, never by splitting ``table.column``; a key that two columns
    flatten to is judged on the union of both, whether or not the plan names them.
    """
    pairs: dict[str, list[tuple[str, str, str]]] = {}
    for table, column, strategy in masked_columns(plan):
        key = f"{table}.{column}"
        if key in sampled:
            pairs.setdefault(key, []).append((table, column, strategy))
    # Every source column a key flattens to, plan column or not: a sample equal to any of them
    # is a source value.
    holders: dict[str, list[pa.ChunkedArray]] = {}
    for table, src_table in sources.items():
        for column in src_table.column_names:
            key = f"{table}.{column}"
            if key in sampled:
                holders.setdefault(key, []).append(src_table.column(column))
    kept: dict[str, list[Any]] = {}
    notes: list[QualityWarning] = []
    for key, values in sampled.items():
        source_values: set[Any] = set()
        why: str | None = None
        for held in holders.get(key, ()):
            if pa.types.is_dictionary(held.type):
                held = held.cast(held.type.value_type)
            if pa.types.is_nested(held.type):
                why = "not_hashable"  # a source the filter cannot read: withhold, never pass
                continue
            source_values.update(v for v in held.to_pylist() if v is not None)
        for table, column, strategy in pairs.get(key, ()):
            src_table, out_table = sources.get(table), outputs.get(table)
            if src_table is None or out_table is None:
                continue  # a generated table has no source to echo
            if column not in src_table.column_names or column not in out_table.column_names:
                continue
            src_col, out_col = src_table.column(column), out_table.column(column)
            why = why or _withheld_reason(
                strategy,
                table,
                src_col.type,
                out_col.type,
                dropped_tables,
                (table, column) in formatted_columns,
            )
        if why is not None:
            notes.append(
                QualityWarning(
                    code=reasons.warning.SAMPLED_VALUES_WITHHELD,
                    provider="post_validation",
                    column=key,
                    detail={"reason": why, "withheld_samples": len(values)},
                )
            )
            continue
        survivors = [v for v in values if v not in source_values]
        if survivors:
            kept[key] = survivors
    return kept, tuple(notes)
