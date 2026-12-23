"""UF-DOMAIN S2: the unified slice builds its pandas frame from the columns a rule changes or
reads, so a passthrough column of any Arrow type no longer sends the table to the oracle.

Plan: docs/plans/2026-11-22-uf-domain.md, acceptance tests U3, U4, U5, U5b, U6.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY
from decoy_engine.execution._unified_slice_resident_types import (
    designates_stored_index,
    frame_columns,
)
from decoy_engine.execution.native._companion_status import native_kernel_availability
from decoy_engine.providers_v2 import get_default_registry
from tests._column_shapes import INT_DECL
from tests.native._chunked_entry_support import key_provider
from tests.unit.execution._auto_chunk_support import (
    TABLE,
    faker_col,
    hash_col,
    make_cfg,
    pass_col,
    redact_col,
    write_source,
)

# hash and faker run on the compiled companion; without it they decline, so the control uses redact.
_COMPANION = native_kernel_availability().crypto and native_kernel_availability().index

_D = decimal.Decimal
_NAN = float("nan")
N = 40


def _cells(values: list[Any], t: pa.DataType) -> pa.Array:
    return pa.array([values[i % len(values)] for i in range(N)], t)


def _lossy_columns() -> dict[str, pa.Array]:
    """The types the pandas round trip changes or the passthrough domain excluded."""
    return {
        "c_dec": _cells([_D("1.50"), None, _D("-3.25")], pa.decimal128(12, 2)),
        "c_i64_null": _cells([2**53 + 1, None, 5], pa.int64()),
        "c_f64": _cells([1.5, _NAN, None], pa.float64()),
        "c_date32": _cells([dt.date(2020, 1, 2), None, dt.date(1999, 12, 31)], pa.date32()),
        "c_ts": _cells(
            [dt.datetime(2020, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc), None, None],
            pa.timestamp("ms", tz="UTC"),
        ),
        "c_large": _cells(["aa", None, "cc"], pa.large_string()),
        "c_binary": _cells([b"\x00\x01", None, b"z"], pa.binary()),
        "c_list": _cells([[1, 2], None, []], pa.list_(pa.int32())),
        "c_struct": _cells([{"a": 1}, None, {"a": None}], pa.struct([("a", pa.int16())])),
    }


def _run(tmp_path: Path, source: pa.Table, columns: list[dict[str, Any]], **options: Any) -> Any:
    # The file is only what the profile reads; a stored pandas index column is a plain column there.
    path = write_source(source.replace_schema_metadata(None), tmp_path / "t.parquet")
    return run_pipeline(
        make_cfg(columns, path=path),
        sources={TABLE: source},
        engine_version="uf-domain-s2",
        key_provider=key_provider(),
        auto_chunk=False,
        **{"tuning": RunTuning(unified_slice=True), **options},
    )


def _same(a: pa.ChunkedArray, b: pa.ChunkedArray) -> bool:
    """Arrow `equals` treats NaN as unequal to itself, so cells compare by `repr`."""
    return a.type == b.type and [repr(v) for v in a.to_pylist()] == [repr(v) for v in b.to_pylist()]


def _o3(column: pa.ChunkedArray) -> pa.ChunkedArray:
    """Carried text leaves as `string` on every route (O3)."""
    return column.cast(pa.string()) if pa.types.is_large_string(column.type) else column


# U3: any passthrough type runs on the unified route.


def test_u3_passthrough_of_any_type_runs_unified_and_equals_source(tmp_path: Path) -> None:
    typed = _lossy_columns()
    source = pa.table({"h": pa.array([f"v{i}" for i in range(N)], pa.string()), **typed})
    result = _run(tmp_path, source, [redact_col("h"), *[pass_col(c) for c in typed]])
    assert QUALITY_METRICS_KEY in result.quality_metrics, "the table declined to the oracle"
    out = result.outputs[TABLE]
    assert out.column_names == source.column_names
    for name in typed:
        assert _same(out.column(name), _o3(source.column(name))), name
    assert out.column("h").to_pylist() != source.column("h").to_pylist()  # the target ran


# U4: the columns the lane always admitted give the output they gave before.


def test_u4_string_int_bool_control_matches_the_oracle(tmp_path: Path) -> None:
    source = pa.table(
        {
            "name": pa.array([f"n{i}" for i in range(N)], pa.string()),
            "email": pa.array([f"e{i}@x.io" for i in range(N)], pa.string()),
            "note": pa.array([f"t{i}" for i in range(N)], pa.string()),
            "n": pa.array(list(range(N)), pa.int64()),
            "flag": pa.array([i % 2 == 0 for i in range(N)], pa.bool_()),
        }
    )
    columns = [
        faker_col("name") if _COMPANION else redact_col("name"),
        hash_col("email") if _COMPANION else redact_col("email"),
        redact_col("note"),
        pass_col("n"),
        pass_col("flag"),
    ]
    on = _run(tmp_path, source, columns)
    off = _run(tmp_path, source, columns, tuning=RunTuning(unified_slice=False))
    assert QUALITY_METRICS_KEY in on.quality_metrics
    assert QUALITY_METRICS_KEY not in off.quality_metrics
    a, b = on.outputs[TABLE], off.outputs[TABLE]
    assert a.column_names == b.column_names
    for name in a.column_names:
        assert _same(a.column(name), b.column(name)), name
    assert a.schema.remove_metadata() == b.schema.remove_metadata()


# U5: frame columns keep the round-trip guard and the domain check.


def _group_key(name: str, group_by: str) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "group_key",
        "namespace": f"ns_{name}",
        "provider_config": {"group_by": group_by},
    }


def _amounts() -> pa.Array:
    return _cells([_D("1.50"), None, _D("-3.25")], pa.decimal128(12, 2))


def test_u5_group_by_sibling_is_a_frame_column_and_declines_outside_the_domain(
    tmp_path: Path,
) -> None:
    source = pa.table({"g": _amounts(), "k": pa.array([f"k{i}" for i in range(N)], pa.string())})
    result = _run(tmp_path, source, [pass_col("g"), _group_key("k", "g")])
    assert QUALITY_METRICS_KEY not in result.quality_metrics


def test_u5_a_third_passthrough_decimal_alone_does_not_decline(tmp_path: Path) -> None:
    source = pa.table(
        {"h": pa.array([f"v{i}" for i in range(N)], pa.string()), "amount": _amounts()}
    )
    result = _run(tmp_path, source, [redact_col("h"), pass_col("amount")])
    assert QUALITY_METRICS_KEY in result.quality_metrics
    assert result.outputs[TABLE].schema.field("amount").type == pa.decimal128(12, 2)


def test_u5_when_predicate_reading_a_decimal_column_declines(tmp_path: Path) -> None:
    source = pa.table(
        {"h": pa.array([f"v{i}" for i in range(N)], pa.string()), "amount": _amounts()}
    )
    guarded = {**redact_col("h"), "when": "amount > 1"}
    result = _run(tmp_path, source, [guarded, pass_col("amount")])
    assert QUALITY_METRICS_KEY not in result.quality_metrics


# U5b: the frame set follows the declared reads of every entry.


def _frame(columns: list[dict[str, Any]]) -> tuple[str, ...]:
    config = {"tables": [{"name": "t", "columns": columns}]}
    return frame_columns(config, "t", [c["name"] for c in columns], get_default_registry())


def test_u5b_passthrough_outside_every_read_is_not_a_frame_column() -> None:
    assert _frame([hash_col("h"), pass_col("a"), pass_col("b")]) == ("h",)


def test_u5b_derived_reads_and_joint_mask_key_are_frame_columns() -> None:
    cols = [
        pass_col("a"),
        pass_col("b"),
        pass_col("k"),
        pass_col("untouched"),
        {"name": "d", "strategy": "derived", "provider_config": {"expression": "a + 1"}},
        {
            "name": "j",
            "strategy": "joint_mask",
            "provider_config": {"key_by": "k", "columns": ["j"]},
        },
    ]
    got = _frame(cols)
    assert {"a", "k", "d", "j"} <= set(got)
    assert not {"b", "untouched"} & set(got)
    assert list(got) == [c["name"] for c in cols if c["name"] in got]  # source order


def test_u5b_a_reads_unknown_entry_makes_every_column_a_frame_column() -> None:
    cols = [
        pass_col("a"),
        pass_col("b"),
        {"name": "d", "strategy": "derived", "provider_config": {"expression": "a +* )"}},
    ]
    assert _frame(cols) == ("a", "b", "d")


def test_u5b_a_when_gated_node_adds_its_target_and_its_reads() -> None:
    cols = [{**hash_col("h"), "when": "a > 1"}, pass_col("a"), pass_col("b")]
    assert set(_frame(cols)) == {"h", "a"}


# U6: source pandas metadata that names columns the frame no longer holds.


def _pandas_written(tmp_path: Path) -> pa.Table:
    frame = pd.DataFrame(
        {"s": pd.array([f"v{i}" for i in range(N)], dtype="string"), "p": list(range(N))},
        index=pd.Index([10 * i for i in range(N)]),
    )
    path = tmp_path / "pandas.parquet"
    frame.to_parquet(path)
    return pq.read_table(path)


def test_u6_pandas_written_source_keeps_its_frame_dtype_and_carries_the_rest(
    tmp_path: Path,
) -> None:
    """The source's pandas metadata names every column; the frame holds only some of them."""
    frame = pd.DataFrame(
        {
            "s": pd.array([f"v{i}" for i in range(N)], dtype="string"),
            "p": pd.array([i if i % 3 else None for i in range(N)], dtype="Int64"),
            "q": [_D(i) for i in range(N)],
        }
    )
    path = tmp_path / "pandas.parquet"
    frame.to_parquet(path)
    source = pq.read_table(path)
    assert b"pandas" in (source.schema.metadata or {})
    result = _run(tmp_path, source, [redact_col("s"), pass_col("p"), pass_col("q")])
    assert QUALITY_METRICS_KEY in result.quality_metrics
    out = result.outputs[TABLE]
    assert out.column("p").equals(source.column("p"))
    assert out.column("q").equals(source.column("q"))
    assert out.to_pandas()["p"].dtype == pd.Int64Dtype()  # a carried column keeps its dtype hint


