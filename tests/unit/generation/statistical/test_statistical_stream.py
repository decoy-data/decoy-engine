"""GEN-STREAM-ALL S3a-1: a fixed-width, unconditioned, unmasked `statistical` column streams.

The oracle is the whole-table generator (`_generate_tables_from_config`). Every streamed case first
asserts the core took the streamed route with no declines, then compares the committed Parquet
output with the oracle by schema and values.
"""

from __future__ import annotations

import dataclasses
import json
import tracemalloc
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import (
    _bounds,
    _fidelity_gate,
    _plan_entry,
    generated_lifecycle_terms,
    resident_floor_shortfall,
)
from decoy_engine.generation._admission import classify_plan
from decoy_engine.generation._statistical_column import warn_on_table_fidelity
from decoy_engine.generation._streamed import (
    GenerationResult,
    GenerationUnboundedError,
    run_generation,
)
from decoy_engine.generation.statistical import cell_format_arrow_type
from decoy_engine.generation.statistical._stream import FidelitySample, StatisticalStream
from decoy_engine.generation.stream._preflight import _preflight
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import plan_of
from tests.unit.generation.statistical._cf_support import fit

ROWS = 2_503
BATCHES = (1, 7, 500, 4096)
TYPES = {
    "qty": pa.int64(),
    "price": pa.float64(),
    "day": pa.date32(),
    "ts": pa.timestamp("us"),
}


def _frame(n: int = 1_500, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "qty": rng.integers(1, 500, n),
            "price": rng.normal(100.0, 20.0, size=n).round(2),
            "day": pd.Timestamp("2021-01-01") + pd.to_timedelta(rng.integers(0, 700, n), unit="D"),
            "ts": pd.Timestamp("2021-01-01")
            + pd.to_timedelta(rng.integers(0, 60_000_000, n), unit="s"),
            "tier": rng.choice(["gold", "silver", "bronze"], size=n),
            "note": [f"note {i} " + "x" * int(k) for i, k in enumerate(rng.integers(3, 40, n))],
        }
    )


def _snapshot(directory: Path, name: str = "snap.json", seed: int = 5) -> str:
    path = directory / name
    path.write_text(json.dumps(fit(_frame(seed=seed))), encoding="utf-8")
    return str(path)


def _stat(name: str, snap: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": "statistical",
        "snapshot_file": snap,
        "allow_real_categories": True,
        **extra,
    }


def _four(snap: str) -> list[dict[str, Any]]:
    return [_stat(name, snap) for name in TYPES]


