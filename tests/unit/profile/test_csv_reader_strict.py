"""CLI-DIALECT Part E: strict-policy parser errors and the `nrows=0` read.

Under a strict (rooted) policy the file-access adapter turns every library failure into
`FileAccessReadError`. The headerless refusal has to survive that, so the adapter lets the
errors the reader can name through for it to replace (and only those).
"""

from __future__ import annotations

import io
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import fileaccess
from decoy_engine._execution_error import ExecutionError
from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess import (
    FileAccessDenied,
    FileAccessReadError,
    FileRole,
    Root,
    RootedFileAccess,
)
from decoy_engine.fileaccess._openat2 import openat2_usable
from decoy_engine.fileaccess.adapters import pandas as pandas_adapter
from decoy_engine.profile import read_csv_bytes
from decoy_engine.profile._csv_reader import CsvDialect, read_csv_source
from decoy_engine.validation_result import CODES

HEADERLESS = CsvDialect(False, ("a", "b", "c"), ",")
UNTERMINATED = b'zz_marker_a,zz_marker_b,"3\n'


def _rooted(root: Path) -> tuple[RootedFileAccess, int]:
    if not openat2_usable():
        pytest.skip("rooted file access needs Linux openat2")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    roots = [Root("main", fd, frozenset({FileRole.SOURCE}), frozenset({"read", "stat"}))]
    return RootedFileAccess(roots), fd


def _consume(result: Any) -> None:
    if not isinstance(result, pd.DataFrame):
        list(result)


@pytest.fixture
def strict(tmp_path: Path) -> Iterator[tuple[Path, RootedFileAccess]]:
    root = tmp_path / "root"
    root.mkdir()
    policy, fd = _rooted(root)
    try:
        yield root, policy
    finally:
        os.close(fd)


def _assert_value_free_refusal(
    err: BaseException, code: str = CODES.SOURCE_FILE_UNTERMINATED_QUOTE
) -> None:
    assert isinstance(err, PipelineValidationError)
    assert err.code == code
    assert str(err).startswith(f"{err.code}: source events ")
    for leak in ("zz_marker_a", "zz_marker_b", "events_secret.csv", "EOF inside", "tokenizing"):
        assert leak not in str(err) and leak not in repr(err)
    assert err.__cause__ is None and err.__context__ is None


@pytest.mark.parametrize("chunksize", [None, 2], ids=["whole", "chunked"])
def test_strict_policy_headerless_parser_disagreement_is_the_coded_refusal(
    strict: tuple[Path, RootedFileAccess], chunksize: int | None
) -> None:
    root, policy = strict
    (root / "events_secret.csv").write_bytes(UNTERMINATED)
    with pytest.raises(PipelineValidationError) as info:
        _consume(
            read_csv_source(
                "events_secret.csv",
                HEADERLESS,
                table="events",
                chunksize=chunksize,
                file_access=policy,
                field_key="k",
            )
        )
    _assert_value_free_refusal(info.value)


@pytest.mark.parametrize("chunksize", [None, 2], ids=["whole", "chunked"])
def test_strict_policy_never_carries_the_parser_text(
    strict: tuple[Path, RootedFileAccess], monkeypatch: pytest.MonkeyPatch, chunksize: int | None
) -> None:
    root, policy = strict
    (root / "events_secret.csv").write_bytes(b"1,2,3\n")

    def failing(*_a: Any, **_k: Any) -> pd.DataFrame:
        raise pd.errors.ParserError("zz_marker_a EOF inside string zz_marker_b")

    monkeypatch.setattr(pandas_adapter.pd, "read_csv", failing)
    with pytest.raises(PipelineValidationError) as info:
        _consume(
            read_csv_source(
                "events_secret.csv",
                HEADERLESS,
                table="events",
                chunksize=chunksize,
                file_access=policy,
                field_key="k",
            )
        )
    # No open quote in the file, so the read cannot say more than that it did not fit.
    _assert_value_free_refusal(info.value, CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH)


@pytest.mark.parametrize("chunksize", [None, 2], ids=["whole", "chunked"])
def test_strict_policy_other_library_failures_stay_read_errors(
    strict: tuple[Path, RootedFileAccess], monkeypatch: pytest.MonkeyPatch, chunksize: int | None
) -> None:
    root, policy = strict
    (root / "events_secret.csv").write_bytes(b"1,2,3\n")

    def failing(*_a: Any, **_k: Any) -> pd.DataFrame:
        raise ValueError("zz_marker_a raw library text")

    monkeypatch.setattr(pandas_adapter.pd, "read_csv", failing)
    with pytest.raises(FileAccessReadError) as info:
        _consume(
            read_csv_source(
                "events_secret.csv",
                HEADERLESS,
                table="events",
                chunksize=chunksize,
                file_access=policy,
                field_key="k",
            )
        )
    assert "zz_marker_a" not in str(info.value) and "zz_marker_a" not in repr(info.value)


