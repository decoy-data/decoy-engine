"""Experimental run-tuning switches for `run_pipeline`, and the one place that resolves them.

`RunTuning` holds the six rollout switches and is the only way to set them on `run_pipeline`.
`tuning_keywords` is the single point that turns it into the names the internal run context reads.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

__all__ = ["RunTuning", "tuning_keywords"]


@dataclass(frozen=True, slots=True)
class RunTuning:
    """Experimental: rollout switches for `run_pipeline`, not covered by the 1.x stability promise.

    Each field keeps the meaning of the `run_pipeline` keyword it replaced:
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


# RunTuning field -> the keyword the switch had before E2c, read from each field's `run_keyword`
# metadata so the field list is the one source. The audit scripts read the same metadata to map
# their recorded legacy JSON keys; `build_run_context` still takes the switches under these names.
_OLD_KEYWORDS: dict[str, str] = {f.name: f.metadata["run_keyword"] for f in fields(RunTuning)}


def tuning_keywords(tuning: RunTuning | None) -> dict[str, bool]:
    """The six switches as `build_run_context` keywords; `None` is the defaults."""
    if tuning is None:
        tuning = RunTuning()
    elif not isinstance(tuning, RunTuning):
        raise TypeError("`tuning` must be a RunTuning or None")
    return {kw: getattr(tuning, field) for field, kw in _OLD_KEYWORDS.items()}
