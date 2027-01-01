"""Table transforms on the streamed lane: a lazy source through a transactional sink gives what
the whole-table route gives on the resident table, and every other job keeps that route.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import DecoyError
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution import _b6b_support as b6b
from tests.unit.execution import _multi_table_support as mt

TABLE = support.TABLE
ROWS = 5_000
THRESHOLD = 1_000

_TRANSFORMS: dict[str, list[dict[str, Any]]] = {
    "filter": [{"op": "filter", "expression": "age >= 18"}],
    "filter_mean": [{"op": "filter", "expression": "age > age.mean()"}],
    "filter_derive_drop_limit": [
        {"op": "filter", "expression": "age >= 18"},
        {"op": "derive", "column": "full", "expression": "first + ' ' + last"},
        {"op": "derive", "column": "double", "expression": "age * 2"},
        {"op": "drop_column", "columns": ["last"]},
        {"op": "limit", "n": 2_500},
    ],
    "dedupe_named": [{"op": "dedupe", "columns": ["first", "last"]}],
    "few_rows_left": [{"op": "filter", "expression": "age == 0"}],
}


def _source(rows: int = ROWS) -> pa.Table:
    return pa.table(
        {
            "k": pa.array([f"K{i:06d}" for i in range(rows)]),
            "age": pa.array([None if i % 97 == 5 else i * 7 % 90 for i in range(rows)]),
            "first": pa.array([f"f{i % 400}" for i in range(rows)]),
            "last": pa.array([f"l{i % 13}" for i in range(rows)]),
        }
    )


def _config(path: str, transforms: list, columns: list | None = None) -> dict:
    cols = columns or [
        support.hash_col("k", "ids"),
        support.pass_col("age"),
        support.truncate_col("first"),
        support.redact_col("last"),
    ]
    cfg = support.make_cfg(cols, path=path)
    cfg["tables"][0]["transforms"] = transforms
    return cfg


def _run(cfg: dict, source: Any, sink: Any = None, **extra: Any) -> Any:
    kwargs = {"auto_chunk_threshold_rows": THRESHOLD, "chunk_size_rows": 700, **extra}
    return b6b.run(cfg, {TABLE: source}, sink, **kwargs)


def _read(target: Path) -> pa.Table:
    files = sorted(target.rglob("*.parquet"))
    assert files, "nothing was published"
    return pa.concat_tables([pq.read_table(f) for f in files]).replace_schema_metadata(None)


def _both(tmp_path: Path, cfg: dict, table: pa.Table, **extra: Any) -> tuple[Any, pa.Table, Any]:
    """The streamed run's result and published rows, and the whole-table run of the same job."""
    sink, target = b6a.real_sink(tmp_path, "out")
    got = _run(cfg, b6b.lazy(cfg_path(cfg)), sink, **extra)
    want = _run(cfg, table, None, **extra)
    # A whole-table run hands its tables back; a streamed run has written them to the sink.
    return got, got.outputs[TABLE] if got.outputs else _read(target), want


def cfg_path(cfg: dict) -> str:
    return cfg["sources"][TABLE]["path"]


def _job(tmp_path: Path, transforms: list, columns: list | None = None, rows: int = ROWS) -> tuple:
    table = _source(rows)
    path = b6b.write(table, tmp_path / "in.parquet")
    return _config(path, transforms, columns), table


@pytest.mark.parametrize("name", _TRANSFORMS)
def test_a_job_with_transforms_streams_and_matches_the_whole_table(
    tmp_path: Path, name: str
) -> None:
    columns = None
    if name == "filter_derive_drop_limit":  # `last` is dropped, and `full` needs its own entry
        columns = [
            support.hash_col("k", "ids"),
            support.pass_col("age"),
            support.truncate_col("first"),
            support.pass_col("full"),
        ]
    cfg, table = _job(tmp_path, _TRANSFORMS[name], columns)
    if columns:  # `make_cfg` declares every source column; a dropped one may have no entry
        entries = cfg["tables"][0]["columns"]
        cfg["tables"][0]["columns"] = [c for c in entries if c["name"] != "last"]

    got, published, want = _both(tmp_path, cfg, table)

    assert got.quality_metrics["table_ops"] == {"lane": "stream"}
    assert got.quality_metrics["execution"]["outputs_streamed"] is True
    expected = want.outputs[TABLE]
    assert not got.outputs, "the run held its output"
    assert published.column_names == expected.column_names
    assert published.to_pylist() == expected.to_pylist()
    assert got.warnings == want.warnings


