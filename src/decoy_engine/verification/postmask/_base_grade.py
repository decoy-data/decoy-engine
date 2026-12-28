"""The grade of a regex detector hit from the column's strategy, before any source comparison,
and the strategy classes it reads. `residual_pii` escalates this grade on source identity; the
model findings read the same classes and the same confirmation sentence.
"""

from __future__ import annotations

from decoy_engine.verification.postmask.types import Severity

# Strategies whose output is EXPECTED to look like real PII: a hit is informational.
PRODUCES_PII_LIKE_VALUES: frozenset[str] = frozenset(
    {"faker", "formula", "categorical", "reference", "date_shift"}
)

# Strategies that DESTROY detector patterns: a surviving hit is a fail (the mask did not work).
# QA-4 F1: text_redact belongs here, as a hit after it ran is a detector-coverage failure.
DESTROYS_PATTERN: frozenset[str] = frozenset({"hash", "redact", "text_redact", "bucketize"})

# The destroying strategies that replace a whole cell. Not text_redact: it replaces matched spans,
# and the name-hint-only detectors are not in its span set, so a cell can still hold a name.
WHOLE_CELL_DESTROYS: frozenset[str] = frozenset({"hash", "redact", "bucketize"})

# Strategies that leave the column untouched: a hit is a warning until it is dismissed.
# The cell is the source cell only when no other writer owns the column (`may_write`).
NO_OP_BY_DESIGN: frozenset[str] = frozenset({"passthrough"})
# Strategies that legitimately re-emit source VALUES (in new positions / proportions): only FULL
# positional identity is a failure signal. Mirrors _VALUE_REUSE_STRATEGIES in _leakage.py, plus
# reference (parent domain == source FK domain by design).
REUSES_SOURCE_VALUES: frozenset[str] = frozenset({"shuffle", "categorical", "reference"})

# With no config entry for the table (no `--config`, or a table the config omits) the engine
# cannot know whether the column was meant to be masked, so it says only what it knows.
UNCONFIGURED_CLAUSE = {
    True: "was not configured to be masked",
    False: "the config has no entry for its table, so its strategy is unknown",
}


# How to confirm a kept column, shared with the model findings.
CONFIRM_KEPT = "If this is meant, add a post_scan.dismissed entry for this column and detector."


def _kept(detector_id: str, written: bool, still_equal: bool) -> tuple[Severity, str]:
    """The warning for a `passthrough` column. It never advises a dismissal that
    `dismissible` would refuse, and never calls a column unmasked that another rule writes."""
    hit = f"column matched {detector_id!r}"
    if not written:
        return "warning", f"{hit} and its strategy is 'passthrough', so it stays unmasked. " + (
            CONFIRM_KEPT
        )
    also = f"{hit}; its strategy is 'passthrough', but another rule of the run also writes it"
    if still_equal:
        return "warning", f"{also}, and some values still equal their source. Verify the output."
    return "warning", f"{also}. Verify the output. {CONFIRM_KEPT}"


def base_grade(
    detector_id: str,
    configured: str | None,
    table_present: bool = True,
    *,
    written: bool = False,
    still_equal: bool = False,
) -> tuple[Severity, str]:
    """Classify a detector hit + return (severity, human-readable message).

    Three buckets per the module docstring:
      - no strategy configured: warning (operator may have forgotten)
      - PII-like-producer strategy: info (expected)
      - pattern-destroying strategy: fail (mask didn't work)
      - passthrough: warning, and the message says how to confirm it (`_kept`)
      - other strategy (fpe etc.): warning (might be a leak depending on context;
        let the operator decide)
    """
    if configured is None:
        return (
            "warning",
            f"column matched {detector_id!r} but {UNCONFIGURED_CLAUSE[table_present]}. "
            "Verify whether this column should be sensitive.",
        )
    if configured in NO_OP_BY_DESIGN:
        return _kept(detector_id, written, still_equal)
    if configured in PRODUCES_PII_LIKE_VALUES:
        return (
            "info",
            f"column matched {detector_id!r}; expected because the configured "
            f"strategy {configured!r} produces realistic-looking values.",
        )
    if configured in REUSES_SOURCE_VALUES:
        # Shuffle re-emits the source value multiset by design, so a detector hit on shuffled real
        # values is the expected outcome (categorical/reference already classify as info via
        # PRODUCES_PII_LIKE_VALUES). The source-identity backstop in `_escalate` fails the column if
        # the shuffle moved nothing.
        return (
            "info",
            f"column matched {detector_id!r}; expected because the configured "
            f"strategy {configured!r} re-emits source values in new positions.",
        )
    if configured in DESTROYS_PATTERN:
        return (
            "fail",
            f"column matched {detector_id!r} but was configured for strategy "
            f"{configured!r}, which should destroy the pattern. The mask "
            "may not have fired -- inspect the output.",
        )
    return (
        "warning",
        f"column matched {detector_id!r}; configured strategy {configured!r} "
        "does not have a documented residual-PII expectation. Verify the "
        "output is acceptable.",
    )
