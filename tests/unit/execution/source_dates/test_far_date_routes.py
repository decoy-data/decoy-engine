"""AT-V1, AT-V7 and AT-M8 (b), (c) with rule 5: a source date no route can hold is refused.

The cell rule lives in `check_source_dates`, so each route only has to reach it. A far `date32`
(year 10183 or 10000) sits where the route first reads the cell: a later row group, a later
chunk, a passthrough column that no strategy reads, a carried column on the chunked oracle. Each
refusal names the mapping key and the column, carries the count on the object, and holds no year.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import decoy_engine.execution._pandas_adapter as pandas_adapter
import decoy_engine.execution._sequential as sequential
from decoy_engine import reasons, run_mask_pipeline_chunked
from decoy_engine.execution import PandasExecutionAdapter, run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._guards import check_ingest_dates
from decoy_engine.io import SourceDateUnrepresentableError
from decoy_engine.profile._readers import LazySource
from tests._declared_schema import declare_rest, declared_schema
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    key_provider,
    make_config,
    redact,
)
from tests.unit.execution.source_dates._support import TABLE, clean, config
from tests.unit.execution.source_dates.test_door2_reach import (
    ENTRIES,
    REGISTRY,
    Facts,
    FkFacts,
    Spy,
)

FAR_DAY = 3_000_000  # year 10183
YEAR_10000_DAY = 2_932_897
INT64_MIN = -(2**63)


def date32(days: list[int]) -> pa.Array:
    return pa.array(days, pa.int32()).cast(pa.date32())


def far_table(day: int = FAR_DAY, rows: int = 2, at: int = 1) -> pa.Table:
    days = [18_262 + i for i in range(rows)]
    days[at] = day
    return pa.table({"id": pa.array(range(rows), pa.int64()), "c": date32(days)})


def assert_refused(exc: BaseException, *, column: str = "c", count: int = 1) -> None:
    assert isinstance(exc, SourceDateUnrepresentableError)
    assert (exc.table, exc.column, exc.count) == (TABLE, column, count)
    assert exc.code == reasons.runtime.SOURCE_DATE_UNREPRESENTABLE
    assert exc.__cause__ is None and exc.__context__ is None
    assert str(exc).endswith(f"table '{TABLE}' column '{column}'.")
    assert "10183" not in str(exc) and str(FAR_DAY) not in str(exc)


@pytest.fixture(scope="module")
def facts() -> Facts:
    return Facts()


# ---- full frame, auto, and the direct adapter entries (AT-V1) -----------------------------------


@pytest.mark.parametrize("mode", [{"execution_mode": "full_frame", "auto_chunk": False}, {}])
def test_a_far_date_in_a_resident_table_is_refused(mode: dict[str, Any]) -> None:
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        run_pipeline(
            config(),
            {TABLE: far_table(rows=10_004, at=10_001)},
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            **mode,
        )
    assert_refused(caught.value)


def test_a_date_shift_never_reaches_the_strategy_range_for_a_far_date() -> None:
    # Rule 5 runs first at the source, so the strategy's own reach error never appears.
    with pytest.raises(SourceDateUnrepresentableError):
        run_pipeline(
            config(),
            {TABLE: far_table()},
            engine_version=ENGINE_VERSION,
            execution_mode="full_frame",
            auto_chunk=False,
            key_provider=key_provider(),
        )


@pytest.mark.parametrize("entry", ENTRIES)
def test_a_direct_entry_refuses_a_far_date_before_any_conversion(
    entry: str, facts: Facts, monkeypatch: pytest.MonkeyPatch
) -> None:
    spies = [
        Spy(monkeypatch, pandas_adapter, "to_pandas_fk_safe"),
        Spy(monkeypatch, sequential, "to_pandas_fk_safe"),
    ]
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        ENTRIES[entry](facts, far_table())
    assert_refused(caught.value)
    assert [s.calls for s in spies] == [0, 0]


def test_a_far_passthrough_column_is_refused_like_a_read_one() -> None:
    table = clean().append_column("p", date32([18_262, FAR_DAY]))
    cfg = declare_rest(config(), {TABLE: table})
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        run_pipeline(
            cfg,
            {TABLE: table},
            engine_version=ENGINE_VERSION,
            execution_mode="full_frame",
            auto_chunk=False,
            key_provider=key_provider(),
        )
    assert_refused(caught.value, column="p")


def test_the_int64_minimum_nanosecond_is_refused_in_an_unread_column() -> None:
    stamps = pa.array([0, INT64_MIN], pa.int64()).cast(pa.timestamp("ns"))
    table = clean().append_column("p", stamps)
    cfg = declare_rest(config(), {TABLE: table})
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        run_pipeline(
            cfg,
            {TABLE: table},
            engine_version=ENGINE_VERSION,
            execution_mode="full_frame",
            auto_chunk=False,
            key_provider=key_provider(),
        )
    assert_refused(caught.value, column="p")


# ---- chunked oracle and carried columns (AT-V1, AT-M8 b) -----------------------------------------


def _oracle(chunks: list[pa.Table], cfg: dict[str, Any] | None = None) -> list[Any]:
    cfg = cfg or config()
    return list(
        run_mask_pipeline_chunked(
            cfg,
            chunks,
            table=TABLE,
            source_schema=declared_schema(cfg, TABLE),
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
        )
    )


def test_the_chunked_oracle_refuses_a_far_date_in_a_later_chunk() -> None:
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        _oracle([clean(), far_table()])
    assert_refused(caught.value)


def test_a_far_date_in_the_first_chunk_is_met_first_by_the_profile_sample() -> None:
    # The first-chunk profile converts a sample before Door 2 runs, so it raises its own code.
    with pytest.raises(ExecutionError) as caught:
        _oracle([far_table(), clean()])
    assert caught.value.code == reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE


def _carried_config() -> dict[str, Any]:
    return declare_rest(config(), {TABLE: clean().append_column("p", date32([0, 0]))})


def test_a_carried_far_date_is_refused_before_the_adapter_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ok = clean().append_column("p", date32([18_262, 18_263]))
    carried = clean().append_column("p", date32([18_262, YEAR_10000_DAY]))
    adapter_runs = Spy(monkeypatch, PandasExecutionAdapter, "run")
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        _oracle([ok, carried], _carried_config())
    assert_refused(caught.value, column="p")
    assert adapter_runs.calls == 1  # the first chunk only; the bad chunk never reaches it


def test_the_adapter_spy_is_live_with_an_in_range_carried_column(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    carried = clean().append_column("p", date32([18_262, 18_263]))
    adapter_runs = Spy(monkeypatch, PandasExecutionAdapter, "run")
    assert _oracle([carried], _carried_config())
    assert adapter_runs.calls >= 1


# ---- lazy sources: a later row group, the mapping key, a passthrough column ----------------------


def _write(path: Path, table: pa.Table, rows_per_group: int) -> str:
    pq.write_table(table, str(path), row_group_size=rows_per_group)
    return str(path)


def test_a_far_date_in_a_later_row_group_is_refused_by_the_lazy_scan(
    facts: Facts, tmp_path: Path
) -> None:
    path = _write(tmp_path / "t.parquet", far_table(rows=10_004, at=10_001), 5_000)
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        check_ingest_dates(facts.facts.plan, {TABLE: LazySource(path)}, REGISTRY)
    assert_refused(caught.value)


class _OocFacts(FkFacts):
    """The FK pair of the Door 2 tests, with a passthrough date column `p` on the child."""

    @staticmethod
    def child_table(c: Any) -> pa.Table:
        return FkFacts.child_table(c).append_column("p", date32([18_262, 18_263]))


def _with_far_p(fk: _OocFacts) -> pa.Table:
    return fk.child.set_column(
        fk.child.schema.get_field_index("p"), "p", date32([0, YEAR_10000_DAY])
    )


def test_out_of_core_refuses_a_far_resident_date_before_the_scratch_directory(
    tmp_path: Path,
) -> None:
    fk = _OocFacts()
    scratch = tmp_path / "scratch"
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        fk.run(_with_far_p(fk), temp_dir=scratch)
    assert_refused(caught.value, column="p")
    assert not scratch.exists()


def test_out_of_core_scans_the_passthrough_column_of_a_lazy_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fk = _OocFacts()
    path = _write(tmp_path / "child.parquet", _with_far_p(fk), 1)
    scratch = tmp_path / "scratch"
    asked: list[dict[str, Any]] = []
    original = LazySource.open_batches

    def recording(self: Any, rows: int, **options: Any) -> Any:
        asked.append(options)
        return original(self, rows, **options)

    monkeypatch.setattr(LazySource, "open_batches", recording)
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        fk.run(LazySource(path), temp_dir=scratch)
    assert_refused(caught.value, column="p")
    assert not scratch.exists()
    assert any("p" in (o.get("columns") or []) for o in asked)


# ---- the isolated route (AT-V7) and the admitted extremes (AT-V19) -------------------------------


@pytest.mark.parametrize("isolate", [False, True])
def test_the_isolated_route_refuses_a_far_date_under_the_mapping_key(isolate: bool) -> None:
    from decoy_engine.execution._isolated_run import run_pipeline_isolated

    # The isolated worker carries no key, so the date column is a passthrough beside a redacted
    # one: a strategy that needs a secret would fail before the source check.
    table = pa.table({"n": ["a", "b"], "p": date32([18_262, FAR_DAY])})
    cfg = make_config([redact("n")])
    del cfg["sources"]
    declare_rest(cfg, {TABLE: table})
    result = run_pipeline_isolated(
        cfg, {TABLE: table}, isolate=isolate, engine_version=ENGINE_VERSION
    )
    # The cell refusal is raised at Door 2 inside the child and reaches the parent as a failed run
    # with its registered reason, and the result holds no value.
    assert result.outcome == "crashed" and result.outputs is None
    assert result.reason is not None
    assert result.reason.code == "source_date_unrepresentable"
    # The public result carries the error class and the registered reason, not the message.
    assert result.error == "SourceDateUnrepresentableError"
    assert "10183" not in repr(result) and str(FAR_DAY) not in repr(result)


def test_the_first_and_last_calendar_days_still_run_and_come_back_exact() -> None:
    edge = pa.table(
        {
            "id": pa.array([0, 1], pa.int64()),
            "c": date32([18_262, 18_263]),
            "p": date32([-719_162, 2_932_896]),
        }
    )
    cfg = declare_rest(config(), {TABLE: edge})
    result = run_pipeline(
        cfg,
        {TABLE: edge},
        engine_version=ENGINE_VERSION,
        execution_mode="full_frame",
        auto_chunk=False,
        key_provider=key_provider(),
    )
    assert result.outputs[TABLE].column("p").to_pylist() == edge.column("p").to_pylist()
