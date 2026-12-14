"""KEY-ONE E3 review fixes: float and naive-timestamp sources, boolean foreign keys, and dotted
table or column names under the value-keyed `faker` default."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from tests.acceptance.key_one._digests import faker_column
from tests.acceptance.key_one._helpers import fk_output, rows_by_id

PASS_ID = {"name": "id", "strategy": "passthrough"}


def test_float_source_runs_and_keys_by_value(tmp_path: Path) -> None:
    """A non-null float column failed with float_canonicalization_unsupported under the new default.
    It runs: equal floats agree (0.0 and -0.0 included), null stays null, row order is free."""
    data: dict[str, list[Any]] = {
        "id": ["1", "2", "3", "4", "5", "6", "7"],
        "score": [1.5, 2.25, 1.5, None, 0.0, -0.0, 1e300],
    }
    columns = [PASS_ID, faker_column("score", "person_first_name")]
    rows = rows_by_id(columns, tmp_path, data=data)
    assert rows["1"]["score"] == rows["3"]["score"]
    assert rows["5"]["score"] == rows["6"]["score"]
    assert rows["4"]["score"] is None
    assert len({rows[i]["score"] for i in ("1", "2", "5", "7")}) > 1
    reversed_data = {k: list(reversed(v)) for k, v in data.items()}
    assert rows == rows_by_id(columns, tmp_path, data=reversed_data)


def test_naive_timestamp_source_runs_and_keys_by_value(tmp_path: Path) -> None:
    """A timezone-naive timestamp column failed with timezone_naive_datetime. It runs and keys by
    its wall-clock value."""
    data: dict[str, list[Any]] = {
        "id": ["1", "2", "3", "4"],
        "seen": [datetime(2024, 1, 1, 10), datetime(2024, 1, 2), datetime(2024, 1, 1, 10), None],
    }
    columns = [PASS_ID, faker_column("seen", "person_first_name")]
    rows = rows_by_id(columns, tmp_path, data=data)
    assert rows["1"]["seen"] == rows["3"]["seen"]
    assert rows["4"]["seen"] is None
    assert rows["1"]["seen"] != rows["2"]["seen"]


ROUTES = ["sequential", "out_of_core"]


@pytest.mark.parametrize("mode", ROUTES)
def test_orphan_bool_fk_keeps_its_fake_when_the_parent_row_appears(
    tmp_path: Path, mode: str
) -> None:
    """A boolean orphan under a boolean parent reaches the parent's handler as a boolean on every
    route (out-of-core folded it to the integer 1), so it keeps its fake once the parent row
    exists."""
    child = pa.array([True, False])
    orphan = fk_output(tmp_path / "a", pa.array([False]), child, mode)
    matched = fk_output(tmp_path / "b", pa.array([True, False]), child, mode)
    assert orphan == matched
    assert orphan["r0"] != orphan["r1"]


@pytest.mark.parametrize("mode", ["sequential"])
def test_orphan_float_fk_above_2_pow_53_keeps_its_fake(tmp_path: Path, mode: str) -> None:
    """A float key of 2**54 is an integer; the orphan and the parent row key alike. (`hash` refuses
    floats, so the out-of-core route has no float parent key; its domain rule is in the law test.)"""
    big = 2.0**54
    child = pa.array([big])
    orphan = fk_output(tmp_path / "a", pa.array([1.0]), child, mode)
    matched = fk_output(tmp_path / "b", pa.array([1.0, big]), child, mode)
    assert orphan == matched


@pytest.mark.parametrize("flip", [False, True])
def test_dotted_names_share_the_kind_scope(tmp_path: Path, flip: bool) -> None:
    """The kind scope names the provider, not the table or column, so dotted table and column names
    cannot make two columns of one provider disagree. Table `sales.eu` + column `name` and table
    `sales` + column `eu.name` share one scope and so one fake per source value."""
    pairs = [("sales.eu", "name"), ("sales", "eu.name")]
    if flip:
        pairs.reverse()
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            t: {"type": "file", "format": "csv", "has_header": True, "path": f"{t}.csv"}
            for t, _ in pairs
        },
        "tables": [
            {"name": t, "columns": [faker_column(c, "person_first_name")]} for t, c in pairs
        ],
        "targets": {t: {"type": "file", "format": "csv", "path": f"o-{t}.csv"} for t, _ in pairs},
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    namespaces = {t["name"]: t["columns"][0]["namespace"] for t in dump["tables"]}
    assert set(namespaces.values()) == {"kind/person_first_name/default/10000/default"}
