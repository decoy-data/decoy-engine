"""TEXT-REDACT-RUST-SPLICE S1b: the `splice_text_redact` helper over the additive Arrow entry.

Real-wheel tests (AT-1, AT-1b, AT-2, AT-3, AT-7, AT-9) skip on a companion without
`text_span_splice`. The fake-companion tests bind a pure-Python stand-in for the entry (same
wire: aligned `(values, mask)` pieces, null values on a declined or null row) so each invalid
answer, each boundary failure and each piece layout can be injected on its own. All text is
synthetic. No route calls the helper in this slice; every test calls it directly.
"""

from __future__ import annotations

import importlib
import sys
import types
from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine import _arrow_types
from decoy_engine.detection._clipped_span import ClippedSpan
from decoy_engine.detection.detectors import iter_spans
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.native import _kernels_scalar as ks
from decoy_engine.execution.native import _text_redact_kernel as trk
from decoy_engine.execution.native._text_redact_kernel import (
    CATALOG_VERSION,
    SPLICE_CONTRACT_VERSION,
    SUPPORTED_IDS,
    is_ascii_safe,
)
from tests.native._c6c_ii_support import (
    CORPUS,
    DETECTOR_SELECTIONS,
    ELIGIBLE_TEXTS,
    oracle_text_redact,
    python_raw_candidates,
)
from tests.native.text_splice._conversion_guard import ListConversions, watch_list_arrays

try:
    _REAL: Any = importlib.import_module("decoy_engine_native._kernel")
except Exception:  # companion absent
    _REAL = None

NEEDS_SPLICE = pytest.mark.skipif(
    _REAL is None or not hasattr(_REAL, "text_span_splice"),
    reason="companion without text_span_splice",
)

TOKEN = "<X>"
KAT_ROWS = ["a@b.com", "café", None]
TAILS_ROW = "555-867-5309 42 Oak Street"
PROBE_ROWS = [*KAT_ROWS, TAILS_ROW]  # the additive probe adds a phone + street


def splice(values: Any, **kw: Any) -> tuple[Any, bool]:
    """The helper under test, with the defaults every test shares."""
    kw.setdefault("detectors", None)
    kw.setdefault("token", TOKEN)
    kw.setdefault("label_token", False)
    return ks.splice_text_redact(values, **kw)


def as_list(values: Any) -> list[Any]:
    return values.to_pylist()


def strings(values: list[Any]) -> pa.Array:
    return pa.array(values, type=pa.string())


