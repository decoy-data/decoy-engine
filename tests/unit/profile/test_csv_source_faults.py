"""A CSV source that cannot be read is refused with a typed `source_file.*` reason and the table,
whatever reads it. The reason comes from the read that met the fault."""

from __future__ import annotations

import bz2
import gzip
import io
import lzma
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from decoy_engine._execution_error import name_text
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.capacity import estimate_job_capacity
from decoy_engine.profile import read_csv_source
from decoy_engine.profile._lazy_csv import CsvLazySource
from decoy_engine.profiling.scan_set import scan_sources

CANARY = "zqmark"
TABLE = "people"
NAMES = ("name", "n")
ROW = b"abcdefgh,1\n"
EMPTY = "source_file.empty"
NOT_UTF8 = "source_file.not_utf8"
DAMAGED = "source_file.damaged_compressed"
OPEN_QUOTE = "source_file.unterminated_quote"

# name -> (file name, bytes, reason). Comma, header row.
FAULTS: dict[str, tuple[str, bytes, str]] = {
    "empty": ("d.csv", b"", EMPTY),
    "blank-lines": ("d.csv", b"\n\n", EMPTY),
    "utf8-header": ("d.csv", b"n\xebme,n\nabc,1\n", NOT_UTF8),
    "utf8-body": ("d.csv", b"name,n\n" + CANARY.encode() + b"\xeb,1\n", NOT_UTF8),
    "open-quote": ("d.csv", b'name,n\n"' + CANARY.encode() + b",1\ndef,2\n", OPEN_QUOTE),
    "open-quote-last-field": ("d.csv", b'name,n\nabc,"' + CANARY.encode() + b"\n", OPEN_QUOTE),
    "open-quote-header": ("d.csv", b'name,"n\nabc,1\n', OPEN_QUOTE),
    "open-quote-no-line-end": ("d.csv", b'name,n\n"' + CANARY.encode(), OPEN_QUOTE),
    "nul": ("d.csv", b"name,n\n" + CANARY.encode() + b"\x00,1\n", "source_file.nul_byte"),
    "lone-cr": ("d.csv", b"name,n\rabc,1\r", "source_file.lone_cr"),
    "extra-field": (
        "d.csv",
        b"name,n\n" + CANARY.encode() + b",1,2\n",
        "source_file.column_count_mismatch",
    ),
}
_GOOD = b"name,n\n" + ROW * 2000
for _codec, _pack in (("gz", gzip.compress), ("bz2", bz2.compress), ("xz", lzma.compress)):
    FAULTS[f"{_codec}-garbage"] = (f"d.csv.{_codec}", CANARY.encode() * 4, DAMAGED)
    FAULTS[f"{_codec}-truncated"] = (
        f"d.csv.{_codec}",
        _pack(_GOOD)[: len(_pack(_GOOD)) // 2],
        DAMAGED,
    )
    FAULTS[f"{_codec}-utf8"] = (f"d.csv.{_codec}", _pack(b"name,n\nab\xeb,1\n"), NOT_UTF8)
FAULTS["zip-garbage"] = ("d.csv.zip", CANARY.encode() * 4, DAMAGED)


def _zipped(data: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("d.csv", data)
    return buffer.getvalue()


FAULTS["zip-truncated"] = ("d.csv.zip", _zipped(_GOOD)[:60], DAMAGED)
FAULTS["zip-utf8"] = ("d.csv.zip", _zipped(b"name,n\nab\xeb,1\n"), NOT_UTF8)


try:  # an optional backend of pandas
    import zstandard
except ImportError:
    zstandard = None  # type: ignore[assignment]
else:
    _zst = zstandard.ZstdCompressor().compress
    FAULTS["zst-garbage"] = ("d.csv.zst", CANARY.encode() * 4, DAMAGED)
    FAULTS["zst-utf8"] = ("d.csv.zst", _zst(b"name,n\nab\xeb,1\n"), NOT_UTF8)


def _descriptor(path: Path, **extra: Any) -> dict[str, Any]:
    descriptor = {"type": "file", "format": "csv", "path": str(path), "has_header": True, **extra}
    if not descriptor["has_header"]:
        descriptor["column_names"] = list(NAMES)
    return descriptor


def _lazy(descriptor: dict[str, Any]) -> CsvLazySource:
    return CsvLazySource.from_descriptor(descriptor, table=TABLE)


def _whole(descriptor: dict[str, Any], **options: Any) -> None:
    dialect = _lazy(descriptor).dialect
    read_csv_source(descriptor["path"], dialect, table=TABLE, **options)


def _chunks(descriptor: dict[str, Any]) -> None:
    dialect = _lazy(descriptor).dialect
    for _ in read_csv_source(descriptor["path"], dialect, table=TABLE, chunksize=500):
        pass


def _run(descriptor: dict[str, Any], **options: Any) -> None:
    """The run's own read, as a caller hands the engine a lazy source. Tokenizing and a native run
    read the table the same way."""
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {TABLE: descriptor},
            "tables": [
                {
                    "name": TABLE,
                    "columns": [
                        {"name": NAMES[0], "strategy": "redact"},
                        {"name": NAMES[1], "strategy": "passthrough"},
                    ],
                }
            ],
            "targets": {TABLE: {"type": "file", "format": "csv", "path": "o.csv"}},
        }
    ).model_dump()
    run_pipeline(config, {TABLE: _lazy(descriptor)}, engine_version="0.0.0", **options)


