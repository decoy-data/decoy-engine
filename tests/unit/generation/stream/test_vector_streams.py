"""GEN-VECTOR-STREAMS S1: sequence, constant and distribution hand the assembler Arrow arrays.

The output bytes must not change. `GOLDEN` was captured on engine `origin/main` `f388ed82e`
before any stream change: the Arrow IPC stream of the resident table (every buffer) and of the
table read back from the bounded Parquet sink, per config case.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.generation import _column_streams as cs
from decoy_engine.generation import _synthesize_derived as sd
from decoy_engine.generation.kinds import ConstantStream, ParametricStream, _mt_replay
from decoy_engine.generation.kinds import _constant as ck
from decoy_engine.generators.derivation import GenDeriveContext, with_table
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import run_resident, run_streamed
from tests.unit.generation.stream._gvs3_cfg import at8_config
from tests.unit.generation.stream._support import ipc_bytes
from tests.unit.generation.stream._vector_golden import GOLDEN

_BIG = 2**64 - 1
_NULLS = (0.0, 0.3, 1.0)


def _cols() -> dict[str, dict[str, Any]]:
    return {
        "seq_num": {"type": "sequence", "start": 5, "step": 3},
        "seq_neg_num": {"type": "sequence", "start": 50, "step": -4},
        "seq_text": {"type": "sequence", "start": 1, "prefix": "A", "suffix": "z"},
        "seq_pad_neg": {
            "type": "sequence",
            "start": -50,
            "step": 7,
            "pad_length": 6,
            "prefix": "N",
            "suffix": "!",
        },
        "seq_pad_short": {"type": "sequence", "start": 100000, "pad_length": 3, "prefix": "P"},
        "seq_pad_only": {"type": "sequence", "start": -3, "pad_length": 4},
        "const_int": {"type": "constant", "value": 7},
        "const_str": {"type": "constant", "value": "abc"},
        "const_float": {"type": "constant", "value": 1.5},
        "const_bool": {"type": "constant", "value": True},
        "const_none": {"type": "constant", "value": None},
        "uniform": {"type": "distribution", "family": "uniform", "low": 0, "high": 10},
        "uniform_clip": {
            "type": "distribution",
            "family": "uniform",
            "low": 0,
            "high": 10,
            "min": 2,
            "max": 8,
        },
    }


def _config(name: str, rows: int, null_probability: float) -> dict[str, Any]:
    col = {"name": "v", **_cols()[name]}
    if null_probability:
        col["null_probability"] = null_probability
    return fx.config([fx.table("t", rows, [col])])


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digests(name: str, rows: int, p: float, tmp: Path) -> tuple[str, str]:
    cfg = _config(name, rows, p)
    resident = _sha(ipc_bytes(run_resident(cfg, batch_rows=4096)["t"]))
    _, tables = run_streamed(cfg, tmp, batch_rows=4096)
    return resident, _sha(ipc_bytes(tables["t"]))


CASES = [(n, r, p) for n in _cols() for r in (1, 7, 10_001) for p in _NULLS]


@pytest.mark.parametrize(("name", "rows", "p"), CASES)
def test_output_equals_the_pre_vector_golden(
    name: str, rows: int, p: float, tmp_path: Path
) -> None:
    assert digests(name, rows, p, tmp_path) == GOLDEN[f"{name}|{rows}|{p}"]


def _ctx(col: dict[str, Any]) -> GenDeriveContext:
    return GenDeriveContext.for_column(
        derive_key=fx.pinned_derive_key, column_config=with_table(col, "t"), fallback_seed=11
    )


def _stream(name: str, rows: int) -> Any:
    col = {"name": "v", "table": "t", **_cols()[name]}
    if col["type"] == "sequence":
        plain = not (col.get("prefix") or col.get("suffix") or col.get("pad_length"))
        return cs.SequenceStream(col, numeric=plain, rows=rows)
    if col["type"] == "constant":
        return ConstantStream(col)
    return ParametricStream(col, _ctx(col))


_STREAM_NAMES = list(_cols())
_LAYOUTS = ([7, 4096, 3, 4], [0, 110], [1] * 10 + [100], [110])


def _arr_bytes(arr: pa.Array) -> bytes:
    return ipc_bytes(pa.table({"v": arr}))


@pytest.mark.parametrize("name", _STREAM_NAMES)
@pytest.mark.parametrize("layout", _LAYOUTS)
def test_next_array_equals_the_list_path_over_any_layout(name: str, layout: list[int]) -> None:
    total = sum(layout)
    listed, arrayed = _stream(name, total), _stream(name, total)
    assert cs.supports_array(arrayed)
    offset = 0
    pieces: list[pa.Array] = []
    values: list[Any] = []
    for size in layout:
        pieces.append(arrayed.next_array(offset, size))
        values.extend(listed.next_batch(offset, size))
        offset += size
    got = pa.concat_arrays(pieces)
    want = pa.array(values, type=got.type)
    assert _arr_bytes(got) == _arr_bytes(want)


@pytest.mark.parametrize("name", _STREAM_NAMES)
def test_arrays_and_lists_can_be_mixed_on_one_stream(name: str) -> None:
    mixed, plain = _stream(name, 30), _stream(name, 30)
    out: list[Any] = []
    out.extend(mixed.next_array(0, 7).to_pylist())
    out.extend(mixed.next_batch(7, 11))
    out.extend(mixed.next_array(18, 12).to_pylist())
    assert out == plain.next_batch(0, 30)


@pytest.mark.parametrize(
    ("start", "step", "rows"),
    [
        (-(2**63), _BIG, 2),
        (2**63 - 1, -_BIG, 2),
        (0, _BIG * 2, 1),
        (-(2**63), 1, 5),
        (2**63 - 5, 1, 5),
    ],
)
@pytest.mark.parametrize("text", [False, True])
def test_sequence_overflow_cells_use_the_vector_form(
    start: int, step: int, rows: int, text: bool
) -> None:
    col: dict[str, Any] = {"name": "v", "table": "t", "type": "sequence"}
    col.update(start=start, step=step, **({"prefix": "S"} if text else {}))
    arrayed = cs.SequenceStream(col, numeric=not text, rows=rows)
    listed = cs.SequenceStream(col, numeric=not text, rows=rows)
    assert arrayed.supports_array is True
    got = arrayed.next_array(0, rows)
    assert got.to_pylist() == listed.next_batch(0, rows)
    assert got.type == (pa.string() if text else pa.int64())


def test_sequence_whose_last_value_passes_int64_stays_on_the_list_path() -> None:
    col = {"name": "v", "table": "t", "type": "sequence", "start": 2**63 - 2, "prefix": "S"}
    stream = cs.SequenceStream(col, numeric=False, rows=5)
    assert stream.supports_array is False
    assert stream.next_batch(0, 5)[-1] == "S9223372036854775810"


def test_sequence_read_past_the_planned_rows_takes_the_list_values() -> None:
    col = {"name": "v", "table": "t", "type": "sequence", "start": 2**63 - 2, "prefix": "S"}
    stream = cs.SequenceStream(col, numeric=False, rows=2)
    assert stream.supports_array is True
    assert stream.next_array(0, 4).to_pylist() == [
        "S9223372036854775806",
        "S9223372036854775807",
        "S9223372036854775808",
        "S9223372036854775809",
    ]


def test_sequence_without_rows_has_no_array_path() -> None:
    col = {"name": "v", "table": "t", "type": "sequence"}
    assert cs.SequenceStream(col, numeric=True).supports_array is False
    assert cs.SequenceStream(col).supports_array is False


@pytest.mark.parametrize("name", ["seq_num", "seq_pad_neg", "const_int", "const_none", "uniform"])
def test_zero_size_gives_an_empty_array_and_no_state_change(name: str) -> None:
    a, b = _stream(name, 10), _stream(name, 10)
    assert len(a.next_array(0, 0)) == 0
    assert a.next_array(0, 10).to_pylist() == b.next_batch(0, 10)


def test_constant_outside_int64_keeps_the_list_path() -> None:
    assert (
        cs.supports_array(ConstantStream({"name": "v", "type": "constant", "value": 2**70}))
        is False
    )
    assert (
        cs.supports_array(ConstantStream({"name": "v", "type": "constant", "value": "x"})) is True
    )


def test_long_string_constant_keeps_the_list_path_ahead_of_the_mask() -> None:
    """`pa.repeat` would write rows x len bytes before the mask; the list path masks references."""
    limit = ck.VECTOR_MAX_STRING_BYTES

    def col(value: str) -> dict[str, Any]:
        return {"name": "v", "table": "t", "type": "constant", "value": value}

    assert cs.supports_array(ConstantStream(col("x" * limit))) is True
    assert cs.supports_array(ConstantStream(col("\u00e9" * (limit // 2)))) is True
    assert cs.supports_array(ConstantStream(col("x" * (limit + 1)))) is False
    assert cs.supports_array(ConstantStream(col("\u00e9" * (limit // 2 + 1)))) is False
    # The mask wrapper follows the inner stream, so a masked long constant stays on lists too.
    masked = cs.NullMaskedStream(ConstantStream(col("x" * (limit + 1))), _ctx(col("x")), 1.0)
    assert cs.supports_array(masked) is False
    # A masked constant at the width limit stays on lists too: 1 KiB x 2,097,152 rows passes 2 GiB.
    for value in ("x" * limit, "US"):
        assert cs.supports_array(ConstantStream(col(value))) is True
        wrapped = cs.NullMaskedStream(ConstantStream(col(value)), _ctx(col("x")), 0.25)
        assert cs.supports_array(wrapped) is False
    # 32 KiB x 65,536 rows x p=1 is 65,536 nulls from references, with no repeated bytes.
    huge = ConstantStream(col("x" * 32768))
    got = cs.NullMaskedStream(huge, _ctx(col("x")), 1.0).next_batch(0, 65536)
    assert got == [None] * 65536


@pytest.mark.parametrize("name", _STREAM_NAMES)
def test_assembler_takes_the_array_path(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no cast, collector or sibling reader the column is drawn through `next_array` only."""
    cls = type(_stream(name, 10))
    calls: list[str] = []
    real_array, real_batch = cls.next_array, cls.next_batch

    def spy_array(self: Any, offset: int, size: int) -> Any:
        calls.append("array")
        return real_array(self, offset, size)

    def spy_batch(self: Any, offset: int, size: int) -> Any:
        calls.append("batch")
        return real_batch(self, offset, size)

    monkeypatch.setattr(cls, "next_array", spy_array)
    monkeypatch.setattr(cls, "next_batch", spy_batch)
    run_resident(_config(name, 50, 0.0), batch_rows=20)
    assert calls
    assert set(calls) == {"array"}


