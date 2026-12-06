"""The one renderer that turns an exception into outbound ``SafeText`` (F31 AE1b3).

``render_failure`` returns an exact ``SafeText`` made only of a string literal, the registry
summary of a declared reason, a label from the closed ``SafeErrorType`` set, or the ``SafeText`` a
``DecoyError`` was raised with. It never reads ``str(exc)``, ``exc.args``, a reason context or an
exception attribute other than that stored text. Anything it cannot prove is left out and the
result falls to the label.

The renderer reads a coded error through ``reason_from_exception``, never ``capture_failure``:
rendering a handled warning must not change which failure a run reports. It prints the registry
summary alone; reference ids are not printed. It covers engine exceptions: a class outside the
closed label set renders as ``Exception``, whatever text it holds.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

from decoy_engine import reasons
from decoy_engine._error_base import safe_text_of
from decoy_engine._safe_text import SafeText
from decoy_engine.reason_adapter import reason_from_exception
from decoy_engine.safe_output._closed_text import safe_error_label, safe_reason_summary

_MAX_CAUSE_DEPTH = 8
_FALLBACK = cast(SafeText, SafeText.const("Operation failed."))

# Reasons that say only "no specific reason known": an error that maps to one still has a message
# worth keeping when it was raised with safe text, so it does not count as coded.
_GENERIC_REASONS = frozenset(
    (r.namespace, str(r))
    for r in (
        reasons.decoy.UNEXPECTED_ERROR,
        reasons.decoy.UNREGISTERED_REASON,
        reasons.config.UNTAGGED,
    )
)


def _coded_text(exc: BaseException) -> SafeText | None:
    """The registry summary of a specific reason, else ``None``. ``record.context`` is not read."""
    record = reason_from_exception(exc)
    if (record.namespace, record.code) in _GENERIC_REASONS:
        return None
    return safe_reason_summary(record.namespace, record.code)


def _render_coded(exc: BaseException) -> SafeText | None:
    return _coded_text(exc)


def _render_declared(exc: BaseException) -> SafeText | None:
    return safe_text_of(exc)


def _render_cause(exc: BaseException) -> SafeText | None:
    seen = {id(exc)}
    cause = exc.__cause__
    while cause is not None and id(cause) not in seen and len(seen) <= _MAX_CAUSE_DEPTH:
        seen.add(id(cause))
        summary = _coded_text(cause)
        if summary is not None:
            joined = SafeText.literal_template(
                "{label} caused by: {cause}",
                texts={"label": safe_error_label(exc), "cause": summary},
            )
            return joined if isinstance(joined, SafeText) else None
        cause = cause.__cause__
    return None


def _render_label(exc: BaseException) -> SafeText:
    return safe_error_label(exc)


_HELPERS: tuple[Callable[[BaseException], SafeText | None], ...] = (
    _render_coded,
    _render_declared,
    _render_cause,
)


def render_failure(exc: BaseException) -> SafeText:
    """The outbound text for ``exc``; never raises and never prints unproven text.

    Picks the first of coded, declared, coded cause, then label. A helper that fails, or a
    part the leaf refuses, falls back to the label, and a failing label to a fixed line, so a
    failure inside error handling cannot become a second failure.
    """
    try:
        for helper in _HELPERS:
            text = helper(exc)
            if type(text) is SafeText:
                return text
    except Exception:
        pass
    try:
        return _render_label(exc)
    except Exception:
        return _FALLBACK