def spy_iter_spans(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every text the helper repairs through the oracle."""
    repaired: list[str] = []
    real_iter = ks.iter_spans

    def spy(text: str, ids: Any, **kw: Any) -> Any:
        repaired.append(text)
        return real_iter(text, ids, **kw)

    monkeypatch.setattr(ks, "iter_spans", spy)
    return repaired


# ── a pure-Python stand-in for the companion ──────────────────────────────────────────────


class FakeCompanion:
    """Binds a fake `_kernel` module whose additive entry follows the wire contract."""

    def __init__(
        self,
        *,
        rows_per_piece: int | None = None,
        additive: bool = True,
        answer: Callable[[list[tuple[pa.Array, pa.Array]], Any], Any] | None = None,
        raises: BaseException | None = None,
    ) -> None:
        self.rows_per_piece = rows_per_piece
        self.has_additive = additive
        self.answer = answer
        self.raises = raises
        self.additive_inputs: list[list[Any]] = []
        self.candidate_inputs: list[list[Any]] = []

    def candidates(self, values: Any, detector_ids: Any, catalog_version: Any) -> Any:
        self.candidate_inputs.append(list(values))
        out: list[Any] = []
        for text in values:
            if text is None or not is_ascii_safe(text):
                out.append(None)
                continue
            cell = []
            for det_id in detector_ids:
                for start, end in python_raw_candidates(text, det_id):
                    cell.append((SUPPORTED_IDS.index(det_id), start, end))
            out.append(cell)
        return out

    def additive(self, values: Any, **kw: Any) -> Any:
        rows = values.to_pylist()
        self.additive_inputs.append(rows)
        probe = rows in (PROBE_ROWS, [TAILS_ROW])  # the keep-tails probe, then the decline probe
        if self.raises is not None and not probe:
            raise self.raises
        mapping = dict(zip(kw["detector_ids"], kw["outs"], strict=True))
        out_values: list[str | None] = []
        mask: list[bool] = []
        for text in rows:
            if text is None:
                out_values.append(None)
                mask.append(False)
            elif not is_ascii_safe(text):
                out_values.append(None)
                mask.append(True)
            else:
                pieces, cursor = [], 0
                tails = kw.get("keep_partial_tails", False)
                whole = iter_spans(text, list(mapping), extra_spans=None, keep_partial_tails=True)
                if not tails and any(isinstance(s, ClippedSpan) for s in whole):
                    out_values.append(None)  # the real entry declines a partly overlapping cell
                    mask.append(True)
                    continue
                for span in iter_spans(
                    text, list(mapping), extra_spans=None, keep_partial_tails=tails
                ):
                    pieces += [text[cursor : span.start], mapping[span.detector_id]]
                    cursor = span.end
                out_values.append("".join([*pieces, text[cursor:]]))
                mask.append(False)
        step = (self.rows_per_piece if not probe else None) or max(len(rows), 1)
        pairs = [
            (strings(out_values[i : i + step]), pa.array(mask[i : i + step], type=pa.bool_()))
            for i in range(0, len(rows), step)
        ]
        if self.answer is not None and not probe:
            return self.answer(pairs, values)
        return pairs

    def install(self, mp: pytest.MonkeyPatch) -> FakeCompanion:
        attrs: dict[str, Any] = {
            "abi_version": lambda: "decoy-native-abi-5",
            "text_redact_catalog_version": lambda: CATALOG_VERSION,
            "text_redact_supported_ids": lambda: list(SUPPORTED_IDS),
            "text_redact_candidates": self.candidates,
        }
        if self.has_additive:
            attrs["text_span_splice"] = self.additive
            attrs["text_span_splice_contract_version"] = lambda: SPLICE_CONTRACT_VERSION
        pkg = types.ModuleType("decoy_engine_native")
        kernel = types.ModuleType("decoy_engine_native._kernel")
        for name, value in attrs.items():
            setattr(kernel, name, value)
        pkg._kernel = kernel  # type: ignore[attr-defined]
        mp.setitem(sys.modules, "decoy_engine_native", pkg)
        mp.setitem(sys.modules, "decoy_engine_native._kernel", kernel)
        return self


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Callable[..., FakeCompanion]:
    def make(**kw: Any) -> FakeCompanion:
        return FakeCompanion(**kw).install(monkeypatch)

    return make


def code_of(caught: pytest.ExceptionInfo[ExecutionError]) -> str:
    return str(caught.value.code)


# ── AT-1 / AT-2 / AT-3 / AT-7 on the real wheel ───────────────────────────────────────────


@NEEDS_SPLICE
@pytest.mark.parametrize("selection", [k for k, v in DETECTOR_SELECTIONS.items() if v != ()])
@pytest.mark.parametrize(
    ("token", "label"), [("[REDACTED]", False), ("<X>", False), ("[REDACTED]", True)]
)
def test_at1_parity_with_the_oracle(selection: str, token: str, label: bool) -> None:
    detectors = DETECTOR_SELECTIONS[selection]
    got, ran = splice(strings(CORPUS), detectors=detectors, token=token, label_token=label)
    want = oracle_text_redact(CORPUS, detectors=detectors, token=token, label_token=label)
    assert as_list(got) == want
    assert ran is True


@NEEDS_SPLICE
@pytest.mark.parametrize("text", ["12345-6789", "-2283038836", "1234567893 a@b.com"])
def test_at1_overlap_and_tie_cells_keep_the_oracle_label(text: str) -> None:
    for label in (False, True):
        got, _ = splice(strings([text]), label_token=label)
        assert as_list(got) == oracle_text_redact(
            [text], detectors=None, token=TOKEN, label_token=label
        )


@NEEDS_SPLICE
def test_at1_the_private_empty_selection_keeps_a_known_email_and_reports_false() -> None:
    values = ["mail a@b.com now", None, "café"]
    got, ran = splice(strings(values), detectors=())
    assert as_list(got) == values
    assert ran is False
    masked, ran_all = splice(strings(values), detectors=None)
    assert as_list(masked) == ["mail <X> now", None, "café"]
    assert ran_all is True


@NEEDS_SPLICE
def test_at1_every_built_in_label_is_the_oracle_label() -> None:
    got, _ = splice(strings(ELIGIBLE_TEXTS), label_token=True)
    assert as_list(got) == oracle_text_redact(
        ELIGIBLE_TEXTS, detectors=None, token=TOKEN, label_token=True
    )
    assert any("[REDACTED:email]" in (v or "") for v in as_list(got))


@NEEDS_SPLICE
def test_at1b_every_eligible_row_comes_from_rust_and_every_declined_row_from_python(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A discarded Rust result would still match the oracle bytes; the mark shows where each row
    came from. Marks go onto the real entry's output after the probe."""
    bound = ks.load_text_span_splice()
    assert bound is not None
    seen: list[list[Any]] = []

    def marking(values: Any, **kw: Any) -> Any:
        seen.append(values.to_pylist())
        join = pc.binary_join_element_wise  # type: ignore[attr-defined, unused-ignore]
        return [(join(v, "#M", ""), m) for v, m in bound(values, **kw)]

    monkeypatch.setattr(ks, "load_text_span_splice", lambda: marking)
    repaired = spy_iter_spans(monkeypatch)
    rows = list(CORPUS[:40])
    chunked = pa.chunked_array([strings(rows[:17]), strings(rows[17:])], type=pa.string())
    got, ran = splice(chunked)
    want = oracle_text_redact(rows, detectors=None, token=TOKEN)
    for row, text, expected in zip(as_list(got), rows, want, strict=True):
        if text is None:
            assert row is None
        elif is_ascii_safe(text):
            assert expected is not None
            assert row == expected + "#M"
        else:
            assert row == expected
    assert ran is True
    non_null = sorted(t for t in rows if t is not None)
    assert sorted(t for batch in seen for t in batch if t is not None) == non_null
    assert sorted(repaired) == sorted(t for t in non_null if not is_ascii_safe(t))


@NEEDS_SPLICE
@pytest.mark.parametrize(("rows", "batch"), [(300, 1), (300, 7), (70_000, 65_536), (70_000, None)])
def test_at2_batch_sizes_keep_bytes_and_validity(rows: int, batch: int | None) -> None:
    source = [CORPUS[i % len(CORPUS)] for i in range(rows)]
    step = batch or rows
    chunked = pa.chunked_array(
        [strings(source[i : i + step]) for i in range(0, rows, step)], type=pa.string()
    )
    got, _ = splice(chunked)
    assert as_list(got) == oracle_text_redact(source, detectors=None, token=TOKEN)


@NEEDS_SPLICE
def test_at2_rust_keeps_the_tail_when_asked_like_python() -> None:
    cell = "555-867-5309 42 Oak Street"
    ids, outs = ["us_phone", "street_address"], ["<P>", "<S>"]
    got = _raw_entry()(
        strings([cell]), detector_ids=ids, outs=outs, gap_out=None, keep_partial_tails=True
    )
    mapping = dict(zip(ids, outs, strict=True))
    pieces, cursor = [], 0
    for span in iter_spans(cell, ids, extra_spans=None, keep_partial_tails=True):
        pieces += [cell[cursor : span.start], mapping[span.detector_id]]
        cursor = span.end
    python = "".join([*pieces, cell[cursor:]])
    assert as_list(got[0][0]) == [python]
    assert python == "<P><S>"


@NEEDS_SPLICE
def test_at2_rust_declines_a_partial_overlap_without_the_flag() -> None:
    # Dropping the street span would leave its text in the output, so the cell goes to the oracle.
    cell = "555-867-5309 42 Oak Street"
    got = _raw_entry()(
        strings([cell]),
        detector_ids=["us_phone", "street_address"],
        outs=["<P>", "<S>"],
        gap_out=None,
        keep_partial_tails=False,
    )
    assert as_list(got[0][0]) == [None]
    assert got[0][1].to_pylist() == [True]


@NEEDS_SPLICE
@pytest.mark.parametrize("wide", [False, True])
def test_at3_input_shapes(wide: bool) -> None:
    kind = pa.large_string() if wide else pa.string()
    values = ["x a@b.com y", None, "", "café a@b.com", "z"]
    arr = pa.array(values, type=kind)
    want = oracle_text_redact(values, detectors=None, token=TOKEN)
    shapes = [
        (arr, want),
        (arr.slice(1, 3), want[1:4]),
        (pa.chunked_array([arr.slice(0, 2), arr.slice(2)], type=kind), want),
        (pa.chunked_array([arr.slice(0, 1), arr.slice(1, 0), arr.slice(1)], type=kind), want),
    ]
    for shape, expected in shapes:
        got, _ = splice(shape)
        assert as_list(got) == expected
        assert got.type == pa.string()


@NEEDS_SPLICE
def test_at3_zero_chunks_empty_and_all_null_inputs() -> None:
    for empty in (
        pa.chunked_array([], type=pa.string()),
        pa.array([], type=pa.string()),
        pa.chunked_array([pa.array([], type=pa.string())]),
    ):
        got, ran = splice(empty)
        assert len(got) == 0
        assert got.type == pa.string()
        assert ran is False
    got, ran = splice(strings([None, None]))
    assert as_list(got) == [None, None]
    assert ran is False


@NEEDS_SPLICE
def test_at3_non_string_input_keeps_python_stringification() -> None:
    for arr, want in (
        (pa.array([1, None, 23]), ["1", None, "23"]),
        (pa.array([1.5, None]), ["1.5", None]),
        (pa.array([True, False, None]), ["True", "False", None]),
    ):
        got, ran = splice(arr)
        assert as_list(got) == want
        assert ran is False


@NEEDS_SPLICE
def test_at3_a_surrogate_token_gives_plain_text_when_no_cell_matches() -> None:
    got, ran = splice(strings(["no pii here", None]), token="\ud800")
    assert as_list(got) == ["no pii here", None]
    assert ran is False


@NEEDS_SPLICE
def test_at3_label_mode_ignores_an_unusable_token_and_runs_on_rust() -> None:
    got, ran = splice(strings(["mail a@b.com"]), token="\ud800", label_token=True)
    assert as_list(got) == ["mail [REDACTED:email]"]
    assert ran is True


@NEEDS_SPLICE
def test_at7_controls_unicode_and_nulls_stay_in_order() -> None:
    rows = [
        "a@b.com\tend",
        None,
        "\x00 a@b.com",
        "naïve a@b.com",
        "a@b.com\x7f",
        "line a@b.com\r\n",
        "\x1c a@b.com",
        "日本 4111 1111 1111 1111",
        "",
        "ssn 123-45-6789",
    ]
    got, _ = splice(strings(rows))
    assert as_list(got) == oracle_text_redact(rows, detectors=None, token=TOKEN)


def _raw_entry(**overrides: Any) -> Callable[..., Any]:
    """The real entry with one argument replaced, as a bound-entry stand-in."""

    def entry(
        values: Any,
        *,
        detector_ids: Any,
        outs: Any,
        gap_out: Any,
        native_threads: Any = None,
        keep_partial_tails: Any = False,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "keep_partial_tails": keep_partial_tails,
            "detector_ids": list(detector_ids),
            "outs": list(outs),
            "gap_out": gap_out,
            "catalog_version": CATALOG_VERSION,
            "splice_contract_version": SPLICE_CONTRACT_VERSION,
        }
        kwargs.update(overrides)
        return _REAL.text_span_splice(values, **kwargs)

    return entry


class _IntSubclass(int):
    pass


@NEEDS_SPLICE
@pytest.mark.parametrize(
    ("arg", "value", "wanted"),
    [
        ("catalog_version", True, "text_splice_catalog_mismatch"),
        ("catalog_version", "2", "text_splice_catalog_mismatch"),
        ("catalog_version", _IntSubclass(CATALOG_VERSION), "text_splice_catalog_mismatch"),
        ("catalog_version", CATALOG_VERSION + 1, "text_splice_catalog_mismatch"),
        ("splice_contract_version", True, "text_splice_contract_mismatch"),
        ("splice_contract_version", "1", "text_splice_contract_mismatch"),
        (
            "splice_contract_version",
            _IntSubclass(SPLICE_CONTRACT_VERSION),
            "text_splice_contract_mismatch",
        ),
        ("splice_contract_version", 2, "text_splice_contract_mismatch"),
        ("detector_ids", ["SENTINEL-ID-9f3"], "text_splice_unknown_detector"),
    ],
)
def test_at6_a_wheel_refusal_after_the_probe_is_a_fixed_engine_error(
    monkeypatch: pytest.MonkeyPatch, arg: str, value: Any, wanted: str
) -> None:
    overrides: dict[str, Any] = {arg: value}
    if arg == "detector_ids":
        overrides["outs"] = [TOKEN]
    monkeypatch.setattr(ks, "load_text_span_splice", lambda: _raw_entry(**overrides))
    with pytest.raises(ExecutionError) as caught:
        splice(strings(["a@b.com"]))
    assert code_of(caught) == wanted
    assert "SENTINEL" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


# ── the helper on a fake companion ────────────────────────────────────────────────────────


def test_a_missing_companion_runs_the_oracle_and_reports_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "decoy_engine_native", None)
    got, ran = splice(strings(["mail a@b.com now", None]))
    assert as_list(got) == ["mail <X> now", None]
    assert ran is False


