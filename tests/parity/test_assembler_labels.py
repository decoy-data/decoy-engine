"""ASSEMBLER-LABELS: one namespace downstream, the physical field names.

pandas names a column by the label stored in the source's metadata. A plan, a profile and the
masking handlers use field names. The one conversion owner (`arrow_to_frame`) therefore never
trusts a label: it names each column by position from the physical field names. A relabelled
field, a swap, a stored index named like a column, and integer, `None` or tuple labels all run,
and every published value comes from the field the rule named.

Plan: docs/plans/2026-11-27-date-range-sentinel.md, row ASSEMBLER-LABELS.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from decoy_engine import RunTuning
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import run_fk_out_of_core
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.plan._types import SeedEnvelope, TableSeed
from decoy_engine.profile._readers import LazySource
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from tests._declared_schema import UNDECLARED_ON_PURPOSE, declare_rest
from tests.acceptance._f06_support import column as f06_column
from tests.acceptance._f06_support import run as run_f06
from tests.acceptance.test_f06_route_parity import _fk_cfg, _fk_sources
from tests.native._chunked_entry_support import key_provider, make_config, passthrough, redact
from tests.parity import _d2b_shapes as s
from tests.parity._d1a_hash_data import column_seed
from tests.unit.execution._auto_chunk_support import write_source
from tests.unit.execution.test_out_of_core_relation import _hash_col
from tests.unit.execution.when import _write_support as ws
from tests.unit.profile.test_widened_profile import _profile, _relabelled

_SECRET = ["alpha", "bravo", "charlie"]
_KEEP = [10, 20, 30]


def _labelled(table: pa.Table, labels: list[Any]) -> pa.Table:
    """`table` (physical fields kept) whose stored pandas metadata names its columns `labels`.

    The metadata comes from a real `from_pandas` of a frame with those labels, so it is what a
    producer would write; only the field names are then pointed back at the table's fields."""
    frame = table.to_pandas(ignore_metadata=True)
    frame.columns = pd.Index(labels, dtype=object, tupleize_cols=False)
    meta = pa.Table.from_pandas(frame, preserve_index=False).schema.pandas_metadata
    for entry, field in zip(meta["columns"], table.schema.names, strict=True):
        entry["field_name"] = field
    return table.replace_schema_metadata({b"pandas": json.dumps(meta).encode()})


def _swapped() -> pa.Table:
    """Fields `x` (strings) and `y` (integers) carry each other's label."""
    return _labelled(pa.table({"x": _SECRET, "y": _KEEP}), ["y", "x"])


# ------------------------------------------------------------------ routes

_PIPE_KWARGS: dict[str, dict[str, Any]] = {
    "full_frame": {"execution_mode": "full_frame", "auto_chunk": False},
    "native_chunked": {"auto_chunk": True, "chunk_size_rows": 1, "auto_chunk_threshold_rows": 1},
    "unified": {"tuning": RunTuning(unified_slice=True), "auto_chunk": False},
}


def _pipeline(tmp_path: Path, source: pa.Table, columns: list[dict[str, Any]], **opts: Any) -> Any:
    config = make_config(columns)
    path = str(tmp_path / "source.parquet")
    write_source(source, path)
    config["sources"]["t"] = {"type": "file", "format": "parquet", "path": path}
    config["targets"]["t"] = {"type": "file", "format": "parquet", "path": path + ".out"}
    declare_rest(config, {"t": source})
    return run_pipeline(
        config, {"t": source}, engine_version="test", key_provider=key_provider(), **opts
    )


def _run_every_route(tmp_path: Path, source: pa.Table, rules: dict[str, str]) -> dict[str, Any]:
    """`source` through the pandas adapter, the sequential executor and each pipeline route.

    `rules` maps a field name to `redact` or `passthrough`."""
    seeds = {
        n: column_seed("redact", namespace=None) if r == "redact" else s.passthrough()
        for n, r in rules.items()
    }
    shape = s.Shape(s.make_plan({"T": s.table_seed(seeds)}), s.graph(), {"T": source})
    outputs = {"adapter": s.run_full(shape).outputs["T"], "run_seq": s.run_seq(shape).outputs["T"]}
    columns = [redact(n) if r == "redact" else passthrough(n) for n, r in rules.items()]
    for route, kwargs in _PIPE_KWARGS.items():
        (tmp_path / route).mkdir()
        result = _pipeline(tmp_path / route, source, columns, **kwargs)
        outputs[route] = result.outputs["t"]
        if route == "native_chunked":
            assert result.quality_metrics["auto_chunk"]["mode"] == "chunked"
    return outputs


