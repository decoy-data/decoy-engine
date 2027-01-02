"""MEMLIMIT-REFUSE M4: a linked job the fallback would read whole for `sequential` is refused
before the read when the footers of the selected lazy tables already prove it cannot fit.

The host ceiling `H` is stubbed on `rf.kill_ceiling`, so each boundary is hit exactly. The byte
oracle is written out: the chain holds 40 text rows per table, four offset bytes per cell, so
customers (one column) is 160 bytes and accounts and orders (two columns each) are 320 each.
AT-2, AT-3, AT-4b, AT-5, AT-9 and AT-10 characterize behavior that exists before M4 and pass on
the base head. New symbols resolve inside the tests so the base head can collect them.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, errors, reasons
from decoy_engine.config import PipelineConfig, classify_table_kinds
from decoy_engine.execution import _pipeline_routing as routing
from decoy_engine.execution import _pipeline_routing_signals as signals
from decoy_engine.execution import _pipeline_sources, run_pipeline
from decoy_engine.execution._errors import ExecutionError, sequential_fit_counts
from decoy_engine.execution.pipeline import _lazy_input, _routing_facts
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline._memory_notice import NOTICE_FACTOR
from decoy_engine.profile import _lazy_csv, _lazy_identity
from decoy_engine.profile._lazy_csv import CsvLazySource
from decoy_engine.profile._readers import LazySource
from decoy_engine.progress import CallbackSink, PhaseEvent, WarningEvent, event_to_dict
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.reason_adapter import captured_record
from tests._declared_schema import declare_rest
from tests.unit.execution import _sample_run_support as sr

pytestmark = pytest.mark.filterwarnings("ignore")

ROWS = 40
REFUSED = getattr(
    reasons.runtime, "FK_SEQUENTIAL_CAPACITY_EXCEEDED", "fk_sequential_capacity_exceeded"
)
UNVERIFIED = getattr(reasons.route, "FK_SEQUENTIAL_FIT_UNVERIFIED", "fk_sequential_fit_unverified")
# The one memory notice of a run; it took the place of the sequential route's own warning.
NOTICE = reasons.route.MEMORY_MAY_NOT_FIT
KW: dict[str, Any] = {
    "engine_version": "m4-test",
    "out_of_core_threshold_rows": 1_000,
    "tuning": RunTuning(resident_fallback=True),
}
# Above the resolver floor (64 MiB) and not the default, so the refusal text shows the caller's.
BUDGET = 200_000_000
NAMES = ("customers", "accounts", "orders")
FULL_FLOOR = 800
PARQUET_FLOOR = 480  # customers (160) + orders (320)


@pytest.fixture(autouse=True)
def _linked_run(monkeypatch: pytest.MonkeyPatch, routing_overrides: Any) -> None:
    """The mask secret, and routing by the row thresholds the kwargs set (M3's setup)."""
    monkeypatch.setenv(sr.VAR, "ab" * 32)
    routing_overrides(byte_estimate=False)


# ---- fixtures ---------------------------------------------------------------------------------


def _job(
    tmp_path: Path,
    fmts: Mapping[str, str] | None = None,
    *,
    names: tuple[str, str, str] = NAMES,
    payload: tuple[str, str] = ("acct", "oid"),
    prefix: str = "C",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """`customers` <- `accounts` <- `orders`, one key namespace. `accounts.customer_id` is a child
    key and a parent key at once, so the FK dtype hazard fires and out-of-core declines."""
    ids = [f"{prefix}{i}" for i in range(ROWS)]
    cust, acct, orders = names
    data = {
        cust: pa.table({"customer_id": ids}),
        acct: pa.table({"customer_id": ids, payload[0]: [f"A{i}" for i in range(ROWS)]}),
        orders: pa.table({"customer_id": ids, payload[1]: [f"O{i}" for i in range(ROWS)]}),
    }
    fmt_of = {n: (fmts or {}).get(n, "parquet") for n in data}
    sources: dict[str, Any] = {}
    for name, table in data.items():
        path = tmp_path / f"{name}.{fmt_of[name]}"
        sources[name] = {"type": "file", "format": fmt_of[name], "path": str(path)}
        if fmt_of[name] == "csv":
            pacsv.write_csv(table, path)
            sources[name]["has_header"] = True
        else:
            pq.write_table(table, path)
    key = {"name": "customer_id", "strategy": "hash", "namespace": "cust"}
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": f"env:{sr.VAR}"},
        "sources": sources,
        "tables": [
            {"name": cust, "columns": [key]},
            {"name": acct, "columns": [key, {"name": payload[0], "strategy": "redact"}]},
            {"name": orders, "columns": [key, {"name": payload[1], "strategy": "redact"}]},
        ],
        "relationships": [_edge(cust, acct), _edge(acct, orders)],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"out_{n}.parquet")}
            for n in data
        },
    }
    cfg = PipelineConfig.model_validate(declare_rest(raw)).model_dump()
    return cfg, sr.lazy_sources(cfg)