def test_e1b_candidates_without_the_entry_keep_oracle_bytes_and_report_false(
    fake: Callable[..., FakeCompanion],
) -> None:
    comp = fake(additive=False)
    got, ran = splice(strings(["mail a@b.com now", None, "café a@b.com"]))
    assert as_list(got) == ["mail <X> now", None, "café <X>"]
    assert ran is False
    assert comp.additive_inputs == []
    assert comp.candidate_inputs


def test_the_entry_serves_the_helper_and_credits_the_splice(
    fake: Callable[..., FakeCompanion],
) -> None:
    comp = fake()
    got, ran = splice(strings(["mail a@b.com now", None, "café a@b.com"]))
    assert as_list(got) == ["mail <X> now", None, "café <X>"]
    assert ran is True
    assert comp.candidate_inputs == [KAT_ROWS]  # the probe only: the job never used candidates
    assert comp.additive_inputs[-1] == ["mail a@b.com now", None, "café a@b.com"]


def test_all_declined_rows_earn_no_splice_credit(fake: Callable[..., FakeCompanion]) -> None:
    fake()
    got, ran = splice(strings(["café a@b.com", None]))
    assert as_list(got) == ["café <X>", None]
    assert ran is False


def test_a_multi_piece_answer_is_assembled_in_order(fake: Callable[..., FakeCompanion]) -> None:
    fake(rows_per_piece=2)
    rows = [f"row {i} a{i}@b.com" if i % 3 else None for i in range(11)]
    got, ran = splice(strings(rows))
    assert as_list(got) == oracle_text_redact(rows, detectors=None, token=TOKEN)
    assert ran is True


