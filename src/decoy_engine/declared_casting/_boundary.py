"""The single casting boundary: sentinel -> parse before masking, format after masking.

`DeclaredCastRun` is the one object every route calls (`cast_sources_pre_mask`,
`format_outputs_post_mask`): there is no route-private parser. It applies each column's contract
to the framed lexeme, applies the declared disposition exactly once (fail / field-null / row
quarantine) and reduces everything to value-free counts. It returns new Arrow tables; it never
mutates its inputs. Rows are identified by absolute position in the source table, so attribution
is independent of any batch partitioning.

Disposition scopes (FRAME): ``fail`` aborts; ``null`` is field-level and keeps the row;
``quarantine`` is row-level and removes the whole row from normal output, streaming the original
framed row to the protected sink. A row that fails several fields is quarantined once.
"""

from __future__ import annotations

import dataclasses
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_repr
from decoy_engine.contracts import (
    declared_casting as C,  # noqa: N812 -- short alias for the contract namespace
)
from decoy_engine.contracts.column_shape import ColumnShape, native_date_shapes
from decoy_engine.contracts.declared_casting import date_shift_owns_declared_format
from decoy_engine.declared_casting import _catalog
from decoy_engine.declared_casting import (
    _counts as K,  # noqa: N812 -- short alias for the contract namespace
)
from decoy_engine.declared_casting import (
    _quarantine_protocol as P,  # noqa: N812 -- short alias for the contract namespace
)
from decoy_engine.declared_casting._cleanup import (
    CONFIRMED,
    FAILED,
    NOT_NEEDED,
    CleanupOutcome,
    report_cleanup_failure,
)
from decoy_engine.declared_casting._eligibility import contract_model, input_type_fits
from decoy_engine.declared_casting._texts import SourceTexts

_R = reasons.runtime


_INTEGER_TYPES = {
    (True, 8): pa.int8,
    (True, 16): pa.int16,
    (True, 32): pa.int32,
    (True, 64): pa.int64,
    (False, 8): pa.uint8,
    (False, 16): pa.uint16,
    (False, 32): pa.uint32,
    (False, 64): pa.uint64,
}


def arrow_type_for_spec(parse_format: Any) -> pa.DataType:
    """The Arrow type a validated parse format yields (one mapping for declared and generated cells)."""
    logical = type(parse_format).logical
    if logical == "string":
        return pa.string()
    if logical == "integer":
        return _INTEGER_TYPES[(bool(parse_format.signed), parse_format.bit_width)]()
    if logical in ("decimal", "currency"):
        return pa.decimal128(parse_format.precision, parse_format.scale)
    if logical == "boolean":
        return pa.bool_()
    return pa.date32()


def arrow_type(model: C.DeclaredColumnContractV1) -> pa.DataType:
    return arrow_type_for_spec(model.parse_format)


@dataclass(frozen=True)
class _Col:
    table: str
    name: str
    model: C.DeclaredColumnContractV1
    parse: Callable[[Any], Any]
    fmt: Callable[[Any], Any] | None
    sentinels: tuple[Any, ...]
    binary: bool
    policy: str


def _compile(plan: Any) -> dict[str, list[_Col]]:
    by_table: dict[str, list[_Col]] = {}
    for c in plan.columns:
        model = contract_model(c)
        sentinels = (
            model.sentinel_to_null.decoded(binary=model.binary_input)
            if model.sentinel_to_null
            else ()
        )
        by_table.setdefault(c.table, []).append(
            _Col(
                c.table,
                c.column,
                model,
                _catalog.compile_parser(model.parse_format),
                _catalog.compile_formatter(model.output_format)
                if model.output_format is not None
                else None,
                sentinels,
                model.binary_input,
                model.error_policy,
            )
        )
    return by_table


def open_cast_run(plan: Any, runtime: Any) -> DeclaredCastRun | None:
    """The run's casting boundary, or None when the plan declares no contract."""
    block = getattr(plan, "declared_casting", None)
    return DeclaredCastRun(block, runtime) if block is not None else None


