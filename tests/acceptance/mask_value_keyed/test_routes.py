"""AT-4, AT-5, AT-7 (job seed), AT-18: the same output on every route, and the operator that ran."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.errors import ConfigError
from tests.acceptance.mask_value_keyed._cases import Case, case_params
from tests.acceptance.mask_value_keyed._delivery import (
    ROUTES,
    Delivered,
    Refused,
    attempt_case,
    run_case,
)
from tests.acceptance.mask_value_keyed._expect import expect
from tests.acceptance.mask_value_keyed._routes import assert_route, expect_decline


def _by_key(d: Delivered) -> dict[str, dict[Any, Any]]:
    return {t.label: d.by_key(t) for t in d.case.targets}


def _run(case: Case, route: str, tmp: Path, **kwargs: Any) -> Delivered | None:
    """`run_case` on a forced route. A decline must be the one `DECLINES` lists for that route and
    case, and then the cell returns None; any other outcome fails, so a supported case that a
    route newly declines never becomes a skip."""
    out = attempt_case(case, route, tmp, **kwargs)
    if isinstance(out, Refused):
        if not (isinstance(out.exc, ConfigError) and "not out-of-core-compatible" in str(out.exc)):
            raise out.exc
        expect_decline(route, case.id, out.exc)
        return None
    expect_decline(route, case.id, None)
    return out


def _supported(case: Case, route: str, tmp: Path, **kwargs: Any) -> Delivered:
    """A cell that needs the route to take the job: the decline table must not list it."""
    delivered = _run(case, route, tmp, ledger=True, **kwargs)
    assert delivered is not None
    assert_route(delivered, route)
    return delivered


def _pool_size(size: int) -> Any:
    def apply(columns: list[dict[str, Any]]) -> None:
        columns[1]["pool_size"] = size

    return apply


def _keys(case: Case) -> list[Any]:
    base, _ = case.keys("text", 8)
    # Duplicates straddle every chunk boundary of the three-row chunks.
    rows = [base[0], base[1], base[2], base[0], base[3], base[1], base[4], base[2], base[0]]
    return [*rows, base[5], base[6], base[0]]


@pytest.mark.parametrize("case", case_params(only=("R",)))
def test_at4_chunked_equals_whole_frame(case: Case, tmp_path: Path):
    keys = _keys(case)
    whole = _supported(case, "whole", tmp_path / "w", keys=keys)
    chunked = _supported(case, "chunked", tmp_path / "c", keys=keys)
    assert any(r.get("chunked") for r in chunked.records), chunked.records
    assert _by_key(whole) == _by_key(chunked)


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("R", "CAT", "FD"))
def test_at5_route_equals_whole_frame(
    case: Case, route: str, request: pytest.FixtureRequest, tmp_path: Path
):
    """A drawing formula runs on an integer column that holds nulls, so a chunk that widens to
    float or loses its null must still draw what the whole frame draws (out of core declines)."""
    typed: dict[str, Any] = {}
    if case.family == "FD":
        base, arrow = case.keys("integer", 8)
        keys = [base[0], base[1], None, base[0], base[2], base[1], None, base[3], base[0], base[4]]
        typed = {"key_type": arrow}
    else:
        keys = [k for k in _keys(case) if k is not None]
    whole = _supported(case, "whole", tmp_path / "w", keys=keys, **typed)
    other = _run(case, route, tmp_path / "r", keys=keys, ledger=True, **typed)
    if other is None:
        return  # the documented decline of this route, checked by `_run`
    assert_route(other, route)
    expect(request, f"AT-5-{route}", case.id)
    assert _by_key(whole) == _by_key(other)


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("CP"))
def test_at5_composite_equals_whole_frame_on_every_successful_route(
    case: Case, route: str, tmp_path: Path
):
    """Every delivered member matches the whole-frame run, and a forced decline stays listed."""
    keys = [k for k in _keys(case) if k is not None]
    whole = run_case(case, "whole", tmp_path / "w", keys=keys)
    other = _run(case, route, tmp_path / "r", keys=keys)
    if other is None:
        return  # the documented decline of this route, checked by `_run`
    assert _by_key(whole) == _by_key(other)


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("CG", "NC"))
def test_at5_other_strategies_deliver_on_the_route(case: Case, route: str, tmp_path: Path):
    """Position-drawn strategies are not compared with the whole frame yet (S4 to S6 make them
    value-keyed); each must still deliver on the route, or the route must decline the job."""
    keys = [k for k in _keys(case) if k is not None]
    _run(case, route, tmp_path, keys=keys)


@pytest.mark.parametrize("route", sorted(ROUTES))
@pytest.mark.parametrize("case", case_params(only=("R",)))
def test_at7_job_seed_does_not_move_the_output(
    case: Case, route: str, request: pytest.FixtureRequest, tmp_path: Path
):
    keys = _keys(case)
    a = _supported(case, route, tmp_path / "a", keys=keys, seed=1)
    b = _supported(case, route, tmp_path / "b", keys=keys, seed=2)
    expect(request, f"AT-7-seed-{route}", case.id)
    assert _by_key(a) == _by_key(b)


@pytest.mark.parametrize("case", case_params("CP"))
def test_at7_job_seed_does_not_move_a_composite_output(case: Case, tmp_path: Path):
    """The mask key alone keys the group: only `global_settings.seed` changes between the runs."""
    keys = [k for k in _keys(case) if k is not None]
    a = run_case(case, "whole", tmp_path / "a", keys=keys, seed=1)
    b = run_case(case, "whole", tmp_path / "b", keys=keys, seed=2)
    assert _by_key(a) == _by_key(b)


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at18_set_level_modes_agree_with_the_whole_frame_map(
    case: Case, route: str, request: pytest.FixtureRequest, tmp_path: Path
):
    """A lane that ran the `reuse` pick would deliver collisions; the whole frame map must win."""
    keys, _ = case.keys("text", 40)
    rows = [*keys, *keys[:5]]
    small_pool = _pool_size(64)
    whole = run_case(case, "whole", tmp_path / "w", keys=rows, mutate=small_pool)
    other = _run(case, route, tmp_path / "r", keys=rows, mutate=small_pool)
    if other is None:
        return
    expect(request, f"AT-18-{route}", case.id)
    assert _by_key(whole) == _by_key(other)
    assert len(set(other.values())) == len(set(keys))


_AT18_NAMESPACE = "mvk_at18"
_AT18_POOL = 64


def _colliding_pair() -> tuple[str, str]:
    """Two raw text keys whose home slot is the same slot of the 64-slot pool (scalar oracle)."""
    from decoy_engine.determinism import strategy_root
    from decoy_engine.determinism._derive import derive_index
    from decoy_engine.generation.pool import faker_key_bytes
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

    mask_key = strategy_root(THROWAWAY_KEY_PROVIDER.mask_key(), "faker")
    seen: dict[int, str] = {}
    for i in range(10_000):
        key = f"Zq{i:04d}k"
        slot = derive_index(mask_key, _AT18_NAMESPACE, faker_key_bytes(key), pool_size=_AT18_POOL)
        if slot in seen:
            return seen[slot], key
        seen[slot] = key
    raise AssertionError("no colliding pair in 10000 keys")


def _pinned_pool(columns: list[dict[str, Any]]) -> None:
    columns[1]["pool_size"] = _AT18_POOL
    columns[1]["namespace"] = _AT18_NAMESPACE


@pytest.mark.parametrize("route", ["whole", "chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at18_two_keys_on_one_home_slot_deliver_two_values(
    case: Case, route: str, request: pytest.FixtureRequest, tmp_path: Path
):
    """A lane that ran the `reuse` pick would give both keys the slot's one value."""
    a, b = _colliding_pair()
    delivered = _run(case, route, tmp_path, keys=[a, b, a, b], mutate=_pinned_pool)
    if delivered is None:
        return  # the documented decline of this route, checked by `_run`
    expect(request, f"AT-18-pinned-{route}", case.id)
    by_key = _by_key(delivered)[case.targets[0].label]
    assert by_key[a] != by_key[b]


@pytest.mark.parametrize("case", case_params("S+"))
def test_at18_scale_up_refuses_two_keys_on_one_home_slot_before_output(case: Case, tmp_path: Path):
    a, b = _colliding_pair()
    for rows in ([a, b, a, b], [b, a, a]):
        outcome = attempt_case(
            case, "whole", tmp_path / str(len(rows)), keys=rows, mutate=_pinned_pool
        )
        assert isinstance(outcome, Refused)
        assert outcome.code == "uniqueness_impossible"
