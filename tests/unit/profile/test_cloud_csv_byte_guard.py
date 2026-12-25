"""QA-CONNECT-2: a cloud CSV refuses a NUL byte and a lone CR as a local CSV does.

Every cloud read of a CSV object (`to_frame`, `sample_frame`, `schema`, `row_count`) is refused
with the local reader's code, on S3 and GCS. A window that is a prefix of a larger object holds a
trailing CR until the next byte decides it: the same bytes are refused when a non-LF byte follows
and when the object ends, and are read when an LF follows. A bad byte already fetched is refused
before a window shortcut or the sample byte limit can hide it.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.errors import PipelineValidationError
from decoy_engine.profile import _cloud_readers as cr
from decoy_engine.validation_result import CODES
from tests.unit.profile.test_cloud_to_frame_bounded import _serve, _source, _value_free

pytest.importorskip("botocore")

PROVIDERS = ["s3", "gcs"]
NUL = CODES.SOURCE_FILE_NUL_BYTE
CR = CODES.SOURCE_FILE_LONE_CR

# header + rows, with one bad byte in a data row
BAD = {
    "nul_in_cell": (b"id,v\n1,a\n2,b\x00c\n3,d\n", NUL),
    "lone_cr_in_record": (b"id,v\n1,a\n2,b\r3,d\n", CR),
    "cr_at_eof": (b"id,v\r\n1,a\r\n2,b\r", CR),
}
CLEAN = {
    "lf": b"id,v\n1,a\n2,b\n3,c\n",
    "crlf": b"id,v\r\n1,a\r\n2,b\r\n3,c\r\n",
}


def _read(source: Any, read: str) -> Any:
    if read == "schema":
        return source.schema()
    if read == "row_count":
        return source.row_count()
    return source.to_frame() if read == "to_frame" else source.sample_frame(50)


def _refused(monkeypatch: pytest.MonkeyPatch, provider: str, data: bytes, read: str) -> str:
    _serve(monkeypatch, provider, data)
    with pytest.raises(PipelineValidationError) as info:
        _read(_source(provider, "csv"), read)
    err = info.value
    assert str(err).startswith(f"{err.code}: source ")
    _value_free(err)
    assert "2,b" not in str(err)
    return str(err.code)


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("read", ["to_frame", "sample", "schema", "row_count"])
@pytest.mark.parametrize("kind", sorted(BAD))
def test_a_bad_byte_is_refused_by_every_cloud_read(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str, kind: str
) -> None:
    data, code = BAD[kind]
    assert _refused(monkeypatch, provider, data, read) == code


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("read", ["to_frame", "sample", "schema", "row_count"])
@pytest.mark.parametrize("kind", sorted(CLEAN))
def test_lf_and_crlf_objects_still_read(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str, kind: str
) -> None:
    _serve(monkeypatch, provider, CLEAN[kind])
    got = _read(_source(provider, "csv"), read)
    if read in ("to_frame", "sample"):
        assert list(got["id"]) == [1, 2, 3]
        assert list(got.columns) == ["id", "v"]
    elif read == "schema":
        assert got.names == ["id", "v"]
    else:
        assert got.value >= 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_crlf_and_lf_give_the_same_frame(monkeypatch: pytest.MonkeyPatch, provider: str) -> None:
    frames = []
    for kind in ("lf", "crlf"):
        _serve(monkeypatch, provider, CLEAN[kind])
        frames.append(_source(provider, "csv").to_frame())
    assert frames[0].equals(frames[1])


# -- the window is a prefix: a trailing CR waits for the next byte -------------------------------

HEAD = b"id,v\r\n1,a\r"  # 10 bytes, ends in a CR


def _small_window(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    monkeypatch.setattr(cr, "_CSV_SAMPLE_WINDOW_BYTES", size)


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("read", ["sample", "schema"])
def test_a_prefix_ending_in_cr_then_lf_is_read(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str
) -> None:
    _small_window(monkeypatch, len(HEAD))
    _serve(monkeypatch, provider, HEAD + b"\n2,b\r\n")
    got = _read(_source(provider, "csv"), read)
    if read == "sample":
        assert list(got["id"]) == [1, 2]
    else:
        assert got.names == ["id", "v"]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("read", ["sample", "schema"])
def test_the_same_prefix_then_another_byte_is_refused(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str
) -> None:
    _small_window(monkeypatch, len(HEAD))
    assert _refused(monkeypatch, provider, HEAD + b"2,b\n", read) == CR


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("read", ["sample", "schema", "to_frame"])
def test_the_same_prefix_at_the_end_of_the_object_is_refused(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str
) -> None:
    _small_window(monkeypatch, len(HEAD))
    assert _refused(monkeypatch, provider, HEAD, read) == CR


@pytest.mark.parametrize("provider", PROVIDERS)
def test_crlf_rows_cut_at_every_window_do_not_reach_the_byte_limit(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """Every doubled window ends in the CR of a CRLF. The first one already holds the header and
    two rows, so it is the window that is read."""
    _small_window(monkeypatch, 16)
    monkeypatch.setattr(cr, "_CSV_SAMPLE_MAX_BYTES", 32)
    _serve(monkeypatch, provider, b"head\n" + b"ab\r\n" * 10)
    source = _source(provider, "csv")
    assert source.schema().names == ["head"]
    assert source.row_count().value >= 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_prefix_without_a_newline_does_not_expose_a_partial_header(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """The window cuts the header mid-name. The schema is the whole header, not its first bytes."""
    _small_window(monkeypatch, 8)
    _serve(monkeypatch, provider, b"id,value,another\n1,2,3\n")
    assert _source(provider, "csv").schema().names == ["id", "value", "another"]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_bad_byte_is_refused_before_the_sample_byte_limit(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    """One long line holds fewer line ends than the rows asked for, so no window is parsed and
    the sample runs into its byte limit. The NUL already fetched is the refusal, not the limit."""
    _small_window(monkeypatch, 16)
    monkeypatch.setattr(cr, "_CSV_SAMPLE_MAX_BYTES", 48)
    _serve(monkeypatch, provider, b"id,v\n1,ab\x00" + b"x" * 200 + b"\n")
    with pytest.raises(PipelineValidationError) as info:
        _source(provider, "csv").sample_frame(5)
    assert info.value.code == NUL


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_header_past_the_limit_is_the_coded_window_error(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    _small_window(monkeypatch, 8)
    monkeypatch.setattr(cr, "_CSV_SAMPLE_MAX_BYTES", 16)
    _serve(monkeypatch, provider, b"h" * 64 + b"\n1\n")
    with pytest.raises(cr.SampleWindowExceeded):
        _source(provider, "csv").schema()


def test_read1_of_zero_returns_nothing_and_consumes_nothing() -> None:
    import io

    from decoy_engine.profile._csv_guard import GuardedBytes

    def refuse() -> Exception:
        return RuntimeError("unreachable")

    guard = GuardedBytes(lambda: io.BytesIO(b"ab"), refuse, refuse)  # type: ignore[arg-type]
    assert guard.read1(0) == b""
    assert guard.read(1) == b"a"