def _new_positions(kept: Mapping[str, list[int]]) -> dict[str, dict[int, int]]:
    """Per table, each kept row's old index to its new one."""
    return {t: {old: new for new, old in enumerate(rows)} for t, rows in kept.items()}


def remap_row_errors(records: Any, kept: Mapping[str, list[int]]) -> tuple[Any, ...]:
    """Row errors keep pointing at the same rows after declared quarantine removed some.

    ``kept[table]`` lists the old index of every row of that table that remains; a table absent
    from ``kept`` lost no rows. Order is preserved.
    """
    if not kept:
        return tuple(records)
    index = _new_positions(kept)
    out = []
    for rec in records:
        table_index = index.get(rec.table)
        if table_index is None:
            out.append(rec)
        elif rec.row_index in table_index:
            out.append(dataclasses.replace(rec, row_index=table_index[rec.row_index]))
    return tuple(out)


def remap_failed_cells(cells: Any, kept: Mapping[str, list[int]]) -> None:
    """The failed cells of each table in ``kept`` follow their rows, by the same map the row
    errors use. A removed row's cell is dropped; a table absent from ``kept`` is unchanged."""
    for table, new_of_old in _new_positions(kept).items():
        cells.remap(table, new_of_old)


def declared_integer_columns(plan: Any) -> dict[str, set[str]]:
    """Declared integer columns per table.

    pandas widens an Arrow integer column that holds a null to float64, which would turn a typed
    ``42`` into ``42.0`` (and round past 2**53) before the post-mask format stage. These columns
    join the lossless-typing set the adapters already keep exact for FK keys and anchors.
    """
    block = getattr(plan, "declared_casting", None)
    out: dict[str, set[str]] = {}
    for c in getattr(block, "columns", None) or ():
        if contract_model(c).logical_type == "integer":
            out.setdefault(c.table, set()).add(c.column)
    return out


def declared_date_shift_columns(plan: Any) -> frozenset[tuple[str, str]]:
    """(table, column) of each date_shift column whose declared text output is its parse format.

    These are the columns that may run `date_shift` with no `date_format`: the declared contract
    parses the cells first and the handler sees dates, and writes text in the parsed form. A column
    with an `output_format` is left out: it stays a typed date up to the output boundary, where
    that format renders it once.
    """
    block = getattr(plan, "declared_casting", None)
    return frozenset(
        (c.table, c.column)
        for c in getattr(block, "columns", None) or ()
        if c.strategy == "date_shift"
        and contract_model(c).output_format is None
        and date_shift_owns_declared_format(
            nested=False,
            logical_type=contract_model(c).logical_type,
            has_parse_format=True,
        )
    )


def plan_column_shapes(plan: Any) -> dict[tuple[str, str], ColumnShape]:
    """(table, column) -> the shape the plan recorded for each column under a shape-reading strategy.

    The one list the numeric handlers' backstop reads: a handler skips its declaration only when
    the plan lists the column with a shape that needs none, never from the pandas dtype.
    """
    return {(c.table, c.column): c.shape for c in getattr(plan, "column_shapes", None) or ()}


def plan_native_date_shapes(plan: Any) -> dict[tuple[str, str], ColumnShape]:
    """(table, column) -> the shape of each column a date strategy reads as a native date.

    The one view every route reads. An F06-declared date_shift column without an `output_format`
    is left out, because it writes text, so a caller that read `plan_column_shapes` would type it.
    """
    return native_date_shapes(plan_column_shapes(plan), declared_date_shift_columns(plan))


def table_native_date_shapes(plan: Any, table: str) -> dict[str, ColumnShape]:
    """column -> shape for the native date columns of `table`: the one per-table filter over
    `plan_native_date_shapes`, so no route repeats the `(table, column)` split."""
    return {c: shape for (t, c), shape in plan_native_date_shapes(plan).items() if t == table}


@dataclass
class CastBatch:
    """One cast batch: the typed rows that continue, where they came from, and the raw framing.

    ``positions`` are absolute source rows (independent of how the source was partitioned);
    ``offset`` is the absolute row of ``raw``'s first row; ``raw`` is kept only for a table that
    can quarantine, because only then does a later stage need the original framed row.
    """

    table: pa.Table
    positions: list[int]
    offset: int
    raw: pa.Table | None
    # The typed rows before any quarantine drop: the view a membership scan needs. Same object as
    # `table` when nothing was dropped.
    full: pa.Table | None = None


