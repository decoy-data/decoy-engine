"""Declared-relationship integrity facts for `scan_sources`.

For each relationship the user declared, count (never show) the parent rows, the parent rows
with a null key part, the parent duplicate excess, and per child the null-key rows and the
orphan rows. A child key that is null is not an orphan (SQL `MATCH SIMPLE`, the dbt
`relationships` test rule); parent duplicates are counted over complete non-null keys only.

Only key columns are read, and only from local files: Parquet through `LazySource` batches, CSV
through `read_csv_source` with a column projection (this module never opens a CSV or calls
pandas to read one), fixed width whole (no bounded iterator exists, so `bounded` is false).
The keys are appended batch by batch to tables in a DuckDB connection with a memory limit and a
spill directory, and the anti-join runs there, so key volume is bounded by disk, not memory.
The spill holds key values, which are row data, so it lives in a directory from the one
protected-directory allocator and is removed on every exit.

CSV key columns are read as text, as `decoy run` reads them; other formats keep their declared
types. Key ends match by the FK join's own key identity (`decoy_engine.internal.fk_tokens`),
never by an Arrow cast. When every end of a key label has one type, or the ends differ only in
integer width or string encoding (plain, large, dictionary), the values compare by type in DuckDB
(BIGINT or HUGEINT, VARCHAR), which agrees with the tokens. Any other mix (an integer against a
float or a string, a date against a timestamp, and so on) maps each batch's values to the join
token as a VARCHAR before loading, so the gate counts the orphans the join sees. A value the token
functions refuse gives `key_type_mismatch` and no counts, as the join refuses it. A relationship
that names a cloud table is `skipped_cloud` before any read, because the cloud CSV readers
download the whole object.

Nothing returned or raised here carries a key value: only counts, table names and positions.
The DuckDB statements are built from fixed column labels (`k0..kn`), never from user text.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, Final, Literal

import pyarrow as pa

from decoy_engine import fileaccess, reasons
from decoy_engine._duckdb_read import fetch_scalar
from decoy_engine._execution_error import name_repr
from decoy_engine._safe_text import is_memory_failure
from decoy_engine.config import PipelineConfigError, RelationshipConfig, parse_relationship_config
from decoy_engine.contracts.read_as_text import read_as_text_columns
from decoy_engine.fileaccess import ScratchDir, scratch_native
from decoy_engine.fileaccess._protected_dir import Win32Scratch
from decoy_engine.internal.memory_limit import parse_megabytes
from decoy_engine.profiling._key_loading import (
    JOIN_KEY_KIND,
    KeyCheckMemoryError,
    cast_batch,
    check_widths,
    duck_types,
    table_type,
    value_type,
)

# Small enough that the keys of a large table never sit in memory together.
MEMORY_LIMIT: Final = "512MB"
KEY_BATCH_ROWS: Final = 100_000
# Child rows one orphan count takes on. A larger child is counted in parts, so the join's state
# stays inside the DuckDB cap; 4M rows per part was measured to fit a 512 MB cap.
ORPHAN_ROWS_PER_PART: Final = 4_000_000

Status = Literal["checked", "key_type_mismatch", "skipped_cloud"]


@dataclass(frozen=True)
class ChildFacts:
    """Counts for one child of a relationship; `None` when the relationship was not checked."""

    table: str
    columns: tuple[str, ...]
    rows: int | None
    null_key_rows: int | None
    orphan_rows: int | None
    orphan_distinct_keys: int | None


@dataclass(frozen=True)
class RelationshipFacts:
    """Integrity counts for one declared relationship. Counts only: no key value is held."""

    parent: str
    parent_columns: tuple[str, ...]
    children: tuple[ChildFacts, ...]
    status: Status
    parent_rows: int | None
    parent_null_key_rows: int | None
    parent_duplicate_excess: int | None
    exact: bool
    bounded: bool
    warnings: tuple[reasons.ReasonRef, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "parent": self.parent,
            "parent_columns": list(self.parent_columns),
            "children": [
                {
                    "table": c.table,
                    "columns": list(c.columns),
                    "rows": c.rows,
                    "null_key_rows": c.null_key_rows,
                    "orphan_rows": c.orphan_rows,
                    "orphan_distinct_keys": c.orphan_distinct_keys,
                }
                for c in self.children
            ],
            "status": self.status,
            "parent_rows": self.parent_rows,
            "parent_null_key_rows": self.parent_null_key_rows,
            "parent_duplicate_excess": self.parent_duplicate_excess,
            "exact": self.exact,
            "bounded": self.bounded,
            "warnings": [asdict(w) for w in self.warnings],
        }


@dataclass(frozen=True)
class DeclaredRelationship:
    """A validated relationship: its tables exist in `sources` and its key widths agree."""

    position: int
    config: RelationshipConfig


@dataclass(frozen=True)
class KeyBatches:
    """The key columns of one table as Arrow batches labelled `k0..kn`, in declared order.

    `batches` can be called again: each call starts a new read. Every batch's column types are
    the declared schema's types or narrower in the same family; a wider batch is refused before
    it is loaded (`_check_widths`)."""

    schema: pa.Schema
    batches: Callable[[], Iterator[pa.RecordBatch]]
    bounded: bool = True


@dataclass(frozen=True)
class ChildKeyFacts:
    """Counts for one child of `key_facts`: rows, null-key rows and orphans."""

    rows: int
    null_key_rows: int
    orphan_rows: int
    orphan_distinct_keys: int


@dataclass(frozen=True)
class KeyFacts:
    """Counts for one parent key and its children, in the order the children were passed.

    A `key_type_mismatch` carries zero counts and no children."""

    status: Literal["checked", "key_type_mismatch"]
    parent_rows: int
    parent_null_key_rows: int
    parent_duplicate_excess: int
    children: tuple[ChildKeyFacts, ...]
    bounded: bool


def declare(
    sources: Mapping[str, Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    positions: Sequence[int] | None = None,
) -> tuple[DeclaredRelationship, ...]:
    """Validate each relationship against `RelationshipConfig` and `sources`. Reads no data.
    `positions` are the entries' places in the user's file (default: 1, 2, ...), so a refusal
    names the right one after a caller kept only some of them."""
    if positions is not None and not _usable_positions(positions, len(relationships)):
        raise PipelineConfigError(
            "relationship_positions must be strictly increasing positive integers, "
            "one per relationship"
        )
    return _declare(sources, relationships, positions or (), set_aside_generate=False)[0]


def _usable_positions(positions: Sequence[Any], count: int) -> bool:
    """Facts are keyed by position, so a repeat would merge two relationships into one."""
    ints = all(type(p) is int and p > 0 for p in positions)
    return ints and len(positions) == count and all(a < b for a, b in pairwise(positions))


def declare_pipeline(
    sources: Mapping[str, Mapping[str, Any]], relationships: Sequence[Mapping[str, Any]]
) -> tuple[tuple[DeclaredRelationship, ...], int]:
    """`declare` for a full pipeline. A relationship with an end whose table is not in
    `sources` (a generate table) is set aside and counted, not refused; scan has no rows to
    count for it. Every entry is parsed first, so a malformed one is a refusal either way."""
    return _declare(sources, relationships, (), set_aside_generate=True)


def _declare(
    sources: Mapping[str, Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    positions: Sequence[int],
    *,
    set_aside_generate: bool,
) -> tuple[tuple[DeclaredRelationship, ...], int]:
    numbered = zip(positions or range(1, len(relationships) + 1), relationships, strict=True)
    parsed = [
        (
            position,
            parse_relationship_config(dict(raw), prefix=f"relationship {position} is invalid"),
        )
        for position, raw in numbered
    ]
    declared = []
    unchecked = 0
    for position, config in parsed:
        if set_aside_generate and any(
            e.table not in sources for e in (config.parent, *config.children)
        ):
            unchecked += 1
            continue
        for end in (config.parent, *config.children):
            if end.table not in sources:
                raise PipelineConfigError(
                    f"relationship {position} names table {name_repr(end.table)}, which is not in sources"
                )
            if len(set(end.columns)) != len(end.columns):
                raise PipelineConfigError(
                    f"relationship {position} repeats a key column of table {name_repr(end.table)}"
                )
        if any(len(c.columns) != len(config.parent.columns) for c in config.children):
            raise PipelineConfigError(f"relationship {position} has key widths that differ")
        declared.append(DeclaredRelationship(position, config))
    return tuple(declared), unchecked


def relationship_facts(
    sources: Mapping[str, Mapping[str, Any]],
    declared: Sequence[DeclaredRelationship],
    *,
    spill_dir: Path | None = None,
    memory_limit: str | None = None,
) -> tuple[RelationshipFacts, ...]:
    """The facts for every relationship in `declared`, in order."""
    results: dict[int, RelationshipFacts] = {}
    local = []
    for rel in declared:
        if _is_cloud(sources, rel):
            results[rel.position] = _unchecked(rel.config, "skipped_cloud", True)
        else:
            local.append(rel)
    if local:
        # Allocated before any key column is read: when the protection cannot be applied the
        # scan stops here, with nothing written.
        with fileaccess.stage_scratch(under=spill_dir, win32_stand_in=True) as stage:
            for rel in local:
                results[rel.position] = _check(
                    sources, rel, stage.create_dir(f"r{rel.position}"), memory_limit or MEMORY_LIMIT
                )
    return tuple(results[rel.position] for rel in declared)


def _is_cloud(sources: Mapping[str, Mapping[str, Any]], rel: DeclaredRelationship) -> bool:
    ends = [rel.config.parent, *rel.config.children]
    return any(sources[e.table]["type"] != "file" for e in ends)


def _unchecked(
    config: RelationshipConfig, status: Status, bounded: bool, *warnings: reasons.ReasonRef
) -> RelationshipFacts:
    """A relationship with no counts: skipped, or refused before any row was compared."""
    return RelationshipFacts(
        parent=config.parent.table,
        parent_columns=tuple(config.parent.columns),
        children=tuple(
            ChildFacts(c.table, tuple(c.columns), None, None, None, None) for c in config.children
        ),
        status=status,
        parent_rows=None,
        parent_null_key_rows=None,
        parent_duplicate_excess=None,
        exact=False,
        bounded=bounded,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Reading key columns
# ---------------------------------------------------------------------------


def _labels(count: int) -> list[str]:
    return [f"k{n}" for n in range(count)]


def _missing(position: int, table: str) -> PipelineConfigError:
    return PipelineConfigError(
        f"relationship {position} names a key column that table {name_repr(table)} does not have"
    )


def _open_keys(
    position: int, name: str, descriptor: Mapping[str, Any], columns: Sequence[str]
) -> KeyBatches:
    # Imported here because decoy_engine.profile imports the profiling package.
    from decoy_engine import profile as src

    key = f"sources.{name}.path"
    labels = _labels(len(columns))
    fmt = descriptor["format"]
    if fmt == "csv":
        dialect = src.resolve_csv_dialect(descriptor)
        path = descriptor["path"]
        header = src.read_csv_source(path, dialect, table=name, dtype=str, nrows=0, field_key=key)
        if any(c not in header.columns for c in columns):
            raise _missing(position, name)
        text_schema = pa.schema([(label, pa.string()) for label in labels])

        def csv_batches() -> Iterator[pa.RecordBatch]:
            chunks = src.read_csv_source(
                path,
                dialect,
                table=name,
                dtype=str,
                chunksize=KEY_BATCH_ROWS,
                columns=columns,
                field_key=key,
            )
            for chunk in chunks:
                chunk.columns = labels
                yield pa.RecordBatch.from_pandas(chunk, schema=text_schema, preserve_index=False)

        return KeyBatches(text_schema, csv_batches)
    if fmt == "parquet":
        declared = read_as_text_columns(descriptor)
        lazy = src.LazySource(Path(descriptor["path"]), field_key=key, read_as_text=declared)
        file_schema = lazy.schema
        if any(c not in file_schema.names for c in columns):
            raise _missing(position, name)
        typed = pa.schema(
            [(lb, file_schema.field(c).type) for lb, c in zip(labels, columns, strict=True)]
        )

        def parquet_batches() -> Iterator[pa.RecordBatch]:
            for batch in lazy.iter_batches(KEY_BATCH_ROWS, columns=list(columns)):
                arrays = [batch.column(batch.schema.get_field_index(c)) for c in columns]
                yield pa.RecordBatch.from_arrays(arrays, schema=typed)

        return KeyBatches(typed, parquet_batches)
    # Fixed width: no bounded iterator exists, so the key columns are read whole.
    frame = src.build_declared_source(name, dict(descriptor)).to_frame()
    if any(c not in frame.columns for c in columns):
        raise _missing(position, name)
    table = pa.Table.from_pandas(frame[list(columns)], preserve_index=False)
    del frame
    table = table.rename_columns(labels)
    return KeyBatches(
        table.schema, lambda: iter(table.to_batches(max_chunksize=KEY_BATCH_ROWS)), bounded=False
    )


# ---------------------------------------------------------------------------
# DuckDB counts
# ---------------------------------------------------------------------------


def _before_fetch(conn: Any) -> None:
    """Runs after the orphan query executes and before its result is read. A test seam: it
    lets a test see the spill files while the loaded tables still exist."""


def _load(
    conn: Any,
    table: Literal["parent", "child"],
    keys: KeyBatches,
    duck: Sequence[str | pa.DataType | None],
) -> bool:
    """Create `table` from the empty schema, then append every batch. False if a value has no token."""
    schema = pa.schema(
        [
            (
                f.name,
                pa.string()
                if isinstance(kind, str) and kind == JOIN_KEY_KIND
                else table_type(kind)
                if isinstance(kind, pa.DataType)
                else value_type(f.type),
            )
            for f, kind in zip(keys.schema, duck, strict=True)
        ]
    )
    scratch_native(conn.register, "incoming", pa.Table.from_batches([], schema=schema))
    picks = ", ".join(
        f"{label}::{kind} AS {label}" if isinstance(kind, str) and kind != JOIN_KEY_KIND else label
        for label, kind in zip(_labels(len(duck)), duck, strict=True)
    )
    scratch_native(conn.execute, f"CREATE TABLE {table} AS SELECT {picks} FROM incoming")
    for batch in keys.batches():
        check_widths(batch, keys.schema.types, duck, table)
        loaded = cast_batch(batch, duck)
        if loaded is None:
            return False
        scratch_native(conn.register, "incoming", pa.Table.from_batches([loaded]))
        scratch_native(conn.execute, f"INSERT INTO {table} SELECT * FROM incoming")
    scratch_native(conn.unregister, "incoming")
    return True


class _NamingAllocation:
    """The key check's connection: a statement that fails to allocate raises `MemoryError`,
    over fixed text, before the scratch adapter reads it as a damaged file."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def execute(self, sql: str) -> Any:
        try:
            return self._conn.execute(sql)
        except Exception as exc:
            if not is_memory_failure(exc, failed_commit=True):
                raise
        raise MemoryError(fileaccess.MEMORY_TEXT)


