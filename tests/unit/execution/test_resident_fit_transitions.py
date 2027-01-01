"""NONFK-OOM S4c: the resident-fit checks that run before the route exists.

AT-C6b, AT-C11b, AT-C13, AT-C16, AT-C16b, AT-C19, AT-C20 and AT-C21 of
docs/plans/2026-11-19-nonfk-oom.md. The host ceiling `H` is stubbed so each boundary is hit
exactly, and every byte figure comes from the production lower bound over the same table. Do not
delete a cell, skip one or loosen an equality to pass.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, reasons
from decoy_engine.execution import _pipeline_full_frame as full_frame
from decoy_engine.execution import _pipeline_sources, run_pipeline
from decoy_engine.execution import out_of_core as ooc
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._transforms_table import null_bearing_int_columns
from decoy_engine.execution.pipeline import (
    _lazy_input,
    _memory_notice,
    lazy_spec,
    lower_bound_bytes,
    resident_spec,
)
from decoy_engine.execution.pipeline import _resident_bytes as rb
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.profile._readers import LazySource
from tests.acceptance._f06_support import ISO_DATE, column, config, validate
from tests.parity import _f2_mixed_support as mixed
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _transform_testkit as tk
from tests.unit.execution._mapped_support import backing_bytes, mapped_slice

pytestmark = pytest.mark.filterwarnings("ignore")

CODE_UNVERIFIED = reasons.route.NONFK_FULL_FRAME_UNVERIFIED
CODE_REFUSED = reasons.runtime.NONFK_FULL_FRAME_CAPACITY_EXCEEDED
ROWS = 50
KW = {"engine_version": "s4c-test", "auto_chunk_threshold_rows": 10, "chunk_size_rows": 16}
FULL_FRAME_KW = {**KW, "auto_chunk": False}
KEPT = 40  # rows a transform keeps; enough that no column is near-unique


def _ceiling(monkeypatch: pytest.MonkeyPatch, kill: int) -> None:
    monkeypatch.setattr(ooc, "detect_effective_memory_bytes", lambda: kill)


def _static(monkeypatch: pytest.MonkeyPatch, value: int | None = 1) -> None:
    monkeypatch.setattr(rf, "_static_estimate", lambda ctx, names: value)


def _lb(table: pa.Table) -> int:
    return lower_bound_bytes([_transform_spec(table)])


def _clean(err: BaseException) -> None:
    assert err.__cause__ is None
    assert err.__context__ is None


def _transform_spec(table: pa.Table) -> rb.TableBytesSpec:
    """The pre-transform check prices the transform frame: every null-bearing integer. The caller
    table's own bytes are not a floor, so the spec holds the reread only."""
    return rb.caller_table_spec(table, exact_ints=null_bearing_int_columns(table))


def _footer_bytes(lazy: LazySource, *, pandas: bool) -> int:
    facts = lazy.footer_facts()
    return lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema, charge_pandas=pandas)])


def _needs_resident_column() -> dict[str, Any]:
    """A declared column that keeps a run resident: its `output_format` renders after masking."""
    return column(
        "start",
        logical_type="date",
        parse_format=ISO_DATE,
        output_format=ISO_DATE,
        error_policy="null",
    )