def test_u6_a_null_typed_column_keeps_the_oracle(tmp_path: Path) -> None:
    source = pa.table({"x": pa.array([None] * N), "y": pa.array([f"v{i}" for i in range(N)])})
    result = _run(tmp_path, source, [pass_col("x"), redact_col("y")])
    assert QUALITY_METRICS_KEY not in result.quality_metrics


def _with_index(entries: list[Any]) -> pa.Schema:
    blob = {"index_columns": entries, "column_indexes": [], "columns": []}
    return pa.schema([pa.field("a", pa.int64())], metadata={b"pandas": json.dumps(blob).encode()})


_DEFAULT_RANGE = {"kind": "range", "name": None, "start": 0, "stop": 3, "step": 1}


@pytest.mark.parametrize(
    ("entries", "designated"),
    [
        ([], False),
        ([_DEFAULT_RANGE], False),
        ([{**_DEFAULT_RANGE, "name": "myidx"}], True),
        ([{**_DEFAULT_RANGE, "step": 2, "stop": 6}], True),
        ([{**_DEFAULT_RANGE, "start": 5, "stop": 8}], True),
        (["__index_level_0__"], True),
    ],
    ids=["none", "default_range", "named_range", "step_two", "offset_range", "stored_column"],
)
def test_u6_a_designated_index_keeps_the_oracle(entries: list[Any], designated: bool) -> None:
    """A column nothing reads is never converted, so the index a table's metadata names is read
    from the metadata. A stored index column named in the config stays on the oracle, as before."""
    assert designates_stored_index(_with_index(entries), 3) is designated


