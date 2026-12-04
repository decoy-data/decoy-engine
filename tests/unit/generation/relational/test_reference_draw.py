"""GEN-VECTOR-STREAMS S3: `draw_reference_keys` is the per-row reference draw, batched.

The oracle is the pre-S3 loop written out. Every case checks the values and the generator state:
the cardinality repair and the next batch read the same `random.Random`.
"""

from __future__ import annotations

import random
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.generation import _synthesize_derived as sd
from decoy_engine.generation.relational import draw_reference_keys
from decoy_engine.generators.derivation import with_table

_PARENT = [f"K{i:05d}" for i in range(1000)]
_W = [float(i + 1) for i in range(1000)]
_SEEDS = (0, 1, 12345, 2**61 - 1)
_SIZES = (1, 7, 4095, 4096, 4097, 9000)


def _per_row(
    rng: random.Random,
    vals: list[Any],
    dist: str,
    w: list[Any] | None,
    offset: int,
    size: int,
) -> list[Any]:
    out: list[Any] = []
    for i in range(offset, offset + size):
        if dist == "sequential":
            out.append(vals[i % len(vals)])
        elif dist == "weighted":
            out.append(rng.choices(vals, weights=w, k=1)[0])
        else:
            out.append(rng.choice(vals))
    return out


@pytest.mark.parametrize("seed", _SEEDS)
@pytest.mark.parametrize("size", _SIZES)
def test_weighted_batch_equals_per_row_choices_and_state(seed: int, size: int) -> None:
    r1, r2 = random.Random(seed), random.Random(seed)
    out = draw_reference_keys(r1, _PARENT, "weighted", _W, 0, size)
    assert type(out) is list
    assert out == _per_row(r2, _PARENT, "weighted", _W, 0, size)
    assert r1.getstate() == r2.getstate()


@pytest.mark.parametrize("seed", _SEEDS)
@pytest.mark.parametrize("size", _SIZES)
def test_weighted_without_weights_equals_per_row(seed: int, size: int) -> None:
    r1, r2 = random.Random(seed), random.Random(seed)
    out = draw_reference_keys(r1, _PARENT, "weighted", None, 0, size)
    assert out == _per_row(r2, _PARENT, "weighted", None, 0, size)
    assert r1.getstate() == r2.getstate()


def test_weighted_is_independent_of_the_batch_split() -> None:
    split, whole = random.Random(5), random.Random(5)
    pieces: list[Any] = []
    offset = 0
    for size in (4095, 1, 4096, 3, 5000):
        pieces.extend(draw_reference_keys(split, _PARENT, "weighted", _W, offset, size))
        offset += size
    assert pieces == draw_reference_keys(whole, _PARENT, "weighted", _W, 0, offset)
    assert split.getstate() == whole.getstate()


def test_sequential_uses_the_global_row_and_draws_nothing() -> None:
    r = random.Random(3)
    before = r.getstate()
    out = draw_reference_keys(r, _PARENT, "sequential", None, 9997, 7)
    assert out == ["K00997", "K00998", "K00999", "K00000", "K00001", "K00002", "K00003"]
    assert r.getstate() == before


def _raised(w: list[Any], size: int) -> BaseException:
    with pytest.raises((ValueError, TypeError)) as caught:
        _per_row(random.Random(1), _PARENT, "weighted", w, 0, size)
    return caught.value


@pytest.mark.parametrize(
    "w",
    [[0.0] * 1000, [float("nan")] + [1.0] * 999, ["x"] * 1000],
    ids=["zero-total", "nan", "text"],
)
def test_invalid_weights_raise_todays_error(w: list[Any]) -> None:
    want = _raised(w, 5)
    with pytest.raises(type(want)) as got:
        draw_reference_keys(random.Random(1), _PARENT, "weighted", w, 0, 5)
    assert str(got.value) == str(want)


def test_size_zero_draws_nothing_and_checks_no_weights() -> None:
    r = random.Random(1)
    before = r.getstate()
    assert draw_reference_keys(r, _PARENT, "weighted", [0.0] * 1000, 0, 0) == []
    assert r.getstate() == before


def test_unknown_distribution_keeps_per_row_choice() -> None:
    r1, r2 = random.Random(9), random.Random(9)
    assert draw_reference_keys(r1, _PARENT, "zipf", None, 0, 500) == [
        r2.choice(_PARENT) for _ in range(500)
    ]
    assert r1.getstate() == r2.getstate()


def test_whole_table_weighted_with_bounds_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    col = with_table(
        {
            "name": "pid",
            "type": "reference",
            "reference_table": "par",
            "reference_column": "k",
            "distribution": "weighted",
            "weights": _W,
            "min_per_parent": 1,
            "max_per_parent": 20,
        },
        "child",
    )
    pools = {"par": pa.table({"k": _PARENT})}
    got = sd._reference(col, 5000, 7, None, pools)
    monkeypatch.setattr(sd, "draw_reference_keys", _per_row_adapter)
    assert got == sd._reference(col, 5000, 7, None, pools)


def _per_row_adapter(
    rng: random.Random, vals: Any, dist: str, w: Any, offset: int, size: int
) -> list[Any]:
    return _per_row(rng, vals, dist, w, offset, size)


class _CountingRandom(random.Random):
    def __init__(self, seed: int) -> None:
        super().__init__(seed)
        self.calls: list[int] = []

    def choices(
        self, population: Any, weights: Any = None, *, cum_weights: Any = None, k: int = 1
    ) -> list[Any]:  # type: ignore[override]
        self.calls.append(k)
        return super().choices(population, weights, cum_weights=cum_weights, k=k)


def test_weighted_batch_calls_choices_once() -> None:
    r = _CountingRandom(4)
    out = draw_reference_keys(r, _PARENT, "weighted", _W, 0, 7)
    assert r.calls == [7]
    assert out == _per_row(random.Random(4), _PARENT, "weighted", _W, 0, 7)
