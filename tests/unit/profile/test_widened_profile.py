"""DATE-SHIFT-TYPED S1b-2b: a widened column profiles like its in-range twin, and is never written.

AT-8 (walk label scope), AT-12a (capacity), AT-16 (profile of a relabelled field) and AT-10
(a widened type never reaches a writer).
"""

from __future__ import annotations

import json
import random
import traceback
from pathlib import Path
from typing import Any, get_args

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._pandas_meta import WIDENED_ATTR
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.execution.capacity import estimate_job_capacity
from decoy_engine.internal.pandas_compat import WidenedTypeName, arrow_to_frame, widened_columns
from decoy_engine.io import SourceDateUnrepresentableError
from decoy_engine.profile._readers import build_profile_source
from decoy_engine.profile._readers_resident import ResidentTableSource
from decoy_engine.profile._source import _profile_one_source
from decoy_engine.profile._walk import walk_dataframe
from decoy_engine.profiling import profile_columns, redact_profile_dict

FAR = 2_932_897  # 10000-01-01
LAST = FAR - 1  # 9999-12-31, the last day the source check admits


def _date32(*days: int | None) -> pa.Array:
    return pa.array(days, pa.int32()).cast(pa.date32())


def _wide(table: pa.Table) -> pd.DataFrame:
    return arrow_to_frame(table, on_unrepresentable=source_column_unrepresentable(), widen=True)


def _walk(frame: pd.DataFrame) -> Any:
    return walk_dataframe(
        frame,
        table_name="t",
        declared_pk_cols=frozenset(),
        fk_specs={},
        sample_rows=100,
        rng=random.Random(0),
    )


def _dtypes(profile: Any) -> dict[str, str]:
    return {c.name: c.dtype for c in profile.columns}


# ------------------------------------------------------------------ AT-8


def test_at8_a_widened_column_labels_object_like_its_in_range_twin() -> None:
    far = _wide(pa.table({"far": _date32(FAR, 0), "near": _date32(1, 0)}))
    assert _dtypes(_walk(far)) == {"far": "object", "near": "object"}
    time = _wide(pa.table({"t": pa.array([1, 2], pa.time64("ns"))}))
    assert _dtypes(_walk(time)) == {"t": "object"}


def test_at8_a_caller_frame_with_a_real_datetime_column_keeps_its_label() -> None:
    frame = pd.DataFrame({"d": pd.Series(["2020-01-01"], dtype="datetime64[ms]")})
    assert _dtypes(_walk(frame)) == {"d": "datetime64[ns]"}


# ------------------------------------------------------------------ AT-12a


def test_at12_capacity_completes_on_a_scalar_far_date(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"d": _date32(FAR, 0), "e": ["a", "b"]}), path)
    config = {
        "version": 2,
        "global_settings": {"job_name": "j", "seed": 7},
        "sources": {"t": {"type": "file", "path": str(path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "d", "strategy": "passthrough"},
                    {"name": "e", "strategy": "passthrough"},
                ],
            }
        ],
    }
    assert estimate_job_capacity(config, tmp_path) is not None


# ------------------------------------------------------------------ AT-16


def _relabelled(values: pa.Array) -> pa.Table:
    """Field `foo` carries the pandas label `logical`."""
    table = pa.Table.from_pandas(
        pd.DataFrame({"logical": [0, 1], "n": [0, 1]}), preserve_index=False
    )
    meta = json.loads(table.schema.metadata[b"pandas"])
    for entry in meta["columns"]:
        if entry["field_name"] == "logical":
            entry["field_name"] = "foo"
    table = table.rename_columns(["foo", "n"]).set_column(0, "foo", values)
    return table.replace_schema_metadata({b"pandas": json.dumps(meta).encode()})


def _profile(kind: str, table: pa.Table, tmp_path: Path) -> Any:
    if kind == "resident":
        reader: Any = ResidentTableSource(table)
    else:
        path = tmp_path / f"{kind}.parquet"
        pq.write_table(table, path)
        reader = build_profile_source({"type": "file", "format": "parquet", "path": str(path)})
    return _profile_one_source(
        reader,
        table_name="t",
        declared_pk_cols=frozenset(),
        fk_specs={},
        sample_rows=100,
        residency="bounded",
        rng=random.Random(0),
        source_format="table",
    )


