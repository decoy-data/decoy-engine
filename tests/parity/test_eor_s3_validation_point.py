"""EXPECT-OFF-ROUTE S3 round 3: every bounded route judges the rows full-frame judges, then seals.

Full-frame judges the rendered output beside the typed source rows masking read, after the rows a
cast or a format quarantine removed are gone from both, and before the row-error filter. The
bounded routes now hand exactly that pair to the run's validators at one validation point, and the
verdict comes before the declared-casting seal on every route, with or without a sink. Each case
compares the bounded route's verdict to the full-frame verdict for the same job and data.

1. A null sentinel is a typed null, so it is not compared (out-of-core, both drivers, sink or not).
2. A failing check on a sequential run with a sink never seals the cast quarantine.
3. A row removed by a cast, format or mask-row-error quarantine leaves the paired check aligned.
5. The streamed auto-chunk probe: a declared table with a sink gets the full-frame verdict.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.errors import ValidatorFailedError
from decoy_engine.execution import ParquetTransactionalSink
from tests.acceptance._f06_support import INT64, PROTECTED_QUARANTINE, column, run, zero_pad
from tests.parity import test_phase_d_d3a_validators_ooc as ooc

pytestmark = pytest.mark.filterwarnings("ignore")

SENTINEL = {"id": "sentinel/exact/v1", "values": ["NA"]}
STRING = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}


def _keep(name: str, **fields: Any) -> dict[str, Any]:
    """A truncate that leaves every short value as it is: the leak check sees no change."""
    return column(name, "truncate", provider_config={"length": 10, "keep": "head"}, **fields)


def _hashed(name: str) -> dict[str, Any]:
    return column(name, "hash", namespace="nn", deterministic=True)


def _sentinel_column() -> dict[str, Any]:
    return _keep("c", sentinel_to_null=SENTINEL, error_policy="null", **STRING)


def _leak(table: str, col: str) -> list[dict[str, Any]]:
    return [{"name": "leak_check", "columns": {table: [col]}, "params": {"min_rows": 1}}]


def _parquet(tmp: Path, name: str, data: pa.Table) -> tuple[dict[str, Any], dict[str, Any]]:
    path = str(tmp / f"{name}.parquet")
    pq.write_table(data, path)
    return (
        {"type": "file", "format": "parquet", "path": path},
        {"type": "file", "format": "parquet", "path": path + ".out"},
    )


def _text(cells: dict[str, list[Any]]) -> dict[str, pa.Array]:
    return {k: pa.array(v, pa.string()) for k, v in cells.items()}


def _relational(
    tmp: Path,
    child: dict[str, list[Any]],
    columns: list[dict[str, Any]],
    **top: Any,
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """parent.id -> child.pid, with the child columns under test beside the key."""
    tmp.mkdir(parents=True, exist_ok=True)
    n = len(next(iter(child.values())))
    ids = [str(i) for i in range(n)]
    parent = pa.table({"id": ids, "label": ["p"] * n})
    kid = pa.table({"id": ids, "pid": ids, **_text(child)})
    psrc, pdst = _parquet(tmp, "parent", parent)
    csrc, cdst = _parquet(tmp, "child", kid)
    key = column("id", "hash", namespace="ns", deterministic=True)
    fk = column("pid", "hash", namespace="ns", deterministic=True)
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"parent": psrc, "child": csrc},
        "tables": [
            {"name": "parent", "columns": [key, column("label")]},
            {"name": "child", "columns": [column("id"), fk, *columns]},
        ],
        "targets": {"parent": pdst, "child": cdst},
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["pid"]}],
                "orphan_policy": "remap",
                "namespace": "ns",
            }
        ],
        "namespaces": {},
        **top,
    }
    return cfg, {"parent": parent, "child": kid}


def _single(
    tmp: Path, cells: dict[str, list[Any]], columns: list[dict[str, Any]], **top: Any
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    tmp.mkdir(parents=True, exist_ok=True)
    n = len(next(iter(cells.values())))
    data = pa.table({"id": [str(i) for i in range(n)], **_text(cells)})
    src, dst = _parquet(tmp, "people", data)
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"people": src},
        "tables": [{"name": "people", "columns": [column("id"), *columns]}],
        "targets": {"people": dst},
        "relationships": [],
        "namespaces": {},
        **top,
    }
    return cfg, {"people": data}


def _runtime(root: Path) -> Any:
    from tests.acceptance.test_f06_route_parity import _runtime as make

    return make(root)


def _verdict(cfg: dict[str, Any], sources: dict[str, Any], **kwargs: Any) -> tuple[str, Any]:
    """("failed", report) or ("ok", validation metrics), with the measured time zeroed."""
    try:
        result = run(cfg, sources, **kwargs)
    except ValidatorFailedError as exc:
        return "failed", dataclasses.replace(exc.report, elapsed_ms=0.0)
    metrics = result.quality_metrics["validation"]["validators"]
    return "ok", {k: v for k, v in metrics.items() if k != "elapsed_ms"}


_FULL_FRAME = {
    "execution_mode": "full_frame",
    "auto_chunk": False,
    "tuning": RunTuning(unified_slice=False),
}


def _full_frame(cfg: dict[str, Any], sources: dict[str, Any], **kwargs: Any) -> tuple[str, Any]:
    return _verdict(cfg, sources, **_FULL_FRAME, **kwargs)


def _sealed(monkeypatch: pytest.MonkeyPatch, runtime: Any) -> list[int]:
    """Counts the protected-quarantine seals of `runtime`."""
    calls: list[int] = []
    real = runtime.sink.seal

    def seal(session: Any) -> Any:
        calls.append(1)
        return real(session)

    monkeypatch.setattr(runtime.sink, "seal", seal)
    return calls


# --- 1. a null sentinel is a typed null on every route --------------------------------------------


def _sentinel_job(tmp: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    # The sentinel casts to null, so full-frame compares one value ("ab", unchanged) and rejects.
    validators = _leak("child", "c")
    return _relational(tmp, {"c": ["NA", "ab"]}, [_sentinel_column()], validators=validators)


# The reorder driver runs on the sink path only, so it has no no-sink case.
@pytest.mark.parametrize(
    ("reorder", "with_sink"),
    [(False, False), (False, True), (True, True)],
    ids=["rewrite_pass-no_sink", "rewrite_pass-sink", "reorder-sink"],
)
def test_a_null_sentinel_gets_the_full_frame_verdict_out_of_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reorder: bool, with_sink: bool
) -> None:
    cfg, sources = _sentinel_job(tmp_path / "job")
    full = _full_frame(cfg, sources)
    assert full[0] == "failed", "the control: full-frame rejects the unchanged value"
    ooc.fixed_disk(monkeypatch)
    spy = ooc.DriverSpy(monkeypatch)
    kwargs: dict[str, Any] = {"execution_mode": "out_of_core"}
    if reorder:
        kwargs["out_of_core_reorder_threshold_rows"] = 1
    if with_sink:
        kwargs["sink"] = ParquetTransactionalSink(tmp_path / "out")
    assert _verdict(cfg, sources, **kwargs) == full
    assert ("child" in spy.reorder) is reorder, (spy.reorder, spy.batch)
    assert not (tmp_path / "out").exists()


# --- 2. the verdict comes before the seal on a sink route ---------------------------------------


def _quarantine_job(tmp: Path, note: dict[str, Any]) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """One declared parse error quarantined at the cast, and a leak check on `note`."""
    n = column("n", logical_type="integer", parse_format=INT64, error_policy="quarantine")
    return _relational(
        tmp,
        {"n": ["1", "x", "3"], "note": ["aa", "bb", "cc"]},
        [n, note],
        validators=_leak("child", "note"),
        protected_quarantine=PROTECTED_QUARANTINE,
    )


def test_a_failing_check_on_a_sequential_sink_run_never_seals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The cast quarantine is on an unrelated table, so the child's failing check is the only
    # failure. Sequential refuses a quarantine on a parent, and one on the child would also break
    # the pairing on the old wiring, so neither would show the seal order alone.
    cfg, sources = _relational(
        tmp_path / "job",
        {"note": ["aa", "bb", "cc"]},
        [_keep("note")],
        validators=_leak("child", "note"),
        protected_quarantine=PROTECTED_QUARANTINE,
    )
    other = pa.table({"n": ["1", "x", "3"]})
    src, dst = _parquet(tmp_path / "job", "other", other)
    n = column("n", logical_type="integer", parse_format=INT64, error_policy="quarantine")
    cfg["sources"]["other"], cfg["targets"]["other"] = src, dst
    cfg["tables"].append({"name": "other", "columns": [n]})
    sources["other"] = other
    runtime = _runtime(tmp_path / "cast-q")
    sealed = _sealed(monkeypatch, runtime)
    sink = ParquetTransactionalSink(tmp_path / "out")
    with pytest.raises(ValidatorFailedError):
        run(cfg, sources, execution_mode="sequential", sink=sink, quarantine_runtime=runtime)
    assert sealed == [], "the cast quarantine was sealed before the validators judged the run"
    assert not (tmp_path / "out").exists()


def test_a_passing_check_on_a_sequential_sink_run_seals_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _quarantine_job(tmp_path / "job", _hashed("note"))
    runtime = _runtime(tmp_path / "cast-q")
    sealed = _sealed(monkeypatch, runtime)
    sink = ParquetTransactionalSink(tmp_path / "out")
    run(cfg, sources, execution_mode="sequential", sink=sink, quarantine_runtime=runtime)
    assert sealed == [1]


# --- 3. a quarantined row leaves the paired check aligned on the sequential route ---------------


Case = tuple[dict[str, Any], dict[str, pa.Table], dict[str, Any]]


def _cast_case(tmp: Path) -> Case:
    cfg, sources = _quarantine_job(tmp, _hashed("note"))
    return cfg, sources, {"quarantine_runtime": _runtime(tmp / "cast-q")}


def _format_case(tmp: Path) -> Case:
    # 1000 parses, then fails the three-digit render: a format-stage quarantine.
    n = column(
        "n",
        logical_type="integer",
        parse_format=INT64,
        output_format=zero_pad(3),
        error_policy="quarantine",
    )
    cfg, sources = _relational(
        tmp,
        {"n": ["1", "1000", "3"], "note": ["aa", "bb", "cc"]},
        [n, _hashed("note")],
        validators=_leak("child", "note"),
        protected_quarantine=PROTECTED_QUARANTINE,
    )
    return cfg, sources, {"quarantine_runtime": _runtime(tmp / "cast-q")}


def _row_error_case(tmp: Path) -> Case:
    # An unparseable date is a mask row error the legacy quarantine removes after masking.
    shift = column(
        "d",
        "date_shift",
        namespace="d_ns",
        provider_config={"min_days": -3, "max_days": 3, "date_format": "%Y-%m-%d"},
    )
    cfg, sources = _relational(
        tmp,
        {"d": ["2020-01-01", "not-a-date", "2020-01-03"], "note": ["aa", "bb", "cc"]},
        [shift, _hashed("note")],
        validators=_leak("child", "note"),
        quarantine={
            "enabled": True,
            "output_path": str(tmp / "legacy-q.jsonl"),
            "triggers": ["format_error"],
        },
    )
    return cfg, sources, {}


CASES = {"cast": _cast_case, "format": _format_case, "mask_row_error": _row_error_case}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("with_sink", [False, True], ids=["no_sink", "sink"])
def test_a_quarantined_row_keeps_the_sequential_verdict_on_full_frame(
    tmp_path: Path, case: str, with_sink: bool
) -> None:
    cfg, sources, extra = CASES[case](tmp_path / "ff")
    full = _full_frame(cfg, sources, **extra)
    assert full[0] == "ok", f"the control: full-frame passes the masked column ({full[1]})"
    cfg, sources, extra = CASES[case](tmp_path / "seq")
    if with_sink:
        extra["sink"] = ParquetTransactionalSink(tmp_path / "out")
    assert _verdict(cfg, sources, execution_mode="sequential", **extra) == full


# --- 5. probe: the streamed auto-chunk lane with a sink and a declared table --------------------


_CHUNKED = {"auto_chunk": True, "chunk_size_rows": 1, "auto_chunk_threshold_rows": 1}


def test_probe_streamed_auto_chunk_sentinel_gets_the_full_frame_verdict(tmp_path: Path) -> None:
    validators = _leak("people", "c")
    cfg, sources = _single(
        tmp_path / "job", {"c": ["NA", "ab"]}, [_sentinel_column()], validators=validators
    )
    full = _full_frame(cfg, sources)
    assert full[0] == "failed"
    sink = ParquetTransactionalSink(tmp_path / "out")
    assert _verdict(cfg, sources, sink=sink, **_CHUNKED) == full
    assert not (tmp_path / "out").exists()


def test_probe_streamed_auto_chunk_failing_check_never_seals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = column("n", logical_type="integer", parse_format=INT64, error_policy="quarantine")
    cfg, sources = _single(
        tmp_path / "job",
        {"n": ["1", "x", "3"], "note": ["aa", "bb", "cc"]},
        [n, _keep("note")],
        validators=_leak("people", "note"),
        protected_quarantine=PROTECTED_QUARANTINE,
    )
    runtime = _runtime(tmp_path / "cast-q")
    sealed = _sealed(monkeypatch, runtime)
    sink = ParquetTransactionalSink(tmp_path / "out")
    with pytest.raises(ValidatorFailedError):
        run(cfg, sources, sink=sink, quarantine_runtime=runtime, **_CHUNKED)
    assert sealed == []


# --- 6. judging never changes what a streamed run publishes ---------------------------------------


def _faker_int(name: str) -> dict[str, Any]:
    return column(
        name, "faker", provider="person_first_name", deterministic=True, namespace=f"{name}_ns"
    )


def _streamed_output(
    tmp: Path, validators: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], Any]:
    """The rows a streamed run publishes and the route it took, with the given checks bound."""
    tmp.mkdir(parents=True, exist_ok=True)
    n = 30
    data = pa.table(
        {
            "id": pa.array([str(i) for i in range(n)], pa.string()),
            "n": pa.array(range(n), pa.int64()),
            # Decomposed accents: pandas and arrow can normalise these differently.
            "h": pa.array([f"e\u0301{i}\u0308" for i in range(n)], pa.string()),
        }
    )
    src, dst = _parquet(tmp, "people", data)
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"people": src},
        "tables": [{"name": "people", "columns": [column("id"), _faker_int("n"), _hashed("h")]}],
        "targets": {"people": dst},
        "relationships": [],
        "namespaces": {},
        "validators": validators,
    }
    sink = ParquetTransactionalSink(tmp / "out")
    result = run(
        cfg,
        {"people": data},
        sink=sink,
        auto_chunk=True,
        chunk_size_rows=7,
        auto_chunk_threshold_rows=1,
    )
    rows = pq.read_table(next((tmp / "out").rglob("*.parquet"))).to_pylist()
    return rows, result.quality_metrics["chunked_route"]


def test_a_passing_check_does_not_change_the_streamed_output(tmp_path: Path) -> None:
    plain, plain_route = _streamed_output(tmp_path / "plain", [])
    checked, checked_route = _streamed_output(tmp_path / "checked", _leak("people", "h"))
    assert plain and checked == plain
    assert checked_route == plain_route
