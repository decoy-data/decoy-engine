"""Every job that holds its data gets a price: a missing value never silences the notice, and a
plan that cannot know where the output goes says so."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import RunTuning, explain_pipeline
from decoy_engine.profile import profile_source
from decoy_engine.profile._walk import walk_dataframe
from decoy_engine.release import __version__
from tests.unit.execution.test_memory_notice import (  # noqa: F401 -- `_secret` is a fixture
    ROWS,
    _ceiling,
    _job,
    _linked,
    _run,
    _secret,
)

_CELLS = {
    "one_null": (["aa", None, "cccc"], 3.0, 4),
    "many_nulls": ([None, "aa", None, None, "cccc", None], 3.0, 4),
    "all_null": ([None, None, None], None, None),
    "empty_and_null": (["", None, "cccc"], 2.0, 4),
}


def _profiled(source: dict[str, Any], names: list[str]) -> Any:
    """The first column's profile of a one-source job."""
    columns = [{"name": n, "strategy": "passthrough"} for n in names]
    config = {"sources": {"t": source}, "tables": [{"name": "t", "columns": columns}]}
    return profile_source(config).tables[0].columns[0]


def _frame_lengths(values: list[str | None]) -> tuple[float | None, int | None]:
    column = walk_dataframe(
        pd.DataFrame({"s": pd.Series(values, dtype=object)}),
        table_name="t",
        declared_pk_cols=frozenset(),
        fk_specs={},
        sample_rows=None,
        rng=random.Random(0),
    ).columns[0]
    return column.avg_length, column.max_length


@pytest.mark.parametrize("case", sorted(_CELLS))
def test_both_walkers_measure_the_cells_that_have_a_value(tmp_path: Path, case: str) -> None:
    values, average, longest = _CELLS[case]
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"s": pa.array(values, pa.string())}), path)
    column = _profiled({"type": "file", "format": "parquet", "path": str(path)}, ["s"])

    assert (column.avg_length, column.max_length) == (average, longest)
    assert _frame_lengths(values) == (average, longest)


def test_a_csv_with_empty_cells_is_measured_too(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text("s,n\naa,1\n,2\ncccc,3\n")
    source = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    column = _profiled(source, ["s", "n"])

    assert (column.null_count, column.avg_length, column.max_length) == (1, 3.0, 4)


@pytest.mark.parametrize("empty_every", [5, 1], ids=["some_empty", "all_empty"])
def test_a_text_column_with_empty_cells_is_still_priced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, empty_every: int
) -> None:
    config, _ = _job(tmp_path)
    cells = [None if i % empty_every == 0 else f"value-{i:08d}" for i in range(ROWS)]
    table = pa.table({"a": pa.array(cells, pa.string()), "b": list(range(ROWS))})
    pq.write_table(table, tmp_path / "t.parquet")
    _ceiling(monkeypatch, 1 << 20)

    result, events = _run(config, {"t": table})

    assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
    assert len(events.notices()) == 1


# -- what a plan can say without knowing where the output goes -----------------------------------


class _Sink:
    """A transactional sink that is never written: a plan reads only that there is one."""

    def write(self, table: str, data: pa.Table) -> None:
        raise AssertionError("a plan writes nothing")

    def write_batches(self, table: str, batches: Any, *, schema: pa.Schema) -> None:
        raise AssertionError("a plan writes nothing")

    def commit(self) -> None:
        raise AssertionError("a plan writes nothing")

    def abort(self) -> None:
        raise AssertionError("a plan writes nothing")


def test_a_plan_of_a_chunked_job_is_provisional_without_a_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _job(tmp_path, shuffle=False)
    _ceiling(monkeypatch, 1 << 20)
    shared: dict[str, Any] = {"engine_version": __version__, "auto_chunk_threshold_rows": 1_000}

    unsaid = explain_pipeline(config, sources, **shared)
    said = explain_pipeline(config, sources, sink=_Sink(), **shared)

    assert (unsaid.memory_notice_due, unsaid.memory_notice_provisional) == (True, True)
    assert (said.memory_notice_due, said.memory_notice_provisional) == (False, False)