def _edge(parent: str, child: str) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": ["customer_id"]},
        "children": [{"table": child, "columns": ["customer_id"]}],
        "orphan_policy": "preserve",
        "namespace": "cust",
    }


def _admission(
    cfg: dict[str, Any], sources: Mapping[str, Any], *, fidelity_report: bool = False
) -> tuple[Any, dict[str, str], Any]:
    registry = get_default_registry()
    facts = _routing_facts.build_routing_facts(
        cfg,
        dict(sources),
        registry=registry,
        source_loader_schemas=None,
        engine_version="m4-test",
        base_dir=None,
        instance_default_locale=None,
    )
    kinds = classify_table_kinds(cfg)
    got = routing.bounded_admission(
        facts.profile,
        plan=facts.plan,
        registry=registry,
        graph=facts.graph,
        caller_sources=dict(sources),
        config=cfg,
        table_kinds=kinds,
        has_generate_table="generate" in kinds.values(),
        has_mask_table=True,
        fidelity_report=fidelity_report,
        post_validation=False,
        vault_writer=None,
    )
    return facts, kinds, got


def _declined(cfg: dict[str, Any], sources: Mapping[str, Any]) -> None:
    """The precondition, from production facts: eligible, acyclic, no bounded route."""
    _facts, _kinds, got = _admission(cfg, sources)
    assert got.eligible, got
    assert not got.cyclic, got
    assert not got.admitted, got


class _Out:
    def __init__(self) -> None:
        self.events: list[Any] = []
        self.reads: list[Any] = []
        self.count_passes = 0
        self.csv_parses = 0
        self.error: ExecutionError | None = None

    def phases(self, name: str) -> list[PhaseEvent]:
        return [e for e in self.events if isinstance(e, PhaseEvent) and e.name == name]

    def notices(self) -> list[WarningEvent]:
        return [e for e in self.events if isinstance(e, WarningEvent) and e.code == NOTICE]

    def warnings(self) -> list[WarningEvent]:
        return [e for e in self.events if isinstance(e, WarningEvent)]


def _spies(monkeypatch: pytest.MonkeyPatch, out: _Out) -> None:
    real_materialize = _pipeline_sources.materialize_source

    def materialize(value: Any) -> Any:
        if isinstance(value, LazySource):
            out.reads.append(value)
        return real_materialize(value)

    monkeypatch.setattr(_lazy_input, "materialize_source", materialize)
    monkeypatch.setattr(_pipeline_sources, "materialize_source", materialize)

    real_count = _lazy_identity.LazyFileIdentity._count_pass

    def count(self: Any) -> Any:
        out.count_passes += 1
        return real_count(self)

    monkeypatch.setattr(_lazy_identity.LazyFileIdentity, "_count_pass", count)

    real_parse = _lazy_csv.read_csv_source

    def parse(*a: Any, **kw: Any) -> Any:
        out.csv_parses += 1
        return real_parse(*a, **kw)

    monkeypatch.setattr(_lazy_csv, "read_csv_source", parse)


def _go(
    monkeypatch: pytest.MonkeyPatch,
    cfg: dict[str, Any],
    sources: Mapping[str, Any],
    *,
    kill: int | None,
    budget: int | None = None,
) -> _Out:
    """Run the CLI-path job under a stubbed host ceiling; a refusal lands in `out.error`."""
    out = _Out()
    _spies(monkeypatch, out)
    monkeypatch.setattr(rf, "kill_ceiling", lambda: kill)
    extra: dict[str, Any] = {} if budget is None else {"out_of_core_budget_bytes": budget}
    try:
        run_pipeline(cfg, dict(sources), progress=CallbackSink(out.events.append), **extra, **KW)
    except ExecutionError as exc:
        out.error = exc
    return out


def _assert_figures(err: ExecutionError, bound: int, budget: int, kill: int) -> None:
    """The refusal text is the catalog summary; the three byte figures ride on the tagged record."""
    assert err.message == str(reasons.safe_reason_summary(err.code.namespace, err.code))
    record = captured_record(err)
    assert record is not None
    assert dict(record.context.counts) == sequential_fit_counts(bound, budget, kill)


