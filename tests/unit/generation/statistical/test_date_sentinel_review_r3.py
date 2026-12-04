"""DATE-RANGE-SENTINEL S7 review round 3: placement on open spans, bound text, plain-date schema."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.generation._plan_entry import generate_tables
from decoy_engine.generation.statistical import StatisticalSpecError, load_spec, sample_column
from decoy_engine.generators.columns import ColumnGenerator
from decoy_engine.plan import compile_plan
from decoy_engine.profile import Profile
from decoy_engine.profiling._snapshot_values import distribution_snapshot_document

UNBOUNDED = reasons.plan.GENERATION_UNBOUNDED_COLUMN
MARKER = "MARKERTEXT"
FAR = date(9999, 12, 31)


def _tokyo(stamps: list[str], declared: list[str]) -> dict[str, Any]:
    cells = pd.to_datetime(stamps).tz_localize("Asia/Tokyo")
    return distribution_snapshot_document(
        pd.DataFrame({"d": cells}),
        include_values=True,
        preserve_values_by_column={"d": declared},
    )


def _spec(doc: dict[str, Any], declared: list[str]) -> Any:
    return load_spec({"name": "d", "preserve_values": declared}, snapshot=doc)


def _plan(tmp_path: Path, doc: dict[str, Any], declared: list[str], rows: int = 20) -> Any:
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    col = {
        "name": "d",
        "type": "statistical",
        "snapshot_file": str(path),
        "preserve_values": declared,
    }
    cfg = {
        "global_settings": {"seed": 5},
        "tables": [{"name": "t", "row_count": rows, "generate_columns": [col]}],
    }
    profile = Profile(
        schema_version=1,
        tables=(),
        relationships=(),
        profiled_at=datetime.now(),
        decoy_engine_version="test",
    )
    return compile_plan(cfg, profile, decoy_engine_version="test", sources=NO_SOURCES)


def _chain_text(exc: BaseException) -> str:
    parts, seen = [], set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        parts += [str(cur), repr(cur)]
        cur = cur.__cause__ or cur.__context__
    return "\n".join(parts)


# 1. a declared day cuts only its own span; the bucket weights hold
def test_r3_a_declared_day_at_the_minimum_keeps_the_fitted_year_shares() -> None:
    days = ["2020-12-30"]
    doc = _tokyo(["2020-12-31 00:30", "2021-06-01 12:00"], days)
    values = sample_column(_spec(doc, days), 4000, col_seed=3)
    share = sum(v.year == 2020 for v in values) / len(values)
    assert 0.45 < share < 0.55, share
    assert all(v.date() != date(2020, 12, 30) for v in values)
    out = ColumnGenerator(seed=3).generate_column(
        4000,
        {
            "name": "d",
            "type": "distribution",
            "snapshot_document": doc,
            "source_column": "d",
            "preserve_values": days,
        },
        "t",
        {},
    )
    stamps = pd.to_datetime(out)
    assert 0.45 < float((stamps.dt.year == 2020).mean()) < 0.55
    assert not (stamps.dt.date == date(2020, 12, 30)).any()


# 2. a weighted year that sits wholly on declared days is refused on every route
def test_r3_a_weighted_year_wholly_on_a_declared_day_is_refused_everywhere(tmp_path: Path) -> None:
    days = ["2020-12-31"]
    doc = _tokyo(["2021-01-01 00:30", "2022-06-01 12:00"], days)
    with pytest.raises(StatisticalSpecError) as caught:
        sample_column(_spec(doc, days), 10, col_seed=1)
    assert caught.value.code == UNBOUNDED
    with pytest.raises(StatisticalSpecError) as dist:
        ColumnGenerator(seed=3).generate_column(
            10,
            {
                "name": "d",
                "type": "distribution",
                "snapshot_document": doc,
                "source_column": "d",
                "preserve_values": days,
            },
            "t",
            {},
        )
    assert dist.value.code == UNBOUNDED
    with pytest.raises(Exception) as compiled:
        _plan(tmp_path, doc, days)
    assert (
        UNBOUNDED in _chain_text(compiled.value) or getattr(compiled.value, "code", "") == UNBOUNDED
    )


# 3. a malformed bound never reaches an error text
def test_r3_a_malformed_bound_is_refused_value_free_on_every_route(tmp_path: Path) -> None:
    days = ["2030-01-01"]
    cells = pd.Series(pd.to_datetime(["2020-01-01", "2020-06-01", "2030-01-01"] * 20))
    doc = distribution_snapshot_document(
        pd.DataFrame({"d": cells}), include_values=True, preserve_values_by_column={"d": days}
    )
    doc["columns"]["d"]["stats"]["min"] = MARKER
    routes = [
        lambda: sample_column(_spec(doc, days), 5, col_seed=1),
        lambda: ColumnGenerator(seed=3).generate_column(
            5,
            {
                "name": "d",
                "type": "distribution",
                "snapshot_document": doc,
                "source_column": "d",
                "preserve_values": days,
            },
            "t",
            {},
        ),
        lambda: _plan(tmp_path, doc, days),
    ]
    for route in routes:
        with pytest.raises(Exception) as caught:
            route()
        assert MARKER not in _chain_text(caught.value)
    with pytest.raises(StatisticalSpecError):
        routes[0]()
    with pytest.raises(StatisticalSpecError):
        routes[1]()


# 4. an all-far plain-date column stays plain dates end to end
def test_r3_an_all_far_plain_date_column_is_day_resolution_date32(tmp_path: Path) -> None:
    frame = pd.DataFrame({"d": pd.Series([FAR] * 50 + [None] * 5, dtype=object)})
    doc = distribution_snapshot_document(
        frame, include_values=True, preserve_values_by_column={"d": ["9999-12-31"]}
    )
    assert doc["columns"]["d"]["cell_format"]["resolution"] == "day"
    table = generate_tables(_plan(tmp_path, doc, ["9999-12-31"], rows=60))["t"]
    assert table.schema.field("d").type == pa.date32()
    cells = [v for v in table.column("d").to_pylist() if v is not None]
    assert cells and all(type(v) is date for v in cells)


# 5. an ordinary range that is one declared far instant is a coded refusal
def test_r3_an_ordinary_range_on_the_last_declared_day_is_a_coded_refusal() -> None:
    days = ["9999-12-31"]
    cells = pd.Series(pd.to_datetime(["2020-01-01"] * 30 + ["2020-02-01"] * 30))
    doc = distribution_snapshot_document(
        pd.DataFrame({"d": cells}), include_values=True, preserve_values_by_column={"d": days}
    )
    col = doc["columns"]["d"]["stats"]
    col["min"] = col["max"] = "9999-12-31T04:00:00"
    col["year_bins"] = [{"start_year": 9999, "end_year": 9999, "count": 60}]
    spec = _spec(doc, days)
    with pytest.raises(StatisticalSpecError) as caught:
        sample_column(spec, 5, col_seed=1)
    assert caught.value.code == UNBOUNDED
