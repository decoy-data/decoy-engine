"""Phase F FR0: the executed-backend witness over the unified core's persistent streams.

`_f0_witness` was written against the whole-table generator. Eligible plans no longer run it, so
the witness hooks the core's streams too, and this file proves it still answers its question for
a plan that never touches the legacy path: which backend produced each column's values, and were
those the values that reached the column, across SEVERAL batches. The mutants (a discarded
result, a recomputed selection, a wrong-column attribution) must each trip it.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.generation import _column_streams, _faker_pool
from tests.parity import _f0_fixtures as fx
from tests.parity import _f0_witness as w
from tests.parity._f0_canonical import table_fingerprint
from tests.parity._f_audit_cells import replace_picks
from tests.parity._fr0_support import fingerprints, partition_from_cuts, run_resident
from tests.parity.support.pick_spy import picked_values

_THRESHOLD = 90
# Above the 10,000 value pool, so the pooled columns draw indexed picks (S1b-C).
_ROWS = 10_001


def _core_config() -> dict[str, Any]:
    cols: list[dict[str, Any]] = [
        {"name": "seq", "type": "sequence", "start": 1},
        {"name": "cat", "type": "categorical", "categories": ["a", "b", "c"], "weights": [3, 2, 1]},
        {
            "name": "cat_null",
            "type": "categorical",
            "categories": ["u", "v", "w"],
            "null_probability": 0.3,
        },
        {"name": "pooled", "type": "faker", "faker_type": "city"},
        {
            "name": "pooled_null",
            "type": "faker",
            "faker_type": "last_name",
            "null_probability": 0.2,
        },
        {"name": "live", "type": "faker", "faker_type": "ssn"},
        {"name": "live_optout", "type": "faker", "faker_type": "city", "pooled": False},
    ]
    child: list[dict[str, Any]] = [
        {"name": "rid", "type": "sequence", "start": 1},
        {
            "name": "ref_rand",
            "type": "reference",
            "reference_table": "par",
            "reference_column": "k",
            "distribution": "random",
        },
        {
            "name": "ref_weighted",
            "type": "reference",
            "reference_table": "par",
            "reference_column": "k",
            "distribution": "weighted",
            # One weight per distinct parent key: the three-row parent draws two of its three
            # categories under this fixture's seed, and a mismatch is refused at run.
            "weights": [1, 2],
        },
    ]
    parent = [{"name": "k", "type": "categorical", "categories": ["K1", "K2", "K3"]}]
    return fx.config(
        [fx.table("w", _ROWS, cols), fx.table("child", 40, child), fx.table("par", 3, parent)]
    )


def _run() -> dict[str, pa.Table]:
    """Several irregular batches per table, so per-batch events must aggregate."""
    cuts = {"w": [13, 13, 60], "child": [7, 31], "par": [1]}
    return run_resident(_core_config(), partition_from_cuts(cuts))


_NONE = frozenset({w.NO_SELECTION})
_PYRNG = frozenset({w.PYTHON_RNG})
_NUMPY = frozenset({w.NUMPY_SELECTION})
_LIVE = frozenset({w.LIVE_PROVIDER})
_NO_SUB: frozenset[str] = frozenset()
CORE_BASELINE = {
    ("w", "seq"): (_NONE, _NO_SUB),
    ("w", "cat"): (_PYRNG, _NO_SUB),
    ("w", "cat_null"): (_PYRNG, frozenset({w.NULL_MASK})),
    ("w", "pooled"): (_NUMPY, frozenset({w.POOL_CONSTRUCTION})),
    ("w", "pooled_null"): (_NUMPY, frozenset({w.POOL_CONSTRUCTION, w.NULL_MASK})),
    ("w", "live"): (_LIVE, _NO_SUB),
    ("w", "live_optout"): (_LIVE, _NO_SUB),
    ("child", "rid"): (_NONE, _NO_SUB),
    ("child", "ref_rand"): (_PYRNG, _NO_SUB),
    ("child", "ref_weighted"): (_PYRNG, _NO_SUB),
    ("par", "k"): (_PYRNG, _NO_SUB),
}


def _summary(reports: dict[w.ColumnKey, w.ColumnReport]) -> dict[Any, Any]:
    return {k: (r.selection, r.subpaths) for k, r in reports.items()}


def test_the_witness_config_really_runs_on_the_core() -> None:
    from decoy_engine.generation._admission import classify_plan
    from tests.parity._fr0_support import prepared_config

    assert classify_plan(prepared_config(_core_config())).eligible


def test_core_baseline_is_observed_per_column(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    reports = w.classify_columns(monkeypatch, _run)
    assert _summary(reports) == CORE_BASELINE
    assert all(r.evidence == w.REAL for r in reports.values())


def test_core_baseline_with_marked_pools_reads_indices_back_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    reports = w.classify_columns(monkeypatch, _run, marking=True)
    assert _summary(reports) == CORE_BASELINE


def test_core_observer_is_transparent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    plain = _run()
    with w.end_to_end(monkeypatch) as witness:
        observed = _run()
    assert fingerprints(observed) == fingerprints(plain)
    assert {k: table_fingerprint(t) for k, t in observed.items()} == {
        k: table_fingerprint(t) for k, t in plain.items()
    }
    witness.classify(observed)


def test_real_threshold_pooled_fixture_is_numpy_selection_on_the_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reports = w.classify_columns(monkeypatch, lambda: fx.run_generate_tables(fx.cfg_pooled_faker()))
    assert _summary(reports) == {
        ("pooled", c): (_NUMPY, frozenset({w.POOL_CONSTRUCTION}))
        for c in ("city", "last", "street")
    }


# -- mutants on the core: each must trip the witness ------------------------------------------


def _outer(monkeypatch: pytest.MonkeyPatch, target: Any, name: str, replace: Any) -> None:
    monkeypatch.setattr(target, name, replace(getattr(target, name)))


def _trips(
    monkeypatch: pytest.MonkeyPatch,
    mutate: Any,
    *,
    match: str,
    marking: bool = False,
    attribution: Any = None,
    run: Any = None,
) -> None:
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    with w.end_to_end(monkeypatch, marking=marking, attribution=attribution) as witness:
        mutate(monkeypatch)
        tables = (run or _run)()
    with pytest.raises(w.WitnessError, match=match):
        witness.classify(tables)


def _like(out: Any, values: list[Any]) -> Any:
    """`values` in the form the pick entry point returned: an Arrow array or a Python list."""
    return pa.array(values) if isinstance(out, pa.Array) else values


def _every_pick(mp: pytest.MonkeyPatch, replace: Any) -> None:
    for name in _faker_pool.PooledSelector.PICK_METHODS:
        _outer(mp, _faker_pool.PooledSelector, name, replace)


def test_core_numpy_discarded_result_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    def discard(inner: Any) -> Any:
        def pick(self: Any, size: int) -> Any:
            out = inner(self, size)
            return _like(out, [w.strip_mark(v) for v in picked_values(out)])

        return pick

    _trips(
        monkeypatch,
        lambda mp: _every_pick(mp, discard),
        match="numpy-selected",
        marking=True,
    )


def test_core_numpy_recompute_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    def recompute(inner: Any) -> Any:
        def pick(self: Any, size: int) -> Any:
            out = inner(self, size)
            return _like(out, [self._values[(i * 7) % len(self._values)] for i in range(size)])

        return pick

    _trips(
        monkeypatch,
        lambda mp: _every_pick(mp, recompute),
        match="numpy-selected",
        marking=True,
    )


def _list_route_config() -> dict[str, Any]:
    """A pooled parent key column feeds a key collector, so its batches take the list route."""
    parent = fx.table("lp", _ROWS, [{"name": "k", "type": "faker", "faker_type": "city"}])
    child = fx.table(
        "lc",
        10,
        [
            {
                "name": "pk",
                "type": "reference",
                "reference_table": "lp",
                "reference_column": "k",
            }
        ],
    )
    return fx.config([parent, child])


def test_a_list_route_column_is_not_reached_by_a_take_only_mutant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reach check: `take` never runs for this column, so replacing only `take` leaves the
    witness green. That is why the mutants replace every entry in `PICK_METHODS`."""
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    with w.end_to_end(monkeypatch, marking=True) as witness:
        replace_picks(monkeypatch, ("take",))
        tables = fx.run_generate_tables(_list_route_config())
    witness.classify(tables)


