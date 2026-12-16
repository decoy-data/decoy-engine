"""MEMLIMIT-REFUSE M3: a memory verdict and a live notice for a linked `auto` job on `sequential`.

Every byte figure is computed from the production `lower_bound_bytes` over the same specs, and
the literal number is asserted beside it. The host ceiling `H` is stubbed on `rf.kill_ceiling`,
so each boundary is hit exactly. Do not delete a case, skip one or loosen an equality to pass.
AT-6d, AT-7 and the C- cases characterize behavior that exists before M3 and pass on the base
head. New symbols resolve inside the tests so the base head can collect them.
"""

from __future__ import annotations

import dataclasses
import logging
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given
from hypothesis import strategies as st

from decoy_engine import errors, reasons
from decoy_engine.config._csv_dialect import CsvDialect
from decoy_engine.execution import _pipeline_route_dispatch as _dispatch
from decoy_engine.execution import _pipeline_route_exec, run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core import resolve_budget
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline import _sequential_fit as sf
from decoy_engine.execution.pipeline._resident_bytes import (
    input_bytes,
    lazy_spec,
    lower_bound_bytes,
    pandas_bytes,
    resident_spec,
)
from decoy_engine.profile import _lazy_identity
from decoy_engine.profile._lazy_csv import CsvLazySource
from decoy_engine.profile._readers import LazySource
from decoy_engine.progress import CallbackSink, PhaseEvent, RouteEvent, WarningEvent, event_to_dict
from tests.unit.execution import _sample_run_support as sr

pytestmark = pytest.mark.filterwarnings("ignore")

REFUSED = getattr(
    reasons.runtime, "FK_SEQUENTIAL_CAPACITY_EXCEEDED", "fk_sequential_capacity_exceeded"
)
UNVERIFIED = getattr(reasons.route, "FK_SEQUENTIAL_FIT_UNVERIFIED", "fk_sequential_fit_unverified")
KW: dict[str, Any] = {"engine_version": "m3-test", "out_of_core_threshold_rows": 1_000}
EDGES: list[sr.Edge] = [("p", ("id",), "c1", ("pid",)), ("p", ("id",), "c2", ("pid",))]
RUN = pytest.mark.usefixtures("linked_run")


@pytest.fixture(autouse=True, scope="module")
def _hand_built_ctx_selects_no_exact_ints() -> Any:
    """A hand-built context has no compiled plan, so its exact-integer selection is empty; a
    real run keeps the production `lossless_int_columns`."""
    from decoy_engine.execution._fk_keys import LosslessInts

    real = sf.lossless_int_columns

    def pick(plan: Any, registry: Any, graph: Any, work: Any = None) -> Any:
        if isinstance(plan, SimpleNamespace):
            return LosslessInts({}, {})
        return real(plan, registry, graph, work)

    patch = pytest.MonkeyPatch()
    patch.setattr(sf, "lossless_int_columns", pick)
    yield
    patch.undo()


@pytest.fixture
def linked_run(monkeypatch: pytest.MonkeyPatch, routing_overrides: Any) -> None:
    """Run-level setup: the mask secret, and routing by the row thresholds the kwargs set, as the
    `seq_fk` R3 scenario does. Not autouse: a Hypothesis test takes no function-scoped fixture."""
    monkeypatch.setenv(sr.VAR, "ab" * 32)
    routing_overrides(byte_estimate=False)


def _ceiling(monkeypatch: pytest.MonkeyPatch, kill: int | None) -> list[str]:
    asked: list[str] = []

    def detect() -> int | None:
        asked.append("asked")
        return kill

    monkeypatch.setattr(rf, "kill_ceiling", detect)
    return asked


def _int_tables() -> dict[str, pa.Table]:
    """Three linked tables of 2, 3 and 4 rows, one int64 column each: 72 input bytes, and the
    largest table's pandas copy is 32 more."""
    return {
        "p": pa.table({"id": pa.array([1, 2], pa.int64())}),
        "c1": pa.table({"pid": pa.array([1, 2, 1], pa.int64())}),
        "c2": pa.table({"pid": pa.array([1, 2, 1, 2], pa.int64())}),
    }


