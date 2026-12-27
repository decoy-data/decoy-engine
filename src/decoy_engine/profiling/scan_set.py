"""`scan_sources`: one scan over many declared tables, and the `scan-set/v1` document.

Tables are scanned one at a time and each frame is dropped before the next read, so memory is
bounded by the largest sample, not the sum. Every source in the mapping is validated up front,
selected or not. Column names come from the producer's header text, read as the descriptor
declares it (`has_header`, `column_names`), never inferred. When the header guard flags a
header row that looks like data, the persisted core writes positional names (`c0..cn`) in place
of the header text. A header that is misdeclared and that the guard cannot recognise (a person
name, an address) is the stated limit: its text is then a column name like any other.

The persisted form is `ScanSetCore`, the one definition of the value-free core. Its write model
refuses unknown fields; `ScanSetCoreRead` is derived from it with unknown fields ignored, so an
older reader accepts a newer record (compatibility contract section 3.1). Nothing in the core
can carry a cell value: it holds counts, rates, type labels, detector ids and column names
(positional when the header is suspect).
`scan_set_to_dict(detail=True)` adds the nested `ColumnProfile` dict per table, which is
value-bearing and for protected scratch only.

Errors name the table (a config key) and the exception class, never the exception text, which
can carry a cell value or a path. Errors that already carry an engine reason are raised as they
are, so their identity reaches the caller.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Final, NamedTuple, cast

import pandas as pd
from pydantic import TypeAdapter
from pydantic import ValidationError as _PydanticValidationError

from decoy_engine import reason_adapter, reasons
from decoy_engine._execution_error import lazy_source_changed, source_column_unrepresentable
from decoy_engine._field_names import repeated_names
from decoy_engine.config import PipelineConfigError, SourceDescriptor
from decoy_engine.config._pre_scan import PreScanConfig
from decoy_engine.contracts.column_shape import ColumnShape, classify_column, source_format_for
from decoy_engine.detection.types import DetectorRun
from decoy_engine.errors import DecoyError, PipelineValidationError
from decoy_engine.fileaccess import (
    FileAccess,
    FileAccessDenied,
    FileAccessReadError,
    FileAccessUnavailable,
    entry_point,
)
from decoy_engine.internal.cell_atoms import CellNotComparableError
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper
from decoy_engine.profiling import _scan_integrity
from decoy_engine.profiling._basis import claim_keys, read_basis
from decoy_engine.profiling._model_pass import (
    REGEX_ONLY,
    ModelHit,
    ModelPass,
    load_pre_scan,
    log_pre_scan,
)
from decoy_engine.profiling._scan_core import (
    _RUN_CORE,
    FieldCore,
    ModelHitCore,
    ModelRefCore,
    RelationshipFactsCore,
    ScanSetCore,
    Strategy,
    TableCore,
    WarningRefCore,
)
from decoy_engine.profiling._scan_integrity import RelationshipFacts
from decoy_engine.profiling._scan_text_checks import (
    SourceText,
    frame_for_models,
    header_looks_like_data,
    number_columns,
    read_source_text,
    restore_whole_numbers,
    text_is_missing,
)
from decoy_engine.profiling.profiler import profile_columns
from decoy_engine.profiling.types import ColumnProfile, FieldStats
from decoy_engine.safe_output import safe_error_type

SCAN_SET_SCHEMA: Final = "scan-set/v1"

# Matches the CLI's long-standing cut-off for "this field is a PII candidate".
PII_CANDIDATE_THRESHOLD: Final = 0.6
_LEADING_ZERO_CHUNK_ROWS: Final = 50_000
_RANDOM_SEED: Final = 42
_FLOAT_EXACT: Final = 2**53  # every integer below it has its own float64
_LOG = logging.getLogger(__name__)
_DESCRIPTOR: TypeAdapter[Any] = TypeAdapter(SourceDescriptor)

# Errors the file-access and CSV layers already keep value-free; wrapping them would hide
# their codes from the caller. Any other registered engine family passes through too
# (`passes_through`), so only an unclassified failure is wrapped.
_PASS_THROUGH = (
    FileAccessDenied,
    FileAccessReadError,
    FileAccessUnavailable,
    PipelineValidationError,
)


class ScanSourceError(DecoyError):
    """A table could not be scanned. Carries the table name and the cause's class only."""

    def __init__(self, table: str, cause_class: str) -> None:
        self.table = table
        self.cause_class = cause_class
        super().__init__(f"scan of table {table!r} failed: {cause_class}")


