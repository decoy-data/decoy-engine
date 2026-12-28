"""NO-OWN-VALUE S2-bind-native: the native chunked route never delivers a row its own value.

These tests drive the compiled companion (`NEEDS_COMPANION`): AT-N7, AT-N12, AT-N15, AT-N18, AT-D2c
and the unified-route invariant. They live here, not under `tests/acceptance/no_own_value/`,
because CI runs this directory in the companion-present job and no job runs the acceptance
folder with the companion. The companion-free tests of the same ATs stay in that folder and
supply the helpers imported below.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons, run_pipeline
from decoy_engine.errors import DecoyError
from decoy_engine.execution._chunked_input import fixed_schema_chunks_from_resident
from decoy_engine.execution._unified_slice import UnifiedSliceInvariantError
from decoy_engine.execution.native.draw import _faker_array
from decoy_engine.generation.pool._own_value import SlotSet
from tests.acceptance.no_own_value._cases import COLUMN, native_pool_output, own_cells
from tests.acceptance.no_own_value._delivery import (
    assert_delivered_clean,
    text_spelling,
    zip_spelling,
)
from tests.acceptance.no_own_value.test_leak_guard import (
    GS,
    WHOLE,
    _choice_cells,
    _choice_column,
    _job,
    _ordered_zip_pool,
    _zip_column,
    _zip_int_cells,
)
from tests.acceptance.no_own_value.test_refusals import _all_null_table
from tests.acceptance.no_own_value.test_refusals import _choice_column as _refusal_choice_column
from tests.native._b8_support import run_one, run_producer
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    key_provider,
    make_config,
    split,
)
from tests.physical.test_unified_slice_faker import NEEDS_COMPANION as NEEDS_USABLE_COMPANION
from tests.physical.test_unified_slice_faker import Case, faker_column, string_source

CHOICE = "random_choice"


# -- AT-N7, AT-N12, AT-D2c, idle chunks: the native chunked pipeline ----------------------

COLUMNS = 8
ELEMENTS = ["a", "b", "c", "d"]


def _column(i: int, provider: str, config: dict[str, Any] | None) -> dict[str, Any]:
    col: dict[str, Any] = {
        "name": f"f{i}",
        "strategy": "faker",
        "provider": provider,
        "deterministic": True,
        "namespace": f"ns{i}",
    }
    if config:
        col["provider_config"] = config
    return col


def _columns(provider: str, config: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [_column(i, provider, config) for i in range(COLUMNS)]


def _whole(columns: list[dict[str, Any]], table: pa.Table, tmp_path: Path) -> pa.Table:
    cfg = make_config(columns)
    src, dst = str(tmp_path / "in.parquet"), str(tmp_path / "out.parquet")
    pq.write_table(table, src)
    cfg["sources"][TABLE] = {"type": "file", "format": "parquet", "path": src}
    cfg["targets"][TABLE] = {"type": "file", "format": "parquet", "path": dst}
    run = run_pipeline(
        cfg,
        {TABLE: table},
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        auto_chunk=False,
    )
    out = run.outputs[TABLE]
    assert isinstance(out, pa.Table)
    return out


def _assert_no_own_value(source: pa.Table, out: pa.Table) -> None:
    for i in range(COLUMNS):
        name = f"f{i}"
        src = pd.Series(source.column(name).to_pylist(), dtype=object)
        assert own_cells(src, pd.Series(out.column(name).to_pylist(), dtype=object)) == 0


def _native_run(columns: list[dict[str, Any]], table: pa.Table, size: int) -> pa.Table:
    return native_pool_output(run_one(make_config(columns), split(table, size)))


@NEEDS_COMPANION
def test_n7_the_native_chunked_choice_matches_the_whole_frame_and_keeps_no_value(
    tmp_path: Path,
) -> None:
    columns = _columns(CHOICE, {"elements": ELEMENTS})
    values = [None if i % 9 == 4 else ELEMENTS[i % 4] for i in range(40)]
    table = pa.table({f"f{i}": pa.array(values, pa.string()) for i in range(COLUMNS)})
    out = _native_run(columns, table, 7)
    _assert_no_own_value(table, out)
    assert out.equals(_whole(columns, table, tmp_path))


@NEEDS_COMPANION
def test_n7_the_native_chunked_stock_pool_matches_the_whole_frame_and_keeps_no_value(
    tmp_path: Path,
) -> None:
    columns = _columns("person_first_name", None)
    for col in columns:
        col["pool_size"] = 6
    seed = pa.table(
        {f"f{i}": pa.array([f"src_{j}" for j in range(80)], pa.string()) for i in range(COLUMNS)}
    )
    drawn = _whole(columns, seed, tmp_path)
    # Every source cell is a value of its own column's pool, so the draw can land on itself.
    cells = {f"f{i}": sorted(set(drawn.column(f"f{i}").to_pylist())) for i in range(COLUMNS)}
    rows = max(len(v) for v in cells.values()) * 3
    table = pa.table(
        {
            name: pa.array(
                [None if j % 11 == 5 else v[j % len(v)] for j in range(rows)], pa.string()
            )
            for name, v in cells.items()
        }
    )
    out = _native_run(columns, table, 5)
    _assert_no_own_value(table, out)
    assert out.equals(_whole(columns, table, tmp_path))


@NEEDS_COMPANION
def test_n12_the_native_chunked_forced_swap_is_refused_without_a_value() -> None:
    columns = [_column(0, CHOICE, {"elements": ["Y", "N"]})]
    table = pa.table({"f0": pa.array(["Y", "N", "Y", "N", "Y", "N"], pa.string())})
    with pytest.raises(DecoyError) as caught:
        run_one(make_config(columns), split(table, 3))
    text = f"{caught.value} {getattr(caught.value, 'code', '')}"
    assert reasons.runtime.OWN_VALUE_FORCED_SWAP in text
    assert "'Y'" not in text and '"Y"' not in text


def _chunk_table(values: list[str | None]) -> pa.Table:
    return pa.table({"f0": pa.array(values, pa.string())})


@NEEDS_COMPANION
@pytest.mark.parametrize("computed", [False, True], ids=["pooled", "computed_choice"])
def test_an_idle_chunk_books_no_selection_and_keeps_the_earlier_evidence(computed: bool) -> None:
    if computed:
        column = _column(0, CHOICE, {"elements": ELEMENTS})
        words: list[str | None] = ["x", "y", "z"]
    else:
        column = _column(0, "person_first_name", None)
        column["pool_size"] = 6
        words = ["src_0", "src_1", "src_2"]
    run = run_one(make_config([column]), [_chunk_table(words), _chunk_table([None] * 3)])
    ev = run.ev[0]
    assert ev.native_admitted, ev.reroute_reason
    assert ev.pool_select_calls == (0 if computed else 1)
    assert (ev.pool_select_executed, ev.compiled_kernel_executed) == (not computed, computed)
    assert pa.concat_tables(run.out).column("f0").to_pylist()[3:] == [None] * 3


@NEEDS_COMPANION
@pytest.mark.parametrize("computed", [False, True], ids=["pooled", "computed_choice"])
def test_a_table_of_nulls_runs_no_kernel_and_claims_none(computed: bool) -> None:
    if computed:
        column = _column(0, CHOICE, {"elements": ELEMENTS})
    else:
        column = _column(0, "person_first_name", None)
        column["pool_size"] = 6
    run = run_one(make_config([column]), [_chunk_table([None] * 4), _chunk_table([None] * 2)])
    ev = run.ev[0]
    assert (ev.pool_select_calls, ev.pool_select_executed) == (0, False)
    assert ev.compiled_kernel_executed is False
    assert "f0" not in ev.ran_backend


@NEEDS_COMPANION
def test_d2c_the_native_chunked_route_builds_each_pool_index_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[int] = []
    real_of = SlotSet.of.__func__  # type: ignore[attr-defined]

    def counted(cls: type[SlotSet], values: Any) -> SlotSet:
        built.append(len(values))
        return real_of(cls, values)

    monkeypatch.setattr(SlotSet, "of", classmethod(counted))
    column = _column(0, "person_first_name", None)
    column["pool_size"] = 6
    table = pa.table({"f0": pa.array([f"src_{j % 7}" for j in range(30)], pa.string())})
    out = _native_run([column], table, 5)
    assert out.num_rows == 30
    assert built == [6]


# -- AT-N15 ------------------------------------------------------------------------------


@NEEDS_COMPANION
def test_at_n15_an_all_null_column_delivers_all_null_on_the_native_chunked_route() -> None:
    table = _all_null_table()
    run = run_one(make_config([_refusal_choice_column(["only"])]), split(table, 3))
    assert run.ev[0].native_admitted, run.ev[0].reroute_reason
    assert pa.concat_tables(run.out).column("v").to_pylist() == [None] * 9


# -- AT-N18 ------------------------------------------------------------------------------


@NEEDS_COMPANION
def test_at_n18_the_native_chunked_string_choice_delivers_no_own_cell() -> None:
    cells = _choice_cells()
    table = pa.table({COLUMN: pa.array(cells, pa.string())})
    # An ordinary list producer: a string source needs no schema guarantee to stay native.
    out = native_pool_output(run_one(make_config([_choice_column()]), split(table, 7)))
    assert_delivered_clean(cells, out, COLUMN, text_spelling)


@NEEDS_COMPANION
@pytest.mark.parametrize("nulls", [False, True], ids=["int64", "int64_with_nulls"])
def test_at_n18_the_native_route_admits_an_integer_zip_and_delivers_no_own_cell(
    nulls: bool, tmp_path: Path
) -> None:
    cells = _zip_int_cells(_ordered_zip_pool(tmp_path), nulls)
    table = pa.table({COLUMN: pa.array(cells, pa.int64())})
    config = make_config([_zip_column()], global_settings=GS)
    # A trusted resident-slice producer: it guarantees the stream schema, so native admits.
    trusted = run_producer(config, fixed_schema_chunks_from_resident(table, 7))
    admitted = native_pool_output(trusted)
    delivered = assert_delivered_clean(cells, admitted, COLUMN, zip_spelling)
    # The same data from an ordinary list carries no guarantee and declines to the oracle.
    listed = run_producer(config, split(table, 7))
    assert listed.ev[0].native_admitted is False
    assert "faker_conversion_schema_not_guaranteed" in (listed.ev[0].reroute_reason or "")
    whole, _ = _job(_zip_column(), table, tmp_path / "whole", **WHOLE)
    assert pa.concat_tables(listed.out).column(COLUMN).to_pylist() == delivered
    assert whole.column(COLUMN).to_pylist() == delivered


# -- the unified route -------------------------------------------------------------------


@NEEDS_USABLE_COMPANION
def test_a_skipped_draw_on_the_unified_route_is_an_invariant_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _faker_array.sample_faker_array

    def _uncounted(*args: Any, **kwargs: Any) -> pa.Array:
        kwargs.pop("kernel_calls", None)
        return real(*args, **kwargs)

    monkeypatch.setattr(_faker_array, "sample_faker_array", _uncounted)
    case = Case(tmp_path, string_source(20), [faker_column()])
    with pytest.raises(UnifiedSliceInvariantError):
        case.run(lane=True)


# -- OWN-VALUE-FOLD: the same answer when the source is another spelling -----------------


@NEEDS_COMPANION
def test_f7_the_native_chunked_route_folds_as_the_whole_frame_does(tmp_path: Path) -> None:
    columns = [
        _column(0, "person_last_name", None),
        _column(1, CHOICE, {"elements": ["Red", "Green", "Blue", "Gold"]}),
    ]
    columns[0]["pool_size"] = 8
    seed = pa.table({f"f{i}": pa.array([f"src_{j}" for j in range(200)]) for i in range(2)})
    drawn = _whole(columns, seed, tmp_path)
    data = {}
    for name in seed.column_names:
        values = sorted(set(drawn.column(name).to_pylist()))
        cells = [*(v.upper() for v in values), *(f" {v.lower()} " for v in values)]
        data[name] = pa.array([None, *(cells[j % len(cells)] for j in range(100))], pa.string())
    table = pa.table(data)
    out = _native_run(columns, table, 7)
    for name in table.column_names:
        for source, delivered in zip(
            table.column(name).to_pylist(), out.column(name).to_pylist(), strict=True
        ):
            assert source is None or source.strip().casefold() != delivered.casefold()
    assert out.equals(_whole(columns, table, tmp_path))