def _declared_job(tmp_path: Path, rows: int = ROWS) -> tuple[dict[str, Any], LazySource]:
    """A lazy Parquet table the run must read whole (a formatted declared column)."""
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"start": pa.array(["2020-01-02"] * rows)}), path)
    cols = [_needs_resident_column()]
    cfg = validate(config(cols, source_path=str(path), table="t"))
    cfg["sources"]["t"]["format"] = "parquet"
    return cfg, LazySource(path)


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every whole read of a lazy source, by each way the engine makes one."""
    seen: list[str] = []
    real_materialize = _pipeline_sources.materialize_source
    real_to_table = LazySource.to_table

    def materialize(value: Any) -> Any:
        seen.append("materialize_source")
        return real_materialize(value)

    def to_table(self: LazySource, *a: Any, **k: Any) -> Any:
        seen.append("to_table")
        return real_to_table(self, *a, **k)

    monkeypatch.setattr(_pipeline_sources, "materialize_source", materialize)
    monkeypatch.setattr(_lazy_input, "materialize_source", materialize)
    monkeypatch.setattr(LazySource, "to_table", to_table)
    return seen


@pytest.fixture
def routed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, dict[str, Any]]]:
    """The decision and keywords each full-frame continuation received."""
    seen: list[tuple[Any, dict[str, Any]]] = []
    real = full_frame.run_full_frame_route

    def spy(ctx: Any, decision: Any, **kwargs: Any) -> Any:
        seen.append((decision, kwargs))
        return real(ctx, decision, **kwargs)

    monkeypatch.setattr(full_frame, "run_full_frame_route", spy)
    return seen


# ---- AT-C16, AT-C16b: the footer bound before a whole read -------------------------------


def test_at_c16_a_footer_bound_beyond_the_kill_ceiling_refuses_before_any_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reads: list[str]
) -> None:
    cfg, lazy = _declared_job(tmp_path)
    needed = _footer_bytes(lazy, pandas=False)
    assert needed > 0
    _ceiling(monkeypatch, needed - 1)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(cfg, {"t": lazy}, tuning=RunTuning(resident_fallback=True), **KW)
    assert caught.value.code == CODE_REFUSED
    _clean(caught.value)
    assert reads == []


@pytest.mark.parametrize(
    "above", [0, 1, 50], ids=["bound-equals-H", "above-the-bound", "far-above"]
)
def test_at_c16_a_bound_at_or_under_the_kill_ceiling_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reads: list[str], above: int
) -> None:
    # The bound sits between A (0.85 H) and H: evidence in that range never refuses.
    cfg, lazy = _declared_job(tmp_path)
    _ceiling(monkeypatch, _footer_bytes(lazy, pandas=False) + above)
    run_pipeline(cfg, {"t": lazy}, tuning=RunTuning(resident_fallback=True), **KW)
    assert reads, "the table was never read, so the boundary proved nothing"


def test_at_c16_a_lazy_table_the_executor_reads_whole_is_refused_before_it_is_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route-time half: priced at its full bound in `decide_route`, before the executor's
    `resolve_resident_sources` reads it."""
    # No declared cast and no transform: nothing reshapes the table, so its footer bytes are held
    # whole with the run and priced at the route.
    table = pa.table({"s": [f"value-{i % 9}" for i in range(ROWS)]})
    cfg = tk.single_table_config(tmp_path, table)
    lazy = LazySource(Path(cfg["sources"]["t"]["path"]))
    resolved: list[str] = []
    monkeypatch.setattr(
        full_frame._psrc, "resolve_resident_sources", lambda *a, **k: resolved.append("resolve")
    )
    _ceiling(monkeypatch, _footer_bytes(lazy, pandas=True) - 1)
    _static(monkeypatch)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(cfg, {"t": lazy}, **FULL_FRAME_KW)
    assert caught.value.code == CODE_REFUSED
    _clean(caught.value)
    assert resolved == []


def test_at_c6b_a_subset_job_refused_before_its_read_leaves_no_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.pipeline import _subset_stage
    from decoy_engine.subset import sample_request

    roots: list[Path] = []
    real = _subset_stage.stage_scratch

    def spy(**kw: Any) -> Any:
        scope = real(**kw)

        class _Spy:
            def __enter__(self) -> Any:
                arena = scope.__enter__()
                roots.append(Path(arena.local_path()))
                return arena

            def __exit__(self, *exc: Any) -> Any:
                return scope.__exit__(*exc)

        return _Spy()

    monkeypatch.setattr(_subset_stage, "stage_scratch", spy)
    monkeypatch.setenv("SUB_STOP_TEST_SECRET", "ab" * 32)
    cfg, lazy = _declared_job(tmp_path)
    _ceiling(monkeypatch, 1)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(
            cfg,
            {"t": lazy},
            tuning=RunTuning(resident_fallback=True),
            subset_request=sample_request(cfg, rows=20),
            **KW,
        )
    assert caught.value.code == CODE_REFUSED
    assert roots, "the subset stage never opened its scratch root"
    assert not any(root.exists() for root in roots)


# ---- AT-C11b, AT-C13, AT-C19: what step P leaves alone -----------------------------------


def _fk_job(tmp_path: Path, **transforms: Any) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    parent = pa.table({"id": [f"p{i}" for i in range(20)], "note": [f"n{i}" for i in range(20)]})
    child = pa.table(
        {"cid": [f"c{i}" for i in range(20)], "parent_id": [f"p{i}" for i in range(20)]}
    )
    return tk.fk_config(tmp_path, parent, child, **transforms), {"parent": parent, "child": child}


