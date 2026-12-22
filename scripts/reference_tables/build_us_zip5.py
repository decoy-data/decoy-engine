#!/usr/bin/env python3
"""Build the shipped `us_zip5_city_state` table (version 2.0) from a GeoNames `US.zip` snapshot.

Usage: python scripts/reference_tables/build_us_zip5.py <US.zip> [--out PATH]

Reads one committed snapshot (scripts/reference_tables/sources/), refuses any file whose SHA-256
differs from the recorded one, and makes no network call. Rows are kept when the state code has
two letters and the state has at least 20 rows. They are sorted by (state, normalized city, city,
zip), then numbered, so each state and each city of a state is one contiguous id run.

Source: GeoNames postal codes, https://www.geonames.org/, licence CC BY 4.0. Pattern: the
codeset build in scripts/build_codesets.py (parquet with source and licence metadata).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import reasons
from decoy_engine.generation.composite import (
    LOCALITY_FLOOR,
    build_locality,
    city_key,
    state_aliases,
    state_code,
)
from decoy_engine.generation.pool import GenerationError, raise_own_value_refusal

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "src/decoy_engine/reference_tables/data/us_zip5_city_state.parquet"

SNAPSHOT_SHA256 = "ca3e88c1276938fceb2a7f84fff40c69480fffacca1485a7cf79fb4e28bcbf23"
SNAPSHOT_DATE = "2026-12-21"
TABLE_VERSION = "2.0"
TABLE_PATH = "src/decoy_engine/reference_tables/data/us_zip5_city_state.parquet"
MIN_PLACE_NAMES = 3

# GeoNames postal-code columns: country, postal code, place, state name, state code, ...
_ZIP, _CITY, _STATE_NAME, _STATE = 1, 2, 3, 4

SCHEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("zip", pa.string()),
        ("city", pa.string()),
        ("state", pa.string()),
        ("state_name", pa.string()),
    ]
)


class SnapshotError(ValueError):
    """The snapshot or the built table breaks a build rule."""


def _credit() -> dict[str, str]:
    """The approved `bundled_data` entry for this table, and the one text that renders it.

    The policy entry is the single source of the credit, the licence and the source URL. NOTICE
    prints `bundled_attribution(entry)`, and this build writes the same text into the file.
    """
    spec = importlib.util.spec_from_file_location("_licenses", ROOT / "scripts/dev/licenses.py")
    if spec is None or spec.loader is None:
        raise SnapshotError("the licence script cannot be loaded")
    licenses = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = licenses
    spec.loader.exec_module(licenses)
    policy = json.loads((ROOT / "scripts/dev/license_policy.json").read_text(encoding="utf-8"))
    (entry,) = (e for e in policy["bundled_data"] if e["path"] == TABLE_PATH)
    return {
        "license": entry["license"],
        "source": entry["source_url"],
        "attribution": licenses.bundled_attribution(entry),
    }


def _read_rows(zip_path: Path) -> list[list[str]]:
    data = zip_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SNAPSHOT_SHA256:
        raise SnapshotError("snapshot digest differs from the recorded one")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        text = archive.read("US.txt").decode("utf-8")
    return list(csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))


def build_rows(raw: list[list[str]]) -> list[tuple[int, str, str, str, str]]:
    """Filter, check and order the GeoNames rows; return (id, zip, city, state, state_name)."""
    two_letter = [r for r in raw if len(r[_STATE]) == 2]
    per_state = Counter(r[_STATE] for r in two_letter)
    kept = [r for r in two_letter if per_state[r[_STATE]] >= LOCALITY_FLOOR]
    triples = {(r[_CITY], r[_STATE], r[_ZIP]) for r in kept}
    if len(triples) != len(kept):
        raise SnapshotError("duplicate (city, state, zip) rows")
    aliases = state_aliases(sorted({(r[_STATE], r[_STATE_NAME]) for r in kept}))
    for r in kept:
        if state_code(r[_STATE_NAME], aliases) != r[_STATE]:
            raise SnapshotError("a state name does not resolve to its own code")
        if len(r[_ZIP]) != 5 or not r[_ZIP].isdigit() or not r[_CITY].strip():
            raise SnapshotError("a row has an empty city or a zip that is not 5 digits")
    names: dict[str, set[str]] = {}
    for r in kept:
        names.setdefault(r[_STATE], set()).add(city_key(r[_CITY]))
    if any(len(v) < MIN_PLACE_NAMES for v in names.values()):
        raise SnapshotError("a kept state has fewer than 3 distinct place names")
    ordered = sorted(kept, key=lambda r: (r[_STATE], city_key(r[_CITY]), r[_CITY], r[_ZIP]))
    return [(i, r[_ZIP], r[_CITY], r[_STATE], r[_STATE_NAME]) for i, r in enumerate(ordered)]


def check_candidates(rows: list[tuple[int, str, str, str, str]]) -> None:
    """Refuse a table in which a source row, kept by its state, has no row left to draw.

    This runs the runtime keep-mode calculation (`Locality.block` and `candidates`) over every
    proposed row, so a table the draw would refuse at run time never ships.
    """
    triples = [(city, state, zip_code) for _id, zip_code, city, state, _name in rows]
    aliases = state_aliases(sorted({(r[3], r[4]) for r in rows}))
    index = build_locality(triples, aliases)
    for city, state, zip_code in triples:
        scope = index.scope(state)
        block = index.block(scope, city=city, zip_code=zip_code, keep=True)
        if index.candidates(scope, block).size < 1:
            raise_own_value_refusal(
                reasons.runtime.OWN_VALUE_NO_ALTERNATIVE, table="us_zip5_city_state", column="city"
            )


def build_table(zip_path: Path) -> pa.Table:
    rows = build_rows(_read_rows(zip_path))
    check_candidates(rows)
    columns = list(zip(*rows, strict=True))
    table = pa.table(dict(zip(SCHEMA.names, columns, strict=True)), schema=SCHEMA)
    credit = _credit()
    meta = {
        "decoy_table_version": TABLE_VERSION,
        "decoy_table_license": credit["license"],
        "decoy_table_source": credit["source"],
        "decoy_table_attribution": credit["attribution"],
        "decoy_table_source_sha256": SNAPSHOT_SHA256,
        "decoy_table_snapshot": SNAPSHOT_DATE,
    }
    return table.replace_schema_metadata(meta)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    try:
        table = build_table(args.snapshot)
    except (SnapshotError, GenerationError) as exc:
        print(f"build_us_zip5 FAIL: {exc}", file=sys.stderr)
        return 1
    pq.write_table(table, args.out, compression="zstd")
    print(f"wrote {table.num_rows} rows to {args.out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