def _assert_refused(out: _Out, cfg: dict[str, Any], *, bound: int, kill: int) -> None:
    err = out.error
    assert err is not None, "the run was not refused"
    assert err.code == REFUSED
    assert err.code in errors.CAPACITY_REASON_CODES
    _assert_figures(err, bound, BUDGET, kill)
    assert err.__cause__ is None
    assert err.__context__ is None
    assert out.reads == [], "a whole read ran before the refusal"
    assert out.phases("mask") == []
    assert not any(Path(t["path"]).exists() for t in cfg["targets"].values())


def _assert_one_notice(out: _Out, *, kill: int) -> None:
    assert out.error is None
    notices = out.notices()
    assert len(notices) == 1
    counts = dict(notices[0].reason.context.counts)
    assert counts["limit_bytes"] == kill
    assert counts["need_bytes"] * NOTICE_FACTOR > kill


# ---- AT-1 to AT-3: the lazy Parquet chain -----------------------------------------------------


def test_at_1_a_footer_floor_over_the_ceiling_refuses_before_any_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _job(tmp_path)
    _declined(cfg, sr.lazy_sources(cfg))
    out = _go(monkeypatch, cfg, sources, kill=FULL_FLOOR - 1, budget=BUDGET)
    _assert_refused(out, cfg, bound=FULL_FLOOR, kill=FULL_FLOOR - 1)


def test_at_2_a_floor_equal_to_the_ceiling_reads_and_runs_with_one_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Characterization: a bound equal to H is not over it.
    cfg, sources = _job(tmp_path)
    out = _go(monkeypatch, cfg, sources, kill=FULL_FLOOR, budget=BUDGET)
    assert len(out.reads) == 3
    _assert_one_notice(out, kill=FULL_FLOOR)


def test_at_3_a_large_ceiling_runs_and_m4_adds_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A job that fits gets no warning at all.
    cfg, sources = _job(tmp_path)
    out = _go(monkeypatch, cfg, sources, kill=10**15)
    assert len(out.reads) == 3
    assert out.error is None
    assert out.warnings() == []


# ---- AT-4: a resident caller table adds nothing before the read ------------------------------


def test_at_4_a_resident_table_is_not_priced_as_proven_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, _lazy = _job(tmp_path)
    accounts = sr.resident_sources(cfg)["accounts"]

    def mixed() -> dict[str, Any]:
        return {**sr.lazy_sources(cfg), "accounts": accounts}

    _declined(cfg, mixed())
    refused = _go(monkeypatch, cfg, mixed(), kill=PARQUET_FLOOR - 1, budget=BUDGET)
    _assert_refused(refused, cfg, bound=PARQUET_FLOOR, kill=PARQUET_FLOOR - 1)
    # At equality the two lazy tables are read and the run completes: charging the resident
    # accounts would refuse here.
    equal = _go(monkeypatch, cfg, mixed(), kill=PARQUET_FLOOR, budget=BUDGET)
    assert len(equal.reads) == 2
    _assert_one_notice(equal, kill=PARQUET_FLOOR)


def test_at_4b_a_resident_table_alone_cannot_refuse_two_uncounted_csvs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Characterization: the CSVs have no cached facts, so the pre-read floor is zero.
    cfg, _lazy = _job(tmp_path, {"customers": "csv", "orders": "csv"})
    accounts = sr.resident_sources(cfg)["accounts"]
    _declined(cfg, {**sr.lazy_sources(cfg), "accounts": accounts})
    out = _go(monkeypatch, cfg, {**sr.lazy_sources(cfg), "accounts": accounts}, kill=1)
    assert len(out.reads) == 2
    assert out.count_passes == 0
    _assert_one_notice(out, kill=1)


# ---- AT-5: CSV tables are priced only from facts already cached ------------------------------


def test_at_5_an_uncounted_csv_chain_adds_nothing_before_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Characterization: nothing counts a CSV before its whole read, so the floor is zero.
    cfg, sources = _job(tmp_path, dict.fromkeys(NAMES, "csv"))
    out = _go(monkeypatch, cfg, sources, kill=1)
    assert out.count_passes == 0
    assert len(out.reads) == 3
    _assert_one_notice(out, kill=1)


def test_at_5b_a_counted_csv_chain_refuses_from_its_cached_facts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _job(tmp_path, dict.fromkeys(NAMES, "csv"))
    for source in sources.values():
        source.footer_facts()
    out = _go(monkeypatch, cfg, sources, kill=1, budget=BUDGET)
    _assert_refused(out, cfg, bound=FULL_FLOOR, kill=1)
    assert out.count_passes == 0


