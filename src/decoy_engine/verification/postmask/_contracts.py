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
from decoy_engine.declared_casting import DeclaredCastRun, compile_inverse
from decoy_engine.internal.cell_identity import (
    Column,
    IdentityFacts,
    IdentityFailure,
    read_cells,
)
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.profiling import KEY_BATCH_ROWS, passes_through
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
    cell is not what the formatter writes. `cast` types a source column still held as text by the
    column's own declared casting. `as_written` is set by the one caller whose source is the
    input as it stands: the published cells are then compared with it unread."""

    decode: Callable[[object], object]
    cast: Callable[[pa.Array], pa.Array] | None = None
    as_written: bool = False

    def typed(self, src: Column) -> Column:
        """`src` as the run typed it: the whole column cast at once where it is held as text."""
        if self.cast is None or self.as_written:
            return src
        text = _as_text(src)
        return src if text is None else self.cast(text)

    def sides(self, src: Column, out: Column) -> tuple[Column, Column]:
        """`src` and `out` as the values to compare. The published form is checked either way."""
        values = self._published(out)
        if self.as_written:
            return src, out
        return self.typed(src), _values(values)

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


def _as_text(column: Column) -> pa.Array | None:
    """`column` as an Arrow text or binary array, a dictionary read through; None when it holds
    anything else."""
    try:
        array = (
            column
            if isinstance(column, pa.Array | pa.ChunkedArray)
            else pa.array(column, from_pandas=True)
        )
        if isinstance(array, pa.ChunkedArray):
            array = array.combine_chunks()
        if pa.types.is_dictionary(array.type):
            array = array.cast(array.type.value_type)
    except (pa.ArrowException, TypeError, ValueError, OverflowError):
        return None
    kind = array.type
    held_as_text = (
        pa.types.is_string(kind)
        or pa.types.is_large_string(kind)
        or pa.types.is_binary(kind)
        or pa.types.is_large_binary(kind)
    )
    return array if held_as_text else None


def compare_column(
    contract: OutputContract | None,
    compare: Compare,
    src: Column,
    out: Column,
    declared: DeclaredSentinels | None,
) -> IdentityFacts | IdentityFailure:
    """The identity of one column. The source is typed first, so the rows a column keeps on
    purpose are picked from typed values, and the output is read back by the contract."""
    if contract is None:
        return compare_without_sentinels(compare, src, out, declared)
    try:
        typed = contract.typed(src)
    except Exception as exc:
        if passes_through(exc):
            raise
        return IdentityFailure(type(exc).__name__)
    return compare_without_sentinels(contract.comparing(compare), typed, out, declared)


def _values(cells: list[object]) -> pa.Array:
    """Read-back values as one column the authority compares. Only an unsigned 64-bit value is
    past what Arrow infers."""
    for kind in (None, pa.uint64()):
        try:
            return pa.array(cells, type=kind)
        except (OverflowError, pa.ArrowException):
            pass
    raise UnreadableCellError


def output_contracts(
    config: Mapping[str, Any], *, as_written: bool = False
) -> dict[str, dict[str, OutputContract]]:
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
            found.setdefault(name, {})[column["name"]] = _contract(column, spec, as_written)
    return found


def _contract(column: Mapping[str, Any], spec: Any, as_written: bool) -> OutputContract:
    text = column.get("logical_type") == "string"
    return OutputContract(
        decode=compile_inverse(spec),
        cast=None if text or not column.get("parse_format") else _casting(column),
        # A declared string is read back on every route: its source is already the value.
        as_written=as_written and not text,
    )


def _casting(column: Mapping[str, Any]) -> Callable[[pa.Array], pa.Array]:
    """The column's declared casting over a whole text column, counting and storing nothing. A
    cell a run would have set aside reads as null, so the rows still line up."""
    name = column["name"]
    policy = column.get("error_policy")
    # Only how the source is read: the mask and the output format play no part in that.
    only = {
        **{k: v for k, v in column.items() if k not in ("output_format", "provider_config")},
        "strategy": "passthrough",
        "error_policy": "null" if policy == "quarantine" else policy,
    }
    config = {"tables": [{"name": _TYPED, "columns": [only]}], "relationships": [], "targets": {}}

    def cast(text: pa.Array) -> pa.Array:
        # A function-level import, as the cast's other callers have: plan reaches this package.
        from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract

        run = DeclaredCastRun(compile_declared_casting_contract(config))
        return run.typed_view(_TYPED, name, pa.table({name: text}))

    return cast


_TYPED = "typed"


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


def form_error(
    contracts: Mapping[str, Mapping[str, OutputContract]],
    table: str,
    column: str,
    cells: Column,
) -> str | None:
    """`OutputContract.form_error` for a frame column, None where it has no contract."""
    contract = contracts.get(table, {}).get(column)
    return None if contract is None else contract.form_error(cells)
