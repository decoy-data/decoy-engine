"""The raw source of a public check, typed once at the entry by the declared casting.

A run hands the checks sources it has already typed. A caller that hands them what it read says
so, and every declared column is then cast here, with the casting boundary's own rules, before
anything looks at it: the preserved-row masks, distinct counts, subsets and identity all see the
same typed values. Nothing is counted or stored. A column the casting refuses is a failed check."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pyarrow as pa

from decoy_engine.declared_casting import type_source_column
from decoy_engine.profiling import KEY_BATCH_ROWS
from decoy_engine.verification.postmask._contracts import contracted
from decoy_engine.verification.postmask._stream_input import TableBatches, from_table

Refused = dict[tuple[str, str], str]


def _casts(config: Mapping[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """`{table: {column: how its source is read}}` for every declared column."""
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for table in config.get("tables") or ():
        name = table.get("name") if isinstance(table, Mapping) else None
        if not isinstance(name, str):
            continue
        for column in table.get("columns") or ():
            if not column.get("logical_type") or not column.get("parse_format"):
                continue
            policy = column.get("error_policy")
            # Only how the source is read: the mask and the output format play no part in that.
            # A cell a run would have set aside reads as null, so the rows still line up.
            found.setdefault(name, {})[column["name"]] = {
                **{
                    k: v for k, v in column.items() if k not in ("output_format", "provider_config")
                },
                "strategy": "passthrough",
                "error_policy": "null" if policy == "quarantine" else policy,
            }
    return found


def typed_frames(
    frames: Mapping[str, Any], config: Mapping[str, Any]
) -> tuple[dict[str, Any], Refused]:
    """`frames` with every declared column typed, and the columns the casting refused."""
    typed, refused = dict(frames), Refused()
    for table, columns in _casts(config).items():
        frame = frames.get(table)
        if frame is None:
            continue
        frame = frame.copy()
        for name, column in columns.items():
            if name not in frame.columns:
                continue
            values, why = type_source_column(column, frame[name])
            if values is None:
                refused[(table, name)] = str(why)
                continue
            # The frame's own column class: objects, so a null never turns integers into floats.
            frame[name] = type(frame[name])(values.to_pylist(), index=frame.index, dtype=object)
        typed[table] = frame
    return typed, refused


def typed_batches(
    tables: Mapping[str, TableBatches], config: Mapping[str, Any]
) -> tuple[dict[str, TableBatches], dict[str, str]]:
    """`tables` with every declared column typed, each read once, and the tables the casting
    refused a column of."""
    typed, refused = dict(tables), dict[str, str]()
    for table, columns in _casts(config).items():
        held = tables.get(table)
        if held is None:
            continue
        read = held.read(held.schema.names, KEY_BATCH_ROWS)
        whole = pa.Table.from_batches(list(read), schema=held.schema)
        for name, column in columns.items():
            if name not in whole.column_names:
                continue
            values, why = type_source_column(column, whole.column(name))
            if values is None:
                refused[table] = str(why)
                del typed[table]
                break
            whole = whole.set_column(whole.column_names.index(name), name, values)
        else:
            typed[table] = from_table(table, whole)
    return typed, refused


def entry_tables(
    sources: Mapping[str, TableBatches],
    outputs: Mapping[str, TableBatches],
    config: Mapping[str, Any],
    raw: bool,
) -> tuple[dict[str, TableBatches], dict[str, TableBatches], dict[str, str]]:
    """The two sides of a batch check: a raw source typed, each output with its contracts, and
    the tables whose source the casting refused."""
    typed, refused = typed_batches(sources, config) if raw else (dict(sources), {})
    return typed, contracted(outputs, config), refused
