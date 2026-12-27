#!/usr/bin/env python3
"""Build the shipped `us_zip3_population` table (version 2.0) from 2020 Census counts.

Usage:
  python scripts/reference_tables/build_us_zip3.py [--out PATH]
  python scripts/reference_tables/build_us_zip3.py --extract <usgeo2020.dhc>

The first form reads the committed extract (one row per ZCTA) and writes the table. The second
form makes that extract again from the census file. Both refuse a file whose SHA-256 differs from
the recorded one, and neither makes a network call.

Source: U.S. Census Bureau, 2020 Census Demographic and Housing Characteristics File (DHC),
national file `us2020.dhc.zip` (https://www2.census.gov/programs-surveys/decennial/2020/data/
demographic-and-housing-characteristics-file/National/), member `usgeo2020.dhc`, opened
2026-12-27. Rows with SUMLEV 860 are the ZIP Code Tabulation Areas (ZCTAs) of the 50 states, DC
and Puerto Rico; POP100 is the 2020 population. Public domain (a U.S. government work).

Method: 45 CFR 164.514(b)(2)(i)(B) looks at "the geographic unit formed by combining all ZIP codes
with the same three initial digits". So the population of a prefix is the sum over its ZCTAs. The
file has no ZCTA for the island areas or military mail, so those prefixes are not in the table.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import sys
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
EXTRACT = ROOT / "scripts/reference_tables/sources/census-2020-dhc-zcta-pop100.csv.gz"
DEFAULT_OUT = ROOT / "src/decoy_engine/reference_tables/data/us_zip3_population.parquet"

CENSUS_SHA256 = "0d19b25799feb5be1413b3c72db9842c82ddafea5bc652b050d4fd6f934a6222"
# Digest of the uncompressed extract, so it does not depend on the gzip library.
EXTRACT_SHA256 = "68bf4820b8ad3aeeb31770c1b100e05ff7b3b3fd95dc76c14ebd78fbc17b0eba"
SOURCE_URL = (
    "https://www2.census.gov/programs-surveys/decennial/2020/data/"
    "demographic-and-housing-characteristics-file/National/us2020.dhc.zip"
)
SNAPSHOT_DATE = "2026-12-27"
TABLE_VERSION = "2.0"

# The 17 prefixes of table version 1.0, a list made from 2000 Census data. The 2020 count is above
# 20,000 for five of them (063, 790, 830, 831, 890). They stay marked, so a prefix that was
# withheld before is not written now.
SMALL_2000 = frozenset(
    [
        "036",
        "059",
        "063",
        "102",
        "203",
        "556",
        "692",
        "790",
        "821",
        "823",
        "830",
        "831",
        "878",
        "879",
        "884",
        "890",
        "893",
    ]
)

# Fields of the DHC geographic header.
_SUMLEV, _GEOCOMP, _GEOID, _GEOCODE, _POP100 = 2, 4, 8, 9, 90
_ZCTA_LEVEL, _ALL_PARTS = "860", "00"

SCHEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("zip3", pa.string()),
        ("population", pa.int64()),
        ("small_2000", pa.bool_()),
    ]
)


class SourceError(ValueError):
    """A source file or the built table breaks a build rule."""


def _checked(data: bytes, digest: str) -> bytes:
    if hashlib.sha256(data).hexdigest() != digest:
        raise SourceError("source digest differs from the recorded one")
    return data


def extract_rows(census: Path) -> list[tuple[str, int]]:
    """The (ZCTA, population) rows of the census geographic header, sorted."""
    text = _checked(census.read_bytes(), CENSUS_SHA256).decode("latin-1")
    rows = []
    for line in text.split("\n"):
        field = line.split("|")
        if len(field) <= _POP100 or field[_SUMLEV] != _ZCTA_LEVEL or field[_GEOCOMP] != _ALL_PARTS:
            continue
        if field[_GEOID] != f"860Z200US{field[_GEOCODE]}":
            raise SourceError("a ZCTA row has an unexpected GEOID")
        rows.append((field[_GEOCODE], int(field[_POP100])))
    return sorted(rows)


def write_extract(rows: list[tuple[str, int]], out: Path) -> str:
    """Write the extract and return the digest of its text."""
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(("zcta", "pop100"))
    writer.writerows(rows)
    data = text.getvalue().encode("ascii")
    out.write_bytes(gzip.compress(data, mtime=0))
    return hashlib.sha256(data).hexdigest()


def read_extract(path: Path = EXTRACT) -> list[tuple[str, int]]:
    text = _checked(gzip.decompress(path.read_bytes()), EXTRACT_SHA256).decode("ascii")
    rows = [(r["zcta"], int(r["pop100"])) for r in csv.DictReader(io.StringIO(text))]
    if any(len(z) != 5 or not z.isdigit() for z, _ in rows) or len({z for z, _ in rows}) != len(
        rows
    ):
        raise SourceError("a ZCTA is not 5 digits or appears twice")
    return rows


def build_table(path: Path = EXTRACT) -> pa.Table:
    population: Counter[str] = Counter()
    for zcta, people in read_extract(path):
        population[zcta[:3]] += people
    if missing := SMALL_2000 - set(population):
        raise SourceError(f"{len(missing)} listed prefixes have no census row")
    prefixes = sorted(population)
    table = pa.table(
        {
            "id": list(range(len(prefixes))),
            "zip3": prefixes,
            "population": [population[p] for p in prefixes],
            "small_2000": [p in SMALL_2000 for p in prefixes],
        },
        schema=SCHEMA,
    )
    return table.replace_schema_metadata(
        {
            "decoy_table_version": TABLE_VERSION,
            "decoy_table_license": "public domain (U.S. government work)",
            "decoy_table_source": SOURCE_URL,
            "decoy_table_attribution": (
                "U.S. Census Bureau, 2020 Census Demographic and Housing Characteristics File; "
                "POP100 summed over all ZCTAs (SUMLEV 860) with the same first three digits"
            ),
            "decoy_table_source_sha256": CENSUS_SHA256,
            "decoy_table_snapshot": SNAPSHOT_DATE,
        }
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--extract", type=Path, metavar="CENSUS_FILE")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.extract is not None:
            out = args.out or EXTRACT
            rows = extract_rows(args.extract)
            print(f"wrote {len(rows)} rows to {out.name}, sha256 {write_extract(rows, out)}")
            return 0
        table = build_table()
    except SourceError as exc:
        print(f"build_us_zip3 FAIL: {exc}", file=sys.stderr)
        return 1
    out = args.out or DEFAULT_OUT
    pq.write_table(table, out, compression="zstd")
    print(f"wrote {table.num_rows} rows to {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
