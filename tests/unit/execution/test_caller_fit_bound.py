"""The refusal floor and the FIT bound are two formulas over one spec.

A refusal needs a number that can only be too low; a FIT needs one that can only be too high. A
caller-held buffer's size is too high for the first and safe for the second, so
`lower_bound_bytes` skips an unproven table's input and `fit_bound_bytes` counts it. The FIT
branches of `resident_fit_verdict` test the second figure, the refusal branch the first.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._fk_keys import LosslessInts
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline._resident_bytes import (
    caller_table_spec,
    fit_bound_bytes,
    lazy_spec,
    lower_bound_bytes,
    resident_spec,
)
from decoy_engine.execution.pipeline._resident_fit import FIT, INSUFFICIENT, UNKNOWN
from tests.unit.execution._mapped_support import backing_bytes, mapped_slice

pytestmark = pytest.mark.filterwarnings("ignore")

MIB = 1 << 20
GIB = 1 << 30
KILL = GIB  # the admission ceiling is 870.4 MiB


def _facts(
    *,
    lb: int,
    fit: int,
    kill: int = KILL,
    static: int | None = MIB,
    probe: rf.ProbeFacts | None = None,
    complete: bool = True,
) -> rf.ResidentFitFacts:
    return rf.ResidentFitFacts(
        table_count=1,
        lower_bound_bytes=lb,
        fit_bound_bytes=fit,
        static_estimate_bytes=static,
        risk_columns=False,
        kill_ceiling_bytes=kill,
        complete=complete,
        probe_applicable=probe is not None,
        probe=probe,
    )


def test_t1_a_900_mib_backing_with_a_zero_floor_is_not_a_static_fit() -> None:
    assert rf.admission_ceiling_bytes(KILL) < 900 * MIB
    assert rf.resident_fit_verdict(_facts(lb=0, fit=900 * MIB)).verdict == UNKNOWN
    # Non-vacuity: the same facts with a small fit bound do fit.
    assert rf.resident_fit_verdict(_facts(lb=0, fit=0)).verdict == FIT


def test_t1b_the_same_backing_is_not_a_probe_fit() -> None:
    probe = rf.ProbeFacts(estimated_bytes=MIB)
    unverified = _facts(lb=0, fit=900 * MIB, static=None, probe=probe)
    assert rf.resident_fit_verdict(unverified).verdict == UNKNOWN
    fits = rf.resident_fit_verdict(_facts(lb=0, fit=0, static=None, probe=probe))
    assert (fits.verdict, fits.code) == (FIT, reasons.route.NONFK_FULL_FRAME_PROBE_FITS)


def test_the_refusal_reads_the_floor_and_never_the_fit_bound() -> None:
    assert rf.resident_fit_verdict(_facts(lb=2 * GIB, fit=2 * GIB)).verdict == INSUFFICIENT
    assert rf.resident_fit_verdict(_facts(lb=0, fit=2 * GIB)).verdict != INSUFFICIENT


def _kill_for(admission: int) -> int:
    """The smallest kill ceiling whose admission ceiling is exactly `admission`."""
    kill = int(admission / rf.RESIDENT_ADMISSION_FRACTION) - 3
    while rf.admission_ceiling_bytes(kill) < admission:
        kill += 1
    assert rf.admission_ceiling_bytes(kill) == admission
    return kill


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["under", "equal", "over"])
def test_each_fit_comparison_is_strict_at_the_admission_ceiling(delta: int) -> None:
    """A figure equal to `A` is not a fit: the static fit bound, the static estimate with its
    band, the probe's fit bound and the probe's measured peak each stop one byte short of it."""
    band = 0.30
    admit = 13_000
    kill = _kill_for(admit)
    fits = delta < 0
    small_probe = rf.ProbeFacts(estimated_bytes=1_000)
    assert 10_000 * (1 + band) == admit  # the peak and the estimate below sit on A exactly
    cases = {
        "static fit bound": _facts(lb=0, fit=admit + delta, kill=kill, static=1),
        "static estimate": _facts(lb=0, fit=0, kill=kill, static=10_000 + delta),
        "probe fit bound": _facts(
            lb=0, fit=admit + delta, kill=kill, static=None, probe=small_probe
        ),
        "probe peak": _facts(
            lb=0,
            fit=0,
            kill=kill,
            static=None,
            probe=rf.ProbeFacts(estimated_bytes=10_000 + delta),
        ),
    }
    for name, facts in cases.items():
        got = rf.resident_fit_verdict(facts).verdict
        assert got == (FIT if fits else UNKNOWN), name


def _ctx(sources: dict[str, Any]) -> Any:
    return SimpleNamespace(
        caller_sources=sources,
        table_kinds=dict.fromkeys(sources, "mask"),
        source_loader=None,
        prepared=SimpleNamespace(prepared=frozenset(), lazy=frozenset()),
        plan=SimpleNamespace(declared_casting=None),
        config={},
        registry=None,
        graph=None,
    )


def test_t5_a_slice_and_a_plain_copy_share_a_floor_but_not_a_fit_bound(tmp_path: Path) -> None:
    sliced = mapped_slice(tmp_path, "v", [1, 2])
    plain = pa.table({"v": pa.array([1, 2], pa.int64())})
    backing = backing_bytes(sliced)
    assert backing >= 16 * MIB
    caller_slice = caller_table_spec(sliced, exact_ints={"v"})
    caller_plain = caller_table_spec(plain, exact_ints={"v"})
    assert lower_bound_bytes([caller_slice]) == lower_bound_bytes([caller_plain]) == 2 * 9
    # Main's bound: the backing plus a pandas copy of two int64 rows.
    assert fit_bound_bytes([caller_slice]) == backing + 2 * 8
    assert fit_bound_bytes([caller_plain]) == resident_spec(plain).resident_input_bytes + 2 * 8


def test_t5_the_floor_charges_the_exact_int_reread_and_the_fit_bound_main_s_copy() -> None:
    table = pa.table({"v": pa.array(range(100), pa.int64())})
    lazy = lazy_spec(100, table.schema)
    assert lower_bound_bytes([lazy]) == 800
    assert fit_bound_bytes([lazy]) == 800 + 100 * 8  # main's copy of a lazy table
    resident = resident_spec(table, exact_ints={"v"})
    assert lower_bound_bytes([resident]) == 800 + 100 * 9  # the reread: values plus a mask byte
    assert fit_bound_bytes([resident]) == 800 + 100 * 8


def test_t5_an_unproven_table_sharing_a_buffer_is_counted_once_in_the_fit_bound() -> None:
    table = pa.table({"v": pa.array(range(100), pa.int64())})
    both = [
        resident_spec(table, charge_pandas=False),
        caller_table_spec(table, charge_pandas=False),
    ]
    assert lower_bound_bytes(both) == 800
    assert fit_bound_bytes(both) == 800


@pytest.mark.serial
def test_t2_the_gatherers_pass_the_fit_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full-frame pricing hands the verdict a fit bound that holds the backing."""
    monkeypatch.setattr(rf, "ctx_lossless", lambda ctx: LosslessInts({"t": frozenset({"v"})}, {}))
    sliced = mapped_slice(tmp_path, "v", [1, 2])
    specs = rf._priced_tables(_ctx({"t": sliced}), ("t",)).specs
    assert lower_bound_bytes(specs) < MIB
    assert fit_bound_bytes(specs) >= backing_bytes(sliced)
