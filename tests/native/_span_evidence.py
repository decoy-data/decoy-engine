"""What a text_redact or text_mask column reports, given whether a cell was spliced in Rust.

Both plan `rust_companion` and report it only when the compiled splice produced a real cell. An
admitted column of nulls, of declined cells, or whose text_mask config needs the Python splice
reports `arrow_python`, as does a box without the companion.
"""

from __future__ import annotations

from collections.abc import Iterable

from decoy_engine.execution.native._text_mask_native_splice import (
    load_splice_kernel,
    plan_native_splice,
)
from decoy_engine.execution.native._text_redact_kernel import (
    is_ascii_safe,
    load_text_span_splice,
)
from decoy_engine.execution.out_of_core._text_mask_native import _resolve_config


def splice_compiled(values: Iterable[str | None]) -> bool:
    """Whether a text_redact column over `values` splices a real cell in Rust on this box.

    It needs the additive entry and at least one non-null cell the kernel accepts. A column of
    nulls, or of cells the kernel declines, is admitted and idle."""
    return load_text_span_splice() is not None and any(
        v is not None and is_ascii_safe(v) for v in values
    )


def splice_backend(values: Iterable[str | None]) -> str:
    return "rust_companion" if splice_compiled(values) else "arrow_python"


def mask_splice_compiled(values: Iterable[str | None], **provider_config: object) -> bool:
    """Whether a text_mask column over `values` splices a real cell in Rust on this box.

    It needs a config the splice reproduces (redact and passthrough spans), the additive entry or
    the checked legacy splice, and at least one non-null cell the kernel accepts. Candidates alone
    and the hybrid FF1 path earn nothing."""
    cfg = _resolve_config(provider_config)
    plan = plan_native_splice(cfg.detectors, cfg.per_detector, cfg.unmatched_span_policy, cfg.token)
    if plan is None:
        return False
    arrow = load_text_span_splice() is not None and plan.rust_ids is not None
    if not arrow and load_splice_kernel() is None:
        return False
    return any(v is not None and is_ascii_safe(v) for v in values)


def mask_backend(values: Iterable[str | None], **provider_config: object) -> str:
    compiled = mask_splice_compiled(values, **provider_config)
    return "rust_companion" if compiled else "arrow_python"