def _capacity(descriptor: dict[str, Any]) -> None:
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {TABLE: descriptor},
        "tables": [
            {"name": TABLE, "columns": [{"name": c, "strategy": "passthrough"} for c in NAMES]}
        ],
        "targets": {TABLE: {"type": "file", "format": "csv", "path": "o.csv"}},
    }
    estimate_job_capacity(config, Path(descriptor["path"]).parent)


ROUTES: dict[str, Callable[[dict[str, Any]], None]] = {
    "whole": _whole,
    "text": lambda d: _whole(d, dtype=str),
    "chunked": _chunks,
    "lazy-table": lambda d: _lazy(d).to_table() and None,
    "lazy-batches": lambda d: list(_lazy(d).iter_batches(500)) and None,
    "scan": lambda d: scan_sources({TABLE: d}) and None,
    "scan-full": lambda d: scan_sources({TABLE: d}, sample_rows=None) and None,
    "capacity": _capacity,
    "run": _run,
    "run-full": lambda d: _run(d, execution_mode="full_frame"),
    "run-chunks": lambda d: _run(d, auto_chunk_threshold_rows=1, chunk_size_rows=500),
}


def _refused(work: Callable[[], None], code: str, path: Path) -> PipelineValidationError:
    with pytest.raises(PipelineValidationError) as raised:
        work()
    error = raised.value
    assert (str(error.code), error.table) == (code, TABLE)
    link: BaseException | None = error
    while link is not None:
        text = f"{link} {link.args!r}"
        assert CANARY not in text and str(path.parent) not in text, text
        link = link.__cause__ or (None if link.__suppress_context__ else link.__context__)
    return error


@pytest.mark.parametrize("route", list(ROUTES))
@pytest.mark.parametrize("fault", list(FAULTS))
def test_each_route_gives_the_reason_and_the_table(tmp_path: Path, fault: str, route: str) -> None:
    name, data, code = FAULTS[fault]
    (tmp_path / name).write_bytes(data)
    descriptor = _descriptor(tmp_path / name)

    _refused(lambda: ROUTES[route](descriptor), code, tmp_path / name)


HEADERLESS = {
    "empty": (b"", EMPTY),
    "blank-lines": (b"\n\n", EMPTY),
    "utf8": (CANARY.encode() + b"\xeb,1\n", NOT_UTF8),
    "open-quote": (b'"' + CANARY.encode() + b",1\ndef,2\n", OPEN_QUOTE),
    "open-quote-last-field": (b'abc,1\ndef,"' + CANARY.encode() + b"\n", OPEN_QUOTE),
    "short-row": (b"abc,1\nabc\n", "source_file.column_count_mismatch"),
}


