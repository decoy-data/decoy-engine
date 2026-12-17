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


def _ctx(
    source: object,
    selected: set[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    cast: bool = False,
    lazy: bool = False,
    subset: bool = False,
    kind: str = "mask",
    loader: object = None,
    prepared: bool = False,
) -> Any:
    """A run context; each flag adds one pending operation that changes the converted shape."""
    lossless = LosslessInts({"t": frozenset(selected)}, {})
    monkeypatch.setattr(_fk_keys, "lossless_int_columns", lambda *a, **k: lossless)
    declared = SimpleNamespace(columns=(SimpleNamespace(table="t", column="v"),)) if cast else None
    return SimpleNamespace(
        caller_sources={"t": source},
        plan=SimpleNamespace(declared_casting=declared),
        registry=None,
        graph=None,
        table_kinds={"t": kind},
        config={"subset": {"t": 1}} if subset else {},
        prepared=SimpleNamespace(
            lazy=frozenset({"t"}) if lazy else frozenset(),
            prepared=frozenset({"t"}) if prepared else frozenset(),
        ),
        source_loader=loader,
    )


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


def test_a_pending_cast_keeps_the_input_charge_and_does_not_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sibling declared column can quarantine rows before the reread, so the reread is unproven."""
    table = _table(nulls=False)
    input_only = lower_bound_bytes([resident_spec(table)])
    ceiling = _between(input_only)
    cast = rf._priced_tables(_ctx(table, {"n"}, monkeypatch, cast=True), ("t",))
    assert lower_bound_bytes(cast.specs) == input_only
    assert _verdict(cast.specs, ceiling) != rf.INSUFFICIENT
    plain = rf._priced_tables(_ctx(table, {"n"}, monkeypatch), ("t",))
    assert _verdict(plain.specs, ceiling) == rf.INSUFFICIENT


@pytest.mark.parametrize(
    "pending",
    [
        {"lazy": True},
        {"subset": True},
        {"kind": "generate"},
        {"loader": object()},
    ],
    ids=["pending-transform", "subset", "not-a-mask-table", "loader-unprepared"],
)
def test_every_unproven_shape_charges_no_reread(
    monkeypatch: pytest.MonkeyPatch, pending: dict[str, Any]
) -> None:
    table = _table(nulls=False)
    input_only = lower_bound_bytes([resident_spec(table)])
    ctx = _ctx(table, {"n"}, monkeypatch, **pending)
    assert not rf.conversion_shape_proven(ctx, "t")
    priced = rf._priced_tables(ctx, ("t",))
    assert lower_bound_bytes(priced.specs) == input_only
    assert _verdict(priced.specs, _between(input_only)) != rf.INSUFFICIENT


def test_a_loader_prepared_table_is_proven(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(_table(nulls=False), {"n"}, monkeypatch, loader=object(), prepared=True)
    assert rf.conversion_shape_proven(ctx, "t")


@pytest.mark.parametrize("cast", [True, False])
def test_a_lazy_full_frame_table_with_a_pending_cast_is_not_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cast: bool
) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(_table(nulls=False), path)
    lazy = LazySource(path)
    facts = lazy.footer_facts()
    input_only = lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema)])
    priced = rf._priced_tables(_ctx(lazy, {"n"}, monkeypatch, cast=cast), ("t",))
    refused = _verdict(priced.specs, _between(input_only)) == rf.INSUFFICIENT
    assert refused is (not cast)
