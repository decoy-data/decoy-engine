"""NO-OWN-VALUE S0c: the exclusion map and the keyed draw (AT-X1 to AT-X6).

Synthetic values only. No assertion message carries a cell value or a key.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

import decoy_engine.generation.pool as pool
import decoy_engine.generation.pool._own_value as own_module
import decoy_engine.internal.cell_codes as cc
import decoy_engine.internal.own_value as authority_module
from decoy_engine import reasons
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._own_value import (
    OWN_SUFFIX,
    IntRange,
    SlotSet,
    keyed_slots,
    nth_allowed_run,
    nth_allowed_slot,
)
from decoy_engine.internal.cell_codes import row_codes
from decoy_engine.internal.cell_identity import read_cells
from decoy_engine.internal.own_value import own_value_rows, own_value_spellings
from decoy_engine.internal.row_select import take_rows
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan.checks import check_computed_draws
from decoy_engine.providers_v2 import get_default_registry
from tests.unit.generation.pool._shared_columns import (
    signed_zero_dictionaries,
    unshared_columns,
    wide_dictionaries,
)

NO_ALT = reasons.runtime.OWN_VALUE_NO_ALTERNATIVE
FORCED = reasons.runtime.OWN_VALUE_FORCED_SWAP
UNPROVEN = reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN


def _col(*cells: object) -> pd.Series:
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


class Stub:
    """A `draw` that returns planned indices and records every call."""

    def __init__(self, first: list[int], seconds: dict[int, list[int]] | None = None) -> None:
        self.first = np.asarray(first, dtype=np.int64)
        self.seconds = seconds or {}
        self.calls: list[tuple[list[int], str, int]] = []

    def __call__(self, positions: Any, suffix: str, size: int) -> Any:
        self.calls.append((np.asarray(positions).tolist(), suffix, size))
        if suffix == "":
            return self.first[np.asarray(positions)]
        return np.asarray(self.seconds[size], dtype=np.int64)


def _refusal(code: str, **kw: Any) -> GenerationError:
    with pytest.raises(GenerationError) as exc:
        keyed_slots(**kw)
    assert exc.value.code == code
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    return exc.value


# -- AT-X1 -----------------------------------------------------------------------------------


def _excluded_sets(m: int, rng: np.random.Generator) -> list[list[int]]:
    sets: list[list[int]] = [[], [int(rng.integers(m))], [0], [m - 1]]
    if m >= 3:
        start = int(rng.integers(m - 2))
        sets.append(list(range(start, start + 2)))
    if m >= 2:
        sets.append(list(range(m - 1)))
        sets.append(list(range(1, m)))
    sets.append(sorted(rng.choice(m, size=int(rng.integers(0, m)), replace=False).tolist()))
    return sets


def _runs(slots: list[int]) -> tuple[list[int], list[int]]:
    starts: list[int] = []
    stops: list[int] = []
    for s in slots:
        if stops and stops[-1] == s:
            stops[-1] = s + 1
        else:
            starts.append(s)
            stops.append(s + 1)
    return starts, stops


def test_at_x1_the_map_is_one_to_one_onto_the_allowed_slots_in_order() -> None:
    rng = np.random.default_rng(7)
    for m in range(1, 65):
        for gone in _excluded_sets(m, rng):
            allowed = [s for s in range(m) if s not in gone]
            index = np.arange(m - len(gone), dtype=np.int64)
            got = nth_allowed_slot(index, np.asarray(gone, dtype=np.int64))
            assert got.tolist() == allowed
            starts, stops = _runs(gone)
            assert nth_allowed_run(index, starts, stops).tolist() == allowed


def test_at_x1_a_huge_run_is_not_expanded() -> None:
    got = nth_allowed_run(np.array([0, 5, 6]), [3], [3 + 2**50])
    assert got.tolist() == [0, 5 + 2**50, 6 + 2**50]


# -- AT-X2 -----------------------------------------------------------------------------------

LETTERS = ["a", "b", "c", "d", "a", "e", "f", "b"]  # a holds slots 0 and 4, b holds 1 and 7


def test_at_x2_a_first_pick_that_is_allowed_is_kept_and_an_own_one_moves() -> None:
    values = SlotSet.of(LETTERS)
    source = _col("a", "c", "a", "d")
    draw = Stub([0, 2, 3, 3], {7: [0, 1], 6: [2]})
    got = keyed_slots(source, values, draw=draw)
    # "a" drew slot 3 ("d") on row 2: allowed, kept. Row 0 drew its own slot 0 and takes allowed
    # rank 2 of 1,2,3,5,6,7. Rows 1 and 3 drew their own slot and take ranks 0 and 1.
    assert got.tolist() == [3, 0, 3, 1]
    assert draw.calls[0] == ([0, 1, 2, 3], "", 8)
    assert draw.calls[1:] == [([1, 3], OWN_SUFFIX, 7), ([0], OWN_SUFFIX, 6)]


@pytest.mark.parametrize("letter", ["a", "b", "c", "f"])
def test_at_x2_every_second_draw_value_reaches_each_allowed_slot_once(letter: str) -> None:
    values = SlotSet.of(LETTERS)
    own = [i for i, x in enumerate(LETTERS) if x == letter]
    allowed = [i for i in range(len(LETTERS)) if i not in own]
    reached = []
    for j in range(len(allowed)):
        draw = Stub([own[0]], {len(allowed): [j]})
        reached.append(int(keyed_slots(_col(letter), values, draw=draw)[0]))
    assert reached == allowed


def test_at_x2_no_second_call_when_no_row_is_own() -> None:
    values = SlotSet.of(LETTERS)
    draw = Stub([1, 2, 3])
    got = keyed_slots(_col("a", "a", "a"), values, draw=draw)
    assert got.tolist() == [1, 2, 3]
    assert len(draw.calls) == 1


def test_at_x2_an_arrow_source_and_a_typed_series_give_the_same_slots() -> None:
    values = SlotSet.of(LETTERS)
    for source in (pa.array(["a", "c", "a", "d"]), pd.Series(["a", "c", "a", "d"], dtype="string")):
        got = keyed_slots(source, values, draw=Stub([0, 2, 3, 3], {7: [0, 1], 6: [2]}))
        assert got.tolist() == [3, 0, 3, 1]


def test_at_x2_a_group_excludes_every_spelling_and_returns_the_lists() -> None:
    values = SlotSet.of(LETTERS)
    draw = Stub([1], {3: [0]})  # first pick is "b", a group spelling of the key
    got, forbidden = keyed_slots(_col("a"), values, draw=draw, source_groups=[["b", "c"]])
    assert forbidden[0].tolist() == [0, 1, 2, 4, 7]
    assert got.tolist() == [3]
    assert draw.calls[1] == ([0], OWN_SUFFIX, 3)


def test_the_draw_must_stay_inside_the_set() -> None:
    values = SlotSet.of(LETTERS)
    with pytest.raises(ValueError):
        keyed_slots(_col("a"), values, draw=Stub([8]))


# -- AT-X3 -----------------------------------------------------------------------------------


def test_at_x3_one_key_refuses_before_any_draw() -> None:
    draw = Stub([0])
    err = _refusal(NO_ALT, source=_col("ZQ9"), values=SlotSet.of(["ZQ1", "ZQ1"]), draw=draw)
    assert draw.calls == []
    assert "ZQ" not in err.message


def test_at_x3_two_keys_and_a_held_cell_refuse_a_forced_swap() -> None:
    values = SlotSet.of(["ZQ1", "ZQ2", "ZQ1"])
    draw = Stub([0])
    err = _refusal(FORCED, source=_col("ZQ1"), values=values, draw=draw, table="t", column="c")
    assert draw.calls == []
    assert "same composite_person group as the first name" in err.message
    assert err.message.startswith("t.c: ")
    assert "ZQ" not in err.message
    assert keyed_slots(_col("other"), values, draw=Stub([2])).tolist() == [2]


def test_at_x3_the_comparison_refusal_says_to_write_the_labels_in_their_type() -> None:
    values = SlotSet.of(["True", "1", "0"])
    err = _refusal(UNPROVEN, source=_col(True), values=values, draw=Stub([0]))
    assert "write the labels in the column's own type" in err.message.lower()


def test_at_x3_an_unreadable_cell_is_unproven_and_value_free() -> None:
    values = SlotSet.of(["a", "b", "c"])
    draw = Stub([0])
    err = _refusal(UNPROVEN, source=_col(b"\xff\xfe"), values=values, draw=draw)
    assert draw.calls == []
    assert "xff" not in err.message.lower()


# -- AT-X4 -----------------------------------------------------------------------------------


def _oracle(r: IntRange, source: object) -> list[int]:
    f = float(source)  # type: ignore[arg-type]
    return [i for i in range(r.count) if float(r.lo + i * r.step) != f]


@pytest.mark.parametrize("source", [15, 15.0, "15", Decimal("15"), np.int64(15)])
def test_at_x4_every_spelling_of_a_slot_value_is_own(source: object) -> None:
    r = IntRange(0, 5, 10)
    draw = Stub([3], {9: [3]})
    got = keyed_slots(_col(source), r, draw=draw)
    assert got.tolist() == [4]
    assert draw.calls[1] == ([0], OWN_SUFFIX, 9)


@pytest.mark.parametrize("source", [16, 1000, -5, "15.5"])
def test_at_x4_an_off_step_or_out_of_range_source_has_no_match(source: object) -> None:
    got = keyed_slots(_col(source), IntRange(0, 5, 10), draw=Stub([3]))
    assert got.tolist() == [3]


def test_at_x4_a_one_key_range_has_no_alternative() -> None:
    draw = Stub([0])
    r = IntRange(10**18, 1, 5)
    assert r.distinct == 1
    _refusal(NO_ALT, source=_col(10**18), values=r, draw=draw)
    assert draw.calls == []


@pytest.mark.parametrize(
    "sources",
    [
        [b"1000000000000000000"],
        [b"1000000000000000128"],
        [b"1000000000000000000", b"1000000000000000128"],
    ],
)
def test_at_x4_two_float_keys_force_a_swap_for_a_held_endpoint(sources: list[bytes]) -> None:
    r = IntRange(10**18, 1, 129)
    assert r.distinct == 2
    draw = Stub([0] * len(sources))
    err = _refusal(FORCED, source=_col(*sources), values=r, draw=draw)
    assert draw.calls == []
    assert "1000000" not in err.message


def test_at_x4_a_partial_interval_maps_the_first_and_last_allowed_rank() -> None:
    r = IntRange(10**18, 1, 513)
    assert r.distinct >= 3
    source = b"1000000000000000128"
    allowed = _oracle(r, source)
    assert 0 < len(allowed) < r.count
    own_slot = 128
    assert own_slot not in allowed
    for rank in (0, len(allowed) - 1):
        draw = Stub([own_slot], {len(allowed): [rank]})
        got = keyed_slots(_col(source), r, draw=draw)
        assert int(got[0]) == allowed[rank]


def test_at_x4_a_huge_range_stays_within_a_fixed_step_budget() -> None:
    r = IntRange(0, 1, 2**56)
    assert not r.small
    draw = Stub([12345], {2**56 - 1: [12345]})
    got = keyed_slots(_col(12345), r, draw=draw)
    assert got.tolist() == [12346]
    assert draw.calls[1] == ([0], OWN_SUFFIX, 2**56 - 1)
    lo, hi = r._bounds(float(2**55))
    # The seven slots 2**55-2 .. 2**55+4 all round to the one float 2**55.
    assert (lo - 2**55, hi - 2**55) == (-2, 5)
    draw = Stub([2**55 + 1], {2**56 - (hi - lo): [0]})
    assert keyed_slots(_col(2**55), r, draw=draw).tolist() == [0]


def test_at_x4_a_bool_can_match_a_range_slot_outside_its_key() -> None:
    _refusal(UNPROVEN, source=_col(True), values=IntRange(0, 1, 5), draw=Stub([0]))


# -- AT-X5 -----------------------------------------------------------------------------------


def test_at_x5_the_suffix_cannot_be_a_provider_or_a_written_namespace() -> None:
    assert OWN_SUFFIX == "/computed:own-value"
    assert not get_default_registry().has("own-value")
    column = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_first_name",
        "namespace": "people" + OWN_SUFFIX,
    }
    config = {"version": 2, "tables": [{"name": "t", "columns": [column]}]}
    with pytest.raises(PlanCompileError) as exc:
        check_computed_draws(config)
    assert exc.value.code == "computed_draw_namespace_reserved"


# -- AT-X6 -----------------------------------------------------------------------------------


@pytest.mark.parametrize("source", [[True], [False], [True, False]])
def test_at_x6_a_bool_against_numeric_text_labels_refuses_before_a_draw(
    source: list[bool],
) -> None:
    draw = Stub([0] * len(source))
    _refusal(UNPROVEN, source=_col(*source), values=SlotSet.of(["True", "1", "0"]), draw=draw)
    assert draw.calls == []


def test_at_x6_a_decimal_against_a_repr_label_refuses() -> None:
    draw = Stub([0])
    values = SlotSet.of(["1", "Decimal('1')", "2"])
    _refusal(UNPROVEN, source=_col(Decimal("1")), values=values, draw=draw)
    assert draw.calls == []


@pytest.mark.parametrize("labels", [["True", True, "N", "U"], [True, "True", "N", "U"]])
def test_at_x6_one_representative_per_key_is_not_enough(labels: list[object]) -> None:
    draw = Stub([0])
    _refusal(UNPROVEN, source=_col(1), values=SlotSet.of(labels), draw=draw)
    assert draw.calls == []


@pytest.mark.parametrize("slot", [0, 1, 2])
def test_at_x6_a_bool_against_unrelated_text_labels_delivers_every_slot(slot: int) -> None:
    values = SlotSet.of(["Y", "N", "U"])
    assert keyed_slots(_col(True), values, draw=Stub([slot])).tolist() == [slot]


@pytest.mark.parametrize(
    ("labels", "source", "first", "want"),
    [
        (["a", "b", "1", "1.0", "c"], "1", 2, [0]),
        (["a", "b", "1", "1.0", "c"], "1.0", 3, [0]),
        (["a", "b", "TX", "tx", "c"], "TX", 2, [0]),
        (["a", "b", "TX", "tx", "c"], "tx", 2, [0]),
        (["a", "b", "c"], "zz", 1, [1]),
    ],
)
def test_at_x6_text_cases_agree(
    labels: list[str], source: str, first: int, want: list[int]
) -> None:
    draw = Stub([first], {len(labels) - 2: [0], len(labels) - 1: [0]})
    pool = SlotSet.of(labels)
    got = keyed_slots(_col(source), pool, draw=draw)
    assert not own_value_rows(_col(source), pool.take(got)).any()


# -- a large set -----------------------------------------------------------------------------


def test_a_large_set_excludes_pair_by_pair() -> None:
    labels = [f"n{i}" for i in range(80)] + ["1.0", "1.0"]
    values = SlotSet.of(labels)
    assert not values.small
    allowed = list(range(80))
    draw = Stub([81], {len(allowed): [0]})
    assert keyed_slots(_col("1"), values, draw=draw).tolist() == [allowed[0]]
    assert keyed_slots(_col("1"), values, draw=Stub([5])).tolist() == [5]


def test_the_exports_are_public() -> None:
    assert pool.keyed_slots is keyed_slots and pool.nth_allowed_slot is nth_allowed_slot
    assert {"keyed_slots", "nth_allowed_slot"} <= set(pool.__all__)


# -- the final check: the draw must agree with the identity authority on the typed source -------


def test_a_float32_source_never_leaves_a_row_with_its_own_value() -> None:
    labels = [f"n{i}" for i in range(70)] + ["0.1"]
    source = pa.array([0.1], type=pa.float32())
    try:
        got = keyed_slots(source, SlotSet.of(labels), draw=Stub([70], {70: [0]}))
    except GenerationError as exc:
        assert exc.code == UNPROVEN
        return
    kept = pa.array([labels[int(got[0])]])
    assert not bool(own_value_rows(source, kept)[0])


def test_a_pick_the_authority_still_flags_is_refused_not_delivered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An exclusion that misses a slot the authority flags (simulated) must refuse, never deliver.
    from decoy_engine.generation.pool import _own_range

    monkeypatch.setattr(_own_range._RangeAnalysis, "own_first", lambda self, c, f: f < 0)
    _refusal(UNPROVEN, source=_col("15"), values=IntRange(0, 5, 10), draw=Stub([3]))


# -- follow-up cases ---------------------------------------------------------------------------


def test_a_signalling_nan_is_a_null_and_refuses_cleanly() -> None:
    with pytest.raises(ValueError):
        keyed_slots(_col(Decimal("sNaN")), SlotSet.of(LETTERS), draw=Stub([0]))
    with pytest.raises(ValueError):
        keyed_slots(
            _col("a"), SlotSet.of(LETTERS), draw=Stub([0]), source_groups=[[Decimal("sNaN")]]
        )


@pytest.mark.parametrize("fillers", [0, 70])
def test_cells_the_authority_keeps_apart_do_not_share_a_code(fillers: int) -> None:
    utc = pd.Timestamp("2020-01-01 00:00", tz="UTC")
    paris = pd.Timestamp("2020-01-01 01:00", tz="Europe/Paris")  # the same instant
    assert utc == paris
    label = "2020-01-01 01:00:00+01:00"
    labels = ["x", "y", label] + [f"f{i}" for i in range(fillers)]
    values = SlotSet.of(labels)
    first = [2, 2]
    got = keyed_slots(_col(utc, paris), values, draw=Stub(first, {len(labels) - 1: [0]}))
    assert got[0] == 2  # not own to the UTC cell
    assert got[1] != 2  # own to the Paris cell, moved


@pytest.mark.parametrize(
    "args",
    [(0, 0, 5), (0, -1, 5), (0, 1, 0), (0, 1, 2**56 + 1), (9 * 10**18, 10**6, 2**40), (0.5, 1, 3)],
)
def test_an_int_range_outside_the_contract_is_refused_at_construction(args: tuple) -> None:
    with pytest.raises(ValueError) as exc:
        IntRange(*args)
    assert "IntRange" in str(exc.value)


def test_an_int_range_take_never_wraps() -> None:
    r = IntRange(2**63 - 2**41, 2, 2**40)
    top = r.take(np.array([2**40 - 1]))
    assert int(top.iloc[0]) == 2**63 - 2**41 + 2 * (2**40 - 1)


class _Counter:
    def __init__(self) -> None:
        self.rows = 0
        self.real = authority_module._whole

    def __call__(self, src: Any, out: Any) -> Any:
        self.rows += len(src)
        return self.real(src, out)


def test_agreement_is_a_lookup_not_a_cross_product(monkeypatch: pytest.MonkeyPatch) -> None:
    n = 50_000
    labels = [f"L{i}" for i in range(50)]
    counter = _Counter()
    monkeypatch.setattr(authority_module, "_whole", counter)
    source = pd.Series(np.arange(n, dtype=np.int64))
    draw = Stub((np.arange(n) % 50).tolist())
    keyed_slots(source, SlotSet.of(labels), draw=draw)
    # The old pass compared every cell with every label: 50 * n rows. Cells hold distinct pairs
    # in the final check (n of them) and nothing else here.
    assert counter.rows <= 2 * n


def test_the_final_check_runs_once_per_distinct_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    counter = _Counter()
    monkeypatch.setattr(authority_module, "_whole", counter)
    source = pd.Series(np.arange(20_000, dtype=np.int64) % 20)
    keyed_slots(source, SlotSet.of(LETTERS), draw=Stub((np.arange(20_000) % 8).tolist()))
    assert counter.rows <= 20 * 8


def test_a_huge_range_costs_a_bounded_number_of_float_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = [0]
    real = IntRange._float_at

    def counted(self: IntRange, i: int) -> float:
        calls[0] += 1
        return real(self, i)

    monkeypatch.setattr(IntRange, "_float_at", counted)
    r = IntRange(0, 1, 2**56)
    keyed_slots(_col(12345), r, draw=Stub([12345], {2**56 - 1: [0]}))
    assert calls[0] <= (65 + 1) * 2 * 57 + 4 * 57


# -- the redesign: shortcuts only on the allowlist ---------------------------------------------


def _first_zero(rows: Any, suffix: str, size: int) -> Any:
    return np.zeros(len(rows), dtype=np.int64)


def test_c1_merged_zone_midnights_never_clear_an_own_value() -> None:
    utc = pd.Timestamp("2020-01-01", tz="UTC")
    london = utc.tz_convert("Europe/London")
    src = _col(utc, london)
    pool = SlotSet.of([repr(london), "x", "y"])
    try:
        slots = keyed_slots(src, pool, draw=_first_zero)
    except GenerationError as exc:
        assert exc.code == UNPROVEN
        return
    assert not own_value_rows(src, pool.take(slots)).any()


def test_c2_a_float32_group_spelling_is_not_delivered() -> None:
    labels = SlotSet.of(["0.100000001", "x", "y"])
    try:
        slots, forbidden = keyed_slots(
            _col("0.1"), labels, draw=_first_zero, source_groups=[[np.float32(0.1)]]
        )
    except GenerationError as exc:
        assert exc.code == UNPROVEN
        return
    assert int(slots[0]) not in forbidden[0].tolist()
    assert not own_value_rows(_col(np.float32(0.1)), labels.take(slots)).any()


def test_c3_an_unused_dictionary_entry_does_not_force_a_swap() -> None:
    src = pa.DictionaryArray.from_arrays(pa.array([0]), pa.array(["outside", "A"]))
    got = keyed_slots(src, SlotSet.of(["A", "B"]), draw=_first_zero)
    assert got.tolist() == [0]
    cat = pd.Series(pd.Categorical(["outside"], categories=["outside", "A"]))
    assert keyed_slots(cat, SlotSet.of(["A", "B"]), draw=_first_zero).tolist() == [0]


def test_c4_a_step_past_int64_takes_exact_values() -> None:
    r = IntRange(-(2**63), 2**63, 2)
    assert r.take(np.array([0, 1])).tolist() == [-(2**63), 0]


@pytest.mark.parametrize("name", [n for n in unshared_columns() if "null" not in n])
def test_a_source_off_the_list_checks_every_row(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    column = unshared_columns()[name]
    counter = _Counter()
    monkeypatch.setattr(authority_module, "_whole", counter)
    labels = SlotSet.of([f"L{i}" for i in range(70)])  # a large set: no agreement pass
    keyed_slots(column, labels, draw=Stub([i % 70 for i in range(len(column))]))
    assert counter.rows >= len(column)


# -- redesign 2: one clearing call on the delivered column ---------------------------------------


def _cleared(src: Any, pool_set: Any, picks: list[int], **kw: Any) -> Any:
    """A refusal, or a delivery that the whole-column authority finds own-free."""
    first = np.asarray(picks, dtype=np.int64)

    def draw(rows: Any, suffix: str, size: int) -> Any:
        return first[np.asarray(rows)] if suffix == "" else np.zeros(len(rows), dtype=np.int64)

    try:
        got = keyed_slots(src, pool_set, draw=draw, **kw)
    except GenerationError:
        return None
    slots = got[0] if isinstance(got, tuple) else got
    assert not authority_module._whole(src, pool_set.take(slots)).any()
    return got


def test_c2_nul_text_keeps_two_codes_and_is_not_delivered() -> None:
    from decoy_engine.internal.cell_codes import row_codes

    src = _col("acct\0A", "acct\0B")
    assert len(set(row_codes(src).codes.tolist())) == 2
    _cleared(src, SlotSet.of(["acct\0B", "x", "y"]), [0, 0])


def test_c2_delivery_order_decides_zone_inference() -> None:
    text = "2020-01-02 01:00:00+01:00"
    src = pd.Series(pd.Categorical(["outside", text], categories=[text, "outside"]))
    utc = pd.Timestamp("2020-01-02", tz="UTC")
    paris = pd.Timestamp("2020-01-01", tz="Europe/Paris")
    _cleared(src, SlotSet.of([utc, paris, "unused"]), [1, 0])


def test_c2_merged_zone_labels_are_not_merged_in_the_forbidden_list() -> None:
    utc = pd.Timestamp("2020-01-02", tz="UTC")
    paris = utc.tz_convert("Europe/Paris")
    pool_set = SlotSet.of([utc, paris, "safe"])
    group = paris.isoformat()
    got = _cleared(_col("outside"), pool_set, [2], source_groups=[[group]])
    if got is not None:
        forbidden = got[1][0].tolist()
        hit = own_value_rows(_col(group), pool_set.take(np.array([1])))[0]
        assert (1 in forbidden) or not hit


def test_c2_a_chunked_pandas_arrow_column_draws() -> None:
    chunks = pa.chunked_array([[1, 2], [1, 3]], type=pa.int64())
    src = pd.Series(pd.arrays.ArrowExtensionArray(chunks))
    got = keyed_slots(src, SlotSet.of(["a", "b", "c"]), draw=Stub([0, 1, 0, 2]))
    assert len(got) == 4


def _corpus() -> list[tuple[Any, Any, list[int]]]:
    utc = pd.Timestamp("2020-01-02", tz="UTC")
    paris = utc.tz_convert("Europe/Paris")
    return [
        (_col("acct\0A", "acct\0B"), SlotSet.of(["acct\0B", "x", "y"]), [0, 0]),
        (_col("1", "1.0"), SlotSet.of(["1", "1.0", "z"]), [0, 1]),
        (_col(utc, paris), SlotSet.of([utc, paris, "safe"]), [1, 0]),
        (pd.Series([1, 2, 3, 1]), SlotSet.of(["1", "2", "3", "q"]), [0, 1, 2, 0]),
        (pd.Series(pd.Categorical(["a", "b"])), SlotSet.of(["a", "b", "c"]), [0, 1]),
        (pa.array([0.1, 0.2], pa.float32()), SlotSet.of(["0.1", "0.2", "w"]), [0, 1]),
    ]


_SABOTAGE = [
    ("row_codes", lambda c: cc.RowCodes(np.zeros(len(c), dtype=np.int64), np.array([0]), [None])),
    ("canonical_key", lambda c: len(str(c))),
    ("join_keys", lambda c: frozenset()),
    ("join_keys", lambda c: None),
]


@pytest.mark.parametrize("target,wrong", _SABOTAGE)
def test_a_wrong_candidate_function_never_delivers_an_own_value(
    target: str, wrong: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in (own_module, cc):
        if hasattr(module, target):
            monkeypatch.setattr(module, target, wrong)
    for src, pool_set, picks in _corpus():
        try:
            _cleared(src, pool_set, picks)
        except Exception as exc:  # a crash is not a delivery
            assert not isinstance(exc, AssertionError)


def test_an_analysis_that_calls_nothing_own_still_ends_in_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Blind:
        def agrees(self) -> bool:
            return True

        def matches(self) -> Any:
            return np.zeros(1, dtype=bool)

        def own_first(self, codes: Any, first: Any) -> Any:
            return np.zeros(len(codes), dtype=bool)

        def excluded(self, code: int) -> Any:
            return own_module.EMPTY

    monkeypatch.setattr(SlotSet, "analyze", lambda self, cells: Blind())
    src = _col("a", "b")
    with pytest.raises(GenerationError) as exc:
        keyed_slots(src, SlotSet.of(["a", "b", "c"]), draw=Stub([0, 1]))
    assert exc.value.code == UNPROVEN


hyp = pytest.importorskip("hypothesis")
st = hyp.strategies

_ZONES = ("UTC", "Europe/Paris")
CELLS = st.one_of(
    st.text(alphabet="ab01\0 .-", max_size=4),
    st.integers(-3, 3),
    st.booleans(),
    st.sampled_from([0.0, -0.0, 0.5, 1.0, float("inf")]),
    st.sampled_from([np.float32(0.1), np.float32(1)]),
    st.sampled_from([Decimal("1"), Decimal("1.0"), Decimal("1.00"), Decimal("0.5")]),
    st.sampled_from([pd.Timestamp("2020-01-01"), pd.Timestamp("2020-01-02 01:00")]),
    st.builds(
        lambda day, zone: pd.Timestamp(f"2020-01-0{day}", tz=zone),
        st.integers(1, 2),
        st.sampled_from(_ZONES),
    ),
)


def _spellings(cell: Any) -> list[Any]:
    return [cell, str(cell), repr(cell), cell.isoformat() if hasattr(cell, "isoformat") else cell]


@hyp.settings(max_examples=150, deadline=None)
@hyp.given(
    pool_cells=st.lists(CELLS, min_size=2, max_size=80),
    source_cells=st.lists(CELLS, min_size=1, max_size=6),
    seed=st.integers(0, 2**31),
    grouped=st.booleans(),
)
def test_property_no_delivered_value_is_own_under_the_forbidden_list_oracle(
    pool_cells: list[Any], source_cells: list[Any], seed: int, grouped: bool
) -> None:
    rng = np.random.default_rng(seed)
    try:
        pool_set = SlotSet.of(pool_cells)
    except Exception:
        return
    n = pool_set.size
    picks = rng.integers(0, n, len(source_cells)).tolist()
    seconds = {m: rng.integers(0, m, len(source_cells)).tolist() for m in range(1, n + 1)}

    def draw(positions: Any, suffix: str, size: int) -> Any:
        base = picks if suffix == "" else seconds[size]
        return np.asarray(base, dtype=np.int64)[np.asarray(positions)]

    src = _col(*source_cells)
    groups = [_spellings(c) for c in source_cells] if grouped else None
    try:
        got = keyed_slots(src, pool_set, draw=draw, source_groups=groups)
    except (GenerationError, ValueError):
        return
    slots = got[0] if isinstance(got, tuple) else got
    assert not authority_module._whole(src, pool_set.take(slots)).any()
    if isinstance(got, tuple):
        for i, group in enumerate(groups or []):
            for cell in group:
                for slot in range(n):
                    one = own_value_rows(_col(cell), pool_set.take(np.array([slot])))[0]
                    if one:
                        assert slot in got[1][i].tolist() or slot not in slots.tolist()[i : i + 1]


# -- redesign 3: rows are selected only from a column on the allowlist ---------------------------


def test_c3_chunked_dictionaries_are_not_merged() -> None:
    src = signed_zero_dictionaries()
    out = pa.array(["[-0.0]", "[-0.0]"])
    want = authority_module._whole(src, out).tolist()
    assert want == [False, True]
    assert own_value_rows(src, out).tolist() == want


def test_c3_a_group_spelling_is_read_against_the_delivered_column() -> None:
    paris = pd.Timestamp("2020-01-01", tz="Europe/Paris")
    utc = pd.Timestamp("2020-01-02", tz="UTC")
    text = "2020-01-02 01:00:00+01:00"
    pool_set = SlotSet.of([paris, utc, *[f"label{i}" for i in range(70)]])
    src = _col("outside", "outside")
    with pytest.raises(GenerationError) as exc:
        keyed_slots(src, pool_set, draw=lambda rows, suffix, size: rows, source_groups=[[], [text]])
    assert exc.value.code == UNPROVEN
    delivered = pool_set.take(np.array([0, 1]))
    assert own_value_spellings([[], [text]], delivered).tolist() == [False, True]


def test_c3_a_chunked_dictionary_too_wide_to_join_still_draws() -> None:
    labels = wide_dictionaries()
    assert len(row_codes(labels).codes) == 140
    pool_set = SlotSet.of(labels)
    for slots in ([5, 4, 3], [139, 0, 70, 69], list(range(140))[::-1]):
        got = pool_set.take(np.array(slots))
        want = [read_cells(labels)[i] for i in slots]
        assert read_cells(got) == want
    n = 140
    pick = lambda rows, suffix, size: (np.asarray(rows) + 1) % (size if suffix else n)
    assert len(keyed_slots(labels, pool_set, draw=pick)) == n
    assert len(keyed_slots(_col(*range(n)), pool_set, draw=pick)) == n


def _representations() -> dict[str, Any]:
    named = pd.Series([3, 1, 2], name="n")
    named.attrs["k"] = "v"
    chunked = pa.chunked_array([["a", "b"], ["c"], ["d", "e"]])
    return {
        "object": _col("x", 1, None, "x"),
        "named int64": named,
        "categorical": pd.Series(pd.Categorical(["a", "b", "a"])),
        "arrow dtype": pd.Series(
            pd.arrays.ArrowExtensionArray(signed_zero_dictionaries()), dtype=None
        ),
        "flat int64": pa.array([5, 6, 7, 8]),
        "flat dictionary": pa.DictionaryArray.from_arrays(
            pa.array([0, 1, 0]), pa.array(["a", "b"])
        ),
        "one chunk": pa.chunked_array([["a", "b", "c"]]),
        "three chunks": chunked,
        "signed zero": signed_zero_dictionaries(),
        "wide": wide_dictionaries(),
        "string_view": pa.array(["a", "b", "c", "d"], type=pa.string_view()),
        "string_view chunked": pa.chunked_array(
            [pa.array(["a", "b"], type=pa.string_view()), pa.array(["c"], type=pa.string_view())]
        ),
        "string_view pandas": pd.Series(
            pd.arrays.ArrowExtensionArray(pa.array(["a", "b", "c"], type=pa.string_view()))
        ),
    }


@pytest.mark.parametrize("name", list(_representations()))
@pytest.mark.parametrize("which", ["empty", "repeated", "reversed", "interleaved"])
def test_take_rows_keeps_the_representation(name: str, which: str) -> None:
    column = _representations()[name]
    n = len(column)
    rows = {
        "empty": [],
        "repeated": [n - 1, n - 1, 0],
        "reversed": list(range(n))[::-1],
        "interleaved": [
            i for pair in zip(range(0, n, 2), range(n - 1, -1, -2), strict=False) for i in pair
        ],
    }[which]
    got = take_rows(column, np.array(rows, dtype=np.int64))
    assert type(got) is type(column) or isinstance(got, pa.ChunkedArray)
    if isinstance(column, pd.Series):
        assert got.dtype == column.dtype and got.name == column.name and got.attrs == column.attrs
    else:
        assert got.type == column.type
    cells = read_cells(column)
    assert [repr(c) for c in read_cells(got)] == [repr(cells[i]) for i in rows]


@pytest.mark.parametrize("chunked", [False, True])
def test_c4_a_string_view_pool_draws(chunked: bool) -> None:
    labels = pa.array([f"s{i}" for i in range(5)], type=pa.string_view())
    pool_values = pa.chunked_array([labels.slice(0, 2), labels.slice(2)]) if chunked else labels
    src = pa.array(["outside", "s0", "s1"])
    got = keyed_slots(src, SlotSet.of(pool_values), draw=Stub([4, 0, 1], {4: [0, 0]})).tolist()
    assert got[0] == 4 and got[1] != 0 and got[2] != 1


def test_c4_a_string_view_pandas_column_is_read_whole() -> None:
    view = pa.array(["a"], type=pa.string_view())
    series = pd.Series(pd.arrays.ArrowExtensionArray(view))
    assert own_value_rows(series, pa.array(["outside"])).tolist() == [False]
    assert own_value_rows(series, pa.array(["a"])).tolist() == [True]
    assert row_codes(series).codes.tolist() == [0]