@pytest.mark.parametrize("chunksize", [None, 2], ids=["whole", "chunked"])
def test_strict_policy_header_path_open_quote_is_the_coded_refusal(
    strict: tuple[Path, RootedFileAccess], chunksize: int | None
) -> None:
    root, policy = strict
    (root / "h.csv").write_bytes(b'a,b\n1,"zz_marker_a\n')
    with pytest.raises(PipelineValidationError) as info:
        _consume(
            read_csv_source(
                "h.csv",
                CsvDialect(),
                table="events",
                chunksize=chunksize,
                file_access=policy,
                field_key="k",
            )
        )
    _assert_value_free_refusal(info.value)


def test_the_plain_adapter_read_still_maps_a_parser_error(
    strict: tuple[Path, RootedFileAccess],
) -> None:
    """Other callers of `read_csv` get no pass-through: their parser text stays unreachable."""
    root, policy = strict
    (root / "bad.csv").write_bytes(UNTERMINATED)
    from decoy_engine.fileaccess import FileRequest

    request = FileRequest(FileRole.SOURCE, "read", "bad.csv", "k")
    with policy.open_read(request) as handle, pytest.raises(FileAccessReadError):
        pandas_adapter.read_csv(handle, header=None)


# nrows=0


def _oracle_zero(path: Path, dtype: type[str] | None) -> pd.DataFrame:
    """Plain pandas for a zero-row headerless read, with the declared names."""
    # Plain pandas on a clean stream: the empty frame does not depend on the file's content.
    frame = pd.read_csv(
        io.StringIO("1,2,3\n"), header=None, names=["a", "b", "c"], nrows=0, dtype=dtype
    )
    assert frame.shape == (0, 3)
    return frame


MALFORMED_FIRST = {
    "valid_first": b"1,2,3\n4,5,6\n",
    "short_first": b"1,2\n4,5,6\n",
    "long_first": b"1,2,3,4\n",
    "empty_file": b"",
    "bad_quote": b'zz,"unterminated\n',
    "nul_byte": b"1,2,\x003\n",
    "lone_cr": b"1,2,3\r4,5,6\r",
}


@pytest.mark.parametrize("dtype", [None, str], ids=["infer", "str"])
@pytest.mark.parametrize("raw", list(MALFORMED_FIRST.values()), ids=list(MALFORMED_FIRST))
def test_nrows_zero_returns_the_empty_frame_with_declared_columns(
    tmp_path: Path, raw: bytes, dtype: type[str] | None
) -> None:
    path = tmp_path / "z.csv"
    path.write_bytes(raw)
    got = read_csv_source(path, HEADERLESS, table="t", dtype=dtype, nrows=0)
    pd.testing.assert_frame_equal(got, _oracle_zero(path, dtype))
    assert list(got.columns) == ["a", "b", "c"]
    assert got.empty


@pytest.mark.parametrize("policy_kind", ["ambient", "strict"])
@pytest.mark.parametrize("chunked", [False, True], ids=["whole", "chunked"])
@pytest.mark.parametrize("raw", list(MALFORMED_FIRST.values()), ids=list(MALFORMED_FIRST))
def test_nrows_zero_succeeds_on_malformed_content_in_all_four_modes(
    tmp_path: Path,
    strict: tuple[Path, RootedFileAccess],
    raw: bytes,
    chunked: bool,
    policy_kind: str,
) -> None:
    root, policy = strict
    (root / "z.csv").write_bytes(raw)
    path = "z.csv" if policy_kind == "strict" else str(root / "z.csv")
    kwargs: dict[str, Any] = {"table": "t", "nrows": 0}
    if policy_kind == "strict":
        kwargs.update(file_access=policy, field_key="k")
    if chunked:
        kwargs["chunksize"] = 2
    got = read_csv_source(path, HEADERLESS, **kwargs)
    if chunked:
        assert list(got) == []  # exactly zero chunks, as pandas yields for nrows=0
    else:
        assert got.shape == (0, 3) and list(got.columns) == ["a", "b", "c"]


