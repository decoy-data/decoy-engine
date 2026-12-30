"""The bulk own-value answer for plain text equals `own_value_rows` on every pair.

`own_value_rows` is the one definition. The bulk path may answer only where it is proven equal,
so these tests compare the two over generated pairs. Synthetic values only.
"""

from __future__ import annotations

import random

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine.generation.pool import _own_text as own_text
from decoy_engine.generation.pool._own_value import SlotSet, _own_now
from decoy_engine.internal.own_value import fold_text, own_value_rows

PAIRS = 120_000

# Pieces that stress the gate: letter case, Turkish and German letters, combining marks, full-width
# digits, spaces, zero-width characters, signs, exponents, number words, leading zeros.
_PIECES = [
    "a",
    "A",
    "b",
    "z",
    "e",
    "E",
    "i",
    "I",
    "n",
    "N",
    "f",
    "F",
    "t",
    "y",
    "x",
    "k",
    "0",
    "1",
    "7",
    "00",
    "007",
    "1e5",
    "e",
    "+",
    "-",
    ".",
    "_",
    "1_0",
    " ",
    "  ",
    "\t",
    "\n",
    "\x00",
    "\x1c",
    "\x7f",
    "\u0130",
    "\u0131",
    "\u00df",
    "SS",
    "ss",
    "\u00e9",
    "e\u0301",
    "\uff11",
    "\uff21",
    "\u200b",
    "\u00a0",
    "\u2003",
    "nan",
    "NaN",
    "inf",
    "-inf",
    "+Infinity",
    "infinity",
    "1e",
    "e5",
    ".5",
    "5.",
    "0x10",
    "\u0663",
]
_WORDS = ["Anne", "anne", "ANNE", "Smith", "smith", "SMITH", "x1", "pgmark1_fn", "a b", "A B"]


def _text(rng: random.Random) -> str:
    pick = rng.random()
    if pick < 0.5:
        return "".join(rng.choice(_PIECES) for _ in range(rng.randint(0, 5)))
    if pick < 0.9:
        return rng.choice(_WORDS) + "".join(rng.choice(_PIECES) for _ in range(rng.randint(0, 2)))
    return rng.choice(_WORDS) * rng.randint(1, 3000)  # very long text


def _variant(rng: random.Random, text: str) -> str:
    return rng.choice(
        [
            text,
            text.upper(),
            text.lower(),
            text.swapcase(),
            " " + text,
            text + " ",
            text.replace(" ", "  "),
            text + "\u200b",
            text.replace("a", "\u00e1"),
        ]
    )


