"""One CSV or fixed-width file is read for a whole run, or the run is refused."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import profile as profile_module
from decoy_engine import run_pipeline
from decoy_engine.errors import DecoyError
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import build_lazy_source, profile_source
from decoy_engine.profile._readers import CsvFileSource, FixedWidthFileSource, ParquetFileSource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.profile import _parts_support as s

_LAYOUT = {
    "columns": [
        {"name": "id", "start": 0, "width": 8},
        {"name": "cat", "start": 8, "width": 2},
    ]
}
_COLUMNS = [s.column("id", "hash", namespace="ns_id"), s.column("cat", "redact")]
_FORMATS = ["csv", "fixed_width"]


def _payload(fmt: str, first: int = 0, rows: int = 40) -> bytes:
    lines = [(f"k{i:05d}", "ab"[i % 2]) for i in range(first, first + rows)]
    if fmt == "csv":
        return "".join(["id,cat\n", *(f"{a},{b}\n" for a, b in lines)]).encode()
    return "".join(f"{a:<8}{b:<2}\n" for a, b in lines).encode()


def _job(tmp_path: Path, fmt: str) -> tuple[dict[str, Any], Path]:
    path = tmp_path / "in.dat"
    path.write_bytes(_payload(fmt))
    source = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "fixed_width":
        source["layout"] = _LAYOUT
    else:
        source["has_header"] = True
    tables = [{"name": "t", "columns": _COLUMNS}]
    return s.config({"t": source}, tables, tmp_path / "out"), path


def _change(path: Path, fmt: str, kind: str) -> None:
    """Same rows and schema, other values; only the file's identity tells them apart."""
    if kind == "removed":
        path.unlink()
        return
    before = path.stat()
    if kind == "replaced":
        other = path.with_name("other")
        other.write_bytes(_payload(fmt, 500))
        os.replace(other, path)
    else:
        path.write_bytes(_payload(fmt, 500))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 5_000_000_000))


_ROUTES: dict[str, dict[str, Any]] = {
    "full_frame": {"execution_mode": "full_frame", "auto_chunk": False},
    "chunked": {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 7},
    "stream": {"execution_mode": "stream", "chunk_size_rows": 7},
}


def _run(cfg: dict[str, Any], target: Path, **options: Any) -> Any:
    return run_pipeline(
        cfg,
        {"t": build_lazy_source("t", cfg["sources"]["t"])},
        sink=ParquetTransactionalSink(target),
        engine_version="t",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **options,
    )


def _refused(call: Callable[[], Any]) -> None:
    with pytest.raises(DecoyError) as caught:
        call()
    assert getattr(caught.value, "code", None) == "lazy_source_changed"


def _around_profile(
    monkeypatch: pytest.MonkeyPatch, moment: str, change: Callable[[], None]
) -> list[int]:
    real = profile_module.profile_source
    done: list[int] = []

    def around(*args: Any, **kwargs: Any) -> Any:
        done.append(1)
        if moment == "before_profile":
            change()
        found = real(*args, **kwargs)
        if moment == "after_profile":
            change()
        return found

    monkeypatch.setattr(profile_module, "profile_source", around)
    return done


@pytest.mark.parametrize("route", sorted(_ROUTES))
@pytest.mark.parametrize("moment", ["before_profile", "after_profile"])
@pytest.mark.parametrize("kind", ["replaced", "rewritten", "removed"])
@pytest.mark.parametrize("fmt", _FORMATS)
def test_a_file_changed_during_a_run_refuses_and_publishes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fmt: str,
    kind: str,
    moment: str,
    route: str,
) -> None:
    cfg, path = _job(tmp_path, fmt)
    done = _around_profile(monkeypatch, moment, lambda: _change(path, fmt, kind))
    target = tmp_path / "delivered"
    _refused(lambda: _run(cfg, target, **_ROUTES[route]))
    assert done, "the change never happened"
    assert not list(target.rglob("*.parquet"))


