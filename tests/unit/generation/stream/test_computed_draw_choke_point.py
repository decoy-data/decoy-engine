"""GEN-NONFAKER-DRAWS S3: every formatter call of a computed draw goes through `_chunks`.

One byte bound (`_DRAW_BATCH_BYTES`) caps each `uuid_from_bits`, `int_from_index` and `pc.take`
call, whichever entry point asks. The bounds are patched small here; no test builds big data.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine import reasons
from decoy_engine.generation._budget_ledger import GenerationBudgetExceeded
from decoy_engine.generation._column_streams import NullMaskedStream
from decoy_engine.generation.stream import _computed_draw as cd
from decoy_engine.generation.stream._batches import table_batches
from tests.unit.generation.stream.test_computed_draw_batching import CASES, _stream

ROWS = 23
CHUNK_BYTES = 64
LONG = {"name": "v", "type": "faker", "faker_type": "random_element"}
WIDE = {**LONG, "faker_kwargs": {"elements": ["a" * 40]}}
MIXED = {**LONG, "faker_kwargs": {"elements": ["a", "bb", "cccc"]}}


class _Spy:
    """Records the row count of every formatter call made from the draw module."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.sizes: dict[str, list[int]] = {"uuid": [], "int": [], "take": []}
        real_uuid, real_int, real_take = cd.uuid_from_bits, cd.int_from_index, pc.take
        outer = self

        def uuid(bits: Any) -> Any:
            outer.sizes["uuid"].append(len(bits))
            return real_uuid(bits)

        def ints(idx: Any, **kw: Any) -> Any:
            outer.sizes["int"].append(len(idx))
            return real_int(idx, **kw)

        class _PC:
            def __getattr__(self, name: str) -> Any:
                return getattr(pc, name)

            @staticmethod
            def take(arr: Any, index: Any) -> Any:
                outer.sizes["take"].append(len(index))
                return real_take(arr, index)

        monkeypatch.setattr(cd, "uuid_from_bits", uuid)
        monkeypatch.setattr(cd, "int_from_index", ints)
        monkeypatch.setattr(cd, "pc", _PC())

    def biggest(self) -> int:
        return max((n for v in self.sizes.values() for n in v), default=0)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("offset", [0, 3])
def test_a_byte_bound_leaves_the_values_unchanged(
    case: str, offset: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _stream(CASES[case])
    whole_batch = base.next_batch(offset, ROWS)
    whole_array = base.next_array(offset, ROWS)
    monkeypatch.setattr(cd, "_DRAW_BATCH_BYTES", CHUNK_BYTES, raising=False)
    bounded = _stream(CASES[case])
    assert bounded.next_batch(offset, ROWS) == whole_batch
    got = bounded.next_array(offset, ROWS)
    assert got.type == whole_array.type
    assert got.equals(whole_array)


def test_choice_take_rows_follow_the_widest_text(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = _Spy(monkeypatch)
    monkeypatch.setattr(cd, "_DRAW_BATCH_BYTES", 100, raising=False)
    s = _stream(WIDE)
    s.next_batch(0, ROWS)
    assert spy.sizes["take"] and max(spy.sizes["take"]) <= 2


def _paths(s: Any) -> dict[str, Any]:
    def via_table() -> Any:
        schema = pa.schema([("v", pa.string())])
        table = {"name": "t", "generate_columns": [{"name": "v", "type": "faker"}]}
        (batch,) = table_batches(table, schema, [ROWS], [s], {}, {}, [None])
        return batch.column(0)

    return {
        "batch": lambda: s.next_batch(0, ROWS),
        "array": lambda: s.next_array(0, ROWS),
        "masked": lambda: NullMaskedStream(s, s_ctx(s), 0.5).next_array(0, ROWS),
        "table": via_table,
    }


def s_ctx(s: Any) -> Any:
    from decoy_engine.generators.derivation import GenDeriveContext, with_table
    from tests.parity import _f0_fixtures as fx

    return GenDeriveContext.for_column(
        derive_key=fx.pinned_derive_key,
        column_config=with_table({"name": "v", "type": "faker"}, "t"),
        fallback_seed=7,
    )


@pytest.mark.parametrize("case", ["uuid", "random_int_range", "random_choice"])
@pytest.mark.parametrize("path", ["batch", "array", "masked", "table"])
def test_no_formatter_call_passes_the_byte_bound(
    case: str, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = _Spy(monkeypatch)
    monkeypatch.setattr(cd, "_DRAW_BATCH_BYTES", CHUNK_BYTES, raising=False)
    s = _stream(CASES[case])
    _paths(s)[path]()
    assert (
        0
        < spy.biggest()
        <= CHUNK_BYTES // {"uuid": 36, "random_int_range": 20, "random_choice": 1}[case]
    )


def test_uuid_refuses_a_total_over_the_string_limit_before_formatting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unpatched = _stream(CASES["uuid"]).next_batch(0, 3)
    spy = _Spy(monkeypatch)
    monkeypatch.setattr(cd, "_DRAW_BATCH_BYTES", 36, raising=False)  # one row per chunk
    monkeypatch.setattr(cd, "_STRING_LIMIT", 100, raising=False)  # 3 * 36 = 108 bytes
    s = _stream(CASES["uuid"])
    with pytest.raises(GenerationBudgetExceeded) as err:
        s.next_array(0, 3)
    assert err.value.code == reasons.runtime.GENERATION_BUDGET_EXCEEDED
    assert spy.sizes["uuid"] == []
    assert s.next_batch(0, 3) == unpatched


def test_choice_refusal_uses_the_exact_byte_total(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = _Spy(monkeypatch)
    s = _stream(MIXED)
    texts = s.next_batch(0, 6)
    exact = sum(len(t) for t in texts)
    monkeypatch.setattr(
        cd, "_DRAW_BATCH_BYTES", 4, raising=False
    )  # four-byte rows at most one per chunk
    monkeypatch.setattr(cd, "_STRING_LIMIT", exact, raising=False)
    assert _stream(MIXED).next_array(0, 6).to_pylist() == texts
    monkeypatch.setattr(cd, "_STRING_LIMIT", exact - 1, raising=False)
    spy.sizes["take"].clear()
    with pytest.raises(GenerationBudgetExceeded):
        _stream(MIXED).next_array(0, 6)
    assert spy.sizes["take"] == []


def test_the_byte_bound_stays_under_the_string_offset_limit() -> None:
    assert cd._DRAW_BATCH_BYTES < 2**31
