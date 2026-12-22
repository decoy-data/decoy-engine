"""NO-OWN-VALUE S2-bind-computed: the Python computed draw never delivers a row its own value.

AT-N2, N3, N5, N6, N12 (computed) and the all-null batch. `random_choice` and `random_int_range`
go through `computed_mask_draw`, the one Python computed entry.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.determinism import derive_index
from decoy_engine.errors import DecoyError
from decoy_engine.execution._strategies._faker_positional import computed_mask_draw
from decoy_engine.generation.pool import computed_draw_spec, faker_key_bytes
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    COLUMN,
    NS,
    TABLE,
    computed_namespace,
    first_key,
    own_cells,
    run_handler,
    scalar_first,
    scalar_pick,
)

NAMES = ["Ann", "Bob", "Cy"]
CHOICE = "random_choice"
RANGE = "random_int_range"


def _draw(provider: str, config: dict, source: pd.Series, key: bytes) -> pd.Series:
    spec = computed_draw_spec("mask", provider, config)
    assert spec is not None
    got = computed_mask_draw(
        source,
        spec=spec,
        mode="deterministic",
        seed=key,
        namespace=NS,
        table=TABLE,
        column=COLUMN,
    )
    return pd.Series(got.to_pylist(), dtype=object)


def _refusal(source: pd.Series, provider: str, config: dict) -> str:
    with pytest.raises(DecoyError) as caught:
        _draw(provider, config, source, CANDIDATE_KEYS[0])
    text = str(caught.value)
    for cell in source.dropna().tolist():
        assert f"'{cell}'" not in text and f'"{cell}"' not in text
    return str(getattr(caught.value, "code", ""))


def test_at_n2_a_choice_never_returns_the_source_over_two_hundred_keys() -> None:
    source = pd.Series(NAMES * 4)
    for key in CANDIDATE_KEYS:
        got = _draw(CHOICE, {"elements": NAMES}, source, key)
        assert own_cells(source, got) == 0
        assert all(g in NAMES for g in got)


def test_at_n2_the_handler_with_a_pinned_key_keeps_no_value() -> None:
    ns = computed_namespace(CHOICE)
    key = first_key(lambda k: scalar_first(k, ns, "Ann", 3) == 0)
    source = pd.Series(NAMES * 3)
    got = run_handler(source, CHOICE, {"elements": NAMES}, key)
    assert not any(g == s for g, s in zip(got.tolist(), source.tolist(), strict=True))


@pytest.mark.parametrize("kind", ["int64", "text", "Int64"])
def test_at_n3_an_integer_range_never_returns_the_source(kind: str) -> None:
    ints = [1, 2, 3, 4, 5]
    source = {
        "int64": pd.Series(ints * 3, dtype="int64"),
        "text": pd.Series([str(i) for i in ints * 3]),
        "Int64": pd.Series(ints * 3, dtype="Int64"),
    }[kind]
    for key in CANDIDATE_KEYS[:60]:
        got = _draw(RANGE, {"min": 1, "max": 5}, source, key)
        assert own_cells(source, got) == 0
        assert all(1 <= int(g) <= 5 for g in got)


def test_at_n3_a_pinned_range_self_pick_is_moved_by_the_handler() -> None:
    ns = computed_namespace(RANGE)
    key = first_key(lambda k: scalar_first(k, ns, 3, 5) == 2)
    got = run_handler(pd.Series([3, 3, 3], dtype="int64"), RANGE, {"min": 1, "max": 5}, key)
    assert 3 not in got.tolist()


def test_at_n5_the_redraw_uses_the_suffixed_namespace_over_the_allowed_slots() -> None:
    ns = computed_namespace(CHOICE)
    elements = ["a", "b", "c", "d"]

    def self_pick_with_distinct_ranks(key: bytes) -> bool:
        if elements[scalar_first(key, ns, "b", 4)] != "b":
            return False
        plain = scalar_first(key, ns, "b", 3)
        suffixed = derive_index(key, ns + OWN_SUFFIX, faker_key_bytes("b"), pool_size=3)
        return plain != suffixed

    key = first_key(self_pick_with_distinct_ranks)
    source = pd.Series(["b", "z", "a"])
    got = _draw(CHOICE, {"elements": elements}, source, key).tolist()
    assert got[0] == scalar_pick(elements, "b", key, ns)
    # Outside the pool the first slot stands.
    assert got[1] == elements[scalar_first(key, ns, "z", 4)]
    assert got[2] == scalar_pick(elements, "a", key, ns)


def test_at_n6_the_pick_is_a_function_of_the_value_and_the_key() -> None:
    elements = ["a", "b", "c", "d", "e"]
    values = elements * 2
    key = CANDIDATE_KEYS[3]
    base = _draw(CHOICE, {"elements": elements}, pd.Series(values), key)
    by_value = dict(zip(values, base.tolist(), strict=True))
    order = np.random.default_rng(7).permutation(len(values))
    shuffled = _draw(CHOICE, {"elements": elements}, pd.Series([values[i] for i in order]), key)
    assert shuffled.tolist() == [by_value[values[i]] for i in order]
    again = _draw(CHOICE, {"elements": elements}, pd.Series(values), key)
    assert again.tolist() == base.tolist()
    heavier = _draw(CHOICE, {"elements": elements}, pd.Series(values + ["a"] * 5), key)
    assert heavier.tolist()[: len(values)] == base.tolist()
    other = _draw(CHOICE, {"elements": elements}, pd.Series(values), CANDIDATE_KEYS[4])
    assert other.tolist() != base.tolist()
    for value in elements:
        assert by_value[value] != value


def test_at_n6_slicing_the_column_does_not_change_a_pick() -> None:
    elements = ["a", "b", "c", "d", "e"]
    source = pd.Series(elements * 4)
    key = CANDIDATE_KEYS[5]
    whole = _draw(CHOICE, {"elements": elements}, source, key).tolist()
    parts = _draw(CHOICE, {"elements": elements}, source.iloc[:7], key).tolist()
    parts += _draw(CHOICE, {"elements": elements}, source.iloc[7:], key).tolist()
    assert parts == whole


def test_at_n12_two_values_over_themselves_is_a_forced_swap() -> None:
    assert (
        _refusal(pd.Series(["Y", "N", "Y"]), CHOICE, {"elements": ["Y", "N"]})
        == reasons.runtime.OWN_VALUE_FORCED_SWAP
    )


def test_at_n12_equal_spellings_in_the_choice_count_as_one_value() -> None:
    code = _refusal(pd.Series(["1", "2", "1"]), CHOICE, {"elements": ["1", "1.0", "2"]})
    assert code == reasons.runtime.OWN_VALUE_FORCED_SWAP


def test_at_n12_a_two_key_set_over_unrelated_sources_delivers() -> None:
    got = _draw(
        CHOICE, {"elements": ["Y", "N"]}, pd.Series(["maybe", None, "perhaps"]), CANDIDATE_KEYS[0]
    )
    assert got.tolist()[0] in {"Y", "N"} and got.tolist()[2] in {"Y", "N"}
    assert pd.isna(got.tolist()[1])


def test_at_n12_a_bool_source_against_text_labels_is_unproven() -> None:
    code = _refusal(
        pd.Series([True, False, True], dtype=object), CHOICE, {"elements": ["True", "1", "0"]}
    )
    assert code == reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN


def test_a_batch_with_no_non_null_row_delivers_all_null_on_a_one_value_choice() -> None:
    got = _draw(
        CHOICE, {"elements": ["only"]}, pd.Series([None, None], dtype=object), CANDIDATE_KEYS[0]
    )
    assert got.isna().all() and len(got) == 2
