"""DATE-SHIFT-TYPED T3a: a typed `date32` `date_shift` column runs native on the unified slice.

Every run poisons the pandas adapter, so a silent decline cannot pass. The lane-off run is the
oracle: the native output must equal it, schema metadata included. The gate cells at the end
hold what must not change (a declared date column stays text, a typed `when:` declines, the
chunked route still declines a typed column).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons, run_mask_chunked, run_pipeline
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.declared_casting import _boundary
from decoy_engine.execution._adapter import ExecutionResult
from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY
from decoy_engine.execution.native._chunked_evidence import ARROW_PYTHON, RUST_COMPANION
from decoy_engine.execution.native._operator_config_rejections import (
    date_shift_config_rejection,
    date_shift_resident_decline,
    masked_output_type,
)
from decoy_engine.execution.native._operator_params import DateShiftParams
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode as Decline
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.io import SourceDateUnrepresentableError
from tests.native._chunked_entry_support import ENGINE_VERSION, key_provider, split
from tests.physical.test_unified_route_evidence import NEEDS_COMPANION, _oracle_poisoned
from tests.unit.strategies.test_date_shift_typed import _cfg

DATE = ColumnShape.DATE
OPERATOR = "native_date_shift"
YEAR_10000_DAY = 2_932_897
MARKER = dt.date(2024, 2, 3)


def _dates(n: int) -> list[dt.date | None]:
    base = dt.date(2000, 1, 1)
    return [None if i % 7 == 3 else base + dt.timedelta(days=i * 3) for i in range(n)]


def _table(values: list[Any], typ: pa.DataType | None = None, *, with_p: bool = True) -> pa.Table:
    cols = {"d": pa.array(values, typ or pa.date32())}
    if with_p:
        cols["p"] = pa.array(range(len(values)), pa.int64())
    return pa.table(cols)


def _config(directory: Path, table: pa.Table, **provider_config: Any) -> dict[str, Any]:
    config = _cfg(directory, table, provider_config=provider_config)
    if "p" not in table.column_names:
        config["tables"][0]["columns"] = config["tables"][0]["columns"][:1]
    return config


def _go(config: dict[str, Any], table: pa.Table, *, lane: bool) -> ExecutionResult:
    return run_pipeline(
        config,
        {"t": table},
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        unified_slice_enabled=lane,
    )


def _pair(
    monkeypatch: pytest.MonkeyPatch, config: dict[str, Any], table: pa.Table
) -> tuple[ExecutionResult, ExecutionResult, dict[str, Any]]:
    """(native run, lane-off oracle run, the date_shift evidence node); the native run has the
    pandas adapter poisoned, and its output equals the oracle's, schema metadata included."""
    off = _go(config, table, lane=False)
    with _oracle_poisoned(monkeypatch):
        on = _go(config, table, lane=True)
    got, want = on.outputs["t"], off.outputs["t"]
    assert got.schema.equals(want.schema, check_metadata=True)
    assert got.to_pylist() == want.to_pylist()
    nodes = [n for n in on.quality_metrics[QUALITY_METRICS_KEY]["nodes"].values()]
    node = next(n for n in nodes if n["operator"] == OPERATOR)
    return on, off, node


@NEEDS_COMPANION
def test_t3a_1_a_date32_column_runs_native_and_equals_the_oracle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kills: `needs_index_kernel` and the registry still refusing a column with no format."""
    table = _table(_dates(2000))
    on, _, node = _pair(monkeypatch, _config(tmp_path, table), table)
    assert node["executed_backend"] == RUST_COMPANION
    assert on.outputs["t"].schema.field("d").type == pa.date32()
    assert on.outputs["t"].column("d").to_pylist() != table.column("d").to_pylist()


@NEEDS_COMPANION
def test_t3a_2_a_table_with_only_the_typed_column_loads_the_kernel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kills: `needs_index_kernel` still keyed on a format (the kernel is never loaded)."""
    table = _table(_dates(50), with_p=False)
    _, _, node = _pair(monkeypatch, _config(tmp_path, table), table)
    assert node["compiled_kernel_executed"] is True


