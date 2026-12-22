"""NO-OWN-VALUE S2-cover, AT-N15 and AT-N17: the rule holds on delivered rows, nulls draw nothing.

These cells run with post-validation off and no `leak_check` entry, so only the rule itself can
keep a row from its own value. The delivered rows are read from the output and compared with the
scalar oracle of `_cases.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution._strategies._faker_positional import computed_mask_draw
from decoy_engine.execution.native._index_ext import reference_index_derivation
from decoy_engine.execution.native.draw._faker_array import sample_faker_array
from decoy_engine.generation.pool import computed_draw_spec, computed_selection_namespace
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from tests.acceptance.no_own_value._cases import own_cells, scalar_first
from tests.native._b8_support import run_mask_pipeline_chunked_below_gate, run_one
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    key_provider,
    make_config,
    passthrough,
    split,
    vault_key,
)

ELEMENTS = ["alpha", "bravo", "charlie", "delta", "echo"]
CHOICE = "random_choice"
WHOLE = {"execution_mode": "full_frame"}
CHUNKED = {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 4}


def _choice_column(elements: list[str], **extra: Any) -> dict[str, Any]:
    return {
        "name": "v",
        "strategy": "faker",
        "provider": CHOICE,
        "deterministic": True,
        "namespace": "ns",
        "provider_config": {"elements": elements},
        **extra,
    }


def _self_picking_namespace() -> str:
    """A column namespace under which several of the five labels draw themselves on first pick,
    so a run without the rule keeps their rows."""
    for i in range(500):
        name = f"n15_{i}"
        scope = computed_selection_namespace(name, CHOICE)
        picks = [ELEMENTS[scalar_first(vault_key(), scope, e, len(ELEMENTS))] for e in ELEMENTS]
        if sum(p == e for p, e in zip(picks, ELEMENTS, strict=True)) >= 3:
            return name
    raise AssertionError("no candidate namespace gives three self-picks")


PINNED = _self_picking_namespace()


def _deliver(
    columns: list[dict[str, Any]], table: pa.Table, tmp_path: Path, **run_kwargs: Any
) -> pa.Table:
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
        **run_kwargs,
    )
    out = run.outputs[TABLE]
    assert isinstance(out, pa.Table)
    return out


def _cells(table: pa.Table, name: str = "v") -> list[Any]:
    return table.column(name).to_pylist()


def _series(cells: list[Any]) -> pd.Series:
    return pd.Series(cells, dtype=object)


def _source_with_nulls(rows: int = 60) -> list[str | None]:
    return [None if i % 7 == 3 else ELEMENTS[i % 5] for i in range(rows)]


# -- AT-N15 -----------------------------------------------------------------------------------


@pytest.mark.parametrize("route", [WHOLE, CHUNKED], ids=["whole", "chunked"])
def test_at_n15_no_delivered_row_is_its_source_and_nulls_stay_null(
    route: dict[str, Any], tmp_path: Path
) -> None:
    cells = _source_with_nulls()
    table = pa.table({"v": pa.array(cells, pa.string())})
    out = _cells(_deliver([_choice_column(ELEMENTS, namespace=PINNED)], table, tmp_path, **route))
    assert [c is None for c in out] == [c is None for c in cells]
    assert own_cells(_series(cells), _series(out)) == 0
    assert all(o in ELEMENTS for o in out if o is not None)


def test_at_n15_dropping_a_null_row_moves_no_other_row(tmp_path: Path) -> None:
    cells = _source_with_nulls()
    kept = [c for c in cells if c is not None]
    full = _cells(
        _deliver(
            [_choice_column(ELEMENTS, namespace=PINNED)],
            pa.table({"v": pa.array(cells, pa.string())}),
            tmp_path,
            **WHOLE,
        )
    )
    without = _cells(
        _deliver(
            [_choice_column(ELEMENTS, namespace=PINNED)],
            pa.table({"v": pa.array(kept, pa.string())}),
            tmp_path,
            **WHOLE,
        )
    )
    assert [o for o in full if o is not None] == without


def test_at_n15_a_gated_column_follows_the_rule_and_other_rows_are_untouched(
    tmp_path: Path,
) -> None:
    cells = [ELEMENTS[i % 5] for i in range(40)]
    gate = [i % 2 for i in range(40)]
    table = pa.table({"v": pa.array(cells, pa.string()), "g": pa.array(gate, pa.int64())})
    columns = [_choice_column(ELEMENTS, namespace=PINNED, when="g == 1"), passthrough("g")]
    out = _cells(_deliver(columns, table, tmp_path, **WHOLE))
    for cell, flag, got in zip(cells, gate, out, strict=True):
        if flag == 1:
            assert got in ELEMENTS and got != cell
        else:
            assert got == cell


def _all_null_table() -> pa.Table:
    return pa.table({"v": pa.array([None] * 9, pa.string())})


@pytest.mark.parametrize("route", [WHOLE, CHUNKED], ids=["whole", "chunked"])
def test_at_n15_an_all_null_column_on_a_one_key_choice_delivers_all_null(
    route: dict[str, Any], tmp_path: Path
) -> None:
    out = _cells(_deliver([_choice_column(["only"])], _all_null_table(), tmp_path, **route))
    assert out == [None] * 9


def test_at_n15_an_all_null_column_delivers_all_null_on_the_python_computed_draw() -> None:
    spec = computed_draw_spec("mask", CHOICE, {"elements": ["only"]})
    assert spec is not None
    got = computed_mask_draw(
        pd.Series([None, None, None], dtype=object),
        spec=spec,
        mode="deterministic",
        seed=vault_key(),
        namespace="ns",
    )
    assert got.to_pylist() == [None, None, None]


def test_at_n15_an_all_null_batch_delivers_all_null_on_the_native_funnel() -> None:
    spec = computed_draw_spec("mask", CHOICE, {"elements": ["only"]})
    assert spec is not None
    got = sample_faker_array(
        pa.array([None, None], type=pa.string()),
        pool=spec,
        namespace="ns",
        mask_key=vault_key(),
        index_kernel=reference_index_derivation(),  # type: ignore[arg-type]
        native_threads=None,
    )
    assert got.to_pylist() == [None, None]


@NEEDS_COMPANION
def test_at_n15_an_all_null_column_delivers_all_null_on_the_native_chunked_route() -> None:
    table = _all_null_table()
    run = run_one(make_config([_choice_column(["only"])]), split(table, 3))
    assert run.ev[0].native_admitted, run.ev[0].reroute_reason
    assert pa.concat_tables(run.out).column("v").to_pylist() == [None] * 9


# -- AT-N17 -----------------------------------------------------------------------------------

LABELS = [f"w{i}" for i in range(300)]  # large enough that no small-set comparison proof is asked
UNREADABLE = b"\xff"  # not UTF-8: the identity authority cannot read it, the validator can
SELF_ROWS = (0, 4)  # one pinned self-pick in each four-row batch


def _first(key: bytes, namespace: str, cell: bytes) -> str:
    return LABELS[scalar_first(key, namespace, cell, len(LABELS))]


def _expected(key: bytes, namespace: str, cell: bytes) -> str:
    """The scalar oracle, with a plain text comparison: a readable cell is its own value when its
    text is the label. The unreadable cell is never own, so it keeps its first pick."""
    first = _first(key, namespace, cell)
    if cell == UNREADABLE or cell.decode("ascii") != first:
        return first
    allowed = [v for v in LABELS if v != cell.decode("ascii")]
    return allowed[scalar_first(key, namespace + OWN_SUFFIX, cell, len(allowed))]


def _self_picks(key: bytes, column_namespace: str) -> list[bytes]:
    namespace = computed_selection_namespace(column_namespace, CHOICE)
    cells = [label.encode() for label in LABELS]
    return [c for c in cells if _first(key, namespace, c) == c.decode("ascii")]


def _pinned_namespace(key: bytes) -> tuple[str, list[bytes]]:
    """The first column namespace under which at least two readable cells draw themselves."""
    for i in range(400):
        name = f"n17_{i}"
        found = _self_picks(key, name)
        if len(found) >= 2:
            return name, found
    raise AssertionError("no candidate namespace gives two self-picks")


def _n17_fixture() -> tuple[bytes, str, str, list[bytes], pa.Table]:
    key = vault_key()
    column_namespace, selfs = _pinned_namespace(key)
    fillers = [c for c in (label.encode() for label in LABELS) if c not in selfs[:2]][:4]
    cells = [
        selfs[0],
        UNREADABLE,
        fillers[0],
        fillers[1],
        selfs[1],
        fillers[2],
        selfs[0],
        fillers[3],
    ]
    namespace = computed_selection_namespace(column_namespace, CHOICE)
    return key, column_namespace, namespace, cells, pa.table({"v": pa.array(cells, pa.binary())})


def _assert_rule_over_the_batches(
    out: list[Any], key: bytes, namespace: str, cells: list[bytes]
) -> None:
    assert out == [_expected(key, namespace, c) for c in cells]
    # Both pinned rows drew themselves first and now hold another label.
    for row in SELF_ROWS:
        assert _first(key, namespace, cells[row]) == cells[row].decode("ascii")
        assert out[row] != cells[row].decode("ascii")
    # The unreadable row is checked on its own: it keeps its first pick.
    assert out[1] == _first(key, namespace, UNREADABLE)


@pytest.mark.parametrize("route", [WHOLE, CHUNKED], ids=["whole", "auto_chunked_fallback"])
def test_at_n17_the_public_job_entry_delivers_the_unreadable_cell_and_the_pinned_rows(
    route: dict[str, Any], tmp_path: Path
) -> None:
    key, column_namespace, namespace, cells, table = _n17_fixture()
    column = _choice_column(LABELS, namespace=column_namespace)
    out = _cells(_deliver([column], table, tmp_path, **route))
    _assert_rule_over_the_batches(out, key, namespace, cells)


def test_at_n17_two_explicit_four_row_batches_through_the_chunk_processor(
    tmp_path: Path,
) -> None:
    key, column_namespace, namespace, cells, table = _n17_fixture()
    column = _choice_column(LABELS, namespace=column_namespace)
    sink: list[Any] = []
    batches = [table.slice(0, 4), table.slice(4, 4)]
    chunks = list(
        run_mask_pipeline_chunked_below_gate(
            make_config([column]),
            batches,
            table=TABLE,
            engine_version=ENGINE_VERSION,
            source_schema=table.schema,
            key_provider=key_provider(),
            chunk_result_sink=sink,
        )
    )
    # The route is the chunk processor itself: one result per batch, four rows each, in order.
    assert [c.num_rows for c in chunks] == [4, 4]
    assert len(sink) == 2
    out = [v for c in chunks for v in c.column("v").to_pylist()]
    _assert_rule_over_the_batches(out, key, namespace, cells)
    whole = _cells(_deliver([column], table, tmp_path, **WHOLE))
    assert out == whole