def _notice_reads_its_own_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The memory notice and its proven floor read the limit too; these tests count the checks."""
    monkeypatch.setattr(_memory_notice, "memory_limit", lambda: (1 << 40, False))


def test_at_c11b_a_foreign_key_job_is_not_priced_before_its_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reads: list[str]
) -> None:
    fk_cfg, _ = _fk_job(tmp_path)
    fk_lazy = {n: LazySource(Path(s["path"])) for n, s in fk_cfg["sources"].items()}
    detected: list[str] = []
    monkeypatch.setattr(rf, "kill_ceiling", lambda: detected.append("asked") or 1)
    _notice_reads_its_own_limit(monkeypatch)
    # Fidelity rules the bounded route out, so the pre-pass reads both tables whole.
    run_pipeline(
        fk_cfg, fk_lazy, tuning=RunTuning(resident_fallback=True), fidelity_report=True, **KW
    )
    assert "materialize_source" in reads
    assert detected == []

    # The same kind of read with no foreign key does ask for the ceiling.
    flat, lazy = _declared_job(tmp_path)
    monkeypatch.setattr(rf, "kill_ceiling", lambda: detected.append("asked") or (1 << 40))
    run_pipeline(flat, {"t": lazy}, tuning=RunTuning(resident_fallback=True), **KW)
    assert detected == ["asked"]


def _csv_loader_job(tmp_path: Path) -> tuple[dict[str, Any], pa.Table]:
    """A CSV source, which has no footer: only a loader can hand its rows to the engine."""
    table = pa.table({"s": [f"v{i % 5}" for i in range(ROWS)], "n": [i % 7 for i in range(ROWS)]})
    cfg = support.make_cfg(
        [support.redact_col("s"), support.pass_col("n")],
        path=support.write_source(table, tmp_path / "t.parquet"),
    )
    csv = tmp_path / "t.csv"
    table.to_pandas().to_csv(csv, index=False)
    cfg["sources"]["t"] = {"type": "file", "format": "csv", "has_header": True, "path": str(csv)}
    return cfg, table


def test_at_c13_a_csv_source_has_no_footer_and_runs_unverified(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    routed: list[tuple[Any, dict[str, Any]]],
) -> None:
    cfg, table = _csv_loader_job(tmp_path)
    _ceiling(monkeypatch, 1 << 40)
    _static(monkeypatch)
    with caplog.at_level(logging.INFO, logger=rf.__name__):
        got = run_pipeline(
            cfg,
            {},
            source_loader=lambda name: table,
            source_loader_schemas={"t": table.schema},
            **FULL_FRAME_KW,
        )
    assert got.outputs["t"].num_rows == ROWS
    fit = routed[-1][0].resident_fit
    assert (fit.verdict, fit.code) == ("UNKNOWN", CODE_UNVERIFIED)
    lines = [r.getMessage() for r in caplog.records if r.name == rf.__name__]
    assert lines == [f"resident fit unverified: {CODE_UNVERIFIED}"]


def test_at_c13_a_source_with_no_readable_footer_is_not_priced_before_its_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reads: list[str]
) -> None:
    cfg, lazy = _declared_job(tmp_path)

    def no_footer(self: LazySource) -> Any:
        raise OSError("no footer")

    # `LazySource` reads Parquet only, so a footer that cannot be read stands in for CSV.
    monkeypatch.setattr(LazySource, "footer_facts", no_footer)
    _ceiling(monkeypatch, 1)  # a priced table would be refused
    run_pipeline(cfg, {"t": lazy}, tuning=RunTuning(resident_fallback=True), **KW)
    assert "materialize_source" in reads


def test_at_c19_a_loader_job_has_a_schema_and_no_row_count_so_it_runs_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, routed: list[tuple[Any, dict[str, Any]]]
) -> None:
    table = pa.table({"s": [f"v{i % 5}" for i in range(ROWS)], "n": list(range(ROWS))})
    path = support.write_source(table, tmp_path / "t.parquet")
    cfg = support.make_cfg([support.redact_col("s"), support.pass_col("n")], path=path)
    loaded: list[str] = []

    def loader(name: str) -> pa.Table:
        loaded.append(name)
        return table

    _ceiling(monkeypatch, 1 << 40)
    _static(monkeypatch)
    got = run_pipeline(
        cfg, {}, source_loader=loader, source_loader_schemas={"t": table.schema}, **FULL_FRAME_KW
    )
    assert got.outputs["t"].num_rows == ROWS
    fit = routed[-1][0].resident_fit
    assert (fit.verdict, fit.code) == ("UNKNOWN", CODE_UNVERIFIED)
    assert loaded == ["t"]


# ---- AT-C20: the transform copy ----------------------------------------------------------


def _transform_job(tmp_path: Path) -> tuple[dict[str, Any], pa.Table]:
    # Low cardinality: a near-unique column is a risk column, and a risk column never proves a fit.
    # `n` carries nulls, so the transform frame rereads it as an exact integer: the one charge.
    table = pa.table(
        {
            "s": [f"value-{i % 9}" for i in range(ROWS)],
            "n": pa.array([None if i % 7 == 0 else i % 7 for i in range(ROWS)], pa.int64()),
        }
    )
    cfg = tk.single_table_config(
        tmp_path,
        table,
        transforms=[{"op": "limit", "n": KEPT}],
        columns=[{"name": "s", "strategy": "redact"}],
    )
    return cfg, table


@pytest.fixture
def copies(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each stage a refusal must come before: the transform copy and the route decision."""
    from decoy_engine.execution import _pipeline_context, _transforms_prepare, _transforms_table

    seen: list[str] = []

    def spy(owner: Any, name: str) -> None:
        real = getattr(owner, name)

        def wrapped(*a: Any, **k: Any) -> Any:
            seen.append(name)
            return real(*a, **k)

        monkeypatch.setattr(owner, name, wrapped)

    spy(_transforms_prepare, "apply_resident_table")
    spy(_transforms_table, "to_transform_frame")
    spy(_pipeline_context, "decide_route")
    return seen


