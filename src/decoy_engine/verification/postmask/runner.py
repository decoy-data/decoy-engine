"""Post-scan integrity runner -- assembles the report (Reframe-A).

Public entry: ``run_post_mask``. Called by the platform's
post_mask_hook AFTER a successful mask job lands its output. Pure
function: takes source + output frames + config dict, returns a
JSON-serializable post-scan-integrity report dict.

Best-effort: each check category runs inside its own try/except so a
broken check doesn't kill the whole pass. A check that raises is
recorded as a single ``error``-severity finding with the exception
type name; the other checks still run + produce their findings.

The catastrophic-failure case (the runner itself can't even start, e.g.
``output_frames`` is the wrong type) raises TypeError. The platform
hook catches that + writes a JobPostScanIntegrityReport with
``pass_failed_with: "TypeError"`` so the FE has something to render.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pandas as pd
import pyarrow as pa

from decoy_engine import fileaccess
from decoy_engine.detection import whole_columns
from decoy_engine.detection.types import DetectorRun
from decoy_engine.internal.cell_identity import IdentityFacts, IdentityFailure
from decoy_engine.internal.cell_text import detector_text, numpy_bytes_as_objects
from decoy_engine.plan.column_access import TableWrites
from decoy_engine.profiling import MEMORY_LIMIT, passes_through
from decoy_engine.verification.postmask import _model_findings
from decoy_engine.verification.postmask._blocked import severity_counts
from decoy_engine.verification.postmask._column_facts import (
    ColumnFacts,
    cell_view,
    column_facts,
    compare_or_failure,
    standalone_writes,
)
from decoy_engine.verification.postmask._contracts import (
    OutputContract,
    compare_column,
    contracted,
    form_checked,
    output_contracts,
)
from decoy_engine.verification.postmask._date_sentinels import (
    DeclaredSentinels,
    annotate_findings,
    declared_sentinels,
)
from decoy_engine.verification.postmask._kept import (
    Column,
    Kept,
    KeptRows,
    Subset,
    batch_subset,
    judge_left_rows,
    must_change_columns,
)
from decoy_engine.verification.postmask._keys import KeyResult, with_memory_marker
from decoy_engine.verification.postmask._lineup import kept_rows, kept_text, with_text
from decoy_engine.verification.postmask._stream_input import (
    CellView,
    TableBatches,
    from_table,
    limit_megabytes,
)
from decoy_engine.verification.postmask.distribution import (
    DistributionInput,
    check_distribution,
    distribution_value_columns,
    warn_only,
)
from decoy_engine.verification.postmask.fk_preservation import fk_findings

# The runner keeps its check names: callers and tests patch them here to fail one check.
from decoy_engine.verification.postmask.policy_validation import (
    policy_findings as check_policy_validation,
)
from decoy_engine.verification.postmask.residual_pii import configured_columns, residual_pii_error
from decoy_engine.verification.postmask.residual_pii import (
    residual_pii_findings as check_residual_pii,
)
from decoy_engine.verification.postmask.types import (
    SCHEMA_VERSION,
    FKPreservationFinding,
    PolicyValidationFinding,
    PostMaskReport,
    ResidualPIIFinding,
)

if TYPE_CHECKING:
    from decoy_engine.profiling.model_pack import DetectorSet


def run_post_mask(
    source_frames: dict[str, pd.DataFrame],
    output_frames: dict[str, pd.DataFrame],
    *,
    config: dict[str, Any],
    detectors: DetectorSet | None = None,
    keys: Sequence[KeyResult] | None = None,
    distribution: DistributionInput | None = None,
    writes: Mapping[str, TableWrites] | None = None,
    _scratch: Path | None = None,
    _kept: Mapping[Column, KeptRows] | None = None,
    _typed_sources: bool = False,
    _removed: Mapping[str, Collection[int]] = MappingProxyType({}),
    _texts: Mapping[str, pa.Table] = MappingProxyType({}),
) -> dict[str, Any]:
    """Run all three post-mask check categories + assemble the report.

    Args:
        source_frames: ``{table_name: pre-mask DataFrame}``. Required
            for policy_validation and for residual_pii's source
            comparison (escalates output==source leaks to 'fail').
        output_frames: ``{table_name: post-mask DataFrame}``. Required
            for all three checks.
        config: the validated pipeline config dict (from
            ``PipelineConfig.model_validate(yaml).model_dump()``).
            Used to look up configured masks + relationships, and the
            ``post_scan`` dismissals and ``ner_findings`` mode.
        detectors: the strictly loaded detector set (``load_detectors``).
            ``None`` (the platform hook) runs the regex detectors only,
            as before. With a set, each model it holds runs over every
            output frame after the regex pass, each in its own
            try/except, and the ``post_scan.detectors`` log lines are
            written.
        keys: the declared keys' facts (`check_keys`) when the caller has counted them; the
            FK findings derive from these. None counts them here from the two frame dicts.
        distribution: what the `post_scan.distribution` check reads; `None` runs no check and the
            report has no `distribution` section.
        writes: the run's writer query (`written_columns_by_table`). None computes it from the
            config, the output field names and the default registry (`standalone_writes`).
        _scratch: internal. A child of the caller's stage arena for the column suite; a public
            caller never names a directory, so its spill is always in a sweepable arena. None
            opens this call's own stage arena, with a child for the column suite and one for
            the key count.
        _kept: internal. The rows each column leaves as they were on purpose (`_kept`). Only a
            caller that knows them passes it; without it every row is judged.

    Returns:
        A post-scan-integrity/v3 report dict. JSON-serializable (every
        field is a primitive or list of dataclass-asdict'd findings).
        Caller persists this to JobPostScanIntegrityReport.report_json.

    Raises:
        TypeError: if the frame dicts are not actually dicts of
            DataFrames or config is not a dict. Programming errors;
            the platform hook converts these into a single error-row
            report so the FE has something to show.

    A column's `output_format` is not read back here: source and output are compared as given.
    """
    if not isinstance(source_frames, dict) or not isinstance(output_frames, dict):
        raise TypeError(
            "run_post_mask: source_frames and output_frames must be dicts "
            f"of pandas DataFrames, got {type(source_frames).__name__} and "
            f"{type(output_frames).__name__}"
        )
    if not isinstance(config, dict):
        raise TypeError(f"run_post_mask: config must be a dict, got {type(config).__name__}")

    with ExitStack() as stack:
        key_scratch: Path | None = None
        scratch = _scratch
        if scratch is None:
            stage = stack.enter_context(fileaccess.stage_scratch(win32_stand_in=True))
            scratch = fileaccess.stage_child(stage, "columns")
            if keys is None:
                key_scratch = fileaccess.stage_child(stage, "keys")
        counted: list[KeyResult] = []
        declared = declared_sentinels(config)
        contracts = output_contracts(config) if _typed_sources else {}
        report = _assemble(
            config,
            # Identity reads the source lined up with the output. The kept-row, key and
            # distribution checks apply the removals themselves.
            lambda: _frame_tables(
                kept_rows(source_frames, _removed, output_frames),
                output_frames,
                declared,
                contracts,
                (_texts, _removed),
            ),
            lambda: fk_findings(
                config, source_frames, output_frames, keys, _scratch=key_scratch, _counted=counted
            ),
            scratch=scratch,
            memory_limit=MEMORY_LIMIT,
            tables_checked=tuple(str(name) for name in output_frames),
            models=(output_frames, detectors) if detectors is not None else None,
            distribution=distribution,
            writes=writes,
            kept=_kept or {},
            subset=_frame_subset(source_frames, output_frames, declared, contracts),
        )
        return with_memory_marker(report, counted if keys is None else keys)


def run_post_mask_tables(
    source_tables: Mapping[str, TableBatches],
    output_tables: Mapping[str, TableBatches],
    *,
    config: Mapping[str, Any],
    keys: Sequence[KeyResult],
    scratch: Path,
    memory_limit: str,
    distribution: DistributionInput | None = None,
    writes: Mapping[str, TableWrites] | None = None,
    _kept: Mapping[Column, KeptRows] | None = None,
    _typed_sources: bool = False,
) -> dict[str, Any]:
    """`run_post_mask` over tables the run holds as batches. The caller counted the declared keys
    (`check_keys`) and owns `scratch`; the column suite reads the tables in bounded batches. Regex
    detectors only: a model ask keeps its run resident (`post_scan_resident_reason`).

    A column's `output_format` is not read back here: source and output are compared as given.
    """
    if limit_megabytes(memory_limit) > limit_megabytes(MEMORY_LIMIT):
        raise ValueError("run_post_mask_tables: memory_limit is above the post-scan cap")
    outputs = contracted(output_tables, config) if _typed_sources else dict(output_tables)
    report = _assemble(
        dict(config),
        lambda: (dict(source_tables), outputs, {}),
        lambda: fk_findings(config, {}, {}, keys),
        scratch=scratch,
        memory_limit=memory_limit,
        tables_checked=tuple(str(name) for name in output_tables),
        distribution=distribution,
        writes=writes,
        kept=_kept or {},
        subset=batch_subset(source_tables, outputs),
    )
    return with_memory_marker(report, keys)


def _frame_subset(
    sources: Mapping[str, pd.DataFrame],
    outputs: Mapping[str, pd.DataFrame],
    declared: Mapping[tuple[str, str], DeclaredSentinels],
    contracts: Mapping[str, Mapping[str, OutputContract]],
) -> Subset:
    """The subset of resident frames, built as the whole frames are, so a column's cells are
    compared the same way."""

    def subset(
        table: str, column: str, source_rows: Any, output_rows: Any
    ) -> tuple[TableBatches | None, TableBatches]:
        out = {table: _first_columns(outputs[table])[column][output_rows].to_frame(column)}
        src: dict[str, pd.DataFrame] = {}
        cells = _first_columns(sources[table]) if table in sources else {}
        if source_rows is not None and column in cells:
            src[table] = cells[column][source_rows].to_frame(column)
        source_side, output_side, failed = _frame_tables(src, out, declared, contracts)
        if failed:
            raise ValueError("post-scan rows could not be split")
        answers = whole_columns(_first_columns(outputs[table])[column].to_frame(column))
        return source_side.get(table), replace(output_side[table], whole_columns=answers)

    return subset


def _native(series: pd.Series) -> pa.Array | None:
    try:
        return pa.array(numpy_bytes_as_objects(series), from_pandas=True)
    # Only Arrow refusing the column selects the detector text; any other error fails the table.
    except (pa.ArrowException, TypeError, ValueError, OverflowError) as exc:
        if passes_through(exc):
            raise
        return None


def _column_names(frame: pd.DataFrame) -> list[str]:
    return [str(c) for c in frame.columns]


def _first_columns(frame: pd.DataFrame) -> dict[str, pd.Series]:
    """Each column name's first column, in frame order: a repeated name is matched by its first."""
    columns: dict[str, pd.Series] = {}
    for n, name in enumerate(_column_names(frame)):
        if name not in columns:
            columns[name] = frame.iloc[:, n]
    return columns


def _frame_table(
    name: str, columns: Mapping[str, pd.Series], views: dict[str, CellView]
) -> TableBatches:
    """The first columns of a frame as Arrow, for the detectors and value tallies only: identity
    and distinct counts were read from the cells before this (`CellView`). A column Arrow will
    not take (mixed int and str, a set) is carried as the text the detectors read. A refused
    column is a null placeholder of its length, so no conversion or detector sees its cells."""
    arrays = []
    for column, series in columns.items():
        if views[column].refused:
            arrays.append(pa.nulls(len(series)))
            continue
        # A cell the detectors cannot read (`UnreadableCellError`) fails the table, as before.
        array = _native(series)
        arrays.append(pa.array(detector_text(series), pa.string()) if array is None else array)
    table = from_table(name, pa.Table.from_arrays(arrays, list(columns)))
    return replace(table, cell_views=views)


def _frame_identity(
    src: pd.Series,
    out: pd.Series,
    src_view: CellView,
    out_view: CellView,
    declared: DeclaredSentinels | None,
    contract: OutputContract | None,
    text: pa.Array | None = None,
) -> IdentityFacts | IdentityFailure:
    refused = src_view.refused or out_view.refused
    if refused:
        return IdentityFailure(refused)
    facts = compare_column(contract, compare_or_failure, src, out, declared)
    return facts if contract or declared else with_text(facts, text, out)


def _frame_tables(
    source_frames: dict[str, pd.DataFrame],
    output_frames: dict[str, pd.DataFrame],
    declared: Mapping[tuple[str, str], DeclaredSentinels] | None = None,
    contracts: Mapping[str, Mapping[str, OutputContract]] | None = None,
    text: tuple[Mapping[str, pa.Table], Mapping[str, Collection[int]]] = ({}, {}),
) -> tuple[dict[str, TableBatches], dict[str, TableBatches], dict[str, str]]:
    """Both sides as tables. Each column's identity and distinct counts are read from the frame
    cells first, so no Arrow conversion decides them. A name whose frame cannot be converted at
    all is left out of both and recorded with the error's class name."""
    src: dict[str, TableBatches] = {}
    out: dict[str, TableBatches] = {}
    failed: dict[str, str] = {}
    for name, out_frame in output_frames.items():
        try:
            src_frame = source_frames.get(name)
            identity: dict[str, IdentityFacts | IdentityFailure] | None = None
            if src_frame is not None:
                src_cols = _first_columns(src_frame)
                src_views = {c: cell_view(series) for c, series in src_cols.items()}
                src[name] = _frame_table(name, src_cols, src_views)
            out_cols = _first_columns(out_frame)
            out_views = {c: cell_view(series) for c, series in out_cols.items()}
            out_table = _frame_table(name, out_cols, out_views)
            if src_frame is not None and len(src_frame) == len(out_frame):
                identity = {
                    c: _frame_identity(
                        src_cols[c],
                        series,
                        src_views[c],
                        out_views[c],
                        (declared or {}).get((name, c)),
                        (contracts or {}).get(name, {}).get(c),
                        kept_text(*text, name, c, len(series)),
                    )
                    for c, series in out_cols.items()
                    if c in src_cols
                }
            out[name] = replace(
                out_table, identity=identity, contracts=(contracts or {}).get(name, {})
            )
        except Exception as exc:
            if passes_through(exc):
                raise
            src.pop(name, None)
            failed[name] = type(exc).__name__
    return src, out, failed


def _assemble(
    config: Mapping[str, Any],
    get_tables: Callable[
        [], tuple[dict[str, TableBatches], dict[str, TableBatches], dict[str, str]]
    ],
    get_fk: Callable[[], list[FKPreservationFinding]],
    *,
    scratch: Path,
    memory_limit: str,
    tables_checked: tuple[str, ...],
    models: tuple[Mapping[str, pd.DataFrame], DetectorSet] | None = None,
    distribution: DistributionInput | None = None,
    writes: Mapping[str, TableWrites] | None = None,
    kept: Mapping[Column, KeptRows],
    subset: Subset,
) -> dict[str, Any]:
    residual_pii: list[ResidualPIIFinding] = []
    fk_preservation: list[FKPreservationFinding] = []
    policy_validation: list[PolicyValidationFinding] = []
    pass_failed_with: str | None = None

    # Each check runs in its own try/except so one bad check doesn't
    # kill the pass. Failures are recorded as error-severity findings.
    # H3 fix (2026-06-01): the exception message previously
    # included `{exc}` which surfaced raw exception text into the
    # report payload + the FE Post-scan integrity view. An OSError on a missing path
    # could leak `/home/user/.ssh/...`; a KeyError could expose a
    # column name an operator didn't expect to see in a UI-rendered
    # report. The typed name (`{type(exc).__name__}`) is sufficient
    # for the operator to find the underlying error in the job log,
    # where the full exception text already lives at the catch site.
    # A coded engine error (a file-access or lazy-source refusal) is not a check failure: it
    # propagates unchanged through `passes_through`, the rule pre-scan applies too.
    # One facts pass feeds both column checks. A table or column that fails is isolated: its
    # error is recorded by class name and the other tables and columns are still checked.
    source_tables, output_tables, failed = get_tables()
    facts, suite_failed, left = _suite_facts(
        source_tables,
        output_tables,
        config,
        kept=kept,
        subset=subset,
        scratch=scratch,
        memory_limit=memory_limit,
        distribution=distribution,
    )
    failed = {**failed, **suite_failed}

    try:
        if writes is None:
            writes = standalone_writes(
                config, {n: t.schema.names for n, t in output_tables.items()}
            )
        residual_pii = annotate_findings(
            check_residual_pii(facts, config, failed, writes=writes, left=left), facts
        )
    except Exception as exc:
        if passes_through(exc):
            raise
        residual_pii = [residual_pii_error("", type(exc).__name__)]

    # Model passes sit outside the wrapper above: it would replace every regex finding with one
    # error row, and hide that the error came from a model.
    residual_pii = _model_findings.model_rows(residual_pii, config, models, kept)

    try:
        fk_preservation = get_fk()
    except Exception as exc:
        if passes_through(exc):
            raise
        fk_preservation = [
            FKPreservationFinding(
                parent_table="",
                parent_column="",
                child_table="",
                child_column="",
                severity="error",
                orphan_count=0,
                total_child_rows=0,
                orphan_rate=0.0,
                message=f"fk_preservation check raised {type(exc).__name__} (see job log for details)",
            )
        ]

    try:
        policy_validation = check_policy_validation(
            config, source_tables, output_tables, facts, failed, left=left
        )
    except Exception as exc:
        if passes_through(exc):
            raise
        policy_validation = [
            PolicyValidationFinding(
                table="",
                column="",
                strategy="",
                severity="error",
                message=f"policy_validation check raised {type(exc).__name__} (see job log for details)",
            )
        ]

    # Rows are `warning` at most while the check is warn-only; a table it cannot read is a row too.
    distribution_rows = (
        warn_only(
            check_distribution(
                distribution,
                output_tables,
                facts,
                failed,
                scratch=scratch,
                memory_limit=memory_limit,
            )
        )
        if distribution is not None
        else None
    )

    # Tally severity counters for the FE summary line.
    pass_count, warning_count, fail_count, error_count = severity_counts(
        getattr(finding, "severity", "info")
        for finding in (
            *residual_pii,
            *fk_preservation,
            *policy_validation,
            *(distribution_rows or ()),
        )
    )

    # M23 fix (2026-06-01): stamp generated_at at report
    # construction so the JobPostScanIntegrityReport row column + the engine
    # payload agree. Module-level import would force a stdlib pull at
    # every engine import; local for now.
    from datetime import datetime, timezone

    report = PostMaskReport(
        schema_version=SCHEMA_VERSION,
        residual_pii=tuple(residual_pii),
        fk_preservation=tuple(fk_preservation),
        policy_validation=tuple(policy_validation),
        pass_count=pass_count,
        warning_count=warning_count,
        fail_count=fail_count,
        error_count=error_count,
        pass_failed_with=pass_failed_with,
        generated_at=datetime.now(timezone.utc).isoformat(),
        detectors=models[1].runs() if models is not None else (DetectorRun("regex", None),),
        tables_checked=tables_checked,
        distribution=distribution_rows,
    )
    return _report_to_dict(report)


def _suite_facts(
    source_tables: Mapping[str, TableBatches],
    output_tables: Mapping[str, TableBatches],
    config: Mapping[str, Any],
    *,
    kept: Mapping[Column, KeptRows],
    subset: Subset,
    scratch: Path,
    memory_limit: str,
    distribution: DistributionInput | None = None,
) -> tuple[dict[str, dict[str, ColumnFacts]], dict[str, str], dict[Column, Kept]]:
    """Facts for every output column, per output table, against its source when it has one, and
    the class name of the error for each table whose facts could not be computed. Output null
    counts and moments are tallied only for the columns a distribution check reads. A column
    with rows left on purpose is then judged over its other rows (`_kept`), and returned."""
    declared = declared_sentinels(config)
    facts: dict[str, dict[str, ColumnFacts]] = {}
    failed: dict[str, str] = {}
    for name, table in output_tables.items():
        try:
            facts[name] = column_facts(
                source_tables.get(name),
                table,
                table.schema.names,
                scratch=scratch,
                memory_limit=memory_limit,
                value_columns=distribution_value_columns(distribution, name),
                identity=table.identity,
                sentinels={c: d for (t, c), d in declared.items() if t == name},
            )
        except Exception as exc:
            if passes_through(exc):
                raise
            failed[name] = type(exc).__name__
    facts, left = judge_left_rows(
        form_checked(facts, output_tables),
        kept,
        subset,
        strict=must_change_columns(configured_columns(config)),
        scratch=scratch,
        memory_limit=memory_limit,
    )
    return facts, failed, left


def _report_to_dict(report: PostMaskReport) -> dict[str, Any]:
    """Convert the dataclass tree to a JSON-serializable dict.

    asdict() walks frozen dataclasses cleanly. We assemble the top
    level by hand so the field ordering matches the schema and so
    the platform persistence layer can rely on stable key names.
    """
    out: dict[str, Any] = {
        "schema_version": report.schema_version,
        "generated_at": report.generated_at,
        "residual_pii": [asdict(f) for f in report.residual_pii],
        "fk_preservation": [asdict(f) for f in report.fk_preservation],
        "policy_validation": [asdict(f) for f in report.policy_validation],
        "pass_count": report.pass_count,
        "warning_count": report.warning_count,
        "fail_count": report.fail_count,
        "error_count": report.error_count,
        "pass_failed_with": report.pass_failed_with,
        "detectors": [asdict(run) for run in report.detectors],
        "tables_checked": list(report.tables_checked),
        "config_sha256": report.config_sha256,
    }
    if report.distribution is not None:
        out["distribution"] = [f.as_dict() for f in report.distribution]
    return out
