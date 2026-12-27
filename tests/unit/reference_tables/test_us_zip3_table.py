"""The shipped `us_zip3_population` 2.0 table: 2020 Census people per 3-digit ZIP prefix."""

from __future__ import annotations

import gzip
import importlib.util
import sys
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from decoy_engine.reference_tables import load_table
from decoy_engine.reference_tables._registry import SHIPPED_TABLES, shipped_path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "build_us_zip3", ROOT / "scripts/reference_tables/build_us_zip3.py"
)
assert _spec and _spec.loader
BUILD = importlib.util.module_from_spec(_spec)
sys.modules["build_us_zip3"] = BUILD
_spec.loader.exec_module(BUILD)

SMALL_2020 = {
    "036": 13_153,
    "059": 3_352,
    "102": 15_082,
    "202": 0,
    "203": 772,
    "204": 60,
    "205": 44,
    "369": 17_596,
    "556": 16_415,
    "692": 8_626,
    "753": 0,
    "772": 4_280,
    "821": 392,
    "823": 14_702,
    "878": 17_364,
    "879": 16_082,
    "884": 16_740,
    "893": 10_701,
}


def _population() -> dict[str, int]:
    table = load_table("us_zip3_population")
    return dict(zip(table.column("zip3"), table.column("population"), strict=True))


def test_the_small_areas_are_these_18() -> None:
    small = {z3: people for z3, people in _population().items() if people <= 20_000}
    assert small == SMALL_2020
    assert len(small) == 18


def test_the_totals_are_those_of_the_census_file() -> None:
    """33,774 ZCTAs. The 2020 count of the 50 states and DC is 331,449,281; the rest is Puerto Rico."""
    assert len(BUILD.read_extract()) == 33_774
    assert len(_population()) == 894
    assert sum(_population().values()) == 334_726_586


def test_the_earlier_list_stays_marked() -> None:
    table = load_table("us_zip3_population")
    marked = {
        z3 for z3, old in zip(table.column("zip3"), table.column("small_2000"), strict=True) if old
    }
    assert len(marked) == 17
    assert marked - set(SMALL_2020) == {"063", "790", "830", "831", "890"}


def test_the_build_on_the_committed_extract_equals_the_shipped_table() -> None:
    built = BUILD.build_table()
    shipped = pq.read_table(shipped_path("us_zip3_population"))
    assert built.equals(shipped)
    assert built.schema.equals(shipped.schema, check_metadata=True)
    meta = {k.decode(): v.decode() for k, v in shipped.schema.metadata.items()}
    assert meta["decoy_table_version"] == SHIPPED_TABLES["us_zip3_population"].version == "2.0"
    assert meta["decoy_table_source"].startswith("https://www2.census.gov/")
    assert meta["decoy_table_snapshot"] == "2026-12-27"


def test_a_changed_extract_is_refused(tmp_path: Path) -> None:
    changed = tmp_path / "zcta.csv.gz"
    changed.write_bytes(gzip.compress(b"zcta,pop100\n03601,50000\n"))
    with pytest.raises(BUILD.SourceError):
        BUILD.read_extract(changed)