def _count(conn: Any, sql: str, *, probe: bool = False) -> int:
    cursor = scratch_native(conn.execute, sql)
    if probe:
        _before_fetch(conn)
    # Drained read: a fetchone() here makes DuckDB 2.x reject the next conn.register().
    return int(scratch_native(fetch_scalar, cursor))


def _complete(alias: str, width: int) -> str:
    return " AND ".join(f"{alias}.{label} IS NOT NULL" for label in _labels(width))


def key_facts(
    parent: KeyBatches,
    children: Sequence[KeyBatches] = (),
    *,
    scratch: ScratchDir | Win32Scratch | Path,
    memory_limit: str,
) -> KeyFacts:
    """Counts for `parent` and each of `children`, computed in a DuckDB connection that spills
    under `scratch` (caller-owned; a `Path` is adopted as it always was) and is closed on every
    exit. Running out of memory anywhere raises `KeyCheckMemoryError`, so no partial count is
    ever returned; other exceptions propagate."""
    bounded = parent.bounded and all(k.bounded for k in children)
    try:
        return _key_facts(parent, children, scratch, memory_limit, bounded)
    except Exception as exc:
        if not is_memory_failure(exc):
            raise
    raise KeyCheckMemoryError(parse_megabytes(memory_limit), MEMORY_LIMIT)


