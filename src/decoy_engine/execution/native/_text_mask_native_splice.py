"""C6b-ii slice b: route eligible `text_mask` cells through the compiled redact/passthrough splice.

Slice a moved span DETECTION into Rust but kept the per-span Python splice, which is where the
per-cell time goes. This module hands the splice itself to the companion for configs where every
span strategy is `redact` or `passthrough` and the unmatched policy is `redact` or `passthrough`.
Anything else (fpe, faker, date_shift spans, `replace_with_token`, a non-string token, an older
companion without the symbols, a non-ASCII cell) is declined and runs slice a's Python splice, so
output stays byte-identical to the oracle.

Two kernel calls, picked per config:
- every requested detector is one of the Rust-supported detectors: `text_mask_detect_splice` does
  detection, the oracle's merge, and the splice in one call per batch. Since the lookaround port
  all eleven built-in span detectors are Rust-supported, so this is the path for every built-in
  config now.
- otherwise (a span detector not in the Rust catalog is requested): detection and the merge stay
  in `merge_text_redact_spans`, which runs that detector in Python, and `text_mask_splice_spans`
  splices those RESOLVED MERGED spans. No built-in triggers this today; it is retained for a
  hypothetical future Python-only detector, so splicing raw Rust candidates can never miss a span.

Established methodology: no new detection or splice algorithm. The kernels reuse the detectors
from `text_redact.rs` (the `regex` crate for the lookaround-free eight, hand-written scanners for
the three lookaround ones) and the stable-sort plus leftmost-longest sweep of
`merge_text_redact_spans`; see `decoy-engine-native/src/text_mask.rs`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine._arrow_types import array_chunks, join_text_parts
from decoy_engine.contracts.label_text import is_utf8_text
from decoy_engine.detection._clipped_span import ClippedSpan
from decoy_engine.detection.detectors import _SPAN_DETECTORS, Span, iter_spans
from decoy_engine.execution.native._text_redact_kernel import (
    CATALOG_VERSION,
    SUPPORTED_IDS,
    TextRedactKernel,
    TextSpanSplice,
    companion_compat,
    merge_text_redact_spans,
    requested_rust_ids,
    splice_chunk,
)
from decoy_engine.transforms._text_mask_splice import warn_passthrough_unmatched
from decoy_engine.transforms.text_mask import DETECTOR_DEFAULTS

_SUPPORTED_SET = frozenset(SUPPORTED_IDS)
_NATIVE_STRATEGIES = frozenset({"redact", "passthrough"})
_NATIVE_POLICIES = frozenset({"redact", "passthrough"})

# The same logger object `text_mask.mask_cell_with_spans` warns on, so a native cell's
# passthrough warning is indistinguishable from the oracle's.
_TEXT_MASK_LOG = logging.getLogger("decoy_engine.transforms.text_mask")


@dataclass(frozen=True)
class SpliceKernel:
    """The two compiled splice entry points."""

    splice_spans: Callable[..., list[str | None]]
    detect_splice: Callable[..., list[str | None]]


def load_splice_kernel() -> SpliceKernel | None:
    """The checked legacy splice pair, or None (absent, older build or failed check) for slice a.

    Reads the one bound compatibility decision, so it never reopens the companion.
    """
    pair = companion_compat().legacy
    if pair is None:
        return None
    return SpliceKernel(splice_spans=pair[0], detect_splice=pair[1])


@dataclass(frozen=True)
class SplicePlan:
    """A config the native splice can reproduce, resolved once per call."""

    token: str
    passthrough_unmatched: bool
    verbatim: Mapping[str, bool]  # requested span detector id -> passthrough?
    # Set only when every requested detector is Rust-supported; then detection runs in the splice.
    rust_ids: tuple[str, ...] | None
    rust_verbatim: tuple[bool, ...]


def plan_native_splice(
    detector_ids: Sequence[str] | None,
    strategy_map: Mapping[str, str] | None,
    unmatched_span_policy: str,
    token: Any,
) -> SplicePlan | None:
    """Resolve the config, or None when any span strategy / policy needs the Python splice.

    `detector_ids=None` means every built-in detector (never `()`), so the strategy check covers
    the COMPLETE set first. Ids that are not span detectors emit no spans and are ignored, as
    `iter_spans` ignores them.
    """
    # A token with unpaired surrogates cannot cross to Rust; the oracle emits it verbatim,
    # so decline and let the Python splice reproduce that.
    if unmatched_span_policy not in _NATIVE_POLICIES or not is_utf8_text(token):
        return None
    effective: dict[str, str] = dict(DETECTOR_DEFAULTS)
    if strategy_map:
        effective.update(strategy_map)
    requested = list(_SPAN_DETECTORS) if detector_ids is None else list(detector_ids)
    relevant = [d for d in requested if d in _SPAN_DETECTORS]
    verbatim: dict[str, bool] = {}
    for det_id in relevant:
        strategy = effective.get(det_id, "redact")
        # A non-string strategy value (an unhashable list/dict, say) is unsupported config the
        # oracle validates; decline rather than crash the set-membership test.
        if not isinstance(strategy, str) or strategy not in _NATIVE_STRATEGIES:
            return None
        verbatim[det_id] = strategy == "passthrough"
    all_rust = all(d in _SUPPORTED_SET for d in relevant)
    return SplicePlan(
        token=token,
        passthrough_unmatched=unmatched_span_policy == "passthrough",
        verbatim=verbatim,
        rust_ids=tuple(relevant) if all_rust else None,
        rust_verbatim=tuple(verbatim[d] for d in relevant) if all_rust else (),
    )


def splice_batch(
    batch: Sequence[str | None],
    *,
    plan: SplicePlan,
    splice: SpliceKernel,
    kernel: TextRedactKernel,
    detector_ids: list[str] | None,
    rust_ids: list[str],
    fallback: Callable[[str, list[Span]], str],
) -> tuple[list[str | None], bool]:
    """Mask one batch as `(values, ran)`; a cell the kernel declines goes through `fallback`.

    `fallback(text, spans)` receives the resolved spans for that cell, built by the oracle's own
    path, so a declined cell is byte-identical to the oracle. `ran` is True when the kernel
    spliced at least one cell itself, counted before the fallback fills the declined ones.
    """
    if plan.rust_ids is not None:
        results = splice.detect_splice(
            batch,
            list(plan.rust_ids),
            list(plan.rust_verbatim),
            plan.token,
            plan.passthrough_unmatched,
            CATALOG_VERSION,
        )
        spans_for: list[list[Span] | None] = [None] * len(batch)
    else:
        per_cell = kernel.text_redact_candidates(batch, rust_ids, CATALOG_VERSION)
        spans_for = []
        tuples: list[list[tuple[int, int, bool]]] = []
        for text, cands in zip(batch, per_cell, strict=True):
            if text is None:
                spans_for.append(None)
                tuples.append([])
                continue
            spans = (
                iter_spans(text, detector_ids, extra_spans=None, keep_partial_tails=True)
                if cands is None
                else merge_text_redact_spans(
                    text, detector_ids, rust_candidates=cands, keep_partial_tails=True
                )
            )
            spans_for.append(spans)
            # A clipped tail is the redact token even where its detector is passthrough.
            tuples.append(
                [
                    (
                        s.start,
                        s.end,
                        plan.verbatim[s.detector_id] and not isinstance(s, ClippedSpan),
                    )
                    for s in spans
                ]
            )
        results = splice.splice_spans(batch, tuples, plan.token, plan.passthrough_unmatched)

    out: list[str | None] = []
    ran = False
    for text, res, cell_spans in zip(batch, results, spans_for, strict=True):
        if text is None:
            out.append(None)
        elif res is None:
            out.append(
                fallback(
                    text,
                    cell_spans
                    if cell_spans is not None
                    else iter_spans(text, detector_ids, keep_partial_tails=True),
                )
            )
        else:
            ran = True
            if text and plan.passthrough_unmatched:
                warn_passthrough_unmatched(_TEXT_MASK_LOG)
            out.append(res)
    return out, ran


def splice_text_mask(
    array: pa.Array | pa.ChunkedArray,
    *,
    entry: TextSpanSplice,
    plan: SplicePlan,
    fallback: Callable[[str], str],
) -> tuple[pa.Array | pa.ChunkedArray, bool]:
    """Mask a redact/passthrough config over the additive Arrow entry: `(values, ran)`.

    One outcome per requested detector and an independent gap outcome: a `passthrough` span keeps
    its text, a `redact` span becomes the token, and unmatched text follows the policy once per
    nonempty gap. A cell the entry declines is masked whole by `fallback`, the oracle path, which
    keeps its notices and warnings. Each cell the entry spliced emits the passthrough warning the
    oracle emits, counted from Arrow without a Python list. `plan.rust_ids` must be set.
    """
    assert plan.rust_ids is not None  # noqa: S101 - the caller checked the plan for the entry
    rust_ids = requested_rust_ids(list(plan.rust_ids))
    outs = [None if plan.verbatim[i] else plan.token for i in rust_ids]
    gap_out = None if plan.passthrough_unmatched else plan.token
    declined = 0

    def repair(text: str | None) -> str | None:
        nonlocal declined
        assert text is not None  # noqa: S101 - only a non-null cell is ever declined
        declined += bool(text)
        return fallback(text)

    pieces: list[pa.Array | pa.ChunkedArray] = []
    ran = False
    for chunk in array_chunks(array):
        ran = splice_chunk(entry, chunk, rust_ids, outs, repair, pieces, gap_out) or ran
        if plan.passthrough_unmatched:
            nonempty = pc.sum(pc.greater(pc.binary_length(chunk), 0)).as_py() or 0  # type: ignore[attr-defined, unused-ignore]
            for _ in range(nonempty - declined):
                warn_passthrough_unmatched(_TEXT_MASK_LOG)
            declined = 0
    if not pieces:
        return pa.array([], type=pa.string()), False
    return join_text_parts(pieces), ran


__all__ = [
    "SpliceKernel",
    "SplicePlan",
    "load_splice_kernel",
    "plan_native_splice",
    "splice_batch",
    "splice_text_mask",
]
