"""A linked job writes to a sink the gate cannot read back: the gate judges the key columns the
engine wrote, before the commit, and the result is what the resident run gives. All values are
made up.
"""

from __future__ import annotations

import datetime as dt
import errno
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig, written_keys_admitted
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution._chunked_output_sink import OutputPublish
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core import _route_policy, _runner, _stage
from decoy_engine.execution.pipeline.post_scan import _written
from decoy_engine.execution.pipeline.post_scan._gate import PostScanGate
from decoy_engine.profile import build_lazy_source
from decoy_engine.profiling import _scan_integrity
from decoy_engine.validators import _sink as _observers
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.unit.execution.run_stream import _support as rs

ROWS, PARENTS = 400, 40
SECRET_VAR = "WRITTEN_KEYS_SECRET"


class WrittenSink:
    """A sink of the caller's own, which asks for its written keys to be checked."""

    gate_checks_written_keys = True

    def __init__(self, events: list[str] | None = None) -> None:
        self.tables: dict[str, pa.Table] = {}
        self.events = [] if events is None else events
        self.committed = self.aborted = False

    def write(self, table: str, data: pa.Table) -> None:
        self.tables[table] = data

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        self.tables[table] = pa.Table.from_batches(list(batches), schema=schema)

    def commit(self) -> None:
        self.events.append("commit")
        self.committed = True

    def abort(self) -> None:
        self.events.append("abort")
        self.aborted = True


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_VAR, "5a" * 32)


def _col(name: str, strategy: str = "passthrough", **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


def _hash(name: str, ns: str) -> dict[str, Any]:
    return _col(name, "hash", namespace=ns)


def _link(parent: str, key: str, child: str, column: str, ns: str) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": [key]},
        "children": [{"table": child, "columns": [column]}],
        "orphan_policy": "fail",
        "namespace": ns,
    }


def _tables() -> dict[str, pa.Table]:
    day = dt.date(2020, 1, 1)
    return {
        "patients": pa.table(
            {
                "id": pa.array([f"pat{i:07d}" for i in range(PARENTS)]),
                "ssn": pa.array([f"{100000000 + i}" for i in range(PARENTS)]),
                "name": pa.array([f"n{i}" for i in range(PARENTS)]),
                "passport": pa.array([f"X{i}" for i in range(PARENTS)]),
                "born": pa.array([str(day + dt.timedelta(days=i)) for i in range(PARENTS)]),
            }
        ),
        "visits": pa.table(
            {
                "id": pa.array([f"vis{i:07d}" for i in range(ROWS)]),
                "patient": pa.array([f"pat{i % PARENTS:07d}" for i in range(ROWS)]),
                "cost": pa.array([float(i) / 3 for i in range(ROWS)]),
                "seen": pa.array([str(day + dt.timedelta(days=i % 300)) for i in range(ROWS)]),
            }
        ),
        "notes": pa.table(
            {
                "visit": pa.array([f"vis{i % ROWS:07d}" for i in range(ROWS * 2)]),
                "patient": pa.array([f"pat{i % PARENTS:07d}" for i in range(ROWS * 2)]),
                "text": pa.array([f"t{i}" if i % 5 else None for i in range(ROWS * 2)]),
            }
        ),
    }