def _key_facts(
    parent: KeyBatches,
    children: Sequence[KeyBatches],
    scratch: ScratchDir | Win32Scratch | Path,
    memory_limit: str,
    bounded: bool,
) -> KeyFacts:
    # Imported here because decoy_engine.execution imports the profiling package.
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb

    width = len(parent.schema)
    labels = _labels(width)
    cols = ", ".join(labels)
    on = " AND ".join(f"p.{label} = c.{label}" for label in labels)
    duck = duck_types([parent.schema, *(k.schema for k in children)])
    conn = connect_duckdb(temp_dir=scratch, memory_limit=memory_limit)
    naming = _NamingAllocation(conn)  # for every statement that loads or counts
    mismatch = KeyFacts("key_type_mismatch", 0, 0, 0, (), bounded)
    try:
        if not _load(naming, "parent", parent, duck):
            return mismatch
        complete = _complete("p", width)
        parent_rows = _count(naming, "SELECT count(*) FROM parent")
        complete_rows = _count(naming, f"SELECT count(*) FROM parent p WHERE {complete}")
        distinct = _count(
            naming, f"SELECT count(*) FROM (SELECT DISTINCT {cols} FROM parent p WHERE {complete})"
        )
        counted = []
        for keys in children:
            if not _load(naming, "child", keys, duck):
                return mismatch
            counted.append(_child_facts(naming, width, on))
            scratch_native(conn.execute, "DROP TABLE child")
    finally:
        scratch_native(conn.close)
    return KeyFacts(
        "checked",
        parent_rows,
        parent_rows - complete_rows,
        complete_rows - distinct,
        tuple(counted),
        bounded,
    )