@pytest.mark.parametrize("route", ["whole", "chunked", "lazy-batches", "scan", "capacity"])
@pytest.mark.parametrize("fault", list(HEADERLESS))
def test_a_file_without_a_header_gives_the_same_reasons(tmp_path: Path, fault, route) -> None:
    data, code = HEADERLESS[fault]
    (tmp_path / "d.csv").write_bytes(data)
    descriptor = _descriptor(tmp_path / "d.csv", has_header=False)

    _refused(lambda: ROUTES[route](descriptor), code, tmp_path / "d.csv")


@pytest.mark.parametrize(
    "delimiter", [";", "\t", "|", "\u00a7"], ids=["semi", "tab", "pipe", "wide"]
)
@pytest.mark.parametrize("fault", ["utf8", "open-quote"])
def test_other_delimiters_give_the_same_reasons(tmp_path: Path, delimiter, fault) -> None:
    mark = delimiter.encode()
    data, code = {
        "utf8": (b"name" + mark + b"n\nab\xeb" + mark + b"1\n", NOT_UTF8),
        "open-quote": (b"name" + mark + b'n\n"abc' + mark + b"1\n", OPEN_QUOTE),
    }[fault]
    (tmp_path / "d.csv").write_bytes(data)
    descriptor = _descriptor(tmp_path / "d.csv", delimiter=delimiter)

    for route in ("whole", "chunked", "scan"):
        _refused(lambda route=route: ROUTES[route](descriptor), code, tmp_path / "d.csv")


LATE = {
    "utf8": (b"ab\xeb,1\n", NOT_UTF8),
    "open-quote": (b'"abc,1\n', OPEN_QUOTE),
    "nul": (b"ab\x00,1\n", "source_file.nul_byte"),
    "lone-cr": (b"ab\rc,1\n", "source_file.lone_cr"),
    "extra-field": (b"abc,1,2\n", "source_file.column_count_mismatch"),
}


@pytest.mark.parametrize("route", ["whole", "chunked", "lazy-batches", "scan-full", "run"])
@pytest.mark.parametrize("fault", list(LATE))
def test_a_fault_late_in_a_large_file(tmp_path: Path, fault, route) -> None:
    tail, code = LATE[fault]
    (tmp_path / "d.csv").write_bytes(b"name,n\n" + ROW * 300_000 + tail + ROW)
    descriptor = _descriptor(tmp_path / "d.csv")

    _refused(lambda: ROUTES[route](descriptor), code, tmp_path / "d.csv")


@pytest.mark.parametrize("at", range(-3, 4))
@pytest.mark.parametrize(
    "mark", [b'"x\ny"', "\u20ac".encode(), b'"a""b"'], ids=["quote", "utf8", "pair"]
)
def test_a_quote_or_a_wide_character_at_a_block_border_is_read(tmp_path: Path, at, mark) -> None:
    """A read hands the file over in blocks; where one ends changes nothing."""
    from decoy_engine.io.csv_bytes import _PIECE

    head = b"name,n\n"
    pad = b"p" * (_PIECE + at - len(head) - len(b",1\n"))
    (tmp_path / "d.csv").write_bytes(head + pad + b",1\n" + mark + b",2\n")
    descriptor = _descriptor(tmp_path / "d.csv")

    for route in ("whole", "chunked", "scan-full"):
        ROUTES[route](descriptor)
    (tmp_path / "d.csv").write_bytes(head + pad + b",1\n" + b'"' + mark[:0] + b"abc,2\n")
    _refused(lambda: _whole(descriptor), OPEN_QUOTE, tmp_path / "d.csv")


