"""Residual PII check (Reframe-A).

Re-runs the existing detectors over the MASKED OUTPUT to find columns that still match a PII
pattern. Distinguishes three cases:

1. Detector hit on a column that was NOT configured to be masked. The operator likely forgot a
   column. Severity: warning.
2. Detector hit on a column that WAS configured to be masked to a strategy that legitimately
   produces detectable values (faker name on a person_name column produces person_name detector
   hits; this is the expected outcome). Severity: info.
3. Detector hit on a column that WAS configured to be masked to a strategy that should DESTROY the
   pattern (hash, redact, bucketize), but the pattern survived. Indicates the mask did not fire or
   failed silently. Severity: fail.

Strategies that ARE expected to produce detector hits (i.e. legitimate realistic-fake): faker,
formula, categorical (when categories are realistic-looking), reference (when parent values are
realistic), date_shift.

Strategies that DESTROY the detector pattern: hash, redact, bucketize, truncate (when truncation
depth is small enough that the pattern can no longer match).

``passthrough`` keeps the value, so a hit is a warning until a ``post_scan.dismissed`` entry
confirms that the column is meant to stay unmasked. FPE is a special case -- it preserves
character class distribution but scrambles values, so it might or might not produce detector hits
depending on the source's natural format.

Source comparison (audit C1 fix, 2026-06-12): when ``source_frames`` is supplied, every detector-
flagged column is additionally compared POSITIONALLY against its source column and the base
severity can be escalated (never lowered). The signal is ``source_identity_rate`` -- the fraction
of aligned non-null rows where output == source. Value-set membership is deliberately NOT a signal:
shuffle re-emits 100% of source values by design, categorical(from_profile) resamples the source
category set, and reference draws from the parent domain, so membership false-positives on exactly
the strategies that are working correctly. The substitution-vs-value-reuse split mirrors
``validation/post/_checks/_leakage.py`` (``_VALUE_REUSE_STRATEGIES``): substitution strategies
escalate on majority positional identity; value-reuse strategies escalate only on FULL positional
identity (the mask provably did not move anything); constant-source columns (nunique <= 1) never
escalate because identity is meaningless there.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine.detection import NAME_HINT_GATED_DETECTORS
from decoy_engine.detection.detectors import run_all_detectors
from decoy_engine.internal.cell_identity import IdentityFailure
from decoy_engine.plan.column_access import TableWrites, may_write
from decoy_engine.profiling import passes_through
from decoy_engine.verification.postmask._base_grade import (
    NO_OP_BY_DESIGN,
    UNCONFIGURED_CLAUSE,
    base_grade,
)
from decoy_engine.verification.postmask._column_facts import (
    ColumnFacts,
    DetectorRate,
    cell_view,
    compare_or_failure,
    standalone_writes,
)
from decoy_engine.verification.postmask._contracts import (
    OutputContract,
    compare_column,
    form_error,
    output_contracts,
)
from decoy_engine.verification.postmask._date_sentinels import (
    DeclaredSentinels,
    declared_sentinels,
)
from decoy_engine.verification.postmask._kept import Kept, left_findings, with_parent_note
from decoy_engine.verification.postmask._typed_sources import Refused, typed_frames
from decoy_engine.verification.postmask.types import ResidualPIIFinding, Severity

# The destroying strategies that replace a whole cell. Not text_redact: it replaces matched spans,
# and the name-hint-only detectors are not in its span set, so a cell can still hold a name.
_WHOLE_CELL_DESTROYS: frozenset[str] = frozenset({"hash", "redact", "bucketize"})

_NOT_INSPECTABLE = reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE
_DISTINCT_LIMIT = reasons.quality.HIGH_CARDINALITY_DISTINCT_LIMIT_EXCEEDED

# Strategies that REPLACE values per-cell: positional identity with the source at scale means the
# mask did not fire. Mirrors the substitution side of validation/post/_checks/_leakage.py.
_SUBSTITUTION_STRATEGIES: frozenset[str] = frozenset({"faker", "date_shift", "fpe"})

# Escalation thresholds for substitution strategies and unconfigured columns. Faker/FPE
# positional self-maps are near-impossible at scale, so >=50% identity means the mask mostly
# did not fire; 5-50% is a non-blocking warning. The min-rows floor keeps tiny frames from
# failing on coincidence.
_LEAK_FAIL_RATE = 0.5
_LEAK_WARN_RATE = 0.05
_LEAK_FAIL_MIN_ROWS = 3

_SEVERITY_ORDER: dict[str, int] = {"info": 0, "warning": 1, "fail": 2, "error": 3}


def check_residual_pii(
    output_frames: dict[str, pd.DataFrame],
    config: dict[str, Any],
    *,
    source_frames: dict[str, pd.DataFrame] | None = None,
    source_is_raw: bool = True,
) -> list[ResidualPIIFinding]:
    """Scan masked output for surviving PII patterns.

    `config` is the validated pipeline config dict. With `source_frames`, each detector-flagged
    column is compared positionally with its source and the severity escalates on identity (see
    the module docstring); without it a leak on a PII-like producer is invisible. Severity comes
    from the configured strategy, then the source comparison. The writer query is the one a run
    with this config compiles (`standalone_writes`).
    """
    schemas = {name: [str(c) for c in df.columns] for name, df in output_frames.items()}
    try:
        writes = standalone_writes(config, schemas)
    except Exception as exc:
        if passes_through(exc):
            raise
        # A relationship that does not build (key lengths that differ) fails the check as the
        # runner's does, by class name only.
        return [residual_pii_error("", type(exc).__name__)]
    # A table whose facts fail is reported by class name and the others are still checked, as
    # the batch check does.
    facts: dict[str, dict[str, ColumnFacts]] = {}
    failed: dict[str, str] = {}
    contracts = output_contracts(config)
    declared = declared_sentinels(config)
    refused: Refused = {}
    if source_is_raw and source_frames is not None:
        source_frames, refused = typed_frames(source_frames, config)
    for table_name, df in output_frames.items():
        try:
            facts[table_name] = {
                c: _frame_column_facts(
                    table_name,
                    df,
                    c,
                    source_frames,
                    contracts,
                    declared,
                    refused.get((table_name, c)),
                )
                for c in dict.fromkeys(str(c) for c in df.columns)
            }
        except Exception as exc:
            if passes_through(exc):
                raise
            failed[table_name] = type(exc).__name__
    return residual_pii_findings(facts, config, failed, writes=writes)


def _frame_column_facts(
    table_name: str,
    df: pd.DataFrame,
    col_name: str,
    source_frames: dict[str, pd.DataFrame] | None,
    contracts: Mapping[str, Mapping[str, OutputContract]] = MappingProxyType({}),
    declared: Mapping[tuple[str, str], DeclaredSentinels] = MappingProxyType({}),
    refused_source: str | None = None,
) -> ColumnFacts:
    """The facts one column of a resident frame yields, so the frame check and the batch check
    share `residual_pii_findings` as the only place a finding is built. Read by first position;
    a column the authority refuses reaches no detector."""
    series = df.iloc[:, [str(c) for c in df.columns].index(col_name)]
    comparable = identical = distinct = 0
    out_view = cell_view(series)
    identity_error = (
        refused_source or out_view.refused or form_error(contracts, table_name, col_name, series)
    )
    distinct_error: str | None = None
    excluded: int | None = None
    pair = _aligned_source(source_frames, table_name, col_name, series)
    if pair is not None and refused_source is None:
        src_view = cell_view(pair[0])
        refused = src_view.refused or out_view.refused
        # Each failure is the column's own and is recorded by class name only, as the batch
        # check does: the message of a comparison error can carry a cell value.
        facts = (
            IdentityFailure(refused)
            if refused
            else compare_column(
                contracts.get(table_name, {}).get(col_name),
                compare_or_failure,
                *pair,
                declared.get((table_name, col_name)),
            )
        )
        if isinstance(facts, IdentityFailure):
            identity_error = facts.error
        else:
            comparable, identical = facts.comparable, facts.identical
            excluded = facts.excluded
        if comparable:
            # A failed count leaves the identity counts standing, as on the batch path.
            distinct, distinct_error = src_view.distinct, src_view.distinct_error
    detectors = () if out_view.refused else run_all_detectors(series, col_name)
    return ColumnFacts(
        table=table_name,
        column=col_name,
        source_rows=0,
        output_rows=len(series),
        comparable_rows=comparable,
        identical_rows=identical,
        bytes_identical=False,
        source_distinct=distinct,
        output_distinct=0,
        detectors=tuple(DetectorRate(m.detector_id, m.match_rate, m.confidence) for m in detectors),
        identity_error=identity_error,
        distinct_error=distinct_error,
        source_distinct_failed=distinct_error is not None,
        declared_sentinel_rows=excluded,
    )


def configured_columns(
    config: Mapping[str, Any],
) -> dict[tuple[str, str], Mapping[str, Any]]:
    """The column entry per (table, column) that names a strategy; the model passes read it too.

    Per-table strategy = column-level "strategy" key in tables[].columns[].
    """
    entries: dict[tuple[str, str], Mapping[str, Any]] = {}
    for table_cfg in config.get("tables") or []:
        table_name = table_cfg.get("name")
        if not isinstance(table_name, str):
            continue
        for col_cfg in table_cfg.get("columns") or []:
            col_name = col_cfg.get("name")
            if isinstance(col_name, str) and isinstance(col_cfg.get("strategy"), str):
                entries[(table_name, col_name)] = col_cfg
    return entries


def is_source_identity_finding(finding: ResidualPIIFinding) -> bool:
    """A regex finding raised from positional output==source evidence; a dismissal never lowers it."""
    rate = finding.source_identity_rate
    if finding.source != "regex" or rate is None:
        return False
    gated = _is_gated_whole_cell(finding.configured_strategy, finding.detector_id)
    return _identity_evidence(rate, gated=gated)


def dismissible(finding: ResidualPIIFinding) -> bool:
    """True when a `post_scan.dismissed` entry may lower this finding.

    The one rule the scanner applies to a warning and the post-scan review checks before it writes
    a dismissal: a warning, and not one raised from source-identity evidence.
    """
    return finding.severity == "warning" and not is_source_identity_finding(finding)


def _aligned_source(
    source_frames: dict[str, pd.DataFrame] | None,
    table_name: str,
    col_name: str,
    out_col: pd.Series,
) -> tuple[pd.Series, pd.Series] | None:
    """The source column and `out_col` on one positional index (QA-4 F6), or None when there is
    no source column or the row counts differ (policy_validation's M13 concern, not a leak)."""
    if source_frames is None:
        return None
    src_df = source_frames.get(table_name)
    names = [] if src_df is None else [str(c) for c in src_df.columns]
    if src_df is None or col_name not in names:
        return None
    src_col = src_df.iloc[:, names.index(col_name)]
    if len(src_col) != len(out_col):
        return None
    return src_col.reset_index(drop=True), out_col.reset_index(drop=True)


def _escalate(
    *,
    configured: str | None,
    identity_rate: float,
    identical_count: int,
    src_distinct: int,
    detector_confidence: str,
    detector_id: str,
    table_present: bool = True,
) -> tuple[Severity, str] | None:
    """Severity override from source-identity evidence, or None.

    Decision table (module docstring): substitution strategies fail at
    majority identity and warn at the 5% floor; value-reuse strategies
    and everything else fail only at FULL identity; unconfigured
    columns fail at majority identity but only on a high-confidence
    detector hit (loose detectors like mrn/license_num must not fail
    verbatim-preserved ID columns on a medium-confidence guess).
    Constant-source columns never escalate.
    """
    if ColumnFacts.constant(src_distinct):
        return None

    full_identity = identity_rate == 1.0

    if configured is None:
        if (
            identity_rate >= _LEAK_FAIL_RATE
            and identical_count >= _LEAK_FAIL_MIN_ROWS
            and detector_confidence == "high"
        ):
            return (
                "fail",
                f"column matched {detector_id!r}, {UNCONFIGURED_CLAUSE[table_present]}, "
                f"and is positionally identical to source for "
                f"{identity_rate:.0%} of rows -- real values shipped to the "
                "output unmasked.",
            )
        return None

    if configured in _SUBSTITUTION_STRATEGIES:
        if identity_rate >= _LEAK_FAIL_RATE and identical_count >= _LEAK_FAIL_MIN_ROWS:
            return (
                "fail",
                f"column matched {detector_id!r} and output is positionally "
                f"identical to source for {identity_rate:.0%} of comparable "
                f"rows; strategy {configured!r} should have replaced these "
                "values -- the mask did not fire.",
            )
        if identity_rate >= _LEAK_WARN_RATE:
            return (
                "warning",
                f"column matched {detector_id!r} and {identity_rate:.0%} of "
                f"output rows kept their source value under strategy "
                f"{configured!r} -- partial mask failure, verify the output.",
            )
        return None

    if configured == "formula":
        # Formula may legitimately incorporate / echo source fragments; only full-column identity
        # (an identity formula on a PII column) is certain failure.
        if full_identity:
            return (
                "fail",
                f"column matched {detector_id!r} and the formula output is "
                "identical to source for every row -- the expression does "
                "not transform the value.",
            )
        if identity_rate >= _LEAK_FAIL_RATE:
            return (
                "warning",
                f"column matched {detector_id!r} and {identity_rate:.0%} of "
                "formula output rows equal their source value -- verify the "
                "expression actually masks.",
            )
        return None

    # Value-reuse strategies (shuffle/categorical/reference) and any other configured strategy:
    # full positional identity means the mask provably moved nothing.
    if full_identity:
        return (
            "fail",
            f"column matched {detector_id!r} and output is positionally "
            f"identical to source for every row; strategy {configured!r} "
            "produced no movement -- the mask did not fire.",
        )
    return None


def _is_gated_whole_cell(strategy: str | None, detector_id: str) -> bool:
    """A whole-cell destroying strategy on a hit from a name-hint-gated detector."""
    return strategy in _WHOLE_CELL_DESTROYS and detector_id in NAME_HINT_GATED_DETECTORS


def _identity_evidence(identity_rate: float, *, gated: bool) -> bool:
    """Whether a source-identity rate is evidence the mask missed rows.

    The one rule for grading and for the dismissal guard. On the gated path a whole-cell
    strategy never legitimately leaves a cell equal to its source, so any identity counts; on
    every other path the 5% floor keeps coincidence from escalating.
    """
    return identity_rate > 0 if gated else identity_rate >= _LEAK_WARN_RATE


def _grade_gated(
    *, identical_rows: int, comparable_rows: int, detector_id: str, strategy: str
) -> tuple[Severity, str]:
    """Grade a column whose detector hits all come from name-hint-gated detectors, under a
    whole-cell destroying strategy, when the source comparison ran.

    The hit itself proves nothing (the detector's regex is loose by design), so the source
    comparison decides: a whole-cell strategy never legitimately leaves a non-null cell equal to
    its source. There is no constant-source or minimum-row exception. Messages carry no rate,
    count or value.
    """
    identity = identical_rows / comparable_rows
    if not _identity_evidence(identity, gated=True):
        return (
            "info",
            f"column matched {detector_id!r} only through its column name; "
            f"strategy {strategy!r} replaced the values.",
        )
    if identical_rows == comparable_rows or (
        identical_rows >= _LEAK_FAIL_MIN_ROWS and identity >= _LEAK_FAIL_RATE
    ):
        return (
            "fail",
            f"column matched {detector_id!r} only through its column name, and the output "
            f"equals the source under strategy {strategy!r}; the mask did not fire.",
        )
    return (
        "warning",
        f"column matched {detector_id!r} only through its column name, and some output "
        f"values still equal their source under strategy {strategy!r}; verify the output.",
    )


def _compare_raised(detector_id: str | None, error_class: str) -> str:
    """The message of a failed source comparison: the class name only, as text can carry a value."""
    hit = f"column matched {detector_id!r} but the" if detector_id else "the"
    return (
        f"{hit} source comparison raised {error_class} (see job log); a leak cannot be ruled out."
    )


def residual_pii_error(table: str, error_class: str) -> ResidualPIIFinding:
    """The finding for a check that could not run on `table` ("" for every table): the error's
    class name and fixed text only, as an error's message can carry a cell value."""
    return ResidualPIIFinding(
        table=table,
        column="",
        detector_id="",
        match_rate=0.0,
        severity="error",
        message=f"residual_pii check raised {error_class} (see job log for details)",
    )


def residual_pii_findings(
    output_facts: Mapping[str, Mapping[str, ColumnFacts]],
    config: Mapping[str, Any],
    failed_tables: Mapping[str, str] | None = None,
    *,
    writes: Mapping[str, TableWrites],
    left: Mapping[tuple[str, str], Kept] | None = None,
) -> list[ResidualPIIFinding]:
    """`check_residual_pii` from column facts: `{table: {column: ColumnFacts}}` over the output,
    in column order. `writes` is the run's writer query (`written_columns_by_table`): only a
    table it proves leaves a column unwritten lets a passthrough skip the source comparison. `left`
    names the columns whose facts cover only their replaced rows (`_kept`)."""
    strategy_by_col = {key: entry["strategy"] for key, entry in configured_columns(config).items()}
    # Table presence comes from the config's table list, not from the (table, column) strategy
    # lookup, so "table absent" and "table present, column absent" stay distinct.
    config_tables = {
        t["name"]
        for t in config.get("tables") or []
        if isinstance(t, Mapping) and isinstance(t.get("name"), str)
    }
    findings = [residual_pii_error(t, cls) for t, cls in (failed_tables or {}).items()]
    for table_name, columns in output_facts.items():
        for col_name, fact in columns.items():
            configured = strategy_by_col.get((table_name, col_name))
            written = may_write(writes, table_name, col_name)
            # A passthrough leaves its cell alone only when nothing else writes the column.
            exempt = configured in NO_OP_BY_DESIGN and not written
            # A column the check could not read or count is never clean: one error row, its code.
            failed = (fact.identity_error, fact.distinct_error)
            code = next((c for c in (_NOT_INSPECTABLE, _DISTINCT_LIMIT) if c in failed), None)
            unread = code == _NOT_INSPECTABLE
            kept = (left or {}).get((table_name, col_name))
            if kept is not None:
                findings += left_findings(table_name, col_name, configured, kept)
            if code:
                findings.append(
                    ResidualPIIFinding(
                        table=table_name,
                        column=col_name,
                        detector_id="",
                        match_rate=0.0,
                        severity="error",
                        message=f"column could not be checked ({code}); a leak cannot be ruled out.",
                    )
                )
            if not fact.detectors:
                # A failed comparison on a column the run may write is reported with no hit too.
                if fact.identity_error is not None and written and not unread:
                    findings.append(
                        ResidualPIIFinding(
                            table=table_name,
                            column=col_name,
                            detector_id="",
                            match_rate=0.0,
                            severity="error",
                            configured_strategy=configured,
                            message=_compare_raised(None, str(fact.identity_error)),
                        )
                    )
                continue
            top = fact.detectors[0]
            # Identity needs comparable rows; none means no source column or a row-count mismatch.
            compared = fact.comparable_rows > 0 and not exempt
            rate = fact.identical_rows / fact.comparable_rows if compared else None
            grade = _Grade(fact, configured, table_name in config_tables, rate, written)
            if rate is not None and fact.source_distinct_failed:
                severity, message = grade.unknown_diversity()
            elif rate is None and fact.identity_error is not None and not exempt and not unread:
                # The comparison could not run, so the escalation this column may need is
                # unknown. Say so at error severity rather than report a clean "not compared".
                severity, message = "error", _compare_raised(top.detector_id, fact.identity_error)
            else:
                severity, message = grade.known(fact.source_distinct)
            findings.append(
                ResidualPIIFinding(
                    table=table_name,
                    column=col_name,
                    detector_id=top.detector_id,
                    match_rate=top.match_rate,
                    severity=severity,
                    configured_strategy=configured,
                    sample_match_count=top.hits
                    if kept is not None and kept.rows
                    else int(top.match_rate * fact.output_rows),
                    message=with_parent_note(message, severity, kept),
                    source_identity_rate=rate,
                    source_compared=rate is not None,
                )
            )
    return findings


@dataclass(frozen=True)
class _Grade:
    """One detector-flagged column's grade, from the hit, the strategy and the source comparison."""

    fact: ColumnFacts
    configured: str | None
    table_present: bool
    rate: float | None
    written: bool

    def base(self) -> tuple[Severity, str]:
        """The grade from the hit and the strategy, before the source comparison."""
        return base_grade(
            self.fact.detectors[0].detector_id,
            self.configured,
            self.table_present,
            written=self.written,
            still_equal=self.rate is not None and _identity_evidence(self.rate, gated=False),
        )

    def known(self, src_distinct: int) -> tuple[Severity, str]:
        """The final grade for a known source distinct count: the base class, the gated path,
        then an escalation that may only raise the severity."""
        fact, top = self.fact, self.fact.detectors[0]
        base = self.base()
        if self.rate is None:
            return base
        if self.configured in _WHOLE_CELL_DESTROYS and all(
            d.detector_id in NAME_HINT_GATED_DETECTORS for d in fact.detectors
        ):
            # Every hit is a loose regex held back by a column-name hint, so the source
            # comparison, not the hit, says whether the mask fired.
            return _grade_gated(
                identical_rows=fact.identical_rows,
                comparable_rows=fact.comparable_rows,
                detector_id=top.detector_id,
                strategy=str(self.configured),
            )
        override = _escalate(
            configured=self.configured,
            identity_rate=self.rate,
            identical_count=fact.identical_rows,
            src_distinct=src_distinct,
            detector_confidence=top.confidence,
            detector_id=top.detector_id,
            table_present=self.table_present,
        )
        if override is not None and _SEVERITY_ORDER[override[0]] > _SEVERITY_ORDER[base[0]]:
            return override
        return base

    def unknown_diversity(self) -> tuple[Severity, str]:
        """An uncounted source is neither constant nor varied: grade it as both. When the final
        severities agree that severity stands with the base message; when they differ the check
        could not decide. A failed output count says nothing about the source."""
        top, constant, varied = self.fact.detectors[0], self.known(1), self.known(2)
        if constant == varied:
            return constant
        if constant[0] == varied[0]:
            return constant[0], self.base()[1]
        return "error", _compare_raised(top.detector_id, str(self.fact.distinct_error))
