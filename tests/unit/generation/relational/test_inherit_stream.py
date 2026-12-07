"""GEN-STREAM-ALL S3b: an `inherit` column streams, and equals the whole-table route.

The oracle is `synthesize._generate_tables_from_config` called directly. Every streamed case first
asserts the core took the streamed route with no declines, then compares schema and values with
the oracle, so a decline cannot pass by running whole.
"""

from __future__ import annotations

import copy
import datetime
import gc
import tracemalloc
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _bounds, _column_streams, _plan_entry, _streamed
from decoy_engine.generation._admission import classify_plan
from decoy_engine.generation._bounds import compute_payload_bounds, generated_lifecycle_terms
from decoy_engine.generation._budget_ledger import (
    GenerationBudgetExceeded,
    GenerationBudgetLedger,
)
from decoy_engine.generation._streamed import GenerationResult, run_generation
from decoy_engine.generation.pool import GenerationError
from decoy_engine.generation.stream import _table_stage
from decoy_engine.generation.stream._preflight import _preflight
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.unit.generation._cf_routes_support import fitted, stat
from tests.unit.generation.relational._support import plan_of
from tests.unit.generation.relational.test_inherit import AMOUNT, JOINED, NOTHING
from tests.unit.generation.unique._gu_e2_support import cfg, ref, table

ID = {"name": "id", "type": "sequence", "start": 1}
CODE = {"name": "code", "type": "sequence", "start": 1, "prefix": "M", "pad_length": 5}
STATE = {"name": "state", "type": "categorical", "categories": ["CA", "NY", "TX"]}
WHOLE_ONLY = {"name": "twice", "type": "formula", "formula": "1"}