def _case(seed: int, rows: int) -> tuple[pa.Array, SlotSet, np.ndarray]:
    rng = random.Random(seed)
    pool = [_text(rng) for _ in range(rows // 20)] + _WORDS
    source = [
        _variant(rng, rng.choice(pool)) if rng.random() < 0.5 else _text(rng) for _ in range(rows)
    ]
    slots = np.array([rng.randrange(len(pool)) for _ in range(rows)], dtype=np.int64)
    # Make a share of the rows the same text under another case or spacing, so own rows exist.
    for i in range(0, rows, 3):
        source[i] = _variant(rng, pool[slots[i]])
    values = SlotSet.of(pd.Series(np.array(pool, dtype=object)))
    return pa.array(source, pa.string()), values, slots


def _bulk_rows(source: pa.Array, values: SlotSet, slots: np.ndarray) -> np.ndarray:
    """`_own_now` without groups: the answer the draw uses."""
    return _own_now(source, None, values, slots)


def _differences(source: pa.Array, values: SlotSet, slots: np.ndarray) -> int:
    got = _bulk_rows(source, values, slots)
    want = np.asarray(own_value_rows(source, values.take(slots)), dtype=bool)
    return int((got != want).sum())


def _set(*names: str) -> SlotSet:
    return SlotSet.of(pd.Series(np.array(names, dtype=object)))


def test_bulk_answer_equals_own_value_rows_over_generated_pairs() -> None:
    source, values, slots = _case(11, PAIRS)
    want = np.asarray(own_value_rows(source, values.take(slots)), dtype=bool)
    assert 1000 < int(want.sum()) < PAIRS  # both answers occur
    assert _differences(source, values, slots) == 0


def test_bulk_path_answers_most_plain_rows_itself() -> None:
    source, values, slots = _case(12, 20_000)
    bulk = values.own_text(source, slots)
    assert bulk is not None
    assert 0 < bulk[1].size < len(source)


def test_plain_gate_only_admits_texts_the_fold_reduces_to_lower_case() -> None:
    rng = random.Random(5)
    texts = [_text(rng) for _ in range(30_000)]
    rows, lowered = own_text.plain_rows(pa.array(texts, pa.string()))
    assert 0 < len(rows) < len(texts)
    for row, low in zip(rows.tolist(), lowered.to_pylist(), strict=True):
        text = texts[row]
        assert low == fold_text(text) == text.lower()
        with pytest.raises(ValueError):
            float(text)


def test_arrow_lower_equals_casefold_on_all_ascii() -> None:
    every = [chr(c) for c in range(128)]
    lowered = pc.ascii_lower(pa.array(every, pa.string())).to_pylist()
    assert lowered == [c.casefold() for c in every]


def test_other_sources_take_the_slow_path() -> None:
    values = _set("Ann", "Bob")
    slots = np.array([0, 1], dtype=np.int64)
    assert values.own_text(pa.array(["ann", None], pa.string()), slots) is None
    assert values.own_text(pa.array([1, 2]), slots) is None
    chunked = pa.chunked_array([pa.array(["ann"]), pa.array(["bob"])])
    assert values.own_text(chunked, slots) is None
    assert values.own_text(pd.Series(["ann", "bob"]), slots) is None
    assert _bulk_rows(pd.Series(["ann", "zed"], dtype=object), values, slots).tolist() == [
        True,
        False,
    ]


def test_a_source_with_no_plain_row_is_not_looked_up(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _set("Ann", "Bob")
    slots = np.array([0, 1], dtype=np.int64)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no key array may be built")

    monkeypatch.setattr(own_text, "_drawn_keys", boom)
    assert values.own_text(pa.array(["12", " x"], pa.string()), slots) is None


@pytest.mark.parametrize("kind", [pa.string(), pa.large_string()])
def test_a_sliced_source_with_an_offset_gives_the_whole_column_answer(kind: pa.DataType) -> None:
    values = _set("Ann", "Bob", "Cy")
    whole = pa.array(["zz1x", "ANN", "bob", "cy ", "Cy", "pgmark_a"], kind)
    for start in range(len(whole)):
        sliced = whole.slice(start)
        slots = np.arange(len(sliced), dtype=np.int64) % 3
        want = np.asarray(own_value_rows(sliced, values.take(slots)), dtype=bool)
        assert _bulk_rows(sliced, values, slots).tolist() == want.tolist()


def test_duplicate_slots_and_a_number_key_before_the_matching_text_key() -> None:
    values = _set("12", "Ann", "Ann ", "7", "Bob")  # "Ann" and "Ann " share a key
    source = pa.array(["ann", "ANN", "bob", "12", "x7", "ann"], pa.string())
    slots = np.array([1, 2, 4, 0, 3, 4], dtype=np.int64)
    got = _bulk_rows(source, values, slots).tolist()
    assert got == np.asarray(own_value_rows(source, values.take(slots))).tolist()
    assert got[:3] == [True, True, True] and got[5] is False
    assert _differences(source, values, np.array([0, 0, 0, 0, 0, 0])) == 0


def test_a_key_set_arrow_cannot_hold_goes_to_the_old_path(monkeypatch: pytest.MonkeyPatch) -> None:
    values = _set("Ann", "Bob", "Cy")
    source = pa.array(["ann", "zed", "cy"], pa.string())
    slots = np.array([0, 1, 2], dtype=np.int64)
    assert values.own_text(source, slots) is not None
    for failure in (pa.ArrowCapacityError("full"), UnicodeEncodeError("utf-8", "x", 0, 1, "s")):

        def refuse(*_args: object, _failure: Exception = failure, **_kwargs: object) -> None:
            raise _failure

        monkeypatch.setattr(own_text, "_drawn_keys", refuse)
        assert values.own_text(source, slots) is None
        assert _bulk_rows(source, values, slots).tolist() == [True, False, True]
        monkeypatch.undo()


def test_an_arrow_build_without_regular_expressions_takes_the_slow_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(own_text.pc, "match_substring_regex", raising=False)
    assert own_text.own_text_rows(pa.array(["anna", "bert"]), ("anna",), np.array([0, 0])) is None


def test_a_wrong_bulk_answer_turns_the_comparison_red(monkeypatch: pytest.MonkeyPatch) -> None:
    source, values, slots = _case(13, 5_000)
    assert _differences(source, values, slots) == 0
    real = own_text.plain_rows

    def everyone(text: pa.Array) -> tuple[np.ndarray, pa.Array]:
        return np.arange(len(text)), pc.ascii_lower(text)

    monkeypatch.setattr(own_text, "plain_rows", everyone)
    assert _differences(source, values, slots) > 0
    monkeypatch.setattr(own_text, "plain_rows", real)
    assert _differences(source, values, slots) == 0


def test_a_text_key_the_pool_cannot_encode_does_not_fail_cache_admission() -> None:
    from decoy_engine.generation.pool import PoolCache
    from tests.unit.generation.pool.test_cache import _words

    PoolCache(max_bytes=1_000_000).put(_words("x\ud800", 2))
