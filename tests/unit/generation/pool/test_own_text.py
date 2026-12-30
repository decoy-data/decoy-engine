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


def test_bulk_answer_equals_own_value_rows_over_generated_pairs() -> None:
    source, values, slots = _case(11, PAIRS)
    want = np.asarray(own_value_rows(source, values.take(slots)), dtype=bool)
    assert 1000 < int(want.sum()) < PAIRS  # both answers occur
    assert _differences(source, values, slots) == 0


def test_bulk_path_answers_most_plain_rows_itself() -> None:
    source, values, slots = _case(12, 20_000)
    keys = values.text_keys
    assert keys is not None
    own, rest = own_text.own_text_rows(source, keys, values.slot_key[slots]) or (None, None)
    assert own is not None and rest is not None
    assert 0 < rest.size < len(source)


def test_plain_gate_only_admits_texts_the_fold_reduces_to_lower_case() -> None:
    rng = random.Random(5)
    texts = [_text(rng) for _ in range(30_000)]
    arr = pa.array(texts, pa.string())
    plain = own_text.plain_text_rows(arr, pc.utf8_lower(arr))
    for text, ok in zip(texts, plain, strict=True):
        if ok:
            assert fold_text(text) == text.lower()
            with pytest.raises(ValueError):
                float(text)


def test_arrow_lower_equals_casefold_on_all_ascii() -> None:
    every = [chr(c) for c in range(128)]
    lowered = pc.utf8_lower(pa.array(every, pa.string())).to_pylist()
    assert lowered == [c.casefold() for c in every]


def test_other_sources_take_the_slow_path() -> None:
    values = SlotSet.of(pd.Series(np.array(["Ann", "Bob"], dtype=object)))
    slots = np.array([0, 1], dtype=np.int64)
    keys = values.text_keys
    assert keys is not None
    assert own_text.own_text_rows(pa.array(["ann", None], pa.string()), keys, slots) is None
    assert own_text.own_text_rows(pa.array([1, 2]), keys, slots) is None
    chunked = pa.chunked_array([pa.array(["ann"]), pa.array(["bob"])])
    assert own_text.own_text_rows(chunked, keys, slots) is None
    assert own_text.own_text_rows(pd.Series(["ann", "bob"]), keys, slots) is None
    assert _bulk_rows(pd.Series(["ann", "zed"], dtype=object), values, slots).tolist() == [
        True,
        False,
    ]


def test_number_texts_in_the_pool_have_no_text_key() -> None:
    values = SlotSet.of(pd.Series(np.array(["12", "ab"], dtype=object)))
    assert values.text_keys is not None
    assert values.text_keys.to_pylist() == [None, "ab"]


def test_a_wrong_bulk_answer_turns_the_comparison_red(monkeypatch: pytest.MonkeyPatch) -> None:
    source, values, slots = _case(13, 5_000)
    assert _differences(source, values, slots) == 0
    everyone = lambda text, lowered: np.ones(len(text), dtype=bool)
    monkeypatch.setattr(own_text, "plain_text_rows", everyone)
    assert _differences(source, values, slots) > 0


def test_the_keys_are_charged_to_the_set() -> None:
    values = SlotSet.of(pd.Series(np.array([f"name{i}" for i in range(500)], dtype=object)))
    keys = values.text_keys
    assert keys is not None
    charged = values.retained_bytes()
    values.__dict__["text_keys"] = None  # the same set as if it held no text keys
    assert charged - values.retained_bytes() == sum(b.size for b in keys.buffers() if b is not None)


def test_own_value_ready_builds_the_keys_before_the_ledger_measures() -> None:
    from decoy_engine.generation.pool._own_value import own_value_ready

    class _Pool:
        own_value_set = None
        values = np.array(["Ann", "Bob", "Cy"], dtype=object)

    pool = _Pool()
    own_value_ready(pool)  # type: ignore[arg-type]
    assert "text_keys" in pool.own_value_set.__dict__
