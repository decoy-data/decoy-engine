"""ASSEMBLER-LABELS: one namespace downstream, the physical field names.

pandas names a column by its stored label. A plan, a profile and the masking handlers use field
names. A label that is the field name's source form (an integer 1 for field "1", a tuple for
field "('a', 'x')") is renamed to the field name at ingest, so those sources mask and assemble
like any other. A label that is not that form (a relabelled field, a swap, a stored index named
like a label) is refused before any masking reads the wrong column.

Plan: docs/plans/2026-11-27-date-range-sentinel.md, row ASSEMBLER-LABELS.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import ExecutionError
from tests._declared_schema import declare_rest
from tests.native._chunked_date_shift_support import ds_col
from tests.native._chunked_entry_support import key_provider, make_config, passthrough, redact
from tests.parity import _d2b_shapes as s
from tests.parity._d1a_hash_data import column_seed
from tests.unit.execution._auto_chunk_support import write_source
from tests.unit.execution.when import _write_support as ws
from tests.unit.profile.test_widened_profile import _relabelled

_REFUSED = reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH
_TUPLES = pd.MultiIndex.from_tuples([("a", "x"), ("b", "y")])
_LABELS: dict[str, Any] = {"integer": [1, 2], "tuple": _TUPLES}


def _with_labels(labels: Any) -> pa.Table:
    """Written from a frame with these labels, so the table stores how to read them back."""
    frame = pd.DataFrame({0: ["first", "second"], 1: [10, 20]})
    frame.columns = labels
    return pa.Table.from_pandas(frame)


def _rewritten(table: pa.Table, fields: list[str], names: list[Any]) -> pa.Table:
    """`table` with its fields renamed, and its stored labels set to `names`."""
    meta = json.loads(table.schema.metadata[b"pandas"])
    for entry, field, name in zip(meta["columns"], fields, names, strict=True):
        entry["field_name"], entry["name"] = field, name
    return table.rename_columns(fields).replace_schema_metadata(
        {b"pandas": json.dumps(meta).encode()}
    )


def _swap_source() -> pa.Table:
    """Fields x, y, secret read back by pandas as y, z, secret: the label `y` is field `x`."""
    frame = pd.DataFrame(
        {"y": [1, 0, 0], "z": pd.array([0, 1, None], dtype="Int64"), "secret": ["a", "b", "c"]}
    )
    table = pa.Table.from_pandas(frame, preserve_index=False)
    return _rewritten(table, ["x", "y", "secret"], ["y", "z", "secret"])


def test_a_swap_with_a_when_predicate_is_refused_on_both_routes() -> None:
    source = _swap_source()
    assert list(source.to_pandas().columns) == ["y", "z", "secret"]
    plan = ws.plan([("secret", ws.seed("redact", when="y == 1"))])
    for run in (ws.run, ws.run_sequential):
        with pytest.raises(ExecutionError) as caught:
            run(plan, source)
        assert caught.value.code == _REFUSED


def test_a_relabelled_field_is_refused_on_both_routes() -> None:
    """Field `foo` carries the label `logical`, the name a profile gives it."""
    source = _relabelled(pa.array(["sample-a", "sample-b"]))
    columns = {"logical": column_seed("redact", namespace=None), "n": s.passthrough()}
    shape = s.Shape(s.make_plan({"T": s.table_seed(columns)}), s.graph(), {"T": source})
    for run in (s.run_full, s.run_seq):
        with pytest.raises(ExecutionError) as caught:
            run(shape)
        assert caught.value.code == _REFUSED


def test_a_stored_index_named_like_a_label_is_refused() -> None:
    """Field `foo` is labelled `idx`, and the stored index field is also named `idx`."""
    frame = pd.DataFrame({"foo": [1, 2], "n": [3, 4]}, index=pd.Index([5, 6], name="idx"))
    table = pa.Table.from_pandas(frame)
    meta = json.loads(table.schema.metadata[b"pandas"])
    for entry in meta["columns"]:
        if entry["field_name"] == "foo":
            entry["name"] = "idx"
    source = table.replace_schema_metadata({b"pandas": json.dumps(meta).encode()})
    plan = s.make_plan({"T": s.table_seed({"foo": s.passthrough(), "n": s.passthrough()})})
    shape = s.Shape(plan, s.graph(), {"T": source})
    for run in (s.run_full, s.run_seq):
        with pytest.raises(ExecutionError) as caught:
            run(shape)
        assert caught.value.code == _REFUSED


def _pipeline(tmp_path: Path, source: pa.Table, columns: list[dict[str, Any]], **opts: Any) -> Any:
    config = make_config(columns)
    path = str(tmp_path / "source.parquet")
    write_source(source, path)
    config["sources"]["t"] = {"type": "file", "format": "parquet", "path": path}
    config["targets"]["t"] = {"type": "file", "format": "parquet", "path": path + ".out"}
    declare_rest(config, {"t": source})
    return run_pipeline(
        config,
        {"t": source},
        engine_version="test",
        auto_chunk=False,
        key_provider=key_provider(),
        **opts,
    ).outputs["t"]


@pytest.mark.parametrize("kind", list(_LABELS))
@pytest.mark.parametrize("route", ["full_frame", "sequential", "unified"])
def test_integer_and_tuple_labels_are_masked_under_their_field_names(
    kind: str, route: str, tmp_path: Path
) -> None:
    source = _with_labels(_LABELS[kind])
    secret, keep = source.schema.names[0], source.schema.names[1]
    if route == "unified":
        out = _pipeline(
            tmp_path, source, [redact(secret), passthrough(keep)], unified_slice_enabled=True
        )
    else:
        columns = {secret: column_seed("redact", namespace=None), keep: s.passthrough()}
        shape = s.Shape(s.make_plan({"T": s.table_seed(columns)}), s.graph(), {"T": source})
        out = (s.run_full(shape) if route == "full_frame" else s.run_seq(shape)).outputs["T"]
    assert out.schema.names == source.schema.names
    assert out.column(secret).to_pylist() == ["REDACTED", "REDACTED"]
    assert out.column(keep).to_pylist() == [10, 20]
    assert out.schema.field(keep).type == pa.int64()


def test_a_masked_integer_labelled_date64_keeps_its_type(tmp_path: Path) -> None:
    frame = pd.DataFrame({0: [dt.date(2020, 1, 1), dt.date(2020, 1, 2)], 1: [1, 2]})
    frame.columns = [1, 2]
    table = pa.Table.from_pandas(frame)
    source = table.set_column(0, "1", table.column(0).cast(pa.date64()))
    out = _pipeline(
        tmp_path,
        source,
        [ds_col("1", date_format=None), passthrough("2")],
        execution_mode="full_frame",
    )
    assert out.schema.field("1").type == pa.date64()
    assert out.schema.names == ["1", "2"]