def _text_tables() -> dict[str, pa.Table]:
    ids = [f"P{i}" for i in range(20)]
    return {
        "p": pa.table({"id": ids}),
        "c1": pa.table({"pid": ids}),
        "c2": pa.table({"pid": ids}),
    }


def _job(tmp_path: Path, data: dict[str, pa.Table], *, fmt: str = "parquet") -> tuple[Any, Any]:
    return sr.build(tmp_path, data, EDGES, fmt=fmt)


class _Run:
    def __init__(self) -> None:
        self.events: list[Any] = []
        self.sequential_calls = 0

    def phases(self, name: str) -> list[PhaseEvent]:
        return [e for e in self.events if isinstance(e, PhaseEvent) and e.name == name]

    def notices(self) -> list[WarningEvent]:
        return [e for e in self.events if isinstance(e, WarningEvent) and e.code == UNVERIFIED]


def _spy_sequential(monkeypatch: pytest.MonkeyPatch, run: _Run) -> None:
    real = _pipeline_route_exec.run_sequential

    def spy(*a: Any, **k: Any) -> Any:
        run.sequential_calls += 1
        return real(*a, **k)

    monkeypatch.setattr(_pipeline_route_exec, "run_sequential", spy)


def _go(monkeypatch: pytest.MonkeyPatch, cfg: Any, sources: Any, **extra: Any) -> tuple[Any, _Run]:
    run = _Run()
    _spy_sequential(monkeypatch, run)
    result = run_pipeline(cfg, sources, progress=CallbackSink(run.events.append), **KW, **extra)
    return result, run


# ---- AT-4: a bound beyond H refuses before the first mask phase ------------------------------


@RUN
def test_at_4_a_bound_over_the_ceiling_refuses_before_any_table_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 100)
    run = _Run()
    _spy_sequential(monkeypatch, run)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(cfg, data, progress=CallbackSink(run.events.append), **KW)
    err = caught.value
    assert err.code == REFUSED
    assert err.code in errors.CAPACITY_REASON_CODES
    assert "104" in err.message
    assert "100" in err.message
    assert err.__cause__ is None
    assert err.__context__ is None
    assert run.sequential_calls == 0
    assert run.phases("mask") == []
    assert not any(Path(t["path"]).exists() for t in cfg["targets"].values())


@RUN
def test_at_4b_a_bound_equal_to_the_ceiling_runs_with_one_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 104)
    _result, run = _go(monkeypatch, cfg, data)
    assert run.sequential_calls == 1
    assert len(run.notices()) == 1


@RUN
def test_at_4c_the_pandas_copy_of_the_largest_table_is_in_the_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 73)
    # Without the pandas term the bound is 72 and the job would run.
    with pytest.raises(ExecutionError) as caught:
        _go(monkeypatch, cfg, data)
    assert caught.value.code == REFUSED
    assert "104" in caught.value.message


# ---- AT-5: the notice, its counts and its place in the event order ---------------------------


@RUN
def test_at_5_an_unverified_run_gets_one_notice_with_three_counts_before_the_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 10_000)
    result, run = _go(monkeypatch, cfg, data)
    assert set(result.outputs) == set(data)
    notices = run.notices()
    assert len(notices) == 1
    notice = notices[0]
    assert notice.reason is not None
    assert dict(notice.reason.context.counts) == {
        "lower_bound_bytes": 104,
        "budget_bytes": resolve_budget(None).budget_bytes,
        "host_limit_bytes": 10_000,
    }
    order = run.events
    at = order.index(notice)
    route_at = next(i for i, e in enumerate(order) if isinstance(e, RouteEvent))
    mask_at = next(i for i, e in enumerate(order) if isinstance(e, PhaseEvent) and e.name == "mask")
    assert at < route_at
    assert at < mask_at


