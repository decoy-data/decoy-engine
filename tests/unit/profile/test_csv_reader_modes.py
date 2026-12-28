"""The modes of `read_csv_source` (`CsvModes`) and `columns=n`, against the pandas options they name."""

from __future__ import annotations

import gzip
import io
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import CsvDialect, read_csv_source
from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess.adapters import pandas as pandas_adapter
from decoy_engine.profile import read_csv_bytes

BODIES = {
    "plain": "00501,2024-01-02,1.5,NA\n,2024-02-03,2,x\n00502,,NA,\n",
    "past the range": "7,9999-12-31,1,a\n8,2024-01-02,2,b\n",
    "unknown zone": "7,2024-01-02 10:00 ZZT,1,a\n8,2024-01-03 10:00 ZZT,2,b\n",
    "mixed formats": "7,02/01/2024,1,a\n8,2024-01-02,2,b\n",
    "two zones": "7,2024-01-02T10:00+01:00,1,a\n8,2024-01-02T10:00+02:00,2,b\n",
    "no date": "7,,1,a\n8,,2,b\n",
    "no record": "",
}
NAMES = ["code", "day", "n", "word"]
HEADED = CsvDialect()
BARE = CsvDialect(has_header=False, column_names=tuple(NAMES))


def _file(tmp_path: Path, body: str, dialect: CsvDialect) -> Path:
    path = tmp_path / "a.csv"
    path.write_text((",".join(NAMES) + "\n" if dialect.has_header else "") + body, encoding="utf-8")
    return path


def _from_bytes(path: Path, dialect: CsvDialect, **options: Any) -> pd.DataFrame:
    return read_csv_bytes(path.read_bytes(), table="t", **{"dtype": None, **options})


def _from_file(path: Path, dialect: CsvDialect, **options: Any) -> pd.DataFrame:
    return read_csv_source(path, dialect, table="t", **options)


Read = Callable[..., pd.DataFrame]
FROM_FILE = pytest.param(_from_file, HEADED, id="file")
FROM_BYTES = pytest.param(_from_bytes, HEADED, id="bytes")
HEADERLESS = pytest.param(_from_file, BARE, id="headerless")


def _as_pandas(body: str) -> pd.DataFrame:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        text = io.StringIO(",".join(NAMES) + "\n" + body)
        return pd.read_csv(text, dtype={"code": str}, parse_dates=["day"])


@pytest.mark.parametrize(("read", "dialect"), [FROM_FILE, FROM_BYTES])
@pytest.mark.parametrize("body", BODIES.values(), ids=BODIES)
def test_text_and_date_columns_are_the_pandas_options(
    tmp_path: Path, read: Read, dialect: CsvDialect, body: str
) -> None:
    path = _file(tmp_path, body, dialect)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a warning of the date parser can quote a cell
        got = read(path, dialect, text_columns=["code"], date_columns=["day"])
    pd.testing.assert_frame_equal(got, _as_pandas(body))


def test_a_headerless_file_takes_them_by_name(tmp_path: Path) -> None:
    path = _file(tmp_path, BODIES["plain"], BARE)
    got = _from_file(path, BARE, text_columns=["code"], date_columns=["day"])
    pd.testing.assert_frame_equal(got, _as_pandas(BODIES["plain"]))


@pytest.mark.parametrize(("read", "dialect"), [FROM_FILE, FROM_BYTES, HEADERLESS])
def test_a_long_exponent_beside_text_and_date_columns(
    tmp_path: Path, read: Read, dialect: CsvDialect
) -> None:
    path = _file(tmp_path, "00501,2024-01-02,1e2147483648,a\n00502,2024-01-03,2,b\n", dialect)
    got = read(path, dialect, text_columns=["code"], date_columns=["day"])
    assert got["code"].tolist() == ["00501", "00502"]
    assert got["n"].tolist() == ["1e2147483648", "2"]
    assert got["day"].tolist() == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]