def test_at_5c_a_mixed_chain_prices_only_the_parquet_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _job(tmp_path, {"accounts": "csv"})
    # The bounded profile parses a CSV sample before the check, so count parses inside it only.
    real_check = _lazy_input.check_before_whole_read
    inside: list[int] = []

    def watched(*a: Any, **kw: Any) -> None:
        before = spy_out.csv_parses
        try:
            real_check(*a, **kw)
        finally:
            inside.append(spy_out.csv_parses - before)

    spy_out = _Out()
    monkeypatch.setattr(_lazy_input, "check_before_whole_read", watched)
    _spies(monkeypatch, spy_out)
    monkeypatch.setattr(rf, "kill_ceiling", lambda: PARQUET_FLOOR - 1)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(cfg, dict(sources), out_of_core_budget_bytes=BUDGET, **KW)
    assert caught.value.code == REFUSED
    _assert_figures(caught.value, PARQUET_FLOOR, BUDGET, PARQUET_FLOOR - 1)
    assert inside == [0]
    assert spy_out.count_passes == 0
    assert spy_out.reads == []


# ---- AT-6 and AT-6b: the check is scoped, and asks for the ceiling only when it has a floor --


def _parquet_sources(tmp_path: Path) -> dict[str, Any]:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"k": [f"K{i}" for i in range(ROWS)]}), path)
    return {"t": LazySource(path)}


def _no_ceiling(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    def detect() -> int | None:
        asked.append("asked")
        return None

    monkeypatch.setattr(rf, "kill_ceiling", detect)
    return asked


@pytest.mark.parametrize(
    "admission",
    [
        None,
        (True, False, True, None, False, "pure_mask_fk"),  # admitted: out-of-core takes it
        (True, True, True, None, False, "pure_mask_fk"),  # cyclic
        (False, False, True, None, False, "generate_plus_mask"),  # not sequential eligible
    ],
    ids=["none", "admitted", "cyclic", "ineligible"],
)
def test_at_6_a_job_that_is_not_sequential_only_is_never_priced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, admission: tuple[Any, ...] | None
) -> None:
    from decoy_engine.execution.pipeline import _sequential_fit as sf

    asked = _no_ceiling(monkeypatch)
    sources = _parquet_sources(tmp_path)
    got = None if admission is None else routing.BoundedAdmission(*admission)
    sf.check_before_whole_read(sources, frozenset(sources), got, budget_bytes=None)
    assert asked == []


def test_at_6_a_sequential_only_job_asks_for_the_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The positive control for the cases above.
    from decoy_engine.execution.pipeline import _sequential_fit as sf

    asked = _no_ceiling(monkeypatch)
    sources = _parquet_sources(tmp_path)
    admission = routing.BoundedAdmission(True, False, True, None, True, "pure_mask_fk")
    sf.check_before_whole_read(sources, frozenset(sources), admission, budget_bytes=None)
    assert asked == ["asked"]


def test_at_6b_a_sequential_only_job_with_no_known_floor_never_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.pipeline import _sequential_fit as sf

    asked = _no_ceiling(monkeypatch)
    csv_path = tmp_path / "t.csv"
    pacsv.write_csv(pa.table({"k": ["a", "b"]}), csv_path)
    descriptor = {"type": "file", "format": "csv", "path": str(csv_path), "has_header": True}
    sources = {
        "csv": CsvLazySource.from_descriptor(descriptor, table="csv"),
        "missing": LazySource(tmp_path / "absent.parquet"),
    }
    admission = routing.BoundedAdmission(True, False, True, None, True, "pure_mask_fk")
    sf.check_before_whole_read(sources, frozenset(sources), admission, budget_bytes=None)
    assert asked == []


# ---- AT-7: the property equals the router's answer --------------------------------------------


def _route_of(cfg: dict[str, Any], sources: Mapping[str, Any], *, fidelity_report: bool) -> str:
    facts, kinds, _got = _admission(cfg, sources, fidelity_report=fidelity_report)
    try:
        route, _reason = signals.resolve_execution_route(
            facts.profile,
            execution_mode="auto",
            resolved_substrate="pandas",
            out_of_core_threshold_rows=1,
            full_frame_reject_rows=10**9,
            out_of_core_budget_bytes=None,
            use_byte_estimate_routing=False,
            use_probe_routing=False,
            config=cfg,
            engine_version="m4-test",
            plan=facts.plan,
            registry=get_default_registry(),
            graph=facts.graph,
            caller_sources=dict(sources),
            has_generate_table="generate" in kinds.values(),
            has_mask_table=True,
            table_kinds=kinds,
            sink=None,
            fidelity_report=fidelity_report,
            post_validation=False,
            vault_writer=None,
        )
    except ExecutionError:
        route = "rejected"
    return str(route)


