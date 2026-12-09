"""GEN-PER-COLUMN S2a: held columns under a byte ceiling (V7, V7b, V7c).

A plan with held columns reserves its held stage up front. When the stage does not fit, the run
takes the whole-table route and that route reserves or refuses by the rule it has on main. The
capacity floor is not edited.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution.out_of_core import _budget as ooc_budget
from decoy_engine.generation import _bounds, _streamed
from decoy_engine.generation._admission import classify_plan
from decoy_engine.generation._budget_ledger import GenerationBudgetExceeded, GenerationBudgetLedger
from decoy_engine.generation.stream import _table_stage
from decoy_engine.generation.stream._column_plan import plan_table_columns
from decoy_engine.generation.stream._preflight import (
    _payloads,
    _preflight,
    held_stage_bytes,
    legacy_pool_bytes,
)
from tests.unit.generation.stream._held_support import (
    CONSTANT,
    FORMULA,
    GROUP,
    SEQ,
    cells,
    legacy_calls,
    run,
)
from tests.unit.generation.stream._support import ipc_bytes
from tests.unit.generation.test_declared_types_routes import parts
from tests.unit.generation.unique._gu_e2_support import cfg, table

BAND = 1.3
ROWS = 2000
BATCH = 64


def _text(name: str) -> dict[str, Any]:
    return {"name": name, "type": "constant", "value": "x" * 40}


def _held(rows: int) -> dict[str, Any]:
    """A held column with a defensible bound: a unique categorical, one value per row."""
    return {
        "name": "h",
        "type": "categorical",
        "categories": [f"c{i}" for i in range(rows)],
        "unique": True,
    }


# The held column comes last, so every streamed column is kept: the held stage is dearer than the
# whole-table reservation.
HELD_LAST = [SEQ, GROUP, CONSTANT, _text("a"), _text("b"), _held(ROWS)]
# The held column comes first and many columns stream: the held stage is the cheaper one.
HELD_FIRST = [_held(ROWS), SEQ, GROUP, *(_text(f"s{i}") for i in range(8))]


def _needs(config: dict[str, Any]) -> tuple[int, int]:
    """The whole-table reservation and the held run's resident peak, as the run computes them."""
    prepared, _ = parts(config)
    admission = classify_plan(prepared)
    tables = _streamed._table_order(prepared)
    bounds = _bounds.compute_payload_bounds(prepared)
    legacy = sum(
        _bounds.legacy_table_bytes(int(t["row_count"]), _payloads(t, bounds)) for t in tables
    )
    legacy += max(
        _bounds.table_unique_peak(t, lambda c, t=t: bounds.get((t["name"], c["name"])) or 0)
        for t in tables
    )
    legacy += legacy_pool_bytes(tables, bounds, None)
    plans = {t["name"]: plan_table_columns(t, admission) for t in tables}
    held = _preflight(tables, bounds, lambda t: BATCH, None, column_plans=plans)
    return legacy, held.resident_peak()


def _ceiling(need: float) -> int:
    return int(need * BAND) + 1


def _tables_of(config: dict[str, Any]) -> dict[str, Any]:
    return run(config, batch_rows=BATCH)[1]


def test_a_ceiling_that_fits_the_whole_table_route_and_not_the_held_stage_runs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = cfg([table("t", ROWS, HELD_LAST)])
    legacy, held = _needs(config)
    assert legacy < held
    expected = _tables_of(config)
    ledger = GenerationBudgetLedger(_ceiling(legacy))
    with legacy_calls(monkeypatch) as calls:
        result, tables = run(config, batch_rows=BATCH, ledger=ledger)
    assert len(calls) == 1
    assert result.route.route == "legacy"
    assert ipc_bytes(tables["t"]) == ipc_bytes(expected["t"])


