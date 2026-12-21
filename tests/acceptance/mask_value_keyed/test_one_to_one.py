"""AT-19 on the cases that need no pool oracle: U and M map each distinct source to its own value.

The exact scalar-slot checks (AT-10, AT-18 slots, AT-19 b) need the mask-key pool oracle and
land with the placement module in S2b and S2.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.acceptance.mask_value_keyed._cases import (
    CASES,
    Case,
    case_params,
    nested_leaf_keys,
    nested_leaf_map,
)
from tests.acceptance.mask_value_keyed._delivery import attempt_case, refusal_code, run_case
from tests.acceptance.mask_value_keyed._expect import expect


def _small_pool(columns: list[dict[str, Any]]) -> None:
    """64 slots for 40 keys, so a pick that ignores the other keys collides."""
    columns[1]["pool_size"] = 64


def _bijection(case: Case, delivered: Any) -> bool:
    pairs = {(k, v) for k, v in zip(delivered.keys, delivered.values(), strict=True) if k}
    return len({k for k, _ in pairs}) == len({v for _, v in pairs}) == len(pairs)


@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at19a_every_distinct_source_gets_its_own_value(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    keys, _ = case.keys("text", 40)
    delivered = run_case(case, "whole", tmp_path, keys=[*keys, *keys[:5], None], mutate=_small_pool)
    expect(request, "AT-19a", case.id)
    assert _bijection(case, delivered)


@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at19c_the_map_ignores_row_order_and_duplicates(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    keys, _ = case.keys("text", 40)
    a = run_case(case, "whole", tmp_path / "a", keys=keys, mutate=_small_pool)
    b = run_case(
        case, "whole", tmp_path / "b", keys=[*reversed(keys), *keys[:7]], mutate=_small_pool
    )
    c = run_case(case, "whole", tmp_path / "c", keys=keys, mutate=_small_pool, seed=9)
    expect(request, "AT-19c", case.id)
    first = dict(zip(a.keys, a.values(), strict=True))
    assert first == dict(zip(b.keys, b.values(), strict=True))
    assert first == dict(zip(c.keys, c.values(), strict=True))


@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at19f_a_rotated_key_gives_a_different_map(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    from tests.acceptance.mask_value_keyed.test_same_value import ROTATED_KEY

    keys, _ = case.keys("text", 40)
    a = run_case(case, "whole", tmp_path / "a", keys=keys, mutate=_small_pool)
    b = run_case(
        case, "whole", tmp_path / "b", keys=keys, key_provider=ROTATED_KEY, mutate=_small_pool
    )
    expect(request, "AT-19f", case.id)
    assert a.values() != b.values()


# --- a nested faker rule: one batch of leaves across several documents ---------------------------

_POOL = 128


def _tune(**settings: Any):
    """Set the cardinality settings and the pool of the first masked column."""

    def apply(columns: list[dict[str, Any]]) -> None:
        columns[1].update({"pool_size": _POOL, **settings})

    return apply


def _nested_keys() -> list[str]:
    """Twenty distinct keys, five repeated: 40 distinct leaves over 25 documents."""
    keys, _ = CASES["U"].keys("text", 20)
    return [*keys, *keys[:5]]


def _flat_map(case_id: str, leaves: list[str], tmp: Path) -> dict[str, Any]:
    flat = run_case(CASES[case_id], "whole", tmp, keys=leaves, mutate=_tune())
    return flat.by_key()


@pytest.mark.parametrize(
    ("mode", "flat_id"),
    [("unique", "U"), ("match_source_cardinality", "M")],
)
def test_a_nested_one_to_one_rule_places_the_whole_matched_set(
    mode: str, flat_id: str, tmp_path: Path
):
    """The distinct leaves of every document place together: repeated leaves agree, different
    leaves never share a value, and the map equals the flat column over the same leaves."""
    case = CASES["NC-faker-default"]
    keys = _nested_keys()
    nested = run_case(case, "whole", tmp_path / "n", keys=keys, mutate=_tune(cardinality_mode=mode))
    got = nested_leaf_map(nested.rows, keys, case.targets[0])
    leaves = sorted({leaf for k in keys for leaf in nested_leaf_keys(k)})
    assert len(got) == len(leaves) == 40
    assert len(set(got.values())) == len(got)
    assert got == _flat_map(flat_id, leaves, tmp_path / "f")


def test_a_nested_scale_rule_keeps_the_fixed_draws_when_the_set_is_feasible(tmp_path: Path):
    """Scale at or above one keeps each value's home slot, so it delivers only when the fixed
    draws of the whole batch land on distinct pool values: four leaves of three documents do."""
    case = CASES["NC-faker-default"]
    first, _ = CASES["U"].keys("text", 2)
    keys = [*first, first[0]]
    nested = run_case(
        case,
        "whole",
        tmp_path / "n",
        keys=keys,
        mutate=_tune(cardinality_mode="scale_source_cardinality", scale=2),
    )
    got = nested_leaf_map(nested.rows, keys, case.targets[0])
    assert len(got) == 4
    assert got == _flat_map("R", sorted(got), tmp_path / "f")


def test_a_nested_scale_rule_below_one_refuses_more_fixed_draws_than_its_target(tmp_path: Path):
    case = CASES["NC-faker-default"]
    out = attempt_case(
        case,
        "whole",
        tmp_path,
        keys=_nested_keys(),
        mutate=_tune(cardinality_mode="scale_source_cardinality", scale=0.1),
    )
    assert refusal_code(out) == "uniqueness_impossible"
