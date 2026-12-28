"""The one rule for number text with an exponent of ten or more digits. No pandas call here."""

from __future__ import annotations

import pytest

from decoy_engine.io.number_text import LongExponentWatch, shorten_exponent

LONG = [
    ("1e2147483648", "1e999999999"),
    ("-1.5E+2147483700", "-1.5E+999999999"),
    (".5e1234567890", ".5e999999999"),
    ("7.e1234567890", "7.e999999999"),
    (" 1e4294967298 ", " 1e999999999 "),
    ("1e-4294967290", "1e-999999999"),
    ("1e0000002147483648", "1e999999999"),
    ("8849e16348876223060ed1", "8849e999999999ed1"),
    ("1" * 300 + "e2147483648", "1" * 300 + "e999999999"),
]
SAFE = ["1e999999999", "1e0000000005", "E1234567890", "abc1e2147483648", "1.5e-07", "x" * 40, ""]
# `1e0000000005` is left out: the watch may report it, the cell check then clears it.
QUIET = [
    "1e999999999",
    "E1234567890",
    "abc1e2147483648",
    "550e8400-e29b-41d4-a716-1e4466554400",
    "2024-01-01T10:00:00",
    "1.5e-07",
]


@pytest.mark.parametrize(("cell", "short"), LONG)
def test_a_long_exponent_is_cut_to_nine_digits(cell: str, short: str) -> None:
    assert shorten_exponent(cell) == short
    assert shorten_exponent(cell.encode()) == short.encode()


@pytest.mark.parametrize("cell", [*SAFE, None, 1e300, 10**400, float("nan"), ["1e2147483648"]])
def test_every_other_cell_is_left_alone(cell: object) -> None:
    assert shorten_exponent(cell) is None


def _seen(data: bytes, size: int, delimiter: str = ",") -> bool:
    watch = LongExponentWatch(delimiter)
    for start in range(0, len(data), size):
        watch.note(data[start : start + size])
    return watch.found


@pytest.mark.parametrize("size", [1, 2, 3, 7, 64, 65, 1 << 16])
@pytest.mark.parametrize("cell", [c for c, _ in LONG] + ['"1e2147483648"', '"1e"2147483648'])
def test_the_watch_sees_it_wherever_the_pieces_are_cut(cell: str, size: int) -> None:
    filler = "12,34.5\n" * 40
    for data in (f"a,b\n{filler}5,{cell}\n{filler}", f"{cell},1\n", f"\ufeff{cell}\n"):
        assert _seen(data.encode(), size)


@pytest.mark.parametrize("cell", QUIET)
def test_the_watch_is_quiet_on_ordinary_text(cell: str) -> None:
    assert not _seen(f"a,b\n1,{cell}\n{cell},2\n".encode(), 1 << 16)


@pytest.mark.parametrize("delimiter", list("0159.eE+-") + ['"'])
def test_a_delimiter_of_a_number_means_text_first(delimiter: str) -> None:
    assert LongExponentWatch(delimiter).found


@pytest.mark.parametrize("delimiter", ["\t", ";", "x", "|", " ", "é"])
def test_the_delimiter_ends_a_cell(delimiter: str) -> None:
    assert not LongExponentWatch(delimiter).found
    data = delimiter.join(["ab", "1e2147483648", "2"]).encode()
    assert _seen(data, 1 << 16, delimiter)
