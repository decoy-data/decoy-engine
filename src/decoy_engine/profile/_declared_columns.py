"""The pre-read boundary that checks every source column is declared in the config.

The error names a position, never a column: an undeclared name may be a data value, because
`has_header: true` on a headerless file makes the first data row the "header". One boundary
checks every catalog a route will read (config sources, supplied tables, loader tables and
chunks), and the declared set is the output projection's `known_output_columns` read from
config instead of from the plan.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal

from decoy_engine import fileaccess
from decoy_engine._pandas_meta import arrow_columns
from decoy_engine.contracts.read_as_text import read_as_text_columns
from decoy_engine.fileaccess import FileAccess
from decoy_engine.io import check_handed_over
from decoy_engine.io.source_dates import bind_date_read, check_source_schema
from decoy_engine.profile._csv_reader import (
    read_csv_source,
    resolve_csv_dialect,
    source_refusal,
)
from decoy_engine.profile._readers import build_declared_source
from decoy_engine.profile._scan_declaration import ScanDeclaration, inline_names, scan_declaration
from decoy_engine.validation_result import CODES

if TYPE_CHECKING:
    import pyarrow as pa

_TOKEN = object()
_ADMISSION_ONLY = "admission"

# The execution layer's rule for which declared columns the config creates itself: a table entry
# and the source's columns in, the created column names out. `profile` cannot import `execution`,
# so the policy crosses the boundary as this callable.
CreatedTargets = Callable[[Mapping[str, Any], Sequence[str]], frozenset[str]]

# Which columns of a table a date strategy reads (a raw table entry in), injected like the above.
DateReads = Callable[[Mapping[str, Any]], frozenset[str]]


def _admitted_columns(
    schema: pa.Schema, *, table: str, date_read: frozenset[str] | None
) -> tuple[str, ...]:
    """Door 1: the one place this module names the columns of an Arrow schema. With a date-read
    policy the source date schema rules run first; None means no judgement (profiling, scan)."""
    if date_read is not None:
        check_source_schema(schema, table=table, date_read=bind_date_read(schema, date_read))
    return arrow_columns(schema)


def _check_text(config: Mapping[str, Any], table: str, schema: pa.Schema) -> None:
    """A table, loader table or chunk that a caller hands over holds each `read_as_text` column
    of its source as text already; the readers of a descriptor cast, a caller does not."""
    declared = read_as_text_columns((config.get("sources") or {}).get(table))
    if declared:
        check_handed_over(schema, declared, table=table)


def _candidates(
    policy: DateReads | None, config: Mapping[str, Any], table: str
) -> frozenset[str] | None:
    return None if policy is None else policy(_table_entry(config, table))


def is_declared_column(entry: Mapping[str, Any]) -> bool:
    """A column entry counts as declared when it has a non-empty name and strategy."""
    name, strategy = entry.get("name"), entry.get("strategy")
    return isinstance(name, str) and bool(name) and isinstance(strategy, str) and bool(strategy)


def _table_entry(config: Mapping[str, Any], table: str) -> Mapping[str, Any]:
    for entry in config.get("tables") or []:
        if isinstance(entry, Mapping) and entry.get("name") == table:
            return entry
    return {}


def declared_columns(config: Mapping[str, Any], table: str) -> tuple[str, ...]:
    """Declared columns of `table` in order: its `columns` entries, the columns of its
    `drop_column` transforms, then the child columns of every composite relationship whose
    child is `table`. Scalar FK children are not added; they must be `columns` entries."""
    entry = _table_entry(config, table)
    names = [
        c["name"]
        for c in entry.get("columns") or []
        if isinstance(c, Mapping) and is_declared_column(c)
    ]
    for op in entry.get("transforms") or []:
        if isinstance(op, Mapping) and op.get("op") == "drop_column":
            names.extend(c for c in op.get("columns") or [] if isinstance(c, str))
    for rel in config.get("relationships") or []:
        for child in (rel.get("children") or []) if isinstance(rel, Mapping) else []:
            cols = child.get("columns") if isinstance(child, Mapping) else None
            if child.get("table") == table and isinstance(cols, list) and len(cols) > 1:
                names.extend(c for c in cols if isinstance(c, str))
    return tuple(dict.fromkeys(names))


def _descriptor_columns(
    descriptor: Mapping[str, Any],
    *,
    table: str,
    file_access: FileAccess | None,
    date_read: frozenset[str] | None,
) -> tuple[str, ...]:
    """A CSV keeps its header path and is never judged: it holds no Arrow date type and no
    pandas blob. Any other descriptor reads its footer schema only."""
    path = descriptor.get("path")
    is_csv = descriptor.get("type") == "file" and descriptor.get("format") == "csv"
    if is_csv and isinstance(path, str):
        dialect = resolve_csv_dialect(descriptor, table=table, file_access=file_access)
        if dialect.column_names is not None:
            return tuple(dialect.column_names)
        frame = read_csv_source(
            path,
            dialect,
            table=table,
            dtype=str,
            nrows=0,
            file_access=file_access,
            field_key=f"sources.{table}.path",
        )
        return tuple(str(c) for c in frame.columns)
    schema = build_declared_source(table, dict(descriptor), file_access=file_access).schema()
    return _admitted_columns(schema, table=table, date_read=date_read)


@fileaccess.entry_point
def source_columns(
    descriptor: Mapping[str, Any], *, table: str, file_access: FileAccess | None = None
) -> tuple[str, ...]:
    """The ordered column names a source descriptor yields, from a header or footer only."""
    return _descriptor_columns(descriptor, table=table, file_access=file_access, date_read=None)


@dataclasses.dataclass(frozen=True)
class DeclarationInput:
    """One catalog to check. `columns=None` is existence-only, never an accepted unknown."""

    table: str
    columns: tuple[str, ...] | None
    origin: str
    # A chunk's columns must also be among these (the `source_schema` a chunked caller gave).
    within: tuple[str, ...] | None = None
    # Declared columns the config creates itself on this table, so the source may lack them.
    # None turns the missing-column stage off: only the execution layer knows what is created.
    created: frozenset[str] | None = None
    # A supplied or chunked catalog's schema. `prepare_declared_sources` names it once the
    # date-read policy is known, because naming a schema can refuse it.
    schema: pa.Schema | None = dataclasses.field(default=None, repr=False)


@dataclasses.dataclass(frozen=True)
class DeclarationFinding:
    """One undeclared table, undeclared column set or declared-but-missing column set. `detail`
    is public; `undeclared` (the names behind it, whichever kind) is for the fixture codemod
    only and stays out of `repr`."""

    kind: Literal["table", "column", "missing"]
    table: str
    detail: str
    undeclared: tuple[str, ...] = dataclasses.field(default=(), repr=False)


def _missing_finding(item: DeclarationInput, lacking: Sequence[str]) -> DeclarationFinding:
    """`lacking` is in config order, so the name reported is the first one the config lists.
    When the catalog is the chunked caller's `source_schema`, or a chunk its schema also omits,
    the schema may be what is wrong."""
    table = item.table
    fix = "remove it or fix the name"
    if item.origin == "chunk" or (item.within is not None and lacking[0] not in item.within):
        fix = "remove it, fix the name, or add it to source_schema"
    return DeclarationFinding(
        "missing",
        table,
        f"column {lacking[0]} is declared but the source has no such column "
        f"({len(lacking)} missing); {fix}",
        tuple(lacking),
    )


def declaration_findings(
    config: Mapping[str, Any], inputs: Sequence[DeclarationInput]
) -> tuple[DeclarationFinding, ...]:
    """Every finding: undeclared tables, then undeclared columns, then declared-but-missing
    columns, each group in input order."""
    from decoy_engine.execution._pipeline_context import classify_table_kinds

    if not inputs:
        return ()
    known = {e.get("name") for e in config.get("tables") or [] if isinstance(e, Mapping)}
    kinds = classify_table_kinds(dict(config))
    tables: list[DeclarationFinding] = []
    columns: list[DeclarationFinding] = []
    absent: list[DeclarationFinding] = []
    for item in inputs:
        if item.table not in known:
            width = "" if item.columns is None else f" ({len(item.columns)} columns)"
            tables.append(
                DeclarationFinding(
                    "table",
                    item.table,
                    f"has no tables entry{width}; add a table named {item.table} that lists "
                    "every column, or remove the source",
                    item.columns or (),
                )
            )
        elif item.columns is not None and kinds.get(item.table) == "mask":
            ordered = declared_columns(config, item.table)
            in_config = frozenset(ordered)
            declared = in_config
            if item.within is not None:
                declared &= frozenset(item.within)
            missing = [(i, c) for i, c in enumerate(item.columns, 1) if c not in declared]
            if missing:
                # A column the config lists but `source_schema` leaves out needs the schema
                # fixed, not another config entry.
                fix = (
                    "add it to source_schema"
                    if missing[0][1] in in_config
                    else "list every column of the table, even as passthrough"
                )
                columns.append(
                    DeclarationFinding(
                        "column",
                        item.table,
                        f"column {missing[0][0]} of {len(item.columns)} "
                        f"({len(missing)} undeclared); {fix}",
                        tuple(c for _, c in missing),
                    )
                )
            lacking = (
                []
                if item.created is None
                else [c for c in ordered if c not in item.columns and c not in item.created]
            )
            if lacking:
                absent.append(_missing_finding(item, lacking))
    return (*tables, *columns, *absent)


def check_columns_declared(config: Mapping[str, Any], inputs: Sequence[DeclarationInput]) -> None:
    """Raise the first finding as its registered refusal; return when all is declared."""
    findings = declaration_findings(config, inputs)
    if not findings:
        return
    first = findings[0]
    kind = first.kind
    if kind == "table":
        raise source_refusal(CODES.SOURCE_FILE_UNDECLARED_TABLE, first.table, first.detail)
    if kind == "column":
        raise source_refusal(CODES.SOURCE_FILE_UNDECLARED_COLUMN, first.table, first.detail)
    if kind == "missing":
        refusal = source_refusal(
            CODES.SOURCE_FILE_DECLARED_COLUMN_MISSING, first.table, first.detail
        )
        # The config's own names, so a caller can say which column without reading the text.
        refusal.path = f"tables.{first.table}.columns.{first.undeclared[0]}"
        raise refusal
    raise AssertionError("unreachable finding kind")


def _config_sources(config: Mapping[str, Any]) -> tuple[tuple[str, Mapping[str, Any]], ...]:
    sources = config.get("sources") or {}
    return tuple((name, d) for name, d in sources.items() if isinstance(d, Mapping))


def descriptors_within(
    config: Mapping[str, Any], only_tables: frozenset[str] | None = None
) -> tuple[tuple[str, Mapping[str, Any]], ...]:
    """The one narrowing of the source descriptors a run may open: those of `only_tables`, or all
    of them for `None`. Every reader of a descriptor (declaration, duplicate-name check, profile)
    takes its set from here, so a table outside a narrowed run is never opened."""
    return tuple(
        (n, d) for n, d in _config_sources(config) if only_tables is None or n in only_tables
    )


def _supplied(schemas: Mapping[str, pa.Schema]) -> tuple[DeclarationInput, ...]:
    return tuple(
        DeclarationInput(name, None, "supplied", schema=schemas[name]) for name in sorted(schemas)
    )


def _run_schemas(
    schemas: Mapping[str, pa.Schema], loader_schemas: Mapping[str, pa.Schema]
) -> dict[str, pa.Schema]:
    """Supplied tables by their own schema, loader tables as declared; one schema per table."""
    import pyarrow as pa

    merged = dict(schemas)
    for name, schema in loader_schemas.items():
        if not isinstance(schema, pa.Schema):
            raise TypeError("run_pipeline: each source_loader_schemas value must be a pa.Schema.")
        if name in merged and not merged[name].equals(schema):
            raise ValueError("run_pipeline: a table has two different declared schemas.")
        merged[name] = schema
    return merged


@dataclasses.dataclass(frozen=True)
class DeclarationRequest:
    """What a route will read, as the catalogs `prepare_declared_sources` resolves and checks.
    Built only by the classmethods."""

    _config: Mapping[str, Any]
    _descriptors: tuple[tuple[str, Mapping[str, Any]], ...]
    _inputs: tuple[DeclarationInput, ...]
    _remote: tuple[str, ...] = ()
    _scan: ScanDeclaration | None = None

    @property
    def config(self) -> Mapping[str, Any]:
        """The config the request was built from."""
        return self._config

    @property
    def remote_sources(self) -> tuple[str, ...]:
        """Names of the non-file sources (`s3`, `gcs`, or a type added later) a `for_validate`
        request left unchecked."""
        return self._remote

    @classmethod
    def for_validate(cls, config: Mapping[str, Any]) -> DeclarationRequest:
        """The offline form of `for_descriptors`: only local file sources are read, for their
        header or footer. Any other source type (`s3`, `gcs`, or one added later) is never opened (validate must not need cloud
        credentials or a network); its name is in `remote_sources` so the caller can say it was
        not checked. `decoy run` uses `for_descriptors` and still refuses before any row."""
        local = tuple((n, d) for n, d in _config_sources(config) if d.get("type") == "file")
        remote = tuple(n for n, d in _config_sources(config) if d.get("type") != "file")
        return cls(config, local, (), remote)

    @classmethod
    def for_descriptors(
        cls, config: Mapping[str, Any], only_tables: frozenset[str] | None = None
    ) -> DeclarationRequest:
        return cls(config, descriptors_within(config, only_tables), ())

    @classmethod
    def for_scan(
        cls, config: Mapping[str, Any], tables: Sequence[str] | None = None
    ) -> DeclarationRequest:
        """A scan of a sources-only file or a full pipeline. It checks no columns: the scan
        finds them. Shape refusals are raised here, a names-file refusal by `prepare`."""
        return cls(config, (), (), _scan=scan_declaration(config, tables))

    @classmethod
    def for_supplied(
        cls, config: Mapping[str, Any], schemas: Mapping[str, pa.Schema]
    ) -> DeclarationRequest:
        return cls(config, (), _supplied(schemas))

    @classmethod
    def for_run(
        cls,
        config: Mapping[str, Any],
        schemas: Mapping[str, pa.Schema],
        loader_schemas: Mapping[str, pa.Schema] | None = None,
        only_tables: frozenset[str] | None = None,
    ) -> DeclarationRequest:
        """`loader_schemas` declares the tables a source loader serves, checked before it runs.
        `only_tables` narrows the descriptors read to those tables: a narrowed run never opens
        the source of a table it does not run."""
        merged = _run_schemas(schemas, loader_schemas or {})
        # `_run_schemas` keeps the loader's schema for a table both name (`equals` ignores
        # metadata), but routing profiles the resident one: judge it too, for admission only.
        shadowed = tuple(
            DeclarationInput(name, None, _ADMISSION_ONLY, schema=schemas[name])
            for name in sorted(schemas)
            if name in (loader_schemas or {})
        )
        return cls(config, descriptors_within(config, only_tables), (*shadowed, *_supplied(merged)))

    @classmethod
    def for_chunks(
        cls, config: Mapping[str, Any], table: str, source_schema: pa.Schema | None
    ) -> DeclarationRequest:
        inputs = [DeclarationInput(name, None, "descriptor") for name, _ in _config_sources(config)]
        inputs.append(DeclarationInput(table, None, "chunk"))
        if source_schema is not None:
            inputs.append(DeclarationInput(table, None, "chunk", schema=source_schema))
        return cls(config, (), tuple(inputs))


class PreparedDeclaredSources:
    """Proof that a route's catalogs were checked before any data row was read.

    Only `prepare_declared_sources` builds one. A catalog a route meets later (a chunk, a
    loader table) goes through the same module-level check.
    """

    def __init__(
        self,
        token: object,
        config: Mapping[str, Any],
        inputs: tuple[DeclarationInput, ...],
        created_targets: CreatedTargets | None = None,
        scan: ScanDeclaration | None = None,
        date_reads: DateReads | None = None,
        covered: frozenset[str] = frozenset(),
    ) -> None:
        if token is not _TOKEN:
            raise TypeError("PreparedDeclaredSources is built by prepare_declared_sources")
        self._config = config
        self._created_targets = created_targets
        self._date_reads = date_reads
        self._scan = scan
        self._config_id = id(config)
        # The descriptor tables whose headers and footers this capability checked.
        self._covered = covered
        self.inputs = inputs
        # `for_chunks` with a schema: the columns a chunk of that table may carry.
        self._chunk_columns = {
            i.table: i.columns for i in inputs if i.origin == "chunk" and i.columns is not None
        }

    @property
    def scan_declaration(self) -> ScanDeclaration:
        """The declaration of a `for_scan` request; any other capability raises `TypeError`."""
        if self._scan is None:
            raise TypeError("scan_declaration needs a capability prepared from for_scan")
        return self._scan

    def matches(self, config: Mapping[str, Any]) -> bool:
        """True when `config` is the object this capability was prepared for."""
        return id(config) == self._config_id

    def covers(self, config: Mapping[str, Any], only_tables: frozenset[str] | None = None) -> bool:
        """True when this capability was prepared for `config` and checked every descriptor table
        of the request (`None` means all of them); a wider request must be prepared again."""
        wanted = {name for name, _ in descriptors_within(config, only_tables)}
        return self.matches(config) and wanted <= self._covered

    def created(self, table: str, columns: Iterable[str]) -> frozenset[str]:
        """Columns of `table` the config creates itself, given the source's `columns`; none
        unless the route's policy says so."""
        if self._created_targets is None:
            return frozenset()
        return self._created_targets(_table_entry(self._config, table), tuple(columns))

    def _admitted(self, table: str, schema: pa.Schema) -> tuple[str, ...]:
        """The names of a schema met after the request, judged by the run's policy."""
        _check_text(self._config, table, schema)
        date_read = _candidates(self._date_reads, self._config, table)
        return _admitted_columns(schema, table=table, date_read=date_read)

    def date_read(self, table: str, schema: pa.Schema) -> frozenset[str]:
        """The date-strategy-read fields of `schema` for `table`, bound as Door 1 binds them.
        Empty when the route carries no policy."""
        candidates = _candidates(self._date_reads, self._config, table)
        return bind_date_read(schema, candidates) if candidates is not None else frozenset()

    def _created_or_none(self, table: str, columns: tuple[str, ...]) -> frozenset[str] | None:
        return None if self._created_targets is None else self.created(table, columns)

    def check_names(self, table: str, names: Iterable[str]) -> None:
        within = self._chunk_columns.get(table)
        have = tuple(names)
        check_columns_declared(
            self._config,
            [DeclarationInput(table, have, "check", within, self._created_or_none(table, have))],
        )

    def checked_chunks(
        self, table: str, first_names: Iterable[str], chunk_iter: Iterable[Any]
    ) -> Iterator[Any]:
        """The later chunks, each checked just before it is yielded. The first chunk's names
        are checked now."""
        self.check_names(table, first_names)
        return (self._checked_chunk(table, chunk) for chunk in chunk_iter)

    def checked_stream(self, table: str, first: pa.Table, rest: Iterable[Any]) -> Iterator[Any]:
        """`checked_chunks` for a stream whose first chunk is already pulled: its names come
        from the chunk's own schema, so a stored pandas index is never an undeclared column."""
        return self.checked_chunks(table, self._admitted(table, first.schema), rest)

    def _checked_chunk(self, table: str, chunk: Any) -> Any:
        self.check_names(table, self._admitted(table, chunk.schema))
        return chunk

    def checked_loader(
        self, loader: Callable[[str], Any], served: Iterable[str]
    ) -> Callable[[str], Any]:
        """`loader` wrapped so each table it returns is checked before the caller sees it.

        `served` names the tables with a declared schema; any other table is refused before the
        loader runs, so an empty or partial schema map cannot let a loader read first. When it
        is the schema map, the loaded field types must also equal the declared ones: routing
        trusted the declaration, so a loader that returns other types is refused here.
        """
        declared_tables = frozenset(served)
        declared_schemas = served if isinstance(served, Mapping) else {}

        def load(name: str) -> Any:
            if name not in declared_tables:
                raise ValueError(
                    "run_pipeline: the source_loader was asked for a table with no entry in "
                    "source_loader_schemas."
                )
            loaded = loader(name)
            self.check_names(name, self._admitted(name, loaded.schema))
            declared = declared_schemas.get(name)
            if declared is not None:
                _check_declared_types(name, declared, loaded.schema)
            return loaded

        return load