def _star(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    ids = [f"P{i}" for i in range(20)]
    data = {"p": pa.table({"id": ids}), "c1": pa.table({"pid": ids}), "c2": pa.table({"pid": ids})}
    edges: list[sr.Edge] = [("p", ("id",), "c1", ("pid",)), ("p", ("id",), "c2", ("pid",))]
    return sr.build(tmp_path, data, edges)


def _cycle(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    ids = [f"P{i}" for i in range(20)]
    data = {"a": pa.table({"aid": ids, "bid": ids}), "b": pa.table({"bid": ids, "aid": ids})}
    edges: list[sr.Edge] = [("a", ("aid",), "b", ("aid",)), ("b", ("bid",), "a", ("bid",))]
    return sr.build(tmp_path, data, edges)


@pytest.mark.parametrize("case", ["chain", "star", "fidelity", "cycle"])
def test_at_7_the_property_agrees_with_the_router(tmp_path: Path, case: str) -> None:
    fidelity = case == "fidelity"
    if case == "star":
        cfg, sources = _star(tmp_path)
    elif case == "cycle":
        cfg, sources = _cycle(tmp_path)
    else:
        cfg, sources = _job(tmp_path)
    _facts, _kinds, got = _admission(cfg, sources, fidelity_report=fidelity)
    route = _route_of(cfg, sources, fidelity_report=fidelity)
    assert got.sequential_only == (route == "sequential"), (case, got, route)
    assert got.sequential_only == (case == "chain")


# ---- AT-8: no name, value or path reaches the refusal or its logs -----------------------------


def test_at_8_the_pre_read_refusal_is_value_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sentinels = ("SENTINELCUST", "SENTINELACCT", "SENTINELORD", "SENTINELCOL", "SENTINELVAL")
    cfg, sources = _job(
        tmp_path,
        names=("SENTINELCUST", "SENTINELACCT", "SENTINELORD"),
        payload=("SENTINELCOL1", "SENTINELCOL2"),
        prefix="SENTINELVAL",
    )

    def clean(text: str) -> None:
        for sentinel in sentinels:
            assert sentinel not in text
        assert str(tmp_path) not in text

    with caplog.at_level(logging.DEBUG, logger="decoy_engine"):
        out = _go(monkeypatch, cfg, sources, kill=FULL_FLOOR - 1, budget=BUDGET)
    err = out.error
    assert err is not None
    assert err.code == REFUSED
    for text in (str(err), repr(err), err.message):
        clean(text)
    for event in out.events:
        clean(repr(event))
        clean(str(event_to_dict(event)))
    for record in caplog.records:
        clean(record.getMessage())


# ---- AT-9 and AT-10 ---------------------------------------------------------------------------


def test_at_9_an_undetectable_ceiling_runs_with_no_refusal_and_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Characterization: no known H, so neither M4 nor M3 says anything.
    cfg, sources = _job(tmp_path)
    out = _go(monkeypatch, cfg, sources, kill=None)
    assert out.error is None
    assert len(out.reads) == 3
    assert out.warnings() == []


def test_at_10_known_footer_reads_no_data_and_counts_no_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.pipeline import _sequential_fit as sf

    parquet = _parquet_sources(tmp_path)["t"]
    csv_path = tmp_path / "t.csv"
    pacsv.write_csv(pa.table({"k": [f"K{i}" for i in range(ROWS)]}), csv_path)
    descriptor = {"type": "file", "format": "csv", "path": str(csv_path), "has_header": True}
    counted = CsvLazySource.from_descriptor(descriptor, table="t")
    counted.footer_facts()  # the one counting pass, taken before the spy
    out = _Out()
    _spies(monkeypatch, out)
    rows, schema = sf.known_footer(parquet) or (None, None)
    assert rows == ROWS
    assert schema is not None and schema.names == ["k"]
    assert sf.known_footer(CsvLazySource.from_descriptor(descriptor, table="t")) is None
    cached = sf.known_footer(counted)
    assert cached is not None and cached[0] == ROWS
    assert sf.known_footer(object()) is None
    assert out.count_passes == 0
    assert out.csv_parses == 0