def _config(tmp_path: Path, shape: str) -> dict[str, Any]:
    tables = _tables()
    key: Any = _hash
    if shape == "fpe-keys":
        key = lambda n, ns: _col(n, "fpe", namespace=ns, provider_config={"charset": "alphanum"})
    shifted = _col(
        "seen",
        "date_shift",
        namespace="d",
        provider_config={"min_days": 1, "max_days": 9, "date_format": "%Y-%m-%d"},
    )
    columns = {
        "patients": [
            key("id", "p"),
            _col("ssn"),
            _col("name"),
            _col("passport", "redact"),
            _col("born"),
        ],
        "visits": [key("id", "v"), key("patient", "p"), _col("cost"), _col("seen")],
        "notes": [key("visit", "v"), key("patient", "p"), _col("text")],
    }
    links = [
        _link("patients", "id", "visits", "patient", "p"),
        _link("patients", "id", "notes", "patient", "p"),
        _link("visits", "id", "notes", "visit", "v"),
    ]
    if shape in ("dates", "sample"):
        columns["visits"][3] = shifted
    if shape == "sample":
        columns["patients"][1] = _col(
            "ssn", "fpe", namespace="s", provider_config={"charset": "digits"}
        )
        columns["patients"][2] = _col(
            "name", "faker", provider="person_first_name", namespace="n", deterministic=True
        )
    if shape == "self-reference":
        tables = {
            "patients": pa.table(
                {
                    "id": pa.array([f"pat{i:07d}" for i in range(ROWS)]),
                    "boss": pa.array([f"pat{i // 7:07d}" if i else None for i in range(ROWS)]),
                }
            )
        }
        columns = {"patients": [_hash("id", "p"), _hash("boss", "p")]}
        links = [{**_link("patients", "id", "patients", "boss", "p"), "orphan_policy": "preserve"}]
    sources = {}
    for name, table in tables.items():
        pq.write_table(table, tmp_path / f"{name}.parquet")
        sources[name] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp_path / f"{name}.parquet"),
        }
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{SECRET_VAR}"},
        "sources": sources,
        "tables": [{"name": n, "columns": columns[n]} for n in tables],
        "relationships": links,
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"{tmp_path}/o-{n}.parquet"}
            for n in tables
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _lazy(config: dict[str, Any]) -> dict[str, Any]:
    return {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}


def _run(config: dict[str, Any], **kw: Any) -> Any:
    return run_pipeline(config, _lazy(config), engine_version="written-keys", **kw)


# The three sample jobs' shapes and the four matrix rows, with the route each one takes.
SHAPES = [
    pytest.param("sample", "sequential", id="sample-shaped-with-dates"),
    pytest.param("hash-keys", "out_of_core", id="fk-hash"),
    pytest.param("fpe-keys", "sequential", id="fk-fpe"),
    pytest.param("dates", "sequential", id="fk-dateshift"),
    pytest.param("self-reference", "sequential", id="fk-self"),
]


@pytest.mark.parametrize(("shape", "route"), SHAPES)
def test_a_sink_run_writes_and_reports_what_the_resident_run_does(
    shape: str, route: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, shape)
    assert written_keys_admitted(config, _lazy(config))
    whole = _run(config)
    sink = WrittenSink()
    streamed = _run(config, sink=sink)

    assert streamed.quality_metrics["execution"]["execution_mode"] == route
    assert streamed.outputs == {} and sink.committed
    assert sorted(sink.tables) == sorted(whole.outputs)
    for name, table in whole.outputs.items():
        written = sink.tables[name]
        assert written.schema.remove_metadata() == table.schema.remove_metadata(), name
        assert written.to_pydict() == table.to_pydict(), name
    report, before = (r.quality_metrics["post_scan_integrity"] for r in (streamed, whole))
    assert report["keys"] == before["keys"] and report["verdict"] == before["verdict"]
    assert "post_scan_gate_deferred" not in streamed.quality_metrics


def _tamper(monkeypatch: pytest.MonkeyPatch, table: str, column: str, how: str) -> None:
    """Change one cell of what the engine writes, on both write shapes."""
    done: list[int] = []

    def change(name: str, data: Any) -> Any:
        if name != table or done or data.num_rows < 2:
            return data
        done.append(1)
        values = data.column(column).to_pylist()
        if how == "orphan":
            values[-1] = "NOT-A-PARENT"
        elif how == "duplicate":
            values[1] = values[0]
        else:
            values[0] = None
        i = data.schema.get_field_index(column)
        return data.set_column(i, data.schema.field(i), pa.array(values, data.schema.field(i).type))

    whole = _observers._ObservedSink.write
    streamed = _observers._ObservedStreamingSink.write_batches
    monkeypatch.setattr(
        _observers._ObservedSink, "write", lambda s, n, d: whole(s, n, change(n, d))
    )
    monkeypatch.setattr(
        _observers._ObservedStreamingSink,
        "write_batches",
        lambda s, n, b, *, schema: streamed(s, n, (change(n, x) for x in b), schema=schema),
    )


FAULTS = [
    pytest.param("visits", "patient", "orphan", "foreign_key_orphans_introduced", id="orphan"),
    pytest.param(
        "patients", "id", "duplicate", "primary_key_duplicates_introduced", id="duplicate"
    ),
    pytest.param("patients", "id", "null", "primary_key_nulls_introduced", id="null-parent"),
]