@pytest.mark.parametrize("policy", ["warn", "error"])
def test_masks_on_derived_columns_and_a_derived_group_by(tmp_path: Path, policy: str) -> None:
    transforms = [
        {"op": "filter", "expression": "age >= 18"},
        {"op": "derive", "column": "group", "expression": "first + last"},
        {"op": "derive", "column": "copy", "expression": "age + 1"},
    ]
    columns = [
        {"name": "k", "strategy": "group_key", "provider_config": {"group_by": "group"}},
        support.pass_col("age"),
        support.pass_col("first"),
        support.pass_col("last"),
        support.hash_col("group", "groups"),
    ]
    cfg, table = _job(tmp_path, transforms, columns)
    cfg.setdefault("global_settings", {})["unconfigured_column_policy"] = policy

    got, published, want = _both(tmp_path, cfg, table)

    assert got.quality_metrics["table_ops"] == {"lane": "stream"}
    assert published.to_pylist() == want.outputs[TABLE].to_pylist()
    assert got.warnings == want.warnings


@pytest.mark.parametrize(
    ("transforms", "extra", "reason"),
    [
        ([{"op": "filter", "expression": "age > 1000"}], {}, "no_rows_left"),
        ([{"op": "sort", "by": ["age"]}], {}, "sort"),
        (
            [{"op": "filter", "expression": "age >= 18"}],
            {"auto_chunk_threshold_rows": 10**6},
            "below_threshold",
        ),
        (
            [{"op": "filter", "expression": "age >= 18"}],
            {"fidelity_report": True},
            "resident_consumer",
        ),
    ],
    ids=["zero_rows", "sort", "below_threshold", "fidelity"],
)
def test_everything_else_keeps_the_whole_table_route(
    tmp_path: Path, transforms: list, extra: dict, reason: str
) -> None:
    cfg, table = _job(tmp_path, transforms)

    got, published, want = _both(tmp_path, cfg, table, **extra)

    assert got.quality_metrics["table_ops"] == {"lane": "full_frame", "reason": reason}
    assert published.to_pylist() == want.outputs[TABLE].to_pylist()


def test_a_job_without_transforms_carries_no_note(tmp_path: Path) -> None:
    cfg, table = _job(tmp_path, [])

    got, _, _ = _both(tmp_path, cfg, table)

    assert "table_ops" not in got.quality_metrics


def test_a_refusal_in_the_prepass_publishes_nothing(tmp_path: Path) -> None:
    table = pa.table(
        {"k": pa.array(["a"] * ROWS), "v": pa.array([2**64 - 1] + [0] * (ROWS - 1), pa.uint64())}
    )
    path = b6b.write(table, tmp_path / "in.parquet")
    cfg = _config(
        path,
        [{"op": "filter", "expression": "v - 1 > 5"}],
        [support.hash_col("k", "ids"), support.pass_col("v")],
    )
    sink, target = b6a.real_sink(tmp_path, "out")

    with pytest.raises(DecoyError) as info:
        _run(cfg, b6b.lazy(path), sink)

    assert info.value.code == "filter_expression_error"
    assert not list(target.rglob("*.parquet"))


def _replace_after(monkeypatch: pytest.MonkeyPatch, path: str, owner: Any, name: str) -> None:
    """Replace the source with a same-shaped file once `owner.name` has returned."""
    real = getattr(owner, name)

    def then_replace(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        other = path + ".next"
        pq.write_table(_source().slice(0, ROWS), other)
        os.replace(other, path)
        return result

    monkeypatch.setattr(owner, name, then_replace)


@pytest.mark.parametrize(
    "transforms",
    [[{"op": "filter", "expression": "age >= 18"}], [{"op": "filter", "expression": "age > 1000"}]],
    ids=["stream", "fallback"],
)
def test_a_file_replaced_after_the_first_read_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transforms: list
) -> None:
    from decoy_engine.execution.chunked import _table_ops_route

    cfg, _ = _job(tmp_path, transforms)
    _replace_after(monkeypatch, cfg_path(cfg), _table_ops_route, "prepass_table_ops")
    sink, target = b6a.real_sink(tmp_path, "out")

    with pytest.raises(DecoyError) as info:
        _run(cfg, b6b.lazy(cfg_path(cfg)), sink)

    assert info.value.code == "lazy_source_changed"
    assert not list(target.rglob("*.parquet"))


def _entry(name: str, pandas_type: str, numpy_type: str) -> dict[str, Any]:
    return {
        "name": name,
        "field_name": name,
        "pandas_type": pandas_type,
        "numpy_type": numpy_type,
        "metadata": None,
    }


