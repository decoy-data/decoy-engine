"""The declared timestamp formats: grammar, vectors, zones, range and their place in the catalog."""

from __future__ import annotations

import json
import locale
import time
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import declared_casting as dc
from decoy_engine.contracts.declared_casting import (
    DeclaredCastContractError,
    build_contract,
    timestamp_width,
)

ISO = {"id": "timestamp/iso8601/v1"}


def _parse_spec(fmt: str) -> dict[str, Any]:
    return {"id": "timestamp/strptime/v1", "format": fmt}


def _output_spec(fmt: str) -> dict[str, Any]:
    return {"id": "timestamp/strftime/v1", "format": fmt}


_ADMITTED = [
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%m.%d.%Y_%H,%M",
    "%Y-%m-%d %H:%M:%S%.f",
    "%Y-%m-%d %H:%M:%S%.f%z",
    "%Y-%m-%dT%H:%M:%S%.f%:z",
    "%Y-%m-%d %H:%M:%S%.f%#z",
    "%Y-%m-%d %H:%M%#z",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d %H:%M:%S%.fZ",
    "%Y %m %d T %H %M",
]
_REFUSED = {
    "%f": "%Y-%m-%d %H:%M:%S%f",
    "%3f": "%Y-%m-%d %H:%M:%S%3f",
    "%6f": "%Y-%m-%d %H:%M:%S%6f",
    "%9f": "%Y-%m-%d %H:%M:%S%9f",
    "%I": "%Y-%m-%d %I:%M",
    "%p": "%Y-%m-%d %H:%M %p",
    "%y": "%y-%m-%d %H:%M",
    "%b": "%Y-%b-%d %H:%M",
    "%j": "%Y-%j %H:%M",
    "%Z": "%Y-%m-%d %H:%M %Z",
    "%Z where an offset goes": "%Y-%m-%d %H:%M%Z",
    "%f where a fraction could go": "%Y-%m-%d %H:%M:%S.%f",
    "%s": "%Y-%m-%d %H:%M:%s",
    "percent": "%Y-%m-%d %H:%M%%",
    "trailing percent": "%Y-%m-%d %H:%M%",
    "no hour": "%Y-%m-%d %M",
    "no minute": "%Y-%m-%d %H",
    "no day": "%Y-%m %H:%M",
    "date only": "%Y-%m-%d",
    "repeated year": "%Y-%Y-%m-%d %H:%M",
    "repeated second": "%Y-%m-%d %H:%M:%S:%S",
    "repeated fraction": "%Y-%m-%d %H:%M:%S%.f%.f",
    "two zones": "%Y-%m-%d %H:%M%z%:z",
    "time first": "%H:%M %Y-%m-%d",
    "minute before hour": "%Y-%m-%d %M:%H",
    "second before minute": "%Y-%m-%d %H:%S:%M",
    "zone before time": "%Y-%m-%d %z %H:%M",
    "fraction without second": "%Y-%m-%d %H:%M%.f",
    "literal before fraction": "%Y-%m-%d %H:%M:%S.%.f",
    "literal before zone": "%Y-%m-%d %H:%M:%S %z",
    "literal after zone": "%Y-%m-%d %H:%M%z ",
    "no literal in time": "%Y-%m-%d %H%M",
    "no literal in date": "%Y%m-%d %H:%M",
    "no literal date to time": "%Y-%m-%d%H:%M",
    "no literal before second": "%Y-%m-%d %H:%M%S",
    "two T": "%Y-%m-%dT%HT%M",
    "Z not last": "%Y-%m-%dZ%H:%M",
    "Z then offset": "%Y-%m-%d %H:%MZ%z",
    "offset then Z": "%Y-%m-%d %H:%M%zZ",
    "foreign literal": "%Y-%m-%d %H:%M;",
    "digit literal": "%Y-%m-%d %H:%M:00",
    "over 64 characters": "%Y-%m-%d %H:%M" + "-" * 51,
    "empty": "",
}


@pytest.mark.parametrize("fmt", _ADMITTED)
def test_timestamp_format_grammar_admits(fmt: str) -> None:
    assert dc.validate_format_spec(_parse_spec(fmt)).format == fmt
    assert dc.validate_format_spec(_output_spec(fmt), direction="output").format == fmt
    for spec, direction in (
        (_parse_spec(fmt + "\n"), "parse"),
        (_output_spec(fmt + "\n"), "output"),
    ):
        with pytest.raises(DeclaredCastContractError) as exc:
            dc.validate_format_spec(spec, direction=direction)
        assert exc.value.code == "declared_cast_directive_unsupported"