def test_at_c20_a_resident_table_whose_transform_copy_cannot_fit_is_refused_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, copies: list[str]
) -> None:
    cfg, table = _transform_job(tmp_path)
    needed_bytes = _lb(table)
    assert needed_bytes == lower_bound_bytes([_transform_spec(table)])  # only the reread refuses
    assert rb.input_bytes([_transform_spec(table)], count_unproven=False) == 0
    _ceiling(monkeypatch, needed_bytes - 1)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(cfg, {"t": table}, **KW)
    assert caught.value.code == CODE_REFUSED
    _clean(caught.value)
    assert copies == []


def _arrow_backed_job(tmp_path: Path, *, shared_strings: bool) -> tuple[dict[str, Any], pa.Table]:
    """An int64[pyarrow] column plus a low-cardinality string column to redact.

    The transform frame hands an Arrow-backed pandas column the same buffers, so it adds no bytes;
    a plain `object` string column is a real copy.
    """
    strings = [f"value-{i % 9}" for i in range(ROWS)]
    frame = pd.DataFrame(
        {
            "n": pd.array(list(range(ROWS)), dtype="int64[pyarrow]"),
            "s": pd.array(strings, dtype="large_string[pyarrow]" if shared_strings else "object"),
        }
    )
    table = pa.Table.from_pandas(frame, preserve_index=False)
    cfg = tk.single_table_config(
        tmp_path,
        table,
        transforms=[{"op": "limit", "n": 1}],
        columns=[{"name": "s", "strategy": "redact"}],
    )
    return cfg, table


