"""TYPE-ROUNDTRIP S0: the round-trip matrix. One cell per (strategy, source type, null, route)
records what the pandas route does to a column's type and values today.

A cell's expected outcome comes from its strategy (`_expected`), never from a typed table. A cell
that misses it is listed in `tests/sentry/baselines/type-roundtrip-drift.json` with the exact
observed output. An unlisted drift fails, and a listed cell that now meets its expectation fails
as stale, so the list only shrinks. Plan: TYPE-ROUNDTRIP rev 6, section 6.1 (AT-1).
"""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution.pipeline import _resident_fit
from tests.parity.type_roundtrip._cells import (
    CANARIES,
    Cell,
    Cells,
    _cells,
    _expected,
    _leaf_texts,
    _leaked,
    _observe,
    _source_types,
)

BASELINE = Path(__file__).resolve().parents[2] / "sentry/baselines/type-roundtrip-drift.json"
V2_ITEM = "V2 item TYPE-ROUNDTRIP-DRIFT"
# Strategies whose output may equal the passthrough output on every type, with why. A strategy
# must change the data on some type to count as run; this list may only shrink.
SAME_AS_INPUT = {"passthrough": "copies the input by contract"}
# Sources whose cells a pandas no-op already changes, so they cannot show a handler worked: the
# pandas route turns a float NaN into a null and widens an int list holding a null to double.
# The `worked` test skips them; the exact-cell and drift checks still cover them.
LOSSY_ON_PANDAS_ROUTE = {
    "c_f32": "NaN becomes null",
    "c_f64": "NaN becomes null",
    "c_list_null": "an int list holding a null widens to double",
}
# Strategies that refuse every source type here, with why. The list may only shrink: a strategy
# that starts running must leave it, and a strategy that stops running must join it.
UNREACHABLE = {
    "joint_mask": "needs a table-level joint_masks block, not a column option",
    "nested": "needs a nested sub-strategy spec the matrix does not build",
    "tokenize": "needs a token vault the matrix does not build",
}
Matrix = tuple[dict[str, str], dict[str, str], list[str], dict[str, Cells]]


def _o3(t: pa.DataType) -> str:
    """The source type as every route writes it: carried text leaves as `string` (O3)."""
    return "string" if pa.types.is_large_string(t) else str(t)


def _value_bound(cell: Cell, token: str) -> bool:
    """fpe, and any cell that fpe's digit-domain check refuses, reacts to the source values."""
    return cell.strategy == "fpe" or "fpe_unencryptable" in token


def observe_all() -> Matrix:
    """(drift reason by cell key, observed token by cell key, leaks as `cell key surface`, output
    cells by cell key).

    Every cell is measured against the source type (`exact` and `computed`) or the strategy's
    declared type. A refusal or an error is a cell like any other: it is drift, so it is pinned
    by cell and code and a working cell cannot start refusing unseen."""
    seen: list[tuple[Cell, str, pa.DataType]] = []
    leaks: list[str] = []
    cells: dict[str, Cells] = {}
    for cell, entry, table in _cells():
        token, surfaces, out = _observe(cell, entry, table)
        seen.append((cell, token, table.schema.field("c").type))
        cells[cell.key] = out
        canaries = sorted({*_leaf_texts(table), *CANARIES})
        leaks += [
            f"{cell.key} {name}" for name, text in surfaces.items() if _leaked(text, canaries, name)
        ]
    drift: dict[str, str] = {}
    for cell, token, source in seen:
        want = _expected(cell.strategy, source)
        expect = want.removeprefix("typed:") if want.startswith("typed:") else _o3(source)
        if token != expect:
            cause = "; refusal depends on the canary value" if _value_bound(cell, token) else ""
            drift[cell.key] = f"observed {token}; expected {expect}{cause}; {V2_ITEM}"
    return drift, {c.key: t for c, t, _ in seen}, leaks, cells


@pytest.fixture(scope="module")
def matrix() -> Matrix:
    # No kill ceiling means no resident-fit probe, which would spawn a child process per cell
    # (`use_probe_routing=False` does not reach it). The job then runs the plain full-frame path.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_resident_fit, "kill_ceiling", lambda: None)
        return observe_all()


def test_every_drift_is_listed_with_its_exact_observed_output(matrix: Matrix) -> None:
    drift, _, _, _ = matrix
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    listed = {k: v["reason"] for k, v in doc["entries"].items()}
    assert sorted(set(drift) - set(listed)) == [], "an unlisted drift"
    assert sorted(set(listed) - set(drift)) == [], "a listed cell now meets its expectation"
    assert {k: v for k, v in drift.items() if listed[k] != v} == {}, "an observed output changed"


def test_the_matrix_covers_every_strategy_and_the_whole_type_set(matrix: Matrix) -> None:
    _, observed, _, _ = matrix
    assert {k.split("|")[0] for k in observed} >= set(SCALAR_HANDLERS)
    assert len({k.split("|")[1] for k in observed}) == len(_source_types()) >= 20


def test_every_reachable_strategy_changes_the_data_of_an_admitted_input(matrix: Matrix) -> None:
    """A strategy counts as run only if it produced cells, and as working only if those cells
    differ from the passthrough output of the same table. A no-op path, however it is spelled,
    leaves a strategy in `ran - worked`. Both lists are exact sets, so each may only shrink."""
    _, observed, _, cells = matrix
    labels = {k.split("|")[0] for k in observed}
    ran = {
        k.split("|")[0]
        for k, out in cells.items()
        if k.endswith("|nonull|full") and out is not None
    }
    worked = set()
    for k, out in cells.items():
        label, source, tail = k.split("|", 2)
        control = cells[f"passthrough|{source}|{tail}"]
        if source in LOSSY_ON_PANDAS_ROUTE:
            continue
        if tail == "nonull|full" and out is not None and control is not None and out != control:
            worked.add(label)
    assert labels - ran == set(UNREACHABLE)
    assert ran - worked == set(SAME_AS_INPUT)


def test_no_source_value_reaches_an_error(matrix: Matrix) -> None:
    _, _, leaks, _ = matrix
    assert leaks == []
