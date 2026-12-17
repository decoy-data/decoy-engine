"""Full-frame pricing charges the integers the adapter rereads, no more and no fewer.

The full-frame adapter rereads only the integers `lossless.for_table` selects. Pricing takes the
same selection through the one `exact_int_targets` selector. Each case sets the kill ceiling
between the input-only bound and the input-plus-reread bound, so a wrong selection flips the
verdict in one direction or the other.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import _fk_keys
from decoy_engine.execution._fk_keys import LosslessInts
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline import lazy_spec, lower_bound_bytes, resident_spec
from decoy_engine.profile import LazySource

ROWS = 400
REREAD = ROWS * 9  # int64 values plus a one-byte mask


def _table(*, nulls: bool) -> pa.Table:
    values = [None if nulls and i % 5 == 0 else i for i in range(ROWS)]
    return pa.table({"n": pa.array(values, pa.int64()), "pad": pa.array(["x"] * ROWS)})


def _ctx(source: object, selected: set[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    lossless = LosslessInts({"t": frozenset(selected)}, {})
    monkeypatch.setattr(_fk_keys, "lossless_int_columns", lambda *a, **k: lossless)
    return SimpleNamespace(caller_sources={"t": source}, plan=None, registry=None, graph=None)


def _verdict(specs: tuple[Any, ...], kill: int) -> str:
    facts = rf.ResidentFitFacts(
        table_count=1,
        lower_bound_bytes=lower_bound_bytes(specs),
        static_estimate_bytes=None,
        risk_columns=False,
        kill_ceiling_bytes=kill,
        complete=False,
    )
    return rf.resident_fit_verdict(facts).verdict


def _between(input_only: int) -> int:
    """A ceiling above the input-only bound and below the input-plus-reread bound."""
    return input_only + REREAD - 1


def test_an_unselected_nullable_integer_is_not_priced_and_does_not_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = _table(nulls=True)
    priced = rf._priced_tables(_ctx(table, set(), monkeypatch), ("t",))
    input_only = lower_bound_bytes([resident_spec(table)])
    assert lower_bound_bytes(priced.specs) == input_only
    assert _verdict(priced.specs, _between(input_only)) != rf.INSUFFICIENT


def test_a_selected_null_free_integer_is_priced_and_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = _table(nulls=False)
    priced = rf._priced_tables(_ctx(table, {"n"}, monkeypatch), ("t",))
    input_only = lower_bound_bytes([resident_spec(table)])
    assert lower_bound_bytes(priced.specs) == input_only + REREAD
    assert _verdict(priced.specs, _between(input_only)) == rf.INSUFFICIENT


@pytest.mark.parametrize(("selected", "expect"), [({"n"}, True), (set(), False)])
def test_a_lazy_full_frame_table_is_priced_from_its_selected_integers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selected: set[str], expect: bool
) -> None:
    table = _table(nulls=False)
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    lazy = LazySource(path)
    facts = lazy.footer_facts()
    input_only = lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema)])
    priced = rf._priced_tables(_ctx(lazy, selected, monkeypatch), ("t",))
    refused = _verdict(priced.specs, _between(input_only)) == rf.INSUFFICIENT
    assert refused is expect
