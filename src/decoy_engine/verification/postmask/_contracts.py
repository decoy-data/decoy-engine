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

from decoy_engine import reasons
from decoy_engine._execution_error import postmask_not_inspectable
from decoy_engine.declared_casting import compile_inverse
from decoy_engine.internal.cell_identity import (
    Column,
    IdentityFacts,
    IdentityFailure,
    read_cells,
    repeats,
)
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.profiling import KEY_BATCH_ROWS
from decoy_engine.verification.postmask._date_sentinels import (
    DeclaredSentinels,
    compare_without_sentinels,
)

if TYPE_CHECKING:
    from decoy_engine.verification.postmask._column_facts import ColumnFacts
    from decoy_engine.verification.postmask._stream_input import TableBatches

Compare = Callable[[Column, Column], IdentityFacts | IdentityFailure]


@dataclass(frozen=True)
class OutputContract:
    """`decode` gives the value of one non-null published cell, or raises `ValueError` when the
    cell is not what the formatter writes. It compares against a source the run typed."""

    decode: Callable[[object], object]

    def sides(self, src: Column, out: Column) -> tuple[Column, Column]:
        """`src` and `out` as the values to compare. The published form is checked."""
        return src, _values(self._published(out))

    def form_error(self, cells: Column) -> str | None:
        """The failure code when a published cell is not what the formatter writes."""
        try:
            self._published(cells)
        except UnreadableCellError:
            return _UNREADABLE
        return None

    def _published(self, out: Column) -> list[object]:
        return [None if is_null_cell(c) else self._value(c) for c in read_cells(out)]

    def _value(self, cell: object) -> object:
        try:
            return self.decode(cell)
        except ValueError:
            # Outside the handler's chain: the parser's message can carry the cell.
            pass
        raise UnreadableCellError

    def comparing(self, compare: Compare) -> Compare:
        """`compare`, with both sides read as this column's values first."""

        def decided(src: Column, out: Column) -> IdentityFacts | IdentityFailure:
            try:
                typed, values = self.sides(src, out)
            except UnreadableCellError:
                return IdentityFailure(_UNREADABLE)
            return compare(typed, values)

        return decided


# The registered reason both reporting paths raise a finding on.
_UNREADABLE = reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE


def compare_column(
    contract: OutputContract | None,
    compare: Compare,
    src: Column,
    out: Column,
    declared: DeclaredSentinels | None,
) -> IdentityFacts | IdentityFailure:
    """The identity of one column: the rows it keeps on purpose left out, and the output read back
    by the contract."""
    if contract is not None:
        compare = contract.comparing(compare)
    return compare_without_sentinels(compare, src, out, declared)


def _values(cells: list[object]) -> pa.Array:
    """Read-back values as one column the authority compares. Only an unsigned 64-bit value is
    past what Arrow infers."""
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
                decode=compile_inverse(spec)
            )
    return found


def form_checked(
    facts: Mapping[str, Mapping[str, ColumnFacts]], outputs: Mapping[str, TableBatches]
) -> dict[str, dict[str, ColumnFacts]]:
    """`facts` with the published form of each contracted column checked, also where the column
    has no source to pair with or the rows cannot be paired."""
    checked = {table: dict(columns) for table, columns in facts.items()}
    for name, table in outputs.items():
        for column, contract in table.contracts.items():
            fact = checked.get(name, {}).get(column)
            if fact is None or fact.identity_error is not None:
                continue
            for batch in table.read([column], KEY_BATCH_ROWS):
                if error := contract.form_error(batch.column(0)):
                    checked[name][column] = replace(fact, identity_error=error)
                    break
    return checked


def contracted(
    outputs: Mapping[str, TableBatches], config: Mapping[str, Any]
) -> dict[str, TableBatches]:
    """`outputs` with each table's comparison contracts."""
    found = output_contracts(config)
    return {name: _attached(table, found.get(name, {})) for name, table in outputs.items()}


def _attached(table: TableBatches, contracts: Mapping[str, OutputContract]) -> TableBatches:
    """`table` with `contracts`. Identity a caller cached before them was read without them, so
    it is dropped and every column is read again."""
    if not contracts:
        return table
    return replace(table, contracts=contracts, identity=None)


@dataclass(frozen=True)
class TypedOrText(OutputContract):
    """How a source column read as (typed, text) pairs is compared with its output column: a row
    that repeats its text is unchanged, however the typed value reads."""

    decode: Callable[[object], object] = lambda cell: cell

    def sides(self, src: Any, out: Any) -> tuple[Any, Any]:
        written = src.field("text").to_numpy(zero_copy_only=False)
        series = arrow_to_series(
            src.field("typed"),
            on_unrepresentable=postmask_not_inspectable,
            widen=True,
            types_mapper=exact_int_types_mapper,
            name="source",
        )
        same = repeats(read_cells(out), written)
        if same.any():
            series = series.astype(object)
            series[same] = written[same]
        return series, out

    def form_error(self, cells: Any) -> str | None:
        return None