# ---- AT-6 family: unit tests of the gather on a hand-built context ---------------------------


def _ctx(
    sources: dict[str, Any],
    *,
    loader: Any = None,
    prepared: frozenset[str] = frozenset(),
    lazy: frozenset[str] = frozenset(),
    declared: Any = None,
) -> Any:
    return SimpleNamespace(
        caller_sources=sources,
        table_kinds=dict.fromkeys(sources, "mask"),
        source_loader=loader,
        prepared=SimpleNamespace(prepared=prepared, lazy=lazy),
        plan=SimpleNamespace(declared_casting=declared),
        registry=None,
        graph=None,
    )


def _parquet(path: Path, rows: int) -> LazySource:
    pq.write_table(pa.table({"v": pa.array(range(rows), pa.int64())}), path)
    return LazySource(path)


def test_at_6_the_largest_table_decides_not_the_sum_of_every_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = {
        name: _parquet(tmp_path / f"{name}.parquet", rows)
        for name, rows in (("a", 10), ("b", 20), ("c", 30))
    }
    # One table at a time: its read bytes plus its own pandas copy, 16 bytes a row.
    _ceiling(monkeypatch, 480)
    fit = sf.gather_sequential_fit(_ctx(sources))
    assert fit is not None
    assert fit.verdict == rf.UNKNOWN
    assert fit.lower_bound_bytes == 480
    assert fit.code == UNVERIFIED
    _ceiling(monkeypatch, 479)
    over = sf.gather_sequential_fit(_ctx(sources))
    assert over is not None
    assert over.verdict == rf.INSUFFICIENT
    assert over.code == REFUSED


def _csv(path: Path, rows: int = 3) -> CsvLazySource:
    path.write_text("a,b\n" + "".join(f"{i},x{i}\n" for i in range(rows)), encoding="utf-8")
    return CsvLazySource(path, dialect=CsvDialect(), table="t")


