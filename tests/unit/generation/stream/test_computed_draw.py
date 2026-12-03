"""GEN-NONFAKER-DRAWS S3: uuid, bounded integer and element choice draw from one word stream.

A computed generate column takes a fixed number of 64-bit words per value from one persistent
bit generator, so a value depends only on its row number. The oracle here steps a bit generator
one word at a time in plain Python, so the vectorised stream is compared with a loop that shares
no code with it. The `faker_type` and `provider` callers keep their existing dtypes (AT-11).
"""

from __future__ import annotations

import uuid
from collections import OrderedDict
from contextlib import ExitStack
from itertools import accumulate
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.generation import _column_streams as cs
from decoy_engine.generation import _plan_entry
from decoy_engine.generation._budget_ledger import GenerationBudgetLedger
from decoy_engine.generation._streamed import run_generation
from decoy_engine.generation.stream._computed_draw import (
    ComputedDrawStream,
    open_faker_type_stream,
)
from decoy_engine.generation.stream._provider import open_provider_stream
from decoy_engine.generation.synthesize import _generate_tables_from_config
from decoy_engine.generation.window import generate_rows
from decoy_engine.generators.derivation import GenDeriveContext, with_table
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import partition_from_cuts, plan_of, run_resident
from tests.unit.generation.stream._support import ipc_bytes

ROWS = 120
LAYOUTS = ([1] * 7 + [ROWS - 7], [7, 100, 13], [ROWS], [0, 60, 0, 60])


def _faker(faker_type: str, **kwargs: Any) -> dict[str, Any]:
    col: dict[str, Any] = {"name": "v", "type": "faker", "faker_type": faker_type}
    if kwargs:
        col["faker_kwargs"] = kwargs
    return col


def _provider(provider: str) -> dict[str, Any]:
    return {"name": "v", "type": "provider", "provider": provider}


# name -> (column, arrow type of the finished column)
ADMITTED: dict[str, tuple[dict[str, Any], pa.DataType]] = {
    "faker_uuid4": (_faker("uuid4"), pa.string()),
    "faker_random_int": (_faker("random_int"), pa.int64()),
    "faker_random_int_args": (_faker("random_int", min=-20, max=1000, step=7), pa.int64()),
    "faker_random_element_text": (_faker("random_element", elements=["x", "y", "z"]), pa.string()),
    "faker_random_element_int": (_faker("random_element", elements=[3, 1, 2]), pa.string()),
    "faker_random_element_default": (_faker("random_element"), pa.string()),
    "provider_uuid": (_provider("uuid"), pa.string()),
    "provider_random_int_range": (_provider("random_int_range"), pa.string()),
    "provider_random_choice": (_provider("random_choice"), pa.string()),
}
FAKER_NAMES = [n for n, (c, _) in ADMITTED.items() if c["type"] == "faker"]


def _parts(col: dict[str, Any], rows: int = ROWS) -> tuple[dict[str, Any], dict[str, Any]]:
    prepared = _plan_entry._prepare(plan_of(fx.config([fx.table("t", rows, [col])])), "test")
    return prepared.config, prepared.run_kwargs()


def _ctx(col: dict[str, Any]) -> GenDeriveContext:
    return GenDeriveContext.for_column(
        derive_key=fx.pinned_derive_key, column_config=with_table(col, "t"), fallback_seed=11
    )


def _words(ctx: GenDeriveContext, count: int) -> list[int]:
    """The column's raw words, one `random_raw` call per word: no vector path, no `advance`."""
    bit_generator = np.random.PCG64(ctx.base_int("draw"))
    return [int(bit_generator.random_raw()) for _ in range(count)]