@pytest.mark.parametrize("kind", ["resident", "local"])
def test_at16_a_relabelled_far_date_profiles_like_its_twin(kind: str, tmp_path: Path) -> None:
    far = _profile(kind, _relabelled(_date32(0, FAR)), tmp_path)
    twin = _profile(kind, _relabelled(_date32(0, 1)), tmp_path)
    assert [c.name for c in far.columns] == ["logical", "n"]
    assert far.columns[0].dtype == "object"
    assert far == twin


# ------------------------------------------------------------------ AT-10


def _text(exc: BaseException) -> str:
    return "".join(traceback.format_exception(exc)) + repr(exc) + str(exc)


def _pipeline(tmp_path: Path, source: str, day: int = LAST) -> tuple[str, Any]:
    table = pa.table({"d": _date32(day, 0, 1), "e": ["a@x.test", "b@x.test", "c@x.test"]})
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    target = tmp_path / "out.parquet"
    config = {
        "version": 2,
        "global_settings": {"job_name": "at10", "seed": 1},
        "sources": {"t": {"type": "file", "path": str(path), "format": "parquet"}},
        "targets": {"t": {"type": "file", "path": str(target), "format": "parquet"}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "d", "strategy": "passthrough"},
                    {"name": "e", "strategy": "redact"},
                ],
            }
        ],
    }
    sources = {"t": table if source == "resident" else pq.read_table(path)}
    try:
        result = run_pipeline(config, sources, engine_version="0.1.0")
    except (ExecutionError, SourceDateUnrepresentableError) as exc:
        for leak in ("10000", "2932897"):
            assert leak not in _text(exc)
        return "coded", exc.code
    return "success", result.outputs["t"]


@pytest.mark.parametrize("source", ["resident", "file"])
def test_at10_no_widened_type_is_written(tmp_path: Path, source: str) -> None:
    outcome, detail = _pipeline(tmp_path, source)
    # Both routes carry the date column in Arrow, so the job succeeds and `d` stays a `date32`.
    assert outcome == "success"
    assert detail.schema.field("d").type == pa.date32()
    assert detail.column("d").combine_chunks().equals(_date32(LAST, 0, 1))


@pytest.mark.parametrize("source", ["resident", "file"])
def test_at10_a_day_past_9999_is_refused_at_the_source(tmp_path: Path, source: str) -> None:
    # The fixture used to carry year 10000 through. It is not a date the engine can hold, so the
    # source check refuses it with the date code; 9999-12-31 above is the admitted extreme.
    assert _pipeline(tmp_path, source, day=FAR) == ("coded", "source_date_unrepresentable")


# ------------------------------------------------- fix round: redaction, forged record, registry


@pytest.mark.parametrize("name", get_args(WidenedTypeName))
def test_redaction_keeps_each_registry_name(name: str) -> None:
    doc = {"fields": [{"name": "d", "source_arrow_type": name}]}
    assert redact_profile_dict(doc)["fields"][0]["source_arrow_type"] == name


@pytest.mark.parametrize("cell", ["CANARY", "time64[us]", "date32", 7, ["date32[day]"]])
def test_redaction_drops_a_source_arrow_type_that_is_not_a_registry_name(cell: Any) -> None:
    out = redact_profile_dict({"fields": [{"name": "d", "source_arrow_type": cell}]})
    assert "CANARY" not in json.dumps(out)
    assert out["fields"][0].get("source_arrow_type") != cell


@pytest.mark.parametrize("bad", [[], {}, "CANARY", "time64[us]"])
def test_a_forged_widened_record_does_not_reach_the_profile(bad: Any) -> None:
    frame = pd.DataFrame({"d": [1, 2]})
    frame.attrs[WIDENED_ATTR] = {"d": bad}
    assert widened_columns(frame) == {}
    profile = profile_columns(frame, "t")
    assert all(f.source_arrow_type is None for f in profile.fields)