def inh(name: str, column: str, via: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": "inherit", "via": via, "column": column, **extra}


def parts(config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    prepared = _plan_entry._prepare(plan_of(copy.deepcopy(config)), "test")
    return prepared.config, prepared.run_kwargs()


def oracle(config: dict[str, Any], kwargs: dict[str, Any]) -> dict[str, pa.Table]:
    return _generate_tables_from_config(config, **kwargs)


def same(got: pa.Table, want: pa.Table) -> None:
    assert got.schema.names == want.schema.names
    assert [f.type for f in got.schema] == [f.type for f in want.schema]
    assert got.to_pylist() == want.to_pylist()


def streamed(
    config: dict[str, Any], kwargs: dict[str, Any], out: Path, batch: int | None = None, **run: Any
) -> tuple[GenerationResult, dict[str, pa.Table]]:
    result = run_generation(
        config,
        batch_rows=batch,
        legacy_kwargs=kwargs,
        sink=ParquetTransactionalSink(out),
        **run,
    )
    assert result.mode == "streamed"
    assert result.reason == "eligible"
    assert result.declines == ()
    return result, {p.stem: pq.read_table(p) for p in sorted(out.glob("*.parquet"))}


def streams_like_the_oracle(config: dict[str, Any], tmp_path: Path, batch: int = 7) -> None:
    prepared, kwargs = parts(config)
    want = oracle(prepared, kwargs)
    _, got = streamed(prepared, kwargs, tmp_path / "out", batch)
    assert set(got) == set(want)
    for name in want:
        same(got[name], want[name])


# ---- I1 parity -------------------------------------------------------------------------------


def i1_config(tmp_path: Path) -> dict[str, Any]:
    members = table(
        "members",
        10_001,
        [ID, CODE, STATE, stat(fitted(tmp_path), "joined", source_column="day")],
    )
    claims = table(
        "claims",
        30_000,
        [
            ref("member_id", "members", "id", null_probability=0.1),
            ref("member_code", "members", "code"),
            inh("state_a", "state", "member_id"),
            inh("state_b", "state", "member_code"),
            inh("joined_a", "joined", "member_id"),
        ],
    )
    return cfg([claims, members])


@pytest.mark.parametrize("batch", [7, 4096])
@pytest.mark.parametrize("sink", [True, False], ids=["sink", "resident"])
def test_i1_a_child_declared_first_copies_its_parent_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, batch: int, sink: bool
) -> None:
    from decoy_engine.generation.relational import _inherit_stream

    builds: list[int] = []
    real = _inherit_stream.build_parent_index

    def counting(cells: Any, *, where: str) -> Any:
        builds.append(1)
        return real(cells, where=where)

    monkeypatch.setattr(_inherit_stream, "build_parent_index", counting)
    prepared, kwargs = parts(i1_config(tmp_path))
    want = oracle(prepared, kwargs)
    if sink:
        _, got = streamed(prepared, kwargs, tmp_path / "out", batch)
    else:
        result = run_generation(prepared, batch_rows=batch, legacy_kwargs=kwargs)
        assert (result.mode, result.reason, result.declines) == ("resident", "no_sink", ())
        assert result.tables is not None
        got = result.tables
    for name in want:
        same(got[name], want[name])
    assert len(builds) == 2  # one index per (members, id) and (members, code)
    members = {r["id"]: r for r in got["members"].to_pylist()}
    by_code = {r["code"]: r for r in got["members"].to_pylist()}
    rows = got["claims"].to_pylist()
    for row in rows:
        fk = row["member_id"]
        assert row["state_a"] == (None if fk is None else members[fk]["state"])
        assert row["joined_a"] == (None if fk is None else members[fk]["joined"])
        assert row["state_b"] == by_code[row["member_code"]]["state"]
    assert any(r["member_id"] is None for r in rows)  # non-vacuous: null keys occur
    assert any(r["joined_a"] is not None for r in rows)


# ---- I2 refusals -----------------------------------------------------------------------------


class _Spy(ParquetTransactionalSink):
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.aborts = 0
        self.commits = 0

    def abort(self) -> None:
        self.aborts += 1
        super().abort()

    def commit(self) -> Any:
        self.commits += 1
        return super().commit()


class _Edit:
    """Wraps one column's stream and rewrites a batch, to feed the join a bad key."""

    def __init__(self, inner: Any, edit: Any) -> None:
        self._inner, self._edit = inner, edit

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return self.next_batch_from(offset, size, {})

    def next_batch_from(self, offset: int, size: int, siblings: Any) -> list[Any]:
        values = _column_streams.draw_batch(self._inner, offset, size, siblings)
        self._edit(offset, values)
        return values


def _edit_column(monkeypatch: pytest.MonkeyPatch, table_name: str, column: str, edit: Any) -> None:
    real = _table_stage.make_column_stream

    def make(col: dict[str, Any], **kw: Any) -> Any:
        stream = real(col, **kw)
        if kw["table"] == table_name and col["name"] == column:
            return _Edit(stream, edit)
        return stream

    monkeypatch.setattr(_table_stage, "make_column_stream", make)


def i2_config() -> dict[str, Any]:
    first = table("aaa", 50, [ID])
    members = table("members", 100, [ID, STATE])
    claims = table(
        "claims", 400, [ref("member_id", "members", "id"), inh("s", "state", "member_id")]
    )
    return cfg([first, members, claims])


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "resident"])
def test_i2_a_missing_parent_key_is_refused_in_its_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sink: bool
) -> None:
    def bad_key(offset: int, values: list[Any]) -> None:
        if offset == 100:  # the third batch of 50
            values[3] = 987_654_321

    _edit_column(monkeypatch, "claims", "member_id", bad_key)
    prepared, kwargs = parts(i2_config())
    spy = _Spy(tmp_path / "out")
    with pytest.raises(GenerationError) as exc:
        run_generation(prepared, batch_rows=50, legacy_kwargs=kwargs, sink=spy if sink else None)
    assert exc.value.code == reasons.runtime.PARENT_LOOKUP_KEY_MISSING
    assert "'claims'" in str(exc.value) and "'member_id'" in str(exc.value)
    assert "987654321" not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    if sink:
        assert (spy.aborts, spy.commits) == (1, 0)
        assert not (tmp_path / "out").exists()
        assert [p for p in tmp_path.iterdir() if p.name != "out"] == []


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "resident"])
def test_i2_a_repeated_parent_key_is_refused_before_the_childs_first_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sink: bool
) -> None:
    def repeat(offset: int, values: list[Any]) -> None:
        if offset == 0:
            values[1] = values[0]

    _edit_column(monkeypatch, "members", "id", repeat)
    child_batches: list[int] = []
    real_next = _column_streams.ReferenceStream.next_batch

    def watch(self: Any, offset: int, size: int) -> list[Any]:
        child_batches.append(offset)
        return real_next(self, offset, size)

    monkeypatch.setattr(_column_streams.ReferenceStream, "next_batch", watch)
    prepared, kwargs = parts(i2_config())
    spy = _Spy(tmp_path / "out")
    with pytest.raises(GenerationError) as exc:
        run_generation(prepared, batch_rows=50, legacy_kwargs=kwargs, sink=spy if sink else None)
    assert exc.value.code == reasons.runtime.PARENT_LOOKUP_KEY_NOT_UNIQUE
    assert "'claims'" in str(exc.value) and "'member_id'" in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    assert child_batches == []  # the child drew nothing
    if sink:
        assert (spy.aborts, spy.commits) == (1, 0)
        assert not (tmp_path / "out").exists()


