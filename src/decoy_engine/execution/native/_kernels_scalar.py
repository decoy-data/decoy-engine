"""Native array-to-array kernels for the non-keyed row-local strategies.

`passthrough`, `redact`, and `truncate` need no Rust: they are pure per-value
transforms over one Arrow array with no cross-row state and no keyed draw, so
lowering them means calling the existing `kernel/_scalar.py` functions
directly instead of round-tripping through a pandas column and `to_pylist()`
the way `_strategies/_redact.py` and `_strategies/_truncate.py` do. Reusing
those functions (rather than re-expressing their per-value logic here) is
what makes native output byte-identical to the shipped handlers: there is one
logic source, and this module is just its Arrow-native entry point.

`text_redact` is the one exception to "calls `kernel/_scalar.py`": its per-cell span logic lives
in the oracle handler and the pre-scan detectors, so `native_text_redact` calls `iter_spans` and
`_splice` from there. It runs the same Python per cell as the oracle, so the column's own speed
is unchanged; the gain is that its table stays native.

`truncate`'s fail-closed config validation lives in `TruncateHandler.run`,
not in `kernel.truncate_array` (the kernel trusts its caller). A native
caller bypasses the handler entirely, so this module re-raises the same
`StrategyError` codes (`truncate_length_invalid` / `truncate_keep_invalid` /
`truncate_mask_char_invalid`) the handler raises, ahead of calling the
kernel, so an invalid config still fails closed instead of running with a
meaningless length/keep/mask_char triple.

Output type: these kernels emit each strategy's natural, per-batch-stable Arrow
type -- `pa.string()` for truncate and for the admitted string-redact contract,
across value-bearing, all-null, and empty batches alike, so the out-of-core writer
can concatenate a column's batches under one schema. `truncate_array` already forces
`pa.string()`; `redact_array` infers (null for all-null/empty), so `native_redact`
pins the string case here.

The pandas oracle's `pa.Table.from_pandas` round-trip infers a DIFFERENT type in three
cases. Two are degenerate but realistic streaming batch shapes: an all-null column
becomes null-type, and an empty (zero-row) column becomes double (pandas' empty
default). There native emits the stable string a streaming column needs and the
oracle's type is the pandas inference artifact -- reconciling it is a route-integration
concern (Task 2.6/2.7). The third is genuinely out of the admitted contract: a
non-string `redact_with` (no shipped disguise uses one) stays inferred, so native keeps
the value's own type (int+null -> int64) while pandas promotes to double; eligibility
excludes it before production routing. See `tests/native/test_kernels_scalar.py` for the
pinned divergences and the batch-schema-stability test.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine._arrow_types import array_chunks, is_text, join_text_parts, scatter_text
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.contracts.label_text import is_utf8_text
from decoy_engine.detection.detectors import _SPAN_DETECTORS, Span, iter_spans
from decoy_engine.errors import FpeUnencryptableError, PipelineValidationError
from decoy_engine.execution._errors import text_mask_unsupported_pair_error
from decoy_engine.execution._strategies import (
    BucketizeSettings,
    TopCodeSettings,
    redact_label,
    render_exceptional_bucket_labels,
    render_exceptional_top_code,
    validated_truncate_params,
)
from decoy_engine.execution._strategies._text_redact import _splice
from decoy_engine.execution.native import _text_redact_kernel
from decoy_engine.execution.native._operator_params import BucketizeParams, TopCodeParams
from decoy_engine.execution.native._text_mask_native_fpe import (
    encrypt_spans,
    has_native_span,
    mask_cell_hybrid,
    plan_native_fpe,
)
from decoy_engine.execution.native._text_mask_native_splice import (
    load_splice_kernel,
    plan_native_splice,
    splice_batch,
)
from decoy_engine.execution.native._text_mask_route import text_mask_fail_closed_error
from decoy_engine.execution.native._text_redact_kernel import (
    SUPPORTED_IDS,
    load_text_redact_kernel,
    load_text_span_splice,
    merge_text_redact_spans,
    requested_rust_ids,
    splice_chunk,
)
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.kernel import (
    BucketizeResult,
    SparseLabels,
    TopCodeResult,
    bucketize_array,
    passthrough_array,
    redact_array,
    top_code_array,
    truncate_array,
)
from decoy_engine.transforms.text_mask import mask_cell, mask_cell_with_spans


def native_passthrough(array: pa.Array | pa.ChunkedArray) -> pa.Array:
    """Return `array` unchanged (the passthrough strategy is a no-op)."""
    return passthrough_array(array)


def native_redact(
    array: pa.Array | pa.ChunkedArray | list[Any],
    *,
    redact_with: Any = "REDACTED",
) -> pa.Array:
    """Replace every non-null value in `array` with `redact_with`; nulls stay null.

    `redact_array` lets Arrow infer the output type, which is null for an all-null or
    empty batch and string only once a value is present. That per-batch instability
    would break the out-of-core writer, which concatenates a column's batches under one
    schema. For the admitted string-redact contract (every shipped disguise), pin the
    output to `pa.string()` so every batch of a redact column carries the same type,
    matching `native_truncate` and the native keyed kernel. A non-string `redact_with`
    is outside the admitted set (enforced at eligibility); its inferred type is left
    untouched and characterized in the tests.
    """
    result = redact_array(array, redact_with=redact_with)
    if isinstance(redact_with, str) and result.type != pa.string():
        return result.cast(pa.string())
    return result


def native_truncate(
    array: pa.Array | pa.ChunkedArray | list[Any],
    *,
    length: int,
    keep: str = "head",
    mask_char: str | None = None,
) -> pa.Array:
    """Truncate `array` to `length` chars, keeping the head or tail; nulls stay null.

    Validation order matches `TruncateHandler.run` exactly (length, then
    keep, then mask_char) so the first violation in a doubly-invalid config
    raises the same code from both paths.
    """
    validated_truncate_params(length, keep, mask_char)
    return truncate_array(array, length=length, keep=keep, mask_char=mask_char)


def native_bucketize(
    array: pa.Array | pa.ChunkedArray,
    params: BucketizeParams,
    exceptional: SparseLabels | None = None,
) -> BucketizeResult:
    """String bucket labels for a numeric array, and the rows an integer width cannot label.

    The width, format and rounding rules live in `bucketize_array`; params carry the handler's own
    resolved settings, so this adds no rule of its own. Exit positions are for the caller to turn
    into row errors. `exceptional` holds the raw valid-NaN labels from `raw_nan_labels`.
    """
    return bucketize_array(array, params.width, params.fmt, exceptional=exceptional)


def native_top_code(
    array: pa.Array | pa.ChunkedArray,
    params: TopCodeParams,
    exceptional: SparseLabels | None = None,
) -> TopCodeResult:
    """Top-coded string labels for a numeric array, with the over and under counts."""
    return top_code_array(
        array,
        params.cap,
        params.over_label,
        params.floor,
        params.under_label,
        exceptional=exceptional,
    )


def raw_nan_labels(
    raw: pa.Table, column: str, params: BucketizeParams | TopCodeParams
) -> SparseLabels | None:
    """Labels for the valid NaNs of `column` in `raw`, rendered the way the oracle renders them.

    Whether pandas treats a physical NaN as missing depends on the dtype that `raw`'s pandas
    metadata restores: a plain float column reads it as missing, a `Float64` or `double[pyarrow]`
    column as a present value that prints. So only the NaN rows are converted, through the same
    Arrow-to-pandas path as the oracle's frame, and handed to the handler's own renderer with the
    dtype kept. `raw` is the table as the source produced it, never a normalized copy. Returns
    None when the column holds no valid NaN, which is the common case and costs one scan.
    """
    source = raw.column(column)
    if source.type != pa.float64():
        return None
    nan_rows = pc.fill_null(pc.is_nan(source), False)  # type: ignore[attr-defined, unused-ignore]
    positions = pc.indices_nonzero(nan_rows)  # type: ignore[attr-defined, unused-ignore]
    if len(positions) == 0:
        return None
    sparse = arrow_to_frame(
        raw.select([column]).take(positions), on_unrepresentable=source_column_unrepresentable()
    )
    nums = pd.to_numeric(sparse[column], errors="coerce")
    if isinstance(params, BucketizeParams):
        labels = render_exceptional_bucket_labels(
            nums, BucketizeSettings(params.width, params.fmt, params.declared_integer_output)
        )
    else:
        labels = render_exceptional_top_code(
            nums, TopCodeSettings(params.cap, params.over_label, params.floor, params.under_label)
        )
    return SparseLabels(positions.cast(pa.int64()), pa.array(labels.tolist(), type=pa.string()))


# Cells per kernel call: bounds the resident candidate-list memory independent of column size.
# Large enough that per-call overhead is negligible against the per-cell scan cost.
_TEXT_REDACT_KERNEL_BATCH = 65_536


@dataclass
class SpanCallTally:
    """Compiled span-kernel batches one `count_compiled_span_calls` scope observed."""

    batches: int = 0


_ACTIVE_TALLY: ContextVar[SpanCallTally | None] = ContextVar("span_call_tally", default=None)


@contextmanager
def count_compiled_span_calls() -> Iterator[SpanCallTally]:
    """Count the batches `native_text_redact` and `native_text_mask` hand to the compiled kernel.

    A route that reports evidence reads the count after the call, so a zero-row array, a missing
    companion and a catalog skew (no kernel batch) never read as a compiled run."""
    tally = SpanCallTally()
    token = _ACTIVE_TALLY.set(tally)
    try:
        yield tally
    finally:
        _ACTIVE_TALLY.reset(token)


def _note_span_batch() -> None:
    tally = _ACTIVE_TALLY.get()
    if tally is not None:
        tally.batches += 1


def native_text_redact(
    array: pa.Array | pa.ChunkedArray,
    *,
    detectors: tuple[str, ...] | None,
    token: str,
    label_token: bool,
) -> pa.Array | pa.ChunkedArray:
    """Replace PII spans in every non-null cell; nulls stay null.

    C6c-ii (plus the lookaround port) routes all eleven built-in detectors into the compiled
    companion for cells in the ASCII-safe domain and keeps the Python path for every other cell
    (`_text_redact_kernel`), so the spliced output is byte-identical to the oracle's `iter_spans` +
    `_splice` always. With no companion (or an older/catalog-skewed one) the loader returns `None`
    and the whole column runs the literal Python path, unchanged from C6c-i.

    Splicing has one implementation (`_splice`) and the empty-means-all rule is the resolver's: an
    empty tuple here runs zero detectors, as `iter_spans([])` does. Output is `pa.string()`; each
    route's assembly decides the type of an empty or all-null column.
    """
    detector_ids = list(detectors) if detectors is not None else None
    # C6c-i's stringification contract: a null stays null, every other cell is a string the kernel
    # and the splice both read, so their offsets land in the same text.
    texts: list[str | None] = [
        None if v is None else (v if isinstance(v, str) else str(v)) for v in array.to_pylist()
    ]

    kernel = load_text_redact_kernel()
    if kernel is None:
        out: list[str | None] = []
        for text in texts:
            if text is None:
                out.append(None)
                continue
            spans = iter_spans(text, detector_ids, extra_spans=None)
            out.append(text if not spans else _splice(text, spans, token, label_token))
        return pa.array(out, type=pa.string())

    from decoy_engine.execution.native._text_redact_kernel import CATALOG_VERSION

    rust_ids = requested_rust_ids(detector_ids)
    # Call the kernel in fixed sub-batches so only one batch of candidate lists is resident at
    # once, not the whole column's. The full-frame route hands this the entire column (text_redact
    # is admitted there, not only chunked), so an unbatched call grows peak RSS with row count and
    # breaks the C6c-ii RSS budget on large text columns; per-cell results are unchanged.
    routed: list[str | None] = []
    for base in range(0, len(texts), _TEXT_REDACT_KERNEL_BATCH):
        batch = texts[base : base + _TEXT_REDACT_KERNEL_BATCH]
        per_cell = kernel.text_redact_candidates(batch, rust_ids, CATALOG_VERSION)
        _note_span_batch()
        for text, cands in zip(batch, per_cell, strict=True):
            if text is None:
                routed.append(None)
                continue
            if cands is None:
                # Ineligible cell: the full Python path, byte-identical to the oracle.
                spans = iter_spans(text, detector_ids, extra_spans=None)
            else:
                spans = merge_text_redact_spans(text, detector_ids, rust_candidates=cands)
            routed.append(text if not spans else _splice(text, spans, token, label_token))
    return pa.array(routed, type=pa.string())


def _oracle_redact(
    text: str | None, detector_ids: list[str] | None, token: str, label_token: bool
) -> str | None:
    if text is None:
        return None
    spans = iter_spans(text, detector_ids, extra_spans=None)
    return text if not spans else _splice(text, spans, token, label_token)


def _candidates_redact(
    array: pa.Array | pa.ChunkedArray, detectors: tuple[str, ...] | None, token: str, label: bool
) -> pa.Array | pa.ChunkedArray:
    """`native_text_redact`, with a cell over the detector offset limit set aside for the oracle.

    The limit is read when called. A wheel older than the S0 guard would wrap that cell's u32
    offsets, so the cell never reaches the candidates kernel; it takes the oracle path.
    """
    if not is_text(array.type):
        return native_text_redact(array, detectors=detectors, token=token, label_token=label)
    limit = _text_redact_kernel.DETECTOR_OFFSET_LIMIT
    big = pc.fill_null(pc.greater(pc.binary_length(array), limit), False)  # type: ignore[attr-defined, unused-ignore]
    if not pc.any(big).as_py():  # type: ignore[attr-defined, unused-ignore]
        return native_text_redact(array, detectors=detectors, token=token, label_token=label)
    kept = pc.if_else(big, pa.scalar(None, array.type), array)  # type: ignore[attr-defined, unused-ignore]
    out = native_text_redact(kept, detectors=detectors, token=token, label_token=label)
    ids = list(detectors) if detectors is not None else None
    fixed = [_oracle_redact(t, ids, token, label) for t in array.filter(big).to_pylist()]
    mask = big.combine_chunks() if isinstance(big, pa.ChunkedArray) else big
    return scatter_text(out, mask, pa.array(fixed, type=pa.string()))


def splice_text_redact(
    array: pa.Array | pa.ChunkedArray,
    *,
    detectors: tuple[str, ...] | None,
    token: str,
    label_token: bool,
) -> tuple[pa.Array | pa.ChunkedArray, bool]:
    """`native_text_redact` over the additive Arrow entry: `(values, ran)`.

    `ran` is True only when at least one real input cell was spliced in Rust. No route calls this
    yet; routes still use `native_text_redact`. Eligible cells cross the boundary in Arrow buffers;
    only the cells the entry declines are repaired in Python (plan 5.3).

    Without the entry (E1, E1b), for non-string input, for the private empty selection, for a
    detector without a Rust implementation, or for a literal token that is not UTF-8, the result
    is the candidates-or-oracle path with `ran=False`. A failure of the entry after its probe
    raises a fixed engine error and is never retried on Python.
    """
    detector_ids = list(detectors) if detectors is not None else None
    entry = load_text_span_splice()
    plain = (
        entry is None
        or detectors == ()
        or not is_text(array.type)
        or not _all_rust_supported(detector_ids)
        or (not label_token and not is_utf8_text(token))
    )
    if plain:
        return _candidates_redact(array, detectors, token, label_token), False
    assert entry is not None  # noqa: S101 - narrowed above for the type checker
    rust_ids = requested_rust_ids(detector_ids)
    outs = [redact_label(i) if label_token else token for i in rust_ids]
    pieces: list[pa.Array | pa.ChunkedArray] = []
    ran = False

    def oracle(text: str | None) -> str | None:
        return _oracle_redact(text, detector_ids, token, label_token)

    for chunk in array_chunks(array):
        spliced = splice_chunk(entry, chunk, rust_ids, outs, oracle, pieces)
        ran = ran or spliced
    if not pieces:
        return pa.array([], type=pa.string()), False
    return join_text_parts(pieces), ran


def _all_rust_supported(detector_ids: list[str] | None) -> bool:
    asked = _SPAN_DETECTORS if detector_ids is None else detector_ids
    return all(d in SUPPORTED_IDS for d in asked if d in _SPAN_DETECTORS) and bool(
        requested_rust_ids(detector_ids)
    )


def native_text_mask(
    array: pa.Array | pa.ChunkedArray,
    *,
    mask_key: bytes | None,
    column: str,
    detectors: tuple[str, ...] | None,
    per_detector_strategy: Mapping[str, str] | None,
    unmatched_span_policy: str,
    token: str,
    date_shift_bounds: tuple[tuple[str, int | None], ...],
    sub_floor_span_policy: str | None,
) -> tuple[pa.Array | pa.ChunkedArray, dict[str, int]]:
    """Mask PII spans in every non-null cell, reproducing `TextMaskHandler.run` per cell.

    Detection comes from the compiled span kernel (`merge_text_redact_spans`, the same seam
    `native_text_redact` uses); the per-span splice is still the Python `mask_cell_with_spans`.
    Kernel absent or catalog skew runs `mask_cell` itself, and an ineligible cell takes
    `iter_spans`, so every fallback is the oracle's own path.

    text_mask is KEYED and handler-rich, so this is not a bare `mask_cell` loop: it resolves and
    passes `mask_key` (text_mask keys its fpe/faker/date_shift spans off it), threads ONE
    `sub_floor_notices` dict across the whole call exactly as the handler does, and reproduces the
    handler's `except FpeUnencryptableError` branch so a fail-closed span raises the identical
    `StrategyError(code='fpe_unencryptable_domain', strategy='text_mask')`. It returns that notices
    dict beside the output so the route transports the handler's one aggregate sub-floor warning
    (built OUTSIDE `mask_cell`); the warning never rides the output.

    Output is `pa.string()` on every batch (nulls stay null), like `native_text_redact`; each
    route's assembly decides an empty or all-null column's type. The source is string-only by
    admission, so the `str()` coercion is the handler's own null-safe identity for strings. `ner`
    declines to the oracle at admission (3c), so this reproduces only the non-NER handler path.
    """
    try:
        if mask_key is None:  # pragma: no cover - the routes always thread the resolved mask key
            raise AssertionError(
                "native_text_mask reached with mask_key=None; text_mask is keyed and the routes "
                "resolve a concrete mask key (the job seed when no secret) before dispatch."
            )
        strategy_map = dict(per_detector_strategy) if per_detector_strategy else None
        # Mirror the handler's `for key in ("min_days","max_days"): if key in cfg` exactly: a bound
        # that is PRESENT-but-null passes through (so the per-span date_shift crashes identically to
        # the oracle) rather than silently defaulting when the key is absent (literal flag-on/off parity).
        extra: dict[str, Any] = dict(date_shift_bounds)
        detector_ids = list(detectors) if detectors is not None else None
        sub_floor_notices: dict[str, int] = {}
        texts = [
            None if v is None else (v if isinstance(v, str) else str(v)) for v in array.to_pylist()
        ]
        kernel = load_text_redact_kernel()
        out: list[Any] = []

        def mask(text: str, spans: list[Span] | None) -> str:
            # `spans is None` is the oracle's own path (kernel absent), so that branch is `mask_cell`
            # itself and stays byte-identical to it.
            if spans is None:
                return mask_cell(
                    text,
                    mask_key,
                    detector_ids=detector_ids,
                    extra_spans=None,
                    strategy_map=strategy_map,
                    unmatched_span_policy=unmatched_span_policy,
                    token=token,
                    cfg=extra or None,
                    sub_floor_span_policy=sub_floor_span_policy,
                    sub_floor_notices=sub_floor_notices,
                )
            return mask_cell_with_spans(
                text,
                spans,
                mask_key,
                strategy_map=strategy_map,
                unmatched_span_policy=unmatched_span_policy,
                token=token,
                cfg=extra or None,
                sub_floor_span_policy=sub_floor_span_policy,
                sub_floor_notices=sub_floor_notices,
            )

        unsupported = False
        try:
            if kernel is None:
                out = [None if t is None else mask(t, None) for t in texts]
            else:
                from decoy_engine.execution.native._text_redact_kernel import CATALOG_VERSION

                rust_ids = requested_rust_ids(detector_ids)
                splice = load_splice_kernel()
                plan = (
                    plan_native_splice(detector_ids, strategy_map, unmatched_span_policy, token)
                    if splice is not None
                    else None
                )
                fpe_detectors = plan_native_fpe(detector_ids, strategy_map)
                # Fixed sub-batches bound the resident candidate lists, as in `native_text_redact`.
                for base in range(0, len(texts), _TEXT_REDACT_KERNEL_BATCH):
                    batch = texts[base : base + _TEXT_REDACT_KERNEL_BATCH]
                    # Both branches below hand the batch to the compiled span kernel.
                    _note_span_batch()
                    if plan is not None and splice is not None:
                        # Slice b: redact/passthrough configs splice in Rust; a declined cell runs
                        # the same Python splice as below.
                        out.extend(
                            splice_batch(
                                batch,
                                plan=plan,
                                splice=splice,
                                kernel=kernel,
                                detector_ids=detector_ids,
                                rust_ids=rust_ids,
                                fallback=mask,
                            )
                        )
                        continue
                    per_cell = kernel.text_redact_candidates(batch, rust_ids, CATALOG_VERSION)
                    cell_spans: list[list[Span]] = []
                    # Spans of kernel-eligible (ASCII-safe) cells only: a non-ASCII cell never
                    # reaches the compiled FF1 path, so its fpe spans stay on `_mask_span`.
                    native_cells: list[list[Span] | None] = []
                    for text, cands in zip(batch, per_cell, strict=True):
                        if text is None:
                            cell_spans.append([])
                            native_cells.append(None)
                        elif cands is None:
                            # Ineligible cell (non-ASCII or a 0x1c-0x1f control): full Python.
                            cell_spans.append(iter_spans(text, detector_ids, extra_spans=None))
                            native_cells.append(None)
                        else:
                            merged = merge_text_redact_spans(
                                text, detector_ids, rust_candidates=cands
                            )
                            cell_spans.append(merged)
                            native_cells.append(merged)
                    fpe_out = encrypt_spans(native_cells, fpe_detectors, mask_key)
                    for text, spans, native in zip(batch, cell_spans, native_cells, strict=True):
                        if text is None:
                            out.append(None)
                        elif native is not None and text and has_native_span(native, fpe_out):
                            # Slice c: native FF1 for the plain-digit spans, `_mask_span` for the rest.
                            out.append(
                                mask_cell_hybrid(
                                    text,
                                    native,
                                    fpe_out,
                                    mask_key,
                                    strategy_map=strategy_map,
                                    unmatched_span_policy=unmatched_span_policy,
                                    token=token,
                                    cfg=extra or None,
                                    sub_floor_span_policy=sub_floor_span_policy,
                                    sub_floor_notices=sub_floor_notices,
                                )
                            )
                        else:
                            out.append(mask(text, spans))
        except PipelineValidationError as exc:
            if exc.code != reasons.config.MASK_TEXT_MASK_STRATEGY_UNSUPPORTED:
                raise
            unsupported = True
        except FpeUnencryptableError as exc:
            raise text_mask_fail_closed_error(column) from exc
        if unsupported:
            # Raised after the catch closed, so no cause or context carries the span.
            raise text_mask_unsupported_pair_error(column)
        return pa.array(out, type=pa.string()), sub_floor_notices
    except BaseException:
        del mask_key
        raise


__all__ = [
    "SpanCallTally",
    "count_compiled_span_calls",
    "native_bucketize",
    "native_passthrough",
    "native_redact",
    "native_text_mask",
    "native_text_redact",
    "native_top_code",
    "native_truncate",
    "raw_nan_labels",
]