# GEN-VECTOR-STREAMS S2-lite: reference `random` replays CPython `choice` in chunks.

_PARENT = [f"K{i:05d}" for i in range(1000)]


def _ref_stream(
    distribution: str = "random",
    vals: list[Any] | None = None,
    weights: list[float] | None = None,
) -> cs.ReferenceStream:
    col: dict[str, Any] = {"name": "v", "table": "t", "type": "reference"}
    col["distribution"] = distribution
    if weights is not None:
        col["weights"] = weights
    pool = _PARENT if vals is None else vals
    return cs.ReferenceStream(col, _ctx(col), pool, rows=100_000)


def _per_row_choice(stream: cs.ReferenceStream, vals: list[Any], size: int) -> list[Any]:
    """Today's loop, written out: one `choice` per row on the stream's own generator."""
    return [stream._rng.choice(vals) for _ in range(size)]


@pytest.mark.parametrize("size", [0, 1, 4095, 4096, 4097, 9000])
def test_reference_random_equals_per_row_choice_and_state(size: int) -> None:
    stream, twin = _ref_stream(), _ref_stream()
    assert stream._replay
    assert stream.next_batch(0, size) == _per_row_choice(twin, _PARENT, size)
    assert stream._rng.getstate() == twin._rng.getstate()


def test_reference_random_is_independent_of_the_batch_split() -> None:
    whole, split = _ref_stream(), _ref_stream()
    pieces: list[Any] = []
    offset = 0
    for size in (4095, 1, 4096, 3, 5000):
        pieces.extend(split.next_batch(offset, size))
        offset += size
    assert pieces == whole.next_batch(0, offset)
    assert split._rng.getstate() == whole._rng.getstate()


