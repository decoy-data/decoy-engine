"""A CSV record with more or fewer fields than the header stops every command before any output.

The rule `ssn: redact` must cover the field under `ssn` and `id: passthrough` only the field under
`id`. Each case runs a public entry point on a file on disk and then looks for files left behind.
"""

from __future__ import annotations

import copy
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import (
    CsvDialect,
    PipelineConfig,
    PipelineValidationError,
    RunTuning,
    explain_pipeline,
    read_csv_source,
    run_pipeline,
    scan_sources,
)
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import build_lazy_source, profile_source
from decoy_engine.profiling import distribution_snapshot_document, starter_config
from decoy_engine.subset import select_subset, subset_request_from_config
from tests._declared_schema import declare_rest

SSN = "078291952"
CODE = "source_file.column_count_mismatch"
SECRET = "CSV_WIDTH_TEST_SECRET"
# More rows than one block of any reader, so that the last record is found late.
ROWS = 70_000


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET, "0123456789abcdef" * 4)


def _write(path: Path, rows: int, wide: Callable[[int], bool], extra: str = ",x") -> None:
    lines = (f"r{i},{SSN}{extra if wide(i) else ''}\n" for i in range(rows))
    path.write_text("id,ssn\n" + "".join(lines))


def _lost(path: Path, rows: int, at: int) -> None:
    lines = (f"{SSN}\n" if i == at else f"r{i},{SSN}\n" for i in range(rows))
    path.write_text("id,ssn\n" + "".join(lines))


FILES: dict[str, Callable[[Path], None]] = {
    "every record": lambda p: _write(p, 2_000, lambda i: True),
    "the first record": lambda p: _write(p, 2_000, lambda i: i == 0),
    "the start of a block": lambda p: _write(p, ROWS, lambda i: i == 65_536),
    "the last record": lambda p: _write(p, ROWS, lambda i: i == ROWS - 1),
    # the row lost its first cell, so its ssn stands under `id`, which is published
    "a lost cell in the first record": lambda p: _lost(p, 2_000, 0),
    "a lost cell in the last record": lambda p: _lost(p, ROWS, ROWS - 1),
}


def _good(path: Path) -> None:
    _write(path, 2_000, lambda i: False)


def _flat(root: Path, **top: Any) -> dict[str, Any]:
    return _config(root, {"t": [_col("id", "passthrough"), _col("ssn", "redact")]}, **top)


def _col(name: str, strategy: str, **fields: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **fields}


def _related(root: Path, **top: Any) -> dict[str, Any]:
    key = _col("id", "hash", namespace="n")
    tables = {"t": [key, _col("ssn", "redact")], "u": [dict(key), _col("ssn", "redact")]}
    related = {
        "parent": {"table": "t", "columns": ["id"]},
        "children": [{"table": "u", "columns": ["id"]}],
        "orphan_policy": "preserve",
        "namespace": "n",
    }
    return _config(root, tables, relationships=[related], **top)


def _subset(root: Path) -> dict[str, Any]:
    seed = {"table": "t", "mode": "sample", "key_columns": ["id"], "count": 5}
    return _related(root, subset={"seeds": [seed]})


def _config(root: Path, tables: dict[str, Any], **top: Any) -> dict[str, Any]:
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{SECRET}"},
        "sources": {
            t: {"type": "file", "format": "csv", "has_header": True, "path": str(root / f"{t}.csv")}
            for t in tables
        },
        "tables": [{"name": t, "columns": columns} for t, columns in tables.items()],
        "targets": {
            t: {"type": "file", "format": "parquet", "path": str(root / "out" / f"{t}.parquet")}
            for t in tables
        },
        **top,
    }
    config: dict[str, Any] = PipelineConfig.model_validate(declare_rest(raw)).model_dump()
    return config


def _lazy(config: dict[str, Any]) -> dict[str, Any]:
    return {t: build_lazy_source(t, copy.deepcopy(d)) for t, d in config["sources"].items()}


def _whole(config: dict[str, Any]) -> dict[str, Any]:
    return {
        t: pa.Table.from_pandas(
            read_csv_source(d["path"], CsvDialect(), table=t, dtype=str), preserve_index=False
        )
        for t, d in config["sources"].items()
    }


CHUNKED = {"auto_chunk_threshold_rows": 1_000, "chunk_size_rows": 1_000}
FALLBACK = RunTuning(resident_fallback=True)
QUARANTINE = {"enabled": True, "output_path": "q.jsonl", "triggers": ["format_error"]}

