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

from collections.abc import Callable, Mapping, Sequence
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
    cell_view,
    compare_or_failure,
    standalone_writes,
)
from decoy_engine.verification.postmask._contracts import (
    OutputContract,
    compare_column,
    contracted,
    output_contracts,
)
from decoy_engine.verification.postmask._date_sentinels import (
    DeclaredSentinels,
    annotate_findings,
    declared_sentinels,
)
from decoy_engine.verification.postmask._kept import (
    Column,
    KeptRows,
    Subset,
    batch_subset,
)
from decoy_engine.verification.postmask._keys import KeyResult, with_memory_marker
from decoy_engine.verification.postmask._lineup import (
    TypedRun,
    as_written,
    batch_baseline,
    blocked,
)
from decoy_engine.verification.postmask._stream_input import (
    CellView,
    TableBatches,
    from_table,
    limit_megabytes,
)
from decoy_engine.verification.postmask._table_facts import (
    NOT_JUDGED,
    TableResult,
    distribution_rows,
    suite_facts,
    table_facts,
    without_rows_to_read,
)
from decoy_engine.verification.postmask.distribution import (
    DistributionInput,
    warn_only,
)
from decoy_engine.verification.postmask.fk_preservation import fk_findings

# The runner keeps its check names: callers and tests patch them here to fail one check.
from decoy_engine.verification.postmask.policy_validation import (
    policy_findings as check_policy_validation,
)
from decoy_engine.verification.postmask.residual_pii import residual_pii_error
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
    _typed: TypedRun | None = None,
    _judged: Mapping[str, TableResult] = MappingProxyType({}),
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
        A post-scan-integrity/v3 report dict, JSON-serializable, for the caller to persist.
    Raises:
        TypeError: the frame dicts are not dicts of DataFrames or config is not a dict. The
            platform hook turns these into a single error-row report.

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
        contracts = output_contracts(config) if _typed else {}
        # Keys and distribution read the sources as given, before the removals.
        compared, lined, problem = as_written(source_frames, output_frames, _typed, declared)
        report = _assemble(
            config,
            lambda: _frame_tables(dict(lined), output_frames, declared, contracts),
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
            subset=_frame_subset(compared, output_frames, declared, contracts),
            judged=_judged,
        )
        problem = problem or next((r.problem for r in _judged.values() if r.problem), None)
        return with_memory_marker(blocked(report, problem), counted if keys is None else keys)


def judge_frames(
    name: str,
    source: pd.DataFrame,
    output: pd.DataFrame,
    config: Mapping[str, Any],
    *,
    scratch: Path,
    kept: Mapping[Column, KeptRows],
    typed: TypedRun,
    distribution: DistributionInput | None = None,
    models: bool = False,
) -> TableResult:
    """One typed table judged while its source is alive, as `run_post_mask` would judge it."""
    declared = declared_sentinels(config)
    contracts = output_contracts(config)
    outputs = {name: output}
    compared, lined, problem = as_written({name: source}, outputs, typed, declared)
    sources, published, failed = _frame_tables(dict(lined), outputs, declared, contracts)
    table = published.get(name)
    if table is None:
        return TableResult.failure(failed.get(name) or problem or NOT_JUDGED)
    result = table_facts(
        name,
        sources.get(name),
        table,
        config,
        kept=kept,
        subset=_frame_subset(compared, outputs, declared, contracts),
        scratch=scratch,
        memory_limit=MEMORY_LIMIT,
        distribution=distribution,
    )
    found = {} if result.facts is None else {name: result.facts}
    rows = distribution_rows(
        distribution,
        published,
        found,
        {name: result.failed} if result.failed else {},
        {},
        scratch=scratch,
        memory_limit=MEMORY_LIMIT,
    )
    if result.facts is None or result.failed is not None:
        return TableResult.failure(result.failed or NOT_JUDGED)
    return TableResult.complete(
        result.facts,
        output=without_rows_to_read(table) or table,
        source=without_rows_to_read(sources.get(name)),
        left=result.left,
        distribution=rows or (),
        masks=_output_masks(kept) if models else {},
        problem=problem,
    )


def _output_masks(kept: Mapping[Column, KeptRows]) -> dict[Column, KeptRows]:
    """The rows each column leaves, as masks over the output alone, made while the source is
    alive. A column whose masks cannot be made is judged in full by the model pass."""
    made: dict[Column, KeptRows] = {}
    for column, rows in kept.items():
        if rows.masks is None:
            continue
        try:
            made[column] = KeptRows.of(*rows.masks())
        except Exception as exc:
            if passes_through(exc):
                raise
    return made