def test_t3a_3_the_binding_and_the_emitted_field_are_date32_for_a_typed_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kills: `masked_output_type` giving `string`."""
    table = pa.table(
        {
            "d": pa.array(_dates(20), pa.date32()),
            "s": pa.array([f"2024-01-{i % 28 + 1:02d}" for i in range(20)], pa.string()),
        }
    )
    config = _config(tmp_path, table)
    config["tables"][0]["columns"].append(
        {
            "name": "s",
            "strategy": "date_shift",
            "namespace": "ns_s",
            "provider_config": {"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d"},
        }
    )
    inputs = capture_physical_plan_inputs(config, {"t": table}, engine_version=ENGINE_VERSION)
    nodes = {n.columns[0]: n for n in compile_physical_plan(inputs).tables[0].nodes}
    for name, typ in (("d", pa.date32()), ("s", pa.string())):
        binding = nodes[name].execution
        assert binding is not None, name
        assert binding.output_schema.field(name).type == typ
    typed = nodes["d"].execution
    assert typed is not None and isinstance(typed.params, DateShiftParams)
    assert typed.params.domain.shape is DATE
    out_schema = _go(config, table, lane=True).outputs["t"].schema
    assert (out_schema.field("d").type, out_schema.field("s").type) == (pa.date32(), pa.string())
    assert masked_output_type("date_shift", DATE) == pa.date32()
    assert masked_output_type("date_shift", None) == pa.string()
    assert masked_output_type("hash", DATE) == pa.string()


@NEEDS_COMPANION
@pytest.mark.parametrize(
    "values",
    [_dates(40), [None] * 6, []],
    ids=["normal", "all_null", "zero_rows"],
)
def test_t3a_4_the_schema_with_metadata_equals_the_oracle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, values: list[Any]
) -> None:
    """Replaces the B5 entry: the pandas metadata is the oracle's. Kills: dropping `keep_types`
    (the all-null column leaves as Arrow null) and a zero-row column that is not `double`
    (the oracle gives double)."""
    table = _table(values, with_p=False)
    on, off, node = _pair(monkeypatch, _config(tmp_path, table), table)
    assert node["executed_backend"] in {RUST_COMPANION, ARROW_PYTHON}
    assert node["executed"] is True
    got = on.outputs["t"].schema
    assert got.metadata == off.outputs["t"].schema.metadata
    expected = {40: pa.date32(), 6: pa.date32(), 0: pa.float64()}[len(values)]
    assert got.field("d").type == expected


@pytest.mark.parametrize("typ", [pa.date64(), pa.timestamp("us")], ids=["date64", "timestamp"])
def test_t3a_5_the_resident_gate_admits_only_date32(typ: pa.DataType) -> None:
    """Guard. Kills: `date_shift_resident_decline` returning None for every type."""
    resident = {"t": pa.schema([pa.field("d", typ)]).empty_table()}
    gate = {"min_days": -30, "max_days": 30}
    rejection = date_shift_config_rejection(
        "d", "t", None, namespace="ns", provider_config=gate, resident_sources=resident, shape=DATE
    )
    assert rejection is not None and rejection.code is Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE
    assert rejection.reason == f"date_shift_typed_type_not_native:d:{typ!s}"
    one = date_shift_resident_decline("d", typ)
    assert one is not None and one.reason == rejection.reason
    assert date_shift_resident_decline("d", pa.date32()) is None
    ok = {"t": pa.schema([pa.field("d", pa.date32())]).empty_table()}
    assert (
        date_shift_config_rejection(
            "d", "t", None, namespace="ns", provider_config=gate, resident_sources=ok, shape=DATE
        )
        is None
    )


def test_t3a_5_a_date64_source_runs_the_oracle_and_equals_the_lane_off_run(
    tmp_path: Path,
) -> None:
    """A file source cannot carry `date64` to the slice, so the gate cell above is the real case;
    this run proves the in-memory case still gives the oracle's output."""
    typed = _table(_dates(30), pa.date64())
    config = _config(tmp_path, _table(_dates(30)))
    on, off = _go(config, typed, lane=True), _go(config, typed, lane=False)
    assert on.outputs["t"].schema.equals(off.outputs["t"].schema, check_metadata=True)
    assert on.outputs["t"].to_pylist() == off.outputs["t"].to_pylist()


