"""GEN-STREAM-ALL S1b-C: the pool rule. A3 (invariance), A15 (small pool), A16 (rule).

The legacy ten and the original certified pairs pool at any row count. A table no longer than
the pool is the pool in build order. The group A and B types keep the 50,000 row minimum.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.generation import _faker_pool, _streamed
from decoy_engine.generation._budget_ledger import GenerationBudgetExceeded, GenerationBudgetLedger
from decoy_engine.generation.pool import (
    DEFAULT_POOL_SIZE,
    faker_pool_resident_bytes,
    provider_init_bytes,
    run_faker_footprint,
)
from decoy_engine.generation.stream import _preflight
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.parity._fr0_support import prepared_config, run_resident, run_streamed
from tests.unit.generation.stream._support import faker_config, table_digest

ROWS = (1, 9_999, 10_000, 10_001, 49_999)
# (faker_type, locale): a legacy-ten type and an original certified pair.
RULE_CASES = (("city", None), ("first_name_female", "en_US"))


def _spy_builds(monkeypatch: pytest.MonkeyPatch) -> list[list[Any]]:
    """The value list of every pool build, in call order."""
    builds: list[list[Any]] = []
    real = _faker_pool.build_pool_values

    def spy(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        builds.append(list(out[0]))
        return out

    monkeypatch.setattr(_faker_pool, "build_pool_values", spy)
    return builds


def _column(table: Any) -> list[Any]:
    return list(table.column("v").to_pylist())


@pytest.mark.parametrize(("faker_type", "locale"), RULE_CASES)
@pytest.mark.parametrize("rows", ROWS)
def test_a_small_table_pools_and_builds_min_rows_pool_size_values(
    faker_type: str, locale: str | None, rows: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds = _spy_builds(monkeypatch)
    out = _column(run_resident(faker_config(faker_type, rows, locale=locale))["t"])
    assert len(builds) == 1
    assert len(builds[0]) == min(rows, DEFAULT_POOL_SIZE)
    assert len(out) == rows
    if rows <= DEFAULT_POOL_SIZE:
        assert out == builds[0]  # the column is the pool in build order
    else:
        assert set(out) <= set(builds[0])
        assert out != builds[0][:rows]  # indexed picks, not the pool front to back


@pytest.mark.parametrize(("faker_type", "locale"), RULE_CASES)
@pytest.mark.parametrize("rows", [1, 9_999, 10_000, 10_001])
def test_the_pandas_route_equals_the_streamed_route(
    faker_type: str, locale: str | None, rows: int
) -> None:
    cfg = faker_config(faker_type, rows, locale=locale)
    resident = _column(run_resident(cfg)["t"])
    legacy = _column(_generate_tables_from_config(prepared_config(cfg))["t"])
    assert legacy == resident


# Batch 1 over 10,000 rows is 10,000 sink writes; the small tables cover it.
@pytest.mark.parametrize(
    ("rows", "batch"),
    [(1, 1), (7, 1), (7, 7), (9_999, 7), (10_000, 4096), (10_001, 7), (10_001, 4096)],
)
def test_batch_cuts_and_the_sink_do_not_move_a_pooled_column(
    rows: int, batch: int, tmp_path: Path
) -> None:
    cfg = faker_config("city", rows)
    reference = table_digest(run_resident(cfg, batch_rows=rows)["t"])
    assert table_digest(run_resident(cfg, batch_rows=batch)["t"]) == reference
    _, sunk = run_streamed(cfg, tmp_path / "out", batch_rows=batch)
    assert table_digest(sunk["t"]) == reference


@pytest.mark.parametrize("rows", [1, 100, 49_999])
def test_ordinary_email_below_the_minimum_stays_per_row(
    rows: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    builds = _spy_builds(monkeypatch)
    run_resident(faker_config("email", rows, locale="en_US"))
    assert builds == []


def test_ordinary_email_pools_at_the_minimum(monkeypatch: pytest.MonkeyPatch) -> None:
    builds = _spy_builds(monkeypatch)
    run_resident(faker_config("email", _faker_pool.N_THRESHOLD))
    assert [len(b) for b in builds] == [DEFAULT_POOL_SIZE]


def test_pool_size_and_build_order_helpers() -> None:
    assert [_faker_pool.pool_size_for(n) for n in (1, 9, 10_000, 10_001, 10**7)] == [
        1,
        9,
        10_000,
        10_000,
        10_000,
    ]
    assert _faker_pool.pool_in_build_order(10_000) is True
    assert _faker_pool.pool_in_build_order(10_001) is False


# ---- A15: small-pool admission ------------------------------------------------------------------


def _nine_city(ledger: GenerationBudgetLedger) -> Any:
    config = prepared_config(faker_config("city", 9))
    return _streamed.run_generation(config, ledger=ledger, batch_rows=4)


def test_a_nine_row_column_reserves_a_nine_value_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[int, int]] = []
    real = faker_pool_resident_bytes

    def spy(pool_size: int, payload: int) -> int:
        seen.append((pool_size, payload))
        return real(pool_size, payload)

    from decoy_engine.generation import _column_streams

    monkeypatch.setattr(_preflight, "faker_pool_resident_bytes", spy)
    monkeypatch.setattr(_column_streams, "faker_pool_resident_bytes", spy)
    ledger = GenerationBudgetLedger(1 << 40)
    _nine_city(ledger)
    assert [size for size, _ in seen] == [9, 9]  # the preflight and the live reservation
    payload = seen[0][1]
    recorded = [n for stage, n in ledger.events if stage.startswith("faker_pool_build")]
    assert recorded == [real(9, payload)]
    assert real(9, payload) < real(DEFAULT_POOL_SIZE, payload)


@pytest.mark.serial
def test_the_calibrated_preflight_boundary_prices_the_small_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real admission rule, with `_fits` unpatched: a resident run is admitted when
    `need * (1 + band) < remaining`, so with C held for Faker's provider init and R the resident
    peak, `C + floor(R * (1 + band)) + 1` completes and one byte less refuses before any pool
    build. Pricing a 10,000 value pool for the nine-row column moves R and breaks this."""
    needs: list[int] = []
    real_fits = _streamed._fits

    def recording(ledger: GenerationBudgetLedger, need: int) -> bool:
        needs.append(need)
        return real_fits(ledger, need)

    monkeypatch.setattr(_streamed, "_fits", recording)
    config = faker_config("city", 9)
    init = provider_init_bytes(*run_faker_footprint(prepared_config(config), None))
    _nine_city(GenerationBudgetLedger(1 << 40))
    resident_peak = needs[-1]
    assert resident_peak >= faker_pool_resident_bytes(9, 0)
    # Priced at nine values: a 10,000 value pool alone would exceed the whole resident peak.
    assert resident_peak < faker_pool_resident_bytes(DEFAULT_POOL_SIZE, 0)
    ceiling = init + math.floor(resident_peak * (1 + _streamed._fit_band())) + 1
    assert _nine_city(GenerationBudgetLedger(ceiling)).mode == "resident"
    builds = _spy_builds(monkeypatch)
    with pytest.raises(GenerationBudgetExceeded) as err:
        _nine_city(GenerationBudgetLedger(ceiling - 1))
    assert "resident generation needs" in str(err.value)
    assert builds == []


def test_a_ceiling_of_exactly_the_small_pool_reservations_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One byte less refuses before any pool build; charging 10,000 slots would not fit."""
    monkeypatch.setattr(
        _streamed, "_fits", lambda ledger, need: True
    )  # the fit band is not under test
    probe = GenerationBudgetLedger(1 << 40)
    _nine_city(probe)
    assert _nine_city(GenerationBudgetLedger(probe.peak_bytes)).mode == "resident"
    builds = _spy_builds(monkeypatch)
    with pytest.raises(GenerationBudgetExceeded):
        _nine_city(GenerationBudgetLedger(probe.peak_bytes - 1))
    assert builds == []
