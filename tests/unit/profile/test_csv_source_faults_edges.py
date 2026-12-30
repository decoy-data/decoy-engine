"""The edges of the typed CSV source reasons: keyword calls, a blank first range, the faults of an
archive, and what may cross a strict adapter."""

from __future__ import annotations

import gzip
import io
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import fileaccess
from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.fileaccess.adapters import pandas as pandas_adapter
from decoy_engine.profile import read_csv_source
from decoy_engine.profile._csv_reader import CsvDialect
from tests.unit.profile import test_csv_reader_strict as strict_tests
from tests.unit.profile.test_cloud_to_frame_bounded import _serve, _source

strict = strict_tests.strict  # the rooted-policy fixture
HEADERLESS = CsvDialect(False, ("name", "n"), ",")
EMPTY = "source_file.empty"
DAMAGED = "source_file.damaged_compressed"
SECRET = "zz_member_secret"


@pytest.mark.parametrize("provider", ["s3", "gcs"])
def test_a_cloud_sample_takes_its_row_count_by_name(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    pytest.importorskip("botocore")
    _serve(monkeypatch, provider, b"id,v\n1,a\n2,b\n")

    frame = _source(provider, "csv").sample_frame(sample_rows=10)

    assert list(frame["id"]) == [1, 2]


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("read", ["sample", "schema", "to_frame"])
def test_blank_lines_that_fill_the_first_range_are_read_past(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str
) -> None:
    pytest.importorskip("botocore")
    from decoy_engine.profile import _cloud_readers as cr

    monkeypatch.setattr(cr, "_CSV_SAMPLE_WINDOW_BYTES", 16)
    _serve(monkeypatch, provider, b"\n" * 40 + b"id,v\n1,a\n2,b\n")
    source: Any = _source(provider, "csv")

    if read == "schema":
        assert source.schema().names == ["id", "v"]
    else:
        frame = source.sample_frame(2) if read == "sample" else source.to_frame()
        assert list(frame["id"]) == [1, 2]


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("read", ["sample", "schema", "to_frame"])
def test_a_blank_object_is_still_empty(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str
) -> None:
    pytest.importorskip("botocore")
    from decoy_engine.profile import _cloud_readers as cr

    monkeypatch.setattr(cr, "_CSV_SAMPLE_WINDOW_BYTES", 16)
    _serve(monkeypatch, provider, b"\n" * 40)
    source: Any = _source(provider, "csv")

    with pytest.raises(PipelineValidationError) as raised:
        if read == "schema":
            source.schema()
        elif read == "sample":
            source.sample_frame(2)
        else:
            source.to_frame()

    assert raised.value.code == EMPTY


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


ARCHIVES = {
    # A member name flagged as UTF-8 that is not.
    "bad-member-name": _zip({f"{SECRET}-\u00e9.csv": b"name,n\nabc,1\n"}).replace(
        "\u00e9".encode(), b"\xff\xfe"
    ),
    "two-members": _zip({f"{SECRET}-a.csv": b"abc,1\n", f"{SECRET}-b.csv": b"abc,1\n"}),
}


@pytest.mark.parametrize("dialect", [CsvDialect(), HEADERLESS], ids=["header", "headerless"])
@pytest.mark.parametrize("kind", list(ARCHIVES))
def test_an_archive_that_cannot_be_opened_is_the_archive_fault(
    tmp_path: Path, kind: str, dialect: CsvDialect
) -> None:
    path = tmp_path / "d.csv.zip"
    path.write_bytes(ARCHIVES[kind])

    with pytest.raises(PipelineValidationError) as raised:
        read_csv_source(path, dialect, table="t")

    assert raised.value.code == DAMAGED
    assert SECRET not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__context__ is None


@pytest.mark.parametrize("dialect", [CsvDialect(), HEADERLESS], ids=["header", "headerless"])
@pytest.mark.parametrize("kind", list(ARCHIVES))
def test_a_strict_read_of_such_an_archive_names_no_member(
    strict: Any,
    kind: str,
    dialect: CsvDialect,
) -> None:
    root, policy = strict
    (root / "d.csv.zip").write_bytes(ARCHIVES[kind])

    with pytest.raises(PipelineValidationError) as raised:
        read_csv_source("d.csv.zip", dialect, table="t", file_access=policy, field_key="k")

    assert raised.value.code == DAMAGED
    assert SECRET not in f"{raised.value} {raised.value.__context__} {raised.value.__cause__}"


def test_an_os_error_that_no_decompressor_raised_is_not_an_archive_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "d.csv.gz"
    path.write_bytes(gzip.compress(b"name,n\nabc,1\n"))

    def failing(*_a: Any, **_k: Any) -> pd.DataFrame:
        raise OSError("the mount went away")

    monkeypatch.setattr(pandas_adapter.pd, "read_csv", failing)

    with pytest.raises(Exception) as raised:
        read_csv_source(path, CsvDialect(), table="t")

    assert getattr(raised.value, "code", None) != DAMAGED


@pytest.mark.parametrize("provider", ["s3", "gcs"])
def test_a_cloud_library_error_nothing_can_name_leaves_as_a_scrubbed_read_error(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    pytest.importorskip("botocore")
    _serve(monkeypatch, provider, b"id,v\n1,a\n")

    def failing(*_a: Any, **_k: Any) -> pd.DataFrame:
        try:
            raise KeyError("zz_marker_cause")
        except KeyError as cause:
            raise ValueError("zz_marker_text") from cause

    monkeypatch.setattr(pandas_adapter.pd, "read_csv", failing)
    source: Any = _source(provider, "csv")

    with fileaccess.scope(), pytest.raises(FileAccessReadError) as raised:
        source.to_frame()

    assert "zz_marker" not in f"{raised.value!s} {raised.value.args!r}"
    assert raised.value.__cause__ is None and raised.value.__context__ is None
