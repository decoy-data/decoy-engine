"""Disposition entries publish `executed_backend` only when work ran (ROA E2)."""

from __future__ import annotations

import pytest

from decoy_engine.execution._sequential_native_decisions import RemapRecord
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
