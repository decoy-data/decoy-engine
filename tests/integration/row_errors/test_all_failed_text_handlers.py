"""E6b: `top_code` and text `nested` write text, so a column where every cell failed stays text on
the adapter's own return and on sequential publication, while an unrelated all-null column of the
same strategy stays null. A failed binary `code_set` cell keeps its bytes in quarantine although
the all-failed field is repaired to text."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._pipeline import run_pipeline
from tests.integration.row_errors._jobs import int_job, jsonl
from tests.integration.row_errors.test_all_failed_schema import ROUTES, _Route, _sequential
from tests.unit.execution import _multi_table_support as mt


def _top_code(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "top_code", "provider_config": {"preset": "hipaa_age"}}


def _nested(name: str) -> dict[str, Any]:
    rule = {"target": "$.email", "strategy": "redact"}
    return {"name": name, "strategy": "nested", "provider_config": {"rules": [rule]}}


def _types(out: pa.Table) -> tuple[pa.DataType, pa.DataType]:
    return out.schema.field("v").type, out.schema.field("quiet").type


@ROUTES
def test_top_code_where_every_cell_fails_stays_text(tmp_path: Path, route: _Route) -> None:
    # The plan is compiled over an integer column; the run reads text cells no number parses
    # from, so the handler records a format error for each and leaves the cell in place.
    compiled = pa.table(
        {"v": pa.array([1, 2], pa.int64()), "quiet": pa.array([None, None], pa.int64())}
    )
    cfg, _ = mt.build_job(tmp_path, {"t": ([_top_code("v"), _top_code("quiet")], compiled)})
    run = pa.table(
        {"v": pa.array(["abc", "def"], pa.string()), "quiet": pa.array([None, None], pa.string())}
    )
    assert _types(route(tmp_path, cfg, {"t": run})) == (pa.string(), pa.null())


@ROUTES
def test_text_nested_where_every_cell_is_malformed_stays_text(
    tmp_path: Path, route: _Route
) -> None:
    table = pa.table(
        {
            "v": pa.array(["{not json", "[1,"], pa.string()),
            "quiet": pa.array([None, None], pa.string()),
        }
    )
    cfg, sources = mt.build_job(tmp_path, {"t": ([_nested("v"), _nested("quiet")], table)})
    assert _types(route(tmp_path, cfg, sources)) == (pa.string(), pa.null())


_BYTES = [b"zzz", b"yyy"]


def test_failed_binary_code_set_cells_keep_their_bytes_in_quarantine(tmp_path: Path) -> None:
    cfg, sources, qpath = int_job(tmp_path, _BYTES, arrow=pa.binary())  # type: ignore[arg-type]
    result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert result.outputs["t"].schema.field("code").type == pa.string()
    # Main's JSONL form for a failed bytes cell: the serializer's text of the bytes object.
    assert [e["code"] for e in jsonl(qpath)] == [str(b) for b in _BYTES]


def test_sequential_binary_code_set_cells_keep_their_bytes_in_quarantine(tmp_path: Path) -> None:
    cfg, sources, _qpath = int_job(tmp_path, _BYTES, arrow=pa.binary())  # type: ignore[arg-type]
    cfg, sources = mt.build_job(tmp_path, {"t": (cfg["tables"][0]["columns"], sources["t"])})
    out = _sequential(tmp_path, cfg, sources)
    assert out.schema.field("code").type == pa.string()
    assert [e["code"] for e in jsonl(tmp_path / "seq-q.jsonl")] == [str(b) for b in _BYTES]


@pytest.mark.parametrize("kind", [pa.string(), pa.large_string()], ids=["string", "large"])
@pytest.mark.parametrize("value", [b"zzz", "zzz"], ids=["bytes", "text"])
def test_the_overlay_keeps_a_failed_cell_in_a_text_field_as_captured(
    value: Any, kind: pa.DataType
) -> None:
    from decoy_engine.execution._row_errors import FailedCells

    cells = FailedCells()
    cells.keep("t", 0, "code", value)
    got = cells.overlay("t", 0, pa.schema([("code", kind)]))["code"]
    assert (type(got), got) == (type(value), value)