@pytest.mark.parametrize("fmt", _REFUSED.values(), ids=_REFUSED.keys())
def test_timestamp_format_grammar_refuses(fmt: str) -> None:
    for spec, direction in ((_parse_spec(fmt), "parse"), (_output_spec(fmt), "output")):
        with pytest.raises(DeclaredCastContractError) as exc:
            dc.validate_format_spec(spec, direction=direction)
        assert exc.value.code == "declared_cast_directive_unsupported"


def test_timestamp_format_must_be_text_and_at_most_64_characters() -> None:
    assert len("%Y-%m-%d %H:%M" + "-" * 50) == 64
    dc.validate_format_spec(_parse_spec("%Y-%m-%d %H:%M" + "-" * 50))
    with pytest.raises(DeclaredCastContractError):
        dc.validate_format_spec({"id": "timestamp/strptime/v1", "format": 7})


PG = _parse_spec("%Y-%m-%d %H:%M:%S%.f")
PG_TZ = _parse_spec("%Y-%m-%d %H:%M:%S%.f%#z")
Z_FMT = _parse_spec("%Y-%m-%dT%H:%M:%SZ")
COMPACT = _parse_spec("%Y-%m-%d %H:%M%z")
EXTENDED = _parse_spec("%Y-%m-%d %H:%M%:z")
BAD = "declared_timestamp_invalid"


def _tz(hours: int, minutes: int = 0) -> timezone:
    sign = -1 if hours < 0 else 1
    return timezone(sign * timedelta(hours=abs(hours), minutes=minutes))


_T = datetime(2024, 1, 5, 13, 45, 0)
_ACCEPT: list[tuple[dict[str, Any], str, datetime]] = [
    (ISO, "2024-01-05T13:45:00", _T),
    (ISO, "0001-01-01T00:00:00", datetime(1, 1, 1)),
    (ISO, "9999-12-31T23:59:59", datetime(9999, 12, 31, 23, 59, 59)),
    (PG, "2024-01-05 13:45:00", _T),
    (PG, "2024-01-05 13:45:00.5", _T.replace(microsecond=500000)),
    (PG, "2024-01-05 13:45:00.123", _T.replace(microsecond=123000)),
    (PG, "2024-01-05 13:45:00.123456", _T.replace(microsecond=123456)),
    (PG_TZ, "2024-01-05 13:45:00+00", _T.replace(tzinfo=timezone.utc)),
    (PG_TZ, "2024-01-05 13:45:00.5-08", _T.replace(microsecond=500000, tzinfo=_tz(-8))),
    (PG_TZ, "2024-01-05 13:45:00.123456+05:30", _T.replace(microsecond=123456, tzinfo=_tz(5, 30))),
    (PG_TZ, "2024-01-05 13:45:00-00:30", _T.replace(tzinfo=timezone(-timedelta(minutes=30)))),
    (Z_FMT, "2024-01-05T13:45:00Z", _T.replace(tzinfo=timezone.utc)),
    (COMPACT, "2024-01-05 13:45+0530", _T.replace(tzinfo=_tz(5, 30))),
    (EXTENDED, "2024-01-05 13:45+05:00", _T.replace(tzinfo=_tz(5))),
    (_parse_spec("%d/%m/%Y %H:%M"), "03/04/2026 10:00", datetime(2026, 4, 3, 10, 0)),
]
_REFUSE: list[tuple[dict[str, Any], Any]] = [
    (ISO, "2024-1-05T13:45:00"),
    (ISO, "2024-01-05T3:45:00"),
    (ISO, "2024-01-05T13:45:00 "),
    (ISO, "2024-01-05T13:45:00\n"),
    (ISO, "2024-01-05T13:45:00x"),
    (ISO, "\uff12024-01-05T13:45:00"),
    (ISO, "2024-01-05T13:4\u096b:00"),
    (ISO, "2026-02-30T00:00:00"),
    (ISO, "2024-01-05"),
    (ISO, "2024-01-05 13:45:00"),
    (ISO, "2024-01-05T13:45:00.5"),
    (ISO, "2024-01-05T13:45:00Z"),
    (ISO, "0000-01-01T00:00:00"),
    (ISO, ""),
    (ISO, None),
    (ISO, b"2024-01-05T13:45:00"),
    (ISO, datetime(2024, 1, 5)),
    (PG, "2024-01-05 13:45:00.1234567"),
    (PG, "2024-01-05 13:45:00.123456789"),
    (PG, "2024-01-05 13:45:00."),
    (PG, "2024-01-05 13:45:00,5"),
    (PG, "infinity"),
    (PG, "-infinity"),
    (PG, "2024-01-05 13:45:00 BC"),
    (PG, "2024-01-05 13:45:00+00"),
    (PG_TZ, "2024-01-05 13:45:00"),
    (PG_TZ, "2024-01-05 13:45:00+05:00"),
    (PG_TZ, "2024-01-05 13:45:00+0530"),
    (PG_TZ, "2024-01-05 13:45:00+05:30:00"),
    (PG_TZ, "2024-01-05 13:45:00-00"),
    (PG_TZ, "1880-01-05 13:45:00-07:52:58"),
    (PG_TZ, "2024-01-05 13:45:00 +00"),
    (COMPACT, "2024-01-05 13:45+05:30"),
    (COMPACT, "2024-01-05 13:45Z"),
    (EXTENDED, "2024-01-05 13:45+0530"),
    (EXTENDED, "2024-01-05 13:45+05"),
    (Z_FMT, "2024-01-05T13:45:00+00:00"),
]