@pytest.mark.parametrize("has_header", [True, False])
def test_an_empty_last_cell_of_a_headed_file_stays_accepted(tmp_path: Path, has_header) -> None:
    (tmp_path / "d.csv").write_bytes(b"name,n\nabc,\ndef,2\n")

    for route in ("whole", "chunked", "lazy-batches", "scan", "capacity"):
        ROUTES[route](_descriptor(tmp_path / "d.csv"))


@pytest.mark.parametrize("route", ["scan", "capacity"])
def test_the_table_at_fault_is_named_among_several(tmp_path: Path, route: str) -> None:
    (tmp_path / "good.csv").write_bytes(b"name,n\nabc,1\n")
    (tmp_path / "bad.csv").write_bytes(b"")
    sources = {
        "other": _descriptor(tmp_path / "good.csv"),
        TABLE: _descriptor(tmp_path / "bad.csv"),
    }

    def work() -> None:
        if route == "scan":
            scan_sources(sources)
            return
        tables = [
            {"name": t, "columns": [{"name": c, "strategy": "passthrough"} for c in NAMES]}
            for t in sources
        ]
        config = {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": sources,
            "tables": tables,
            "targets": {t: {"type": "file", "format": "csv", "path": f"{t}.out"} for t in sources},
        }
        estimate_job_capacity(config, tmp_path)

    _refused(work, EMPTY, tmp_path / "bad.csv")


def test_an_open_quote_past_the_sample_still_proves_there_are_more_rows(tmp_path: Path) -> None:
    """The one row past a sample is read only to know it exists; a fault in it says it does."""
    from decoy_engine.profile._readers import has_row_beyond

    (tmp_path / "d.csv").write_bytes(b"name,n\n" + ROW * 3 + b'"abc,1\n')
    descriptor = _descriptor(tmp_path / "d.csv")
    dialect = _lazy(descriptor).dialect

    def first(rows: int) -> Any:
        return read_csv_source(descriptor["path"], dialect, table=TABLE, nrows=rows)

    assert has_row_beyond(first, 3) is True


def test_a_scan_names_the_table_of_a_refusal_that_did_not_carry_one(tmp_path: Path) -> None:
    """A refusal raised below the CSV reader's one constructor, among several sources."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pq.write_table(pa.table({"n": [1]}), tmp_path / "a.parquet")
    pq.write_table(pa.table({"n": [1]}), tmp_path / "b.parquet")
    source = {"type": "file", "format": "parquet"}
    sources = {
        "other": {**source, "path": str(tmp_path / "a.parquet")},
        TABLE: {**source, "path": str(tmp_path / "b.parquet"), "read_as_text": ["nope"]},
    }

    with pytest.raises(PipelineValidationError) as raised:
        scan_sources(sources)

    assert raised.value.table == TABLE


# A source named with a URL that carries a made-up password: the name policy refuses it.
PASSWORD = "madeUpPw9q"
URL_NAME = f"postgres://db.invalid:5432/people?password={PASSWORD}"


@pytest.mark.parametrize("route", ["whole", "chunked", "scan"])
@pytest.mark.parametrize("fault", ["empty", "utf8-body", "gz-garbage", "open-quote"])
def test_a_source_named_like_a_secret_shows_only_the_safe_name(
    tmp_path: Path, fault: str, route: str
) -> None:
    name, data, code = FAULTS[fault]
    (tmp_path / name).write_bytes(data)
    descriptor = _descriptor(tmp_path / name)
    dialect = _lazy(descriptor).dialect

    def work() -> None:
        if route == "scan":
            scan_sources({URL_NAME: descriptor})
            return
        options = {} if route == "whole" else {"chunksize": 500}
        result = read_csv_source(descriptor["path"], dialect, table=URL_NAME, **options)
        list(result) if route == "chunked" else None

    with pytest.raises(PipelineValidationError) as raised:
        work()

    error = raised.value
    assert (str(error.code), error.table) == (code, name_text(URL_NAME))
    assert PASSWORD not in f"{error} {error.args!r} {error.table}"
