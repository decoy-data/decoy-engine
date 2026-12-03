"""What a text_redact or text_mask column reports, given whether the span kernel could run.

The columns plan `arrow_python` but report `rust_companion` once the compiled span kernel has
handled a batch. A box without the companion (or a zero-row column) reports `arrow_python`.
"""

from __future__ import annotations

from decoy_engine.execution.native._text_redact_kernel import load_text_redact_kernel

SPAN_KERNEL_LOADS = load_text_redact_kernel() is not None


def span_compiled(rows: int) -> bool:
    """Whether a span column over `rows` rows made a compiled call on this box."""
    return SPAN_KERNEL_LOADS and rows > 0


def span_backend(rows: int) -> str:
    return "rust_companion" if span_compiled(rows) else "arrow_python"
