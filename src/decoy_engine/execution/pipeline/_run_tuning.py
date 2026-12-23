"""Experimental run-tuning switches for `run_pipeline`, and the one place that resolves them.

`RunTuning` holds the six rollout switches. `run_pipeline` still takes them as separate keywords
until E2c removes those; `resolve_run_tuning` is the single point that turns either form into one
`RunTuning`, so the internal code reads one object whichever way the caller spelled it.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

__all__ = ["RunTuning", "resolve_run_tuning", "tuning_keywords"]


@dataclass(frozen=True, slots=True)
class RunTuning:
    """Experimental: rollout switches for `run_pipeline`, not covered by the 1.x stability promise.

    Each field keeps the meaning of the `run_pipeline` keyword it replaces:
    `chunked_dispatcher` (`chunked_dispatcher_enabled`), `multi_table_dispatch`
    (`multi_table_dispatch_enabled`), `unified_slice` (`unified_slice_enabled`),
    `byte_estimate_routing` (`use_byte_estimate_routing`), `probe_routing`
    (`use_probe_routing`) and `resident_fallback` (`resident_fallback`: a plain `auto` run reads
    whole each lazy source it cannot keep lazy). The defaults are the keyword defaults.
    """

    chunked_dispatcher: bool = field(
        default=True, metadata={"run_keyword": "chunked_dispatcher_enabled"}
    )
    multi_table_dispatch: bool = field(
        default=True, metadata={"run_keyword": "multi_table_dispatch_enabled"}
    )
    unified_slice: bool = field(default=True, metadata={"run_keyword": "unified_slice_enabled"})
    byte_estimate_routing: bool = field(
        default=True, metadata={"run_keyword": "use_byte_estimate_routing"}
    )
    probe_routing: bool = field(default=True, metadata={"run_keyword": "use_probe_routing"})
    resident_fallback: bool = field(default=False, metadata={"run_keyword": "resident_fallback"})

    @classmethod
    def from_json(cls, raw: object) -> RunTuning:
        """Build a `RunTuning` from a decoded JSON object, refusing anything but known boolean fields.

        The one checked path for a tuning that crossed a JSON boundary (the isolated worker's
        payload, the audit specs). The errors are fixed text: a key or value in `raw` may be
        caller data, so none is echoed.
        """
        if not isinstance(raw, dict) or not set(raw) <= {f.name for f in fields(cls)}:
            raise ValueError("`tuning` must be an object of RunTuning fields")
        if any(type(value) is not bool for value in raw.values()):
            raise ValueError("every `tuning` field must be a boolean")
        return cls(**raw)


# RunTuning field -> the `run_pipeline` keyword it replaces, read from each field's `run_keyword`
# metadata so the field list is the one source. The audit scripts read the same metadata. E2c
# removes the keywords and this table with them.
_OLD_KEYWORDS: dict[str, str] = {f.name: f.metadata["run_keyword"] for f in fields(RunTuning)}
_DEFAULTS = RunTuning()


def resolve_run_tuning(tuning: RunTuning | None, **old_keywords: object) -> RunTuning:
    """One `RunTuning` from `tuning=` or from the six old keywords, never from both.

    `old_keywords` maps each old keyword name to the value `run_pipeline` received. A keyword
    cannot be told apart from its default, so only a value other than the default conflicts with
    `tuning`.
    The error names the keywords, never their values.
    """
    if set(old_keywords) != set(_OLD_KEYWORDS.values()):
        raise ValueError("resolve_run_tuning needs exactly the six old keywords")
    if tuning is None:
        return RunTuning(**{field: old_keywords[kw] for field, kw in _OLD_KEYWORDS.items()})  # type: ignore[arg-type]
    if not isinstance(tuning, RunTuning):
        raise TypeError("`tuning` must be a RunTuning or None")
    changed = [
        kw
        for field, kw in _OLD_KEYWORDS.items()
        if old_keywords[kw] is not getattr(_DEFAULTS, field)
    ]
    if changed:
        raise TypeError(
            "pass either `tuning` or the old keyword(s) "
            f"{', '.join(f'`{kw}`' for kw in changed)}, not both"
        )
    return tuning


def tuning_keywords(tuning: RunTuning | None, **old_keywords: object) -> dict[str, bool]:
    """The six switches as `build_run_context` keywords, resolved from `tuning=` or the old keywords."""
    resolved = resolve_run_tuning(tuning, **old_keywords)
    return {kw: getattr(resolved, field) for field, kw in _OLD_KEYWORDS.items()}