Case = tuple[Callable[..., dict[str, Any]], Callable[..., dict[str, Any]], dict[str, Any]]
ROUTES: dict[str, Case] = {
    "whole tables": (_flat, _whole, {"execution_mode": "full_frame"}),
    "full frame": (_flat, _lazy, {"tuning": FALLBACK, "auto_chunk": False}),
    "auto": (_flat, _lazy, {"tuning": FALLBACK}),
    "auto in chunks": (_flat, _lazy, {"tuning": FALLBACK, **CHUNKED}),
    "stream": (_flat, _lazy, {"execution_mode": "stream", **CHUNKED}),
    "sequential": (_related, _lazy, {"execution_mode": "sequential"}),
    "out of core": (_related, _lazy, {"execution_mode": "out_of_core"}),
    "subset": (_subset, _lazy, {"tuning": FALLBACK}),
    "post-mask check": (_flat, _lazy, {"tuning": FALLBACK, "post_validation": True}),
    "post-scan": (
        lambda root: _flat(root, post_scan={"integrity": True}),
        _lazy,
        {"tuning": FALLBACK},
    ),
    "quarantine": (
        lambda root: _flat(root, quarantine=QUARANTINE),
        _lazy,
        {"tuning": FALLBACK, "quarantine_path": "q.jsonl"},
    ),
}


def _run(root: Path, case: Case) -> dict[str, pa.Table]:
    make, sources, options = case
    config = make(root)
    options = dict(options)
    if "quarantine_path" in options:
        options["quarantine_path"] = str(root / options["quarantine_path"])
    sink = ParquetTransactionalSink(root / "out")
    result = run_pipeline(
        config, sources(config), engine_version="width-test", sink=sink, base_dir=root, **options
    )
    streamed = {p.stem: pq.read_table(p) for p in (root / "out").rglob("*.parquet")}
    return {**result.outputs, **streamed}


def _left(root: Path) -> list[str]:
    return [p.name for p in root.rglob("*") if p.is_file() and p.suffix != ".csv"]


@pytest.mark.parametrize("case", ROUTES.values(), ids=ROUTES)
@pytest.mark.parametrize("write", FILES.values(), ids=FILES)
def test_a_run_is_refused_and_leaves_no_file(
    tmp_path: Path, write: Callable[[Path], None], case: Case
) -> None:
    # The wide file comes last where there are two, so that a good table is done before it.
    _good(tmp_path / "t.csv")
    write(tmp_path / ("t.csv" if case[0] is not _related else "u.csv"))
    if not (tmp_path / "u.csv").exists():
        _good(tmp_path / "u.csv")
    with pytest.raises(PipelineValidationError) as info:
        _run(tmp_path, case)
    assert info.value.code == CODE
    assert SSN not in str(info.value)
    assert _left(tmp_path) == []


@pytest.mark.parametrize("case", ROUTES.values(), ids=ROUTES)
def test_the_same_run_writes_its_table_when_the_widths_agree(tmp_path: Path, case: Case) -> None:
    _good(tmp_path / "t.csv")
    _good(tmp_path / "u.csv")
    written = _run(tmp_path, case)
    assert written["t"].num_rows > 0
    for table in written.values():
        assert SSN not in table.column("id").to_pylist()
        assert set(table.column("ssn").to_pylist()) == {"REDACTED"}


@pytest.mark.parametrize("transactional", [True, False])
def test_a_plain_sink_keeps_the_tables_it_got_before_the_refusal(
    tmp_path: Path, transactional: bool
) -> None:
    """A plain callable cannot take a table back: that is its contract. A transactional sink can."""
    _good(tmp_path / "t.csv")
    # Past the sample that the run profiles first, so that only the load finds it.
    _write(tmp_path / "u.csv", 12_000, lambda i: i == 11_999)
    config = _related(tmp_path)
    got: list[str] = []
    text = pa.schema([("id", pa.string()), ("ssn", pa.string())])

    def load(table: str) -> pa.Table:
        path = config["sources"][table]["path"]
        frame = read_csv_source(path, CsvDialect(), table=table, dtype=str)
        return pa.Table.from_pandas(frame, schema=text, preserve_index=False)

    sink = ParquetTransactionalSink(tmp_path / "out") if transactional else None
    with pytest.raises(PipelineValidationError) as info:
        run_pipeline(
            config,
            {},
            engine_version="width-test",
            execution_mode="sequential",
            source_loader=load,
            source_loader_schemas={"t": text, "u": text},
            sink=sink or (lambda table, data: got.append(table)),  # type: ignore[arg-type]
        )
    assert info.value.code == CODE
    assert got == ([] if transactional else ["t"])
    assert _left(tmp_path) == []


def test_a_scan_sample_is_not_refused_for_the_row_after_it(tmp_path: Path) -> None:
    _write(tmp_path / "t.csv", 40, lambda i: i == 5)
    scan = scan_sources(_source(tmp_path), sample_rows=5).tables[0]
    assert (scan.profile.row_count, scan.row_count >= 6, scan.row_count_exact) == (5, True, False)
    with pytest.raises(PipelineValidationError, match=r"record 6 \(line 7\)"):
        scan_sources(_source(tmp_path), sample_rows=6)