@pytest.mark.parametrize(("read", "dialect"), [FROM_FILE, FROM_BYTES, HEADERLESS])
@pytest.mark.parametrize("mode", ["text_columns", "date_columns"])
def test_a_name_the_file_lacks_is_refused_without_the_name(
    tmp_path: Path, read: Read, dialect: CsvDialect, mode: str
) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    with pytest.raises(ValueError, match="one the file does not have") as refused:
        read(path, dialect, **{mode: ["day", "CANARY"]})
    assert "CANARY" not in str(refused.value)


@pytest.mark.parametrize("mode", ["text_columns", "date_columns"])
@pytest.mark.parametrize("options", [{"dtype": str}, {"chunksize": 1}], ids=["text", "chunks"])
def test_typed_columns_need_a_whole_typed_read(
    tmp_path: Path, mode: str, options: dict[str, Any]
) -> None:
    path = _file(tmp_path, BODIES["plain"], HEADED)
    with pytest.raises(ValueError, match="need dtype=None and a whole read"):
        read_csv_source(path, HEADED, table="t", **{mode: ["day"]}, **options)


@pytest.mark.parametrize("dialect", [HEADED, BARE], ids=["headed", "headerless"])
def test_exact_text_keeps_the_words_for_missing(tmp_path: Path, dialect: CsvDialect) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    options: dict[str, Any] = {"table": "t", "dtype": str, "exact_text": True}
    whole = read_csv_source(path, dialect, **options)
    assert whole["word"].tolist() == ["NA", "x", ""]
    chunks = list(read_csv_source(path, dialect, chunksize=2, **options))
    pd.testing.assert_frame_equal(pd.concat(chunks), whole)


@pytest.mark.parametrize("dialect", [HEADED, BARE], ids=["headed", "headerless"])
def test_a_number_takes_the_first_columns(tmp_path: Path, dialect: CsvDialect) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    assert list(read_csv_source(path, dialect, table="t", columns=2).columns) == NAMES[:2]
    chunks = list(read_csv_source(path, dialect, table="t", dtype=str, columns=1, chunksize=2))
    assert [list(c.columns) for c in chunks] == [["code"], ["code"]]
    assert sum(map(len, chunks)) == 3
    for none in (0, -1):
        with pytest.raises(ValueError, match="names no column"):
            read_csv_source(path, dialect, table="t", columns=none)


@pytest.mark.parametrize(
    "options", [{"columns": 1}, {"date_columns": ["day"]}, {"exact_text": True}], ids=str
)
def test_a_wide_record_is_refused_in_each_mode(tmp_path: Path, options: dict[str, Any]) -> None:
    path = _file(tmp_path, BODIES["plain"] + "9,2024-01-02,3,c,CANARY\n", HEADED)
    with pytest.raises(PipelineValidationError) as refused:
        read_csv_source(path, HEADED, table="t", **options)
    assert refused.value.code == "source_file.column_count_mismatch"
    assert "CANARY" not in str(refused.value)


def test_the_compression_comes_from_the_name_given(tmp_path: Path) -> None:
    blob = tmp_path / "blob"
    blob.write_bytes(gzip.compress(b"v\nNA\n"))
    link = tmp_path / "events.csv.gz"
    link.symlink_to(blob)
    got = read_csv_source(link, HEADED, table="t", dtype=str, exact_text=True)
    assert got["v"].tolist() == ["NA"]


@pytest.mark.parametrize("dtype", [None, str], ids=["typed", "text"])
def test_a_read_without_modes_asks_pandas_what_it_asked_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dtype: type[str] | None
) -> None:
    asked: list[dict[str, Any]] = []
    plain = pandas_adapter.read_csv

    def spy(handle: Any, **options: Any) -> Any:
        asked.append({k: v for k, v in options.items() if k != "decoder_passthrough"})
        return plain(handle, **options)

    monkeypatch.setattr(pandas_adapter, "read_csv", spy)
    path = _file(tmp_path, BODIES["plain"], HEADED)
    got = read_csv_source(path, HEADED, table="t", dtype=dtype)
    assert asked == [{"sep": ",", "dtype": dtype, "compression": None}]
    pd.testing.assert_frame_equal(got, pd.read_csv(path, dtype=dtype))
