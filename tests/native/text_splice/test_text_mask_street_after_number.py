"""QA-MASK-5: no text matched by a detector survives text_mask when two spans partly overlap.

Same defect as QA-MASK-2: a street match can start inside the tail of a phone number or SSN, and
the sweep dropped the street span whole. text_mask now keeps the uncovered tail of such a span and
gives it the redact token, never a format strategy (FPE keys on a whole matched value). Whole
spans keep their configured strategy. All text is made up.

The route tests run on every node: with the companion they exercise the Rust path (which declines a
partly overlapping cell to the oracle), without it they run the oracle alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.detection._clipped_span import ClippedSpan
from decoy_engine.detection.detectors import SPAN_DETECTOR_IDS, Span, iter_spans
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native import _text_mask_native_fpe as nfpe
from decoy_engine.execution.native import _text_redact_kernel as trk
from decoy_engine.transforms import text_mask as tm
from tests.native._chunked_entry_support import force_whole_oracle
from tests.native.text_splice.test_text_mask_routes import DRIVERS, ROUTES
from tests.native.text_splice.test_text_redact_street_after_number import (
    ALL,
    LEAKED_BEFORE,
    LEFTOVERS,
    UNCHANGED,
)

KEY = bytes(range(32))
TOKEN = "<X>"
ALL_REDACT = {
    "per_detector_strategy": dict.fromkeys(sorted(SPAN_DETECTOR_IDS), "redact"),
    "unmatched_span_policy": "passthrough",
    "token": TOKEN,
}
# Default strategies: phone and SSN are FPE, the street is redact. Sub-floor spans are redacted.
DEFAULT_STRATEGIES = {
    "unmatched_span_policy": "passthrough",
    "token": TOKEN,
    "sub_floor_span": "redact",
}
SYNTHETIC_SUB_FLOOR = {**DEFAULT_STRATEGIES, "sub_floor_span": "synthetic"}
HYBRID = {
    **DEFAULT_STRATEGIES,
    "per_detector_strategy": {"ssn": "redact", "us_phone": "fpe", "street_address": "redact"},
}
SOURCE_DIGITS = ("555-867-5309", "5558675309", "555 867 5309", "123-45-6789")
LETTERS = ("Oak", "Street", " St")


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    force_whole_oracle(monkeypatch)


# AT-1 and AT-4: every route, every strategy family.


@pytest.mark.parametrize("route", ROUTES)
def test_all_redact_matches_the_text_redact_vectors_on_every_route(
    route: str, tmp_path: Path
) -> None:
    out = DRIVERS[route](tmp_path, [[t for t, _ in ALL]], ALL_REDACT)
    assert out.values == [o for _, o in ALL]
    for value in out.values:
        assert not any(word in value for word in LEFTOVERS)


@pytest.mark.parametrize(
    "cfg", [DEFAULT_STRATEGIES, SYNTHETIC_SUB_FLOOR, HYBRID], ids=["fpe", "synthetic", "hybrid"]
)
@pytest.mark.parametrize("route", ROUTES)
def test_format_strategies_leave_no_street_phone_or_ssn_text(
    route: str, cfg: dict[str, Any], tmp_path: Path
) -> None:
    cells = [t for t, _ in LEAKED_BEFORE]
    out = DRIVERS[route](tmp_path, [cells], cfg)
    for source, value in zip(cells, out.values, strict=True):
        assert TOKEN in value, source
        assert not any(word in value for word in LETTERS), source
        assert not any(digits in value for digits in SOURCE_DIGITS), source


@pytest.mark.parametrize(
    "cfg", [ALL_REDACT, DEFAULT_STRATEGIES, HYBRID], ids=["redact", "fpe", "hy"]
)
@pytest.mark.parametrize("batches", [[1], [7], [None]], ids=["rows1", "rows7", "all"])
def test_every_route_agrees_with_the_oracle_at_every_batch_size(
    batches: list[int | None], cfg: dict[str, Any], tmp_path: Path
) -> None:
    cells = [t for t, _ in ALL]
    size = batches[0] or len(cells)
    split = [cells[i : i + size] for i in range(0, len(cells), size)]
    redact_only = "sub_floor_span" not in cfg
    # A keyless oracle call cannot match a route's own derived key, so the FPE configs compare
    # each route with itself on one whole batch; the fixed-key oracle comparison is below.
    want = [
        tm.mask_cell(
            c,
            KEY,
            strategy_map=cfg.get("per_detector_strategy"),
            unmatched_span_policy=cfg["unmatched_span_policy"],
            token=TOKEN,
        )
        for c in cells
    ]
    for route in ROUTES:
        got = DRIVERS[route](tmp_path, split, cfg).values
        ref = want if redact_only else DRIVERS[route](tmp_path, [cells], cfg).values
        assert got == ref, route


# The direct kernel modes, with the batch and thread knobs.


def _direct(mode: str, monkeypatch: pytest.MonkeyPatch, cells: list[str], **kw: Any) -> list[Any]:
    if mode == "arrow" and ks.load_text_span_splice() is None:
        pytest.skip("no compatible companion splice entry on this node")
    if mode == "legacy" and ks.load_splice_kernel() is None:
        pytest.skip("no compatible companion legacy splice on this node")
    if mode in ("python", "candidates"):
        monkeypatch.setattr(ks, "load_text_span_splice", lambda: None)
    if mode in ("python", "candidates"):
        monkeypatch.setattr(ks, "load_splice_kernel", lambda: None)
    if mode == "legacy":
        monkeypatch.setattr(ks, "load_text_span_splice", lambda: None)
    if mode == "python":
        monkeypatch.setattr(ks, "load_text_redact_kernel", lambda: None)
    values, _notices, _ran = ks.native_text_mask(
        pa.array(cells, type=pa.string()),
        mask_key=KEY,
        column="s",
        detectors=None,
        per_detector_strategy=kw.get("strategies"),
        unmatched_span_policy="passthrough",
        token=TOKEN,
        date_shift_bounds=(),
        sub_floor_span_policy="redact",
    )
    return values.to_pylist()


@pytest.mark.parametrize("batch", [1, 7, None], ids=["batch1", "batch7", "default"])
@pytest.mark.parametrize("mode", ["python", "candidates", "legacy", "arrow"])
@pytest.mark.parametrize(
    "strategies", [ALL_REDACT["per_detector_strategy"], None], ids=["redact", "default"]
)
def test_the_scalar_kernels_agree_with_the_oracle_in_every_companion_mode(
    mode: str,
    batch: int | None,
    strategies: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cells = [t for t, _ in ALL]
    if batch is not None:
        monkeypatch.setattr(ks, "_TEXT_REDACT_KERNEL_BATCH", batch)
        monkeypatch.setattr(trk, "_TEXT_REDACT_KERNEL_BATCH", batch)
    want = [
        tm.mask_cell(
            c,
            KEY,
            strategy_map=strategies,
            unmatched_span_policy="passthrough",
            token=TOKEN,
            sub_floor_span_policy="redact",
        )
        for c in cells
    ]
    assert _direct(mode, monkeypatch, cells, strategies=strategies) == want


@pytest.mark.parametrize("threads", [1, 4])
def test_the_splice_entry_declines_a_partly_overlapping_cell_on_any_thread_count(
    threads: int,
) -> None:
    entry = ks.load_text_span_splice()
    if entry is None:
        pytest.skip("no compatible companion splice entry on this node")
    cells = [t for t, _ in ALL]
    [(values, declined)] = entry(
        pa.array(cells, type=pa.string()),
        detector_ids=["us_phone", "ssn", "street_address"],
        outs=[TOKEN, TOKEN, TOKEN],
        gap_out=None,
        native_threads=threads,
        keep_partial_tails=False,
    )
    partial = {
        c: bool(iter_spans(c, ["us_phone", "ssn", "street_address"], keep_partial_tails=True))
        and any(
            type(s) is ClippedSpan
            for s in iter_spans(c, ["us_phone", "ssn", "street_address"], keep_partial_tails=True)
        )
        for c in cells
    }
    assert declined.to_pylist() == [partial[c] for c in cells]
    for cell, text, flag in zip(cells, values.to_pylist(), declined.to_pylist(), strict=True):
        assert (text is None) == flag, cell


# AT-2: a clipped tail is the redact token, never a format strategy.


def test_a_clipped_tail_never_reaches_the_fpe_strategy(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    real = tm._mask_fpe

    def spy(matched: str, *args: Any, **kw: Any) -> str:
        seen.append(matched)
        return real(matched, *args, **kw)

    monkeypatch.setattr(tm, "_mask_fpe", spy)
    out = tm.mask_cell(
        "555-867-5309 42 Oak Street",
        KEY,
        token=TOKEN,
        unmatched_span_policy="passthrough",
        sub_floor_span_policy="redact",
    )
    assert seen == ["555-867-5309"]
    assert out.endswith(TOKEN) and "Oak" not in out


def test_the_clipped_tail_is_the_token_even_when_its_detector_is_passthrough() -> None:
    cfg = {"us_phone": "redact", "street_address": "passthrough"}
    out = tm.mask_cell(
        "555-867-5309 42 Oak Street",
        KEY,
        strategy_map=cfg,
        token=TOKEN,
        unmatched_span_policy="passthrough",
    )
    assert out == "<X><X>"
    whole = tm.mask_cell(
        "a@b.com at 42 Oak Street",
        KEY,
        strategy_map=cfg,
        token=TOKEN,
        unmatched_span_policy="passthrough",
    )
    assert whole == "<X> at 42 Oak Street"  # a whole span keeps its configured strategy


def test_the_native_fpe_batch_is_never_handed_a_clipped_tail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[list[str]] = []

    def fake(texts: Any, **_kw: Any) -> Any:
        sent.append(texts.to_pylist())
        return texts, []

    monkeypatch.setattr(nfpe, "load_fpe_batch", lambda: fake)
    spans = [
        Span("us_phone", 0, 12, "555-867-5309"),
        ClippedSpan("us_zip", 12, 17, "12345"),
    ]
    nfpe.encrypt_spans([spans], frozenset({"us_phone", "us_zip"}), KEY)
    assert sent == [["555-867-5309"]]


def test_a_clipped_span_equals_the_plain_span_with_the_same_fields() -> None:
    assert ClippedSpan("a", 1, 2, "x") == Span("a", 1, 2, "x")
    assert Span("a", 1, 2, "x") == ClippedSpan("a", 1, 2, "x")
    assert hash(ClippedSpan("a", 1, 2, "x")) == hash(Span("a", 1, 2, "x"))


# AT-3: rows with no partial overlap are what origin/main produced.

# Default-config FPE outputs recorded from origin/main (d58046026) for rows with no partial overlap.
MAIN_FPE_VECTORS = [
    ("call 555-867-5309 now", "call 047-511-4524 now"),
    ("ssn 123-45-6789 ok", "ssn 470-85-5862 ok"),
    ("card 4111 1111 1111 1111 end", "card 9835 9872 0720 6335 end"),
    ("visit 42 Oak Street today", "visit <X> today"),
]


@pytest.mark.parametrize(("text", "want"), UNCHANGED, ids=[u[0] for u in UNCHANGED])
def test_rows_without_a_partial_overlap_keep_their_redact_output(text: str, want: str) -> None:
    got = tm.mask_cell(
        text,
        KEY,
        strategy_map=ALL_REDACT["per_detector_strategy"],
        token=TOKEN,
        unmatched_span_policy="passthrough",
    )
    assert got == want


@pytest.mark.parametrize(("text", "want"), MAIN_FPE_VECTORS, ids=[v[0] for v in MAIN_FPE_VECTORS])
def test_rows_without_a_partial_overlap_keep_their_fpe_output_from_main(
    text: str, want: str
) -> None:
    got = tm.mask_cell(
        text,
        KEY,
        token=TOKEN,
        unmatched_span_policy="passthrough",
        sub_floor_span_policy="redact",
    )
    assert got == want