class DeclaredCastRun:
    """One run's declared casting: ledger, quarantine session and per-table whole-table batches.

    The kernel is batch-shaped (``cast_batch`` / ``format_batch``); ``pre_mask`` / ``post_mask``
    are the same kernel applied to a resident table as a single batch, so a route that streams
    chunks and a route that holds the table cannot diverge.
    """

    def __init__(self, plan: Any, runtime: Any = None) -> None:
        self._tables = _compile(plan)
        self._policy_block = dict(plan.quarantine) if plan.quarantine else None
        self._runtime = runtime
        self._run_id = (
            (getattr(runtime, "run_id", None) or secrets.token_hex(16)) if runtime else ""
        )
        self._ledger = K.CastIssueLedger()
        self._whole: dict[str, CastBatch] = {}
        self._by_chunk: tuple[str, ...] = ()  # cast and rendered chunk by chunk, in a lane
        self._session: P.QuarantineSession | None = None
        self._receipt: P.QuarantineReceipt | None = None
        self._last_cleanup = NOT_NEEDED
        self._written: set[tuple[str, int]] = set()
        self._texts: SourceTexts | None = None

    # -- public entry points -------------------------------------------------------------------
    def tables(self) -> frozenset[str]:
        return frozenset(self._tables)

    def typed_empty(self, table: str, src: pa.Table) -> pa.Table:
        """No rows of `src` in the types that `cast_batch` gives it; a sink fixes its schema on
        these before it sees a chunk. An undeclared table comes back as it is."""
        if table not in self._tables:
            return src
        return self.cast_batch(table, src.slice(0, 0), record=False).table

    def declared_columns(self, table: str) -> tuple[str, ...]:
        """The columns of `table` this run casts (a re-read must carry them all)."""
        return tuple(c.name for c in self._tables[table])

    def quarantine_tables(self) -> frozenset[str]:
        """Tables with at least one quarantine-policy column: the only ones whose cast drops rows."""
        return frozenset(
            t for t, cols in self._tables.items() if any(c.policy == "quarantine" for c in cols)
        )

    def rows_dropped_tables(self) -> frozenset[str]:
        """Tables a parse or format quarantine removed at least one row from."""
        return frozenset(table for table, _row in self._ledger.quarantined_rows())

    def format_tables(self) -> frozenset[str]:
        """Tables with at least one output format, i.e. those that need a post-mask stage."""
        return frozenset(t for t, cols in self._tables.items() if any(c.fmt for c in cols))

    def cast_batch(
        self, table: str, src: pa.Table | pa.RecordBatch, *, offset: int = 0, record: bool = True
    ) -> CastBatch:
        """Cast one batch (``offset`` = absolute row of its first row) and drop quarantined rows.

        ``record=False`` makes the same decisions without touching the ledger or the quarantine
        sink, for a route that re-reads a source in several passes: only one pass may count.
        """
        if isinstance(src, pa.RecordBatch):
            src = pa.Table.from_batches([src])
        cols = self._tables[table]
        ledger = self._ledger if record else K.CastIssueLedger()
        ledger.new_batch()
        positions = list(range(offset, offset + src.num_rows))
        replaced = {col.name: self._cast_column(table, col, src, positions, ledger) for col in cols}
        names = src.column_names
        typed = pa.table({n: replaced.get(n, src.column(n)) for n in names})
        raw = src if any(c.policy == "quarantine" for c in cols) else None
        dropped = [i for i, p in enumerate(positions) if ledger.is_quarantined(table, p)]
        if record and self._texts is not None:
            self._texts.keep(table, src, offset, dropped)
        if not dropped:
            return CastBatch(typed, positions, offset, raw, typed)
        if record:
            self._write_rows(table, [positions[i] for i in dropped], raw, offset)
        gone = set(dropped)
        keep = [i for i in range(src.num_rows) if i not in gone]
        return CastBatch(
            typed.take(pa.array(keep, pa.int64())),
            [positions[i] for i in keep],
            offset,
            raw,
            typed,
        )

    def typed_view(self, table: str, column: str, src: pa.Table) -> pa.Array:
        """`column` of `src` as the cast reads it, for a transform that comes before the cast.

        The same parser, sentinels and dispositions with a ledger of its own: `fail` raises as the
        cast does, `null` and `quarantine` leave the cell empty. Nothing is counted or stored,
        because the cast itself reads the row later, if it is still there."""
        col = next(c for c in self._tables[table] if c.name == column)
        positions = list(range(src.num_rows))
        return self._cast_column(table, col, src, positions, K.CastIssueLedger())

    def typed_views(self, table: str) -> dict[str, pa.DataType]:
        """The type that `typed_view` gives each declared column of `table`."""
        return {c.name: arrow_type(c.model) for c in self._tables.get(table, ())}

    def format_batch(
        self, table: str, out: pa.Table, batch: CastBatch, *, record: bool = True
    ) -> tuple[pa.Table, list[int] | None]:
        """Render a masked batch; returns it and, when rows were removed, the kept indices."""
        cols = self._tables[table]
        if out.num_rows == 0:
            # A frame with no rows carries no values to infer a type from (pandas turns an empty
            # object column into `null`), so every route gives it the cast input's schema with
            # the formats rendered.
            return self.rendered_schema(table, batch.table.schema).empty_table(), None
        if not any(c.fmt is not None for c in cols):
            return out, None
        ledger = self._ledger if record else K.CastIssueLedger()
        ledger.new_batch()
        positions = batch.positions
        replaced: dict[str, pa.Array] = {}
        for col in cols:
            if col.fmt is None:
                continue
            values = out.column(col.name).to_pylist()
            rendered: list[Any] = [None] * len(values)
            for i, value in enumerate(values):
                if value is None:
                    continue
                result = col.fmt(value)
                if result.ok:
                    rendered[i] = result.value
                else:
                    self._disposition(table, col, positions[i], "format", result.reason, ledger)
            replaced[col.name] = pa.array(
                rendered, type=pa.binary() if col.model.output_format.binary else pa.string()
            )
        formatted = pa.table({n: replaced.get(n, out.column(n)) for n in out.column_names})
        dropped = [i for i, p in enumerate(positions) if ledger.is_quarantined(table, p)]
        if not dropped:
            return formatted, None
        if record:
            self._write_rows(table, [positions[i] for i in dropped], batch.raw, batch.offset)
        gone = set(dropped)
        keep = [i for i in range(out.num_rows) if i not in gone]
        batch.positions = [positions[i] for i in keep]
        return formatted.take(pa.array(keep, pa.int64())), keep

    def pre_mask(self, sources: Mapping[str, Any], split: Any = None) -> dict[str, Any]:
        """Cast each declared source whole, except the tables that `split` casts in their lanes."""
        from decoy_engine.execution._pipeline_sources import materialize_source

        out = dict(sources)
        self._by_chunk = split.dispatched if split is not None else ()
        if self._texts is not None:
            self._texts.whole = True
        for table in self._tables:
            if table in sources and table not in self._by_chunk:
                self._whole[table] = self.cast_batch(table, materialize_source(sources[table]))
                out[table] = self._whole[table].table
        return out

    def full_sources(self, sources: Mapping[str, Any]) -> dict[str, Any]:
        """``sources`` with each whole-table cast batch swapped for its rows from before any
        quarantine drop: a membership scan reads it, so a dropped value still counts as source."""
        out = dict(sources)
        for table, batch in self._whole.items():
            if table in out and batch.full is not None:
                out[table] = batch.full
        return out

    def post_mask(
        self, outputs: Mapping[str, pa.Table], sources: Mapping[str, Any]
    ) -> tuple[dict[str, pa.Table], dict[str, Any], dict[str, list[int]]]:
        """Formatted outputs, companion sources, and per-table kept-row maps (old index per new)."""
        new_out, new_src, kept = dict(outputs), dict(sources), {}
        for table in self._tables:
            if table in outputs and table in self._whole:
                table_out, keep = self.format_batch(table, outputs[table], self._whole[table])
                new_out[table] = table_out
                if keep is not None:
                    kept[table] = keep
                    if isinstance(sources.get(table), pa.Table):
                        new_src[table] = sources[table].take(pa.array(keep, pa.int64()))
        lanes = {n: new_out[n] for n in self._by_chunk if n in new_out}
        return new_out, self.align_sources(new_src, lanes), kept

    def rendered_schema(self, table: str, schema: pa.Schema) -> pa.Schema:
        """``schema`` with every formatted column typed as its rendered form (text or bytes)."""
        out = schema
        for col in self._tables.get(table, ()):
            if col.fmt is None or col.name not in schema.names:
                continue
            kind = pa.binary() if col.model.output_format.binary else pa.string()
            out = out.set(out.get_field_index(col.name), pa.field(col.name, kind))
        return out

    def reread(self, table: str, src: pa.Table | pa.RecordBatch, *, offset: int = 0) -> pa.Table:
        """Raw rows of `table` from `offset`, typed as the run typed them: only the rows the run
        kept, with nothing counted or stored a second time."""
        batch = self.cast_batch(table, src, offset=offset, record=False)
        gone = self._ledger.is_quarantined
        keep = [i for i, p in enumerate(batch.positions) if not gone(table, p)]
        return batch.table.take(pa.array(keep, pa.int64()))

    def release_table(self, table: str) -> None:
        """Let go of the whole-table cast batch of `table`, which holds its raw rows when a
        quarantine policy needs them: the route is done with the table."""
        self._whole.pop(table, None)

    def removed_rows(self, table: str) -> int:
        """How many rows of `table` quarantine removed, at parse or at format."""
        return sum(name == table for name, _row in self._ledger.quarantined_rows())

    def align_sources(
        self, sources: Mapping[str, Any], outputs: Mapping[str, pa.Table]
    ) -> dict[str, Any]:
        """Typed companion rows for tables whose chunks were cast and rendered inside a lane:
        the same rows, in the same order, as the lane published."""
        out = dict(sources)
        for table in self._tables:
            if isinstance(src := sources.get(table), pa.Table) and table in outputs:
                out[table] = self.reread(table, src)
        return out

    def load_table(self, table: str, src: Any) -> Any:
        """``src`` cast as one whole-table batch when ``table`` is declared, else unchanged."""
        return self.pre_mask({table: src})[table] if table in self._tables else src

    def render_table(
        self, table: str, out: pa.Table, records: Any = ()
    ) -> tuple[pa.Table, tuple[Any, ...], list[int] | None]:
        """``out`` rendered, the row errors re-pointed at the rows that remain, and the kept row
        indices when the render quarantined any (None when every row stayed)."""
        if table not in self._tables:
            return out, tuple(records), None
        rendered, _, kept = self.post_mask({table: out}, {})
        return rendered[table], remap_row_errors(records, kept), kept.get(table)

    def finish(self) -> tuple[dict[str, Any], P.OpaqueRetrievalToken | None]:
        """Seal LAST: callers invoke this after every failure-capable validation, and ``abort``
        still discards the sealed artifact if anything after it fails."""
        evidence = self._ledger.counts(completeness=K.COMPLETE)
        token = None
        if self._session is not None:
            self._receipt = self._runtime.sink.seal(self._session)
            self._session = None
            evidence["quarantine"] = self._receipt.to_evidence()
            token = self._runtime.sink.get_retrieval_token(
                self._receipt,
                P.QuarantineAccessContext(owner=self._runtime.owner, run_id=self._run_id),
            )
        return evidence, token

    def abort(self, failing: BaseException | None = None) -> CleanupOutcome:
        """Remove the run's quarantine: the open session or an already sealed artifact.

        Never raises and never forgets what it could not remove: on a failed cleanup the session
        or receipt is kept (a later ``abort`` retries), the outcome names the artifact, and
        ``failing`` (the run's own failure, which still propagates) is amended with it."""
        if self._session is None and self._receipt is None:
            return CleanupOutcome(self._last_cleanup)
        store = self._runtime.sink
        ref = run_id = key_version = ""
        expires_at: float | None = None
        state = CONFIRMED
        if self._session is not None:
            ref = str(self._session.session_id)
            if self._attempt(store.abort, self._session) != CONFIRMED:
                state = FAILED
            else:
                self._session = None
        if self._receipt is not None:
            ref, run_id = self._receipt.ref, self._receipt.run_id
            key_version, expires_at = self._receipt.key_version, self._receipt.expires_at
            if self._attempt(store.discard, self._receipt) != CONFIRMED:
                state = FAILED
            else:
                self._receipt = None
        self._last_cleanup = state
        if state == CONFIRMED:
            return CleanupOutcome(CONFIRMED)
        outcome = CleanupOutcome(FAILED, ref, run_id or self._run_id, key_version, expires_at)
        return report_cleanup_failure(failing, outcome)

    @staticmethod
    def _attempt(step: Callable[[Any], Any], target: Any) -> str:
        try:
            return str(step(target))
        except Exception:  # a store error must not replace the run's own failure
            return FAILED

    def partial_counts(self) -> dict[str, Any]:
        return self._ledger.counts(completeness=K.PARTIAL)

    # -- internals ----------------------------------------------------------------------------------

    def _cast_column(
        self, table: str, col: _Col, src: pa.Table, positions: list[int], ledger: K.CastIssueLedger
    ) -> pa.Array:
        self._check_physical(col, src.schema.field(col.name).type)
        values = src.column(col.name).to_pylist()
        out: list[Any] = [None] * len(values)
        for i, raw in enumerate(values):
            if raw is None:
                continue
            if col.sentinels and _is_sentinel(col, raw):
                ledger.add_sentinel(table, col.name)
                continue
            result = col.parse(raw)
            if result.ok:
                out[i] = result.value
            else:
                self._disposition(table, col, positions[i], "parse", result.reason, ledger)
        return pa.array(out, type=arrow_type(col.model))

    @staticmethod
    def _check_physical(col: _Col, dtype: pa.DataType) -> None:
        # `null`: every cell is empty, nothing to parse.
        if not input_type_fits(col.binary, dtype) and not pa.types.is_null(dtype):
            from decoy_engine.execution._errors import DeclaredCastRouteError

            raise DeclaredCastRouteError(
                code=reasons.route.DECLARED_CAST_INPUT_TYPE_INCOMPATIBLE,
                message=f"column {name_repr(col.name)} arrived with a physical type its declared contract cannot parse.",
            )

    def _disposition(
        self,
        table: str,
        col: _Col,
        position: int,
        stage: str,
        reason: Any,
        ledger: K.CastIssueLedger,
    ) -> None:
        ledger.add(K.CastIssue(table, col.name, position, stage, reason, col.policy))
        if col.policy == "fail":
            from decoy_engine.execution._errors import DeclaredCastValueError

            counts = ledger.counts(completeness=K.PARTIAL)
            raise DeclaredCastValueError(code=reason, counts=counts, column=col.name)

    # -- quarantine --------------------------------------------------------------------------------

    def _write_rows(
        self, table: str, positions: list[int], raw: pa.Table | None, offset: int
    ) -> None:
        store = self._runtime.sink
        if self._session is None:
            self._session = store.begin(
                P.QuarantineRun(owner=self._runtime.owner, run_id=self._run_id),
                P.QuarantinePolicy.model_validate(self._policy_block),
            )
        for pos in positions:
            if (table, pos) in self._written:
                continue
            self._written.add((table, pos))
            row = raw.slice(pos - offset, 1).to_pylist()[0] if raw is not None else {}
            store.write_row(
                self._session,
                P.QuarantineEnvelope(table, pos, self._ledger.row_reasons(table, pos), row),
            )


def _is_sentinel(col: _Col, raw: Any) -> bool:
    if col.binary:
        return isinstance(raw, (bytes, bytearray)) and bytes(raw) in col.sentinels
    return isinstance(raw, str) and raw in col.sentinels