def test_a_swap_masks_the_field_the_rule_names_on_every_route(tmp_path: Path) -> None:
    """(a) `x` carries the label `y` and `y` the label `x`. Redacting `x` masks the strings."""
    outputs = _run_every_route(tmp_path, _swapped(), {"x": "redact", "y": "passthrough"})
    for route, out in outputs.items():
        assert out.schema.names == ["x", "y"], route
        assert out.column("x").to_pylist() == ["REDACTED"] * 3, route
        assert out.column("y").to_pylist() == _KEEP, route


def test_a_swap_with_a_when_predicate_reads_the_field_name() -> None:
    """The gate `y == 20` is judged on the field `y` (the integers), not the column labelled `y`."""
    plan = ws.plan([("x", ws.seed("redact", when="y == 20"))])
    for run in (ws.run, ws.run_sequential):
        out = run(plan, _swapped(), unconfigured_column_policy=UNDECLARED_ON_PURPOSE)
        assert out.column("x").to_pylist() == ["alpha", "REDACTED", "charlie"]
        assert out.column("y").to_pylist() == _KEEP


def _two_column_shape(first: str, source: pa.Table) -> s.Shape:
    columns = {first: column_seed("redact", namespace=None), "n": s.passthrough()}
    return s.Shape(s.make_plan({"T": s.table_seed(columns)}), s.graph(), {"T": source})


def test_a_relabelled_field_is_addressed_by_its_field_name(tmp_path: Path) -> None:
    """(b) Field `x` is labelled `z`. A rule on `x` masks it; a rule on `z` finds no column."""
    source = _labelled(pa.table({"x": _SECRET, "n": _KEEP}), ["z", "n"])
    for run in (s.run_full, s.run_seq):
        out = run(_two_column_shape("x", source)).outputs["T"]
        assert out.column("x").to_pylist() == ["REDACTED"] * 3
        assert out.column("n").to_pylist() == _KEEP
        with pytest.raises(KeyError):
            run(_two_column_shape("z", source))
    with pytest.raises(PipelineValidationError) as caught:
        _pipeline(tmp_path, source, [redact("z"), passthrough("n")], auto_chunk=False)
    assert caught.value.code == "source_file.declared_column_missing"


@pytest.mark.parametrize("kind", ["resident", "local"])
def test_the_profile_lists_the_field_name_of_a_relabelled_source(kind: str, tmp_path: Path) -> None:
    profile = _profile(kind, _relabelled(pa.array(["a", "b"])), tmp_path)
    assert [c.name for c in profile.columns] == ["foo", "n"]


def test_a_data_column_and_a_stored_index_with_one_name_run(tmp_path: Path) -> None:
    """(c) A data column `id` and a row index named `id` (stored as `__index_level_0__`)."""
    frame = pd.DataFrame({"id": _SECRET, "n": _KEEP}, index=pd.Index([7, 8, 9], name="id"))
    source = pa.Table.from_pandas(frame)
    assert source.schema.names == ["id", "n", "__index_level_0__"]
    outputs = _run_every_route(tmp_path, source, {"id": "redact", "n": "passthrough"})
    for route, out in outputs.items():
        assert out.column("id").to_pylist() == ["REDACTED"] * 3, route
        assert out.column("n").to_pylist() == _KEEP, route


_ODD_LABELS = {"None": None, "0": 0, "('a', 'b')": ("a", "b")}


@pytest.mark.parametrize("field", list(_ODD_LABELS))
def test_none_integer_and_tuple_labels_run_under_their_str_form(field: str, tmp_path: Path) -> None:
    """(d) The stored label is `None`, `0` or `('a', 'b')`; the field and the rule say its str."""
    source = _labelled(pa.table({field: _SECRET, "n": _KEEP}), [_ODD_LABELS[field], "n"])
    outputs = _run_every_route(tmp_path, source, {field: "redact", "n": "passthrough"})
    for route, out in outputs.items():
        assert out.schema.names == [field, "n"], route
        assert out.column(field).to_pylist() == ["REDACTED"] * 3, route
        assert out.column("n").to_pylist() == _KEEP, route


