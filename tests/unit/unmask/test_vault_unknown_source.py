"""A masked value that a row without an original also received brings no original back.

A null or missing source counts as one more original of its `(namespace, masked)` key, so the
key is ambiguous and the vault drops it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.vault import collect_vault_entries, load_vault, vault_writer_for_config
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.unmask._vault_cases import CASES, cells, mask, unmask

_CONFIG = {
    "tables": [
        {
            "name": name,
            "columns": [{"name": "v", "namespace": "ns", "strategy": "redact", "vault": True}],
        }
        for name in ("t", "u")
    ]
}


def _table(values: list[str | None]) -> pa.Table:
    return pa.table({"v": pa.array(values, pa.string())})


def _restorable(folder: Path, *batches: list[tuple[str, str, str | None]]) -> dict[Any, str]:
    writer = vault_writer_for_config(_CONFIG, key_provider=THROWAWAY_KEY_PROVIDER)
    for batch in batches:
        writer.add(batch)
    path = folder / "v.bin"
    writer.write(path)
    mapping, _ = load_vault(path, THROWAWAY_KEY_PROVIDER.mask_key())
    return mapping


def _entries(sources: dict[str, pa.Table], outputs: dict[str, pa.Table]) -> list[Any]:
    return collect_vault_entries(_CONFIG, sources, outputs)


@pytest.mark.parametrize("order", [["alice", None], [None, "alice"]], ids=["after", "before"])
def test_a_null_source_in_the_same_batch(tmp_path: Path, order: list[str | None]) -> None:
    entries = _entries({"t": _table(order)}, {"t": _table(["X", "X"])})
    assert _restorable(tmp_path, entries) == {}


def test_a_null_source_in_another_batch(tmp_path: Path) -> None:
    first = _entries({"t": _table(["alice", "bob"])}, {"t": _table(["X", "Y"])})
    second = _entries({"t": _table([None])}, {"t": _table(["X"])})
    assert _restorable(tmp_path, first, second) == {("ns", "Y"): "bob"}


def test_a_null_source_in_another_column_of_the_namespace(tmp_path: Path) -> None:
    entries = _entries(
        {"t": _table(["alice"]), "u": _table([None])}, {"t": _table(["X"]), "u": _table(["X"])}
    )
    assert _restorable(tmp_path, entries) == {}


@pytest.mark.parametrize(
    "sources",
    [{"t": _table(["alice"]), "u": pa.table({"other": ["bob"]})}, {"t": _table(["alice"])}],
    ids=["no_column", "no_table"],
)
def test_a_source_that_is_not_there(tmp_path: Path, sources: dict[str, pa.Table]) -> None:
    entries = _entries(sources, {"t": _table(["X"]), "u": _table(["X"])})
    assert _restorable(tmp_path, entries) == {}


def test_a_masked_null_records_nothing(tmp_path: Path) -> None:
    entries = _entries({"t": _table(["alice", None])}, {"t": _table([None, None])})
    assert entries == []


@pytest.mark.parametrize("chunked", [False, True], ids=["full_frame", "chunked"])
def test_a_derived_value_of_a_null_source_gives_no_original(tmp_path: Path, chunked: bool) -> None:
    routing: dict[str, Any] = (
        {"auto_chunk": True, "chunk_size_rows": 1, "auto_chunk_threshold_rows": 1}
        if chunked
        else {}
    )
    column = CASES["derived"].column
    data = {"v": [None, "alice"], "n": [1, 1]}
    run = mask(
        tmp_path,
        {"t": (data, [column, {"name": "n", "strategy": "passthrough"}])},
        run_kwargs=routing,
    )
    assert cells(run.masked["t"], "v") == ["2", "2"]
    result = unmask(run, vault_origin="proven")
    assert cells(result.outputs["t"], "v") == ["2", "2"]
    report = next(r for r in result.columns if r.column == "v")
    assert (report.restored, report.left_masked) == (0, 2)