def test_t3a_6_the_profile_is_not_read_for_a_typed_column() -> None:
    """Kills: the `DATE` branch falling through to `resolve_input_arrow_type` with the profile."""
    cols = [SimpleNamespace(name="d", dtype="object")]
    profile = SimpleNamespace(tables=[SimpleNamespace(name="t", columns=cols)])
    gate = {"min_days": -30, "max_days": 30}
    for typ, expected in ((pa.date32(), None), (pa.date64(), "date64")):
        resident = {"t": pa.schema([pa.field("d", typ)]).empty_table()}
        for label in ("object", "datetime64[ns]"):
            cols[0].dtype = label
            got = date_shift_config_rejection(
                "d", "t", profile, namespace="ns", provider_config=gate,
                resident_sources=resident, shape=DATE,
            )  # fmt: skip
            assert (got is None) if expected is None else (expected in got.reason)  # type: ignore[union-attr]
    cols[0].dtype = "datetime64[ns]"
    none = date_shift_config_rejection(
        "d", "t", profile, namespace="ns", provider_config=gate, resident_sources=None, shape=DATE
    )
    assert none is not None and none.code is Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE


def test_t3a_7_a_declared_date_column_stays_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard. Kills: `requirements_for` reading `plan_column_shapes` and typing the F06 column."""
    table = _table(_dates(20), with_p=False)
    config = _config(tmp_path, table, date_format="%Y-%m-%d")
    monkeypatch.setattr(
        _boundary, "declared_date_shift_columns", lambda _p: frozenset({("t", "d")})
    )
    inputs = capture_physical_plan_inputs(config, {"t": table}, engine_version=ENGINE_VERSION)
    (node,) = compile_physical_plan(inputs).tables[0].nodes
    assert node.execution is None
    assert node.decline_code == "source_type_not_string"
    on, off = _go(config, table, lane=True), _go(config, table, lane=False)
    assert on.outputs["t"].to_pylist() == off.outputs["t"].to_pylist()
    assert not any(
        n["operator"] == OPERATOR
        for n in on.quality_metrics.get(QUALITY_METRICS_KEY, {}).get("nodes", {}).values()
    )


@NEEDS_COMPANION
def test_t3a_8_sentinels_stay_and_are_counted_like_the_oracle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard."""
    values = [*_dates(30), MARKER, MARKER]
    table = _table(values)
    config = _config(tmp_path, table, preserve_values=[MARKER.isoformat()])
    on, _, node = _pair(monkeypatch, config, table)
    kept = [i for i, v in enumerate(values) if v == MARKER]
    assert all(on.outputs["t"].column("d")[i].as_py() == MARKER for i in kept)
    assert node["preserved_rows"] == len(kept)


def test_t3a_8_a_year_10000_cell_is_refused_with_no_value_in_the_message(
    tmp_path: Path,
) -> None:
    far = pa.array([YEAR_10000_DAY, 19000, None, 19002], pa.int32()).cast(pa.date32())
    table = _table(far, pa.date32())
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        _go(_config(tmp_path, table), table, lane=True)
    assert caught.value.code == reasons.runtime.SOURCE_DATE_UNREPRESENTABLE
    assert "10000" not in str(caught.value) and str(YEAR_10000_DAY) not in str(caught.value)


def test_t3a_8_a_typed_when_predicate_declines_the_slice(tmp_path: Path) -> None:
    """Guard."""
    table = _table(_dates(20))
    config = _config(tmp_path, table)
    config["tables"][0]["columns"][0]["when"] = "p > 3"
    on, off = _go(config, table, lane=True), _go(config, table, lane=False)
    assert on.outputs["t"].to_pylist() == off.outputs["t"].to_pylist()
    ran = on.quality_metrics.get(QUALITY_METRICS_KEY, {}).get("nodes", {}).values()
    assert not any(n["operator"] == OPERATOR for n in ran)


def test_t3a_8_the_chunked_route_still_declines_a_typed_column(tmp_path: Path) -> None:
    """Guard: T3a is safe to merge without T3b. The decline is coded and the output is the
    oracle's."""
    table = _table(_dates(8))
    ev: list[Any] = []
    out = pa.concat_tables(
        list(
            run_mask_chunked(
                _config(tmp_path, table),
                split(table, 4),
                table="t",
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                route_evidence_sink=ev,
            )
        )
    )
    # Since the mixed chunked route, the table is admitted and only `d` is sent to the oracle.
    route_d = next(n.route for n in ev[0].node_routes if n.column == "d")
    assert route_d == "oracle"
    assert [(r.code, r.column, r.table_wide) for r in ev[0].decline_records] == [
        (Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE, "d", False)
    ]
    assert out.schema.field("d").type == pa.date32()
