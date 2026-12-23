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
from decoy_engine.execution.pipeline import fit_bound_bytes, lazy_spec, lower_bound_bytes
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
        fit_bound_bytes=fit_bound_bytes(specs),
        static_estimate_bytes=None,
        risk_columns=False,
        kill_ceiling_bytes=kill,
        complete=False,
    )
    return rf.resident_fit_verdict(facts).verdict


def _between(input_only: int) -> int:
    """A ceiling above the input-only bound and below the input-plus-reread bound."""
    return input_only + REREAD - 1


def test_an_unselected_nullable_integer_is_priced_as_the_e8_reread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """E8 rereads every null-bearing integer, named or not, so the floor carries its copy."""
    table = _table(nulls=True)
    priced = rf._priced_tables(_ctx(table, set(), monkeypatch), ("t",))
    input_only = 0  # a caller table adds no input bytes; only its reread can be charged
    assert lower_bound_bytes(priced.specs) == input_only + REREAD
    assert _verdict(priced.specs, _between(input_only)) == rf.INSUFFICIENT


def test_a_selected_null_free_integer_is_priced_and_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    table = _table(nulls=False)
    priced = rf._priced_tables(_ctx(table, {"n"}, monkeypatch), ("t",))
    input_only = 0  # a caller table adds no input bytes; only its reread can be charged
    assert lower_bound_bytes(priced.specs) == input_only + REREAD
    assert _verdict(priced.specs, _between(input_only)) == rf.INSUFFICIENT


@pytest.mark.parametrize("selected", [{"n"}, set()])
def test_a_lazy_full_frame_table_is_charged_no_reread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selected: set[str]
) -> None:
    table = _table(nulls=False)
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    lazy = LazySource(path)
    facts = lazy.footer_facts()
    input_only = lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema)])
    priced = rf._priced_tables(_ctx(lazy, selected, monkeypatch), ("t",))
    assert lower_bound_bytes(priced.specs) == input_only
    assert _verdict(priced.specs, _between(input_only)) != rf.INSUFFICIENT


def test_a_pending_cast_charges_no_reread_and_does_not_refuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sibling declared column can quarantine rows before the reread, so the reread is unproven."""
    table = _table(nulls=False)
    input_only = 0  # a caller table adds no input bytes; only its reread can be charged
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
    input_only = 0  # a caller table adds no input bytes; only its reread can be charged
    ctx = _ctx(table, {"n"}, monkeypatch, **pending)
    assert not rf.conversion_shape_proven(ctx, "t")
    priced = rf._priced_tables(ctx, ("t",))
    assert lower_bound_bytes(priced.specs) == input_only
    assert _verdict(priced.specs, _between(input_only)) != rf.INSUFFICIENT


def test_a_loader_prepared_table_is_proven(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx(_table(nulls=False), {"n"}, monkeypatch, loader=object(), prepared=True)
    assert rf.conversion_shape_proven(ctx, "t")


@pytest.mark.parametrize("cast", [True, False])
def test_a_lazy_full_frame_table_never_refuses_on_a_reread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cast: bool
) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(_table(nulls=False), path)
    lazy = LazySource(path)
    facts = lazy.footer_facts()
    input_only = lower_bound_bytes([lazy_spec(facts.num_rows, facts.schema)])
    priced = rf._priced_tables(_ctx(lazy, {"n"}, monkeypatch, cast=cast), ("t",))
    refused = _verdict(priced.specs, _between(input_only)) == rf.INSUFFICIENT
    assert refused is False


def _lazy_ctx(sources: dict[str, LazySource], pending: set[str]) -> Any:
    return SimpleNamespace(
        caller_sources=sources,
        plan=SimpleNamespace(declared_casting=None),
        registry=None,
        graph=None,
        table_kinds={n: "mask" for n in sources},
        config={},
        prepared=SimpleNamespace(lazy=frozenset(pending), prepared=frozenset()),
        source_loader=None,
    )


def _lazy_tables(tmp_path: Path, names: tuple[str, ...]) -> dict[str, LazySource]:
    out: dict[str, LazySource] = {}
    for name in names:
        path = tmp_path / f"{name}.parquet"
        pq.write_table(_table(nulls=False), path)
        out[name] = LazySource(path)
    return out


def _assert_unproven_only(specs: tuple[Any, ...], count: int) -> None:
    """A reshaped lazy table adds nothing to the refusal floor but still counts in the fit bound
    (main priced it), so the set stays incomplete and never proves a fit."""
    assert len(specs) == count
    assert all(not s.input_proven for s in specs)
    assert lower_bound_bytes(specs) == 0
    assert fit_bound_bytes(specs) > 0


@pytest.mark.serial
def test_a_lazy_table_with_a_pending_transform_adds_nothing_and_is_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_fk_keys, "lossless_int_columns", lambda *a, **k: LosslessInts({}, {}))
    ctx = _lazy_ctx(_lazy_tables(tmp_path, ("t",)), {"t"})
    priced = rf._priced_tables(ctx, ("t",))
    _assert_unproven_only(priced.specs, 1)
    assert priced.complete is False


@pytest.mark.serial
@pytest.mark.parametrize("reshape", ["declared-cast", "subset"])
def test_a_lazy_table_reshaped_table_by_table_adds_nothing_and_is_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reshape: str
) -> None:
    # A declared cast or a subset materializes each lazy table in turn, so raw inputs need
    # not coexist: summing them could refuse a job whose real peak fits.
    monkeypatch.setattr(_fk_keys, "lossless_int_columns", lambda *a, **k: LosslessInts({}, {}))
    ctx = _lazy_ctx(_lazy_tables(tmp_path, ("a", "b")), set())
    if reshape == "declared-cast":
        columns = (SimpleNamespace(table="a"), SimpleNamespace(table="b"))
        ctx.plan = SimpleNamespace(declared_casting=SimpleNamespace(columns=columns))
    else:
        ctx.config = {"subset": {"root": "a"}}
    priced = rf._priced_tables(ctx, ("a", "b"))
    _assert_unproven_only(priced.specs, 2)
    assert priced.complete is False


def test_transform_free_lazy_tables_sum_both_footers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_fk_keys, "lossless_int_columns", lambda *a, **k: LosslessInts({}, {}))
    sources = _lazy_tables(tmp_path, ("a", "b"))
    priced = rf._priced_tables(_lazy_ctx(sources, set()), ("a", "b"))
    one = sources["a"].footer_facts()
    single = lower_bound_bytes([lazy_spec(one.num_rows, one.schema)])
    assert priced.complete is True
    assert lower_bound_bytes(priced.specs) == 2 * single
