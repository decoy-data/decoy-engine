"""AT-T4: the installed package holds one locality table, and every tabular resource is registered.

Class: a second copy of shipped data. The locality table once lived twice: a 50-row CSV beside the
composites and a parquet in `reference_tables/data`. The walk covers the whole installed tree, not
the runtime lock's globs, so a renamed or relocated CSV is found.
"""

from __future__ import annotations

from pathlib import Path

import decoy_engine
from decoy_engine.generation.composite import load_locality_table
from decoy_engine.reference_tables import load_table
from decoy_engine.reference_tables._registry import SHIPPED_TABLES

PKG = Path(decoy_engine.__file__).parent
TABULAR = {".csv", ".parquet"}


def tabular_resources(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.suffix.lower() in TABULAR}


def unregistered(root: Path) -> set[str]:
    allowed = {f"reference_tables/data/{name}.parquet" for name in SHIPPED_TABLES}
    return {
        r for r in tabular_resources(root) if r not in allowed and not r.startswith("codesets/")
    }


def test_no_tabular_resource_is_outside_the_registry_and_the_codesets() -> None:
    assert unregistered(PKG) == set()


def test_the_walk_finds_a_renamed_locality_csv(tmp_path: Path) -> None:
    (tmp_path / "generation").mkdir()
    (tmp_path / "generation" / "Places.CSV").write_text("city,state,zip\n")
    assert unregistered(tmp_path) == {"generation/Places.CSV"}


def test_the_composites_read_the_reference_table() -> None:
    table = load_table("us_zip5_city_state")
    triples = set(
        zip(table.column("city"), table.column("state"), table.column("zip"), strict=True)
    )
    assert set(load_locality_table()) == triples
