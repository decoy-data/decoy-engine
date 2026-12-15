"""What a text_redact or text_mask column reports, given whether a cell was spliced in Rust.

Both plan `rust_companion` and report it only when the compiled splice produced a real cell. An
admitted column of nulls, of declined cells, or whose text_mask config needs the Python splice
reports `arrow_python`, as does a box without the companion.
"""

from __future__ import annotations

from collections.abc import Iterable

from decoy_engine.execution.native._text_mask_native_splice import load_splice_kernel
from decoy_engine.execution.native._text_redact_kernel import (
    is_ascii_safe,
    load_text_span_splice,
)


def splice_compiled(values: Iterable[str | None]) -> bool:
    """Whether a text_redact column over `values` splices a real cell in Rust on this box.

    It needs the additive entry and at least one non-null cell the kernel accepts. A column of
    nulls, or of cells the kernel declines, is admitted and idle."""
    return load_text_span_splice() is not None and any(
        v is not None and is_ascii_safe(v) for v in values
    )


def splice_backend(
    values: Iterable[str | None], *, rows: Iterable[str | None] | None = None
) -> str | None:
    """The backend a text_redact column reports.

    `values` are the cells a splice can run on; `rows` (default `values`) are all cells read.
    Row presence decides whether any backend ran (no rows: None); splice eligibility of `values`
    decides which one. Both route tests use this one rule."""
    spliceable = list(values)
    held = spliceable if rows is None else list(rows)
    if not held:
        return None
    return "rust_companion" if splice_compiled(spliceable) else "arrow_python"


def mask_splice_compiled(values: Iterable[str | None], *, redact_only: bool = False) -> bool:
    """Whether a text_mask column over `values` splices a real cell in Rust on this box.

    `redact_only` is the test's own statement that every requested span detector is `redact` or
    `passthrough` and the unmatched policy is `redact` or `passthrough`. The expectation comes from
    that statement and the environment (the additive entry or the checked legacy splice, and a
    non-null cell the kernel accepts), never from the route's planner. Any other config needs the
    Python splice and earns no credit."""
    if not redact_only:
        return False
    if load_text_span_splice() is None and load_splice_kernel() is None:
        return False
    return any(v is not None and is_ascii_safe(v) for v in values)


def mask_backend(values: Iterable[str | None], *, redact_only: bool = False) -> str | None:
    rows = list(values)
    if not rows:
        return None
    compiled = mask_splice_compiled(rows, redact_only=redact_only)
    return "rust_companion" if compiled else "arrow_python"
