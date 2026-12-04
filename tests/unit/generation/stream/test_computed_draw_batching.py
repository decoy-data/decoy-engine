"""GEN-NONFAKER-DRAWS S3: a whole-table computed draw splits into bounded physical batches.

A 36-byte uuid column passes the 32-bit Arrow string offset at 59,652,324 rows, so the whole-table
route draws in batches of `_DRAW_BATCH_ROWS`. The bound is patched small here: a split draw must
equal the unsplit one and the formatter must run once per batch.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.generation.stream import _computed_draw as cd
from decoy_engine.generation.stream._computed_draw import (
    ComputedDrawStream,
    computed_provider_stream,
    open_faker_type_stream,
)
from decoy_engine.generators.derivation import GenDeriveContext, with_table
from tests.parity import _f0_fixtures as fx

ROWS = 23
BOUND = 5

CASES: dict[str, dict[str, Any]] = {
    "uuid": {"name": "v", "type": "provider", "provider": "uuid"},
    "random_int_range": {
        "name": "v",
        "type": "faker",
        "faker_type": "random_int",
        "faker_kwargs": {"min": -20, "max": 1000, "step": 7},
    },
    "random_choice": {
        "name": "v",
        "type": "faker",
        "faker_type": "random_element",
        "faker_kwargs": {"elements": ["x", "y", "z"]},
    },
}


def _stream(raw: dict[str, Any]) -> ComputedDrawStream:
    col = with_table(raw, "t")
    ctx = GenDeriveContext.for_column(
        derive_key=fx.pinned_derive_key, column_config=col, fallback_seed=7
    )
    if col["type"] == "provider":
        return computed_provider_stream(col, ctx)
    found = open_faker_type_stream(col, ctx, numeric=False, provider_snapshot=None)
    assert found is not None
    return found


@pytest.mark.parametrize("case", CASES)
def test_split_draw_equals_unsplit_draw(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    whole = _stream(CASES[case]).next_batch(0, ROWS)
    monkeypatch.setattr(cd, "_DRAW_BATCH_ROWS", BOUND, raising=False)
    split = _stream(CASES[case]).next_batch(0, ROWS)
    assert split == whole
    assert len(split) == ROWS


def test_split_draw_keeps_absolute_offsets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cd, "_DRAW_BATCH_ROWS", BOUND, raising=False)
    s = _stream(CASES["uuid"])
    assert s.next_batch(3, ROWS) == _stream(CASES["uuid"]).next_batch(0, ROWS + 3)[3:]


def test_uuid_formatter_runs_once_per_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = cd.uuid_from_bits

    def counting(bits: Any) -> Any:
        calls.append(len(bits))
        return real(bits)

    monkeypatch.setattr(cd, "uuid_from_bits", counting)
    monkeypatch.setattr(cd, "_DRAW_BATCH_ROWS", BOUND, raising=False)
    _stream(CASES["uuid"]).next_batch(0, ROWS)
    assert calls == [5, 5, 5, 5, 3]


def test_bound_stays_under_the_string_offset_limit() -> None:
    assert cd._DRAW_BATCH_ROWS * 36 < 2**31
