"""The pre-scan coverage verdict: which flagged source columns does the pipeline leave unmasked.

`evaluate_pre_scan` takes a validated config dict and a `scan-set/v1` core (value-free) and
decides one thing. A source column is flagged when its `pii_candidate` is set, or when a model
detector named in `pre_scan.detectors` gave it a `high` band hit (`review` hits are not flagged).
Its kinds are the detectors behind that flag. In how many rows the run takes each kind out comes
from `masked_rows` when the caller passes it, else from whether the column has a rule. A column
passes when every kind goes in every row. A column whose every kind has a matching
`post_scan.dismissed` entry is confirmed as kept and passes. A finding is about values that stay
as they are, so the entry of a partial finding, or of a column with a rule, names `passthrough`: an
entry for the masking rule speaks about masked cells and confirms nothing here
(`PreScanFinding.confirm_strategy`).
A flagged column is covered when its column rule has a strategy other than `passthrough` and no
`when:` gate. Rows where `when` is false pass through unchanged, so a gated rule is partial
coverage and the column is a finding with `partial` set. A mask table the core does not hold is a
`not_scanned` finding (fail closed). Generate tables have no source and are not scanned.

With `report_only` the verdict never blocks.

A verdict, its `Check` and the two errors hold table names, column names, detector names and
strategy names only. No cell value reaches them: the core carries none, and nothing here copies a field
sample.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, NamedTuple

from decoy_engine import reasons
from decoy_engine.config import (
    PreScanConfig,
    classify_table_kinds,
    dismissal_matches,
    final_bindings,
    parse_ops,
    post_scan_dismissals,
)
from decoy_engine.errors import DecoyError
from decoy_engine.profiling._scan_text_checks import DATE_DETECTORS
from decoy_engine.run_result import Check, CheckCounts

__all__ = [
    "PreScanBlockedError",
    "PreScanFailedError",
    "PreScanFinding",
    "PreScanKind",
    "PreScanVerdict",
    "PreScanWarning",
    "evaluate_pre_scan",
]

PreScanStatus = Literal["passed", "warned", "failed", "not_run"]

# The same words as `plan.column_access` (above this layer): in how many rows a value is replaced.
MaskedRows = Literal["all", "some", "none"]
# (table, column, kind): the walk over the whole config that `verification.prerun` supplies.
MaskedRowsOf = Callable[[str, str, "PreScanKind | None"], MaskedRows]

# The catalog name of the unmasked strategy (`support._shape.StrategyKind.PASSTHROUGH`). `support`
# sits above `profiling` in the import layers, so the name is held here and a test pins it to the
# catalog value.
_PASSTHROUGH: Final = "passthrough"
_NOT_SCANNED: Final = "not_scanned"
_HIGH: Final = "high"


def _confirm_strategy(strategy: str | None, partial: bool) -> str | None:
    """`None` is kept for a column that no rule touches in any row."""
    return None if strategy is None and not partial else _PASSTHROUGH


class PreScanKind(NamedTuple):
    """One thing a column looks like. The fields are those of a `post_scan.dismissed` entry, so
    `model_id` and `model_version` are None for a regex detector."""

    detector_id: str
    source: str
    model_id: str | None = None
    model_version: str | None = None


class PreScanFinding(NamedTuple):
    """One uncovered column. `column` is empty and `sources` is `("not_scanned",)` for a mask
    table the core does not hold. `partial` is set when only some rows are masked.
    `kinds` holds the unconfirmed kinds, and `strategy` the column rule's, None without a rule."""

    table: str
    column: str
    sources: tuple[str, ...]
    partial: bool
    kinds: tuple[PreScanKind, ...] = ()
    strategy: str | None = None

    @property
    def confirm_strategy(self) -> str | None:
        """The `strategy` of the `post_scan.dismissed` entry that confirms this finding."""
        return _confirm_strategy(self.strategy, self.partial)


