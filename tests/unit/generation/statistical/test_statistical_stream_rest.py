"""GEN-STREAM-ALL S3a-2: masked, categorical, conditioned and freetext `statistical` columns stream.

U1 parity, U2 mask seed, U3 admission, U4 unseen parents, U5 fidelity order, U6 pricing.
The oracle is `_generate_tables_from_config`.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import tracemalloc
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _bounds, _fidelity_gate, generated_lifecycle_terms
from decoy_engine.generation._admission import classify_plan
from decoy_engine.generation._streamed import run_generation
from decoy_engine.generation.statistical import (
    FallbackTally,
    StatisticalSpecError,
    cell_format_arrow_type,
    fallback_counts,
)
from decoy_engine.generation.statistical._stream import FidelitySample, StatisticalStream
from decoy_engine.generation.stream._preflight import _preflight
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.parity import _f0_fixtures as fx
from tests.unit.generation.statistical._cf_support import fit
from tests.unit.generation.statistical._stream_support import (
    BATCHES,
    parts,
    same,
    stat,
    streamed,
    write_fit,
)

ROWS = 2_503
CODE = "generation_condition_parent_unseen"
LOGGER = "decoy_engine.generation._statistical_column"


def _frame(n: int = 1_500) -> pd.DataFrame:
    rng = np.random.default_rng(5)
    region = rng.choice(list("NSEW"), n)
    state = [f"{r}{rng.integers(1, 4)}" for r in region]
    city = [f"{s}-{rng.choice(list('ab'))}" for s in state]
    zone = rng.choice(["Z1", "Z2"], n)
    kind = [f"{z}k{rng.integers(1, 3)}" for z in zone]
    return pd.DataFrame(
        {
            "price": rng.normal(100.0, 20.0, size=n).round(2),
            "tier": rng.choice(["gold", "silver", "bronze"], size=n),
            "flag": rng.choice(["yes", "no"], size=n),
            "note": [f"note {i} " + "x" * int(k) for i, k in enumerate(rng.integers(3, 40, n))],
            "zip": [f"{i * 37 % 100_000:05d}" for i in range(n)],
            "region": region,
            "state": state,
            "city": city,
            "zone": zone,
            "kind": kind,
        }
    )


JOINTS = [("region", "state"), ("state", "city"), ("zone", "kind")]


def _snap(tmp_path: Path) -> str:
    return write_fit(
        tmp_path, _frame(), joint_columns=JOINTS, contingency_top_k=64, categorical_top_k=30
    )


REGION = {"name": "region", "type": "categorical", "categories": ["N", "S", "E", "W", "X"]}


def _u1_columns(snap: str) -> list[dict[str, Any]]:
    return [
        stat("price", snap, null_probability=0.3),
        stat("tier", snap),
        stat("flag", snap),
        stat("note", snap),
        stat("zip", snap),
        dict(REGION),
        stat("state", snap, condition_on="region", null_probability=0.2),
        stat("city", snap, condition_on="state"),
    ]


def _u1(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    config, kwargs = parts(fx.table("t", ROWS, _u1_columns(_snap(tmp_path))))
    specs = dict(kwargs["statistical_specs"])
    flag = specs[("t", "flag")]
    specs[("t", "flag")] = dataclasses.replace(
        flag,
        carrier="flag",
        stats={
            "top_values": [{"value": "true", "count": 3}, {"value": "false", "count": 2}],
            "other_count": 0,
        },
    )
    return config, {**kwargs, "statistical_specs": specs}


def _children(spec: Any) -> dict[str, set[str]]:
    idx = 0 if spec.parent_first else 1
    out: dict[str, set[str]] = {}
    for cell in spec.joint["cells"]:
        key = cell["key"]
        out.setdefault(str(key[idx]), set()).add(str(key[1 - idx]))
    return out


# U1 parity


@pytest.mark.parametrize("batch", BATCHES)
def test_u1_streamed_equals_the_whole_table_draw(tmp_path: Path, batch: int) -> None:
    config, kwargs = _u1(tmp_path)
    want = _generate_tables_from_config(config, **kwargs)["t"]
    assert want.schema.field("flag").type == pa.bool_()  # non-vacuity
    assert want.schema.field("tier").type == pa.string()
    assert want.column("price").null_count > 0
    _, got = streamed(config, kwargs, tmp_path / "out", batch)
    same(got["t"], want)


def test_u1_a_conditioned_value_comes_from_its_parents_children(tmp_path: Path) -> None:
    config, kwargs = _u1(tmp_path)
    _, got = streamed(config, kwargs, tmp_path / "out", 7)
    rows = got["t"].to_pylist()
    for col, parent in (("state", "region"), ("city", "state")):
        kids = _children(kwargs["statistical_specs"][("t", col)])
        checked = 0
        for row in rows:
            p, v = row[parent], row[col]
            if p is not None and str(p) in kids and v is not None:
                assert v in kids[str(p)]
                checked += 1
        assert checked > 500  # non-vacuity


# U2 mask seed


def _masked(tmp_path: Path, p: float = 0.3) -> tuple[str, dict[str, Any], dict[str, Any]]:
    snap = write_fit(tmp_path, _frame())
    config, kwargs = parts(
        fx.table("t", 600, [stat("price", snap, null_probability=p), stat("tier", snap)])
    )
    return snap, config, kwargs


def test_u2_a_replaced_file_changes_the_mask_not_the_values(tmp_path: Path) -> None:
    snap, config, kwargs = _masked(tmp_path)
    _, kept = streamed(config, kwargs, tmp_path / "o1", 64)
    Path(snap).write_text(json.dumps(fit(_frame(900))), encoding="utf-8")
    want = _generate_tables_from_config(config, **kwargs)["t"]
    _, got = streamed(config, kwargs, tmp_path / "o2", 64)
    same(got["t"], want)
    assert got["t"].to_pylist() != kept["t"].to_pylist()  # non-vacuity: the mask moved
    assert got["t"].column("tier").to_pylist() == kept["t"].column("tier").to_pylist()


def test_u2_a_deleted_file_fails_like_the_oracle_before_any_write(tmp_path: Path) -> None:
    snap, config, kwargs = _masked(tmp_path)
    Path(snap).unlink()
    with pytest.raises(Exception) as want:
        _generate_tables_from_config(config, **kwargs)
    writes: list[str] = []

    class Counting(ParquetTransactionalSink):
        def write_batches(self, name: str, batches: Any, **kw: Any) -> Any:
            writes.append(name)
            return super().write_batches(name, batches, **kw)

    out = tmp_path / "o"
    with pytest.raises(type(want.value)) as got:
        run_generation(config, legacy_kwargs=kwargs, sink=Counting(out))
    assert str(got.value) == str(want.value)
    assert writes == []
    assert not list(out.glob("*.parquet"))


def test_u2_a_deleted_file_is_fine_when_no_column_is_masked(tmp_path: Path) -> None:
    snap, config, kwargs = _masked(tmp_path, p=0.0)
    Path(snap).unlink()
    want = _generate_tables_from_config(config, **kwargs)["t"]
    _, got = streamed(config, kwargs, tmp_path / "o", 64)
    same(got["t"], want)


# U3 admission


def _one(config: dict[str, Any], specs: Any, name: str) -> Any:
    adm = classify_plan(config, statistical_specs=specs)
    return next(c for c in adm.columns if c.column == name)


@pytest.mark.parametrize(
    ("name", "literal"),
    [
        ("price", pa.float64()),
        ("tier", pa.string()),
        ("note", pa.string()),
        ("zip", pa.string()),
        ("flag", pa.bool_()),
    ],
)
def test_u3_each_type_is_admitted_with_the_spec_type(
    tmp_path: Path, name: str, literal: pa.DataType
) -> None:
    config, kwargs = _u1(tmp_path)
    spec = kwargs["statistical_specs"][("t", name)]
    adm = _one(config, kwargs["statistical_specs"], name)
    assert adm.eligible and adm.arrow_type == cell_format_arrow_type(spec) == literal


def test_u3_each_decline_has_its_reason(tmp_path: Path) -> None:
    config, kwargs = _u1(tmp_path)
    specs = kwargs["statistical_specs"]
    tier = specs[("t", "tier")]
    empty = dataclasses.replace(tier, stats={"top_values": [], "other_count": 0})
    assert _one(config, {**specs, ("t", "tier"): empty}, "tier").reason == "statistical_untyped"
    cols = config["tables"][0]["generate_columns"]
    names = [c["name"] for c in cols]
    # state before its parent
    swapped = json.loads(json.dumps(config))
    sc = swapped["tables"][0]["generate_columns"]
    sc[names.index("region")], sc[names.index("state")] = (
        sc[names.index("state")],
        sc[names.index("region")],
    )
    assert _one(swapped, specs, "state").reason == "statistical_condition_not_earlier"
    # a parent that is not a column of the table
    gone = json.loads(json.dumps(config))
    gone["tables"][0]["generate_columns"] = [c for c in sc if c["name"] != "region"]
    assert _one(gone, specs, "state").reason == "statistical_condition_not_earlier"
    # a parent that declines
    formula = json.loads(json.dumps(config))
    formula["tables"][0]["generate_columns"][names.index("region")] = {
        "name": "region",
        "type": "formula",
        "formula": "'N'",
    }
    assert _one(formula, specs, "state").reason == "statistical_condition_ineligible"
    # the spec names a parent the column config does not
    unnamed = {
        **specs,
        ("t", "price"): dataclasses.replace(specs[("t", "price")], condition_on="tier"),
    }
    assert _one(config, unnamed, "price").reason == "statistical_condition_not_earlier"


def test_u3_a_parent_declared_later_raises_the_legacy_error(tmp_path: Path) -> None:
    config, kwargs = _u1(tmp_path)
    cols = config["tables"][0]["generate_columns"]
    names = [c["name"] for c in cols]
    i, j = names.index("region"), names.index("state")
    cols[i], cols[j] = cols[j], cols[i]
    with pytest.raises(StatisticalSpecError) as want:
        _generate_tables_from_config(config, **kwargs)
    with pytest.raises(StatisticalSpecError) as got:
        run_generation(config, legacy_kwargs=kwargs, sink=ParquetTransactionalSink(tmp_path / "o"))
    assert got.value.code == want.value.code
    assert got.value.code == reasons.plan.STATISTICAL_CONDITION_COLUMN_UNAVAILABLE


# U4 unseen parents


def _hier_frame() -> pd.DataFrame:
    rows = [("s1", "k1")] * 40 + [("s2", "k2")] * 30 + [("s1", "k2")] * 10
    return pd.DataFrame(
        {
            "par": [p for p, _ in rows],
            "kid": [k for _, k in rows],
            "par2": ["a"] * 40 + ["b"] * 40,
            "kid2": ["x"] * 40 + ["y"] * 40,
        }
    )


def _u4(
    tmp_path: Path, parent: dict[str, Any], rows: int, second: bool = False
) -> tuple[dict[str, Any], dict[str, Any]]:
    snap = write_fit(
        tmp_path,
        _hier_frame(),
        joint_columns=[("par", "kid"), ("par2", "kid2")],
        contingency_top_k=16,
    )
    cols = [{**parent, "name": "par"}, stat("kid", snap, condition_on="par")]
    if second:
        two = {"name": "par2", "type": "categorical", "categories": ["a", "b", "c"]}
        cols += [two, stat("kid2", snap, condition_on="par2")]
    return parts(fx.table("t", rows, cols))


def _unseen_records(
    config: dict[str, Any], kwargs: dict[str, Any], out: Path | None, batch: int, caplog: Any
) -> tuple[list[Any], list[str]]:
    seen: list[Any] = []
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=LOGGER):
        if out is None:
            _generate_tables_from_config(config, on_warning=seen.append, **kwargs)
        else:
            streamed(config, kwargs, out, batch, on_warning=seen.append)
    lines = [r.getMessage() for r in caplog.records if CODE in r.getMessage()]
    return [r for r in seen if str(r.code) == CODE], lines


def _same_records(
    config: dict[str, Any], kwargs: dict[str, Any], tmp_path: Path, batch: int, caplog: Any
) -> list[Any]:
    want, want_lines = _unseen_records(config, kwargs, None, batch, caplog)
    got, got_lines = _unseen_records(config, kwargs, tmp_path / "w", batch, caplog)
    assert want, "non-vacuity: the oracle warns"
    assert [(str(r.code), r.provider, r.column, r.detail) for r in got] == [
        (str(r.code), r.provider, r.column, r.detail) for r in want
    ]
    assert got_lines == want_lines
    return got


def test_u4_unseen_labels_repeat_across_batches(tmp_path: Path, caplog: Any) -> None:
    parent = {
        "type": "categorical",
        "categories": ["u1", "u2", "u3", "s1", "s2"],
        "null_probability": 0.17,
    }
    config, kwargs = _u4(tmp_path, parent, 3_000)
    got = _same_records(config, kwargs, tmp_path, 7, caplog)
    data = _generate_tables_from_config(config, **kwargs)["t"].column("par").to_pylist()
    unseen = [p for p in data if p not in ("s1", "s2")]
    detail = got[0].detail
    assert detail["rows"] == len(unseen)
    assert detail["rows_null_parent"] == data.count(None)
    assert detail["parent_values"] == len({str(p) for p in unseen}) == 4
    assert detail["parent_values_capped"] is False


def test_u4_distinct_unseen_parents_are_capped(tmp_path: Path, caplog: Any) -> None:
    parent = {"type": "sequence", "start": 1, "prefix": "p"}
    config, kwargs = _u4(tmp_path, parent, 1_200)
    got = _same_records(config, kwargs, tmp_path, 500, caplog)
    assert got[0].detail["parent_values"] == 1_000
    assert got[0].detail["parent_values_capped"] is True


def test_u4_each_conditioned_column_keeps_its_own_tally(tmp_path: Path, caplog: Any) -> None:
    parent = {"type": "categorical", "categories": ["u1", "u2", "s1", "s2"]}
    config, kwargs = _u4(tmp_path, parent, 1_000, second=True)
    got = _same_records(config, kwargs, tmp_path, 7, caplog)
    assert [r.column for r in got] == ["kid", "kid2"]
    assert got[0].detail["parent_values"] != got[1].detail["parent_values"]


def test_u4_the_tally_over_batches_equals_one_whole_call() -> None:
    conditional = {"a": (["x"], [1.0])}
    parents = [None, "b", "a", "c", "b", None, "d"] * 40
    tally = FallbackTally()
    for start in range(0, len(parents), 7):
        chunk = parents[start : start + 7]
        tally.add(conditional, chunk, len(chunk))
    assert tally.counts() == fallback_counts(conditional, parents, len(parents))


# U5 fidelity order


def test_u5_unseen_records_come_before_the_fidelity_record(tmp_path: Path) -> None:
    config, kwargs = _u1(tmp_path)
    config["global_settings"]["fidelity_warn_threshold"] = 1.0
    want: list[Any] = []
    _generate_tables_from_config(config, on_warning=want.append, **kwargs)
    got: list[Any] = []
    streamed(config, kwargs, tmp_path / "o", 500, on_warning=got.append)
    codes = [str(r.code) for r in want]
    assert str(reasons.warning.GENERATION_FIDELITY_BELOW_THRESHOLD) in codes  # non-vacuity
    assert CODE in codes
    assert [(str(r.code), r.detail) for r in got] == [(str(r.code), r.detail) for r in want]
    assert str(got[-1].code) == str(reasons.warning.GENERATION_FIDELITY_BELOW_THRESHOLD)


# U6 pricing


def _width_spec(tmp_path: Path, name: str) -> Any:
    _, kwargs = _u1(tmp_path)
    return kwargs["statistical_specs"][("t", name)]


def test_u6_a_cell_costs_its_widest_draw(tmp_path: Path) -> None:
    base = _fidelity_gate.FIDELITY_CELL_BYTES
    price = _width_spec(tmp_path, "price")
    assert _fidelity_gate.fidelity_cell_bytes(price) == base
    tier = _width_spec(tmp_path, "tier")
    assert _fidelity_gate.fidelity_cell_bytes(tier) == base + 4 * len("silver")
    note = _width_spec(tmp_path, "note")
    long = dataclasses.replace(
        note,
        stats={**note.stats, "length_bin_edges": [3.0, 100.0, 200.0], "length_bin_counts": [5, 5]},
    )
    assert _fidelity_gate.fidelity_cell_bytes(long) == base + 200
    text_edge = dataclasses.replace(note, stats={**note.stats, "length_bin_edges": [1, "20.0"]})
    assert _fidelity_gate.fidelity_cell_bytes(text_edge) == base + 20
    # the longest label exists only in the joint table
    state = _width_spec(tmp_path, "state")
    wide = "L" * 30
    joint = {**state.joint, "cells": [*state.joint["cells"], {"key": ["N", wide], "count": 1}]}
    assert (
        _fidelity_gate.fidelity_cell_bytes(dataclasses.replace(state, joint=joint)) == base + 4 * 30
    )


def test_u6_both_peaks_and_the_lifecycle_terms_carry_the_text_width(tmp_path: Path) -> None:
    config, kwargs = _u1(tmp_path)
    specs = kwargs["statistical_specs"]
    cells = [_fidelity_gate.fidelity_cell_bytes(s) for s in specs.values()]
    assert max(cells) > _fidelity_gate.FIDELITY_CELL_BYTES  # non-vacuity: text widens it
    term = min(ROWS, 100_000) * sum(cells)
    plan = _preflight(
        list(config["tables"]),
        {},
        lambda t: ROWS,
        None,
        scored_cell_bytes=classify_plan(config, statistical_specs=specs).scored_cell_bytes(),
    )
    assert plan.fidelity == term
    bare = dataclasses.replace(plan, fidelity=0)
    assert plan.streaming_peak() - bare.streaming_peak() == term
    assert plan.resident_peak() - bare.resident_peak() == term
    adm = classify_plan(config, statistical_specs=specs)
    assert adm.eligible
    terms = _bounds.generated_lifecycle_terms(config, adm, {})
    assert terms.peak_bytes == sum(terms.resident_bytes.values()) + terms.unique_peak_bytes + term
    # the public estimate classifies without specs, so it keeps the fixed price per scored column
    blind = generated_lifecycle_terms(config, {})
    assert blind.legacy
    base = _bounds.generated_lifecycle_terms(config, classify_plan(config), {})
    assert blind.peak_bytes - base.peak_bytes == ROWS * 7 * _fidelity_gate.FIDELITY_CELL_BYTES


@pytest.mark.serial
def test_u6_the_model_covers_a_retained_text_sample(tmp_path: Path) -> None:
    frame = pd.DataFrame({"body": ["a" * (190 + i % 11) for i in range(600)]})
    snap = write_fit(tmp_path, frame)
    _, kwargs = parts(fx.table("t", 10, [stat("body", snap)]))
    spec = kwargs["statistical_specs"][("t", "body")]
    stream = StatisticalStream(spec, 7)
    rows = 100_000
    sample = FidelitySample(["body"], rows)
    tracemalloc.start()
    try:
        for offset in range(0, rows, 10_000):
            sample.add("body", stream.next_batch(offset, 10_000))
        retained, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(sample.data["body"]) == rows
    assert retained <= rows * _fidelity_gate.fidelity_cell_bytes(spec)
