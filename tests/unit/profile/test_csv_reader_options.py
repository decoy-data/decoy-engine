"""`exact_text`, `column_types` and `columns=n` of `read_csv_source`, against the pandas options."""

from __future__ import annotations

import gzip
import io
import warnings
from collections.abc import Callable
from datetime import date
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
TYPES = {"code": str, "day": date}
NAMES = ["code", "day", "n", "word"]
HEADED = CsvDialect()
BARE = CsvDialect(has_header=False, column_names=tuple(NAMES))


def _file(tmp_path: Path, body: str, dialect: CsvDialect) -> Path:
    path = tmp_path / "a.csv"
    path.write_text((",".join(NAMES) + "\n" if dialect.has_header else "") + body, encoding="utf-8")
    return path


def _from_bytes(path: Path, dialect: CsvDialect, **options: Any) -> pd.DataFrame:
    return read_csv_bytes(path.read_bytes(), table="t", **options)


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
def test_column_types_are_the_pandas_options(
    tmp_path: Path, read: Read, dialect: CsvDialect, body: str
) -> None:
    path = _file(tmp_path, body, dialect)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a warning of the date parser can quote a cell
        got = read(path, dialect, column_types=TYPES)
    pd.testing.assert_frame_equal(got, _as_pandas(body))


def test_a_headerless_file_takes_them_by_name(tmp_path: Path) -> None:
    path = _file(tmp_path, BODIES["plain"], BARE)
    got = _from_file(path, BARE, column_types=TYPES)
    pd.testing.assert_frame_equal(got, _as_pandas(BODIES["plain"]))


@pytest.mark.parametrize(("read", "dialect"), [FROM_FILE, FROM_BYTES, HEADERLESS])
def test_a_long_exponent_beside_text_and_date_columns(
    tmp_path: Path, read: Read, dialect: CsvDialect
) -> None:
    path = _file(tmp_path, "00501,2024-01-02,1e2147483648,a\n00502,2024-01-03,2,b\n", dialect)
    got = read(path, dialect, column_types=TYPES)
    assert got["code"].tolist() == ["00501", "00502"]
    assert got["n"].tolist() == ["1e2147483648", "2"]
    assert got["day"].tolist() == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]


@pytest.mark.parametrize(("read", "dialect"), [FROM_FILE, FROM_BYTES, HEADERLESS])
@pytest.mark.parametrize("kind", [str, date])
def test_a_name_the_file_lacks_is_refused_without_the_name(
    tmp_path: Path, read: Read, dialect: CsvDialect, kind: type
) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    with pytest.raises(ValueError, match="a column the file does not have") as refused:
        read(path, dialect, column_types={"day": date, "CANARY": kind})
    assert "CANARY" not in str(refused.value)


@pytest.mark.parametrize(
    "options",
    [{"dtype": str}, {"chunksize": 1}, {"column_types": {"n": int}}],
    ids=["text", "chunks", "another type"],
)
def test_column_types_need_a_whole_typed_read(tmp_path: Path, options: dict[str, Any]) -> None:
    path = _file(tmp_path, BODIES["plain"], HEADED)
    with pytest.raises(ValueError, match="needs dtype=None, a whole read"):
        read_csv_source(path, HEADED, table="t", **{"column_types": TYPES, **options})


@pytest.mark.parametrize("dialect", [HEADED, BARE], ids=["headed", "headerless"])
def test_exact_text_keeps_the_words_for_missing(tmp_path: Path, dialect: CsvDialect) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    options: dict[str, Any] = {"table": "t", "exact_text": True}
    whole = read_csv_source(path, dialect, **options)
    assert whole["word"].tolist() == ["NA", "x", ""]
    assert whole["code"].tolist() == ["00501", "", "00502"]
    chunks = list(read_csv_source(path, dialect, chunksize=2, **options))
    pd.testing.assert_frame_equal(pd.concat(chunks), whole)


@pytest.mark.parametrize("dialect", [HEADED, BARE], ids=["headed", "headerless"])
@pytest.mark.parametrize(("n", "width"), [(1, 1), (2, 2), (4, 4), (9, 4)])
def test_a_number_takes_the_first_columns(
    tmp_path: Path, dialect: CsvDialect, n: int, width: int
) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    assert list(read_csv_source(path, dialect, table="t", columns=n).columns) == NAMES[:width]
    chunks = list(read_csv_source(path, dialect, table="t", dtype=str, columns=n, chunksize=2))
    assert [list(c.columns) for c in chunks] == [NAMES[:width]] * 2
    assert sum(map(len, chunks)) == 3