def test_at3_an_expanding_run_stays_in_chunks_under_a_reduced_ceiling(
    fake: Callable[..., FakeCompanion], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", 120)
    fake(rows_per_piece=3)
    token = "T" * 30
    rows = ["a@b.com" if i % 4 else "café a@b.com" for i in range(12)]
    got, _ = splice(strings(rows), token=token)
    assert as_list(got) == oracle_text_redact(rows, detectors=None, token=token)
    assert isinstance(got, pa.ChunkedArray)
    assert all(sum(len(v.encode()) for v in chunk.to_pylist() if v) <= 120 for chunk in got.chunks)


def test_at3_chunks_that_fit_alone_but_not_together_stay_chunked(
    fake: Callable[..., FakeCompanion], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", 100)
    fake()
    parts = [strings(["a@b.com"] * 4), strings(["a@b.com", None, "café a@b.com"])]
    token = "T" * 20
    got, _ = splice(pa.chunked_array(parts, type=pa.string()), token=token)
    rows = [v for p in parts for v in p.to_pylist()]
    assert as_list(got) == oracle_text_redact(rows, detectors=None, token=token)
    assert isinstance(got, pa.ChunkedArray)
    assert got.num_chunks > 1


def test_m10_every_input_chunk_is_processed(fake: Callable[..., FakeCompanion]) -> None:
    comp = fake()
    parts = [strings(["a@b.com"]), strings(["c@d.org", None]), strings(["e@f.net"])]
    got, _ = splice(pa.chunked_array(parts, type=pa.string()))
    assert as_list(got) == [TOKEN, TOKEN, None, TOKEN]
    assert len(comp.additive_inputs) == 5  # the two probes plus one call per chunk


# ── AT-3 invalid output ───────────────────────────────────────────────────────────────────


def _on_first(
    build: Callable[[pa.Array, pa.Array], Any],
) -> Callable[[list[tuple[pa.Array, pa.Array]], Any], Any]:
    def answer(pairs: list[tuple[pa.Array, pa.Array]], _values: Any) -> Any:
        return [build(*pairs[0]), *pairs[1:]]

    return answer


INVALID: dict[str, Callable[[list[tuple[pa.Array, pa.Array]], Any], Any]] = {
    "not_a_list": lambda pairs, v: tuple(pairs),
    "pair_not_a_tuple": lambda pairs, v: [list(pairs[0])],
    "pair_of_three": lambda pairs, v: [(*pairs[0], 1)],
    "no_pieces": lambda pairs, v: [],
    "extra_piece": lambda pairs, v: [*pairs, pairs[0]],
    "empty_piece": lambda pairs, v: [(strings([]), pa.array([], type=pa.bool_())), *pairs],
    "values_not_an_array": _on_first(lambda a, m: (a.to_pylist(), m)),
    "values_wrong_type": _on_first(lambda a, m: (a.cast(pa.large_string()), m)),
    "values_short": _on_first(lambda a, m: (a.slice(0, len(a) - 1), m)),
    "mask_not_boolean": _on_first(lambda a, m: (a, m.cast(pa.int8()))),
    "mask_short": _on_first(lambda a, m: (a, m.slice(0, len(m) - 1))),
    "mask_with_null": _on_first(
        lambda a, m: (a, pa.array([None, *m.to_pylist()[1:]], type=pa.bool_()))
    ),
    "true_on_null_input": _on_first(lambda a, m: (a, pa.array([True] * len(m), type=pa.bool_()))),
    "unexpected_null_output": _on_first(lambda a, m: (strings([None] * len(a)), m)),
    "missing_required_null": _on_first(lambda a, m: (strings(["kept"] * len(a)), m)),
}


@pytest.mark.parametrize("name", list(INVALID))
def test_at3_every_invalid_answer_raises_the_fixed_output_error(
    fake: Callable[..., FakeCompanion], name: str
) -> None:
    fake(answer=INVALID[name])
    with pytest.raises(ExecutionError) as caught:
        splice(strings(["x a@b.com", None, "café"]))
    assert code_of(caught) == "text_splice_output_invalid"
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_at3_a_bad_final_null_position_after_the_scatter_is_refused(
    fake: Callable[..., FakeCompanion], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake()
    monkeypatch.setattr(
        trk, "scatter_text", lambda source, mask, replacement: strings(["wrong"] * len(source))
    )
    with pytest.raises(ExecutionError) as caught:
        splice(strings(["x a@b.com", None, "café"]))
    assert code_of(caught) == "text_splice_output_invalid"


def test_m3_a_declined_replacement_lands_on_its_own_row(
    fake: Callable[..., FakeCompanion],
) -> None:
    fake()
    rows = ["café a@b.com", "a@b.com", "naïve 123-45-6789", None, "x a@b.com"]
    got, _ = splice(strings(rows))
    assert as_list(got) == oracle_text_redact(rows, detectors=None, token=TOKEN)


# ── boundary failures ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (ValueError("text_splice_unsupported_type: detail"), "text_splice_unsupported_type"),
        (ValueError("text_splice_catalog_mismatch: detail"), "text_splice_catalog_mismatch"),
        (ValueError("text_splice_contract_mismatch: detail"), "text_splice_contract_mismatch"),
        (ValueError("text_splice_unknown_detector: detail"), "text_splice_unknown_detector"),
        (ValueError("text_splice_output_invalid: detail"), "text_splice_output_invalid"),
        (ValueError("something else entirely"), "text_splice_output_invalid"),
        (RuntimeError("boom"), "text_splice_output_invalid"),
    ],
)
def test_at6_a_boundary_failure_is_translated_and_never_retried_on_python(
    fake: Callable[..., FakeCompanion], raw: BaseException, code: str
) -> None:
    comp = fake(raises=raw)
    assert ks.load_text_span_splice() is not None  # bind the probe first
    probes = len(comp.candidate_inputs)
    with pytest.raises(ExecutionError) as caught:
        splice(strings(["mail a@b.com now"]))
    assert code_of(caught) == code
    assert comp.candidate_inputs[probes:] == []  # no retry on the candidates path (M4)


def test_at7_an_unknown_exception_text_never_reaches_the_engine_error(
    fake: Callable[..., FakeCompanion], caplog: pytest.LogCaptureFixture
) -> None:
    sentinel = "SENTINEL-CELL-VALUE-77"
    fake(raises=RuntimeError(f"failed on {sentinel}"))
    with caplog.at_level("DEBUG"), pytest.raises(ExecutionError) as caught:
        splice(strings([f"{sentinel} a@b.com"]))
    assert sentinel not in str(caught.value)
    assert sentinel not in repr(caught.value)
    assert sentinel not in caplog.text
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_at7_a_known_code_with_data_in_its_detail_keeps_only_the_fixed_text(
    fake: Callable[..., FakeCompanion],
) -> None:
    sentinel = "SENTINEL-DETAIL-31"
    fake(raises=ValueError(f"text_splice_unsupported_type: got {sentinel}"))
    with pytest.raises(ExecutionError) as caught:
        splice(strings(["a@b.com"]))
    assert sentinel not in str(caught.value)
    assert caught.value.message


# ── E1b: the Python guard for wheels older than S0 ────────────────────────────────────────


def test_e1b_the_python_guard_keeps_an_oversized_cell_from_the_candidates_kernel(
    fake: Callable[..., FakeCompanion], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trk, "DETECTOR_OFFSET_LIMIT", 64)
    comp = fake(additive=False)
    oversized = "a" * 60 + "@b.com"
    rows = [oversized, None, "a@b.com"]
    got, ran = splice(pa.array(rows, type=pa.large_string()))
    assert as_list(got) == oracle_text_redact(rows, detectors=None, token=TOKEN)
    assert ran is False
    sent = [t for batch in comp.candidate_inputs for t in batch if t is not None]
    assert oversized not in sent
    assert "a@b.com" in sent


def test_e1b_an_oversized_cell_alone_gives_false_splice_evidence(
    fake: Callable[..., FakeCompanion], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trk, "DETECTOR_OFFSET_LIMIT", 64)
    fake(additive=False)
    got, ran = splice(pa.array(["a" * 60 + "@b.com"], type=pa.large_string()))
    assert as_list(got) == [TOKEN]
    assert ran is False


def test_the_limit_is_read_at_call_time_so_a_short_cell_is_never_set_aside(
    fake: Callable[..., FakeCompanion],
) -> None:
    comp = fake(additive=False)
    splice(strings(["a@b.com"]))
    assert ["a@b.com"] in comp.candidate_inputs


# ── conversion guard (AT-9, the helper half) ──────────────────────────────────────────────


@NEEDS_SPLICE
def test_at9_an_all_eligible_call_makes_no_python_list_conversion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ks.load_text_span_splice() is not None  # probe before the measured call
    repaired = spy_iter_spans(monkeypatch)
    real_array = pa.array  # the unwatched constructor, for building the input
    built = watch_list_arrays(monkeypatch)
    source = real_array(["mail a@b.com now", None, "plain"] * 100, type=pa.string())
    with ListConversions() as conversions:
        got, ran = splice(source)
    assert ran is True
    assert (repaired, built, conversions.calls) == ([], [], 0)
    assert len(got) == 300
