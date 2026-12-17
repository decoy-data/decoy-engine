"""DATE-SHIFT-TYPED T3b: a `date32` date_shift column runs natively on the chunked route.

Every cell compares the run as configured with the forced whole-table oracle run over the same
chunks (`typed_pair`): same values, same chunk types. The cells at the end hold what must not
change (`date64`, `when:` and zoned columns stay on the oracle; a year-10000 cell is refused).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES, ColumnShape
from decoy_engine.execution import _chunked_profile
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.native import _chunked_entry
from decoy_engine.execution.native._chunked_evidence import RUST_COMPANION, plan_column_backends
from decoy_engine.execution.native._chunked_group_key_gate import sibling_resident_sources
from decoy_engine.execution.native._operator_config_rejections import date_shift_config_rejection
from decoy_engine.execution.native._operator_params import DateShiftParams
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode as Decline
from decoy_engine.io import SourceDateUnrepresentableError
from decoy_engine.providers_v2 import get_default_registry
from tests.native._b8_support import identical
from tests.native._chunked_date_shift_support import (
    FORCE,
    NAMESPACE,
    assert_same_as_oracle,
    ds_col,
    passthrough,
    run_one,
    typed_columns,
    typed_config,
    typed_pair,
)
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    FORCE_ORACLE_VALUE,
    NEEDS_COMPANION,
    TABLE,
    force_oracle,
    split,
)

ROWS = 120_000
YEAR_10000_DAY = 2_932_897
PC = {"min_days": -30, "max_days": 30}


def _dates(n: int) -> list[dt.date | None]:
    base = dt.date(2000, 1, 1)
    return [None if i % 7 == 3 else base + dt.timedelta(days=i * 3 % 9000) for i in range(n)]


def _table(values: list[Any]) -> pa.Table:
    return pa.table(
        {
            "d": pa.array(values, pa.date32()),
            "p": pa.array(range(len(values)), pa.int64()),
        }
    )


def _route(run: Any, column: str) -> str:
    return str(next(n.route for n in run.ev[0].node_routes if n.column == column))


def _same_chunks(native: Any, forced: Any) -> None:
    assert len(native.out) == len(forced.out)
    for got, want in zip(native.out, forced.out, strict=True):
        assert identical(got, want.drop_columns([FORCE]))


@NEEDS_COMPANION
def test_t3b_1_a_date32_column_runs_natively_and_equals_the_oracle(tmp_path: Path) -> None:
    """Kills: the entry not passing `date_shapes` (the column stays a Python column)."""
    table = _table(_dates(ROWS))
    native, forced = typed_pair(tmp_path, split(table, 50_001))
    assert_same_as_oracle(native, forced)
    assert native.ev[0].native_admitted is True
    assert _route(native, "d") == "native_kernel"
    assert all(chunk.schema.field("d").type == pa.date32() for chunk in native.out)
    assert native.out[0].column("d").to_pylist() != table.slice(0, 50_001).column("d").to_pylist()
    first = table.slice(0, 50_001)
    planned = plan_column_backends(
        typed_config(tmp_path / "plan", first),
        _chunked_profile.first_chunk_profile(first, table=TABLE, engine_version=ENGINE_VERSION),
        table=TABLE,
        engine_version=ENGINE_VERSION,
        registry=get_default_registry(),
        first_schema=first.schema,
        siblings=NO_SOURCES,
    )
    backend = {p.column: p.planned_backend for p in planned}["d"]
    assert backend == RUST_COMPANION
    evidence = native.sink[0].quality_metrics["chunked_route"]["columns"]
    assert {c["column"]: c.get("executed_backend") for c in evidence}["d"] == backend


@NEEDS_COMPANION
def test_t3b_2_the_entry_resolves_a_date_domain_and_the_gate_reads_the_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kills: forwarding a shape for every listed column; the gate treating any shape as typed."""
    seen: dict[str, Any] = {}
    real = _chunked_entry.resolve_params_by_column

    def spy(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        seen.update(out)
        return out

    monkeypatch.setattr(_chunked_entry, "resolve_params_by_column", spy)
    native, _ = typed_pair(tmp_path, split(_table(_dates(40)), 15))
    assert _route(native, "d") == "native_kernel"
    params = seen["d"]
    assert isinstance(params, DateShiftParams) and params.domain.shape is ColumnShape.DATE
    resident = {TABLE: pa.schema([("d", pa.date32())]).empty_table()}
    zoned = date_shift_config_rejection(
        "d",
        TABLE,
        None,
        namespace=NAMESPACE,
        provider_config=PC,
        resident_sources=resident,
        shape=ColumnShape.TIMESTAMP_TZ,
    )
    assert zoned is not None and zoned.code is Decline.DATE_SHIFT_REQUIRES_DATE_FORMAT


@NEEDS_COMPANION
def test_t3b_2_a_zoned_sibling_stays_on_the_oracle(tmp_path: Path) -> None:
    """Guard: a zoned timestamp date_shift column declines as before; `d` still runs native."""
    zoned = pa.array(
        [dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(days=i) for i in range(20)],
        pa.timestamp("us", tz="UTC"),
    )
    table = pa.table({"d": pa.array(_dates(20), pa.date32()), "z": zoned})
    columns = [
        typed_columns()[0],
        {"name": "z", "strategy": "date_shift", "namespace": NAMESPACE, "provider_config": PC},
    ]
    native, forced = typed_pair(tmp_path, split(table, 8), columns)
    assert _route(native, "d") == "native_kernel" and _route(native, "z") == "oracle"
    assert_same_as_oracle(native, forced)


@NEEDS_COMPANION
def test_t3b_3_degenerate_chunks_type_as_the_oracle_leg_does(tmp_path: Path) -> None:
    """Kills: an empty typed chunk leaving as `date32` where the oracle leg gives `double`."""
    full = _table(_dates(30))
    chunks = [_table([None] * 5), full.slice(0, 20), _table([]), full.slice(20, 10)]
    native, forced = typed_pair(tmp_path, chunks)
    assert_same_as_oracle(native, forced)
    assert _route(native, "d") == "native_kernel"
    assert [c.schema.field("d").type for c in native.out] == [
        pa.date32(),
        pa.date32(),
        pa.float64(),
        pa.date32(),
    ]


@NEEDS_COMPANION
def test_t3b_3_a_later_arrow_null_chunk_keeps_the_null_type(tmp_path: Path) -> None:
    """Kills: `_guard` casting the raw `null` column to `date32` so the native leg emits date32
    where the oracle leg, which masks the raw chunk, emits `null`; removing the keep-null step;
    replacing every typed column, not only a raw `null` one; dropping the nonempty guard."""
    first = _table([dt.date(2020, 1, 1), dt.date(2020, 1, 2)])
    later = pa.table({"d": pa.nulls(2), "p": pa.array([7, 8], pa.int64())})
    empty = pa.table({"d": pa.nulls(0), "p": pa.array([], pa.int64())})
    native, forced = typed_pair(tmp_path, [first, later, empty])
    assert_same_as_oracle(native, forced)
    assert native.ev[0].native_admitted is True and _route(native, "d") == "native_kernel"
    assert native.out[0].schema.field("d").type == pa.date32()
    assert native.out[1].schema.field("d").type == pa.null()
    assert native.out[1].column("d").to_pylist() == [None, None]
    assert forced.out[1].schema.field("d").type == pa.null()
    assert native.out[2].schema.field("d").type == pa.float64()
    assert forced.out[2].schema.field("d").type == pa.float64()


@NEEDS_COMPANION
def test_t3b_4_the_chunk_split_does_not_change_the_output(tmp_path: Path) -> None:
    """Kills: keying on the day number."""
    table = _table(_dates(30_000))
    outputs = []
    for size in (7_001, 10_000, 30_000):
        run = run_one(typed_config(tmp_path / str(size), table.slice(0, size)), split(table, size))
        assert _route(run, "d") == "native_kernel"
        outputs.append(pa.concat_tables(run.out).combine_chunks())
    assert identical(outputs[0], outputs[1]) and identical(outputs[1], outputs[2])


@NEEDS_COMPANION
def test_t3b_5_a_text_column_and_a_typed_column_shift_by_the_same_offsets(tmp_path: Path) -> None:
    """Kills: another key format for one of the two forms."""
    values = [v for v in _dates(200) if v is not None]
    table = pa.table(
        {
            "d": pa.array(values, pa.date32()),
            "s": pa.array([v.isoformat() for v in values], pa.string()),
        }
    )
    columns = [typed_columns()[0], ds_col("s", date_format="%Y-%m-%d")]
    run = run_one(typed_config(tmp_path, table, columns), split(table, 70))
    assert {_route(run, "d"), _route(run, "s")} == {"native_kernel"}
    out = pa.concat_tables(run.out)
    as_dates = [dt.date.fromisoformat(s) for s in out.column("s").to_pylist()]
    assert as_dates == out.column("d").to_pylist()


@NEEDS_COMPANION
def test_t3b_6_a_date64_column_goes_to_the_oracle_and_does_not_drag_d(tmp_path: Path) -> None:
    """Kills: a `date64` column reaching the typed kernel; `f` sending `d` to the oracle."""
    values = _dates(40)
    table = pa.table(
        {
            "d": pa.array(values, pa.date32()),
            "f": pa.array(values, pa.date64()),
            "p": pa.array(range(40), pa.int64()),
        }
    )
    columns = [
        {
            "name": n,
            "strategy": "date_shift",
            "namespace": f"{NAMESPACE}_{n}",
            "provider_config": PC,
        }
        for n in ("d", "f")
    ] + [passthrough("p")]
    native, forced = typed_pair(tmp_path, split(table, 15), columns)
    assert native.ev[0].native_admitted is True
    assert (_route(native, "d"), _route(native, "f")) == ("native_kernel", "oracle")
    assert [(r.code, r.column, r.table_wide) for r in native.ev[0].decline_records] == [
        (Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE, "f", False)
    ]
    _same_chunks(native, forced)


def test_t3b_6_the_compile_gate_declines_a_date64_resident(tmp_path: Path) -> None:
    """Fact 2 on the compile path: the resident type comes from the first chunk's schema."""
    config = typed_config(tmp_path, _table(_dates(4)))
    resident = sibling_resident_sources(config, TABLE, pa.schema([("d", pa.date64())]))
    assert resident is not None and resident[TABLE].schema.field("d").type == pa.date64()
    rejection = date_shift_config_rejection(
        "d",
        TABLE,
        None,
        namespace=NAMESPACE,
        provider_config=PC,
        resident_sources=resident,
        shape=ColumnShape.DATE,
    )
    assert rejection is not None
    assert rejection.code is Decline.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE
    assert rejection.reason.startswith("date_shift_typed_type_not_native")


@NEEDS_COMPANION
def test_t3b_6_a_typed_when_predicate_stays_on_the_oracle(tmp_path: Path) -> None:
    columns = typed_columns()
    columns[0] = {**columns[0], "when": "p > 3"}
    native, forced = typed_pair(tmp_path, split(_table(_dates(30)), 12), columns)
    assert _route(native, "d") == "oracle"
    _same_chunks(native, forced)


@NEEDS_COMPANION
@pytest.mark.parametrize("where", [0, 60_000, ROWS - 1])
def test_t3b_6_a_year_10000_cell_is_refused_with_no_value_in_the_message(
    tmp_path: Path, where: int
) -> None:
    days = pa.array(
        [YEAR_10000_DAY if i == where else 19_000 for i in range(ROWS)], pa.int32()
    ).cast(pa.date32())
    table = pa.table({"d": days, "p": pa.array(range(ROWS), pa.int64())})
    with pytest.raises((SourceDateUnrepresentableError, ExecutionError)) as caught:
        run_one(typed_config(tmp_path, table.slice(0, 10)), split(table, 50_001))
    text = str(caught.value)
    assert "10000" not in text and str(YEAR_10000_DAY) not in text


@NEEDS_COMPANION
def test_t3b_8_a_typed_column_runs_natively_beside_a_python_column(tmp_path: Path) -> None:
    """Kills: the typed column leaving `col_seed_by_name` with the Python columns."""
    # `v` is a column with no native operator (a numeric-category categorical), so it stays Python.
    table = pa.table(
        {
            "d": pa.array(_dates(ROWS), pa.date32()),
            "v": pa.array([FORCE_ORACLE_VALUE] * ROWS, pa.string()),
        }
    )
    columns = [typed_columns()[0], force_oracle("v")]
    native, forced = typed_pair(tmp_path, split(table, 50_001), columns)
    assert native.ev[0].native_admitted is True
    assert (_route(native, "d"), _route(native, "v")) == ("native_kernel", "oracle")
    _same_chunks(native, forced)