def _check(
    sources: Mapping[str, Mapping[str, Any]],
    rel: DeclaredRelationship,
    duck_dir: ScratchDir | Win32Scratch,
    memory_limit: str,
) -> RelationshipFacts:
    config, parent = rel.config, rel.config.parent
    parent_keys = _open_keys(rel.position, parent.table, sources[parent.table], parent.columns)
    child_keys = [
        _open_keys(rel.position, c.table, sources[c.table], c.columns) for c in config.children
    ]
    facts = key_facts(parent_keys, child_keys, scratch=duck_dir, memory_limit=memory_limit)
    if facts.status == "key_type_mismatch":
        return _unchecked(
            config,
            "key_type_mismatch",
            facts.bounded,
            reasons.warning.SCAN_KEY_TYPE_MISMATCH.spec.ref,
        )
    return RelationshipFacts(
        parent=parent.table,
        parent_columns=tuple(parent.columns),
        children=tuple(
            ChildFacts(
                c.table,
                tuple(c.columns),
                f.rows,
                f.null_key_rows,
                f.orphan_rows,
                f.orphan_distinct_keys,
            )
            for c, f in zip(config.children, facts.children, strict=True)
        ),
        status="checked",
        parent_rows=facts.parent_rows,
        parent_null_key_rows=facts.parent_null_key_rows,
        parent_duplicate_excess=facts.parent_duplicate_excess,
        exact=True,
        bounded=facts.bounded,
    )


