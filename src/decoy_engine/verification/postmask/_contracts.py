"""What one output column is compared as.

A column the run rendered with a declared `output_format` is read back to the value it stands for,
so identity is decided value against value and not spelling against spelling. The read-back is for
identity only: detectors and distinct counts keep the published cells. A null stays null, and a
cell that is not in the exact form the formatter writes is a failed read, never "different"."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.declared_casting import compile_inverse
from decoy_engine.internal.cell_identity import (
    Column,
    IdentityFacts,
    IdentityFailure,
    read_cells,
)
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.pandas_missing import is_null_cell

if TYPE_CHECKING:
    from decoy_engine.verification.postmask._stream_input import TableBatches

Compare = Callable[[Column, Column], IdentityFacts | IdentityFailure]


@dataclass(frozen=True)
class OutputContract:
    """`decode` gives the value of one non-null published cell, or raises `ValueError` when the
    cell is not what the formatter writes. `text` is true for a declared string column."""

    decode: Callable[[object], object]
    text: bool

    def decoded(self, src: Column, out: Column) -> Column:
        """`out` as the values to compare with `src`. A source still held as text is not typed,
        so the published cells are compared with it as they stand."""
        if not self.text and _is_text(src):
            return out
        cells: list[object] = []
        for cell in read_cells(out):
            cells.append(None if is_null_cell(cell) else self._value(cell))
        return _values(cells)

    def _value(self, cell: object) -> object:
        try:
            return self.decode(cell)
        except ValueError:
            # Outside the handler's chain: the parser's message can carry the cell.
            pass
        raise UnreadableCellError

    def comparing(self, compare: Compare) -> Compare:
        """`compare`, reading the output side back first."""

        def decided(src: Column, out: Column) -> IdentityFacts | IdentityFailure:
            try:
                values = self.decoded(src, out)
            except UnreadableCellError:
                return IdentityFailure(_UNREADABLE)
            return compare(src, values)

        return decided


_UNREADABLE = "postmask_column_not_inspectable"


def _is_text(column: Column) -> bool:
    """Whether the first cell that holds a value is a str."""
    return next((isinstance(c, str) for c in read_cells(column) if not is_null_cell(c)), False)


def _values(cells: list[object]) -> pa.Array:
    """The read-back values as one column the authority compares. Only an unsigned 64-bit value
    is past what Arrow infers."""
    for kind in (None, pa.uint64()):
        try:
            return pa.array(cells, type=kind)
        except (OverflowError, pa.ArrowException):
            pass
    raise UnreadableCellError


def output_contracts(config: Mapping[str, Any]) -> dict[str, dict[str, OutputContract]]:
    """`{table: {column: contract}}` for the columns of `config` that declare an output format."""
    found: dict[str, dict[str, OutputContract]] = {}
    for table in config.get("tables") or ():
        name = table.get("name") if isinstance(table, Mapping) else None
        if not isinstance(name, str):
            continue
        for column in table.get("columns") or ():
            spec = column.get("output_format") if isinstance(column, Mapping) else None
            if not spec or not isinstance(column.get("name"), str):
                continue
            found.setdefault(name, {})[column["name"]] = OutputContract(
                decode=compile_inverse(spec), text=column.get("logical_type") == "string"
            )
    return found


def contracted(
    outputs: Mapping[str, TableBatches], config: Mapping[str, Any]
) -> dict[str, TableBatches]:
    """`outputs` with each table's comparison contracts."""
    found = output_contracts(config)
    return {name: replace(table, contracts=found.get(name, {})) for name, table in outputs.items()}


def comparer(
    contracts: Mapping[str, Mapping[str, OutputContract]],
    table: str,
    column: str,
    compare: Compare,
) -> Compare:
    """`compare` for one column of the frame checks, reading the output back where it must."""
    contract = contracts.get(table, {}).get(column)
    return compare if contract is None else contract.comparing(compare)
