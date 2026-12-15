"""AT-19 on the cases that need no pool oracle: U and M map each distinct source to its own value.

The exact scalar-slot checks (AT-10, AT-18 slots, AT-19 b) need the mask-key pool oracle and
land with the placement module in S2b and S2.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.acceptance.mask_value_keyed._cases import Case, case_params
from tests.acceptance.mask_value_keyed._delivery import run_case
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
