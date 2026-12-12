"""What a declared ``output_format`` does to a column, read from the plan.

The post-run scans compare source cells with published output cells. A column that F06 renders
with an ``output_format`` (a pad, a date format) publishes text that differs from its source
cell, so an unrendered compare misses a kept value and an unrendered sample can carry one. This
module is the one place that answers two questions from the plan alone:

- ``formatted_columns``: which (table, column) pairs are rendered by an output format;
- ``render_like_output``: a source column written by the same compiled formatter
  ``format_batch`` uses (``_catalog.format_value``), once per distinct value.

A value the formatter refuses becomes null, so it is never read as a match. No value reaches a
message.
"""

from __future__ import annotations

import importlib
from typing import Any

import pyarrow as pa

pc: Any = importlib.import_module("pyarrow.compute")


def _output_formats(plan: Any) -> dict[tuple[str, str], Any]:
    block = getattr(plan, "declared_casting", None)
    if block is None:
        return {}
    from decoy_engine.declared_casting._eligibility import contract_model

    found: dict[tuple[str, str], Any] = {}
    for declared in block.columns:
        spec = contract_model(declared).output_format
        if spec is not None:
            found[(declared.table, declared.column)] = spec
    return found


def formatted_columns(plan: Any) -> frozenset[tuple[str, str]]:
    """The (table, column) pairs a declared ``output_format`` renders."""
    return frozenset(_output_formats(plan))


def render_like_output(plan: Any, table: str, column: str, src: Any) -> Any:
    """``src`` as the column's declared ``output_format`` writes it, or ``src`` when it has none."""
    spec = _output_formats(plan).get((table, column))
    if spec is None:
        return src
    from decoy_engine.declared_casting import _catalog

    distinct = pc.unique(src.drop_null())
    if len(distinct) == 0:
        return pa.nulls(len(src), pa.string())
    rendered = []
    for value in distinct.to_pylist():
        result = _catalog.format_value(spec, value)
        rendered.append(result.value if result.ok else None)
    positions = pc.index_in(src, value_set=distinct)
    return pa.array(rendered, pa.string()).take(positions)
