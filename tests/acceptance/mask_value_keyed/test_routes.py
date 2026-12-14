"""AT-4, AT-5, AT-7 (job seed), AT-18: the same output on every route, and the operator that ran."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.errors import ConfigError
from tests.acceptance.mask_value_keyed._cases import Case, case_params
from tests.acceptance.mask_value_keyed._delivery import ROUTES, Delivered, run_case
from tests.acceptance.mask_value_keyed._expect import expect


def _by_key(d: Delivered) -> dict[str, dict[Any, Any]]:
    return {t.label: d.by_key(t) for t in d.case.targets}


def _run(case: Case, route: str, tmp: Path, **kwargs: Any) -> Delivered:
    """`run_case`, except that a route that declines the job is a recorded skip: a skipped backend
    gives no passing evidence, and the reason names the decline code."""
    try:
        return run_case(case, route, tmp, **kwargs)
    except ConfigError as exc:
        if "not out-of-core-compatible" not in str(exc):
            raise
        reason = str(exc).split("(")[-1].split(")")[0]
        pytest.skip(f"{route} declines {case.id}: {reason}")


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
    whole = run_case(case, "whole", tmp_path / "w", keys=keys)
    chunked = run_case(case, "chunked", tmp_path / "c", keys=keys, ledger=True)
    assert any(r.get("chunked") for r in chunked.records), chunked.records
    assert _by_key(whole) == _by_key(chunked)


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("R", "CAT"))
def test_at5_route_equals_whole_frame(
    case: Case, route: str, request: pytest.FixtureRequest, tmp_path: Path
):
    keys = [k for k in _keys(case) if k is not None]
    whole = run_case(case, "whole", tmp_path / "w", keys=keys)
    other = _run(case, route, tmp_path / "r", keys=keys, ledger=True)
    expect(request, f"AT-5-{route}", case.id)
    assert _by_key(whole) == _by_key(other)


@pytest.mark.parametrize("route", ["chunked", "sequential", "out_of_core"])
@pytest.mark.parametrize("case", case_params("CG", "FD", "CP", "NC"))
def test_at5_other_strategies_deliver_on_the_route(case: Case, route: str, tmp_path: Path):
    """Position-drawn strategies are not compared with the whole frame yet (S3 to S6 make them
    value-keyed); each must still deliver on the route, or the route must decline the job."""
    keys = [k for k in _keys(case) if k is not None]
    _run(case, route, tmp_path, keys=keys, ledger=True)


@pytest.mark.parametrize("route", sorted(ROUTES))
@pytest.mark.parametrize("case", case_params(only=("R",)))
def test_at7_job_seed_does_not_move_the_output(
    case: Case, route: str, request: pytest.FixtureRequest, tmp_path: Path
):
    keys = _keys(case)
    a = _run(case, route, tmp_path / "a", keys=keys, seed=1)
    b = _run(case, route, tmp_path / "b", keys=keys, seed=2)
    expect(request, f"AT-7-seed-{route}", case.id)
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
    expect(request, f"AT-18-{route}", case.id)
    assert _by_key(whole) == _by_key(other)
    assert len(set(other.values())) == len(set(keys))