def test_at_c20c_a_pandas_copy_that_shares_the_input_buffers_is_not_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation M-A2: charge a column that is not an exact int; the refusal below then fires."""
    cfg, table = _arrow_backed_job(tmp_path, shared_strings=True)
    assert _lb(table) == 0  # every pandas column shares and a caller table adds no input
    _ceiling(monkeypatch, 1)  # any charge for a shared column would exceed it
    _static(monkeypatch)
    got = run_pipeline(cfg, {"t": table}, **FULL_FRAME_KW)
    assert got.outputs["t"].num_rows == 1


def test_at_c20c_a_binary_column_the_frame_reuses_is_not_charged(tmp_path: Path) -> None:
    """Only an exact int is charged: 4,096 one-byte values fit a 30,000 ceiling."""

    rows = 4096
    frame = pd.DataFrame({"b": pd.array([b"x"] * rows, dtype=pd.ArrowDtype(pa.binary()))})
    table = pa.Table.from_pandas(frame, preserve_index=False)
    cfg = tk.single_table_config(
        tmp_path,
        table,
        transforms=[{"op": "limit", "n": 1}],
        columns=[{"name": "b", "strategy": "redact"}],
    )
    assert _lb(table) == 0
    rf.check_pre_transform(
        cfg, {"t": table}, SimpleNamespace(edges=[]), "auto", kill_ceiling_bytes=30_000
    )


def test_at_c20_a_lazy_fallback_source_is_read_once_then_refused_before_its_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, copies: list[str], reads: list[str]
) -> None:
    # One null-bearing integer column: the footer bound (8 bytes a row) passes the ceiling, and the
    # transform frame's exact-integer reread (9 bytes a row) is what the pre-transform check
    # refuses once the source has been read.
    table = pa.table(
        {"n": pa.array([None if i % 7 == 0 else i % 7 for i in range(ROWS)], pa.int64())}
    )
    cfg = tk.single_table_config(
        tmp_path,
        table,
        transforms=[{"op": "limit", "n": KEPT}],
        columns=[{"name": "n", "strategy": "passthrough"}],
    )
    cfg["post_scan"] = {"integrity": True}
    lazy = LazySource(Path(cfg["sources"]["t"]["path"]))
    _ceiling(monkeypatch, _lb(table) - 1)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(cfg, {"t": lazy}, tuning=RunTuning(resident_fallback=True), **KW)
    assert caught.value.code == CODE_REFUSED
    _clean(caught.value)
    assert reads.count("materialize_source") == 1
    assert copies == []


@pytest.mark.parametrize("edge", ["bound-equals-H", "bound-equals-A"])
def test_at_c20_a_bound_in_the_gap_runs_and_caps_the_verdict_at_unverified(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    routed: list[tuple[Any, dict[str, Any]]],
    edge: str,
) -> None:
    cfg, table = _transform_job(tmp_path)
    needed_bytes = _lb(table)
    kill = needed_bytes
    if edge == "bound-equals-A":
        kill = int(needed_bytes / rf.RESIDENT_ADMISSION_FRACTION)
        while rf.admission_ceiling_bytes(kill) > needed_bytes:
            kill -= 1
        while rf.admission_ceiling_bytes(kill) < needed_bytes:
            kill += 1
    assert rf.admission_ceiling_bytes(kill) <= needed_bytes <= kill
    _ceiling(monkeypatch, kill)
    _static(monkeypatch)
    got = run_pipeline(cfg, {"t": table}, **FULL_FRAME_KW)
    assert got.outputs["t"].num_rows == KEPT
    # The rows left after the transform would fit alone; the copy before it might not.
    fit = routed[-1][0].resident_fit
    assert (fit.verdict, fit.code) == ("UNKNOWN", CODE_UNVERIFIED)


def test_at_c20_a_bound_under_the_admission_ceiling_leaves_the_verdict_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, routed: list[tuple[Any, dict[str, Any]]]
) -> None:
    cfg, table = _transform_job(tmp_path)
    _ceiling(monkeypatch, _lb(table) * 20)
    _static(monkeypatch)
    run_pipeline(cfg, {"t": table}, **FULL_FRAME_KW)
    assert routed[-1][0].resident_fit.verdict == "FIT"


@pytest.mark.serial
def test_at_c20_a_mapped_caller_slice_is_capped_unverified_and_never_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 2-row slice of a 32 MiB mapping under a 1 MiB ceiling. The refusal floor leaves the
    backing out, so nothing raises; the FIT bound counts it, so the check does not answer
    `None` (it constrains nothing) but caps the verdict at `UNKNOWN`."""
    sliced = pa.table({"s": ["a", "b"], "n": mapped_slice(tmp_path, "n", [1, 2]).column("n")})
    cfg = tk.single_table_config(
        tmp_path,
        sliced,
        transforms=[{"op": "limit", "n": 1}],
        columns=[{"name": "s", "strategy": "redact"}],
    )
    assert backing_bytes(sliced) >= 16 << 20
    fit = rf.check_pre_transform(
        cfg, {"t": sliced}, SimpleNamespace(edges=[]), "auto", kill_ceiling_bytes=1 << 20
    )
    assert fit is not None
    assert (fit.verdict, fit.code) == ("UNKNOWN", CODE_UNVERIFIED)
    assert fit.lower_bound_bytes < 1 << 20


