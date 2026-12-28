"""`parts` on a file source: the config key, the builders, one pin from profile to run, and
every engine consumer of a source path."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from decoy_engine import profile as profile_module
from decoy_engine import run_pipeline
from decoy_engine.config import FileSource
from decoy_engine.errors import DecoyError
from decoy_engine.profile import build_declared_source, build_lazy_source, profile_source
from decoy_engine.profile._lazy_csv import CsvLazySource
from decoy_engine.profile._lazy_fixed_width import FixedWidthLazySource
from decoy_engine.profile._readers import LazySource, ParquetFileSource
from decoy_engine.profile.parts import PartsLazySource, parts_source
from decoy_engine.profiling import scan_set
from decoy_engine.profiling._starter_targets import allocate_targets
from decoy_engine.profiling.scan_set import ScanSet, TableScan
from decoy_engine.subset import subset_inputs_from_config
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.profile import _parts_support as s

_SEEDS = {
    "seeds": [
        {"table": "t", "mode": "filter", "predicates": [{"column": "n", "op": "lt", "value": 20}]}
    ]
}


def _refused(call: Callable[[], Any], code: str) -> None:
    with pytest.raises(DecoyError) as caught:
        call()
    assert str(getattr(caught.value, "code", "")).endswith(code), caught.value


# -- the key -----------------------------------------------------------------

_BASE = {"type": "file", "format": "parquet", "path": "d"}


@pytest.mark.parametrize("pattern", ["*.parquet", "part-?.parquet", "*", "a.b"])
def test_a_pattern_is_accepted_and_dumped(pattern: str) -> None:
    assert FileSource.model_validate({**_BASE, "parts": pattern}).model_dump()["parts"] == pattern


@pytest.mark.parametrize("pattern", ["", "a/b", "a\\b", "[ab].parquet", "a]", "**", "x**.parquet"])
def test_an_invalid_pattern_is_refused_at_parse(pattern: str) -> None:
    with pytest.raises(ValidationError) as caught:
        FileSource.model_validate({**_BASE, "parts": pattern})
    assert caught.value.errors()[0]["type"] == "source_file.parts_pattern_invalid"


@pytest.mark.parametrize(
    "other",
    [
        {"format": "csv", "has_header": True},
        {"format": "fixed_width", "layout": {"columns": [{"name": "a", "start": 0, "width": 1}]}},
    ],
)
def test_another_format_is_refused_at_parse(other: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        FileSource.model_validate({**_BASE, **other, "parts": "*"})
    assert caught.value.errors()[0]["type"] == "source_file.parts_format_unsupported"


@pytest.mark.parametrize("given", [{}, {"parts": None}])
def test_without_the_key_the_dump_has_no_parts(given: dict[str, Any]) -> None:
    dumped = FileSource.model_validate({**_BASE, **given}).model_dump()
    assert dumped == {"type": "file", "format": "parquet", "path": "d", "layout": None}


# -- builders ----------------------------------------------------------------


def test_both_builders_read_the_parts(tmp_path: Path) -> None:
    folder, single = s.write_both(tmp_path, "t", s.table())
    described = s.descriptor(folder, parts=True)
    lazy = build_lazy_source("t", described)
    assert isinstance(lazy, PartsLazySource)
    assert lazy.to_table().equals(pq.read_table(single), check_metadata=True)
    resident = build_declared_source("t", described)
    assert isinstance(resident, ParquetFileSource)
    assert resident.row_count().value == 64 and resident.row_count().exact
    assert resident.schema().equals(pq.read_schema(single))
    assert resident.to_frame().equals(pq.read_table(single).to_pandas())
    assert resident.sample_table(10).equals(pq.read_table(single).slice(0, 10))


def test_without_the_key_the_builders_read_the_file(tmp_path: Path) -> None:
    _, single = s.write_both(tmp_path, "t", s.table())
    assert type(build_lazy_source("t", s.descriptor(single, parts=False))) is LazySource


# -- from_lazy ---------------------------------------------------------------


def _csv(tmp_path: Path) -> Any:
    path = tmp_path / "c.csv"
    path.write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
    return build_lazy_source(
        "c", {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    )


def _fixed(tmp_path: Path) -> Any:
    path = tmp_path / "f.txt"
    path.write_text("1x\n2y\n", encoding="utf-8")
    layout = {
        "columns": [{"name": "a", "start": 0, "width": 1}, {"name": "b", "start": 1, "width": 1}]
    }
    return build_lazy_source(
        "f", {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}
    )


def _parts(tmp_path: Path) -> Any:
    return parts_source(s.write_folder(tmp_path / "d", s.table()), "*.parquet", table="t")


@pytest.mark.parametrize(
    ("make", "rows", "names"),
    [(_csv, 2, ["a", "b"]), (_fixed, 2, ["a", "b"]), (_parts, 64, ["id", "n", "cat"])],
)
def test_the_reader_from_a_lazy_source_reads_what_it_reads(
    tmp_path: Path, make: Callable[[Path], Any], rows: int, names: list[str]
) -> None:
    lazy = make(tmp_path)
    assert isinstance(lazy, (CsvLazySource, FixedWidthLazySource, PartsLazySource))
    reader = ParquetFileSource.from_lazy(lazy)
    frame = reader.to_frame()
    assert list(frame.columns) == names and len(frame) == rows


def test_the_reader_from_a_parts_source_keeps_its_pin(tmp_path: Path) -> None:
    lazy = _parts(tmp_path)
    lazy.footer_facts()
    reader = ParquetFileSource.from_lazy(lazy)
    os.remove(lazy.path / "part-000.parquet")
    _refused(reader.row_count, "lazy_source_changed")


# -- one file replaced -------------------------------------------------------


def _swap(path: Path, tmp_path: Path) -> None:
    """Another file with the same rows, schema and null counts takes the place of `path`."""
    other = tmp_path / "other"
    pq.write_table(s.table(start=500), other)
    os.replace(other, path)


_SINGLE_READS: dict[str, Callable[[LazySource], Any]] = {
    "schema": lambda source: source.schema,
    "rows": lambda source: source.num_rows,
    "nulls": lambda source: source.column_null_counts(),
    "facts": lambda source: source.footer_facts(),
    "table": lambda source: source.to_table(),
    "batches": lambda source: list(source.iter_batches(16)),
    "opened": lambda source: list(source.open_batches(16).batches),
}


@pytest.mark.parametrize("read", sorted(_SINGLE_READS))
def test_a_replaced_file_is_refused_on_every_read(tmp_path: Path, read: str) -> None:
    _, single = s.write_both(tmp_path, "t", s.table())
    source = LazySource(single)
    source.footer_facts()
    _swap(single, tmp_path)
    _refused(lambda: _SINGLE_READS[read](source), "lazy_source_changed")


@pytest.mark.parametrize("read", ["batches", "opened"])
def test_a_file_replaced_during_a_stream_is_refused_at_its_end(tmp_path: Path, read: str) -> None:
    _, single = s.write_both(tmp_path, "t", s.table())
    source = LazySource(single)
    stream = source.iter_batches(16) if read == "batches" else iter(source.open_batches(16).batches)
    next(stream)
    _swap(single, tmp_path)
    _refused(lambda: list(stream), "lazy_source_changed")


def test_a_file_nobody_changed_reads_as_often_as_asked(tmp_path: Path) -> None:
    _, single = s.write_both(tmp_path, "t", s.table())
    source = LazySource(single)
    for _ in range(2):
        for read in _SINGLE_READS.values():
            read(source)


# -- one pin from profile to run ---------------------------------------------


def _job(tmp_path: Path, *, parts: bool) -> tuple[dict[str, Any], Path, Any]:
    folder, single = s.write_both(tmp_path, "t", s.table())
    path = folder if parts else single
    cfg = s.config({"t": s.descriptor(path, parts=parts)}, s.ONE_TABLE, tmp_path / "out")
    source = build_lazy_source("t", cfg["sources"]["t"])
    return cfg, path, source


def _change(path: Path, tmp_path: Path, kind: str) -> None:
    if path.is_file():
        _swap(path, tmp_path)
        return
    part = path / "part-002.parquet"
    if kind == "added":
        pq.write_table(s.table(3, 900), path / "part-009.parquet")
    elif kind == "removed":
        part.unlink()
    elif kind == "replaced":
        other = tmp_path / "other"
        pq.write_table(pq.read_table(part), other)
        os.replace(other, part)
    else:
        part.rename(path / "part-008.parquet")


_CHANGES = [(False, "replaced")] + [(True, k) for k in ("added", "removed", "replaced", "renamed")]


@pytest.mark.parametrize("moment", ["before_profile", "after_profile"])
@pytest.mark.parametrize(("parts", "kind"), _CHANGES)
def test_a_change_between_profile_and_run_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parts: bool, kind: str, moment: str
) -> None:
    cfg, path, source = _job(tmp_path, parts=parts)
    real = profile_module.profile_source

    def around(*args: Any, **kwargs: Any) -> Any:
        if moment == "before_profile":
            _change(path, tmp_path, kind)
        found = real(*args, **kwargs)
        if moment == "after_profile":
            _change(path, tmp_path, kind)
        return found

    monkeypatch.setattr(profile_module, "profile_source", around)
    _refused(
        lambda: run_pipeline(
            cfg, {"t": source}, engine_version="t", key_provider=THROWAWAY_KEY_PROVIDER
        ),
        "lazy_source_changed",
    )


def test_the_profile_reads_the_supplied_parts_source(tmp_path: Path) -> None:
    cfg, path, source = _job(tmp_path, parts=True)
    source.footer_facts()
    _change(path, tmp_path, "removed")
    _refused(lambda: profile_source(cfg, supplied_sources={"t": source}), "lazy_source_changed")


def _others(tmp_path: Path) -> dict[str, Any]:
    folder = s.write_folder(tmp_path / "elsewhere", s.table(5))
    return {
        "another_folder": parts_source(folder, "*.parquet", table="t"),
        "another_pattern": parts_source(tmp_path / "t_parts", "part-00*", table="t"),
        "a_table": s.table(5),
    }


@pytest.mark.parametrize("other", ["another_folder", "another_pattern", "a_table"])
def test_the_profile_keeps_the_descriptor_for_any_other_supplied_source(
    tmp_path: Path, other: str
) -> None:
    cfg, _, _ = _job(tmp_path, parts=True)
    given = _others(tmp_path)[other]
    profile = profile_source(cfg, supplied_sources={"t": given})
    assert profile.tables[0].row_count == 64


# -- unmatched files ---------------------------------------------------------


def test_the_source_counts_the_files_the_pattern_leaves_out(tmp_path: Path) -> None:
    source = _parts(tmp_path)
    for name in ("notes.txt", "extra.csv", "_SUCCESS"):
        (source.path / name).write_text("x", encoding="utf-8")
    assert source.unmatched_files == 2


# -- the other consumers -----------------------------------------------------


def test_the_subset_stage_reads_the_parts(tmp_path: Path) -> None:
    folder, single = s.write_both(tmp_path, "t", s.table())
    outputs = []
    for path, parts in ((folder, True), (single, False)):
        cfg = s.config(
            {"t": s.descriptor(path, parts=parts)},
            s.ONE_TABLE,
            tmp_path / "out",
            subset=_SEEDS,
        )
        outputs.append(
            run_pipeline(
                cfg,
                {"t": build_lazy_source("t", cfg["sources"]["t"])},
                engine_version="t",
                key_provider=THROWAWAY_KEY_PROVIDER,
            ).outputs["t"]
        )
    assert outputs[0].equals(outputs[1]) and outputs[0].num_rows < 64


def test_standalone_subset_refuses_a_parts_source(tmp_path: Path) -> None:
    folder, _ = s.write_both(tmp_path, "t", s.table())
    cfg = s.config(
        {"t": s.descriptor(folder, parts=True)},
        s.ONE_TABLE,
        tmp_path / "out",
        subset=_SEEDS,
    )
    _refused(lambda: subset_inputs_from_config(cfg), "parts_format_unsupported")


@pytest.mark.parametrize(
    ("path", "expected"),
    [("data/patients", "data/patients.masked.parquet"), ("patients", "patients.masked.parquet")],
)
def test_the_starter_target_is_beside_the_folder(path: str, expected: str) -> None:
    scanned = TableScan.__new__(TableScan)
    object.__setattr__(scanned, "name", "p")
    object.__setattr__(
        scanned, "descriptor", {"type": "file", "format": "parquet", "path": path, "parts": "*"}
    )
    scan = ScanSet.__new__(ScanSet)
    object.__setattr__(scan, "tables", (scanned,))
    assert allocate_targets(scan, {})["p"]["path"] == expected


@pytest.mark.parametrize("path", [".", ".."])
def test_the_starter_target_of_a_relative_folder_is_outside_it(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a" / "b").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "a" / "b")
    scanned = TableScan.__new__(TableScan)
    object.__setattr__(scanned, "name", "p")
    object.__setattr__(
        scanned, "descriptor", {"type": "file", "format": "parquet", "path": path, "parts": "*"}
    )
    scan = ScanSet.__new__(ScanSet)
    object.__setattr__(scan, "tables", (scanned,))
    target = Path(allocate_targets(scan, {})["p"]["path"]).resolve()
    assert not target.is_relative_to(Path(path).resolve())


def test_scan_integrity_reads_the_parts(tmp_path: Path) -> None:
    from decoy_engine.profiling._scan_integrity import _open_keys

    folder, _ = s.write_both(tmp_path, "t", s.table())
    keys = _open_keys(0, "t", s.descriptor(folder, parts=True), ["id"])
    assert sum(batch.num_rows for batch in keys.batches()) == 64


# -- one reader per file -------------------------------------------------------


@pytest.mark.parametrize("strategy", ["full", "head", "random"])
def test_a_scan_reads_a_folder_of_parts(tmp_path: Path, strategy: str) -> None:
    folder, _ = s.write_both(tmp_path, "t", s.table())
    (scanned,) = scan_set.scan_sources(
        {"t": s.descriptor(folder, parts=True)}, strategy=strategy
    ).tables
    assert scanned.profile.row_count == 64


@pytest.mark.parametrize("strategy", ["full", "head", "random"])
@pytest.mark.parametrize("kind", ["added", "removed", "replaced", "renamed"])
def test_a_part_changed_between_the_reads_of_a_scan_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, strategy: str
) -> None:
    folder, _ = s.write_both(tmp_path, "t", s.table())
    real = scan_set.stored_integers

    def after_the_first_read(*args: Any, **kwargs: Any) -> Any:
        _change(folder, tmp_path, kind)
        return real(*args, **kwargs)

    monkeypatch.setattr(scan_set, "stored_integers", after_the_first_read)
    _refused(
        lambda: scan_set.scan_sources({"t": s.descriptor(folder, parts=True)}, strategy=strategy),
        "lazy_source_changed",
    )


@pytest.mark.parametrize("parts", [False, True])
def test_a_reader_holding_a_lazy_source_checks_with_its_pin(tmp_path: Path, parts: bool) -> None:
    folder, single = s.write_both(tmp_path, "t", s.table())
    lazy = build_lazy_source("t", s.descriptor(folder if parts else single, parts=parts))
    assert lazy is not None
    lazy.footer_facts()
    _change(folder if parts else single, tmp_path, "replaced")
    reader = ParquetFileSource.from_lazy(lazy)
    _refused(lambda: reader.unchanged_check("t", "changed"), "lazy_source_changed")


@pytest.mark.parametrize("read", ["batches", "opened", "table"])
def test_a_data_read_alone_does_not_pin(tmp_path: Path, read: str) -> None:
    _, single = s.write_both(tmp_path, "t", s.table())
    source = LazySource(single)
    _SINGLE_READS[read](source)
    _swap(single, tmp_path)
    assert source.footer_facts().num_rows == 64


def test_a_part_rewritten_in_place_during_a_scan_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, _ = s.write_both(tmp_path, "t", s.table())
    real = scan_set.stored_integers

    def after_the_first_read(*args: Any, **kwargs: Any) -> Any:
        os.utime(folder / "part-002.parquet", ns=(1, 1))
        return real(*args, **kwargs)

    monkeypatch.setattr(scan_set, "stored_integers", after_the_first_read)
    _refused(
        lambda: scan_set.scan_sources({"t": s.descriptor(folder, parts=True)}, strategy="full"),
        "lazy_source_changed",
    )


def test_a_part_changed_after_the_last_read_of_a_scan_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, _ = s.write_both(tmp_path, "t", s.table())
    real = scan_set._column_shapes

    def after_the_last_read(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        _change(folder, tmp_path, "removed")
        return found

    monkeypatch.setattr(scan_set, "_column_shapes", after_the_last_read)
    _refused(
        lambda: scan_set.scan_sources({"t": s.descriptor(folder, parts=True)}),
        "lazy_source_changed",
    )