@dataclass(frozen=True)
class PreScanVerdict:
    """The outcome of the coverage rule. `findings` is sorted by (table, column), with the
    columns that only look like dates after all the others.

    `detectors` is the effective detector set (sorted, `regex` always present) and
    `tables_scanned` the sorted mask tables the core held, both set on every verdict.
    `covered` counts flagged columns that pass: masked, or confirmed as kept.
    """

    status: PreScanStatus
    findings: tuple[PreScanFinding, ...]
    covered: int
    detectors: tuple[str, ...]
    tables_scanned: tuple[str, ...]

    @classmethod
    def not_run(cls, detectors: tuple[str, ...] = ("regex",)) -> PreScanVerdict:
        """The verdict of a check that did not complete. It names nothing and never blocks."""
        return cls(status="not_run", findings=(), covered=0, detectors=detectors, tables_scanned=())

    @property
    def code(self) -> str | None:
        """The reason code, derived from `status` so the two cannot differ."""
        if self.status == "failed":
            return str(reasons.pre_scan.UNCOVERED_PII_BLOCKED)
        if self.status == "warned":
            return str(reasons.pre_scan.UNCOVERED_PII)
        if self.status == "not_run":
            return str(reasons.pre_scan.PROFILE_FAILED)
        return None

    @property
    def blocking(self) -> bool:
        return self.status == "failed"

    @property
    def counts(self) -> CheckCounts:
        uncovered = len(self.findings)
        return CheckCounts(
            **{
                "pass": self.covered,
                "warning": uncovered if self.status == "warned" else 0,
                "fail": uncovered if self.status == "failed" else 0,
                "error": 0,
            }
        )

    def to_check(self) -> Check:
        """The run result check `pre_scan`: status, counts and the code, no names."""
        code = self.code
        return Check(
            id="pre_scan",
            status=self.status,
            blocking=self.blocking,
            counts=self.counts,
            codes=() if code is None else (code,),
        )


class PreScanWarning(DecoyError, UserWarning):  # noqa: N818 - the plan names it a warning
    """The pre-scan flagged unmasked columns under `on_findings: warn`.

    A `DecoyError` too, because the exception-taxonomy sentry bars an engine exception class
    outside that base; callers filter it as a `UserWarning`. `code` is `pre_scan.uncovered_pii`."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        self.code: str = str(reasons.pre_scan.UNCOVERED_PII)


class PreScanBlockedError(DecoyError, ValueError):
    """The pre-scan flagged unmasked columns under `on_findings: fail`, so the run stopped.

    Carries the verdict (names only). `code` is `pre_scan.uncovered_pii_blocked`; the text is
    fixed.
    """

    def __init__(self, verdict: PreScanVerdict) -> None:
        super().__init__("the pre-scan flagged source columns that the pipeline leaves unmasked")
        self.verdict = verdict
        self.code: str = str(reasons.pre_scan.UNCOVERED_PII_BLOCKED)

    def __reduce__(self) -> tuple[type[PreScanBlockedError], tuple[PreScanVerdict]]:
        return (type(self), (self.verdict,))


class PreScanFailedError(DecoyError, RuntimeError):
    """The run-start scan raised before it produced a core. `code` is `pre_scan.profile_failed`;
    the text is fixed and the cause is not chained."""

    def __init__(self) -> None:
        super().__init__("the pre-scan did not complete")
        self.code: str = str(reasons.pre_scan.PROFILE_FAILED)

    def __reduce__(self) -> tuple[type[PreScanFailedError], tuple[()]]:
        return (type(self), ())


def _effective_detectors(policy: Mapping[str, Any]) -> tuple[str, ...]:
    # The config model owns "regex is always on"; the sort keeps `PreScanVerdict.detectors` sorted.
    return tuple(sorted(PreScanConfig(detectors=tuple(policy.get("detectors") or ())).detectors))


def _gated(rule: Mapping[str, Any]) -> bool:
    when = rule.get("when")
    return isinstance(when, str) and when.strip() != ""


def _output_names(table: Mapping[str, Any], scan: Mapping[str, Any]) -> frozenset[str]:
    """Column names in the table output: the scanned source names after the ordered transforms."""
    ops = parse_ops(table.get("transforms") or [])
    source = [f["name"] for f in scan.get("fields") or ()]
    return frozenset(name for name, _ in final_bindings(source, ops))


def _model_hits(field: Mapping[str, Any], detectors: tuple[str, ...]) -> list[Mapping[str, Any]]:
    """The model hits that count: a `high` one of a detector this scan asked for."""
    return [
        hit
        for hit in field.get("model_hits") or ()
        if hit.get("band") == _HIGH and hit.get("source") in detectors
    ]


def _flag_sources(field: Mapping[str, Any], detectors: tuple[str, ...]) -> tuple[str, ...]:
    # A regex candidate counts even where no detector is named for it.
    found = {str(hit["source"]) for hit in _model_hits(field, detectors)}
    if field.get("pii_candidate") is True:
        found.add("regex")
    return tuple(sorted(found))


def _kinds(field: Mapping[str, Any], detectors: tuple[str, ...]) -> tuple[PreScanKind, ...]:
    """Every detector behind the flag: the regex hits of a candidate column (strongest first,
    so the first is the one the post-scan names) and the `high` model hits."""
    found: list[PreScanKind] = []
    if field.get("pii_candidate") is True:
        found += [PreScanKind(str(d), "regex") for d in field.get("detector_hits") or ()]
    for hit in _model_hits(field, detectors):
        model = hit.get("model") or {}
        found.append(
            PreScanKind(
                str(hit.get("detector_id")),
                str(hit["source"]),
                model.get("id"),
                model.get("version"),
            )
        )
    return tuple(dict.fromkeys(found))


def _unconfirmed(
    kinds: tuple[PreScanKind, ...],
    dismissals: Sequence[Mapping[str, Any]],
    table: str,
    column: str,
    strategy: str | None,
) -> tuple[PreScanKind, ...]:
    return tuple(
        kind
        for kind in kinds
        if not any(
            dismissal_matches(
                d,
                table=table,
                column=column,
                detector_id=kind.detector_id,
                source=kind.source,
                model=(kind.model_id, kind.model_version),
                strategy=strategy,
            )
            for d in dismissals
        )
    )


def _own_rule(rule: Mapping[str, Any] | None) -> MaskedRows:
    """What the column's own rule says, for a caller with no knowledge of the other rules."""
    if rule is None or rule.get("strategy") == _PASSTHROUGH:
        return "none"
    return "some" if _gated(rule) else "all"