def _parts(*tables: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    prepared = _plan_entry._prepare(plan_of(fx.config(list(tables))), "test")
    return prepared.config, prepared.run_kwargs()


def _streamed(
    config: dict[str, Any], kwargs: dict[str, Any], out: Path, batch: int | None = None, **run: Any
) -> tuple[GenerationResult, dict[str, pa.Table]]:
    result = run_generation(
        config,
        batch_rows=batch,
        legacy_kwargs=kwargs,
        sink=ParquetTransactionalSink(out),
        **run,
    )
    assert result.mode == "streamed"
    assert result.reason == "eligible"
    assert result.declines == ()
    assert result.tables is None
    return result, {p.stem: pq.read_table(p) for p in sorted(out.glob("*.parquet"))}


def _same(got: pa.Table, want: pa.Table) -> None:
    assert got.schema.names == want.schema.names
    assert [f.type for f in got.schema] == [f.type for f in want.schema]
    assert got.to_pylist() == want.to_pylist()


# T1 parity


@pytest.mark.parametrize("batch", BATCHES)
def test_streamed_values_equal_the_whole_table_draw(tmp_path: Path, batch: int) -> None:
    config, kwargs = _parts(fx.table("t", ROWS, _four(_snapshot(tmp_path))))
    want = _generate_tables_from_config(config, **kwargs)["t"]
    for name, arrow_type in TYPES.items():
        assert want.schema.field(name).type == arrow_type  # non-vacuity: the four types run
    _, got = _streamed(config, kwargs, tmp_path / "out", batch)
    _same(got["t"], want)


@pytest.mark.parametrize(
    ("rows", "extra"),
    [(1, {"null_probability": 1.0}), (0, {}), (1, {"null_probability": 0.5}), (5, {})],
    ids=["all_null", "zero_rows", "masked_one_row", "plain"],
)
def test_a_reference_rooted_in_a_statistical_column_runs_whole_table(
    tmp_path: Path, rows: int, extra: dict[str, Any]
) -> None:
    ref = {"name": "r", "type": "reference", "reference_table": "p", "reference_column": "qty"}
    config, kwargs = _parts(
        fx.table("p", 3, [_stat("qty", _snapshot(tmp_path))]),
        fx.table("c", rows, [{**ref, **extra}]),
    )
    want = _generate_tables_from_config(config, **kwargs)
    result = run_generation(
        config, legacy_kwargs=kwargs, sink=ParquetTransactionalSink(tmp_path / "o")
    )
    assert result.mode == "resident"
    assert "c.r:statistical_dependent" in result.declines
    assert result.tables is not None
    _same(result.tables["c"], want["c"])


@pytest.mark.parametrize(
    ("rows", "extra"), [(1, {"null_probability": 1.0}), (6, {})], ids=["all_null", "plain"]
)
def test_a_windowed_date_anchored_to_a_statistical_column_runs_whole_table(
    tmp_path: Path, rows: int, extra: dict[str, Any]
) -> None:
    win = {"name": "w", "type": "windowed_date", "anchor": "ts", "min_days": 1, "max_days": 3}
    config, kwargs = _parts(
        fx.table("t", rows, [_stat("ts", _snapshot(tmp_path)), {**win, **extra}])
    )
    want = _generate_tables_from_config(config, **kwargs)
    result = run_generation(
        config, legacy_kwargs=kwargs, sink=ParquetTransactionalSink(tmp_path / "o")
    )
    assert result.mode == "resident"
    assert "t.w:statistical_dependent" in result.declines
    assert result.tables is not None
    _same(result.tables["t"], want["t"])


# T2 seed


def test_the_seed_comes_from_the_pinned_digest_not_the_file(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path)
    config, kwargs = _parts(fx.table("t", 400, _four(snap)))
    want = _generate_tables_from_config(config, **kwargs)["t"]
    # (i) the file is replaced by another snapshot after compile
    Path(snap).write_text(json.dumps(fit(_frame(seed=99))), encoding="utf-8")
    _, replaced = _streamed(config, kwargs, tmp_path / "o1", 64)
    _same(replaced["t"], want)
    # (ii) the file is gone
    Path(snap).unlink()
    _, deleted = _streamed(config, kwargs, tmp_path / "o2", 64)
    _same(deleted["t"], want)


# T3 admission


def _spec(kwargs: dict[str, Any], name: str) -> Any:
    return kwargs["statistical_specs"][("t", name)]


def _one(config: dict[str, Any], specs: Any, name: str) -> Any:
    adm = classify_plan(config, statistical_specs=specs)
    return next(c for c in adm.columns if c.column == name)


def _admission_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    snap = _snapshot(tmp_path)
    cols = [*_four(snap), _stat("tier", snap), _stat("note", snap)]
    return _parts(fx.table("t", 50, cols))


def test_each_statistical_decline_has_its_reason(tmp_path: Path) -> None:
    config, kwargs = _admission_config(tmp_path)
    specs = kwargs["statistical_specs"]
    qty = _spec(kwargs, "qty")
    cases = {
        "statistical_spec_unknown": (None, "qty"),
        "statistical_spec_unpinned": ({}, "qty"),
    }
    for reason, (given, name) in cases.items():
        assert _one(config, given, name).reason == reason
    blank = {**specs, ("t", "qty"): dataclasses.replace(qty, snapshot_digest="")}
    assert _one(config, blank, "qty").reason == "statistical_spec_unpinned"
    inferred = {**specs, ("t", "qty"): dataclasses.replace(qty, cell_format=None)}
    assert _one(config, inferred, "qty").reason == "statistical_type_inferred"
    assert _one(config, specs, "tier").reason == "statistical_not_fixed_width"
    assert _one(config, specs, "note").reason == "statistical_not_fixed_width"
    # a numeric spec with condition_on cannot compile, so the guard gets a synthetic one
    conditioned = {**specs, ("t", "qty"): dataclasses.replace(qty, condition_on="price")}
    assert _one(config, conditioned, "qty").reason == "statistical_conditioned"


def test_a_positive_null_probability_declines_and_zero_does_not(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path)
    config, kwargs = _parts(
        fx.table(
            "t",
            50,
            [_stat("qty", snap, null_probability=0.1), _stat("price", snap, null_probability=0)],
        )
    )
    specs = kwargs["statistical_specs"]
    assert _one(config, specs, "qty").reason == "statistical_null_mask"
    assert _one(config, specs, "price").eligible


@pytest.mark.parametrize("name", list(TYPES))
def test_each_fixed_width_type_is_admitted_with_the_spec_type(tmp_path: Path, name: str) -> None:
    config, kwargs = _parts(fx.table("t", 50, _four(_snapshot(tmp_path))))
    spec = _spec(kwargs, name)
    adm = _one(config, kwargs["statistical_specs"], name)
    assert adm.eligible and adm.arrow_type == cell_format_arrow_type(spec) == TYPES[name]


# T4 null mask


def test_a_masked_statistical_column_runs_whole_table_with_its_nulls(tmp_path: Path) -> None:
    snap = _snapshot(tmp_path)
    cols = [
        _stat("qty", snap, null_probability=0.1),
        *[_stat(n, snap) for n in ("price", "day", "ts")],
    ]
    config, kwargs = _parts(fx.table("t", ROWS, cols))
    want = _generate_tables_from_config(config, **kwargs)["t"]
    assert want.column("qty").null_count > 0  # non-vacuity
    result = run_generation(
        config, legacy_kwargs=kwargs, sink=ParquetTransactionalSink(tmp_path / "o")
    )
    assert result.mode != "streamed"
    assert "t.qty:statistical_null_mask" in result.declines
    assert result.tables is not None
    _same(result.tables["t"], want)


# T5 fidelity


def _fidelity_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    config, kwargs = _parts(fx.table("t", ROWS, _four(_snapshot(tmp_path))))
    config["global_settings"]["fidelity_warn_threshold"] = 1.0
    return config, kwargs


def _records(
    config: dict[str, Any], kwargs: dict[str, Any], tmp_path: Path, streamed: bool
) -> list[Any]:
    seen: list[Any] = []
    if streamed:
        _streamed(config, kwargs, tmp_path / "w", 500, on_warning=seen.append)
    else:
        _generate_tables_from_config(config, on_warning=seen.append, **kwargs)
    return seen


def test_the_streamed_warning_equals_the_whole_table_one(tmp_path: Path) -> None:
    config, kwargs = _fidelity_config(tmp_path)
    want = _records(config, kwargs, tmp_path, streamed=False)
    assert len(want) == 1  # non-vacuity: the oracle warns
    got = _records(config, kwargs, tmp_path, streamed=True)
    assert [r.detail for r in got] == [r.detail for r in want]
    assert got[0].detail["rows_scored"] == ROWS


def test_a_sample_cap_scores_the_first_rows_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, kwargs = _fidelity_config(tmp_path)
    full = _records(config, kwargs, tmp_path, streamed=False)[0]
    monkeypatch.setattr(_fidelity_gate, "FIDELITY_SAMPLE_ROWS", 1_000)
    got = _records(config, kwargs, tmp_path, streamed=True)
    assert len(got) == 1 and got[0].detail["rows_scored"] == 1_000
    oracle = _generate_tables_from_config(config, **kwargs)["t"].slice(0, 1_000)
    expected: list[Any] = []
    warn_on_table_fidelity(
        config,
        config["tables"][0]["generate_columns"],
        {n: oracle.column(n).to_pylist() for n in oracle.column_names},
        table_name="t",
        statistical_specs=kwargs["statistical_specs"],
        snapshot_index_for_column=kwargs["snapshot_index_for_column"],
        snapshot_artifacts=kwargs["snapshot_artifacts"],
        on_warning=expected.append,
    )
    assert [r.detail for r in got] == [r.detail for r in expected]
    assert (
        got[0].detail["overall_score"] != full.detail["overall_score"]
    )  # prefix differs from whole


# T6 pricing


@pytest.mark.serial
def test_both_peaks_and_the_lifecycle_terms_carry_the_sample(tmp_path: Path) -> None:
    config, kwargs = _parts(fx.table("t", ROWS, _four(_snapshot(tmp_path))))
    tables = list(config["tables"])
    plan = _preflight(tables, {}, lambda t: ROWS, None)
    term = min(ROWS, 100_000) * 4 * 128
    assert plan.fidelity == term
    bare = dataclasses.replace(plan, fidelity=0)
    assert plan.streaming_peak() - bare.streaming_peak() == term
    assert plan.resident_peak() - bare.resident_peak() == term
    adm = classify_plan(config, statistical_specs=kwargs["statistical_specs"])
    assert adm.eligible
    terms = _bounds.generated_lifecycle_terms(config, adm, {})
    assert terms.peak_bytes == sum(terms.resident_bytes.values()) + terms.unique_peak_bytes + term
    # an estimate that cannot see the specs still adds it
    blind = generated_lifecycle_terms(config, {})
    assert blind.peak_bytes >= term


def test_the_per_cell_constant_covers_a_retained_datetime(tmp_path: Path) -> None:
    _, kwargs = _parts(fx.table("t", 10, [_stat("ts", _snapshot(tmp_path))]))
    stream = StatisticalStream(_spec(kwargs, "ts"), 7)
    rows = 100_000
    sample = FidelitySample(["ts"], rows)
    tracemalloc.start()
    try:
        for offset in range(0, rows, 10_000):
            sample.add("ts", stream.next_batch(offset, 10_000))
        retained, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(sample.data["ts"]) == rows
    assert retained <= rows * _fidelity_gate.FIDELITY_CELL_BYTES


# T7 estimator


def _stat_table(
    name: str, rows: int, snap: str, extra: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return fx.table(name, rows, [_stat("qty", snap), *(extra or [])])


def _t7_cases(tmp_path: Path) -> dict[str, tuple[list[dict[str, Any]], int]]:
    snap = _snapshot(tmp_path)
    parquet = tmp_path / "list.parquet"
    pq.write_table(pa.table({"v": [1, 2]}), parquet)
    win = {"type": "windowed_date", "anchor": "ts", "min_days": 1, "max_days": 1}
    decimal = {"name": "x", "type": "lookup", "file": str(parquet), "output_type": "decimal(2)"}
    return {
        "two_tables": ([_stat_table("a", 2_000, snap), _stat_table("b", 2_000, snap)], 24_000),
        "decimal_lookup": (
            [_stat_table("a", 1, snap), fx.table("b", 100_000, [decimal])],
            1_200_000,
        ),
        "datetime_anchor": (
            [
                fx.table("a", 100_000, [_stat("ts", snap), {"name": "w", **win}]),
                _stat_table("b", 100_000, snap),
            ],
            1_800_000,
        ),
        "pinned_lookup": (
            [
                _stat_table("a", 100_000, snap),
                fx.table("b", 100_000, [{"name": "x", "type": "lookup", "file": str(parquet)}]),
            ],
            1_200_000,
        ),
    }


@pytest.mark.serial
@pytest.mark.parametrize(
    "case", ["two_tables", "decimal_lookup", "datetime_anchor", "pinned_lookup"]
)
def test_an_estimate_without_specs_uses_the_sum_of_the_tables(tmp_path: Path, case: str) -> None:
    tables, available = _t7_cases(tmp_path)[case]
    config, kwargs = _parts(*tables)
    result = run_generation(
        config, legacy_kwargs=kwargs, sink=ParquetTransactionalSink(tmp_path / "o")
    )
    if case == "datetime_anchor":  # a column reading a statistical one runs whole-table
        assert result.declines == ("a.w:statistical_dependent",)
    else:
        assert (result.mode, result.reason, result.declines) == ("streamed", "eligible", ())
    shortfall = resident_floor_shortfall(config, available)
    assert shortfall is not None
    base = _bounds.generated_lifecycle_terms(config, classify_plan(config), {})
    blind = generated_lifecycle_terms(config, {})
    assert blind.peak_bytes - base.peak_bytes >= _fidelity_gate.fidelity_peak_bytes(
        config["tables"]
    )


@pytest.mark.serial
def test_the_ledger_peak_includes_the_fidelity_sample(tmp_path: Path) -> None:
    config, kwargs = _parts(fx.table("t", ROWS, _four(_snapshot(tmp_path))))
    result, _ = _streamed(config, kwargs, tmp_path / "o", 64)
    assert result.peak_reserved_bytes >= _fidelity_gate.fidelity_peak_bytes(config["tables"])


# T8 budget


def test_a_byte_budget_still_refuses_a_statistical_column(tmp_path: Path) -> None:
    config, kwargs = _parts(fx.table("t", 100, _four(_snapshot(tmp_path))))
    with pytest.raises(GenerationUnboundedError) as exc:
        run_generation(config, batch_rows=64, legacy_kwargs=kwargs, budget_bytes=256 * 1024 * 1024)
    assert exc.value.code == reasons.runtime.GENERATION_COLUMN_UNBOUNDED