def _child_facts(conn: Any, width: int, on: str) -> ChildKeyFacts:
    """Orphan rows and distinct orphan keys are counted part by part and added up. The hash of the
    whole key picks the part, so every copy of a key, on both sides, is in one part; the match is
    still the full key. One very frequent key, or a parent too large for the cap, stays in one
    part however many there are, and ends in the memory refusal."""
    complete = _complete("c", width)
    rows = _count(conn, "SELECT count(*) FROM child")
    complete_rows = _count(conn, f"SELECT count(*) FROM child c WHERE {complete}")
    labels = _labels(width)
    keys = ", ".join(f"c.{label}" for label in labels)
    parts = max(1, -(-rows // ORPHAN_ROWS_PER_PART))
    orphan_rows = orphan_keys = 0
    for part in range(parts):
        child, parent = "child", "parent"
        if parts > 1:
            mine = f"WHERE hash({', '.join(labels)}) % {parts} = {part}"
            child = f"(SELECT * FROM child {mine})"
            parent = f"(SELECT * FROM parent {mine})"
        orphans = (
            f"FROM {child} c WHERE {complete} AND NOT EXISTS (SELECT 1 FROM {parent} p WHERE {on})"
        )
        orphan_rows += _count(conn, f"SELECT count(*) {orphans}", probe=True)
        orphan_keys += _count(conn, f"SELECT count(*) FROM (SELECT DISTINCT {keys} {orphans})")
    return ChildKeyFacts(rows, rows - complete_rows, orphan_rows, orphan_keys)


def column_distinct(
    keys: KeyBatches, *, scratch: ScratchDir | Win32Scratch | Path, memory_limit: str
) -> int:
    """Exact count of distinct non-null values in the one column `keys` reads (labelled `k0`).

    A float NaN is not a value here, as in pandas; DuckDB would count it. The type decides, not
    the data. `scratch` is caller-owned; the connection spills under it and is closed on every
    exit."""
    # Imported here because decoy_engine.execution imports the profiling package.
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb

    if len(keys.schema) != 1:
        raise ValueError("column_distinct: the keys must hold exactly one column")
    skip_nan = " FILTER (WHERE NOT isnan(k0))" if pa.types.is_floating(keys.schema.types[0]) else ""
    conn = connect_duckdb(temp_dir=scratch, memory_limit=memory_limit)
    try:
        # After `connect_duckdb`, which gives the coded refusal when DuckDB is not installed.
        from decoy_engine.fileaccess.adapters.duckdb import register_stream

        reader = pa.RecordBatchReader.from_batches(keys.schema, keys.batches())
        with register_stream(conn, "incoming", reader):
            return _count(conn, f"SELECT count(DISTINCT k0){skip_nan} FROM incoming")
    finally:
        scratch_native(conn.close)