def _listing_order(finding: PreScanFinding) -> tuple[bool, str, str]:
    """Columns that only look like dates come last: most of them are not about a person."""
    dates = bool(finding.kinds) and all(k.detector_id in DATE_DETECTORS for k in finding.kinds)
    return (dates, finding.table, finding.column)


def evaluate_pre_scan(
    config: Mapping[str, Any],
    core: Mapping[str, Any],
    *,
    report_only: bool = False,
    masked_rows: MaskedRowsOf | None = None,
) -> PreScanVerdict:
    """Apply the coverage rule to `config` against the scan `core` and decide.

    `pre_scan.on_findings` picks the status of an uncovered result: `warn` (the default) gives
    `warned`, `fail` gives `failed`. Nothing uncovered gives `passed`.

    `report_only` never gives `failed`. It does not catch: the one place that turns a failed
    check into `not_run` is `decoy_engine.verification.check_unmasked_columns`, which also fills
    `masked_rows`. `masked_rows(table, column, kind)` says in how many rows the run takes that
    kind out, from the whole config; without it the column's own rule is read.
    """
    verdict = _evaluate(config, core, masked_rows)
    if report_only and verdict.status == "failed":
        return replace(verdict, status="warned")
    return verdict


def _evaluate(
    config: Mapping[str, Any],
    core: Mapping[str, Any],
    masked_rows: MaskedRowsOf | None,
) -> PreScanVerdict:
    policy = config.get("pre_scan", {})
    if not isinstance(policy, Mapping):
        # A policy read as empty would turn `fail` into `warn`, so a bad shape is refused.
        raise TypeError("pre_scan must be a mapping")
    detectors = _effective_detectors(policy)
    dismissals = post_scan_dismissals(config)
    core_tables = {t["name"]: t for t in core.get("tables") or ()}
    findings: list[PreScanFinding] = []
    covered = 0
    scanned: list[str] = []
    kinds = classify_table_kinds(dict(config))
    for table in config.get("tables") or ():
        if kinds.get(table["name"]) != "mask":
            continue
        name = table["name"]
        scan = core_tables.get(name)
        if scan is None:
            findings.append(PreScanFinding(name, "", (_NOT_SCANNED,), False))
            continue
        scanned.append(name)
        rules = {c["name"]: c for c in table.get("columns") or ()}
        output = _output_names(table, scan)
        for field in scan.get("fields") or ():
            column = field["name"]
            sources = _flag_sources(field, detectors)
            if not sources or column not in output:
                continue
            rule = rules.get(column)
            strategy = None if rule is None else rule.get("strategy")
            flagged = _kinds(field, detectors)
            how = {
                kind: _own_rule(rule) if masked_rows is None else masked_rows(name, column, kind)
                for kind in flagged or (None,)
            }
            kept = {kind: rows for kind, rows in how.items() if rows != "all"}
            partial = any(rows == "some" for rows in kept.values())
            left = _unconfirmed(
                tuple(kind for kind in kept if kind is not None),
                dismissals,
                name,
                column,
                _confirm_strategy(strategy, partial),
            )
            if not kept or (flagged and not left):
                covered += 1
                continue
            # A source whose every kind is confirmed is no longer a reason.
            gone = {k.source for k in flagged} - {k.source for k in left}
            sources = tuple(s for s in sources if s not in gone)
            findings.append(PreScanFinding(name, column, sources, partial, left, strategy))
    status: PreScanStatus = "passed"
    if findings:
        status = "failed" if policy.get("on_findings") == "fail" else "warned"
    return PreScanVerdict(
        status=status,
        findings=tuple(sorted(findings, key=_listing_order)),
        covered=covered,
        detectors=detectors,
        tables_scanned=tuple(sorted(scanned)),
    )