def _twice_described() -> pa.Table:
    """A footer with two entries for `x`, the first narrower than the values."""
    values = pa.array([128] * ROWS)
    table = _source().select(["k", "age"]).append_column("x", values)
    entries = [
        _entry("k", "unicode", "object"),
        _entry("age", "int64", "int64"),
        _entry("x", "int8", "Int8"),
        _entry("x", "int64", "int64"),
    ]
    blob = {"columns": entries, "index_columns": [], "column_indexes": []}
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def _bad_text() -> pa.Table:
    cells = [b"ok"] * (ROWS - 1) + [b"\xff\xfe"]
    return _source().select(["k", "age"]).append_column("x", pa.array(cells).view(pa.string()))


def _unknown_zone() -> pa.Table:
    values = pa.array([0] * ROWS, pa.timestamp("us", tz="No/Such_Zone"))
    return _source().select(["k", "age"]).append_column("x", values)


def _accepted(cfg: dict, path: str, tmp_path: Path, name: str) -> tuple[str, Any]:
    sink, target = b6a.real_sink(tmp_path, name)
    try:
        _run(cfg, b6b.lazy(path), sink)
    except Exception as exc:  # whatever the job without the filter does, refusals included
        assert not list(target.rglob("*.parquet"))
        return f"{type(exc).__name__} {getattr(exc, 'code', '')}", None
    return "ran", _read(target)


@pytest.mark.parametrize("make", [_twice_described, _bad_text, _unknown_zone])
def test_an_unread_column_is_treated_as_in_the_job_without_the_filter(
    tmp_path: Path, make: Any
) -> None:
    table = make()
    path = b6b.write(table, tmp_path / "in.parquet")
    columns = [support.hash_col("k", "ids"), support.pass_col("age"), support.pass_col("x")]
    plain = _config(path, [], columns)
    filtered = _config(path, [{"op": "filter", "expression": "age >= 0"}], columns)

    without, rows = _accepted(plain, path, tmp_path, "plain")
    with_filter, kept = _accepted(filtered, path, tmp_path, "filtered")

    assert with_filter == without
    if rows is not None:
        keep = [a is not None and a >= 0 for a in table.column("age").to_pylist()]
        expected = rows.column("x").filter(pa.array(keep))
        assert kept.column("x").cast(expected.type).equals(expected)


def _mails(rows: int = ROWS) -> pa.Table:
    return _source(rows).append_column(
        "email", pa.array([f"person{i}@example.com" for i in range(rows)])
    )


@pytest.mark.parametrize(
    "transforms",
    [
        [{"op": "filter", "expression": "age >= 18"}],
        [{"op": "derive", "column": "contact", "expression": "email"}],
    ],
    ids=["filter", "derive_without_a_rule"],
)
def test_post_scan_integrity_refuses_a_transformed_table_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transforms: list
) -> None:
    from decoy_engine.execution.chunked import _table_ops_route

    path = b6b.write(_mails(), tmp_path / "in.parquet")
    columns = [support.hash_col("k", "ids"), support.pass_col("age"), support.pass_col("email")]
    cfg = _config(path, transforms, columns)
    cfg["post_scan"] = {"enabled": True, "integrity": True}

    got = _accepted(cfg, path, tmp_path, "out")[0]
    monkeypatch.setattr(_table_ops_route, "_blocked", lambda ctx, table: "off")
    today = _accepted(cfg, path, tmp_path, "today")[0]

    assert got == today
    assert got == "ExecutionError post_scan_integrity_sink_unreadable"


@pytest.mark.parametrize("acknowledged", [True, False], ids=["notice", "plain_copy"])
def test_a_derived_column_is_warned_about_and_recorded_as_before(
    tmp_path: Path, acknowledged: bool
) -> None:
    columns = [
        support.hash_col("k", "ids"),
        support.pass_col("age"),
        support.truncate_col("first"),
        support.redact_col("last"),
    ]
    if acknowledged:  # made from a masked column, so the rule asks for an entry and says so
        columns.append(support.pass_col("copy"))
    source_column = "first" if acknowledged else "age"
    cfg, table = _job(
        tmp_path, [{"op": "derive", "column": "copy", "expression": source_column}], columns
    )

    got, published, want = _both(tmp_path, cfg, table)

    assert got.quality_metrics["table_ops"] == {"lane": "stream"}
    assert published.to_pylist() == want.outputs[TABLE].to_pylist()
    assert got.warnings == want.warnings
    assert bool(got.warnings) is acknowledged
    assert mt.timing_keys(got) == mt.timing_keys(want)