def test_a_list_route_column_is_reached_by_the_select_mutant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _trips(
        monkeypatch,
        replace_picks,
        match="numpy-selected",
        marking=True,
        run=lambda: fx.run_generate_tables(_list_route_config()),
    )


def test_core_python_rng_discarded_result_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    def discard(inner: Any) -> Any:
        def next_batch(self: Any, offset: int, size: int) -> list[Any]:
            return list(reversed(inner(self, offset, size)))  # drawn, then reordered

        return next_batch

    _trips(
        monkeypatch,
        lambda mp: _outer(mp, _column_streams.CategoricalStream, "next_batch", discard),
        match="python RNG selections",
    )


def test_core_reference_discarded_result_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    def discard(inner: Any) -> Any:
        def next_batch(self: Any, offset: int, size: int) -> list[Any]:
            out = inner(self, offset, size)
            return ["K1"] * len(out)

        return next_batch

    _trips(
        monkeypatch,
        lambda mp: _outer(mp, _column_streams.ReferenceStream, "next_batch", discard),
        match="python RNG selections",
    )


def test_core_reference_replay_that_does_not_draw_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_draw(rng: Any, vals: list[Any], size: int) -> list[Any]:
        return [vals[0]] * size

    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    with w.end_to_end(monkeypatch):
        monkeypatch.setattr(_column_streams, "replay_choice", no_draw)
        with pytest.raises(w.WitnessError, match="replayed reference draw"):
            _run()