@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"])
@pytest.mark.parametrize(("table", "column", "how", "reason"), FAULTS)
def test_a_fault_in_what_is_written_blocks_before_the_commit(
    shape: str,
    table: str,
    column: str,
    how: str,
    reason: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path, shape)
    _tamper(monkeypatch, table, column, how)
    sink = WrittenSink()

    with pytest.raises(PostScanBlockedError) as caught:
        _run(config, sink=sink)

    assert caught.value.reason == f"post_scan.{reason}"
    assert sink.aborted and not sink.committed


@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"], ids=["out_of_core", "sequential"])
def test_the_verdict_comes_before_the_commit(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    real = PostScanGate._decide

    def decide(self: PostScanGate, *args: Any) -> None:
        events.append("verdict")
        real(self, *args)

    monkeypatch.setattr(PostScanGate, "_decide", decide)
    _run(_config(tmp_path, shape), sink=WrittenSink(events))

    assert events == ["verdict", "commit"]


def test_a_sink_that_does_not_ask_is_left_as_it_was(tmp_path: Path) -> None:
    class Plain(WrittenSink):
        gate_checks_written_keys = False

    sink = Plain()
    result = _run(_config(tmp_path, "hash-keys"), sink=sink)

    assert sink.committed and "post_scan_gate_deferred" in result.quality_metrics


@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"])
def test_a_job_with_validators_and_a_child_without_rows_is_checked_once(
    shape: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, shape)
    empty = _tables()["notes"].slice(0, 0)
    pq.write_table(empty, tmp_path / "notes.parquet")
    config["validators"] = [
        {"name": "regex_match", "table": "patients", "column": "id", "params": {"pattern": ".+"}}
    ]
    sink = WrittenSink()

    result = _run(config, sink=sink)

    assert sink.committed and sink.tables["notes"].num_rows == 0
    keys = result.quality_metrics["post_scan_integrity"]["keys"]
    assert {k["table"] for k in keys} == {"patients", "visits", "notes"}
    assert all(k["status"] == "checked" for k in keys)


@pytest.mark.parametrize("fails", ["add", "close"])
def test_a_full_disk_while_keeping_the_keys_publishes_nothing(
    fails: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any, **__: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(_stage.MaskedKeyStager, fails, full)
    sink = WrittenSink()

    with pytest.raises(OSError, match="No space"):
        _run(_config(tmp_path, "fpe-keys"), sink=sink)

    assert not sink.committed


@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"], ids=["out_of_core", "sequential"])
def test_kept_keys_over_the_temp_disk_budget_publish_nothing(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # one byte: only the gate's own check can trip on it, the route's limit is untouched
    monkeypatch.setattr(_written, "resolve_temp_disk_budget", lambda root: 1)
    sink = WrittenSink()

    with pytest.raises(ExecutionError) as caught:
        _run(_config(tmp_path, shape), sink=sink)

    assert caught.value.code == "out_of_core_temp_disk_exceeded"
    assert sink.aborted and not sink.committed


@pytest.mark.parametrize("override", [None, 0], ids=["default", "override-zero"])
def test_the_reorder_driver_stays_off_for_a_checked_sink_run(
    override: int | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen: list[bool] = []
    real = _runner.decide_route

    def spy(*args: Any, **kwargs: Any) -> Any:
        decision = real(*args, **kwargs)
        chosen.append(decision.use_reorder)
        return decision

    monkeypatch.setattr(_runner, "decide_route", spy)
    knobs: dict[str, Any] = {"out_of_core_budget_bytes": 1 << 30}
    if override is not None:
        knobs["out_of_core_reorder_threshold_rows"] = override

    _run(_config(tmp_path, "hash-keys"), sink=WrittenSink(), **knobs)

    assert chosen and not any(chosen)


# ----- what is not admitted -----------------------------------------------------------------------


def _pair(tmp_path: Path, key: pa.Array, child: pa.Array, **extra: Any) -> tuple[dict, dict]:
    pq.write_table(pa.table({"id": key}), tmp_path / "p.parquet")
    pq.write_table(
        pa.table({"pid": child, "note": pa.array(["x"] * len(child))}), tmp_path / "c.parquet"
    )
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in ("p", "c")
        },
        "tables": [
            {"name": "p", "columns": [_col("id")]},
            {"name": "c", "columns": [_col("pid"), extra.get("note", _col("note"))]},
        ],
        "relationships": [_link("p", "id", "c", "pid", "k")],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"{tmp_path}/o-{n}.parquet"}
            for n in ("p", "c")
        },
    }
    config = PipelineConfig.model_validate(config).model_dump()
    return config, _lazy(config)