def test_u6_unreadable_index_metadata_keeps_the_oracle() -> None:
    schema = pa.schema([pa.field("a", pa.int64())], metadata={b"pandas": b"{not json"})
    assert designates_stored_index(schema, 3) is True
    assert designates_stored_index(pa.schema([pa.field("a", pa.int64())]), 3) is False


# U7: a declared integer (cast from text at the boundary) nobody reads keeps the oracle's exact nullable-integer hint.


def test_u7_unread_declared_integer_keeps_its_nullable_dtype_hint(tmp_path: Path) -> None:
    big = 2**53 + 1
    source = pa.table(
        {
            "h": pa.array([f"v{i}" for i in range(N)], pa.string()),
            "n": pa.array([str(big) if i % 2 == 0 else None for i in range(N)], pa.string()),
        }
    )
    columns = [redact_col("h"), {**pass_col("n"), **INT_DECL, "error_policy": "fail"}]
    on = _run(tmp_path, source, columns)
    off = _run(tmp_path, source, columns, tuning=RunTuning(unified_slice=False))
    assert QUALITY_METRICS_KEY in on.quality_metrics, "the table declined to the oracle"
    a, b = on.outputs[TABLE], off.outputs[TABLE]
    assert a.schema.equals(b.schema, check_metadata=True)
    assert a.column("n").to_pylist() == [big if i % 2 == 0 else None for i in range(N)]
    widened = a.to_pandas()["n"]
    assert widened.dtype == pd.Int64Dtype()
    assert widened.iloc[0] == big