class _SpySink:
    bounded_write_batches = True

    def __init__(self) -> None:
        self.calls: list[str] = []

    def write_batches(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append("write_batches")

    def commit(self) -> None:
        self.calls.append("commit")

    def abort(self) -> None:
        self.calls.append("abort")


def test_a_ceiling_that_fits_neither_refuses_with_the_whole_table_message_before_the_sink() -> None:
    config = cfg([table("t", ROWS, HELD_LAST)])
    legacy, _ = _needs(config)
    prepared, kwargs = parts(config)
    sink = _SpySink()
    with pytest.raises(GenerationBudgetExceeded, match="whole-table generation needs"):
        _streamed.run_generation(
            prepared,
            batch_rows=BATCH,
            legacy_kwargs=kwargs,
            sink=sink,
            ledger=GenerationBudgetLedger(int(legacy)),
        )
    assert sink.calls == []


@pytest.mark.serial
def test_a_ceiling_that_fits_the_held_stage_runs_on_the_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = cfg([table("t", ROWS, HELD_FIRST)])
    legacy, held = _needs(config)
    assert held < legacy
    expected = _tables_of(config)
    ledger = GenerationBudgetLedger(_ceiling(held))
    with legacy_calls(monkeypatch) as calls:
        result, tables = run(config, batch_rows=BATCH, ledger=ledger)
    assert calls == []
    assert result.peak_reserved_bytes <= legacy
    assert ledger.charged_bytes == 0
    assert cells(tables["t"]) == cells(expected["t"])


def test_a_second_table_that_does_not_fit_is_chosen_before_the_first_is_drawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    small = table("a", 10, [SEQ, _held(10)])
    big = table("b", ROWS, HELD_LAST)
    config = cfg([small, big])
    legacy, held = _needs(config)
    assert legacy < held
    drawn: list[str] = []
    real = _table_stage.consume_table

    def spy(*args: Any, **kwargs: Any) -> None:
        drawn.append(args[1]["name"])
        real(*args, **kwargs)

    monkeypatch.setattr(_table_stage, "consume_table", spy)
    with legacy_calls(monkeypatch) as calls:
        run(config, batch_rows=BATCH, ledger=GenerationBudgetLedger(_ceiling(legacy)))
    assert len(calls) == 1
    assert drawn == []


# V7b ---------------------------------------------------------------------------------------------
def _stub_memory(mp: pytest.MonkeyPatch, nbytes: int) -> None:
    mp.setattr(ooc_budget, "detect_effective_memory_bytes", lambda: nbytes)


@pytest.mark.serial
def test_the_capacity_floor_refuses_a_listed_plan_at_the_memory_main_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = cfg(
        [
            table(
                "t",
                100,
                [SEQ, {"name": "who", "type": "faker", "faker_type": "city"}, dict(FORMULA)],
            )
        ]
    )
    prepared, _ = parts(config)
    floor = _bounds.generation_floor_bytes(prepared, classify_plan(prepared))
    assert floor > 0
    _stub_memory(monkeypatch, floor - 1)
    with pytest.raises(GenerationBudgetExceeded) as caught:
        run(config)
    assert caught.value.code == reasons.runtime.GENERATION_BUDGET_EXCEEDED
    _stub_memory(monkeypatch, floor)
    result, _ = run(config)
    assert result.route.route == "resident"


# V7c ---------------------------------------------------------------------------------------------
def _narrow_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    real = _streamed.compute_payload_bounds

    def narrow(config: dict[str, Any], snapshot: Any = None) -> dict[tuple[str, str], int | None]:
        return {**real(config, snapshot), ("t", "u"): 1}

    monkeypatch.setattr(_streamed, "compute_payload_bounds", narrow)


UNIQUE_EMAIL = {"name": "u", "type": "faker", "faker_type": "email", "unique": True}


def test_a_held_faker_value_wider_than_its_bound_raises_before_the_table_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = cfg([table("t", 30, [SEQ, dict(UNIQUE_EMAIL)])])
    _narrow_bound(monkeypatch)
    ledger = GenerationBudgetLedger(1 << 30)
    sink = _SpySink()
    prepared, kwargs = parts(config)
    with legacy_calls(monkeypatch) as calls:
        with pytest.raises(GenerationBudgetExceeded) as caught:
            _streamed.run_generation(
                prepared, batch_rows=7, legacy_kwargs=kwargs, sink=sink, ledger=ledger
            )
    assert calls == []
    assert caught.value.code == reasons.runtime.VALUE_EXCEEDS_DECLARED_BOUND
    assert "write_batches" not in sink.calls


def test_the_same_plan_without_a_ceiling_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    config = cfg([table("t", 30, [SEQ, dict(UNIQUE_EMAIL)])])
    _narrow_bound(monkeypatch)
    result, tables = run(config)
    assert result.route.route == "resident"
    assert tables["t"].num_rows == 30


# Retained batches ---------------------------------------------------------------------------------
@pytest.mark.serial
def test_the_held_stage_prices_the_arrow_allocation_of_many_small_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A held column first, then 64 constants at one row per batch: every batch of every column
    owns its own padded Arrow buffer, which a rows-times-width bound does not see."""
    rows = 200
    columns = [
        _held(rows),
        SEQ,
        *({"name": f"k{i}", "type": "constant", "value": i} for i in range(64)),
    ]
    config = cfg([table("t", rows, columns)])
    prepared, _ = parts(config)
    t = _streamed._table_order(prepared)[0]
    plan = plan_table_columns(t, classify_plan(prepared))
    bounds = _bounds.compute_payload_bounds(prepared)
    reserved = held_stage_bytes(t, plan, bounds, rows)
    seen: list[int] = []
    real = _table_stage.held_batches
    base = pa.total_allocated_bytes()

    def measure(*args: Any, **kwargs: Any) -> Any:
        seen.append(pa.total_allocated_bytes() - base)
        return real(*args, **kwargs)

    monkeypatch.setattr(_table_stage, "held_batches", measure)
    run(config, batch_rows=1)
    assert seen and seen[0] > 0, seen
    assert seen[0] <= reserved


# An irregular partition keeps far more batches than rows / max batch ---------------------------------
IRREGULAR_ROWS = 2000
IRREGULAR_BATCH = 100
IRREGULAR_BATCHES = 1 + (IRREGULAR_ROWS - IRREGULAR_BATCH)  # [100] + [1] * 1900


def _irregular_partition(name: str, rows: int) -> list[int]:
    return [IRREGULAR_BATCH] + [1] * (rows - IRREGULAR_BATCH)


def _irregular() -> tuple[dict[str, Any], dict[str, Any], Any, dict[Any, Any], Any]:
    columns = [
        _held(IRREGULAR_ROWS),
        SEQ,
        *({"name": f"k{i}", "type": "constant", "value": i} for i in range(64)),
    ]
    config = cfg([table("t", IRREGULAR_ROWS, columns)])
    prepared, _ = parts(config)
    t = _streamed._table_order(prepared)[0]
    admission = classify_plan(prepared)
    return (
        config,
        t,
        plan_table_columns(t, admission),
        _bounds.compute_payload_bounds(prepared),
        admission,
    )


@pytest.mark.serial
def test_the_live_reservation_counts_every_batch_of_an_irregular_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, t, plan, bounds, _ = _irregular()
    expected = held_stage_bytes(t, plan, bounds, IRREGULAR_BATCHES)
    seen: list[int] = []
    real = _table_stage.held_batches
    base = pa.total_allocated_bytes()

    def measure(*args: Any, **kwargs: Any) -> Any:
        seen.append(pa.total_allocated_bytes() - base)
        return real(*args, **kwargs)

    monkeypatch.setattr(_table_stage, "held_batches", measure)
    ledger = GenerationBudgetLedger(1 << 34)
    run(
        config,
        batch_rows=IRREGULAR_BATCH,
        partition=_irregular_partition,
        ledger=ledger,
    )
    assert ("held_stage:t", expected) in ledger.events
    assert seen and seen[0] <= expected


@pytest.mark.serial
def test_a_ceiling_between_the_regular_and_the_irregular_price_does_not_take_the_held_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, t, plan, bounds, _ = _irregular()
    prepared, _ = parts(config)
    plans = {"t": plan}

    def peak(batches: int) -> int:
        return _preflight(
            [t],
            bounds,
            lambda _t: IRREGULAR_BATCH,
            None,
            column_plans=plans,
            batches_of=lambda _t: batches,
        ).resident_peak()

    regular = peak(-(-IRREGULAR_ROWS // IRREGULAR_BATCH))
    irregular = peak(IRREGULAR_BATCHES)
    assert regular < irregular
    ceiling = int((regular + irregular) / 2 * BAND)
    with legacy_calls(monkeypatch) as calls:
        try:
            result, _tables = run(
                config,
                batch_rows=IRREGULAR_BATCH,
                partition=_irregular_partition,
                ledger=GenerationBudgetLedger(ceiling),
            )
        except GenerationBudgetExceeded as exc:
            # Refused by the whole-table rule, before any held stage was reserved.
            assert "whole-table generation needs" in str(exc)
        else:
            assert result.route.route == "legacy"
    assert len(calls) == 1
