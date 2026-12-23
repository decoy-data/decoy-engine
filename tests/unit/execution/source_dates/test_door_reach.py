"""AT-M4 (Door 1 rows): the declaration gate judges every schema a run meets, before the next read.

Two fixtures under `date_shift` on `c`: Z, a zone conflict, and B, a malformed pandas blob. Each
is refused with `SourceDateTypeUnsupportedError` (table `t`, kind `pandas_metadata`, the literal
location text and fix sentence, no cause or context) before the loader, the chunk pull, the batch
read, the first-chunk profile, the staging write or the spawn that would follow. Each site also
has an admitted control (the clean table) so a spy that stays at zero is known to be live.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import decoy_engine.execution._chunked_profile as chunked_profile
import decoy_engine.execution._isolated_run as isolated_run
import decoy_engine.profile as profile_pkg
from decoy_engine import RunTuning, reasons, run_mask_pipeline_chunked
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import PandasExecutionAdapter, run_pipeline
from decoy_engine.execution._guards import prepare_declared_execution_sources
from decoy_engine.execution.native._dispatch import run_native_or_oracle_chunked
from decoy_engine.execution.native.chunked._core import mask_chunked
from decoy_engine.io import SourceDateTypeUnsupportedError
from decoy_engine.profile import DeclarationRequest
from tests._declared_schema import declared_schema
from tests.native._chunked_entry_support import ENGINE_VERSION, key_provider
from tests.unit.execution.source_dates._support import (
    FIXTURES,
    TABLE,
    clean,
    config,
    expected_text,
    fixture,
)


def assert_refused(exc: BaseException, name: str) -> None:
    assert isinstance(exc, SourceDateTypeUnsupportedError)
    assert (exc.table, exc.column, exc.kind) == (
        TABLE,
        "c" if name == "Z" else None,
        "pandas_metadata",
    )
    assert str(exc) == expected_text(name)
    assert exc.__cause__ is None and exc.__context__ is None
    assert exc.code == reasons.runtime.SOURCE_DATE_TYPE_UNSUPPORTED


class Counter:
    """A call counter installed over a module attribute, forwarding to the original."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> None:
        self.calls = 0
        original = getattr(owner, name)

        def counted(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, counted)


def _run(**kwargs: Any) -> Any:
    return run_pipeline(
        kwargs.pop("cfg", config()),
        kwargs.pop("sources", None),
        engine_version=ENGINE_VERSION,
        execution_mode="full_frame",
        auto_chunk=False,
        key_provider=key_provider(),
        tuning=RunTuning(byte_estimate_routing=False, probe_routing=False),
        **kwargs,
    )


# ---- descriptor, resident, loader-declared, loader result ------------------------------------


@pytest.fixture
def batch_reads(monkeypatch: pytest.MonkeyPatch) -> Counter:
    return Counter(monkeypatch, pq.ParquetFile, "iter_batches")


@pytest.mark.parametrize("name", FIXTURES)
def test_a_local_parquet_descriptor_is_refused_from_the_footer(
    name: str, tmp_path: Path, batch_reads: Counter
) -> None:
    path = str(tmp_path / "t.parquet")
    pq.write_table(fixture(name), path)
    request = DeclarationRequest.for_descriptors(config(path=path))
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        prepare_declared_execution_sources(request)
    assert_refused(caught.value, name)
    assert batch_reads.calls == 0


@pytest.mark.parametrize("name", FIXTURES)
def test_a_local_parquet_descriptor_refuses_a_run_before_any_batch(
    name: str, tmp_path: Path, batch_reads: Counter
) -> None:
    path = str(tmp_path / "t.parquet")
    pq.write_table(fixture(name), path)
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _run(cfg=config(path=path))
    assert_refused(caught.value, name)
    assert batch_reads.calls == 0


def test_the_clean_descriptor_control_runs_and_reads_batches(
    tmp_path: Path, batch_reads: Counter
) -> None:
    path = str(tmp_path / "t.parquet")
    pq.write_table(clean(), path)
    _run(cfg=config(path=path))
    assert batch_reads.calls >= 1