@pytest.mark.parametrize(("spec", "raw", "expected"), _ACCEPT)
def test_timestamp_vectors_accept(spec: dict[str, Any], raw: str, expected: datetime) -> None:
    out = dc.compile_parser(spec)(raw)
    assert out.ok, out
    assert type(out.value) is datetime
    assert out.value == expected
    assert out.value.utcoffset() == expected.utcoffset()


@pytest.mark.parametrize(("spec", "raw"), _REFUSE)
def test_timestamp_vectors_refuse(spec: dict[str, Any], raw: Any) -> None:
    out = dc.compile_parser(spec)(raw)
    assert (out.ok, out.value, str(out.reason)) == (False, None, BAD)


def test_timestamp_fraction_spellings_are_one_value() -> None:
    parse = dc.compile_parser(PG)
    values = {parse(f"2024-01-05 10:00:00{f}").value for f in ("", ".0", ".000000")}
    assert values == {datetime(2024, 1, 5, 10)}
    assert parse("2024-01-05 10:00:00.5").value == parse("2024-01-05 10:00:00.500000").value


@pytest.mark.parametrize("spec", [ISO, PG, PG_TZ, _parse_spec("%Y-%m-%d %H:%M" + "-" * 50)])
def test_timestamp_cell_longer_than_the_format_can_write_is_refused(spec: dict[str, Any]) -> None:
    cap = timestamp_width(spec.get("format", "%Y-%m-%dT%H:%M:%S"))
    out = dc.compile_parser(spec)("1" * (cap + 1))
    assert str(out.reason) == BAD


def test_timestamp_longest_cell_of_a_long_format_parses() -> None:
    spec = _parse_spec("%Y-%m-%d %H:%M" + "-" * 50)
    assert dc.compile_parser(spec)("2024-01-05 13:45" + "-" * 50).ok


@pytest.mark.parametrize("offset", ["+00", "-01", "+14", "+23:59", "-23:59", "+00:01", "-12"])
def test_timestamp_zone_offsets_are_kept(offset: str) -> None:
    hours, _, minutes = offset[1:].partition(":")
    delta = timedelta(hours=int(hours), minutes=int(minutes or 0))
    out = dc.compile_parser(PG_TZ)(f"2024-01-05 13:45:00{offset}")
    assert out.value.utcoffset() == (-delta if offset[0] == "-" else delta)
    assert out.value.replace(tzinfo=None) == _T