def test_reference_random_over_a_power_of_two_pool_plus_one() -> None:
    vals = list(range(2**10 + 1))
    stream, twin = _ref_stream(vals=vals), _ref_stream(vals=vals)
    assert stream.next_batch(0, 9000) == _per_row_choice(twin, vals, 9000)
    assert stream._rng.getstate() == twin._rng.getstate()


def test_reference_random_keeps_duplicates_and_nulls_in_the_pool() -> None:
    vals: list[Any] = ["a", None, "a", "b", None]
    stream, twin = _ref_stream(vals=vals), _ref_stream(vals=vals)
    assert stream.next_batch(0, 300) == _per_row_choice(twin, vals, 300)


def _reference_config(rows: int, null_probability: float) -> dict[str, Any]:
    child: dict[str, Any] = {
        "name": "r",
        "type": "reference",
        "reference_table": "p",
        "reference_column": "k",
        "distribution": "random",
    }
    if null_probability:
        child["null_probability"] = null_probability
    return fx.config(
        [
            fx.table("c", rows, [child]),
            fx.table("p", 50, [{"name": "k", "type": "sequence", "start": 1}]),
        ]
    )


def _run(cfg: dict[str, Any], tmp: Path) -> tuple[bytes, bytes]:
    resident = ipc_bytes(run_resident(cfg, batch_rows=4096)["c"])
    _, tables = run_streamed(cfg, tmp, batch_rows=4096)
    return resident, ipc_bytes(tables["c"])