NOT_ADMITTED = [
    pytest.param(pa.array([True, False]), pa.array([True]), {}, id="bool-keys"),
    pytest.param(pa.array([99.0]), pa.array([5.0]), {}, id="float-keys"),
    pytest.param(pa.array([1, 2]), pa.array([1.0, 2.0]), {}, id="int-against-float"),
    pytest.param(
        pa.array(["a"]),
        pa.array(["a"]),
        {"note": _col("note", "redact", provider_config={"redact_with": ["x"]})},
        id="list-redact",
    ),
    pytest.param(
        pa.array(["a"]),
        pa.array(["a"]),
        {"note": _col("note", "redact", provider_config={"redact_with": 0})},
        id="number-redact",
    ),
]


@pytest.mark.parametrize(("key", "child", "extra"), NOT_ADMITTED)
def test_a_job_outside_the_rules_is_not_admitted(
    key: pa.Array, child: pa.Array, extra: dict[str, Any], tmp_path: Path
) -> None:
    assert not written_keys_admitted(*_pair(tmp_path, key, child, **extra))


def test_text_keys_passed_through_are_admitted(tmp_path: Path) -> None:
    assert written_keys_admitted(*_pair(tmp_path, pa.array(["a", "b"]), pa.array(["a"])))


@pytest.mark.parametrize(
    "change",
    [
        {"post_scan": {"integrity": True}},
        {"quarantine": {"enabled": True}},
        {"relationships": []},
    ],
    ids=["integrity-checks", "quarantine", "no-relationship"],
)
def test_a_job_with_an_excluded_feature_is_not_admitted(
    change: dict[str, Any], tmp_path: Path
) -> None:
    config, sources = _pair(tmp_path, pa.array(["a"]), pa.array(["a"]))
    assert not written_keys_admitted({**config, **change}, sources)


def test_a_generated_table_keeps_the_job_out(tmp_path: Path) -> None:
    config, sources = _pair(tmp_path, pa.array(["a"]), pa.array(["a"]))
    generated = {
        "name": "g",
        "row_count": 2,
        "generate_columns": [{"name": "x", "type": "sequence"}],
    }
    assert not written_keys_admitted({**config, "tables": [*config["tables"], generated]}, sources)


@pytest.mark.parametrize("keys", [1_999_999, 2_000_000])
def test_the_held_threshold_keeps_the_join_at_the_reorder_boundary(
    keys: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_route_policy, "_parent_key_count", lambda relation: keys)
    edge = object()

    decision = _route_policy.decide_route(
        (edge,),
        {edge: None},
        sink=WrittenSink(),
        budget_bytes=1 << 34,
        temp_disk_budget_bytes=1 << 40,
        threshold_rows=sys.maxsize,
    )

    assert not decision.use_reorder


def test_a_failure_while_the_check_spills_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any, **__: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(_scan_integrity, "_child_facts", full)
    sink = WrittenSink()

    with pytest.raises(PostScanBlockedError):
        _run(_config(tmp_path, "hash-keys"), sink=sink)

    assert sink.aborted and not sink.committed


def test_an_orphan_outside_the_subset_does_not_excuse_one_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, "hash-keys")
    visits = _tables()["visits"]
    stray = visits.set_column(
        1, "patient", pa.array(["pat9999999", *visits["patient"].to_pylist()[1:]])
    )
    pq.write_table(stray, tmp_path / "visits.parquet")
    config["relationships"][0]["orphan_policy"] = "preserve"  # the source's own orphan is legal
    config["subset"] = {
        "seeds": [{"table": "patients", "mode": "sample", "key_columns": ["id"], "fraction": 0.5}]
    }
    _tamper(monkeypatch, "visits", "patient", "orphan")
    sink = WrittenSink()

    with pytest.raises(PostScanBlockedError) as caught:
        _run(config, sink=sink)

    assert caught.value.reason == "post_scan.foreign_key_orphans_introduced"
    assert not sink.committed