def run_post_mask_judged(
    config: Mapping[str, Any],
    judged: Mapping[str, TableResult],
    *,
    keys: Sequence[KeyResult],
    scratch: Path,
    distribution: DistributionInput | None = None,
    detectors: DetectorSet | None = None,
    writes: Mapping[str, TableWrites] | None = None,
    frames: Mapping[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    """The report of tables the route judged one by one while their sources were alive: no
    source is read here. `distribution` is a plan for no table, which only says the run asked for
    the check. `frames` are the outputs, read by the model passes only."""
    report = _assemble(
        dict(config),
        lambda: ({}, {}, {}),
        lambda: fk_findings(config, {}, {}, keys),
        scratch=scratch,
        memory_limit=MEMORY_LIMIT,
        tables_checked=tuple(judged),
        models=(dict(frames or {}), detectors) if detectors is not None else None,
        distribution=distribution,
        writes=writes,
        kept={},
        subset=batch_subset({}, {}),
        judged=judged,
    )
    problem = next((r.problem for r in judged.values() if r.problem), None)
    return with_memory_marker(blocked(report, problem), keys)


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
    _typed: TypedRun | None = None,
) -> dict[str, Any]:
    """`run_post_mask` over tables the run holds as batches. The caller counted the declared keys
    (`check_keys`) and owns `scratch`; the column suite reads the tables in bounded batches. Regex
    detectors only: a model ask keeps its run resident (`post_scan_resident_reason`).

    A column's `output_format` is not read back here: source and output are compared as given.
    """
    if limit_megabytes(memory_limit) > limit_megabytes(MEMORY_LIMIT):
        raise ValueError("run_post_mask_tables: memory_limit is above the post-scan cap")
    sources, outputs = dict(source_tables), dict(output_tables)
    lined, problem = sources, None
    if _typed:
        outputs = contracted(output_tables, config)
        lined, outputs, problem = batch_baseline(sources, outputs, _typed.removed, _typed.spelled)
    report = _assemble(
        dict(config),
        lambda: (lined, outputs, {}),
        lambda: fk_findings(config, {}, {}, keys),
        scratch=scratch,
        memory_limit=memory_limit,
        tables_checked=tuple(str(name) for name in output_tables),
        distribution=distribution,
        writes=writes,
        kept=_kept or {},
        subset=batch_subset(sources, outputs),
    )
    return with_memory_marker(blocked(report, problem), keys)


def _frame_subset(
    sources: Mapping[str, pd.DataFrame],
    outputs: Mapping[str, pd.DataFrame],
    declared: Mapping[tuple[str, str], DeclaredSentinels],
    contracts: Mapping[str, Mapping[str, OutputContract]],
) -> Subset:
    """The subset of resident frames, built and compared as the whole frames are."""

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
) -> IdentityFacts | IdentityFailure:
    refused = src_view.refused or out_view.refused
    if refused:
        return IdentityFailure(refused)
    return compare_column(contract, compare_or_failure, src, out, declared)


def _frame_tables(
    source_frames: dict[str, pd.DataFrame],
    output_frames: dict[str, pd.DataFrame],
    declared: Mapping[tuple[str, str], DeclaredSentinels] | None = None,
    contracts: Mapping[str, Mapping[str, OutputContract]] | None = None,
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
    judged: Mapping[str, TableResult] = MappingProxyType({}),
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
    source_tables |= {n: r.source for n, r in judged.items() if r.source is not None}
    output_tables |= {n: r.output for n, r in judged.items() if r.output is not None}
    kept = {**kept, **{column: rows for r in judged.values() for column, rows in r.masks.items()}}
    facts, suite_failed, left = suite_facts(
        source_tables,
        output_tables,
        config,
        judged=judged,
        kept=kept,
        subset=subset,
        scratch=scratch,
        memory_limit=memory_limit,
        distribution=distribution,
    )
    failed = {**failed, **suite_failed}
    # A table judged earlier that ended as a failure has no output to walk below; it still counts.
    failed |= {n: r.failed for n, r in judged.items() if r.failed is not None}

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
    rows = distribution_rows(
        distribution,
        output_tables,
        facts,
        failed,
        judged,
        scratch=scratch,
        memory_limit=memory_limit,
    )
    rows = None if rows is None else warn_only(rows)

    # Tally severity counters for the FE summary line.
    pass_count, warning_count, fail_count, error_count = severity_counts(
        getattr(finding, "severity", "info")
        for finding in (
            *residual_pii,
            *fk_preservation,
            *policy_validation,
            *(rows or ()),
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
        distribution=rows,
    )
    return _report_to_dict(report)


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