def _check_declared_types(table: str, declared: pa.Schema, loaded: pa.Schema) -> None:
    """Refuse a loaded schema whose field types differ from the declaration, naming the count."""
    differing = 0
    for field in declared:
        index = loaded.get_field_index(field.name)
        if index >= 0 and not loaded.field(index).type.equals(field.type):
            differing += 1
    if differing:
        raise source_refusal(
            CODES.SOURCE_FILE_DECLARED_COLUMN_MISSING,
            table,
            f"loader returned {differing} field type(s) that differ from source_loader_schemas",
        )


def _with_created(
    config: Mapping[str, Any], item: DeclarationInput, policy: CreatedTargets
) -> DeclarationInput:
    if item.columns is None:
        return item
    created = policy(_table_entry(config, item.table), item.columns)
    return dataclasses.replace(item, created=created)


def _named(item: DeclarationInput, date_read: frozenset[str] | None) -> DeclarationInput:
    """`item` with its columns named from its schema (judged first by the date-read policy)."""
    if item.schema is None:
        return item
    names = _admitted_columns(item.schema, table=item.table, date_read=date_read)
    return dataclasses.replace(item, columns=names, schema=None)


@fileaccess.entry_point
def prepare_declared_sources(
    request: DeclarationRequest,
    *,
    file_access: FileAccess | None = None,
    created_targets: CreatedTargets | None = None,
    date_reads: DateReads | None = None,
) -> PreparedDeclaredSources:
    """Resolve the request into ordered inputs, check them once, and return the capability.

    `created_targets` and `date_reads` are the execution layer's policies; a route gets both
    through `prepare_declared_execution_sources`."""
    scan = None if request._scan is None else inline_names(request._scan, file_access)
    cfg = request._config
    resolved = [
        DeclarationInput(
            name,
            _descriptor_columns(
                descriptor,
                table=name,
                file_access=file_access,
                date_read=_candidates(date_reads, cfg, name),
            ),
            "descriptor",
        )
        for name, descriptor in request._descriptors
    ]
    for handed in request._inputs:
        if handed.schema is not None:
            _check_text(cfg, handed.table, handed.schema)
    named = [_named(i, _candidates(date_reads, cfg, i.table)) for i in request._inputs]
    inputs = (*resolved, *(i for i in named if i.origin != _ADMISSION_ONLY))
    if created_targets is not None:
        inputs = tuple(_with_created(cfg, i, created_targets) for i in inputs)
    check_columns_declared(cfg, inputs)
    covered = frozenset(name for name, _ in request._descriptors)
    return PreparedDeclaredSources(_TOKEN, cfg, inputs, created_targets, scan, date_reads, covered)


__all__ = [
    "DeclarationFinding",
    "DeclarationRequest",
    "PreparedDeclaredSources",
    "ScanDeclaration",
    "check_columns_declared",
    "declaration_findings",
    "declared_columns",
    "descriptors_within",
    "prepare_declared_sources",
    "source_columns",
]
