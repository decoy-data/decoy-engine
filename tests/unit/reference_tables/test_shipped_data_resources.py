"""AT-T4: the installed package holds one locality table, and every tabular resource is registered.

Class: a second copy of shipped data. The locality table once lived twice: a 50-row CSV beside the
composites and a parquet in `reference_tables/data`. The walk covers the whole installed tree, not
the runtime lock's globs, and compares exact paths, so a renamed, relocated or nested file is found.
"""

from __future__ import annotations

from pathlib import Path

import decoy_engine
from decoy_engine.reference_tables._registry import SHIPPED_TABLES
from decoy_engine.transforms.code_set import SHIPPED_CODE_SETS

PKG = Path(decoy_engine.__file__).parent
TABULAR = {".csv", ".parquet"}
ALLOWED = {f"reference_tables/data/{name}.parquet" for name in SHIPPED_TABLES} | {
    f"codesets/{name}.parquet" for name in SHIPPED_CODE_SETS
}


def tabular_resources(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.suffix.lower() in TABULAR}


def unregistered(root: Path) -> set[str]:
    return tabular_resources(root) - ALLOWED


def test_no_tabular_resource_is_outside_the_registry_and_the_codesets() -> None:
    assert unregistered(PKG) == set()
    assert tabular_resources(PKG) >= ALLOWED


def test_the_walk_finds_a_renamed_locality_csv(tmp_path: Path) -> None:
    (tmp_path / "generation").mkdir()
    (tmp_path / "generation" / "Places.CSV").write_text("city,state,zip\n")
    assert unregistered(tmp_path) == {"generation/Places.CSV"}


def test_the_walk_finds_a_nested_or_unlisted_codeset_file(tmp_path: Path) -> None:
    (tmp_path / "codesets" / "archive").mkdir(parents=True)
    (tmp_path / "codesets" / "archive" / "Places.parquet").write_bytes(b"x")
    (tmp_path / "codesets" / "places.parquet").write_bytes(b"x")
    assert unregistered(tmp_path) == {"codesets/archive/Places.parquet", "codesets/places.parquet"}
