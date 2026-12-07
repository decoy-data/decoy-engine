"""Chunked-route admission checks that only group_key needs.

group_key keys each row on a SIBLING column of the same row, so a chunk always holds the
value it needs and chunking cannot split it. Two properties still have to hold for the native
chunked leg to equal the oracle chunked leg, and both are decided here, from the config alone.

- The sibling must reach group_key unmasked. The oracle reads the `group_by` column at
  group_key's position in the work order, so another node that masks the sibling first changes
  what it reads. The native leg masks every column from the source chunk and never feeds a
  masked column back, so a masked or self-anchored sibling stays on the oracle leg. This is the
  gate the full-frame route applies (`_unified_slice_resident_types._group_key_sibling_admitted`);
  that one answers a boolean, so the chunked route names its own reasons.
- The sibling's Arrow type must be in the collision-free native domain. That is the real-type
  check in `_real_type_admission`, not this module, because it needs the first chunk.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pyarrow as pa

from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode
from decoy_engine.plan.column_access import group_by_sibling


def group_by_columns(config: dict[str, Any], table: str) -> dict[str, str]:
    """`{group_key column: its group_by column}` for `table`, read from the config.

    A column whose `group_by` is not a non-empty string is left out: the plan compiler
    rejects it before routing."""
    out: dict[str, str] = {}
    for table_cfg in config.get("tables") or ():
        if not isinstance(table_cfg, dict) or table_cfg.get("name") != table:
            continue
        for col in table_cfg.get("columns") or ():
            if not isinstance(col, dict) or col.get("strategy") != "group_key":
                continue
            group_by = group_by_sibling(col.get("provider_config"))
            if isinstance(col.get("name"), str) and group_by is not None:
                out[col["name"]] = group_by
    return out


def date_typed_date_shift(strategy: Any, arrow_type: pa.DataType) -> bool:
    """Whether a column is a date_shift over a native date type (`date32` or `date64`)."""
    return strategy == "date_shift" and pa.types.is_date(arrow_type)


def _date_shift_targets(config: dict[str, Any], table: str, first_schema: pa.Schema) -> list[str]:
    """The date_shift columns of `table` whose real first-chunk type is a native date."""
    names: list[str] = []
    for table_cfg in config.get("tables") or ():
        if not isinstance(table_cfg, dict) or table_cfg.get("name") != table:
            continue
        for col in table_cfg.get("columns") or ():
            name = col.get("name") if isinstance(col, dict) else None
            if (
                isinstance(name, str)
                and name in first_schema.names
                and date_typed_date_shift(col.get("strategy"), first_schema.field(name).type)
            ):
                names.append(name)
    return names


def sibling_resident_sources(
    config: dict[str, Any], table: str, first_schema: pa.Schema | None
) -> dict[str, pa.Table] | None:
    """The first chunk's group_by siblings and typed date_shift targets as an empty resident
    table, or None when there are none to give.

    The plan compiler reads a sibling's type from the profile, whose coarse labels call an
    int64 column that holds nulls `double`, so the compiled node would reject a sibling the
    native leg runs. Giving the compiler the real first-chunk type, for the siblings only,
    makes that one decision resident-Arrow-authoritative, as the full-frame route's is, and
    leaves every other column on the profile. A typed date_shift target needs the same, so the
    compile's config gate sees its real type and applies the `date32` check."""
    if first_schema is None:
        return None
    fields: dict[str, pa.Field] = {}
    for group_by in group_by_columns(config, table).values():
        if group_by in first_schema.names:
            fields[group_by] = first_schema.field(group_by)
    for target in _date_shift_targets(config, table, first_schema):
        fields[target] = first_schema.field(target)
    if not fields:
        return None
    try:
        return {table: pa.schema(list(fields.values())).empty_table()}
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        # An exotic sibling type (a union) cannot build an empty table; the real-type gate
        # still declines it.
        return None


def order_dependence_code(
    column: str, group_by: str, table_nodes: Iterable[Any]
) -> RouteDeclineCode | None:
    """The one decision on whether a group_key's sibling reaches it unmasked: the typed refusal,
    or None. Both lanes read it, so they cannot name the cause differently.

    `table_nodes` are the compiled nodes of the table. Any node other than a passthrough that
    covers the sibling masks it, and a self-anchor (`group_by` is the column itself) is such a
    node by definition. Composite nodes count: they cover several columns."""
    if group_by == column:
        return RouteDeclineCode.GROUP_KEY_SELF_ANCHOR
    for node in table_nodes:
        if group_by in node.columns and node.strategy != "passthrough":
            return RouteDeclineCode.GROUP_KEY_MASKED_SIBLING
    return None


def order_dependence_reason(code: RouteDeclineCode, column: str, group_by: str) -> str:
    """The pinned legacy text for one order-dependence code."""
    if code is RouteDeclineCode.GROUP_KEY_SELF_ANCHOR:
        return f"group_key_self_anchor_not_native_chunked_route:{column}"
    return f"group_key_masked_sibling_not_native_chunked_route:{column}:{group_by}"
