"""`place` maps a uniform draw into the closed window and never onto a declared day."""

from __future__ import annotations

import random

import numpy as np

from decoy_engine.generation.statistical.sentinel_draw import open_spans, place, place_many

TPD = 1000


def _on_declared(tick: int, days: set[int]) -> bool:
    return tick // TPD in days


def test_place_stays_in_the_window_and_off_declared_days() -> None:
    rnd = random.Random(7)
    for _ in range(400):
        lo = rnd.randrange(0, 20_000)
        hi = lo + rnd.randrange(0, 12_000)
        days = {rnd.randrange(0, 40) for _ in range(rnd.randrange(0, 6))}
        spans = open_spans(lo, hi, days, TPD)
        if not spans:
            assert all(_on_declared(t, days) for t in range(lo, hi + 1, 1))
            continue
        draws = [rnd.random() for _ in range(30)] + [0.0, 0.9999999999]
        ticks = [place(u, spans) for u in draws]
        many = place_many(np.asarray(draws), spans)
        assert list(many) == ticks
        for t in ticks:
            assert lo <= t <= hi and not _on_declared(t, days)


def test_the_last_calendar_day_needs_no_day_after_it() -> None:
    last = 3_652_058  # a day number near the calendar end
    assert open_spans(last * TPD, last * TPD + TPD - 1, {last}, TPD) == []