def _same_as_resident(config: dict[str, Any]) -> None:
    assert written_keys_admitted(config, _lazy(config))
    whole = _run(config)
    sink = WrittenSink()
    streamed = _run(config, sink=sink)

    assert streamed.outputs == {} and sink.committed
    for name, table in whole.outputs.items():
        assert sink.tables[name].schema.remove_metadata() == table.schema.remove_metadata(), name
        assert sink.tables[name].to_pydict() == table.to_pydict(), name
    report, before = (r.quality_metrics["post_scan_integrity"] for r in (streamed, whole))
    assert report["keys"] == before["keys"] and report["verdict"] == before["verdict"]


def _joined(
    tmp_path: Path, tables: dict[str, pa.Table], keys: dict[str, list[str]], links: list[Any]
) -> dict[str, Any]:
    sources, columns = {}, []
    for name, table in tables.items():
        path = tmp_path / f"{name}.parquet"
        pq.write_table(table, path)
        sources[name] = {"type": "file", "format": "parquet", "path": str(path)}
        cols = [
            _hash(c, f"ns{keys[name].index(c)}") if c in keys[name] else _col(c)
            for c in table.column_names
        ]
        columns.append({"name": name, "columns": cols})
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{SECRET_VAR}"},
        "sources": sources,
        "tables": columns,
        "relationships": links,
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"{tmp_path}/o-{n}.parquet"}
            for n in tables
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


@pytest.mark.parametrize("width", [pa.int32(), pa.int64()], ids=str)
@pytest.mark.parametrize("policy", ["fail", "remap"])
def test_whole_number_keys_under_hash_match_the_resident_run(
    width: pa.DataType, policy: str, tmp_path: Path
) -> None:
    tables = {
        "p": pa.table({"id": pa.array(range(1, 41), width)}),
        "c": pa.table(
            {
                "id": pa.array([None if i % 9 == 0 else i % 40 + 1 for i in range(300)], width),
                "n": list(range(300)),
            }
        ),
    }
    link = {**_link("p", "id", "c", "id", "ns0"), "orphan_policy": policy}

    _same_as_resident(_joined(tmp_path, tables, {"p": ["id"], "c": ["id"]}, [link]))


def test_composite_keys_match_the_resident_run(tmp_path: Path) -> None:
    tables = {
        "p": pa.table({"a": [f"a{i % 10}" for i in range(40)], "b": [f"b{i}" for i in range(40)]}),
        "c": pa.table(
            {
                "a": [f"a{i % 10}" for i in range(200)],
                "b": [None if i % 11 == 0 else f"b{i % 40}" for i in range(200)],
            }
        ),
    }
    link = {
        "parent": {"table": "p", "columns": ["a", "b"]},
        "children": [{"table": "c", "columns": ["a", "b"]}],
        "orphan_policy": "preserve",
        "namespace": "pair",
    }

    _same_as_resident(_joined(tmp_path, tables, {"p": ["a", "b"], "c": ["a", "b"]}, [link]))


def test_a_child_of_two_parents_matches_the_resident_run(tmp_path: Path) -> None:
    ids = {"p": [f"p{i:06d}" for i in range(30)], "q": [f"q{i:06d}" for i in range(30)]}
    tables = {
        "p": pa.table({"id": ids["p"]}),
        "q": pa.table({"id": ids["q"]}),
        "c": pa.table({"id": [*ids["p"], *ids["q"], *ids["p"]]}),
    }
    links = [
        {**_link(parent, "id", "c", "id", "ns0"), "orphan_policy": "preserve"}
        for parent in ("p", "q")
    ]

    _same_as_resident(_joined(tmp_path, tables, {"p": ["id"], "q": ["id"], "c": ["id"]}, links))


# ----- a sink that asks gets a check or a refusal -------------------------------------------------

UNREADABLE = "post_scan_integrity_sink_unreadable"