def test_a_plan_that_holds_its_tables_either_way_is_not_provisional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _job(tmp_path)  # a shuffle holds its table
    _ceiling(monkeypatch, 1 << 20)
    # The routing probe is off. The resident-fit measurement still pends, and cannot lift a notice
    # already over its threshold.
    planned = explain_pipeline(
        config, sources, engine_version=__version__, tuning=RunTuning(probe_routing=False)
    )
    assert (planned.memory_notice_due, planned.memory_notice_provisional) == (True, False)
    assert len(_run(config, sources)[1].notices()) == 1  # the run agrees


# -- the disk estimate is advice: a longer or shorter text changes no route -----------------------


@pytest.mark.parametrize("width", [4, 600], ids=["short_text", "long_text"])
def test_a_linked_job_with_empty_text_cells_keeps_the_disk_route(
    tmp_path: Path, width: int
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    notes = [None if i % 5 == 0 else "x" * width for i in range(ROWS)]
    sources = {**sources, "c": sources["c"].append_column("note", pa.array(notes, pa.string()))}
    pq.write_table(sources["c"], tmp_path / "c.parquet")
    config["tables"][1]["columns"].append({"name": "note", "strategy": "passthrough"})

    result, _events = _run(config, sources, out_of_core_budget_bytes=64 << 20)

    assert result.quality_metrics["execution"]["execution_mode"] == "out_of_core"
    assert result.outputs["c"].column("note").null_count == ROWS // 5


_HELD_WITH_ANY_SINK = {
    "fidelity": {"fidelity_report": True},
    "output_check": {"post_validation": True},
}


@pytest.mark.parametrize("check", list(_HELD_WITH_ANY_SINK))
def test_a_job_whose_check_keeps_the_output_resident_is_not_provisional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    config, sources = _job(tmp_path, shuffle=False)  # chunked without the check
    _ceiling(monkeypatch, 1 << 20)
    planned = explain_pipeline(
        config,
        sources,
        engine_version=__version__,
        auto_chunk_threshold_rows=1_000,
        tuning=RunTuning(probe_routing=False),
        **_HELD_WITH_ANY_SINK[check],
    )
    assert (planned.memory_notice_due, planned.memory_notice_provisional) == (True, False)
    _, events = _run(config, sources, auto_chunk_threshold_rows=1_000, **_HELD_WITH_ANY_SINK[check])
    assert len(events.notices()) == 1


def test_a_split_with_a_full_frame_table_is_not_provisional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _job(tmp_path, shuffle=False)
    (tmp_path / "second").mkdir()
    other, more = _job(tmp_path / "second")
    config["sources"]["u"] = other["sources"]["t"]
    config["targets"]["u"] = {**other["targets"]["t"], "path": str(tmp_path / "u.out.parquet")}
    config["tables"].append({**other["tables"][0], "name": "u"})  # a shuffle: held whole
    _ceiling(monkeypatch, 1 << 20)
    planned = explain_pipeline(
        config,
        {**sources, "u": more["t"]},
        engine_version=__version__,
        auto_chunk_threshold_rows=1_000,
        tuning=RunTuning(probe_routing=False),
    )
    assert (planned.memory_notice_due, planned.memory_notice_provisional) == (True, False)


def test_a_linked_job_on_the_disk_route_is_provisional_without_a_sink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    _ceiling(monkeypatch, 1 << 20)
    planned = explain_pipeline(
        config,
        sources,
        engine_version=__version__,
        out_of_core_budget_bytes=64 << 20,
        tuning=RunTuning(probe_routing=False),
    )
    assert planned.route == "out_of_core"
    assert (planned.memory_notice_due, planned.memory_notice_provisional) == (True, True)