class _PassSpy:
    """Counts the CSV counting passes made while it is installed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tables: list[str] = []
        real = _lazy_identity.LazyFileIdentity._count_pass

        def spy(this: Any) -> Any:
            self.tables.append(this.table)
            return real(this)

        monkeypatch.setattr(_lazy_identity.LazyFileIdentity, "_count_pass", spy)


def test_at_6b_a_csv_table_with_cached_facts_is_priced_without_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _csv(tmp_path / "t.csv")
    facts = source.footer_facts()
    spy = _PassSpy(monkeypatch)
    _ceiling(monkeypatch, 1 << 40)
    fit = sf.gather_sequential_fit(_ctx({"t": source}))
    assert spy.tables == []
    assert fit is not None
    expected = lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema, charge_pandas=True)])
    assert fit.lower_bound_bytes == expected
    # Two string columns, three rows: 4-byte offsets in, 8-byte pointers in the pandas copy.
    assert expected == 3 * 4 * 2 + 3 * 8 * 2


def test_at_6c_a_csv_table_never_read_is_skipped_and_costs_no_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _csv(tmp_path / "t.csv")
    resident = pa.table({"k": pa.array([1, 2, 3], pa.int64())})
    spy = _PassSpy(monkeypatch)
    _ceiling(monkeypatch, 1 << 40)
    fit = sf.gather_sequential_fit(_ctx({"t": source, "r": resident}))
    assert spy.tables == []
    assert fit is not None
    # The resident table is a target with its pandas copy; the unread CSV adds nothing.
    assert fit.lower_bound_bytes == lower_bound_bytes([resident_spec(resident)])


@RUN
def test_at_6d_a_linked_csv_run_counts_each_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, lazy = _job(tmp_path, _text_tables(), fmt="csv")
    spy = _PassSpy(monkeypatch)
    _ceiling(monkeypatch, 1 << 40)
    run_pipeline(cfg, lazy, **KW)
    assert spy.tables
    assert set(Counter(spy.tables).values()) == {1}


def test_at_6e_shared_arrow_payload_adds_no_pandas_term(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pandas as pd

    frame = pd.DataFrame({"v": pd.array(range(40), dtype="int64[pyarrow]")})
    path = tmp_path / "shared.parquet"
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), path)
    source = LazySource(path)
    facts = source.footer_facts()
    input_floor = lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema, charge_pandas=False)])
    assert input_floor == 40 * 8
    _ceiling(monkeypatch, input_floor)
    fit = sf.gather_sequential_fit(_ctx({"s": source}))
    assert fit is not None
    assert fit.verdict == rf.UNKNOWN
    assert fit.lower_bound_bytes == input_floor


def test_at_6e_a_declared_cast_target_keeps_its_input_and_omits_its_pandas_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = pa.table({"v": pa.array(range(40), pa.int64())})
    declared = SimpleNamespace(columns=(SimpleNamespace(table="t", column="v"),))
    resident_input = input_bytes([resident_spec(table, charge_pandas=False)])
    _ceiling(monkeypatch, resident_input)
    fit = sf.gather_sequential_fit(_ctx({"t": table}, declared=declared))
    assert fit is not None
    assert fit.verdict == rf.UNKNOWN
    assert fit.lower_bound_bytes == resident_input
    # The same job with no declared cast is priced with its copy and is refused.
    refused = sf.gather_sequential_fit(_ctx({"t": table}))
    assert refused is not None
    assert refused.verdict == rf.INSUFFICIENT


# ---- AT-7, AT-8, AT-9: unpriced or out of scope ----------------------------------------------


@RUN
def test_at_7_without_a_ceiling_the_job_runs_with_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, None)
    result, run = _go(monkeypatch, cfg, data)
    assert set(result.outputs) == set(data)
    assert run.notices() == []
    assert run.sequential_calls == 1


@RUN
def test_at_8_a_forced_sequential_run_is_never_priced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 1)
    gathered: list[str] = []
    monkeypatch.setattr(sf, "gather_sequential_fit", lambda ctx: gathered.append("gathered"))
    result, run = _go(monkeypatch, cfg, data, execution_mode="sequential")
    assert set(result.outputs) == set(data)
    assert run.notices() == []
    assert gathered == []


@RUN
def test_at_9_a_loader_job_with_no_resident_input_gets_a_floor_of_zero_and_a_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _int_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 1)
    result, run = _go(
        monkeypatch,
        cfg,
        {},
        source_loader=lambda name: data[name],
        source_loader_schemas={n: t.schema for n, t in data.items()},
    )
    assert set(result.outputs) == set(data)
    notices = run.notices()
    assert len(notices) == 1
    assert notices[0].reason is not None
    assert dict(notices[0].reason.context.counts)["lower_bound_bytes"] == 0


def test_at_9_a_loader_job_prices_every_resident_input_and_only_a_prepared_pandas_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    small = pa.table({"v": pa.array(range(4), pa.int64())})
    large = pa.table({"w": pa.array(range(100), pa.int64())})
    other = pa.table({"x": pa.array(range(50), pa.int64())})
    _ceiling(monkeypatch, 1 << 40)
    ctx = _ctx(
        {"small": small, "large": large, "other": other},
        loader=lambda name: small,
        prepared=frozenset({"small"}),
    )
    fit = sf.gather_sequential_fit(ctx)
    assert fit is not None
    expected = lower_bound_bytes(
        [
            resident_spec(small, charge_pandas=True),
            resident_spec(large, charge_pandas=False),
            resident_spec(other, charge_pandas=False),
        ]
    )
    assert fit.lower_bound_bytes == expected
    assert expected == (4 + 100 + 50) * 8 + 4 * 8


# ---- AT-10: no table, column, path or value in the refusal or the notice ---------------------


@RUN
def test_at_10_neither_the_refusal_nor_the_notice_carries_a_name_path_or_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sentinels = ("SENTINELPARENT", "SENTINELCHILD", "SENTINELCOL", "SENTINELVAL")
    values = [f"SENTINELVAL{i}" for i in range(5)]
    data = {
        "SENTINELPARENT": pa.table({"SENTINELCOL": values}),
        "SENTINELCHILD": pa.table({"SENTINELCHILDCOL": values}),
    }
    cfg, _lazy = sr.build(
        tmp_path,
        data,
        [("SENTINELPARENT", ("SENTINELCOL",), "SENTINELCHILD", ("SENTINELCHILDCOL",))],
    )

    def clean(text: str) -> None:
        for sentinel in sentinels:
            assert sentinel not in text
        assert str(tmp_path) not in text

    _ceiling(monkeypatch, 10)
    with caplog.at_level(logging.DEBUG, logger="decoy_engine"):
        with pytest.raises(ExecutionError) as caught:
            run_pipeline(cfg, data, **KW)
    assert caught.value.code == REFUSED
    for text in (str(caught.value), repr(caught.value), caught.value.message):
        clean(text)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None

    events: list[Any] = []
    _ceiling(monkeypatch, 1 << 40)
    with caplog.at_level(logging.DEBUG, logger="decoy_engine"):
        run_pipeline(cfg, data, progress=CallbackSink(events.append), **KW)
    notices = [e for e in events if isinstance(e, WarningEvent) and e.code == UNVERIFIED]
    assert len(notices) == 1
    clean(repr(notices[0]))
    clean(str(event_to_dict(notices[0])))
    for record in caplog.records:
        clean(record.getMessage())


# AT-11 lives in test_fk_capacity_refusal.py and AT-12 in tests/unit/profile/test_lazy_csv.py.

# ---- AT-13: the bound helper and the verdict ladder ------------------------------------------

_ROWS = st.integers(min_value=1, max_value=40)


def _int_table(rows: int) -> pa.Table:
    return pa.table({"v": pa.array(range(rows), pa.int64())})


@given(st.lists(_ROWS, min_size=1, max_size=5), st.data())
def test_at_13_serial_floor_is_resident_input_plus_the_largest_single_copy(
    sizes: list[int], data: st.DataObject
) -> None:
    from decoy_engine.execution.pipeline._resident_bytes import serial_floor

    tables = {f"t{i}": _int_table(n) for i, n in enumerate(sizes)}
    resident = {n: resident_spec(t, charge_pandas=False) for n, t in tables.items()}
    chosen = data.draw(st.lists(st.sampled_from(sorted(tables)), unique=True, min_size=1))
    floor = serial_floor(resident, dict.fromkeys(chosen))
    copies = [pandas_bytes([dataclasses.replace(resident[n], charge_pandas=True)]) for n in chosen]
    assert floor == input_bytes(resident.values()) + max(copies)
    assert serial_floor(resident, {}) == input_bytes(resident.values())
    grown = {**resident, "extra": resident_spec(_int_table(3), charge_pandas=False)}
    assert serial_floor(grown, dict.fromkeys(chosen)) >= floor


@given(st.lists(_ROWS, min_size=1, max_size=4), st.integers(min_value=0, max_value=4000))
def test_at_13_the_sequential_gather_never_proves_a_fit(sizes: list[int], kill: int) -> None:
    tables = {f"t{i}": _int_table(n) for i, n in enumerate(sizes)}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rf, "kill_ceiling", lambda: kill)
        fit = sf.gather_sequential_fit(_ctx(tables))
    assert fit is not None
    assert fit.verdict in (rf.UNKNOWN, rf.INSUFFICIENT)
    assert (fit.verdict == rf.INSUFFICIENT) == (fit.lower_bound_bytes > kill)


# ---- Characterization: what M3 must not change (green on the base head and on the new head) --


@RUN
def test_c_2_a_forced_full_frame_or_out_of_core_linked_run_is_not_priced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _text_tables()
    cfg, _lazy = _job(tmp_path, data)
    _ceiling(monkeypatch, 1 << 40)
    gathered: list[str] = []

    def fail_on_call(ctx: Any) -> None:
        gathered.append("gathered")
        raise AssertionError("a job off the sequential route is priced")

    monkeypatch.setattr(sf, "gather_sequential_fit", fail_on_call)
    run_pipeline(cfg, data, execution_mode="full_frame", engine_version="m3-test")
    run_pipeline(cfg, data, engine_version="m3-test", out_of_core_threshold_rows=1)
    assert gathered == []


@RUN
def test_c_4_c_5_pricing_leaves_the_decision_and_the_output_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _text_tables()
    cfg, _lazy = _job(tmp_path, data)
    decisions: list[Any] = []
    real = _dispatch.execute_route

    def spy(ctx: Any, decision: Any, *a: Any, **k: Any) -> Any:
        decisions.append(decision)
        return real(ctx, decision, *a, **k)

    monkeypatch.setattr(_dispatch, "execute_route", spy)
    _ceiling(monkeypatch, None)
    unpriced = run_pipeline(cfg, data, **KW)
    _ceiling(monkeypatch, 1 << 40)
    priced = run_pipeline(cfg, data, **KW)
    assert [d.route for d in decisions] == ["sequential", "sequential"]
    assert [d.resident_fit for d in decisions] == [None, None]
    for name in data:
        assert priced.outputs[name].equals(unpriced.outputs[name])


# ---- A payload the run never converts to exact integers keeps its Arrow buffers --------------


@RUN
def test_an_untouched_nullable_arrow_payload_adds_no_pandas_term(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pandas as pd

    child = pa.Table.from_pandas(
        pd.DataFrame(
            {
                "pid": pd.array([1, 2, 1, 2], dtype="int64"),
                "payload": pd.array([1, None, 3, 4], dtype="int64[pyarrow]"),
            }
        ),
        preserve_index=False,
    )
    data = {"p": pa.table({"id": pa.array([1, 2], pa.int64())}), "c1": child}
    cfg, _lazy = sr.build(tmp_path, data, [("p", ("id",), "c1", ("pid",))])
    resident_input = input_bytes([resident_spec(t, charge_pandas=False) for t in data.values()])
    # The key is converted (4 rows of int64); the payload is not, so it adds nothing.
    ceiling = resident_input + 4 * 8
    _ceiling(monkeypatch, ceiling)
    _result, run = _go(monkeypatch, cfg, data)
    assert run.sequential_calls == 1
    notices = run.notices()
    assert len(notices) == 1
    assert notices[0].reason is not None
    assert dict(notices[0].reason.context.counts)["lower_bound_bytes"] == ceiling


def test_a_selected_null_free_arrow_key_is_charged_its_copy() -> None:
    # The sequential converter copies every selected integer column, nulls or not.
    def chunk() -> pa.Table:
        frame = pd.DataFrame({"pid": pd.array([1, 2], dtype="int64[pyarrow]")})
        return pa.Table.from_pandas(frame, preserve_index=False)

    child = pa.concat_tables([chunk(), chunk()])
    assert child.column("pid").num_chunks == 2
    assert pandas_bytes([resident_spec(child, exact_ints={"pid"})]) == 32
    assert pandas_bytes([resident_spec(child, exact_ints=set())]) == 0


def test_a_selected_float_key_is_not_charged_a_copy() -> None:
    # The converter re-reads only integer-typed columns, so a float key keeps its buffers.
    frame = pd.DataFrame({"pid": pd.array([1.0, 2.0, 3.0, 4.0], dtype="double[pyarrow]")})
    table = pa.Table.from_pandas(frame, preserve_index=False)
    assert pandas_bytes([resident_spec(table, exact_ints={"pid"})]) == 0