@pytest.mark.parametrize("name", FIXTURES)
def test_a_resident_table_is_refused_before_profiling(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiled = Counter(monkeypatch, profile_pkg, "profile_source")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _run(sources={TABLE: fixture(name)})
    assert_refused(caught.value, name)
    assert profiled.calls == 0


def test_the_resident_control_profiles_and_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    profiled = Counter(monkeypatch, profile_pkg, "profile_source")
    assert _run(sources={TABLE: clean()}).outputs[TABLE].num_rows == 2
    assert profiled.calls >= 1


def _clean_file(tmp_path: Path) -> str:
    path = str(tmp_path / "t.parquet")
    pq.write_table(clean(), path)
    return path


class Loader:
    def __init__(self, table: pa.Table) -> None:
        self.table = table
        self.calls = 0

    def __call__(self, name: str) -> pa.Table:
        self.calls += 1
        return self.table


@pytest.mark.parametrize("name", FIXTURES)
def test_a_declared_loader_schema_is_refused_before_the_loader_runs(name: str) -> None:
    table = fixture(name)
    loader = Loader(table)
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _run(source_loader=loader, source_loader_schemas={TABLE: table.schema})
    assert_refused(caught.value, name)
    assert loader.calls == 0


def test_the_loader_control_runs(tmp_path: Path) -> None:
    loader = Loader(clean())
    _run(
        cfg=config(path=_clean_file(tmp_path)),
        source_loader=loader,
        source_loader_schemas={TABLE: clean().schema},
    )
    assert loader.calls >= 1


@pytest.mark.parametrize("name", FIXTURES)
def test_a_loader_result_is_refused_when_the_loader_returns(name: str, tmp_path: Path) -> None:
    loader = Loader(fixture(name))
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _run(
            cfg=config(path=_clean_file(tmp_path)),
            source_loader=loader,
            source_loader_schemas={TABLE: clean().schema},
        )
    assert_refused(caught.value, name)
    assert loader.calls == 1


# ---- chunked routes --------------------------------------------------------------------------


class Chunks:
    """A chunk stream that counts the pulls made from it."""

    def __init__(self, tables: list[pa.Table]) -> None:
        self.tables = tables
        self.pulls = 0

    def __iter__(self) -> Iterator[pa.Table]:
        for table in self.tables:
            self.pulls += 1
            yield table


def _oracle(cfg: dict[str, Any], chunks: Any, schema: pa.Schema | None = None) -> Any:
    return run_mask_pipeline_chunked(
        cfg,
        chunks,
        table=TABLE,
        source_schema=schema if schema is not None else declared_schema(cfg, TABLE),
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
    )


def _nch_dispatch(cfg: dict[str, Any], chunks: Any, schema: pa.Schema | None = None) -> Any:
    return run_native_or_oracle_chunked(
        cfg, chunks, table=TABLE, engine_version=ENGINE_VERSION, key_provider=key_provider()
    )


def _nch_core(cfg: dict[str, Any], chunks: Any, schema: pa.Schema | None = None) -> Any:
    return mask_chunked(
        cfg,
        chunks,
        table=TABLE,
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        sources=NO_SOURCES,
    )


ENTRIES: dict[str, Callable[..., Any]] = {
    "CH": _oracle,
    "NCH_dispatch": _nch_dispatch,
    "NCH_core": _nch_core,
}


@pytest.mark.parametrize("name", FIXTURES)
def test_a_declared_source_schema_is_refused_before_any_chunk_is_pulled(name: str) -> None:
    chunks = Chunks([clean()])
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        list(_oracle(config(), chunks, fixture(name).schema))
    assert_refused(caught.value, name)
    assert chunks.pulls == 0


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("name", FIXTURES)
def test_the_first_chunk_is_refused_before_the_first_chunk_profile(
    entry: str, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiled = Counter(monkeypatch, chunked_profile, "first_chunk_profile")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        list(ENTRIES[entry](config(), [fixture(name), clean()]))
    assert_refused(caught.value, name)
    assert profiled.calls == 0


@pytest.mark.parametrize("entry", ENTRIES)
def test_the_chunk_profile_spy_is_live_on_an_admitted_control(
    entry: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiled = Counter(monkeypatch, chunked_profile, "first_chunk_profile")
    assert list(ENTRIES[entry](config(), [clean(), clean()]))
    assert profiled.calls >= 1


def _work_calls(monkeypatch: pytest.MonkeyPatch) -> list[Counter]:
    from decoy_engine.execution.native import _operator_step

    return [
        Counter(monkeypatch, PandasExecutionAdapter, "run"),
        Counter(monkeypatch, _operator_step, "native_date_shift"),
    ]


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("name", FIXTURES)
def test_a_later_chunk_is_refused_before_it_reaches_an_adapter_or_a_kernel(
    entry: str, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    spies = _work_calls(monkeypatch)
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        list(ENTRIES[entry](config(), [clean(), fixture(name)]))
    assert_refused(caught.value, name)
    refused = [s.calls for s in spies]
    for spy in spies:
        spy.calls = 0
    list(ENTRIES[entry](config(), [clean()]))
    assert refused == [s.calls for s in spies], "chunk 2 must not reach an adapter or a kernel"
    assert sum(refused) >= 1


# ---- isolation -------------------------------------------------------------------------------


@pytest.mark.parametrize("isolate", [False, True])
@pytest.mark.parametrize("name", FIXTURES)
def test_the_isolated_parent_refuses_before_staging_or_spawn(
    name: str, isolate: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = Counter(monkeypatch, isolated_run, "_run_isolated")
    in_process = Counter(monkeypatch, isolated_run, "_run_in_process")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        isolated_run.run_pipeline_isolated(
            config(), {TABLE: fixture(name)}, isolate=isolate, engine_version=ENGINE_VERSION
        )
    assert_refused(caught.value, name)
    assert staged.calls == 0 and in_process.calls == 0


def test_the_isolated_control_reaches_the_route(monkeypatch: pytest.MonkeyPatch) -> None:
    in_process = Counter(monkeypatch, isolated_run, "_run_in_process")
    isolated_run.run_pipeline_isolated(
        config(), {TABLE: clean()}, isolate=False, engine_version=ENGINE_VERSION
    )
    assert in_process.calls == 1


def test_a_job_with_no_date_reads_keeps_the_malformed_blob_behavior() -> None:
    cfg = config()
    cfg["tables"][0]["columns"] = [
        {"name": "id", "strategy": "passthrough"},
        {"name": "c", "strategy": "passthrough"},
    ]
    with pytest.raises(Exception) as caught:
        _run(cfg=cfg, sources={TABLE: fixture("B")})
    assert not isinstance(caught.value, SourceDateTypeUnsupportedError)
