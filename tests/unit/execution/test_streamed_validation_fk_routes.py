"""EXPECT-OFF-ROUTE S3: validators run on the bounded FK routes and never pick one.

A job with a `validators:` block takes the route the same job takes without it on the out-of-core and
sequential FK routes. Every configured check runs on the bytes the route publishes, a failing check
commits nothing, and a plain callable sink (which cannot take a table back) is the one case that
keeps the job resident. The out-of-core and sequential reports equal the full-frame report for
cell, paired and keyed checks.

Mutations these tests kill (plan section 10): M3 (the inner commit runs before the session
finishes), M4 (the source slice restarts at row 0), M9 and M16 (pending keyed state), M10 (a
validator guard returns to `_sequential_eligible`), M12 (resident completion removed).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import ValidatorFailedError
from decoy_engine.reasons import Operation, PublicationState
from tests._routing_overrides import override_routing
from tests.parity import test_phase_d_d3a_validators_ooc as ooc

pytestmark = pytest.mark.filterwarnings("ignore")

# (route name, run kwargs). The sequential route is picked by the byte-estimate switch, as in the
# compiler's own sequential cases, so the job takes it without a forced mode.
ROUTES = {
    "out_of_core": {},
    "sequential": {"execution_mode": "sequential"},
}
_PASSING = [
    ooc._v("column_in_set", {"child": ["memo"]}, allowed_values=[f"m{i}" for i in range(6)]),
    ooc._v("regex_match", {"parent": ["code"]}, pattern=".*"),
]
_FAILING = [ooc._v("regex_match", {"parent": ["code"]}, pattern="^$")]


def _dir(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    return path


def _facts(result: Any) -> tuple[str, str]:
    return ooc.mode(result)


def _statuses(result: Any) -> list[str]:
    report = result.quality_metrics["validation"]["validators"]
    return [r["status"] for r in report["results"]]


@pytest.mark.parametrize("route", ROUTES)
def test_validators_take_the_route_the_same_job_takes_without_them(
    route: str, tmp_path: Path
) -> None:
    kwargs = ROUTES[route]
    bare_cfg, tables = ooc.standard(_dir(tmp_path, "bare"), validators=[])
    with_cfg, _ = ooc.standard(_dir(tmp_path, "with"), validators=_PASSING)
    bare = ooc.run(bare_cfg, tables, **kwargs)
    with_validators = ooc.run(with_cfg, tables, **kwargs)
    assert _facts(with_validators) == _facts(bare)
    for name in ("parent", "child"):
        assert with_validators.outputs[name].equals(bare.outputs[name])


@pytest.mark.parametrize("route", ROUTES)
def test_every_configured_check_reports_its_result(route: str, tmp_path: Path) -> None:
    cfg, tables = ooc.standard(tmp_path, validators=_PASSING)
    result = ooc.run(cfg, tables, **ROUTES[route])
    assert _statuses(result) == ["passed", "passed"]


@pytest.mark.parametrize("route", ROUTES)
def test_a_failing_check_publishes_nothing(route: str, tmp_path: Path) -> None:
    cfg, tables = ooc.standard(tmp_path, validators=_FAILING)
    sink = ooc.CountingSink(tmp_path / "published")
    with pytest.raises(ValidatorFailedError):
        ooc.run(cfg, tables, sink=sink, **ROUTES[route])
    assert sink.commits == 0
    assert sink.aborts == 1
    assert not (tmp_path / "published").exists()
    evidence = sink.publication_evidence
    assert evidence.state is not PublicationState.PUBLISHED
    assert evidence.last_operation is not Operation.COMMIT


@pytest.mark.parametrize("route", ROUTES)
def test_a_passing_run_commits_once_through_the_sink(route: str, tmp_path: Path) -> None:
    cfg, tables = ooc.standard(tmp_path, validators=_PASSING)
    sink = ooc.CountingSink(tmp_path / "published")
    ooc.run(cfg, tables, sink=sink, **ROUTES[route])
    assert (sink.commits, sink.aborts) == (1, 0)
    assert sorted(p.name for p in (tmp_path / "published").glob("*.parquet")) == [
        "child.parquet",
        "parent.parquet",
    ]


@pytest.mark.parametrize("route", ROUTES)
def test_the_report_equals_the_full_frame_report(route: str, tmp_path: Path) -> None:
    cfg, tables = ooc.standard(tmp_path)  # every allowlisted validator, failures in both tables
    got = ooc.outcome(cfg, tables, **ROUTES[route])
    assert got[0] == "failed"
    assert got == ooc.outcome(cfg, tables, full=True)


# --- V5: a paired check reads the source rows that match each published batch -------------------


def _paired_job(tmp_path: Path, strategy: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    columns = ooc._columns()
    columns["parent"] = [
        ooc._trunc("code", "code_ns", length=100)
        if c["name"] == "code" and strategy == "keep"
        else c
        for c in columns["parent"]
    ]
    validators = [ooc._v("leak_check", {"parent": ["code"]}, min_rows=5)]
    tables = ooc._tables()
    return ooc.job(tmp_path, tables, columns, validators), tables


@pytest.mark.parametrize("route", ROUTES)
def test_leak_check_fails_a_no_op_column_on_a_bounded_route(route: str, tmp_path: Path) -> None:
    cfg, tables = _paired_job(tmp_path, "keep")
    got = ooc.outcome(cfg, tables, **ROUTES[route])
    assert got[0] == "failed", "a column the route left as it found it must fail leak_check"
    assert got == ooc.outcome(cfg, tables, full=True)


@pytest.mark.parametrize("route", ROUTES)
def test_leak_check_passes_a_masked_column_on_a_bounded_route(route: str, tmp_path: Path) -> None:
    cfg, tables = _paired_job(tmp_path, "masked")
    got = ooc.outcome(cfg, tables, **ROUTES[route])
    assert got[0] == "ok"
    assert got == ooc.outcome(cfg, tables, full=True)


def test_a_loader_only_sequential_run_loads_each_scoped_table_once(tmp_path: Path) -> None:
    cfg, tables = _paired_job(tmp_path, "keep")
    loaded: list[str] = []

    def loader(name: str) -> pa.Table:
        loaded.append(name)
        return tables[name]

    schemas = {name: table.schema for name, table in tables.items()}
    expected = ooc.outcome(cfg, tables, full=True)
    try:
        ooc.run(
            cfg,
            {},
            execution_mode="sequential",
            source_loader=loader,
            source_loader_schemas=schemas,
        )
        got: tuple[str, Any] = ("ok", None)
    except ValidatorFailedError as exc:
        import dataclasses

        got = ("failed", dataclasses.replace(exc.report, elapsed_ms=0.0))
    assert got == expected
    assert sorted(loaded) == ["child", "parent"], "each table is loaded exactly once"


# --- V8: keyed checks on a bounded route give the full-frame report -----------------------------


def _orphan_job(tmp_path: Path, policy: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    tables = ooc._tables()
    child = tables["child"]
    parent_ids = child.column("parent_id").to_pylist()
    parent_ids[2] = "p-missing"
    parent_ids[5] = None
    tables["child"] = child.set_column(
        child.schema.get_field_index("parent_id"), "parent_id", pa.array(parent_ids, pa.string())
    )
    validators = [{"name": "fk_intact"}, {"name": "no_orphan_children"}]
    cfg = ooc.job(tmp_path, tables, ooc._columns(), validators)
    cfg["relationships"][0]["orphan_policy"] = policy
    return cfg, tables


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("policy", ["preserve", "remap", "warn"])
def test_keyed_checks_equal_the_full_frame_report(route: str, policy: str, tmp_path: Path) -> None:
    cfg, tables = _orphan_job(tmp_path, policy)
    got = ooc.outcome(cfg, tables, **ROUTES[route])
    assert got == ooc.outcome(cfg, tables, full=True)


# --- the one job that stays resident: a plain callable sink -------------------------------------


def _small_fk(tmp_path: Path, validators: list[dict[str, Any]]) -> tuple[Any, Any]:
    return ooc.standard(tmp_path, validators=validators)


def _delivering(calls: list[str]) -> Any:
    def deliver(table: str, _data: pa.Table) -> None:
        calls.append(table)

    return deliver


@override_routing(byte_estimate=False)
def test_validators_with_a_plain_callable_sink_take_a_resident_route(tmp_path: Path) -> None:
    bare_cfg, tables = _small_fk(_dir(tmp_path, "bare"), [])
    with_cfg, _ = _small_fk(_dir(tmp_path, "with"), _PASSING)
    bare = ooc.run(bare_cfg, tables, sink=_delivering([]))
    assert ooc.mode(bare)[0] == "sequential", "the control job must take a bounded route"
    calls: list[str] = []
    result = ooc.run(with_cfg, tables, sink=_delivering(calls))
    assert ooc.mode(result) == ("full_frame", "validators_need_transactional_sink")
    assert sorted(calls) == ["child", "parent"], "each table reaches the callable exactly once"


@override_routing(byte_estimate=False)
def test_a_failing_check_hands_a_plain_callable_nothing(tmp_path: Path) -> None:
    cfg, tables = _small_fk(tmp_path, _FAILING)
    calls: list[str] = []
    with pytest.raises(ValidatorFailedError):
        ooc.run(cfg, tables, sink=_delivering(calls))
    assert calls == []