_DATA_READS: dict[str, Callable[[Any], Any]] = {
    "to_table": lambda src: src.to_table(),
    "iter_batches": lambda src: list(src.iter_batches(7)),
    "open_batches": lambda src: list(src.open_batches(7).batches),
}


@pytest.mark.parametrize("read", sorted(_DATA_READS))
@pytest.mark.parametrize("kind", ["replaced", "rewritten", "removed"])
@pytest.mark.parametrize("fmt", _FORMATS)
def test_a_data_read_after_the_facts_holds_the_file(
    tmp_path: Path, fmt: str, kind: str, read: str
) -> None:
    """Also when the facts were counted again for the new file."""
    cfg, path = _job(tmp_path, fmt)
    source = build_lazy_source("t", cfg["sources"]["t"])
    source.footer_facts()
    _change(path, fmt, kind)
    if kind != "removed":
        source.footer_facts()
    _refused(lambda: _DATA_READS[read](source))


@pytest.mark.parametrize("read", sorted(_DATA_READS))
@pytest.mark.parametrize("fmt", _FORMATS)
def test_a_data_read_without_facts_refuses_a_change_under_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: str, read: str
) -> None:
    from decoy_engine.profile import _lazy_csv, _lazy_fixed_width

    cfg, path = _job(tmp_path, fmt)
    source = build_lazy_source("t", cfg["sources"]["t"])
    module, name = (
        (_lazy_csv, "read_csv_source")
        if fmt == "csv"
        else (_lazy_fixed_width, "iter_fixed_width_records")
    )
    real = getattr(module, name)

    def changing(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        if kwargs.get("nrows") == 0:  # the header read
            return found
        return _then(found, lambda: _change(path, fmt, "rewritten"))

    monkeypatch.setattr(module, name, changing)
    _refused(lambda: _DATA_READS[read](source))


def _then(items: Any, change: Callable[[], None]) -> Any:
    changed = False
    try:
        for item in items:
            yield item
            if not changed:
                changed = True
                change()
    finally:
        items.close()


@pytest.mark.parametrize("fmt", _FORMATS)
def test_a_file_nobody_changed_runs_and_reads_as_often_as_asked(tmp_path: Path, fmt: str) -> None:
    cfg, _ = _job(tmp_path, fmt)
    source = build_lazy_source("t", cfg["sources"]["t"])
    for _ in range(2):
        for read in _DATA_READS.values():
            read(source)
    _run(cfg, tmp_path / "delivered", **_ROUTES["chunked"])
    assert list((tmp_path / "delivered").rglob("*.parquet"))


@pytest.mark.parametrize("fmt", _FORMATS)
def test_the_facts_of_a_removed_file_are_refused(tmp_path: Path, fmt: str) -> None:
    cfg, path = _job(tmp_path, fmt)
    source = build_lazy_source("t", cfg["sources"]["t"])
    source.footer_facts()
    path.unlink()
    _refused(source.footer_facts)
    _refused(lambda: source.num_rows)


@pytest.mark.parametrize("fmt", _FORMATS)
def test_the_profile_reader_of_a_changed_source_is_refused(tmp_path: Path, fmt: str) -> None:
    cfg, path = _job(tmp_path, fmt)
    source = build_lazy_source("t", cfg["sources"]["t"])
    source.footer_facts()
    _change(path, fmt, "replaced")
    _refused(lambda: ParquetFileSource.from_lazy(source))


@pytest.mark.parametrize("fmt", _FORMATS)
def test_a_file_changed_while_it_is_profiled_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: str
) -> None:
    cfg, path = _job(tmp_path, fmt)
    source = build_lazy_source("t", cfg["sources"]["t"])
    reader = CsvFileSource if fmt == "csv" else FixedWidthFileSource
    real = reader.sample_frame

    def after_the_sample(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        _change(path, fmt, "rewritten")
        return found

    monkeypatch.setattr(reader, "sample_frame", after_the_sample)
    _refused(lambda: profile_source(cfg, supplied_sources={"t": source}))