@pytest.mark.parametrize("case", ROUTES.values(), ids=ROUTES)
@pytest.mark.parametrize("extra", [",", ',,""'])
def test_empty_extra_fields_change_no_output(tmp_path: Path, extra: str, case: Case) -> None:
    written = []
    for name, wide in (("plain", False), ("extra", True)):
        root = tmp_path / name
        root.mkdir()
        for table in ("t.csv", "u.csv"):
            _write(root / table, 3_000, lambda i, wide=wide: wide and i % 2 == 0, extra)  # type: ignore[misc]
        with warnings.catch_warnings():
            warnings.simplefilter("error", pd.errors.ParserWarning)
            written.append(_run(root, case))
    plain, extended = written
    assert plain.keys() == extended.keys()
    for name, table in plain.items():
        assert extended[name].to_pydict() == table.to_pydict()
        assert set(table.column("ssn").to_pylist()) == {"REDACTED"}


@pytest.mark.filterwarnings("ignore:Falling back to the 'python' engine")
@pytest.mark.parametrize("header", [True, False])
def test_a_short_head_sample_is_the_end_of_the_file(tmp_path: Path, header: bool) -> None:
    rows = ["1§1", "2§2", "3§3", "4§4", '""', "5§5", "6§6"]
    (tmp_path / "t.csv").write_text("\n".join(["a§b"] * header + rows) + "\n", encoding="utf-8")
    names = {} if header else {"column_names": ["a", "b"]}
    source = _source(tmp_path)
    source["t"].update(has_header=header, delimiter="§", **names)
    for asked, scanned, exact in ((5, 5, False), (6, 6, True), (7, 6, True)):
        scan = scan_sources(source, sample_rows=asked).tables[0]
        assert (scan.profile.row_count, scan.row_count_exact) == (scanned, exact)


def _source(root: Path) -> dict[str, Any]:
    path = str(root / "t.csv")
    return {"t": {"type": "file", "format": "csv", "path": path, "has_header": True}}


def _fit(root: Path) -> Any:
    frame = read_csv_source(root / "t.csv", CsvDialect(), table="t")
    return distribution_snapshot_document(frame, include_values=True)


def _plan_subset(root: Path) -> Any:
    config = _subset(root)
    request = subset_request_from_config(config)
    assert request is not None
    return select_subset(request, _lazy(config), config=config)


# Every command that reads the whole file finds the record wherever it is.
WHOLE_READS: dict[str, Callable[[Path], Any]] = {
    "scan of all rows": lambda r: scan_sources(_source(r), sample_rows=None),
    "random scan": lambda r: scan_sources(_source(r), sample_rows=50, strategy="random"),
    "init": lambda r: starter_config(scan_sources(_source(r), sample_rows=None)),
    "fit": _fit,
    "profile of all rows": lambda r: profile_source(
        _flat(r), sample_rows=None, seed=1, residency="full"
    ),
    "explain": lambda r: explain_pipeline(
        _flat(r), _lazy(_flat(r)), engine_version="width-test", tuning=FALLBACK
    ),
    "subset plan": _plan_subset,
}
# A sample stops the reader early, so it finds a wide record among the rows it reads.
SAMPLES: dict[str, Callable[[Path], Any]] = {
    "scan": lambda r: scan_sources(_source(r), sample_rows=50),
    "init of a sample": lambda r: starter_config(scan_sources(_source(r), sample_rows=50)),
    "profile": lambda r: profile_source(_flat(r), sample_rows=50, seed=1),
}
EARLY = ("every record", "the first record", "a lost cell in the first record")


@pytest.mark.parametrize(
    ("read", "write"),
    [(read, write) for read in WHOLE_READS.values() for write in FILES.values()]
    + [(read, FILES[name]) for read in SAMPLES.values() for name in EARLY],
    ids=[f"{r}-{w}" for r in WHOLE_READS for w in FILES]
    + [f"{r}-{w}" for r in SAMPLES for w in EARLY],
)
def test_a_command_that_reads_the_record_is_refused(
    tmp_path: Path, read: Callable[[Path], Any], write: Callable[[Path], None]
) -> None:
    _good(tmp_path / "u.csv")
    write(tmp_path / "t.csv")
    with pytest.raises(PipelineValidationError) as info:
        read(tmp_path)
    assert info.value.code == CODE
    assert "source t record " in str(info.value)
    assert SSN not in str(info.value)


@pytest.mark.parametrize(
    "read", [*WHOLE_READS.values(), *SAMPLES.values()], ids=[*WHOLE_READS, *SAMPLES]
)
def test_the_same_command_ends_when_the_widths_agree(
    tmp_path: Path, read: Callable[[Path], Any]
) -> None:
    _good(tmp_path / "t.csv")
    _good(tmp_path / "u.csv")
    assert read(tmp_path) is not None