# ---------------------------------------------------------------------------
# In-memory result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TableScan:
    """What one table's scan found. `row_count` is the table total (an estimate unless
    `row_count_exact`); `profile.row_count` is the rows actually scanned."""

    name: str
    descriptor: dict[str, Any]
    profile: ColumnProfile
    warnings: tuple[reasons.ReasonRef, ...]
    row_count: int
    row_count_exact: bool
    key_candidates: tuple[str, ...]
    null_counts: dict[str, int]
    leading_zero_counts: dict[str, int | None]
    model_hits: Mapping[str, tuple[ModelHit, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class ScanSet:
    tables: tuple[TableScan, ...]
    relationships: tuple[RelationshipFacts, ...]
    scan_schema: str
    engine_version: str
    scanned_at: str
    detectors: tuple[DetectorRun, ...] = REGEX_ONLY


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------


@entry_point
def scan_sources(
    sources: Mapping[str, dict[str, Any]],
    *,
    tables: Sequence[str] | None = None,
    sample_rows: int | None = 10_000,
    strategy: Strategy = "head",
    relationships: Sequence[Mapping[str, Any]] = (),
    relationship_positions: Sequence[int] | None = None,
    integrity: bool = True,
    spill_dir: Path | None = None,
    file_access: FileAccess | None = None,
    pre_scan: PreScanConfig | None = None,
) -> ScanSet:
    """Scan the selected tables of `sources` and return one `ScanSet`.

    `sources` maps table name to a source descriptor dict. Every descriptor is validated,
    selected or not; an invalid one is a `PipelineConfigError` naming the table. `tables`
    selects and orders (default: every source in mapping order). `sample_rows=None` or `strategy="full"` reads
    each table whole. `head` reads a bounded prefix; `random` reads the table and keeps a fixed
    random sample, so it is not bounded in memory.

    `relationships` are declared `RelationshipConfig` dicts. With `integrity` true they get
    key, null and orphan counts (`RelationshipFacts`), read from key columns only and spilled to
    a protected directory under `spill_dir` (default: the system temp directory). The tables
    they name must be in `sources` but need not be selected. Nothing is inferred.
    `relationship_positions` gives each entry's place in the caller's own file, so a refusal
    names that place (default: 1, 2, ... in the order given).

    `pre_scan` adds model detectors to the regex ones (`None`: regex only). They load strictly,
    once, before the first table; an unavailable model raises `ModelUnavailableError` first.
    """
    from decoy_engine.release import __version__

    if strategy not in ("head", "random", "full"):
        raise PipelineConfigError("strategy must be 'head', 'random' or 'full'")
    if sample_rows is not None and (
        isinstance(sample_rows, bool) or not isinstance(sample_rows, int) or sample_rows < 1
    ):
        raise PipelineConfigError("sample_rows must be a positive integer or None")
    descriptors, selected, declared, _ = validate_scan_inputs(
        sources,
        tables,
        relationships if integrity else (),
        positions=relationship_positions if integrity else None,
    )

    models, runs = load_pre_scan(pre_scan, file_access)

    scans = []
    for position, name in enumerate(selected, 1):
        started = time.monotonic()
        scan = _scan_one(
            name, descriptors[name], sample_rows, strategy, file_access, (models, position)
        )
        _LOG.info(
            "scanned table=%s rows=%d seconds=%.2f",
            name,
            scan.profile.row_count,
            time.monotonic() - started,
        )
        scans.append(scan)
    if models is not None:
        log_pre_scan(runs, scans)
    return ScanSet(
        tables=tuple(scans),
        relationships=_integrity_facts(descriptors, declared, spill_dir),
        scan_schema=SCAN_SET_SCHEMA,
        engine_version=__version__,
        scanned_at=datetime.now(timezone.utc).isoformat(),
        detectors=runs,
    )


class ScanInputs(NamedTuple):
    """What `validate_scan_inputs` found: the validated descriptors, the selected names in
    order, the declared relationships and the count of full-pipeline relationships set aside."""

    descriptors: dict[str, dict[str, Any]]
    selected: list[str]
    declared: tuple[_scan_integrity.DeclaredRelationship, ...]
    unchecked: int = 0


def validate_scan_inputs(
    sources: Mapping[str, Mapping[str, Any]],
    tables: Sequence[str] | None,
    relationships: Sequence[Mapping[str, Any]],
    *,
    positions: Sequence[int] | None = None,
    full_pipeline: bool = False,
) -> ScanInputs:
    """The one check of a scan's inputs: every descriptor, the `tables` selection and the
    declared relationships. Reads no data.

    `full_pipeline` is for a config that is a whole pipeline: a relationship with a generate
    end (a table not in `sources`) is counted in `unchecked`, not refused, and positions are
    the entries' own. Otherwise every relationship must name sources; `positions` renumbers."""
    descriptors = {name: _validated(name, raw) for name, raw in sources.items()}
    selected = list(descriptors) if tables is None else list(tables)
    if repeated_names(selected):
        raise PipelineConfigError("tables selects the same table more than once")
    unknown = [t for t in selected if t not in descriptors]
    if unknown:
        raise PipelineConfigError("tables names a table that is not in sources")
    if full_pipeline:
        declared, unchecked = _scan_integrity.declare_pipeline(descriptors, relationships)
        return ScanInputs(descriptors, selected, declared, unchecked)
    return ScanInputs(
        descriptors, selected, _scan_integrity.declare(descriptors, relationships, positions)
    )


def _integrity_facts(
    descriptors: Mapping[str, dict[str, Any]],
    declared: Sequence[_scan_integrity.DeclaredRelationship],
    spill_dir: Path | None,
) -> tuple[RelationshipFacts, ...]:
    if not declared:
        return ()
    cause: str | None = None
    try:
        return _scan_integrity.relationship_facts(descriptors, declared, spill_dir=spill_dir)
    except PipelineConfigError:
        raise
    except Exception as exc:
        if passes_through(exc):
            raise
        cause = safe_error_type(exc).value
    raise ScanSourceError("relationships", cause or "Exception")


def _validated(name: str, raw: Mapping[str, Any]) -> dict[str, Any]:
    failed = False
    try:
        model = _DESCRIPTOR.validate_python(dict(raw))
    except _PydanticValidationError:
        failed = True
    if failed:
        # Raised outside the handler so no validation error, and the input it holds, is chained.
        raise PipelineConfigError(f"source descriptor for table {name!r} is invalid")
    dumped: dict[str, Any] = model.model_dump(mode="json")
    return dumped


def _scan_one(
    name: str,
    descriptor: dict[str, Any],
    sample_rows: int | None,
    strategy: Strategy,
    file_access: FileAccess | None,
    model_pass: tuple[ModelPass | None, int],
) -> TableScan:
    cause: str | None = None
    try:
        return _read_and_profile(name, descriptor, sample_rows, strategy, file_access, model_pass)
    except Exception as exc:
        if passes_through(exc):
            raise
        cause = safe_error_type(exc).value
    raise ScanSourceError(name, cause or "Exception")


def passes_through(exc: BaseException) -> bool:
    """True when `exc` must reach the caller unchanged: the file-access and validation errors, a
    scan error, or any engine error family the reason adapter classifies. Only an unclassified
    failure is stripped to its class name.

    A cell that cannot be read as text is the exception: it is a fact about the data, so the scan
    or check that met it fails with its fixed class name and the other tables and checks still
    run. Its registered code (`runtime/cell_unreadable`) names it wherever it does escape. A cell
    the comparison authority refuses (a record, a cycle) is the same kind of fact (`check_error`)."""
    if isinstance(exc, (UnreadableCellError, CellNotComparableError)):
        return False
    return isinstance(exc, (*_PASS_THROUGH, ScanSourceError, *reason_adapter.loaded_families()))


def _read_and_profile(
    name: str,
    descriptor: dict[str, Any],
    sample_rows: int | None,
    strategy: Strategy,
    file_access: FileAccess | None,
    model_pass: tuple[ModelPass | None, int],
) -> TableScan:
    # Imported here because decoy_engine.profile imports this package.
    from decoy_engine import profile as src
    from decoy_engine.execution._guards import refuse_duplicate_field_names

    reader = src.build_declared_source(name, descriptor)
    whole = strategy == "full" or sample_rows is None
    positions: pd.Index | None = None
    if sample_rows is None or whole or strategy == "random":
        frame, extra_fields = _by_position(reader.to_frame())
        frame = _stored_integers(src, name, reader, frame)
        total, exact = len(frame), True
        # A random read keeps everything when the source fits the cap: no sampling happened.
        reached_end = sample_rows is None or whole or len(frame) <= sample_rows
        if not whole and sample_rows is not None and len(frame) > sample_rows:
            frame = frame.sample(n=sample_rows, random_state=_RANDOM_SEED)
            positions = frame.index
            frame = frame.reset_index(drop=True)
    else:
        # One row past the cap: under the `sample_frame` contract a short read is the end of the
        # source, so a frame of `cap + 1` rows proves the table is larger than the sample.
        count = reader.row_count()
        frame, extra_fields = _by_position(reader.sample_frame(sample_rows + 1))
        frame = _stored_integers(src, name, reader, frame)
        reached_end = len(frame) <= sample_rows
        if reached_end:
            total, exact = len(frame), True
        else:
            frame = frame.iloc[:sample_rows]
            total, exact = max(count.value, sample_rows + 1), count.exact
    refuse_duplicate_field_names(name, [str(c) for c in frame.columns])

    is_csv = descriptor["type"] == "file" and descriptor["format"] == "csv"
    warned: list[reasons.ReasonRef] = []
    text: SourceText | None = None
    count_zeros = is_csv and (whole or strategy == "head")
    if is_csv:
        dialect = src.resolve_csv_dialect(descriptor)
        key = f"sources.{name}.path"
        if dialect.has_header:
            header = src.read_csv_source(
                descriptor["path"], dialect, table=name, dtype=str, nrows=0, field_key=key
            )
            if header_looks_like_data([str(c) for c in header.columns]):
                warned.append(reasons.warning.SCAN_HEADER_SUSPECT.spec.ref)
            del header
        head_rows = None if whole or strategy == "random" else sample_rows
        numbers = number_columns(frame)
        # A random scan counts no leading zeros, so it reads the number columns only. With extra
        # fields it reads them all, because a projected read maps the fields another way.
        columns = None if count_zeros or extra_fields else numbers
        if count_zeros or numbers:
            text = read_source_text(
                _text_frames(src, descriptor, dialect, name, key, head_rows, columns),
                numbers,
                positions,
                count_zeros=count_zeros,
            )
            rows = len(frame) if positions is None else total
            if text.rows != rows or text_is_missing(frame, text.numbers):
                raise lazy_source_changed(name, "the scan read it twice and the rows differ")
            frame = restore_whole_numbers(frame, text.numbers)

    row_cap = None if whole else sample_rows
    profile = profile_columns(
        frame,
        name,
        sample_strategy="full" if whole else strategy,
        sample_row_cap=row_cap,
        file_access=file_access,
        shapes=_column_shapes(src, reader, descriptor, [str(c) for c in frame.columns]),
        text=None if text is None else text.numbers,
    )
    profile = replace(profile, basis=read_basis(profile.sample_strategy, row_cap, reached_end))
    models, position = model_pass
    hits: Mapping[str, tuple[ModelHit, ...]] = {}
    if models is not None:
        shown = frame if text is None else frame_for_models(frame, text.numbers)
        hits = models.run(shown, name, position)
        del shown
    zero_counts = text.leading_zeros if text is not None and count_zeros else None
    del frame, text
    return _table_scan(name, descriptor, profile, tuple(warned), total, exact, zero_counts, hits)


def _by_position(frame: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """`frame` with its rows numbered from 0, and whether they were labelled: pandas makes an index
    of cells when each record has more fields than the header."""
    labelled = not isinstance(frame.index, pd.RangeIndex)
    return (frame.reset_index(drop=True) if labelled else frame), labelled


def _stored_integers(src: Any, name: str, reader: Any, frame: pd.DataFrame) -> pd.DataFrame:
    """`frame` with each column the file stores as integers held as integers. pandas makes one with
    a null a float column, which is exact below 2**53; a larger number is read from the file again."""
    schema = src.source_schema(reader)
    if schema is None or not frame.columns.is_unique:  # a repeated name is refused by the caller
        return frame
    table = None
    stored = frame.copy(deep=False)
    for field_ in schema:
        dtype = exact_int_types_mapper(field_.type)
        if dtype is None or field_.name not in frame or frame[field_.name].dtype.kind != "f":
            continue
        column = frame[field_.name]
        if column.abs().max() >= _FLOAT_EXACT:
            table = reader.sample_table(len(frame)) if table is None else table
            if table.num_rows != len(frame):
                raise lazy_source_changed(name, "the scan read it twice and the rows differ")
            column = arrow_to_series(
                table.column(field_.name),
                on_unrepresentable=source_column_unrepresentable(),
                types_mapper=exact_int_types_mapper,
                name=field_.name,
            )
        stored[field_.name] = column.astype(dtype).array
    return stored


def _column_shapes(
    src: Any, reader: Any, descriptor: dict[str, Any], columns: Sequence[str]
) -> dict[str, ColumnShape]:
    """What the source says each of ``columns`` holds: its descriptor format first, then the
    reader's cheap schema (Parquet and resident only; `source_schema` is None for CSV and fixed
    width, whose format already decides). The classifier is the one type-to-shape mapping."""
    schema = src.source_schema(reader)
    types = {f.name: f.type for f in schema} if schema is not None else {}
    fmt = source_format_for({"t": descriptor}, "t")
    return {c: classify_column(source_format=fmt, arrow_type=types.get(c)) for c in columns}


def _text_frames(
    src: Any,
    descriptor: dict[str, Any],
    dialect: Any,
    name: str,
    key: str,
    head_rows: int | None,
    columns: Sequence[str] | None,
) -> Iterator[pd.DataFrame]:
    """The source again, as text; `columns` limits what is parsed. A head sample is one bounded
    read; anything else is read in chunks so only one is alive at a time."""
    if head_rows is not None:
        yield src.read_csv_source(
            descriptor["path"],
            dialect,
            table=name,
            dtype=str,
            nrows=head_rows,
            field_key=key,
            columns=columns,
        )
        return
    yield from src.read_csv_source(
        descriptor["path"],
        dialect,
        table=name,
        dtype=str,
        chunksize=_LEADING_ZERO_CHUNK_ROWS,
        field_key=key,
        columns=columns,
    )


def _table_scan(
    name: str,
    descriptor: dict[str, Any],
    profile: ColumnProfile,
    warned: tuple[reasons.ReasonRef, ...],
    total: int,
    exact: bool,
    zero_counts: dict[str, int] | None,
    hits: Mapping[str, tuple[ModelHit, ...]],
) -> TableScan:
    return TableScan(
        name=name,
        descriptor=descriptor,
        profile=profile,
        warnings=warned,
        row_count=total,
        row_count_exact=exact,
        key_candidates=claim_keys(profile),
        null_counts={f.name: f.null_count for f in profile.fields},
        leading_zero_counts={
            f.name: None if zero_counts is None else zero_counts.get(f.name) for f in profile.fields
        },
        model_hits=hits,
    )


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------


def _finite(value: float | None) -> float | None:
    """JSON has no NaN or infinity; an undefined rate is None."""
    if value is None or not math.isfinite(value):
        return None
    return float(value)


def _field_core(
    f: FieldStats, name: str, scanned: int, zeros: int | None, hits: Sequence[ModelHit]
) -> FieldCore:
    # Only these attributes of FieldStats are read: top_values, mode, min and max can hold
    # cell text and must not reach the core.
    return FieldCore(
        name=name,
        dtype=f.inferred_type,
        null_count=f.null_count,
        null_rate=_finite(round(f.null_rate, 4)) if scanned > 0 else None,
        distinct_count=f.distinct_count,
        pii_score=_finite(round(f.pii_score, 3)) if scanned > 0 else None,
        pii_candidate=f.pii_score >= PII_CANDIDATE_THRESHOLD,
        detector_hits=[m.detector_id for m in (f.detector_matches or [])],
        leading_zero_count=zeros,
        model_hits=[
            ModelHitCore(**{**asdict(h), "model": ModelRefCore(**asdict(h.model))}) for h in hits
        ],
    )


def _core_names(t: TableScan) -> dict[str, str]:
    """Real field name -> the name the persisted core writes.

    A header the guard flagged as data is producer text that can hold a value, so the core
    names those columns by position. The in-memory scan and the detail keep the real names."""
    names = [f.name for f in t.profile.fields]
    if reasons.warning.SCAN_HEADER_SUSPECT.spec.ref not in t.warnings:
        return {n: n for n in names}
    return {n: f"c{i}" for i, n in enumerate(names)}


def _table_core(t: TableScan) -> TableCore:
    p = t.profile
    core_name = _core_names(t)
    fields = [
        _field_core(
            f,
            core_name[f.name],
            p.row_count,
            t.leading_zero_counts.get(f.name),
            t.model_hits.get(f.name, ()),
        )
        for f in p.fields
    ]
    return TableCore(
        name=t.name,
        descriptor=t.descriptor,
        row_count=t.row_count,
        row_count_exact=t.row_count_exact,
        sample_strategy=cast(Strategy, p.sample_strategy),
        sample_row_cap=p.sample_row_cap,
        fields=fields,
        key_candidates=[core_name[k] for k in t.key_candidates],
        warnings=[WarningRefCore.model_validate(asdict(w)) for w in t.warnings],
        reid_risk_score=_finite(p.reid_risk_score) if p.row_count > 0 else None,
        quasi_identifier_groups=[[core_name[n] for n in g] for g in p.quasi_identifier_groups],
        basis=p.basis,
        scanned_rows=p.row_count,
    )


def scan_set_to_dict(s: ScanSet, *, detail: bool) -> dict[str, Any]:
    """The `scan-set/v1` dict. `detail=False` is `ScanSetCore` and value-free; `detail=True`
    adds `profile.to_dict()` as a per-table `detail` member, which can hold cell values."""
    core = ScanSetCore(
        scan_schema="scan-set/v1",
        engine_version=s.engine_version,
        scanned_at=s.scanned_at,
        tables=[_table_core(t) for t in s.tables],
        relationships=[RelationshipFactsCore.model_validate(r.to_dict()) for r in s.relationships],
        detectors=[_RUN_CORE.validate_python(asdict(r)) for r in s.detectors],
    )
    doc: dict[str, Any] = core.model_dump()
    if detail:
        for table_doc, t in zip(doc["tables"], s.tables, strict=True):
            table_doc["detail"] = t.profile.to_dict()
    return doc