# ------------------------------------------------------------------ out-of-core (e)


def _swapped_parent(plain: pa.Table) -> pa.Table:
    """`plain`'s fields `id` and `label` carrying each other's stored label."""
    return _labelled(plain, ["label", "id"])


def _fk_label_redacted(tmp_path: Path) -> dict[str, Any]:
    cfg = _fk_cfg(tmp_path, endpoints=False)
    parent = next(t for t in cfg["tables"] if t["name"] == "parent")
    parent["columns"] = [
        f06_column("label", "redact") if c["name"] == "label" else c for c in parent["columns"]
    ]
    return cfg


def _publish_parent(work: Path, tables: dict[str, pa.Table], mode: str) -> pa.Table:
    work.mkdir()
    sources: dict[str, Any] = {}
    for name, table in tables.items():
        pq.write_table(table, work / f"{name}.parquet")
        sources[name] = LazySource(path=work / f"{name}.parquet")
    run_f06(
        _fk_label_redacted(work),
        sources,
        execution_mode=mode,
        sink=ParquetTransactionalSink(work / "published"),
    )
    return pq.read_table(work / "published" / "parent.parquet")


def test_a_swapped_fk_parent_publishes_like_its_plain_twin(tmp_path: Path) -> None:
    plain_tables = _fk_sources()
    swapped_tables = {**plain_tables, "parent": _swapped_parent(plain_tables["parent"])}
    plain = _publish_parent(tmp_path / "plain", plain_tables, "out_of_core")
    swapped = _publish_parent(tmp_path / "swap", swapped_tables, "out_of_core")
    assert swapped.schema.names == ["id", "label"]
    assert swapped.column("label").to_pylist() == ["REDACTED"] * 5
    assert swapped.column("id").to_pylist() == plain.column("id").to_pylist()


def test_a_swapped_fk_parent_through_a_source_loader(tmp_path: Path) -> None:
    """(e) `sources={}` and a `source_loader` serve the swapped parent."""
    plain_tables = _fk_sources()
    swapped_tables = {**plain_tables, "parent": _swapped_parent(plain_tables["parent"])}
    plain = _publish_parent(tmp_path / "plain", plain_tables, "out_of_core")
    work = tmp_path / "loader"
    work.mkdir()
    run_f06(
        _fk_label_redacted(work),
        {},
        execution_mode="out_of_core",
        source_loader=swapped_tables.__getitem__,
        source_loader_schemas={n: t.schema for n, t in swapped_tables.items()},
        sink=ParquetTransactionalSink(work / "published"),
    )
    got = pq.read_table(work / "published" / "parent.parquet")
    assert got.column("label").to_pylist() == ["REDACTED"] * 5
    assert got.column("id").to_pylist() == plain.column("id").to_pylist()


def _direct_plan() -> Any:
    per_table = (
        (
            "customers",
            TableSeed(
                per_column=(
                    ("customer_id", _hash_col("cust")),
                    ("x", column_seed("redact", namespace=None)),
                    ("y", s.passthrough()),
                ),
                per_group=(),
            ),
        ),
        ("orders", TableSeed(per_column=(("customer_id", _hash_col("cust")),), per_group=())),
    )
    return SimpleNamespace(seed_envelope=SeedEnvelope(job_seed=b"\x00" * 8, per_table=per_table))


