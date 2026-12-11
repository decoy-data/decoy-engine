"""A source column rendered the way its masked output column was rendered.

The post-run leakage scan and the sampled-value filter compare a source cell with an output cell.
When the output is text but the source is typed (a date after the F06 declared cast), the two
only match once the source is written the way the output was. One function owns that decision:

- An F06 column with an ``output_format`` is rendered by the same compiled formatter
  ``format_batch`` uses (``_catalog.format_value``); the format lives in the cast contract.
- Otherwise a temporal source under a text output uses the column's ``provider_config.date_format``.
- Any other pair (a typed output, a text source) is returned unchanged, so a typed date column
  that ``date_shift`` writes back typed is compared as typed.

The formatter runs once per distinct source value, not per row. A value the formatter refuses
becomes null, so it is never read as a match. No value reaches a message.
"""

from __future__ import annotations

import importlib
from typing import Any

import pyarrow as pa

pc: Any = importlib.import_module("pyarrow.compute")


def _is_text(kind: pa.DataType) -> bool:
    return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind))


def _is_temporal(kind: pa.DataType) -> bool:
    return bool(pa.types.is_date(kind) or pa.types.is_timestamp(kind))


def _declared_output_format(plan: Any, table: str, column: str) -> Any:
    block = getattr(plan, "declared_casting", None)
    if block is None:
        return None
    from decoy_engine.declared_casting._eligibility import contract_model

    for declared in block.columns:
        if declared.table == table and declared.column == column:
            return contract_model(declared).output_format
    return None


def column_date_format(plan: Any, table: str, column: str) -> object:
    """The ``provider_config.date_format`` the plan holds for one column, or None."""
    for name, table_seed in plan.seed_envelope.per_table:
        if name == table:
            for col, seed in table_seed.per_column:
                if col == column:
                    return dict(seed.provider_config).get("date_format")
    return None


def _formatted(src: Any, spec: Any) -> Any:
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


def source_as_output(
    plan: Any,
    table: str,
    column: str,
    src: Any,
    output_type: pa.DataType | None,
    date_format: object = None,
) -> Any:
    """``src`` rendered like the output column of ``output_type``, or ``src`` when none applies."""
    if output_type is None or not _is_text(output_type) or _is_text(src.type):
        return src
    spec = _declared_output_format(plan, table, column)
    if spec is not None:
        return _formatted(src, spec)
    if _is_temporal(src.type) and isinstance(date_format, str) and date_format.strip():
        return pc.strftime(src, format=date_format)
    return src