def _oracle(col: dict[str, Any], rows: int) -> list[str]:
    """What the column holds, as text, from first principles."""
    ctx = _ctx(col)
    name = col.get("faker_type") or col["provider"]
    kwargs = col.get("faker_kwargs") or {}
    if name in ("uuid4", "uuid"):
        words = _words(ctx, 2 * rows)
        return [
            str(
                uuid.UUID(
                    bytes=words[2 * i].to_bytes(8, "little")
                    + words[2 * i + 1].to_bytes(8, "little"),
                    version=4,
                )
            )
            for i in range(rows)
        ]
    words = _words(ctx, rows)
    if name in ("random_int", "random_int_range"):
        lo, hi, step = kwargs.get("min", 0), kwargs.get("max", 9999), kwargs.get("step", 1)
        count = (hi - lo) // step + 1
        return [str(lo + (w % count) * step) for w in words]
    elements = kwargs.get("elements", ["a", "b", "c"])
    return [str(elements[w % len(elements)]) for w in words]


def _faker_stream(col: dict[str, Any], *, numeric: bool = False) -> ComputedDrawStream:
    found = open_faker_type_stream(col, _ctx(col), numeric=numeric, provider_snapshot=None)
    assert isinstance(found, ComputedDrawStream)
    return found


def _batches(stream: Any, layout: list[int]) -> list[Any]:
    out: list[Any] = []
    offset = 0
    for size in layout:
        out.extend(stream.next_batch(offset, size))
        offset += size
    return out


def _provider_values(col: dict[str, Any], layout: list[int]) -> list[Any]:
    with ExitStack() as stage:
        stream = open_provider_stream(
            with_table(col, "t"),
            _ctx(col),
            None,
            label="t.v",
            ledger=GenerationBudgetLedger(ceiling_bytes=None),
            stage=stage,
        )
        return _batches(stream, layout)


@pytest.mark.parametrize("name", FAKER_NAMES)
@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_faker_type_stream_equals_the_word_oracle_over_any_layout(
    name: str, layout: list[int]
) -> None:
    col, _ = ADMITTED[name]
    assert _batches(_faker_stream(col), layout) == _oracle(col, sum(layout))


@pytest.mark.parametrize("name", [n for n in ADMITTED if n not in FAKER_NAMES])
@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_provider_stream_equals_the_word_oracle_over_any_layout(
    name: str, layout: list[int]
) -> None:
    col, _ = ADMITTED[name]
    assert _provider_values(col, layout) == _oracle(col, sum(layout))


@pytest.mark.parametrize("name", FAKER_NAMES)
def test_batches_drawn_out_of_order_give_the_same_column(name: str) -> None:
    col, _ = ADMITTED[name]
    stream = _faker_stream(col)
    tail = stream.next_batch(100, 20)
    head = stream.next_batch(0, 100)
    assert head + tail == _oracle(col, ROWS)


def test_a_numeric_faker_type_column_hands_over_int64_and_the_same_values() -> None:
    col, _ = ADMITTED["faker_random_int_args"]
    arr = _faker_stream(col, numeric=True).next_array(0, ROWS)
    assert arr.type == pa.int64()
    assert [str(v) for v in arr.to_pylist()] == _oracle(col, ROWS)
    assert _faker_stream(col).next_array(0, ROWS).type == pa.string()


@pytest.mark.parametrize("name", list(ADMITTED))
@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_and_the_whole_table_draw_give_one_column(
    name: str, layout: list[int]
) -> None:
    col, dtype = ADMITTED[name]
    cfg = fx.config([fx.table("t", ROWS, [col])])
    streamed = run_resident(cfg, partition_from_cuts({"t": list(accumulate(layout))[:-1]}))["t"]
    config, kwargs = _parts(col)
    whole = _generate_tables_from_config(config, **kwargs)["t"]
    assert streamed.schema.field("v").type == dtype
    assert whole.schema.field("v").type == dtype
    # The run derives its own column key, so the oracle's context is not the run's: compare
    # layouts with each other and with the whole-table draw.
    one = run_resident(cfg, partition_from_cuts({"t": []}))["t"]
    assert ipc_bytes(streamed) == ipc_bytes(one) == ipc_bytes(whole)


