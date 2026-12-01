"""ROUTE-LABEL-TRUTH 1b-ii-a: every decline of the unified slice returns a coded record.

Each admission stage names the first check that failed (`RouteDeclineRecord`), the run stamps it
under `quality_metrics["unified_slice_decline"]`, and the chunked lane reads the same code from
the same node field. The block holds a registered code and schema identifiers only.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution import _unified_slice_admission as admission
from decoy_engine.execution._unified_slice import DECLINE_KEY, unified_slice_decline_block
from decoy_engine.execution.native._companion_status import native_companion_status
from decoy_engine.execution.native._dispatch import NodeRouteRecord, plan_native_route
from decoy_engine.execution.native._real_type_admission import real_type_decline
from decoy_engine.execution.native._route_decline_codes import (
    RouteDeclineCode as C,
)
from decoy_engine.execution.native._route_decline_codes import RouteDeclineRecord
from decoy_engine.execution.physical._plan import PhysicalTable
from decoy_engine.providers_v2 import get_default_registry
from tests.physical.test_unified_slice_admission import (
    _build,
    _cheap_ok,
    _compile,
    _FakeProfileNoRelationships,
    _profile_and_plan,
    _resident_contract,
)
from tests.physical.test_unified_slice_faker import Case

NEEDS_COMPANION = pytest.mark.skipif(
    not native_companion_status().ok,
    reason="compiled decoy-engine-native companion unavailable",
)
SENTINEL = "SENTINEL_CELL_VALUE_9f3a"
PASS_C = {"name": "c", "strategy": "passthrough"}
REDACT_C = {"name": "c", "strategy": "redact"}
HASH_C = {"name": "c", "strategy": "hash", "namespace": "ns_h"}
_FILE_SOURCE = {"sources": {"t": {"type": "file", "format": "parquet"}}}
BLOCK_KEYS = {"code", "table", "column", "table_wide", "strategy"}


def _dir(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    return path


def _strings(n: int = 6, *names: str) -> pa.Table:
    return pa.table({m: pa.array([f"{SENTINEL}_{i % 4}" for i in range(n)]) for m in names})


def _cheap(
    tmp_path: Path,
    columns: list[dict[str, Any]],
    source: pa.Table,
    *,
    mutate: Any = None,
    swap_source: pa.Table | None = None,
    **overrides: Any,
) -> tuple[C, str | None, bool]:
    """The record `cheap_admission` returns, checked to be value-free, as (code, column, wide)."""
    config, source = _build(tmp_path, columns, source)
    profile, _ = _profile_and_plan(config, source)
    if mutate is not None:
        mutate(config)
    given = swap_source if swap_source is not None else source
    if overrides.get("caller_sources") == "swap":
        overrides["caller_sources"] = {"t": given}
    record = _cheap_ok(config, profile, given, **overrides)
    assert isinstance(record, RouteDeclineRecord), (overrides, record)
    block = unified_slice_decline_block(record, config)
    assert set(block) == BLOCK_KEYS
    assert SENTINEL not in json.dumps(block)
    return record.code, record.column, record.table_wide


# ---------------------------------------------------------------------------
# E1: the cheap stage names its first failing check.
# ---------------------------------------------------------------------------


def _when(column: str, expression: str) -> Any:
    def apply(config: dict[str, Any]) -> None:
        for col in config["tables"][0]["columns"]:
            if col["name"] == column:
                col["when"] = expression

    return apply


def _set(key: str, value: Any) -> Any:
    def apply(config: dict[str, Any]) -> None:
        config[key] = value

    return apply


def _table_transforms(config: dict[str, Any]) -> None:
    config["tables"] = [dict(config["tables"][0], transforms=[{"op": "filter_rows"}])]


def _non_file_source(config: dict[str, Any]) -> None:
    config["sources"] = {t: {**v, "type": "s3"} for t, v in config["sources"].items()}


def _vault_column(config: dict[str, Any]) -> None:
    config["tables"][0]["columns"][0]["vault"] = True


def _drop_declared_column(config: dict[str, Any]) -> None:
    config["tables"][0]["columns"] = [PASS_C]


def _int_source() -> pa.Table:
    return pa.table({"c": pa.array([1, 2, 3], pa.int64())})


def _lying_int_source() -> pa.Table:
    meta = pa.Table.from_pandas(
        pd.DataFrame({"c": pd.array(["1", "2", "3"], dtype="string")}), preserve_index=False
    ).schema.metadata
    return _int_source().replace_schema_metadata(meta)


def _named_index_source() -> pa.Table:
    base = pa.table({"c": pa.array(["a", "b", "c"])})
    meta = {
        "index_columns": [{"kind": "range", "name": "myidx", "start": 0, "stop": 3, "step": 1}],
        "column_indexes": [],
        "columns": [
            {
                "name": "c",
                "field_name": "c",
                "pandas_type": "unicode",
                "numpy_type": "object",
                "metadata": None,
            }
        ],
        "attributes": {},
    }
    return base.cast(base.schema.with_metadata({b"pandas": json.dumps(meta).encode()}))


def _bad_utf8_source() -> pa.Table:
    offsets = pa.py_buffer(pa.array([0, 1, 2, 3], pa.int32()).buffers()[1])
    bad = pa.Array.from_buffers(pa.string(), 3, [None, offsets, pa.py_buffer(b"\xff\xfe\xfd")])
    return pa.table({"c": bad})


_ALIAS = "BACKTICK_QUOTED_STRING_a_b"
_ALIAS_COLS = [
    {"name": "c", "strategy": "redact"},
    {"name": "a b", "strategy": "passthrough"},
    {"name": _ALIAS, "strategy": "passthrough"},
]
_REDACT_S = [{"name": "c", "strategy": "redact"}, {"name": "s", "strategy": "passthrough"}]


def _alias_source() -> pa.Table:
    return pa.table(
        {
            "c": pa.array([SENTINEL, "b", "c"]),
            "a b": pa.array(["x", "y", "z"]),
            _ALIAS: pa.array(["p", "q", "r"]),
        }
    )


def _two_string_source() -> pa.Table:
    return pa.table({"c": pa.array([SENTINEL, "b", "c"]), "s": pa.array(["x", "y", "x"])})


_TWO_PASS = [PASS_C, {"name": "flag", "strategy": "passthrough"}]
_FLAG_SOURCE = pa.table({"c": pa.array(["a", "b"]), "flag": pa.array([1, 0], pa.int64())})

_E1: list[Any] = [
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), mutate=_set("quarantine", True)),
        (C.SLICE_QUARANTINE_PRESENT, None, True),
        id="quarantine",
    ),
    pytest.param(
        dict(
            columns=[PASS_C],
            source=_strings(3, "c"),
            mutate=_set("post_scan", {"integrity": True, "detectors": ["regex", "ner"]}),
        ),
        (C.POST_SCAN_MODELS_RESIDENT, None, True),
        id="post_scan_model",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), fidelity_report=True),
        (C.FIDELITY_REPORT_REQUESTED, None, True),
        id="fidelity_report",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), post_validation=True),
        (C.POST_VALIDATION_REQUESTED, None, True),
        id="post_validation",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), vault_writer=object()),
        (C.VAULT_WRITER_REQUESTED, None, True),
        id="vault_writer",
    ),
    pytest.param(
        dict(columns=[HASH_C], source=_strings(3, "c"), mutate=_vault_column),
        (C.SLICE_VAULT_COLUMN_PRESENT, "c", False),
        id="vault_column",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), mutate=_table_transforms),
        (C.SLICE_TABLE_TRANSFORMS_PRESENT, None, True),
        id="table_transforms",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), mutate=_non_file_source),
        (C.SLICE_SOURCE_NOT_ADMITTED_FILE, None, True),
        id="non_file_source",
    ),
    pytest.param(
        dict(
            columns=[PASS_C],
            source=_strings(3, "c"),
            caller_sources={"t": _strings(3, "c"), "extra": _strings(3, "c")},
        ),
        (C.SLICE_RESIDENT_SOURCES_MISMATCH, None, True),
        id="extra_resident_table",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c", "extra"), mutate=_drop_declared_column),
        (C.SLICE_CONFIG_NAMES_MISMATCH, None, True),
        id="undeclared_source_column",
    ),
    pytest.param(
        dict(columns=[PASS_C], source=_strings(3, "c"), caller_sources={"t": object()}),
        (C.SLICE_SOURCE_NOT_RESIDENT, None, True),
        id="lazy_source",
    ),
    pytest.param(
        dict(columns=_TWO_PASS, source=_FLAG_SOURCE, mutate=_when("c", "flag == 1")),
        (C.WHEN_PREDICATE_NOT_NATIVE, "c", False),
        id="when_strategy_not_admitted",
    ),
    pytest.param(
        dict(columns=_REDACT_S, source=_two_string_source(), mutate=_when("c", "s.notnull()")),
        (C.WHEN_OUTSIDE_SUBSET, "c", False),
        id="when_outside_subset",
    ),
    pytest.param(
        dict(columns=_ALIAS_COLS, source=_alias_source(), mutate=_when("c", "c == 'b'")),
        (C.SLICE_WHEN_NAME_COLLISION, None, True),
        id="when_name_collision",
    ),
    pytest.param(
        dict(columns=_REDACT_S, source=_two_string_source(), mutate=_when("c", "q == 'x'")),
        (C.SLICE_WHEN_REFERENCE_MISSING, "c", False),
        id="when_reference_missing",
    ),
    pytest.param(
        dict(
            columns=[PASS_C],
            source=_strings(3, "c"),
            swap_source=_bad_utf8_source(),
            caller_sources="swap",
        ),
        (C.SLICE_SOURCE_MALFORMED, None, True),
        id="malformed_arrow_table",
    ),
    pytest.param(
        dict(
            columns=[PASS_C],
            source=_strings(3, "c"),
            swap_source=_named_index_source(),
            caller_sources="swap",
        ),
        (C.SLICE_SOURCE_STORED_INDEX, None, True),
        id="stored_pandas_index",
    ),
    pytest.param(
        dict(
            columns=[PASS_C],
            source=_strings(3, "c"),
            swap_source=pa.table({"c": pa.nulls(3)}),
            caller_sources="swap",
        ),
        (C.SLICE_SOURCE_NULL_TYPED_FIELD, None, True),
        id="null_typed_field",
    ),
    pytest.param(
        dict(
            columns=[{"name": "c", "strategy": "redact"}],
            source=_int_source(),
            swap_source=_lying_int_source(),
            caller_sources="swap",
        ),
        (C.SLICE_FRAME_ROUND_TRIP_MISMATCH, None, True),
        id="round_trip_mismatch",
    ),
]


@pytest.mark.parametrize(("spec", "expected"), _E1)
def test_cheap_stage_codes(tmp_path: Path, spec: dict[str, Any], expected: Any) -> None:
    assert _cheap(tmp_path, **spec) == expected


def test_duplicate_resident_field_gets_its_code() -> None:
    source = pa.table([pa.array(["a", "b"]), pa.array(["x", "y"])], names=["c", "c"])
    config = {**_FILE_SOURCE, "tables": [{"name": "t", "columns": [PASS_C]}]}
    record = _cheap_ok(config, _FakeProfileNoRelationships(), source)
    assert isinstance(record, RouteDeclineRecord)
    assert record.code is C.SLICE_DUPLICATE_RESIDENT_FIELD


def test_order_control_the_first_failing_check_wins() -> None:
    """A vault column and a repeated resident field: the repeated field is checked first today."""
    config = {**_FILE_SOURCE, "tables": [{"name": "t", "columns": [{**PASS_C, "vault": True}]}]}
    source = pa.table([pa.array(["a"]), pa.array(["b"])], names=["c", "c"])
    record = _cheap_ok(config, _FakeProfileNoRelationships(), source)
    assert isinstance(record, RouteDeclineRecord)
    assert record.code is C.SLICE_DUPLICATE_RESIDENT_FIELD


def test_relationships_get_the_fk_code(tmp_path: Path) -> None:
    class _WithRelationship:
        relationships = (object(),)

    config, source = _build(tmp_path, [PASS_C], _strings(3, "c"))
    record = _cheap_ok(config, _WithRelationship(), source)
    assert isinstance(record, RouteDeclineRecord)
    assert record.code is C.FK_RELATIONSHIP


def _boom(*a: Any, **k: Any) -> Any:
    raise ValueError("bad metadata")


def _reordered(*a: Any, **k: Any) -> Any:
    frame = _REAL_CONVERT(*a, **k)
    return frame[list(reversed(frame.columns))]


def _shifted(*a: Any, **k: Any) -> Any:
    frame = _REAL_CONVERT(*a, **k)
    return frame.set_axis(pd.RangeIndex(10, 10 + len(frame)))


_REAL_CONVERT = admission.to_pandas_fk_safe


@pytest.mark.parametrize(
    ("patched", "code"),
    [
        (_boom, C.SLICE_FRAME_CONVERSION_FAILED),
        (_reordered, C.SLICE_FRAME_COLUMNS_MISMATCH),
        (_shifted, C.SLICE_FRAME_INDEX_MISMATCH),
    ],
    ids=["conversion_failed", "columns_mismatch", "index_mismatch"],
)
def test_frame_conversion_failures_get_their_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, patched: Any, code: C
) -> None:
    columns = [{"name": "c", "strategy": "redact"}, {"name": "d", "strategy": "redact"}]
    monkeypatch.setattr(admission, "to_pandas_fk_safe", patched)
    assert _cheap(tmp_path, columns, _strings(4, "c", "d"))[0] is code


def _unconvertible(*a: Any, **k: Any) -> Any:
    frame = _REAL_CONVERT(*a, **k)
    return pd.DataFrame({name: [object()] * len(frame) for name in frame.columns})


def test_round_trip_failure_gets_its_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    columns = [{"name": "c", "strategy": "redact"}, {"name": "d", "strategy": "redact"}]
    monkeypatch.setattr(admission, "to_pandas_fk_safe", _unconvertible)
    assert _cheap(tmp_path, columns, _strings(4, "c", "d"))[0] is C.SLICE_FRAME_ROUND_TRIP_FAILED


def test_controls_a_when_reading_a_masked_column_is_admitted(tmp_path: Path) -> None:
    config, source = _build(tmp_path, _REDACT_S, _two_string_source())
    profile, _ = _profile_and_plan(config, source)
    _when("c", "s == 'x'")(config)
    assert isinstance(_cheap_ok(config, profile, source), admission.CheapCandidate)
    assert all(code.name != "WHEN_READS_MASKED_COLUMN" for code in C)


# ---------------------------------------------------------------------------
# E2 (slice and chunked halves): node codes. E3: the first column.
# ---------------------------------------------------------------------------


def _faker(provider: str, **extra: Any) -> dict[str, Any]:
    return {"name": "x", "strategy": "faker", "provider": provider, **extra}


_DET_FAKER = {"deterministic": True, "namespace": "ns_f", "pool_size": 30}
_FPE_NPI = {
    "name": "x",
    "strategy": "fpe",
    "namespace": "ns_fpe",
    "provider_config": {"charset": "alphanum", "checksum": "npi"},
}
_N = 2000


def _npi(i: int) -> str:
    """A 10-digit NPI: nine digits plus the Luhn check digit over the 80840 prefix."""
    body = f"{100000000 + i}"
    total = 24  # the prefix's contribution to the Luhn sum
    for pos, ch in enumerate(reversed(body)):
        d = int(ch)
        if pos % 2 == 0:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return body + str((10 - total % 10) % 10)


def _digits() -> pa.Table:
    return pa.table(
        {
            "c": pa.array([f"{SENTINEL}_{i % 9}" for i in range(_N)]),
            "x": pa.array([_npi(i) for i in range(_N)]),
        }
    )


def _plain() -> pa.Table:
    return pa.table(
        {
            "c": pa.array([f"{SENTINEL}_{i % 9}" for i in range(_N)]),
            "x": pa.array([f"v{SENTINEL}_{i % 17}" for i in range(_N)]),
        }
    )


_E2: list[Any] = [
    pytest.param(
        _faker("person_dob", **_DET_FAKER), _plain, C.FAKER_PROVIDER_NOT_NATIVE, id="faker"
    ),
    pytest.param(
        {"name": "x", "strategy": "shuffle"}, _plain, C.KERNEL_LESS_WHOLE_COLUMN, id="shuffle"
    ),
    pytest.param(
        {"name": "x", "strategy": "formula", "provider_config": {"formula": "value"}},
        _plain,
        C.KERNEL_LESS_EXPRESSION,
        id="formula",
    ),
    pytest.param(_FPE_NPI, _digits, C.FPE_CHECKSUM_NOT_NATIVE, id="fpe_checksum"),
]


_NOT_CHUNKABLE = frozenset({"shuffle", "formula"})


@pytest.mark.parametrize(("column", "make", "code"), _E2)
def test_node_codes_reach_the_slice_block_and_the_chunked_records(
    tmp_path: Path, column: dict[str, Any], make: Any, code: C
) -> None:
    on = Case(_dir(tmp_path, "slice"), make(), [REDACT_C, column]).run(lane=True)
    assert SENTINEL not in json.dumps(on.quality_metrics, default=str)
    assert on.quality_metrics[DECLINE_KEY] == {
        "code": code.value,
        "table": "t",
        "column": "x",
        "table_wide": False,
        "strategy": column["strategy"],
    }
    if column["strategy"] in _NOT_CHUNKABLE:
        return  # shuffle and formula never reach the chunked lane, so it has no record for them
    chunked = Case(_dir(tmp_path, "chunked"), make(), [REDACT_C, column]).run(
        lane=True, auto_chunk_threshold_rows=10
    )
    assert "chunked_route" in chunked.quality_metrics, sorted(chunked.quality_metrics)
    records = chunked.quality_metrics["chunked_route"]["decline_records"]
    assert [r["code"] for r in records if r["column"] == "x"] == [code.value]


def test_first_column_in_work_order_is_named(tmp_path: Path) -> None:
    source = pa.table(
        {
            "a": pa.array([f"{SENTINEL}{i}" for i in range(40)]),
            "b": pa.array([f"{SENTINEL}{i}" for i in range(40)]),
        }
    )
    late = {"name": "b", "strategy": "shuffle"}
    early = {"name": "a", "strategy": "formula", "provider_config": {"formula": "value"}}
    blocks = [
        Case(_dir(tmp_path, str(n)), source, columns).run(lane=True).quality_metrics[DECLINE_KEY]
        for n, columns in enumerate(([late, early], [early, late]))
    ]
    assert blocks[0] == blocks[1]
    assert (blocks[0]["column"], blocks[0]["code"]) == ("a", C.KERNEL_LESS_EXPRESSION.value)


def _admit_after(
    tmp_path: Path, columns: list[dict[str, Any]], source: pa.Table, edit: Any = None
) -> Any:
    config, source = _build(tmp_path, columns, source)
    profile, plan = _profile_and_plan(config, source)
    physical_plan, registry = _compile(config, profile, plan, source)
    if edit is not None:
        physical_plan = edit(physical_plan)
    return _resident_contract(physical_plan, plan, source, registry=registry)


def test_resident_type_outside_the_domain(tmp_path: Path) -> None:
    floats = pa.table({"c": pa.array([1.5, 2.5, 3.5], pa.float64())})
    got = _admit_after(tmp_path, [PASS_C], floats)
    assert got == RouteDeclineRecord(C.SLICE_RESIDENT_TYPE_NOT_ADMITTED, "t", "c", False)


@NEEDS_COMPANION
def test_float_hash_input_is_a_hash_config_rejection(tmp_path: Path) -> None:
    floats = pa.table({"c": pa.array([1.5, 2.5, 3.5], pa.float64())})
    got = _admit_after(tmp_path, [HASH_C], floats)
    assert got == RouteDeclineRecord(C.HASH_CONFIG_REJECTED, "t", "c", False)


@NEEDS_COMPANION
def test_namespace_that_does_not_encode_is_named(tmp_path: Path) -> None:
    def break_namespace(plan: Any) -> Any:
        (table,) = plan.tables
        (node,) = table.nodes
        key = dataclasses.replace(node.execution.key_binding, namespace="\ud800bad")
        node = dataclasses.replace(
            node, execution=dataclasses.replace(node.execution, key_binding=key)
        )
        return dataclasses.replace(plan, tables=(dataclasses.replace(table, nodes=(node,)),))

    got = _admit_after(tmp_path, [HASH_C], _strings(3, "c"), edit=break_namespace)
    assert got == RouteDeclineRecord(C.SLICE_NAMESPACE_NOT_UTF8, "t", "c", False)


def test_admission_reads_the_stored_code_and_never_recomputes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.native import _requirements

    config, source = _build(tmp_path, [{"name": "c", "strategy": "shuffle"}], _strings(4, "c"))
    profile, plan = _profile_and_plan(config, source)
    physical_plan, registry = _compile(config, profile, plan, source)
    calls: list[str] = []
    real = _requirements.native_kernel_rejection

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append("kernel")
        return real(*args, **kwargs)

    monkeypatch.setattr(_requirements, "native_kernel_rejection", spy)
    got = _resident_contract(physical_plan, plan, source, registry=registry)
    assert got == RouteDeclineRecord(C.KERNEL_LESS_WHOLE_COLUMN, "t", "c", False)
    assert calls == []
    (node,) = physical_plan.tables[0].nodes
    assert node.decline_code == C.KERNEL_LESS_WHOLE_COLUMN.value


@NEEDS_COMPANION
def test_an_admitted_table_carries_no_node_code(tmp_path: Path) -> None:
    config, source = _build(tmp_path, [HASH_C], _strings(4, "c"))
    profile, plan = _profile_and_plan(config, source)
    physical_plan, registry = _compile(config, profile, plan, source)
    assert all(n.decline_code is None for n in physical_plan.tables[0].nodes)
    got = _resident_contract(physical_plan, plan, source, registry=registry)
    assert isinstance(got, PhysicalTable)


# ---------------------------------------------------------------------------
# E6: run-time records the 13-stage boundary test does not cover.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
def test_a_swapped_resident_table_records_its_own_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = Case(tmp_path, _strings(30, "c"), [HASH_C])
    real = admission.cheap_admission

    def swapped(**kwargs: Any) -> Any:
        found = real(**kwargs)
        assert isinstance(found, admission.CheapCandidate)
        return dataclasses.replace(found, source=found.source.select(found.source.column_names))

    monkeypatch.setattr(admission, "cheap_admission", swapped)
    on = case.run(lane=True)
    assert on.quality_metrics[DECLINE_KEY] == {
        "code": "slice_source_identity_changed",
        "table": "t",
        "column": None,
        "table_wide": True,
        "strategy": None,
    }


@NEEDS_COMPANION
def test_admitted_runs_record_no_decline(tmp_path: Path) -> None:
    on = Case(_dir(tmp_path, "on"), _strings(30, "c"), [HASH_C]).run(lane=True)
    off = Case(_dir(tmp_path, "off"), _strings(30, "c"), [HASH_C]).run(lane=False)
    assert DECLINE_KEY not in on.quality_metrics
    assert DECLINE_KEY not in off.quality_metrics


def test_lane_off_never_records_a_decline(tmp_path: Path) -> None:
    shuffle = [{"name": "c", "strategy": "shuffle"}]
    off = Case(_dir(tmp_path, "off"), _strings(30, "c"), shuffle).run(lane=False)
    on = Case(_dir(tmp_path, "on"), _strings(30, "c"), shuffle).run(lane=True)
    assert DECLINE_KEY not in off.quality_metrics
    assert on.quality_metrics[DECLINE_KEY]["code"] == C.KERNEL_LESS_WHOLE_COLUMN.value


# ---------------------------------------------------------------------------
# E14 (cross-lane): one cause, one code, in every lane.
# ---------------------------------------------------------------------------


def _float_hash() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    table = pa.table({"c": pa.array([1.5, 2.5, 3.5, 4.5], pa.float64())})
    return [HASH_C], table, C.HASH_CONFIG_REJECTED, "hash"


def _group_key_float_sibling() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    columns = [
        {"name": "k", "strategy": "passthrough"},
        {
            "name": "c",
            "strategy": "group_key",
            "namespace": "ns_g",
            "provider_config": {"group_by": "k", "length": 8},
        },
    ]
    table = pa.table(
        {"k": pa.array([1.5, 2.5, 1.5, 2.5], pa.float64()), "c": pa.array(["a", "b", "c", "d"])}
    )
    return columns, table, C.GROUP_KEY_SIBLING_TYPE_NOT_NATIVE, "group_key"


def _int_date_shift() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    column = {
        "name": "c",
        "strategy": "date_shift",
        "namespace": "ns_d",
        "provider_config": {"date_format": "%Y-%m-%d"},
    }
    table = pa.table({"c": pa.array([1, 2, 3, 4], pa.int64())})
    return [column], table, C.SOURCE_TYPE_NOT_STRING, "date_shift"


def _float_faker() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    column = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_first_name",
        "deterministic": True,
        "namespace": "ns_f",
        "pool_size": 30,
    }
    table = pa.table({"c": pa.array([1.5, 2.5, 3.5, 4.5], pa.float64())})
    return [column], table, C.FAKER_SOURCE_NOT_STRING, "faker"


def _group_key(group_by: str, sibling_strategy: str) -> list[dict[str, Any]]:
    return [
        {"name": "k", "strategy": sibling_strategy},
        {
            "name": "c",
            "strategy": "group_key",
            "namespace": "ns_g",
            "provider_config": {"group_by": group_by, "length": 8},
        },
    ]


def _group_key_masked_sibling() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    table = pa.table({"k": pa.array(["a", "b", "a", "b"]), "c": pa.array(["a", "b", "c", "d"])})
    return _group_key("k", "redact"), table, C.GROUP_KEY_MASKED_SIBLING, "group_key"


def _group_key_self_anchor() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    table = pa.table({"k": pa.array(["a", "b", "a", "b"]), "c": pa.array(["a", "b", "c", "d"])})
    return _group_key("c", "passthrough"), table, C.GROUP_KEY_SELF_ANCHOR, "group_key"


def _int_categorical() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    column = {
        "name": "c",
        "strategy": "categorical",
        "namespace": "ns_c",
        "deterministic": True,
        "provider_config": {"categories": ["x", "y"]},
    }
    table = pa.table({"c": pa.array([1, 2, 3, 4], pa.int64())})
    return [column], table, C.SOURCE_TYPE_NOT_STRING, "categorical"


def _int_pool_faker() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    column = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_dob",
        "deterministic": True,
        "namespace": "ns_f",
        "pool_size": 30,
    }
    table = pa.table({"c": pa.array([1, 2, 3, 4], pa.int64())})
    return [column], table, C.FAKER_SOURCE_NOT_STRING, "faker"


def _timestamp_positional_faker() -> tuple[list[dict[str, Any]], pa.Table, C, str]:
    column = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_first_name",
        "deterministic": False,
        "pool_size": 30,
    }
    table = pa.table({"c": pa.array([1, 2, 3, 4], pa.timestamp("us"))})
    return [column], table, C.FAKER_SOURCE_NOT_STRING, "faker"


# The real-type check does not own these causes: the sibling-order gate and the faker source type
# are decided elsewhere (the chunked dispatcher and the slice binding), so it must stay silent.
_REAL_TYPE_DOES_NOT_OWN_THE_CAUSE = (
    _float_faker,
    _timestamp_positional_faker,
    _group_key_masked_sibling,
    _group_key_self_anchor,
)

# Both lanes refuse the int source first, but the real-type check has no source-type step and
# reaches its own provider refusal: person_dob is outside the native string pool.
_REAL_TYPE_REPORTS_ITS_OWN_CAUSE = {_int_pool_faker: C.FAKER_PROVIDER_NOT_NATIVE}


@NEEDS_COMPANION
@pytest.mark.parametrize(
    "make",
    [
        _float_hash,
        _group_key_float_sibling,
        _int_date_shift,
        _float_faker,
        _int_pool_faker,
        _timestamp_positional_faker,
        _group_key_masked_sibling,
        _group_key_self_anchor,
        _int_categorical,
    ],
)
def test_same_decline_code_across_lanes(tmp_path: Path, make: Any) -> None:
    columns, table, expected, strategy = make()
    config, table = _build(tmp_path, columns, table)
    profile, plan = _profile_and_plan(config, table)
    physical_plan, registry = _compile(config, profile, plan, table)
    sliced = _resident_contract(physical_plan, plan, table, registry=registry)
    assert isinstance(sliced, RouteDeclineRecord)
    target = sliced.column
    assert target is not None

    chunked = plan_native_route(
        config,
        profile,
        table="t",
        engine_version="e14",
        first_schema=table.schema,
        registry=get_default_registry(),
        siblings={},
    ).evidence
    chunked_codes = {r.code for r in chunked.decline_records if r.column == target}

    assert chunked_codes == {expected}
    nodes = (NodeRouteRecord(column=target, strategy=strategy, route="native_kernel"),)
    real = real_type_decline(config, nodes, table.schema, table="t", profile=profile)
    if make in _REAL_TYPE_DOES_NOT_OWN_THE_CAUSE:
        assert real is None
        assert sliced.code is expected
        return
    if make in _REAL_TYPE_REPORTS_ITS_OWN_CAUSE:
        assert real is not None
        assert real.record.code is _REAL_TYPE_REPORTS_ITS_OWN_CAUSE[make]
        assert sliced.code is expected
        return
    assert real is not None
    assert {sliced.code, real.record.code} == {expected}