@pytest.mark.parametrize("rows", [1, 4095, 4096, 4097, 10_001])
@pytest.mark.parametrize("p", _NULLS)
def test_reference_random_output_equals_the_fallback_over_the_pipeline(
    rows: int, p: float, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _reference_config(rows, p)
    replayed = _run(cfg, tmp_path / "on")
    monkeypatch.setattr(_mt_replay, "_replay_ok_override", False)
    assert _run(cfg, tmp_path / "off") == replayed


def test_a_failed_self_test_keeps_todays_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_mt_replay, "_replay_ok_override", False)
    stream, twin = _ref_stream(), _ref_stream()
    assert not stream._replay
    assert stream.next_batch(0, 50) == _per_row_choice(twin, _PARENT, 50)


def test_a_pool_of_2_pow_32_keys_keeps_todays_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cs, "_REPLAY_POOL_LIMIT", len(_PARENT))
    assert not _ref_stream()._replay
    monkeypatch.setattr(cs, "_REPLAY_POOL_LIMIT", len(_PARENT) + 1)
    assert _ref_stream()._replay


def test_an_empty_pool_gives_nulls_and_draws_nothing() -> None:
    stream = _ref_stream(vals=[])
    before = stream._rng.getstate()
    assert not stream._replay
    assert stream.next_batch(0, 5) == [None] * 5
    assert stream._rng.getstate() == before