def test_a_job_that_cannot_be_checked_is_refused_before_any_write(tmp_path: Path) -> None:
    sink = WrittenSink()
    config, sources = _pair(tmp_path, pa.array([True, False]), pa.array([True]))

    with pytest.raises(ExecutionError) as caught:
        run_pipeline(config, sources, engine_version="t", sink=sink)

    assert caught.value.code == UNREADABLE
    assert sink.tables == {} and not sink.committed


@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"], ids=["out_of_core", "sequential"])
def test_a_callable_that_asks_is_refused_before_it_receives_anything(
    shape: str, tmp_path: Path
) -> None:
    received: list[str] = []

    def sink(table: str, data: pa.Table) -> None:
        received.append(table)

    sink.gate_checks_written_keys = True  # type: ignore[attr-defined]

    with pytest.raises(ExecutionError) as caught:
        _run(_config(tmp_path, shape), sink=sink)

    assert caught.value.code == UNREADABLE and received == []


# ----- a table counts only when the sink took all of it --------------------------------------------


def _in_pieces(monkeypatch: pytest.MonkeyPatch, rows: int, last: Any = None) -> None:
    """Hand the sink each stream in `rows`-row batches, each with buffers of its own. `last`
    may change the final batch of a table."""
    streamed = _observers._ObservedStreamingSink.write_batches

    def pieces(name: str, batches: Iterable[pa.RecordBatch]) -> Any:
        held = None
        for batch in batches:
            for start in range(0, batch.num_rows, rows):
                if held is not None:
                    yield held
                stop = min(start + rows, batch.num_rows)
                held = batch.take(pa.array(range(start, stop)))
        if held is not None:
            yield held if last is None else last(name, held)

    monkeypatch.setattr(
        _observers._ObservedStreamingSink,
        "write_batches",
        lambda s, n, b, *, schema: streamed(s, n, pieces(n, b), schema=schema),
    )


class Partial(WrittenSink):
    """Reads `take` batches of the `notes` stream and reports success."""

    def __init__(self, take: int) -> None:
        super().__init__()
        self.take = take

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        if table != "notes":
            return super().write_batches(table, batches, schema=schema)
        stream = iter(batches)
        for _ in range(self.take):
            next(stream)


