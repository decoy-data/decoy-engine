"""A cloud CSV that starts with blank lines counts its rows like the same object without them; the
unpacked stream of a source closes; a codec nobody supports is not called a damaged archive."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.io.csv_bytes import GuardedBytes
from decoy_engine.profile import profile_source, read_csv_source
from decoy_engine.profile._csv_decode import FromArchive
from decoy_engine.profile._csv_reader import CsvDialect
from tests.unit.profile.test_cloud_to_frame_bounded import _desc, _serve, _source

WINDOW = 64
BODY = b"".join(b"%d,%s\n" % (i, b"x" * (1 + i % 7)) for i in range(200))
PLAIN = b"id,v\n" + BODY
ORDINARY_LARGE = 261  # measured before the change
SHORT = b"id,v\n1,a\n2,b\n"


def _count(monkeypatch: pytest.MonkeyPatch, provider: str, data: bytes) -> int:
    pytest.importorskip("botocore")
    from decoy_engine.profile import _cloud_readers as cr

    monkeypatch.setattr(cr, "_CSV_SAMPLE_WINDOW_BYTES", WINDOW)
    _serve(monkeypatch, provider, data)
    source: Any = _source(provider, "csv")
    return int(source.row_count().value)


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize(
    "lead", [b"\n" * 40, b"\n" * 200, b"  \r\n" * 3, b"\xef\xbb\xbf\n\n"], ids=repr
)
@pytest.mark.parametrize(
    ("data", "rows"),
    [(SHORT, 2), (SHORT.rstrip(b"\n"), 2), (b"id,v\n1,a\n\n2,b\n", 2), (b"id,v\n", 0)],
    ids=["two", "no-last-newline", "blank-inside", "header-only"],
)
def test_a_blank_led_object_read_to_its_end_is_counted(
    monkeypatch: pytest.MonkeyPatch, provider: str, lead: bytes, data: bytes, rows: int
) -> None:
    assert _count(monkeypatch, provider, lead + data) == rows


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("lead", [b"\n", b"\n" * 40, b"\n" * 500], ids=len)
def test_a_blank_lead_does_not_move_the_estimate_of_a_larger_object(
    monkeypatch: pytest.MonkeyPatch, provider: str, lead: bytes
) -> None:
    plain = _count(monkeypatch, provider, PLAIN)
    assert _count(monkeypatch, provider, lead + PLAIN) == plain


@pytest.mark.parametrize("provider", ["s3", "gcs"])
def test_an_ordinary_object_keeps_its_number(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    # The numbers the estimator gave before the change.
    assert _count(monkeypatch, provider, PLAIN) == ORDINARY_LARGE
    assert _count(monkeypatch, provider, SHORT) == 2
    assert _count(monkeypatch, provider, b"id,v\n1,aaaaaaaaaaaaaaaaaaaa\n2,b\n3,c\n") == 3


@pytest.mark.parametrize("provider", ["s3", "gcs"])
def test_the_bounded_profile_of_a_blank_led_object(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    pytest.importorskip("botocore")
    from decoy_engine.profile import _cloud_readers as cr

    monkeypatch.setattr(cr, "_CSV_SAMPLE_WINDOW_BYTES", 16)
    _serve(monkeypatch, provider, b"\n" * 40 + SHORT)
    columns = [{"name": name, "strategy": "passthrough"} for name in ("id", "v")]
    config = {
        "sources": {"t": {**_desc(provider, "csv"), "type": provider}},
        "tables": [{"name": "t", "columns": columns}],
    }

    table = profile_source(config).tables[0]

    assert table.row_count == 2


def test_the_unpacked_stream_of_a_source_closes() -> None:
    inner = io.BytesIO(SHORT)
    stream = GuardedBytes(
        lambda: FromArchive(inner, lambda: AssertionError("no archive fault here")),  # type: ignore[arg-type, return-value]
        lambda: AssertionError("nul"),
        lambda: AssertionError("cr"),
    )
    assert stream.read() == SHORT

    stream.close()

    assert stream.closed and inner.closed


def test_an_unsupported_codec_is_not_called_damaged(tmp_path: Path) -> None:
    path = tmp_path / "d.csv"
    path.write_bytes(SHORT)

    with pytest.raises(Exception) as raised:
        read_csv_source(path, CsvDialect(), table="t", compression="lz4")

    assert getattr(raised.value, "code", None) != "source_file.damaged_compressed"
    assert "damaged" not in str(raised.value)


@pytest.mark.parametrize("provider", ["s3", "gcs"])
def test_a_header_longer_than_the_window_after_a_blank_lead(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    header = b"a" * 100 + b",v\n"
    data = header + b"1,x\n2,y\n"
    assert _count(monkeypatch, provider, b"\n" * 40 + data) == 2