@pytest.mark.parametrize(
    ("distribution", "weights"),
    [
        ("weighted", [float(i + 1) for i in range(len(_PARENT))]),
        ("weighted", None),
        ("sequential", None),
    ],
)
def test_other_reference_kinds_never_replay(
    distribution: str, weights: list[float] | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def spy(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("replay_randbelow called")

    monkeypatch.setattr(cs, "replay_choice", spy)
    stream = _ref_stream(distribution, weights=weights)
    assert not stream._replay
    assert len(stream.next_batch(0, 100)) == 100


@pytest.mark.parametrize("kind", ["categorical", "lookup", "sequence", "constant"])
def test_other_stream_kinds_never_call_the_replay(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def spy(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("replay called")

    monkeypatch.setattr(cs, "replay_choice", spy)
    monkeypatch.setattr(_mt_replay, "replay_randbelow", spy)
    cols = {
        "categorical": {"type": "categorical", "categories": ["a", "b", "c"]},
        "lookup": {"type": "categorical", "categories": ["a", "b"], "weights": [1, 3]},
        "sequence": {"type": "sequence", "start": 1},
        "constant": {"type": "constant", "value": 1},
    }
    cfg = fx.config([fx.table("t", 5000, [{"name": "v", **cols[kind]}])])
    assert run_resident(cfg, batch_rows=4096)["t"].num_rows == 5000


def test_the_ledger_is_the_same_with_and_without_the_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.generation import _streamed
    from decoy_engine.generation._budget_ledger import GenerationBudgetLedger
    from tests.parity._fr0_support import prepared_config

    def run() -> tuple[list[tuple[str, int]], int]:
        ledger = GenerationBudgetLedger(1 << 40)
        _streamed.run_generation(
            prepared_config(_reference_config(9000, 0.3)), ledger=ledger, batch_rows=4096
        )
        return list(ledger.events), ledger.peak_bytes

    on = run()
    monkeypatch.setattr(_mt_replay, "_replay_ok_override", False)
    assert run() == on


# GEN-VECTOR-STREAMS S3: `weighted` and `sequential` reference draws are batched.


def test_stream_and_whole_table_share_one_draw(monkeypatch: pytest.MonkeyPatch) -> None:
    real = cs.draw_reference_keys
    calls: list[str] = []

    def spy_stream(*args: Any) -> Any:
        calls.append("stream")
        return real(*args)

    def spy_whole(*args: Any) -> Any:
        calls.append("whole")
        return real(*args)

    monkeypatch.setattr(cs, "draw_reference_keys", spy_stream)
    monkeypatch.setattr(sd, "draw_reference_keys", spy_whole)
    weights = [float(i + 1) for i in range(len(_PARENT))]
    assert len(_ref_stream("weighted", weights=weights).next_batch(0, 10)) == 10
    col = with_table(
        {
            "name": "v",
            "type": "reference",
            "reference_table": "p",
            "reference_column": "k",
            "distribution": "weighted",
            "weights": weights,
        },
        "t",
    )
    assert len(sd._reference(col, 10, 3, None, {"p": pa.table({"k": _PARENT})})) == 10
    assert calls == ["stream", "whole"]


# SHA-256 of the Arrow IPC bytes of the read-back child table, captured on the S2-lite head
# `b8f0c050c` before this slice changed any code: (batch_rows, resident, streamed).
_AT8 = {
    4096: (
        "a01bdde12b78055b0e0cd3764113810fe543f3ae988fda2ff32de880195e7d4a",
        "a01bdde12b78055b0e0cd3764113810fe543f3ae988fda2ff32de880195e7d4a",
    ),
    9000: (
        "a01bdde12b78055b0e0cd3764113810fe543f3ae988fda2ff32de880195e7d4a",
        "a01bdde12b78055b0e0cd3764113810fe543f3ae988fda2ff32de880195e7d4a",
    ),
}


@pytest.mark.parametrize("batch_rows", [4096, 9000])
def test_reference_weighted_and_sequential_pipeline_parity(batch_rows: int, tmp_path: Path) -> None:
    cfg = at8_config()
    resident = _sha(ipc_bytes(run_resident(cfg, batch_rows=batch_rows)["c"]))
    _, tables = run_streamed(cfg, tmp_path / "out", batch_rows=batch_rows)
    assert (resident, _sha(ipc_bytes(tables["c"]))) == _AT8[batch_rows]
