"""What a text_redact or text_mask column reports, given whether the span kernel could run.

text_mask plans `arrow_python` but reports `rust_companion` once the compiled span kernel has
handled a batch. text_redact plans `rust_companion` and reports it only when a cell was spliced in
Rust. A box without the companion (or a zero-row column) reports `arrow_python`.
"""

from __future__ import annotations

from collections.abc import Iterable

from decoy_engine.execution.native._text_redact_kernel import (
    is_ascii_safe,
    load_text_redact_kernel,
    load_text_span_splice,
)

SPAN_KERNEL_LOADS = load_text_redact_kernel() is not None


def span_compiled(rows: int) -> bool:
    """Whether a span column over `rows` rows made a compiled call on this box."""
    return SPAN_KERNEL_LOADS and rows > 0


def span_backend(rows: int) -> str:
    return "rust_companion" if span_compiled(rows) else "arrow_python"


def splice_compiled(values: Iterable[str | None]) -> bool:
    """Whether a text_redact column over `values` splices a real cell in Rust on this box.

    It needs the additive entry and at least one non-null cell the kernel accepts. A column of
    nulls, or of cells the kernel declines, is admitted and idle."""
    return load_text_span_splice() is not None and any(
        v is not None and is_ascii_safe(v) for v in values
    )


def splice_backend(values: Iterable[str | None]) -> str:
    return "rust_companion" if splice_compiled(values) else "arrow_python"
