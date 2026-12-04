"""DATE-RANGE-SENTINEL S7 (AT-F1, AT-F2, AT-F4 and the known limits of section 6.8).

A declared sentinel date is counted exactly at fit time, kept out of the ordinary range and bins,
and emitted at its observed rate by both fitted date generators (Q3). A generation declaration the
fit did not cover, a recorded date with no declaration, a legacy snapshot and a forged block are
all refused, and no refusal quotes a date or a count."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.generation._plan_entry import generate_tables
from decoy_engine.generation._window_admission import (
    GenerationAdmissionError,
    classify_window_table,
)
from decoy_engine.generation.statistical import (
    StatisticalSpecError,
    check_degenerate,
    load_spec,
    sample_column,
    spec_from_dict,
    spec_to_dict,
)
from decoy_engine.generation.window import classify_window, generate_rows
from decoy_engine.generators.columns import ColumnGenerator
from decoy_engine.plan import compile_plan
from decoy_engine.profile import Profile
from decoy_engine.profiling._snapshot_values import distribution_snapshot_document

FAR = date(9999, 12, 31)
FAR_TEXT = "9999-12-31"
ROWS = 1000


def _profile() -> Profile:
    return Profile(
        schema_version=1,
        tables=(),
        relationships=(),
        profiled_at=datetime.now(timezone.utc),
        decoy_engine_version="test",
    )


def _fit(
    cells: list[Any], declared: list[str] | None = None, *, column: str = "end"
) -> dict[str, Any]:
    frame = pd.DataFrame({column: pd.Series(cells, dtype=object)})
    kwargs: dict[str, Any] = {}
    if declared is not None:
        kwargs["preserve_values_by_column"] = {column: declared}
    return distribution_snapshot_document(frame, include_values=True, **kwargs)


def _plan(
    tmp_path: Path, doc: dict[str, Any], col_extra: dict[str, Any], *, rows: int = ROWS
) -> Any:
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    col = {"name": "end", "type": "statistical", "snapshot_file": str(path), **col_extra}
    cfg = {
        "global_settings": {"seed": 11},
        "tables": [{"name": "t", "row_count": rows, "generate_columns": [col]}],
    }
    return compile_plan(cfg, _profile(), decoy_engine_version="test", sources=NO_SOURCES)


def _generate(plan: Any, column: str = "end") -> list[Any]:
    return generate_tables(plan)["t"].column(column).to_pylist()


def _interval(n: int, p: float, tail: float = 0.0005) -> tuple[int, int]:
    """The central 99.9 percent range of Binomial(n, p), from the exact distribution."""
    pmf = [math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(n + 1)]
    low, acc = 0, 0.0
    while acc + pmf[low] < tail:
        acc += pmf[low]
        low += 1
    high, acc = n, 0.0
    while acc + pmf[high] < tail:
        acc += pmf[high]
        high -= 1
    return low, high


def _ordinary(start: date, count: int, step: int = 3) -> list[date]:
    return [date.fromordinal(start.toordinal() + i * step) for i in range(count)]


def _day(value: Any) -> date:
    return value.date() if isinstance(value, datetime) else value


# ---- AT-F1: the undeclared controls hold through S7 --------------------------------------------


def _f1_frames() -> dict[str, pd.DataFrame]:
    stamps = np.array(["2020-04-01"] * 1000 + ["9999-12-31"], dtype="datetime64[s]")
    dates = pd.Series([date(2020, 4, 1)] * 1000 + [FAR], dtype=object)
    return {
        "datetime64": pd.DataFrame({"end": stamps}),
        "date_objects": pd.DataFrame({"end": dates}),
    }


@pytest.mark.parametrize("name", ["datetime64", "date_objects"])
def test_at_f1_an_undeclared_live_9999_bin_compiles_and_samples_but_window_admission_refuses(
    name: str, tmp_path: Path
) -> None:
    doc = distribution_snapshot_document(_f1_frames()[name], include_values=True)
    plan = _plan(tmp_path, doc, {}, rows=10)
    assert len(_generate(plan)) == 10
    spec = load_spec({"name": "end", "type": "statistical"}, snapshot=doc)
    cfg = {
        "tables": [
            {
                "name": "t",
                "row_count": 10,
                "generate_columns": [{"name": "end", "type": "statistical"}],
            }
        ]
    }
    with pytest.raises(GenerationAdmissionError) as caught:
        classify_window_table(cfg, "t", statistical_specs={("t", "end"): spec})
    assert caught.value.code == reasons.plan.GENERATION_UNBOUNDED_COLUMN


# ---- AT-F2: the round trip, statistical generator ----------------------------------------------


def _check_rate(values: list[Any], sentinel: date, p: float) -> int:
    non_null = [v for v in values if v is not None]
    hits = sum(1 for v in non_null if _day(v) == sentinel)
    low, high = _interval(len(non_null), p)
    assert low <= hits <= high, (hits, len(non_null), low, high)
    return hits


def test_at_f2_a_far_sentinel_round_trips_at_its_observed_rate(tmp_path: Path) -> None:
    cells = _ordinary(date(2020, 1, 1), 600) + [FAR] * 400 + [None] * 100
    doc = _fit(cells, [FAR_TEXT])
    stats = doc["columns"]["end"]["stats"]
    assert stats["sentinels"] == [{"date": FAR_TEXT, "count": 400}]
    assert stats["max"] < "9999"
    assert all(b["end_year"] < 9999 for b in stats["year_bins"])
    assert sum(b["count"] for b in stats["year_bins"]) == 600
    values = _generate(_plan(tmp_path, doc, {"preserve_values": [FAR_TEXT]}))
    assert len(values) == ROWS
    _check_rate(values, FAR, 0.4)
    ordinary = [v for v in values if v is not None and _day(v) != FAR]
    assert ordinary and all(_day(v).year < 9999 for v in ordinary)
    assert any(v is None for v in values)


def test_at_f2_an_in_range_sentinel_shares_its_year_with_ordinary_dates(tmp_path: Path) -> None:
    sentinel = date(1900, 1, 1)
    cells = _ordinary(date(1899, 6, 1), 400, step=2) + [sentinel] * 100
    doc = _fit(cells, ["1900-01-01"])
    values = _generate(_plan(tmp_path, doc, {"preserve_values": ["1900-01-01"]}))
    # A second path onto the declared day would push the count above its observed rate.
    _check_rate(values, sentinel, 0.2)


def test_at_f2_an_all_sentinel_column_emits_only_the_sentinel(tmp_path: Path) -> None:
    doc = _fit([FAR] * 50 + [None] * 5, [FAR_TEXT])
    values = _generate(_plan(tmp_path, doc, {"preserve_values": [FAR_TEXT]}, rows=200))
    non_null = [v for v in values if v is not None]
    assert non_null and set(non_null) == {FAR}  # plain dates, not midnight datetimes


def test_at_f2_an_all_null_column_with_a_declaration_emits_nulls(tmp_path: Path) -> None:
    frame = pd.DataFrame({"end": pd.Series([pd.NaT] * 6, dtype="datetime64[ns]")})
    doc = distribution_snapshot_document(
        frame, include_values=True, preserve_values_by_column={"end": [FAR_TEXT]}
    )
    values = _generate(_plan(tmp_path, doc, {"preserve_values": [FAR_TEXT]}, rows=20))
    assert values == [None] * 20


def test_at_f2_a_declared_date_with_zero_observed_rows_draws_none(tmp_path: Path) -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 300), [FAR_TEXT])
    assert doc["columns"]["end"]["stats"]["sentinels"] == [{"date": FAR_TEXT, "count": 0}]
    values = _generate(_plan(tmp_path, doc, {"preserve_values": [FAR_TEXT]}))
    assert all(_day(v).year < 9999 for v in values if v is not None)


def test_at_f2_two_declared_dates_keep_their_own_rates(tmp_path: Path) -> None:
    cells = _ordinary(date(2020, 1, 1), 500) + [FAR] * 300 + [date(1900, 1, 1)] * 200
    declared = ["1900-01-01", FAR_TEXT]
    doc = _fit(cells, declared)
    values = _generate(_plan(tmp_path, doc, {"preserve_values": declared}))
    _check_rate(values, FAR, 0.3)
    _check_rate(values, date(1900, 1, 1), 0.2)


def test_at_f2_a_pinned_plan_round_trips_the_spec(tmp_path: Path) -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 60) + [FAR] * 40, [FAR_TEXT])
    spec = load_spec({"name": "end", "preserve_values": [FAR_TEXT]}, snapshot=doc)
    back = spec_from_dict(json.loads(json.dumps(spec_to_dict(spec))))
    assert back == spec
    a = sample_column(spec, 50, col_seed=5)
    assert a == sample_column(back, 50, col_seed=5)


def test_at_f2_a_restored_spec_with_a_forged_block_is_refused(tmp_path: Path) -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 60) + [FAR] * 40, [FAR_TEXT])
    spec = load_spec({"name": "end", "preserve_values": [FAR_TEXT]}, snapshot=doc)
    data = json.loads(json.dumps(spec_to_dict(spec)))
    data["stats"]["sentinels"][0]["count"] = True
    with pytest.raises(StatisticalSpecError) as caught:
        spec_from_dict(data)
    assert FAR_TEXT not in str(caught.value)


# ---- AT-F2: declaration and block refusals -----------------------------------------------------

MISMATCH = reasons.plan.STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH
REDACTED = reasons.plan.STATISTICAL_SNAPSHOT_VALUES_REDACTED


def _refused(doc: dict[str, Any], col: dict[str, Any]) -> StatisticalSpecError:
    with pytest.raises(StatisticalSpecError) as caught:
        spec = load_spec({"name": "end", **col}, snapshot=doc)
        check_degenerate(spec)
    err = caught.value
    text = str(err) + repr(err)
    assert "9999" not in text and "1900" not in text and "400" not in text
    assert err.__cause__ is None
    return err


def _good_doc() -> dict[str, Any]:
    return _fit(_ordinary(date(2020, 1, 1), 60) + [FAR] * 40, [FAR_TEXT])


def test_a_recorded_date_with_no_declaration_is_refused() -> None:
    assert _refused(_good_doc(), {}).code == MISMATCH


def test_a_declaration_the_fit_did_not_cover_is_refused() -> None:
    err = _refused(_good_doc(), {"preserve_values": [FAR_TEXT, "1900-01-01"]})
    assert err.code == MISMATCH


def test_a_different_declared_date_is_refused() -> None:
    assert _refused(_good_doc(), {"preserve_values": ["1900-01-01"]}).code == MISMATCH


def test_a_declaration_on_a_legacy_snapshot_needs_a_refit() -> None:
    legacy = distribution_snapshot_document(
        pd.DataFrame({"end": pd.Series(_ordinary(date(2020, 1, 1), 60), dtype=object)}),
        include_values=True,
    )
    assert _refused(legacy, {"preserve_values": [FAR_TEXT]}).code == MISMATCH


def test_a_declaration_with_a_bad_literal_is_refused() -> None:
    assert _refused(_good_doc(), {"preserve_values": ["9999-13-45"]}).code == MISMATCH


def _forge(doc: dict[str, Any], edit: Any) -> dict[str, Any]:
    out = json.loads(json.dumps(doc))
    edit(out)
    return out


FORGERIES = {
    "bool_count": lambda d: d["columns"]["end"]["stats"]["sentinels"][0].update(count=True),
    "str_count": lambda d: d["columns"]["end"]["stats"]["sentinels"][0].update(count="40"),
    "negative_count": lambda d: d["columns"]["end"]["stats"]["sentinels"][0].update(count=-40),
    "inflated_count": lambda d: d["columns"]["end"]["stats"]["sentinels"][0].update(count=4000),
    "ordinary_mass_off": lambda d: d["columns"]["end"]["stats"]["year_bins"][0].update(count=5),
    "duplicate_day": lambda d: d["columns"]["end"]["stats"]["sentinels"].append(
        {"date": FAR_TEXT, "count": 0}
    ),
    "non_canonical_day": lambda d: d["columns"]["end"]["stats"]["sentinels"][0].update(
        date="9999-12-31T00:00:00"
    ),
    "not_a_list": lambda d: d["columns"]["end"]["stats"].update(sentinels="nope"),
}


@pytest.mark.parametrize("name", FORGERIES)
def test_a_forged_sentinel_block_is_refused_value_free(name: str) -> None:
    forged = _forge(_good_doc(), FORGERIES[name])
    assert _refused(forged, {"preserve_values": [FAR_TEXT]}).code == MISMATCH


@pytest.mark.parametrize("marker", ["missing", "wrong", "redacted"])
def test_a_sentinel_block_without_the_raw_marker_is_refused(marker: str) -> None:
    def edit(d: dict[str, Any]) -> None:
        if marker == "missing":
            del d["value_policy"]
        elif marker == "wrong":
            d["value_policy"] = "banana"
        else:
            d["value_policy"] = "redacted"

    forged = _forge(_good_doc(), edit)
    assert _refused(forged, {"preserve_values": [FAR_TEXT]}).code == REDACTED


def test_a_block_with_a_missing_redacted_columns_list_is_refused() -> None:
    forged = _forge(_good_doc(), lambda d: d.pop("redacted_columns", None))
    err = _refused(forged, {"preserve_values": [FAR_TEXT]})
    assert err.code in (REDACTED, MISMATCH)


def test_a_snapshot_with_no_marker_keys_and_no_block_still_loads() -> None:
    legacy = _forge(
        _fit(_ordinary(date(2020, 1, 1), 60)),
        lambda d: (d.pop("value_policy"), d.pop("redacted_columns")),
    )
    spec = load_spec({"name": "end"}, snapshot=legacy)
    check_degenerate(spec)


# ---- AT-F2: the distribution generator ---------------------------------------------------------


def _dist_cfg(doc: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "name": "end",
        "type": "distribution",
        "snapshot_document": doc,
        "source_column": "end",
        "preserve_values": [FAR_TEXT],
        **extra,
    }


def test_at_f2_the_distribution_generator_emits_the_sentinel_at_its_rate() -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 600) + [FAR] * 400, [FAR_TEXT])
    out = ColumnGenerator(seed=3).generate_column(ROWS, _dist_cfg(doc), "t", {})
    values = list(out)
    assert len(values) == ROWS
    _check_rate(values, FAR, 0.4)
    assert all(_day(v).year < 9999 for v in values if _day(v) != FAR)


def test_at_f2_the_distribution_generator_excludes_an_in_range_day_from_the_ordinary_draw() -> None:
    sentinel = date(1900, 1, 1)
    doc = _fit(_ordinary(date(1899, 6, 1), 400, step=2) + [sentinel] * 100, ["1900-01-01"])
    cfg = _dist_cfg(doc, preserve_values=["1900-01-01"])
    values = list(ColumnGenerator(seed=3).generate_column(ROWS, cfg, "t", {}))
    _check_rate(values, sentinel, 0.2)


def test_at_f2_the_distribution_generator_refuses_a_bare_sentinel_block() -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 60) + [FAR] * 40, [FAR_TEXT])
    cfg = {"name": "end", "type": "distribution", "snapshot": doc["columns"]["end"]}
    with pytest.raises(StatisticalSpecError) as caught:
        ColumnGenerator(seed=3).generate_column(5, cfg, "t", {})
    assert caught.value.code == MISMATCH
    assert "9999" not in str(caught.value)


def test_at_f2_the_distribution_generator_refuses_an_uncovered_declaration() -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 60) + [FAR] * 40, [FAR_TEXT])
    with pytest.raises(StatisticalSpecError) as caught:
        ColumnGenerator(seed=3).generate_column(
            5, _dist_cfg(doc, preserve_values=["1900-01-01"]), "t", {}
        )
    assert caught.value.code == MISMATCH


def test_the_bare_distribution_entry_still_works_for_ordinary_snapshots() -> None:
    doc = _fit(_ordinary(date(2020, 1, 1), 60))
    snap = {"kind": "datetime", **doc["columns"]["end"]["stats"]}
    out = ColumnGenerator(seed=3)._generate_distribution_datetime(
        5, {"kind": "datetime", **snap}, 1
    )
    assert len(out) == 5


# ---- AT-F4: a windowed_date over a sentinel-bearing anchor -------------------------------------


def _anchor_plan(tmp_path: Path, *, declare: bool) -> Any:
    doc = _fit(_ordinary(date(2020, 1, 1), 60) + [FAR] * 40, [FAR_TEXT], column="start")
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    end: dict[str, Any] = {
        "name": "end",
        "type": "windowed_date",
        "anchor": "start",
        "min_days": 1,
        "max_days": 30,
    }
    if declare:
        end["preserve_values"] = [FAR_TEXT]
    start = {
        "name": "start",
        "type": "statistical",
        "snapshot_file": str(path),
        "preserve_values": [FAR_TEXT],
    }
    cfg = {
        "global_settings": {"seed": 21},
        "tables": [{"name": "t", "row_count": 300, "generate_columns": [start, end]}],
    }
    return compile_plan(cfg, _profile(), decoy_engine_version="test", sources=NO_SOURCES)


def test_at_f4_the_anchor_admits_on_its_ordinary_range_and_a_sentinel_anchor_keeps_its_date(
    tmp_path: Path,
) -> None:
    plan = _anchor_plan(tmp_path, declare=True)
    assert classify_window(plan, "t").is_class_a
    table = generate_tables(plan)["t"]
    starts, ends = table.column("start").to_pylist(), table.column("end").to_pylist()
    far_rows = [i for i, s in enumerate(starts) if s is not None and _day(s) == FAR]
    assert far_rows
    assert all(ends[i] == FAR_TEXT for i in far_rows)
    other = [i for i in range(len(starts)) if i not in far_rows and ends[i] is not None]
    assert other and all(not str(ends[i]).startswith("9999") for i in other)
    window = generate_rows(plan, table="t", offset=10, count=50, seed=21).table
    assert window.column("end").to_pylist() == ends[10:60]


def test_at_f4_a_sentinel_anchor_without_the_derived_declaration_is_refused_at_admission(
    tmp_path: Path,
) -> None:
    plan = _anchor_plan(tmp_path, declare=False)
    with pytest.raises(GenerationAdmissionError) as caught:
        classify_window(plan, "t")
    assert caught.value.code == reasons.plan.GENERATION_UNBOUNDED_COLUMN
    assert caught.value.prop == "anchor"
    assert "9999" not in str(caught.value)


# ---- the known limits of section 6.8 -----------------------------------------------------------

UNBOUNDED = reasons.plan.GENERATION_UNBOUNDED_COLUMN
EQUAL_BOUNDS = {
    "nanosecond_digits": "2020-05-05T10:00:00.123456789",
    "utc_offset": "2020-05-05T10:00:00+01:00",
}


def _bound_spec(text: str) -> Any:
    return spec_from_dict(
        {
            "column": "c",
            "source_column": "c",
            "kind": "datetime",
            "dtype": "datetime64[ns]",
            "stats": {
                "min": text,
                "max": text,
                "year_bins": [{"year": 2020, "count": 5}],
            },
            "other_mode": "redistribute",
            "condition_on": None,
            "joint": None,
            "parent_first": True,
        }
    )


@pytest.mark.parametrize("name", EQUAL_BOUNDS)
def test_a_bound_the_sampler_cannot_hold_is_refused_coded_at_every_door(name: str) -> None:
    spec = _bound_spec(EQUAL_BOUNDS[name])
    for call in (
        lambda: check_degenerate(spec),
        lambda: sample_column(spec, 5, col_seed=1),
    ):
        with pytest.raises(StatisticalSpecError) as caught:
            call()
        assert caught.value.code == UNBOUNDED
        assert "2020" not in str(caught.value)
    cfg = {
        "tables": [
            {
                "name": "t",
                "row_count": 5,
                "generate_columns": [{"name": "c", "type": "statistical"}],
            }
        ]
    }
    with pytest.raises(GenerationAdmissionError) as admitted:
        classify_window_table(cfg, "t", statistical_specs={("t", "c"): spec})
    assert admitted.value.code == UNBOUNDED
    assert "2020" not in str(admitted.value)


def test_a_microsecond_bound_still_samples_inside_its_range() -> None:
    spec = _bound_spec("2020-05-05T10:00:00.123456")
    out = sample_column(spec, 20, col_seed=1)
    assert all(v == datetime(2020, 5, 5, 10, 0, 0, 123456) for v in out)