def test_core_live_provider_discarded_result_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    def discard(inner: Any) -> Any:
        def next_batch(self: Any, offset: int, size: int) -> list[Any]:
            out = inner(self, offset, size)
            return ["constant"] * len(out)

        return next_batch

    _trips(
        monkeypatch,
        lambda mp: _outer(mp, _column_streams.PerRowFakerStream, "next_batch", discard),
        match="live provider results",
    )


@pytest.mark.parametrize(
    ("swap", "match"),
    [
        (
            {("w", "pooled"): ("w", "pooled_null"), ("w", "pooled_null"): ("w", "pooled")},
            "numpy|pool|selected",
        ),
        (
            {("w", "cat"): ("w", "cat_null"), ("w", "cat_null"): ("w", "cat")},
            "python RNG selections",
        ),
        (
            {("w", "live"): ("w", "live_optout"), ("w", "live_optout"): ("w", "live")},
            "live provider results",
        ),
    ],
)
def test_core_wrong_attribution_trips(
    monkeypatch: pytest.MonkeyPatch, swap: dict[Any, Any], match: str
) -> None:
    _trips(monkeypatch, lambda mp: None, match=match, attribution=lambda k: swap.get(k, k))


def test_a_selection_in_the_core_no_selection_column_is_flagged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", _THRESHOLD)
    with w.end_to_end(monkeypatch) as witness:

        def drawing(self: Any, offset: int, size: int) -> list[int]:
            return list(_column_streams.random.Random(3).choices([7, 8], k=size))

        def drawing_array(self: Any, offset: int, size: int) -> Any:
            return pa.array(drawing(self, offset, size), type=pa.int64())

        monkeypatch.setattr(_column_streams.SequenceStream, "next_batch", drawing)
        monkeypatch.setattr(_column_streams.SequenceStream, "next_array", drawing_array)
        tables = _run()
    with pytest.raises(w.WitnessError, match="sequence must not select"):
        witness.classify(tables)
