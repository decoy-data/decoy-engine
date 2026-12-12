"""KEY-ONE E3 review fixes: float and naive-timestamp sources, boolean foreign keys, and dotted
table or column names under the value-keyed `faker` default."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_one._digests import faker_column
from tests.acceptance.key_one._helpers import rows_by_id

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


def _bool_fk_output(tmp_path: Path, parent_ids: list[bool]) -> Any:
    """Child rows `True` and `False` under a default-faker bool parent key and `remap`."""
    parent = pa.table({"flag": parent_ids})
    child = pa.table({"row": ["a", "b"], "flag_ref": [True, False]})
    pacsv.write_csv(parent, tmp_path / "parent.csv")
    pacsv.write_csv(child, tmp_path / "child.csv")
    source = {"type": "file", "format": "csv", "has_header": True}
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            "parent": {**source, "path": str(tmp_path / "parent.csv")},
            "child": {**source, "path": str(tmp_path / "child.csv")},
        },
        "tables": [
            {"name": "parent", "columns": [faker_column("flag", "person_first_name")]},
            {
                "name": "child",
                "columns": [
                    {"name": "row", "strategy": "passthrough"},
                    faker_column("flag_ref", "person_first_name"),
                ],
            },
        ],
        "targets": {
            "parent": {"type": "file", "format": "csv", "path": str(tmp_path / "po.csv")},
            "child": {"type": "file", "format": "csv", "path": str(tmp_path / "co.csv")},
        },
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["flag"]},
                "children": [{"table": "child", "columns": ["flag_ref"]}],
                "orphan_policy": "remap",
                "namespace": "flag_ns",
            }
        ],
    }
    result = run_pipeline(
        PipelineConfig.model_validate(config).model_dump(),
        sources={"parent": parent, "child": child},
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode="sequential",
    )
    return {r["row"]: r["flag_ref"] for r in result.outputs["child"].to_pylist()}


def test_orphan_bool_fk_keeps_its_fake_when_the_parent_row_appears(tmp_path: Path) -> None:
    """An orphan child `True` reached the parent's handler as the integer 1, so its fake changed
    once the parent held `True`. It now reaches the handler as `True` and keeps the same fake."""
    orphan = _bool_fk_output(tmp_path, [False])
    matched = _bool_fk_output(tmp_path, [True, False])
    assert orphan["a"] == matched["a"]
    assert orphan["b"] == matched["b"]
    assert orphan["a"] != orphan["b"]


@pytest.mark.parametrize("flip", [False, True])
def test_dotted_names_do_not_share_a_mapping(tmp_path: Path, flip: bool) -> None:
    """Table `sales.eu` + column `name` and table `sales` + column `eu.name` are two columns: they
    get two namespaces, so one source value gets two independent fakes."""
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
    assert len(set(namespaces.values())) == 2
    assert namespaces["sales.eu"] == "sales\\.eu.name"
    assert namespaces["sales"] == "sales.eu\\.name"