def test_i2_the_oracle_refuses_with_the_same_code() -> None:
    prepared, kwargs = parts(i2_config())
    prepared["tables"][1]["generate_columns"][0] = {"name": "id", "type": "constant", "value": 1}
    with pytest.raises(GenerationError) as exc:
        oracle(prepared, kwargs)
    assert exc.value.code == reasons.runtime.PARENT_LOOKUP_KEY_NOT_UNIQUE


# ---- I3 types --------------------------------------------------------------------------------


def _members_claims(parent_cols: list[dict[str, Any]], copies: dict[str, str], **rows: int) -> Any:
    kids = [ref("member_id", "members", "id")]
    kids += [inh(name, source, "member_id") for name, source in copies.items()]
    return cfg(
        [
            table("members", rows.get("parent", 20), [ID, *parent_cols]),
            table("claims", rows.get("child", 60), kids),
        ]
    )


def test_i3_cast_and_decimal_parents_copy_the_emitted_cells(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []

    class Capture(_streamed.ParentRowsRegistry):
        def __init__(self, tables: Any) -> None:
            super().__init__(tables)
            seen.append(self)

    monkeypatch.setattr(_streamed, "ParentRowsRegistry", Capture)
    copies = {"c_joined": "joined", "c_amount": "amount", "c_nothing": "nothing"}
    config = _members_claims([JOINED, AMOUNT, NOTHING], copies)
    streams_like_the_oracle(config, tmp_path)
    cells = seen[0]._rows[("members", "id")].value_cells["joined"]
    assert cells and all(type(c) is datetime.date for c in cells)  # the cast value, not the text
    assert all(type(c) is not str for c in cells)
    prepared, kwargs = parts(config)
    claims = oracle(prepared, kwargs)["claims"].schema
    assert claims.field("c_nothing").type == pa.int64()


def _window_parent() -> list[dict[str, Any]]:
    anchor = {
        "name": "anchor",
        "type": "categorical",
        "categories": ["2020-01-01"],
        "null_probability": 1.0,
    }
    win = {"name": "win", "type": "windowed_date", "anchor": "anchor", "min_days": 1, "max_days": 9}
    return [anchor, win]


STRING = pa.string()
SHAPES: dict[str, tuple[Any, pa.DataType]] = {
    "d_masked_string": (
        _members_claims([{**STATE, "null_probability": 1.0}], {"c": "state"}),
        STRING,
    ),
    "f_zero_rows": (_members_claims([STATE], {"c": "state"}, parent=0, child=0), STRING),
    "g_null_anchor": (_members_claims(_window_parent(), {"c": "win"}), STRING),
    "i_masked_via": (
        cfg(
            [
                table("members", 20, [ID, STATE]),
                table(
                    "claims",
                    40,
                    [
                        ref("member_id", "members", "id", null_probability=1.0),
                        inh("c", "state", "member_id"),
                    ],
                ),
            ]
        ),
        STRING,
    ),
}


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_i3_the_copy_has_the_parents_declared_type_when_no_value_decides_it(
    tmp_path: Path, shape: str
) -> None:
    config, literal = SHAPES[shape]
    streams_like_the_oracle(config, tmp_path)
    prepared, kwargs = parts(config)
    assert oracle(prepared, kwargs)["claims"].schema.field("c").type == literal


def test_i3_e_a_one_row_parent_is_text_whether_or_not_chance_nulls_it(tmp_path: Path) -> None:
    nulled = set()
    for seed in range(1, 13):
        sub = tmp_path / str(seed)
        sub.mkdir()
        parent = [{**STATE, "null_probability": 0.5}]
        config = _members_claims(parent, {"c": "state"}, parent=1, child=3)
        config["global_settings"]["seed"] = seed
        streams_like_the_oracle(config, sub)
        prepared, kwargs = parts(config)
        want = oracle(prepared, kwargs)
        assert want["claims"].schema.field("c").type == STRING
        nulled.add(want["members"]["state"][0].as_py() is None)
    assert nulled == {True, False}


def test_i3_h_a_chain_of_references_to_a_decimal_keeps_the_declared_decimal(
    tmp_path: Path,
) -> None:
    amount = {**AMOUNT, "categories": [1.5]}
    config = cfg(
        [
            table("a", 1, [amount]),
            table("b", 1, [ref("amt", "a", "amount")]),
            table("c", 5, [ref("fk", "b", "amt"), inh("copy", "amt", "fk")]),
        ]
    )
    streams_like_the_oracle(config, tmp_path)
    prepared, kwargs = parts(config)
    want = oracle(prepared, kwargs)
    for name, column in (("a", "amount"), ("b", "amt"), ("c", "fk"), ("c", "copy")):
        assert want[name].schema.field(column).type == pa.decimal128(38, 2), (name, column)


# ---- I4 budget -------------------------------------------------------------------------------

MIB = 1024 * 1024
I4_PARENT = 4_000
I4_CHILD = 30_000
I4_BATCH = 64


def i4_config() -> dict[str, Any]:
    members = table("members", I4_PARENT, [ID, CODE, STATE, JOINED])
    claims = table(
        "claims",
        I4_CHILD,
        [
            ref("member_id", "members", "id"),
            ref("member_code", "members", "code"),
            inh("state_a", "state", "member_id"),
            inh("state_b", "state", "member_code"),
            inh("joined_a", "joined", "member_id"),
        ],
    )
    return cfg([claims, members])


def _expected_index_bytes(bounds: dict[tuple[str, str], int | None]) -> dict[str, int]:
    """Hand arithmetic: slot + object per cell, plus one `row_of` entry per parent row.

    A text cell of `p` UTF-8 bytes is the 57-byte str header, the 48-byte wide extra, and 5 bytes
    per payload byte (4 storage plus 1 cached UTF-8). An int is 36 bytes, a date 32.
    """
    from decoy_engine.generation.relational._inherit_stream import (
        _LIST_FIXED_BYTES,
        _PAIR_FIXED_BYTES,
        _ROW_OF_ENTRY_BYTES,
    )

    slot = 9

    def text(column: str) -> int:
        return slot + 57 + 48 + 5 * (bounds[("members", column)] or 0)

    int_cell, date_cell = slot + 36, slot + 32
    by_id = I4_PARENT * (int_cell + text("state") + date_cell + _ROW_OF_ENTRY_BYTES)
    by_id += 3 * _LIST_FIXED_BYTES + _PAIR_FIXED_BYTES  # the key list and two value lists
    by_code = I4_PARENT * (text("code") + text("state") + _ROW_OF_ENTRY_BYTES)
    by_code += 2 * _LIST_FIXED_BYTES + _PAIR_FIXED_BYTES
    return {"members.id": by_id, "members.code": by_code}


def _i4_inputs() -> tuple[dict[str, Any], dict[str, Any], dict[tuple[str, str], int | None]]:
    prepared, kwargs = parts(i4_config())
    return prepared, kwargs, compute_payload_bounds(prepared, None)


def _peaks(prepared: dict[str, Any], bounds: Any, with_cells: bool) -> tuple[int, int]:
    admission = classify_plan(prepared)
    cells = {
        (c.table, c.column): (c.arrow_type, bounds.get((c.table, c.column)) or 0)
        for c in admission.columns
    }
    order = {t["name"]: t for t in prepared["tables"]}
    tables = [order["members"], order["claims"]]
    plan = _preflight(
        tables, bounds, lambda t: I4_BATCH, None, 0, cells=cells if with_cells else None
    )
    return plan.streaming_peak(), plan.resident_peak()


def test_i4_the_index_is_priced_in_both_preflight_peaks() -> None:
    prepared, _, bounds = _i4_inputs()
    want = sum(_expected_index_bytes(bounds).values())
    stream0, resident0 = _peaks(prepared, bounds, with_cells=False)
    stream1, resident1 = _peaks(prepared, bounds, with_cells=True)
    assert (stream1 - stream0, resident1 - resident0) == (want, want)


def test_i4_the_lifecycle_estimate_carries_the_index(monkeypatch: pytest.MonkeyPatch) -> None:
    prepared, _, bounds = _i4_inputs()
    admission = classify_plan(prepared)
    assert admission.eligible
    # The production width provider leaves these text columns unpriced, so the test gives the
    # widths from the known bounds.
    widths = {
        (c.table, c.column): float(bounds.get((c.table, c.column)) or 0)
        for c in admission.columns
        if c.arrow_type is not None and pa.types.is_string(c.arrow_type)
    }
    with_index = generated_lifecycle_terms(prepared, admission, widths)
    assert with_index.unpriced == ()
    monkeypatch.setattr(_bounds, "inherit_index_total", lambda tables, cells: 0)
    without = generated_lifecycle_terms(prepared, admission, widths)
    assert with_index.peak_bytes - without.peak_bytes == sum(_expected_index_bytes(bounds).values())


class _Recording(GenerationBudgetLedger):
    def __init__(self, ceiling: int | None) -> None:
        super().__init__(ceiling)
        self.charged_at: dict[str, int] = {}
        self.released_at_end: int | None = None

    def reserve(self, stage: str, upper_bound_bytes: int) -> Any:
        self.charged_at[stage] = self.charged_bytes
        return super().reserve(stage, upper_bound_bytes)


@pytest.mark.serial
def test_i4_a_and_c_the_run_reserves_each_index_once_before_the_parents_first_batch(
    tmp_path: Path,
) -> None:
    prepared, kwargs, bounds = _i4_inputs()
    want = _expected_index_bytes(bounds)
    ledger = _Recording(256 * MIB)
    run_generation(
        prepared,
        batch_rows=I4_BATCH,
        legacy_kwargs=kwargs,
        sink=ParquetTransactionalSink(tmp_path / "out"),
        ledger=ledger,
    )
    taken = {s: n for s, n in ledger.events if s.startswith("inherit_index:")}
    assert taken == {f"inherit_index:{k}": v for k, v in want.items()}
    stages = [s for s, _ in ledger.events]
    first = min(stages.index(s) for s in taken)
    assert first < stages.index("batch_buffers:members")
    # Held through the child, released at the end.
    assert ledger.charged_at["batch_buffers:claims"] >= sum(want.values())
    assert ledger.charged_bytes == 0


@pytest.mark.serial
def test_i4_b_an_index_over_the_budget_refuses_before_any_row_is_written(
    tmp_path: Path,
) -> None:
    from decoy_engine.generation._streamed import _fit_band

    prepared, kwargs, bounds = _i4_inputs()
    stream0, _ = _peaks(prepared, bounds, with_cells=False)
    stream1, _ = _peaks(prepared, bounds, with_cells=True)
    band = 1 + _fit_band()
    ceiling = int(((stream0 + stream1) / 2) * band)
    assert stream0 * band < ceiling <= stream1 * band  # fits without the term, not with it
    spy = _Spy(tmp_path / "out")
    with pytest.raises(GenerationBudgetExceeded) as exc:
        run_generation(
            prepared,
            batch_rows=I4_BATCH,
            legacy_kwargs=kwargs,
            sink=spy,
            ledger=GenerationBudgetLedger(ceiling),
        )
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    assert spy.commits == 0 and not (tmp_path / "out").exists()


# ---- I5 memory model -------------------------------------------------------------------------


def _registry(parent_rows: int) -> Any:
    from decoy_engine.generation.relational._inherit_stream import ParentRowsRegistry

    tables = [
        table(
            "p",
            parent_rows,
            [ID, {"name": "a", "type": "sequence"}, {"name": "b", "type": "sequence"}],
        ),
        table("c", 0, [ref("fk", "p", "id"), inh("ia", "a", "fk"), inh("ib", "b", "fk")]),
    ]
    return ParentRowsRegistry(tables), tables


def _retained(keys: pa.Array, a: pa.Array, b: pa.Array, batch: int = 5_000) -> tuple[int, Any]:
    """Bytes the registry holds after a child probed and converted every parent value."""
    registry, tables = _registry(len(keys))
    gc.collect()
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    for start in range(0, len(keys), batch):
        cut = slice(start, start + batch)
        for column, array in (("id", keys), ("a", a), ("b", b)):
            cells = array[cut].to_pylist()
            for target in registry.taps("p")[column]:
                target.extend(cells)
    streams = [registry.open_stream("c", name) for name in ("ia", "ib")]
    for start in range(0, len(keys), batch):
        via = {"fk": keys[start : start + batch].to_pylist()}
        for stream, array in zip(streams, (a, b), strict=True):
            pa.array(stream.next_batch_from(start, batch, via), type=array.type)
    gc.collect()
    retained = tracemalloc.get_traced_memory()[0] - base
    tracemalloc.stop()
    return retained, tables


def _bound_for(tables: Any, cells: dict[str, tuple[pa.DataType, int]], rows: int) -> int:
    from decoy_engine.generation.relational._inherit_stream import inherit_index_bytes

    return inherit_index_bytes(rows, cells["id"], [cells["a"], cells["b"]])


@pytest.mark.serial
def test_i5_the_model_holds_for_scalar_cells_and_is_not_loose() -> None:
    n = 200_000
    keys = pa.array(range(1, n + 1), type=pa.int64())
    a = pa.array([i * 0.5 for i in range(n)], type=pa.float64())
    b = pa.array([datetime.date(2000, 1, 1) + datetime.timedelta(days=i % 900) for i in range(n)])
    measured, tables = _retained(keys, a, b)
    bound = _bound_for(
        tables,
        {"id": (pa.int64(), 0), "a": (pa.float64(), 0), "b": (pa.date32(), 0)},
        n,
    )
    assert measured <= bound <= 2 * measured, (measured, bound)


@pytest.mark.serial
@pytest.mark.parametrize(
    ("label", "value", "payload"),
    [
        ("ascii", lambda i: f"value-{i:08d}", 14),
        ("astral", lambda i: f"{i:06d}" + "a" * 4_089 + "\U0001f600", 4_095 + 4),
    ],
)
def test_i5_the_model_covers_text_cells_including_the_widest_storage(
    label: str, value: Any, payload: int
) -> None:
    n = 200_000 if label == "ascii" else 1_000
    keys = pa.array(range(1, n + 1), type=pa.int64())
    texts = [value(i) for i in range(n)]
    a = pa.array(texts, type=pa.string())
    b = pa.array(texts[::-1], type=pa.string())
    del texts
    measured, tables = _retained(keys, a, b)
    bound = _bound_for(
        tables,
        {"id": (pa.int64(), 0), "a": (pa.string(), payload), "b": (pa.string(), payload)},
        n,
    )
    assert bound >= measured, (label, measured, bound)


# ---- I6 admission ----------------------------------------------------------------------------


def _reason(config: dict[str, Any], column: str = "c") -> str:
    found = next(c for c in classify_plan(config).columns if c.column == column)
    return found.reason


def _claims(cols: list[dict[str, Any]], parent: list[dict[str, Any]] | None = None) -> Any:
    return cfg([table("members", 5, parent or [ID, STATE]), table("claims", 5, cols)])


FK = ref("member_id", "members", "id")


@pytest.mark.parametrize(
    ("cols", "parent", "reason"),
    [
        ([FK, inh("c", "state", "nope")], None, "inherit_parent_unresolved"),
        ([FK, inh("c", "missing", "member_id")], None, "inherit_parent_unresolved"),
        ([inh("c", "state", "member_id"), FK], None, "inherit_via_not_earlier"),
        (
            [FK, inh("c", "state", "member_id")],
            [ID, WHOLE_ONLY | {"name": "state"}],
            "inherit_parent_ineligible",
        ),
        ([FK, inh("c", "state", "member_id")], None, "eligible"),
    ],
    ids=["no_via", "no_column", "via_later", "parent_formula", "admitted"],
)
def test_i6_each_decline_has_its_reason(
    cols: list[dict[str, Any]], parent: list[dict[str, Any]] | None, reason: str
) -> None:
    assert _reason(_claims(cols, parent)) == reason


def test_i6_an_inherit_from_its_own_table_is_declined() -> None:
    own = cfg([table("claims", 5, [ID, ref("self_id", "claims", "id"), inh("c", "id", "self_id")])])
    assert _reason(own) == "inherit_from_own_table"


def test_i6_a_declined_parent_runs_whole_and_equals_the_oracle() -> None:
    config = _claims([FK, inh("c", "state", "member_id")], [ID, WHOLE_ONLY | {"name": "state"}])
    prepared, kwargs = parts(config)
    result = run_generation(prepared, batch_rows=3, legacy_kwargs=kwargs)
    assert result.mode == "resident" and result.reason.startswith("legacy:")
    assert result.tables is not None
    want = oracle(prepared, kwargs)
    for name in want:
        same(result.tables[name], want[name])


@pytest.mark.serial
@pytest.mark.parametrize("width", [1, 256])
def test_i5_a_narrow_or_wide_parent_pays_for_its_lists(width: int) -> None:
    """One parent row: the object, its dicts and one list per column dominate, at either width."""
    from decoy_engine.generation.relational._inherit_stream import (
        ParentRows,
        inherit_index_bytes,
    )

    names = [f"v{i}" for i in range(width)]
    gc.collect()
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    rows = ParentRows("p", "id", names)
    rows.key_cells.extend([1])
    for cells in rows.value_cells.values():
        cells.extend([True])
    rows.index(where="")
    retained = tracemalloc.get_traced_memory()[0] - base
    tracemalloc.stop()
    bound = inherit_index_bytes(1, (pa.int64(), 0), [(pa.bool_(), 0)] * width)
    assert bound >= retained, (retained, bound)