WINDOWS = ((0, 1), (0, 120), (5, 40), (37, 83), (100, 20), (119, 1))


# Only uuid4 is admitted to the window route (random_int and random_element have no payload bound).
@pytest.mark.parametrize("name", ["faker_uuid4"])
def test_a_window_read_gives_the_rows_of_the_whole_table_draw(name: str) -> None:
    col, _ = ADMITTED[name]
    plan = plan_of(fx.config([fx.table("t", ROWS, [col])]))
    whole = _plan_entry.generate_tables(plan)["t"].column("v").to_pylist()
    for offset, count in WINDOWS:
        got = generate_rows(plan, table="t", offset=offset, count=count, seed=20261016)
        assert got.table.column("v").to_pylist() == whole[offset : offset + count]


def test_the_new_stream_is_not_the_per_row_faker_draw() -> None:
    col, _ = ADMITTED["faker_uuid4"]
    per_row = cs.PerRowFakerStream(with_table(col, "t"), _ctx(col), 11, None, None)
    assert per_row.next_batch(0, 20) != _faker_stream(col).next_batch(0, 20)


@pytest.mark.parametrize("name", ["faker_uuid4", "provider_uuid"])
def test_every_uuid_is_a_version_4_string(name: str) -> None:
    col, _ = ADMITTED[name]
    values = _oracle(col, ROWS)
    for text in values:
        assert uuid.UUID(text).version == 4
    assert len(set(values)) == ROWS


def test_values_stay_inside_their_range_and_element_set() -> None:
    ints = _faker_stream(ADMITTED["faker_random_int_args"][0]).next_batch(0, 500)
    assert {int(v) for v in ints} <= set(range(-20, 1001, 7))
    assert len({int(v) for v in ints}) > 50
    picks = _faker_stream(ADMITTED["faker_random_element_int"][0]).next_batch(0, 500)
    assert set(picks) == {"1", "2", "3"}


# E12: shapes outside the contract keep today's per-row path.
E12: dict[str, dict[str, Any]] = {
    "uuid4_cast_none": _faker("uuid4", cast_to=None),
    "uuid4_cast_bytes": _faker("uuid4", cast_to="bytes"),
    "uuid4_extra_kwarg": _faker("uuid4", other=1),
    "int_float_bound": _faker("random_int", min=1.5),
    "int_bool_bound": _faker("random_int", max=True),
    "int_text_bound": _faker("random_int", step="5"),
    "int_unknown_kwarg": _faker("random_int", digits=3),
    "int_max_below_min": _faker("random_int", min=9, max=3),
    "int_top_past_int64": _faker("random_int", min=0, max=2**63, step=1),
    "element_dict": _faker("random_element", elements=OrderedDict([("a", 0.5), ("b", 0.5)])),
    "element_empty": _faker("random_element", elements=[]),
    "element_text": _faker("random_element", elements="abc"),
    "element_mixed": _faker("random_element", elements=[1, "a"]),
    "element_nested": _faker("random_element", elements=[[1], [2]]),
    "unique": {**_faker("random_int"), "unique": True},
    "uuid_alias_name": _faker("uuid"),
}


@pytest.mark.parametrize("name", list(E12))
def test_a_shape_outside_the_contract_stays_per_row(name: str) -> None:
    col = E12[name]
    assert open_faker_type_stream(col, _ctx(col), numeric=False, provider_snapshot=None) is None


def test_a_custom_provider_that_claims_the_name_stays_per_row() -> None:
    col, _ = ADMITTED["faker_random_int"]
    snapshot = {"random_int": lambda fake: "custom"}
    assert open_faker_type_stream(col, _ctx(col), numeric=False, provider_snapshot=snapshot) is None


