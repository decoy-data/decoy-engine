"""Disposition entries publish `executed_backend` only when work ran (ROA E2)."""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine.execution._operator_registry import (
    ARROW_PYTHON,
    PANDAS_ORACLE,
    PYTHON_PANDAS,
    PYTHON_SCALAR,
    RUST_COMPANION,
    RUST_POOL_SELECT,
    Observed,
    record_observed,
)
from decoy_engine.execution._sequential_native_decisions import RemapRecord
from decoy_engine.execution.native._operator_params import StepResult
from decoy_engine.execution.out_of_core._hash_run import _minted


@pytest.mark.parametrize(
    ("native_rows", "python_rows", "expected"),
    [
        (0, 0, None),
        (3, 0, "rust_companion"),
        (0, 3, "python_scalar"),
        (3, 2, "mixed"),
    ],
)
def test_a_remap_entry_names_a_backend_only_for_positive_mint_counts(
    native_rows: int, python_rows: int, expected: str | None
) -> None:
    record = RemapRecord("t", "c", native_rows=native_rows, python_rows=python_rows)
    assert record.entry().get("executed_backend") == expected


def test_an_out_of_core_mint_names_python_only_when_rows_were_minted() -> None:
    declared = {"table": "t", "column": "c", "path": "fk_remap", "reason": "r"}
    for rows in (None, 0):
        entry = _minted(dict(declared), rows)
        assert "executed_backend" not in entry
        assert "python_rows" not in entry
    entry = _minted(dict(declared), 2)
    assert entry["executed_backend"] == "python_scalar"
    assert entry["python_rows"] == 2


@pytest.mark.parametrize(
    "backend",
    [RUST_COMPANION, RUST_POOL_SELECT, ARROW_PYTHON, PANDAS_ORACLE, PYTHON_SCALAR, PYTHON_PANDAS],
)
def test_the_one_writer_writes_nothing_for_an_observation_over_zero_rows(backend: str) -> None:
    entry: dict[str, object] = {"table": "t", "column": "c"}
    record_observed(entry, Observed.dispatched(backend, 0))
    assert "executed_backend" not in entry
    record_observed(entry, Observed.dispatched(backend, 1))
    assert entry["executed_backend"] == backend


def test_a_zero_row_observation_never_displaces_a_written_backend() -> None:
    entry: dict[str, object] = {"executed_backend": ARROW_PYTHON}
    record_observed(entry, Observed.dispatched(RUST_COMPANION, 0))
    assert entry["executed_backend"] == ARROW_PYTHON


@pytest.mark.parametrize("backend", [RUST_COMPANION, RUST_POOL_SELECT, ARROW_PYTHON])
def test_a_step_over_an_empty_table_names_no_backend_on_the_unified_route(backend: str) -> None:
    # The shared native step returns its backend even for an empty input; the unified route
    # publishes only what `record_observed` accepts, so the empty node carries no key.
    step = StepResult(pa.array([], pa.string()), backend)
    entry: dict[str, object] = {"operator": "native_keyed_hash"}
    record_observed(entry, Observed.from_step(step))
    assert "executed_backend" not in entry
    full = StepResult(pa.array(["a"], pa.string()), backend)
    record_observed(entry, Observed.from_step(full))
    assert entry["executed_backend"] == backend