def test_at_c20_a_forced_mode_or_a_foreign_key_job_is_not_priced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, table = _transform_job(tmp_path)
    asked: list[str] = []
    monkeypatch.setattr(rf, "kill_ceiling", lambda: asked.append("asked") or 1)
    _notice_reads_its_own_limit(monkeypatch)
    run_pipeline(cfg, {"t": table}, execution_mode="full_frame", **KW)
    # A linked `auto` job routes to `sequential`, which asks the ceiling once for its own check
    # (M3). The no-FK pre-transform and resident-fit checks never price it.
    gathered: list[str] = []
    real_gather = rf.gather_resident_fit
    monkeypatch.setattr(
        rf,
        "gather_resident_fit",
        lambda *a, **k: gathered.append("gathered") or real_gather(*a, **k),
    )
    fk_cfg, tables = _fk_job(
        tmp_path, parent_transforms=[{"op": "filter", "expression": "id != ''"}]
    )
    fk_asked: list[str] = []
    monkeypatch.setattr(rf, "kill_ceiling", lambda: fk_asked.append("asked") or 10**15)
    run_pipeline(fk_cfg, tables, **KW)
    assert asked == []
    assert gathered == []
    assert fk_asked == ["asked"]
    monkeypatch.setattr(rf, "kill_ceiling", lambda: asked.append("asked") or 1)

    # The same transform job under `auto` does ask for the ceiling (here it refuses).
    with pytest.raises(ExecutionError):
        run_pipeline(cfg, {"t": table}, **KW)
    assert asked == ["asked"]


# ---- AT-C21: a mixed job that declines after generation ----------------------------------


def _mixed_job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any], int]:
    child = mixed.child_table(pa.array(list(range(40)), pa.int64()))
    cfg = mixed.mixed_config(tmp_path, child, coupled=False)
    lazy = LazySource(Path(cfg["sources"][mixed.CHILD]["path"]))
    return cfg, {mixed.CHILD: lazy}, child.num_rows


def _run_mixed(cfg: dict[str, Any], sources: dict[str, Any]) -> Any:
    return run_pipeline(
        cfg,
        sources,
        engine_version=mixed.ENGINE_VERSION,
        key_provider=mixed.key_provider(),
        **mixed.LANE_KW,
    )


@pytest.fixture
def declined(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Force every mixed run to decline at runtime; record each resolve of the sources."""
    from decoy_engine.execution import _pipeline_mixed_route as mixed_route

    monkeypatch.setattr(mixed_route, "_runtime_decline", lambda *a, **k: "forced_for_test")
    resolved: list[str] = []
    real = full_frame._psrc.resolve_resident_sources

    def resolve(*a: Any, **k: Any) -> Any:
        resolved.append("resolve")
        return real(*a, **k)

    monkeypatch.setattr(full_frame._psrc, "resolve_resident_sources", resolve)
    return resolved


def test_at_c21_a_mixed_decline_that_cannot_fit_is_refused_before_the_sources_resolve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declined: list[str], reads: list[str]
) -> None:
    cfg, sources, _rows = _mixed_job(tmp_path)
    _static(monkeypatch)
    _ceiling(monkeypatch, _footer_bytes(sources[mixed.CHILD], pandas=True) - 1)
    with pytest.raises(ExecutionError) as caught:
        _run_mixed(cfg, sources)
    assert caught.value.code == CODE_REFUSED
    _clean(caught.value)
    assert declined == []
    assert reads == []


def test_at_c21_the_generated_tables_count_at_input_bytes_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    declined: list[str],
    routed: list[tuple[Any, dict[str, Any]]],
) -> None:
    cfg, sources, _rows = _mixed_job(tmp_path)
    lazy_full = _footer_bytes(sources[mixed.CHILD], pandas=True)
    _static(monkeypatch)
    _ceiling(monkeypatch, lazy_full * 50)
    _run_mixed(cfg, sources)
    decision, kwargs = routed[-1]
    generated = rb.input_bytes(
        resident_spec(t, charge_pandas=False) for t in kwargs["pregenerated"].values()
    )
    assert generated > 0
    assert decision.resident_fit.lower_bound_bytes == lazy_full + generated
    assert decision.resident_fit.table_count == 1


def test_at_c21_a_total_in_the_gap_is_unverified_and_runs_and_one_byte_less_refuses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    declined: list[str],
    routed: list[tuple[Any, dict[str, Any]]],
) -> None:
    cfg, sources, rows = _mixed_job(tmp_path)
    _static(monkeypatch)
    _ceiling(monkeypatch, 1 << 40)
    _run_mixed(cfg, sources)
    total = routed[-1][0].resident_fit.lower_bound_bytes
    routed.clear()

    _ceiling(monkeypatch, total)
    got = _run_mixed(cfg, sources)
    assert got.outputs[mixed.CHILD].num_rows == rows
    fit = routed[-1][0].resident_fit
    assert fit.lower_bound_bytes == total
    assert (fit.verdict, fit.code) == ("UNKNOWN", CODE_UNVERIFIED)

    _ceiling(monkeypatch, total - 1)
    with pytest.raises(ExecutionError) as caught:
        _run_mixed(cfg, sources)
    assert caught.value.code == CODE_REFUSED