@pytest.mark.parametrize(
    ("spec", "raw"),
    [
        (PG_TZ, "2024-01-05 13:45:00+24"),
        (PG_TZ, "2024-01-05 13:45:00+24:00"),
        (PG_TZ, "2024-01-05 13:45:00+01:60"),
        (PG_TZ, "2024-01-05 13:45:00-00"),
        (EXTENDED, "2024-01-05 13:45-00:00"),
        (COMPACT, "2024-01-05 13:45-0000"),
        (ISO, "2024-01-05T23:59:60"),
        (ISO, "2024-01-05T24:00:00"),
        (ISO, "2024-01-05T13:60:00"),
        (PG_TZ, "0001-01-01 00:00:00+00:01"),
        (PG_TZ, "9999-12-31 23:59:59-00:01"),
        (PG_TZ, "9999-12-31 23:59:59.999999-23:59"),
    ],
)
def test_timestamp_zone_and_range_refuse(spec: dict[str, Any], raw: str) -> None:
    out = dc.compile_parser(spec)(raw)
    assert (out.ok, str(out.reason)) == (False, BAD)


@pytest.mark.parametrize(
    "raw",
    [
        "0001-01-01 00:00:00+00",
        "0001-01-01 00:01:00+00:01",
        "9999-12-31 23:59:59.999999+00",
        "9999-12-31 23:58:59.999999-00:01",
        "0001-01-01 00:00:00-23:59",
        "9999-12-31 23:59:59.999999+23:59",
    ],
)
def test_timestamp_utc_instant_at_the_range_edge_parses(raw: str) -> None:
    assert dc.compile_parser(PG_TZ)(raw).ok


# -- formatter -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fmt", "value", "text"),
    [
        ("%Y-%m-%d %H:%M:%S%.f", _T, "2024-01-05 13:45:00"),
        ("%Y-%m-%d %H:%M:%S%.f", _T.replace(microsecond=500000), "2024-01-05 13:45:00.5"),
        ("%Y-%m-%d %H:%M:%S%.f", _T.replace(microsecond=1), "2024-01-05 13:45:00.000001"),
        ("%Y-%m-%d %H:%M%#z", _T.replace(tzinfo=_tz(5, 30)), "2024-01-05 13:45+05:30"),
        ("%Y-%m-%d %H:%M%#z", _T.replace(tzinfo=_tz(-8)), "2024-01-05 13:45-08"),
        ("%Y-%m-%d %H:%M%z", _T.replace(tzinfo=timezone.utc), "2024-01-05 13:45+0000"),
        ("%Y-%m-%dT%H:%MZ", _T.replace(tzinfo=timezone.utc), "2024-01-05T13:45Z"),
    ],
)
def test_timestamp_format_writes_the_one_spelling(fmt: str, value: datetime, text: str) -> None:
    assert dc.compile_formatter(_output_spec(fmt))(value).value == text


class _SubDatetime(datetime):
    pass


@pytest.mark.parametrize(
    ("fmt", "value"),
    [
        ("%Y-%m-%d %H:%M:%S%#z", _T),
        ("%Y-%m-%d %H:%M:%S", _T.replace(tzinfo=timezone.utc)),
        ("%Y-%m-%d %H:%M:%S", _T.replace(microsecond=1)),
        ("%Y-%m-%d %H:%M", _T.replace(second=1)),
        ("%Y-%m-%d %H:%M%:z", _T.replace(tzinfo=timezone(timedelta(seconds=30)))),
        ("%Y-%m-%dT%H:%MZ", _T.replace(tzinfo=_tz(2))),
        ("%Y-%m-%d %H:%M%:z", datetime(1, 1, 1, tzinfo=_tz(1))),
        ("%Y-%m-%d %H:%M%:z", datetime(9999, 12, 31, 23, 59, tzinfo=_tz(-1))),
        ("%Y-%m-%d %H:%M:%S", _SubDatetime(2024, 1, 5)),
        ("%Y-%m-%d %H:%M:%S", date(2024, 1, 5)),
        ("%Y-%m-%d %H:%M:%S", "2024-01-05 00:00:00"),
    ],
)
def test_timestamp_format_refuses_a_value_it_cannot_hold(fmt: str, value: Any) -> None:
    out = dc.compile_formatter(_output_spec(fmt))(value)
    assert (out.ok, out.value, str(out.reason)) == (False, None, BAD)


class _FoldZone(tzinfo):
    """An offset that depends on ``fold``, as a named zone's does in a repeated hour."""

    def utcoffset(self, dt: datetime | None) -> timedelta:
        return timedelta(hours=1 if dt is None or dt.fold == 0 else 0)