@pytest.mark.parametrize("dialect", [HEADED, BARE], ids=["headed", "headerless"])
@pytest.mark.parametrize("none", [0, -1, True, False], ids=str)
def test_a_number_below_one_and_a_bool_are_refused(
    tmp_path: Path, dialect: CsvDialect, none: int
) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    with pytest.raises(ValueError, match="names no column"):
        read_csv_source(path, dialect, table="t", columns=none)


@pytest.mark.parametrize("dialect", [HEADED, BARE], ids=["headed", "headerless"])
@pytest.mark.parametrize("nrows", [None, 0], ids=["all", "no rows"])
@pytest.mark.parametrize("columns", [["code"], 1], ids=["by name", "by number"])
def test_the_names_are_checked_against_the_whole_header(
    tmp_path: Path, dialect: CsvDialect, nrows: int | None, columns: Any
) -> None:
    path = _file(tmp_path, BODIES["plain"], dialect)
    options: dict[str, Any] = {"table": "t", "columns": columns, "nrows": nrows}
    got = read_csv_source(path, dialect, column_types=TYPES, **options)
    assert list(got.columns) == ["code"]
    assert got["code"].dropna().tolist() == ([] if nrows == 0 else ["00501", "00502"])
    with pytest.raises(ValueError, match="a column the file does not have"):
        read_csv_source(path, dialect, column_types={"absent": date}, **options)


@pytest.mark.parametrize("read", [_from_file, _from_bytes], ids=["file", "bytes"])
def test_a_repeated_name(tmp_path: Path, read: Read) -> None:
    path = tmp_path / "twice.csv"
    path.write_text("day,day\n2024-01-01,7\n")
    with pytest.raises(ValueError, match="a date column the file has twice"):
        read(path, HEADED, column_types={"day": date})
    # As with the `dtype` of pandas, both columns of the name are text.
    assert read(path, HEADED, column_types={"day": str}).iloc[0].tolist() == ["2024-01-01", "7"]
    path.write_text("day,day.1\n2024-01-01,7\n")  # two names, none repeated
    got = read(path, HEADED, column_types={"day": date})
    assert got.iloc[0].tolist() == [pd.Timestamp("2024-01-01"), 7]


OPTIONS: dict[str, dict[str, Any]] = {
    "typed": {"dtype": None},
    "text": {"dtype": str},
    "exact text": {"exact_text": True},
    "exact text, given twice": {"exact_text": True, "dtype": str},
    "not exact": {"exact_text": False},
    "text column": {"column_types": {"code": str}},
    "date column": {"column_types": {"day": date}},
    "both": {"column_types": TYPES, "dtype": None, "exact_text": False},
    "no column": {"column_types": {}},
    "an unknown column": {"column_types": {"absent": str}},
    "types for text": {"column_types": TYPES, "dtype": str},
    "types for exact text": {"column_types": TYPES, "exact_text": True},
    "another type": {"column_types": {"n": int}},
    "another dtype": {"dtype": int},
}


@pytest.mark.parametrize("options", OPTIONS.values(), ids=OPTIONS)
def test_a_file_and_its_bytes_give_the_same_answer(tmp_path: Path, options: dict[str, Any]) -> None:
    path = _file(tmp_path, BODIES["plain"], HEADED)

    def answer(read: Read) -> object:
        try:
            frame = read(path, HEADED, **options)
        except (TypeError, ValueError) as exc:
            return type(exc), str(exc)
        return frame.dtypes.to_dict(), frame.astype(object).where(frame.notna(), None).to_dict()

    assert answer(_from_bytes) == answer(_from_file)


def test_bytes_without_an_option_are_exact_text(tmp_path: Path) -> None:
    path = _file(tmp_path, BODIES["plain"], HEADED)
    exact = _from_file(path, HEADED, exact_text=True)
    pd.testing.assert_frame_equal(_from_bytes(path, HEADED), exact)
    assert exact["code"].tolist() == ["00501", "", "00502"]
    with pytest.raises(TypeError, match="takes only"):
        _from_bytes(path, HEADED, columns=1)


@pytest.mark.parametrize(
    "options", [{"columns": 1}, {"column_types": TYPES}, {"exact_text": True}], ids=str
)
def test_a_wide_record_is_refused_with_each_option(tmp_path: Path, options: dict[str, Any]) -> None:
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
    got = read_csv_source(link, HEADED, table="t", exact_text=True)
    assert got["v"].tolist() == ["NA"]


@pytest.mark.parametrize("dtype", [None, str], ids=["typed", "text"])
def test_a_read_without_them_asks_pandas_what_it_asked_before(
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