def test_nrows_zero_never_reaches_the_tokenizer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutation anchor: a zero-row read that falls through to pandas fails here."""
    path = tmp_path / "z.csv"
    path.write_bytes(b"1,2\n")

    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the tokenizer ran for nrows=0")

    for name in (
        "read_csv",
        "read_csv_chunks",
        "read_csv_parser_errors",
        "read_csv_chunks_parser_errors",
    ):
        monkeypatch.setattr(pandas_adapter, name, boom)
    assert read_csv_source(path, HEADERLESS, table="t", nrows=0).shape == (0, 3)
    assert list(read_csv_source(path, HEADERLESS, table="t", nrows=0, chunksize=2)) == []
    path.write_bytes(b"1,2,3\n")
    with pytest.raises(AssertionError):  # the guard itself is live for a real read
        read_csv_source(path, HEADERLESS, table="t", nrows=1)


@pytest.mark.parametrize("chunked", [False, True], ids=["whole", "chunked"])
def test_nrows_zero_still_fails_at_the_call_for_a_missing_file(
    tmp_path: Path, chunked: bool
) -> None:
    with pytest.raises(FileNotFoundError):
        read_csv_source(
            tmp_path / "absent.csv",
            HEADERLESS,
            table="t",
            nrows=0,
            chunksize=2 if chunked else None,
        )


def test_nrows_zero_is_still_policy_checked(strict: tuple[Path, RootedFileAccess]) -> None:
    root, policy = strict
    with pytest.raises(FileAccessDenied):
        read_csv_source(
            "../escape.csv", HEADERLESS, table="t", nrows=0, file_access=policy, field_key="k"
        )


def test_nrows_one_still_scans_the_first_record(tmp_path: Path) -> None:
    path = tmp_path / "z.csv"
    path.write_bytes(b"1,2\n")
    with pytest.raises(PipelineValidationError):
        read_csv_source(path, HEADERLESS, table="t", nrows=1)


def test_strict_policy_an_open_quote_far_down_is_refused_at_the_call(
    strict: tuple[Path, RootedFileAccess],
) -> None:
    """The width scan reads the whole file, so no chunk is handed out before the refusal."""
    root, policy = strict
    (root / "events_secret.csv").write_bytes(b'1,2,3\n4,5,6\nzz_marker_a,zz_marker_b,"9\n')
    with pytest.raises(PipelineValidationError) as info:
        read_csv_source(
            "events_secret.csv",
            HEADERLESS,
            table="events",
            chunksize=1,
            file_access=policy,
            field_key="k",
        )
    _assert_value_free_refusal(info.value)


FAULTS = {
    "open-quote": b'a,b\n1,"zz_marker_a\n',
    "open-quote-header": b'a,"zz_marker_a\n1,2\n',
    "not-utf8": b"a,b\nzz_marker_a\xeb,2\n",
    "not-utf8-header": b"zz_marker_a\xeb,b\n1,2\n",
    "empty": b"",
    "extra-field": b"a,b\nzz_marker_a,2,zz_marker_b\n",
    "nul": b"a,b\nzz_marker_a\x00,2\n",
    "lone-cr": b"a,b\rzz_marker_a,2\r",
}


def _bytes_read(policy: RootedFileAccess, data: bytes, root: Path) -> None:
    read_csv_bytes(data, table="events", field_key="k")


def _text_read(policy: RootedFileAccess, data: bytes, root: Path) -> None:
    (root / "f.csv").write_bytes(data)
    read_csv_source(
        "f.csv", CsvDialect(), table="events", dtype=str, file_access=policy, field_key="k"
    )


@pytest.mark.parametrize("read", [_bytes_read, _text_read], ids=["bytes", "dtype-str"])
@pytest.mark.parametrize("fault", list(FAULTS))
def test_a_strict_read_of_text_lets_no_library_error_out(
    strict: tuple[Path, RootedFileAccess], fault: str, read: Any
) -> None:
    root, policy = strict

    with fileaccess.scope(policy), pytest.raises(Exception) as info:
        read(policy, FAULTS[fault], root)

    assert isinstance(info.value, FileAccessReadError | PipelineValidationError | ExecutionError)
    link: BaseException | None = info.value
    while link is not None:
        assert not isinstance(link, UnicodeError | pd.errors.ParserError | pd.errors.EmptyDataError)
        assert "zz_marker" not in f"{link!s} {link.args!r}"
        link = link.__cause__ or link.__context__


@pytest.mark.parametrize("read", [_bytes_read, _text_read], ids=["bytes", "dtype-str"])
def test_a_strict_read_of_text_hides_an_error_nothing_can_name(
    strict: tuple[Path, RootedFileAccess], monkeypatch: pytest.MonkeyPatch, read: Any
) -> None:
    root, policy = strict

    def quoting(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("could not convert zz_marker_a")

    monkeypatch.setattr(pd, "read_csv", quoting)

    with fileaccess.scope(policy), pytest.raises(FileAccessReadError) as info:
        read(policy, b"a,b\n1,2\n", root)

    assert "zz_marker" not in f"{info.value!s} {info.value.args!r}"
    assert info.value.__cause__ is None and info.value.__context__ is None