def test_timestamp_format_accepts_an_ambiguous_local_time() -> None:
    value = _T.replace(tzinfo=_FoldZone())
    out = dc.compile_formatter(_output_spec("%Y-%m-%d %H:%M%:z"))(value)
    assert out.value == "2024-01-05 13:45+01:00"


def test_timestamp_output_widths() -> None:
    iso = {"id": "timestamp/iso8601/v1"}
    assert dc.output_width(iso) == dc.max_rendered_width(iso) == 19
    assert dc.max_rendered_width(_output_spec("%Y-%m-%d %H:%M:%S%.f%:z")) == 32
    assert dc.compile_formatter(iso | {"width": 21, "width_unit": "code_points"})(_T).value == (
        "  2024-01-05T13:45:00"
    )
    with pytest.raises(DeclaredCastContractError) as exc:
        dc.validate_format_spec(
            iso | {"width": 18, "width_unit": "code_points"}, direction="output"
        )
    assert exc.value.code == "declared_output_width_unknown"
    out = dc.compile_formatter(
        _output_spec("%Y-%m-%d %H:%M") | {"width": 10, "width_unit": "code_points"}
    )(_T)
    assert str(out.reason) == "declared_output_width_overflow"


# -- host independence ---------------------------------------------------------------------


def test_timestamp_ignores_locale_and_tz(monkeypatch: pytest.MonkeyPatch) -> None:
    def results() -> list[Any]:
        parse = dc.compile_parser(PG_TZ)
        fmt = dc.compile_formatter(_output_spec("%Y-%m-%d %H:%M:%S%.f%#z"))
        got = [parse(raw) for _, raw, _ in _ACCEPT]
        return [(o.ok, o.value and o.value.isoformat(), o.ok and fmt(o.value).value) for o in got]

    before = results()
    monkeypatch.setattr(locale, "localeconv", lambda: {"decimal_point": ",", "thousands_sep": "."})
    monkeypatch.setattr(locale, "nl_langinfo", lambda item: "%d/%m/%y", raising=False)
    monkeypatch.setenv("TZ", "Pacific/Chatham")
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    time.tzset()
    try:
        assert results() == before
    finally:
        monkeypatch.undo()
        time.tzset()


# -- the declared contract surface ---------------------------------------------------------

_IDS = ("timestamp/iso8601/v1", "timestamp/strptime/v1", "timestamp/strftime/v1")


def test_timestamp_formats_stay_outside_declared_contracts() -> None:
    timestamps = [d for d in dc.descriptors() if d.format_id in _IDS]
    assert sorted((d.format_id, d.direction) for d in timestamps) == [
        ("timestamp/iso8601/v1", "output"),
        ("timestamp/iso8601/v1", "parse"),
        ("timestamp/strftime/v1", "output"),
        ("timestamp/strptime/v1", "parse"),
    ]
    assert not any(d.declarable for d in timestamps)
    with pytest.raises(DeclaredCastContractError):
        build_contract({"logical_type": "timestamp", "parse_format": ISO})
    for spec in (ISO, PG):
        with pytest.raises(DeclaredCastContractError) as exc:
            build_contract({"logical_type": "date", "parse_format": spec})
        assert exc.value.code == "declared_cast_contract_invalid"
    assert not {f["id"] for f in dc.capability_manifest()["formats"]} & set(_IDS)
    assert dc.capability_manifest() == json.loads(
        (Path(__file__).parents[2] / "fixtures" / "f06" / "capability-manifest-v1.json").read_text()
    )


@pytest.mark.parametrize(
    ("spec", "arrow"),
    [
        (ISO, pa.timestamp("us")),
        (PG, pa.timestamp("us")),
        (PG_TZ, pa.timestamp("us", tz="UTC")),
        (Z_FMT, pa.timestamp("us", tz="UTC")),
    ],
)
def test_timestamp_arrow_type(spec: dict[str, Any], arrow: pa.DataType) -> None:
    model = dc.validate_format_spec(spec)
    assert dc.arrow_type_for_spec(model) == arrow
    values = [dc.compile_parser(spec)(raw).value for s, raw, _ in _ACCEPT if s == spec]
    assert pa.array(values, type=arrow).type == arrow


def test_arrow_type_of_an_unknown_logical_type_is_an_error() -> None:
    class _Unknown:
        logical = "interval"

    with pytest.raises(ValueError):
        dc.arrow_type_for_spec(_Unknown())
