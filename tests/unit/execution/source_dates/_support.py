"""Fixtures for the S5a door tests: one table `t` with an `id` column and a date column `c`.

Z is a zone conflict: `timestamp[ns, UTC]` with a New York `datetimetz` descriptor. B is a
malformed pandas blob (invalid JSON). `clean` is a plain `date32` column, the admitted control.
"""

from __future__ import annotations

import datetime
import json
from typing import Any

import pandas as pd
import pyarrow as pa

from tests.native._chunked_entry_support import make_config

TABLE = "t"
FIXTURES = ("Z", "B")
# The one literal refusal for either fixture on table `t` (no value, zone or descriptor in it).
FIX = (
    "The pandas metadata stored with this table would change this column or cannot be read. "
    "Remove or rewrite the pandas metadata, or cast the column to the zoned timestamp type "
    "the metadata names."
)
TEXT_Z = f"[source_date_type_unsupported] Table 't' column 'c'. {FIX}"
TEXT_B = f"[source_date_type_unsupported] A column of table 't'. {FIX}"


def config(*, path: str | None = None, fmt: str = "parquet") -> dict[str, Any]:
    """`date_shift` on `c`, `id` passed through. `path` points the `t` source at a file."""
    cfg = make_config(
        [
            {"name": "id", "strategy": "passthrough"},
            {
                "name": "c",
                "strategy": "date_shift",
                "namespace": "ns",
                "provider_config": {"min_days": -30, "max_days": 30},
            },
        ]
    )
    if path is None:
        del cfg["sources"]  # a resident or chunked run: no descriptor to read
    else:
        cfg["sources"] = {TABLE: {"type": "file", "format": fmt, "path": path}}
    return cfg


def clean(rows: int = 2) -> pa.Table:
    days = [datetime.date(2020, 1, 1 + i) for i in range(rows)]
    return pa.table({"id": pa.array(range(rows), pa.int64()), "c": pa.array(days, pa.date32())})


def zone_conflict(rows: int = 2) -> pa.Table:
    frame = pd.DataFrame(
        {
            "id": list(range(rows)),
            "c": pd.to_datetime([f"2020-01-0{1 + i}" for i in range(rows)], utc=True),
        }
    )
    table = pa.Table.from_pandas(frame, preserve_index=False)
    blob = json.loads(table.schema.metadata[b"pandas"])
    entry = next(e for e in blob["columns"] if e["field_name"] == "c")
    entry["metadata"] = {"timezone": "America/New_York"}
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def malformed_blob(rows: int = 2) -> pa.Table:
    return clean(rows).replace_schema_metadata({b"pandas": b"{not json"})


def fixture(name: str, rows: int = 2) -> pa.Table:
    return {"Z": zone_conflict, "B": malformed_blob, "clean": clean}[name](rows)


def expected_text(name: str) -> str:
    return TEXT_Z if name == "Z" else TEXT_B