def test_a_swapped_parent_through_the_direct_out_of_core_runner(tmp_path: Path) -> None:
    """(e) `run_fk_out_of_core` called on its own: no pipeline entry ran before it."""
    plain = pa.table({"customer_id": ["c1", "c2", "c3"], "x": _SECRET, "y": _KEEP})
    orders = pa.table({"customer_id": ["c2", "c1", "c3"]})
    edge = RelationshipEdge(
        "customers", ("customer_id",), "orders", ("customer_id",), "cust", OrphanPolicy.FAIL
    )
    graph = RelationshipGraph(edges=(edge,), ordering=())

    def go(customers: pa.Table, name: str) -> pa.Table:
        return run_fk_out_of_core(
            _direct_plan(),
            {"customers": customers, "orders": orders},
            config={},
            registry=get_default_registry(),
            relationship_graph=graph,
            temp_dir=tmp_path / name,
        ).outputs["customers"]

    want = go(plain, "plain")
    got = go(_labelled(plain, ["customer_id", "y", "x"]), "swap")
    assert got.schema.names == ["customer_id", "x", "y"]
    assert got.column("x").to_pylist() == ["REDACTED"] * 3
    assert got.column("y").to_pylist() == _KEEP
    assert got.column("customer_id").to_pylist() == want.column("customer_id").to_pylist()


# ------------------------------------------------------------------ unified lane (f)


def test_the_unified_lane_matches_legacy_for_a_swap(tmp_path: Path) -> None:
    """(f) The same output as the legacy lane (the lane may decline; the output is the same)."""
    columns = [redact("x"), passthrough("y")]
    outs = {}
    for name, flag in (("unified", True), ("legacy", False)):
        (tmp_path / name).mkdir()
        result = _pipeline(
            tmp_path / name,
            _swapped(),
            columns,
            tuning=RunTuning(unified_slice=flag),
            auto_chunk=False,
        )
        outs[name] = result.outputs["t"].to_pydict()
    assert outs["unified"] == outs["legacy"]
    assert outs["unified"] == {"x": ["REDACTED"] * 3, "y": _KEEP}


# ------------------------------------------------------------------ the converter itself (g)


def test_non_index_fields_keep_their_physical_order() -> None:
    """The positional rename relies on this: `to_pandas` lists the non-index fields in order."""
    frame = pd.DataFrame({"b": [1], "a": [2], "c": [3]}, index=pd.Index([9], name="b"))
    table = pa.Table.from_pandas(frame)
    assert table.schema.names == ["b", "a", "c", "__index_level_0__"]
    assert list(table.to_pandas().columns) == ["b", "a", "c"]
    reordered = table.select(["c", "__index_level_0__", "a", "b"])
    assert list(reordered.to_pandas().columns) == ["c", "a", "b"]


def _unreachable(column: str | None) -> NoReturn:
    raise AssertionError("conversion failed")


_LABEL_POOLS = {
    "str": st.sampled_from(["a", "b", "c", "id", "x"]),
    "int": st.integers(min_value=-3, max_value=3),
    "tuple": st.tuples(st.sampled_from(["a", "b"]), st.sampled_from(["x", "y"])),
    "none": st.none(),
}


@settings(max_examples=60, deadline=None)
@given(
    kind=st.sampled_from(sorted(_LABEL_POOLS)),
    data=st.data(),
    width=st.integers(min_value=1, max_value=4),
    index_name=st.one_of(st.none(), st.sampled_from(["a", "id", "x", "f0"])),
)
def test_converted_columns_are_the_non_index_field_names(
    kind: str, data: st.DataObject, width: int, index_name: str | None
) -> None:
    """(g) For any stored labels, with or without a stored index, the frame's columns are the
    non-index field names, in field order, holding that field's values."""
    fields = [f"f{i}" for i in range(width)]
    labels = [data.draw(_LABEL_POOLS[kind]) for _ in fields]
    assume(len({repr(label) for label in labels}) == len(labels))
    values = {f: [i, i + 100] for i, f in enumerate(fields)}
    table = _labelled(pa.table(values), labels)
    if index_name is not None:
        frame = pd.DataFrame(values, index=pd.Index([5, 6], name=index_name))
        written = pa.Table.from_pandas(frame)
        meta = written.schema.pandas_metadata
        for entry in meta["columns"]:
            if entry["field_name"] in fields:
                entry["name"] = labels[fields.index(entry["field_name"])]
        table = written.replace_schema_metadata({b"pandas": json.dumps(meta, default=str).encode()})
    got = arrow_to_frame(table, on_unrepresentable=_unreachable)
    assert list(got.columns) == fields
    for i, f in enumerate(fields):
        assert got[f].tolist() == [i, i + 100]