@pytest.mark.parametrize("name", ["uuid4_cast_none", "unique"])
def test_a_per_row_cell_keeps_the_per_row_bytes_and_schema(name: str) -> None:
    col = E12[name]
    config, kwargs = _parts(col, rows=30)
    streamed = run_generation(config, batch_rows=7, legacy_kwargs=kwargs).tables
    assert streamed is not None
    whole = _generate_tables_from_config(config, **kwargs)["t"]
    ctx = _ctx(col)
    per_row = cs.PerRowFakerStream(with_table(col, "t"), ctx, 11, None, None)
    assert streamed["t"].schema.field("v").type == whole.schema.field("v").type
    assert streamed["t"].column("v").to_pylist() == whole.column("v").to_pylist()
    assert len(per_row.next_batch(0, 3)) == 3


# Committed vectors (AT-10): the first three values of each admitted shape under the pinned
# test context. A change to the word stream, the formatter or the per-value word count moves them.
GOLDEN: dict[str, list[str]] = {
    "faker_uuid4": [
        "d7042c83-2132-4b70-a6ed-80f575d0e28b",
        "121fc214-9327-4f20-a9f0-fc3e96c2aa0b",
        "f4452569-e1ea-48e4-a061-09f8d2fcc896",
    ],
    "faker_random_int": ["7899", "818", "8749"],
    "faker_random_int_args": ["701", "652", "344"],
    "faker_random_element_text": ["x", "y", "y"],
    "faker_random_element_int": ["2", "1", "2"],
    "faker_random_element_default": ["a", "a", "c"],
    "provider_uuid": [
        "af0db100-778e-4d39-8c76-83f0c5af7d42",
        "76f4203d-369b-4289-8114-6a9ba13bdd02",
        "d259207d-ed7e-47e8-9091-2ce7aeb27616",
    ],
    "provider_random_int_range": ["5115", "9226", "5706"],
    "provider_random_choice": ["b", "c", "b"],
}


@pytest.mark.parametrize("name", list(GOLDEN))
def test_the_first_values_match_the_committed_vector(name: str) -> None:
    col, _ = ADMITTED[name]
    got = (
        _faker_stream(col).next_batch(0, 3)
        if col["type"] == "faker"
        else _provider_values(col, [3])
    )
    assert got == GOLDEN[name]


# A registered callback owns the provider: the computed path must not bypass it.
@pytest.mark.parametrize("provider", ["uuid", "random_int_range", "random_choice"])
def test_a_registered_provider_callback_is_called_on_both_routes(provider: str) -> None:
    from decoy_engine.providers_v2 import register_faker_provider_v2
    from decoy_engine.providers_v2._faker_adapter import _unregister_faker_provider_v2

    register_faker_provider_v2(provider, lambda fake: "custom")
    try:
        config, kwargs = _parts(_provider(provider), rows=30)
        whole = _generate_tables_from_config(config, **kwargs)["t"]
        assert set(whole.column("v").to_pylist()) == {"custom"}
        for batch in (1, 7, 30):
            result = run_generation(config, batch_rows=batch, legacy_kwargs=kwargs)
            assert result.tables is not None
            assert set(result.tables["t"].column("v").to_pylist()) == {"custom"}
    finally:
        _unregister_faker_provider_v2(provider)


@pytest.mark.parametrize("faker_type", ["uuid4", "random_int", "random_element"])
def test_a_registered_faker_type_callback_is_called_on_both_routes(faker_type: str) -> None:
    from decoy_engine.internal.faker_setup import (
        register_faker_provider,
        unregister_faker_provider,
    )

    register_faker_provider(faker_type, lambda fake: "custom")
    try:
        config, kwargs = _parts(_faker(faker_type), rows=30)
        whole = _generate_tables_from_config(config, **kwargs)["t"]
        assert set(whole.column("v").to_pylist()) == {"custom"}
        result = run_generation(config, batch_rows=7, legacy_kwargs=kwargs)
        assert result.tables is not None
        assert set(result.tables["t"].column("v").to_pylist()) == {"custom"}
    finally:
        unregister_faker_provider(faker_type)