@pytest.mark.parametrize("take", [0, 1], ids=["ignored", "stopped-after-one"])
def test_a_stream_the_sink_did_not_finish_blocks(
    take: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_pieces(monkeypatch, 100)
    sink = Partial(take)

    with pytest.raises(PostScanBlockedError):
        _run(_config(tmp_path, "hash-keys"), sink=sink)

    assert sink.aborted and not sink.committed


def test_an_empty_stream_read_to_its_end_counts(tmp_path: Path) -> None:
    config = _config(tmp_path, "hash-keys")
    pq.write_table(_tables()["notes"].slice(0, 0), tmp_path / "notes.parquet")
    sink = WrittenSink()

    result = _run(config, sink=sink)

    assert sink.committed and result.quality_metrics["execution"]["execution_mode"] == "out_of_core"
    keys = result.quality_metrics["post_scan_integrity"]["keys"]
    assert {k["table"] for k in keys} == {"patients", "visits", "notes"}


def test_a_fault_in_the_last_batch_blocks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def stray(name: str, batch: pa.RecordBatch) -> pa.RecordBatch:
        if name != "notes":
            return batch
        i = batch.schema.get_field_index("patient")
        values = [*batch.column(i).to_pylist()[:-1], "NOT-A-PARENT"]
        return batch.set_column(i, batch.schema.field(i), pa.array(values, batch.column(i).type))

    _in_pieces(monkeypatch, 100, stray)
    sink = WrittenSink()

    with pytest.raises(PostScanBlockedError) as caught:
        _run(_config(tmp_path, "hash-keys"), sink=sink)

    assert caught.value.reason == "post_scan.foreign_key_orphans_introduced"
    assert sink.aborted and not sink.committed


def test_keeping_the_keys_does_not_hold_the_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = 200_000
    ids = pa.array([f"k{i:08d}" for i in range(1000)])
    config, _ = _pair(tmp_path, ids, pa.array([f"k{i % 1000:08d}" for i in range(rows)]))
    for table in config["tables"]:
        table["columns"][0].update(strategy="hash", namespace="k")

    class Discarding(WrittenSink):
        held: list[int] = []

        def write_batches(
            self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
        ) -> None:
            for _ in batches:
                if table == "c":
                    self.held.append(pa.total_allocated_bytes())

    _in_pieces(monkeypatch, 5000)
    sink = Discarding()

    result = run_pipeline(config, _lazy(config), engine_version="t", sink=sink)

    assert result.quality_metrics["execution"]["execution_mode"] == "out_of_core"
    assert sink.committed and len(sink.held) >= rows // 5000
    # the child's kept keys alone are over 12 MB
    assert max(sink.held) - sink.held[0] < 6_000_000


# ----- a run that stops part-way ------------------------------------------------------------------


@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"], ids=["out_of_core", "sequential"])
@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
def test_a_stopped_run_aborts_the_sink_and_closes_the_key_files(
    shape: str, error: type[BaseException], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[Any] = []
    closed: list[Any] = []
    real_init, real_close = _stage.MaskedKeyStager.__init__, _stage.MaskedKeyStager.close

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        real_init(self, *args, **kwargs)
        opened.append(self)

    def close(self: Any) -> None:
        closed.append(self)
        real_close(self)

    monkeypatch.setattr(_written.MaskedKeyStager, "__init__", init)
    monkeypatch.setattr(_written.MaskedKeyStager, "close", close)

    class Stops(WrittenSink):
        def write(self, table: str, data: pa.Table) -> None:
            if table == "visits":
                raise error("stopped")
            super().write(table, data)

        def write_batches(
            self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
        ) -> None:
            if table == "visits":
                next(iter(batches))
                raise error("stopped")
            super().write_batches(table, batches, schema=schema)

    sink = Stops()

    with pytest.raises(error, match="stopped"):
        _run(_config(tmp_path, shape), sink=sink)

    assert sink.aborted and not sink.committed
    assert set(map(id, opened)) <= set(map(id, closed))


def test_a_close_that_fails_does_not_replace_the_runs_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any, **__: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    def broken(*_: Any, **__: Any) -> None:
        raise OSError(errno.EIO, "close failed")

    monkeypatch.setattr(_stage.MaskedKeyStager, "add", full)
    monkeypatch.setattr(_stage.MaskedKeyStager, "close", broken)

    with pytest.raises(OSError, match="No space"):
        _run(_config(tmp_path, "fpe-keys"), sink=WrittenSink())


# ----- one admission answer -----------------------------------------------------------------------


@pytest.mark.parametrize("ask", ["post_validation", "fidelity_report"])
def test_a_run_that_reads_whole_outputs_is_not_admitted(ask: str, tmp_path: Path) -> None:
    config, sources = _pair(tmp_path, pa.array(["a"]), pa.array(["a"]))

    assert written_keys_admitted(config, sources)
    assert not written_keys_admitted(config, sources, **{ask: True})


def test_post_validation_in_the_config_is_not_admitted(tmp_path: Path) -> None:
    config, sources = _pair(tmp_path, pa.array(["a"]), pa.array(["a"]))
    config = {**config, "global_settings": {"seed": 1, "post_validation": True}}

    assert not written_keys_admitted(config, sources)


def test_a_wide_text_column_the_resident_run_narrows_is_not_admitted(tmp_path: Path) -> None:
    wide = pa.array(["a"], pa.large_string())
    config, sources = _pair(tmp_path, pa.array(["a"]), pa.array(["a"]))
    pq.write_table(pa.table({"pid": ["a"], "note": wide}), tmp_path / "c.parquet")

    assert not written_keys_admitted(config, _lazy(config))
    assert not written_keys_admitted(*_pair(tmp_path, wide, pa.array(["a"])))


def test_wide_text_keys_under_hash_match_the_resident_run(tmp_path: Path) -> None:
    ids = pa.array([f"p{i:06d}" for i in range(30)], pa.large_string())
    tables = {"p": pa.table({"id": ids}), "c": pa.table({"id": ids})}
    link = _link("p", "id", "c", "id", "ns0")

    _same_as_resident(_joined(tmp_path, tables, {"p": ["id"], "c": ["id"]}, [link]))


# ----- a run that writes to the sink on another route ---------------------------------------------


def _linked_stream(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    config, sources, _ = rs.fk_job(tmp_path)
    return config, sources


class Unasked(WrittenSink):
    gate_checks_written_keys = False


# A strict stream of linked tables runs each table as its own unit of the per-table split.


def _stream_run(tmp_path: Path, sink: Any) -> Any:
    config, sources = _linked_stream(tmp_path)
    return run_pipeline(
        config,
        sources,
        engine_version="t",
        sink=sink,
        execution_mode="stream",
    )


def test_a_strict_stream_refuses_a_sink_that_asks_before_any_write(tmp_path: Path) -> None:
    sink = WrittenSink()

    with pytest.raises(ExecutionError) as caught:
        _stream_run(tmp_path, sink)

    assert caught.value.code == UNREADABLE
    assert sink.tables == {} and not sink.committed


def test_the_commit_itself_refuses_a_sink_that_asks_and_has_no_kept_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # without the early refusal, as for a route that does not go through it
    monkeypatch.setattr(OutputPublish, "start_streaming", lambda s: setattr(s, "is_open", True))
    sink = WrittenSink()

    with pytest.raises(ExecutionError) as caught:
        _stream_run(tmp_path, sink)

    assert caught.value.code == UNREADABLE
    assert sink.tables and sink.aborted and not sink.committed


def test_a_strict_stream_without_the_request_is_as_before(tmp_path: Path) -> None:
    sink = Unasked()

    result = _stream_run(tmp_path, sink)

    assert sink.committed and "post_scan_gate_deferred" in result.quality_metrics


@pytest.mark.parametrize("kind", [WrittenSink, Unasked], ids=["asks", "does-not-ask"])
def test_a_run_that_keeps_its_output_is_judged_in_memory(kind: Any, tmp_path: Path) -> None:
    sink = kind()

    result = _run(_config(tmp_path, "hash-keys"), sink=sink, execution_mode="full_frame")

    assert sink.tables == {} and not sink.committed
    assert sorted(result.outputs) == ["notes", "patients", "visits"]
    assert result.quality_metrics["post_scan_integrity"]["keys"]
    assert "post_scan_gate_deferred" not in result.quality_metrics


@pytest.mark.parametrize("take", [0, 1], ids=["ignored", "stopped-after-one"])
def test_an_unfinished_stream_of_a_table_outside_every_link_blocks(
    take: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, "hash-keys")
    config["relationships"] = config["relationships"][:1]  # patients to visits; notes is loose
    _in_pieces(monkeypatch, 100)
    sink = Partial(take)

    with pytest.raises(ExecutionError) as caught:
        _run(config, sink=sink)

    assert caught.value.code == UNREADABLE
    assert sink.aborted and not sink.committed


def test_a_finished_stream_of_a_table_outside_every_link_commits(tmp_path: Path) -> None:
    config = _config(tmp_path, "hash-keys")
    config["relationships"] = config["relationships"][:1]
    sink = WrittenSink()

    result = _run(config, sink=sink)

    assert sink.committed and sorted(sink.tables) == ["notes", "patients", "visits"]
    keys = result.quality_metrics["post_scan_integrity"]["keys"]
    assert {k["table"] for k in keys} == {"patients", "visits"}


def test_one_writer_failing_to_close_does_not_keep_the_others_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[Path] = []

    class Breaks(_stage.MaskedKeyStager):
        def close(self) -> None:
            super().close()
            closed.append(self._written_path)
            if len(closed) == 1:
                raise RuntimeError("close failed")  # not one of the errors a close is known for

    made = _written.key_stager

    def key_stager(path: Path, table: Any, columns: tuple[str, ...]) -> Any:
        stager = made(path, table, columns)
        stager.__class__ = Breaks
        stager._written_path = path
        return stager

    monkeypatch.setattr(_written, "key_stager", key_stager)

    class StopsAtNotes(WrittenSink):
        def write_batches(
            self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
        ) -> None:
            if table == "notes":
                raise OSError("stopped")
            next(iter(batches))  # the other two stay open: their streams never end

    sink = StopsAtNotes()

    with pytest.raises(OSError, match="stopped"):
        _run(_config(tmp_path, "hash-keys"), sink=sink)

    assert len(closed) == 2 and sink.aborted and not sink.committed
    assert not any(path.parent.exists() for path in closed)