def test_one_unrepresentable_unread_column_keeps_the_other_dtype_hints(tmp_path: Path) -> None:
    """A dictionary column with duplicate labels is valid Arrow that pandas cannot hold, so the
    legacy route refuses it. On the unified route it loses only its own hint: the unread `Int64`
    column beside it keeps `Int64`, so a value past 2**53 reads back exactly, and its metadata
    equals what the legacy route writes for the same table without the unholdable column."""
    base = pa.Table.from_pandas(
        pd.DataFrame({"h": ["a", "b"], "n": pd.array([2**53 + 1, None], dtype="Int64")}),
        preserve_index=False,
    )
    labels = pa.DictionaryArray.from_arrays(pa.array([0, 1]), pa.array(["blue", "blue"]))
    source = base.append_column("d", labels)
    source.validate(full=True)
    on = _run(tmp_path, source, [redact_col("h"), pass_col("n"), pass_col("d")])
    assert QUALITY_METRICS_KEY in on.quality_metrics
    out = on.outputs[TABLE]
    read_back = out.select(["n"]).to_pandas()["n"]
    assert read_back.dtype == "Int64"
    assert int(read_back.iloc[0]) == 2**53 + 1
    off = _run(
        tmp_path, base, [redact_col("h"), pass_col("n")], tuning=RunTuning(unified_slice=False)
    ).outputs[TABLE]
    assert _pandas_column_meta(out, "n") == _pandas_column_meta(off, "n")


def _pandas_column_meta(table: pa.Table, name: str) -> dict[str, Any]:
    meta = json.loads(table.schema.metadata[b"pandas"])
    (entry,) = [c for c in meta["columns"] if c["name"] == name]
    return entry


def test_any_pandas_failure_on_an_unread_column_costs_only_its_own_hint(tmp_path: Path) -> None:
    """Pandas fails on a dictionary with list-valued labels. A column that pandas cannot hold
    passes through unchanged, the unified route still completes, and the nullable `Int64` beside it
    keeps its exact value. A uint64-index dictionary (`d1`) converts since PF-1 and is carried the
    same way."""
    base = pa.Table.from_pandas(
        pd.DataFrame({"h": ["a", "b"], "n": pd.array([2**53 + 1, None], dtype="Int64")}),
        preserve_index=False,
    )
    wide = pa.DictionaryArray.from_arrays(pa.array([0, 1], pa.uint64()), pa.array(["x", "y"]))
    nested = pa.DictionaryArray.from_arrays(
        pa.array([0, 1], pa.int32()), pa.array([[1, 2], [3]], pa.list_(pa.int64()))
    )
    source = base.append_column("d1", wide).append_column("d2", nested)
    source.validate(full=True)
    columns = [redact_col("h"), pass_col("n"), pass_col("d1"), pass_col("d2")]
    # The file only feeds the profile: plain text there, since Parquet cannot store the list labels.
    stored = source.set_column(2, "d1", pa.array(["x", "y"])).set_column(
        3, "d2", pa.array(["x", "y"])
    )
    path = write_source(stored.replace_schema_metadata(None), tmp_path / "t.parquet")
    on = run_pipeline(
        make_cfg(columns, path=path),
        sources={TABLE: source},
        engine_version="uf-domain-s2",
        key_provider=key_provider(),
        auto_chunk=False,
        tuning=RunTuning(unified_slice=True),
    )
    assert QUALITY_METRICS_KEY in on.quality_metrics, "the table declined to the oracle"
    out = on.outputs[TABLE]
    for name in ("d1", "d2"):
        assert out.column(name).equals(source.column(name))
    read_back = out.select(["n"]).to_pandas()["n"]
    assert read_back.dtype == "Int64"
    assert int(read_back.iloc[0]) == 2**53 + 1


@pytest.mark.parametrize(
    "raised",
    [
        pa.ArrowMemoryError("out of memory"),
        pa.ArrowException("Unknown error: Wrapping <value> failed"),
        MemoryError(),
    ],
    ids=["arrow-memory-error", "bare-arrow-memory-text", "memory-error"],
)
def test_a_memory_failure_in_a_hint_conversion_propagates(
    monkeypatch: pytest.MonkeyPatch, raised: BaseException
) -> None:
    """Only a conversion failure costs the hint. A memory failure, typed or worded, still stops
    the job, so a retry under pressure never emits output missing a valid dtype hint."""
    from decoy_engine.execution.pipeline import _source_types

    def fail(*_args: Any, **_kwargs: Any) -> pd.DataFrame:
        raise raised

    monkeypatch.setattr(_source_types, "arrow_to_frame", fail)
    empty = pa.table({"c": pa.array([], pa.int64())})
    with pytest.raises((MemoryError, pa.ArrowException)) as caught:
        _source_types._hint_part(empty)
    assert caught.value.__context__ is None and caught.value.__cause__ is None


def test_a_plain_conversion_failure_in_a_hint_costs_only_the_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.execution.pipeline import _source_types

    def fail(*_args: Any, **_kwargs: Any) -> pd.DataFrame:
        raise TypeError("unhashable type: 'list'")

    monkeypatch.setattr(_source_types, "arrow_to_frame", fail)
    assert _source_types._hint_part(pa.table({"c": pa.array([], pa.int64())})) is None
