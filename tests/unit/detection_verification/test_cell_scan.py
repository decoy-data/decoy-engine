"""`count_cells`: the cells of a text column that hold a value of an exact form."""

from __future__ import annotations

import logging
import random
import time
import warnings

import pandas as pd
import pyarrow as pa
import pytest
from stdnum import luhn
from stdnum.iso7064 import mod_97_10

from decoy_engine.detection import cell_scan
from decoy_engine.detection.cell_scan import count_cells

_KINDS = ("email", "ssn", "pan", "iban", "us_phone")


def _card(prefix: str, length: int) -> str:
    body = prefix.ljust(length - 1, "1")
    return body + luhn.calc_check_digit(body)


def _iban(country: str, bban: str) -> str:
    return country + mod_97_10.calc_check_digits(bban + country) + bban


def _grouped(text: str) -> str:
    return " ".join(text[i : i + 4] for i in range(0, len(text), 4))


_IBANS = (
    "NO9386011117947",
    "DE89370400440532013000",
    "GB82WEST12345698765432",
    "FR1420041010050500013M02606",
    "MT84MALT011000012345MTLCAST001S",
)


def _found(cell: str) -> tuple[str, ...]:
    return tuple(h.detector_id for h in count_cells(pd.Series([cell])).detectors)


def _counts(values: list[object] | pd.Series) -> tuple[int, int, dict[str, int]]:
    series = values if isinstance(values, pd.Series) else pd.Series(values, dtype=object)
    scan = count_cells(series)
    return scan.cells_checked, scan.cells_hit, {h.detector_id: h.cells for h in scan.detectors}


_MATCHES = {
    "email": [
        "a@b.co",
        "Mail jane.roe+x_y%1-2@mail.example.co.uk.",
        "<a@b.co>, please",
        "mailto:a@b.co",
        "x@y@b.co",
        "a@b.co.123",
        "连a@b.co信",
    ],
    "ssn": [
        "123-45-6789",
        "SSN 123-45-6789.",
        "SSN-123-45-6789",
        "(219-09-9999)",
        "123-45-6789-",
        "番号123-45-6789です",
        "000-12-3456 or 078-05-1120",
    ],
    "pan": [
        "4111111111111111",
        "card 4111 1111 1111 1111.",
        "4111-1111-1111-1111",
        "4222222222222",
        _card("4", 19),
        "5555555555554444",
        "2223003122003222",
        "378282246310005",
        "3782 822463 10005",
        "3714-496353-98431",
        "30569309025904",
        "6011111111111117",
        "3530111333300000",
        "6200000000000005",
        "ref 1234 4111 1111 1111 1111",
        "4111 1111 1111 1111 123",
        "é4111111111111111é",
    ],
    "iban": [
        *_IBANS,
        *(_grouped(value) for value in _IBANS),
        "pay (GB82 WEST 1234 5698 7654 32) now",
        "FR14 20041 01005 0500013M026 06",
        "IBANÉDE89370400440532013000É",
    ],
    "us_phone": [
        "(214) 555-1234",
        "(214)555-1234",
        "214-555-1234.",
        "214.555.1234",
        "+1 214-555-1234",
        "+1-214-555-1234",
        "+1.214.555.1234",
        "+1 (214) 555-1234",
        "tel.214-555-1234",
        "1-800-555-1234",
        "1 214-555-1234",
        "1.214.555.1234",
        "1-(214) 555-1234",
        "call 1-214-555-1234.",
    ],
}

_REFUSED = {
    "email": [
        "a@b",
        "a@b.c",
        "@b.co",
        ".a@b.co",
        "a.@b.co",
        "a..b@b.co",
        "a@-b.co",
        "a@b-.co",
        "a@b..co",
        "a@b.co1",
        "a@b.co-x",
        f"a@{'b' * 64}.co",
        f"a@b.{'c' * 64}",
    ],
    "ssn": [
        "000-12-3456",
        "666-12-3456",
        "900-12-3456",
        "123-00-4567",
        "123-45-0000",
        "123456789",
        "123 45 6789",
        "x123-45-6789",
        "123-45-6789x",
        "1123-45-6789",
        "123-45-67890",
        "1-123-45-6789",
        "123-45-6789-1",
        "0.123-45-6789",
        "\uff11\uff12\uff13-\uff14\uff15-\uff16\uff17\uff18\uff19",
    ],
    "pan": [
        "4111111111111112",
        "1234567812345670",
        _card("4", 15),
        _card("34", 16),
        "4111 1111-1111 1111",
        "4111.1111.1111.1111",
        "41 11 11 11 11 11 11 11",
        "0.4111111111111111",
        "4111111111111111.5",
        "x4111111111111111",
        "4111111111111111x",
        "4111111111111111-2",
        "41111111111111110000",
    ],
    "iban": [
        "DE88370400440532013000",
        "DE89 3704 0044 0532 0130 0",
        _iban("ZZ", "370400440532013000"),
        _iban("DE", "37040044053201300A"),
        "de89370400440532013000",
        "DE89370400440532013000PLEASE",
        "XDE89370400440532013000",
        "DE89  3704 0044 0532 0130 00",
        "DE89-3704-0044-0532-0130-00",
    ],
    "us_phone": [
        "2145551234",
        "214 555 1234",
        "114-555-1234",
        "214-155-1234",
        "214-555.1234",
        "9-214-555-1234",
        "214-555-1234-9",
        "+44-214-555-1234",
        "a214-555-1234",
        "214-555-12345",
        "11-214-555-1234",
        "2-1-214-555-1234",
        "0.1.214.555.1234",
        "1214-555-1234",
        "1-2145551234",
        "1 214 555 1234",
    ],
}


@pytest.mark.parametrize(("kind", "cell"), [(k, c) for k, cells in _MATCHES.items() for c in cells])
def test_a_cell_with_an_exact_form_is_counted_under_its_kind(kind: str, cell: str) -> None:
    assert _found(cell) == (kind,)


@pytest.mark.parametrize(("kind", "cell"), [(k, c) for k, cells in _REFUSED.items() for c in cells])
def test_a_near_miss_is_not_counted(kind: str, cell: str) -> None:
    assert kind not in _found(cell)


@pytest.mark.parametrize("iban", _IBANS)
@pytest.mark.parametrize("tail", [" PLEASE CALL", " DEUTDEFF500", " 12 MAIN", " OK", " 1", " AB12"])
def test_text_after_an_iban_does_not_hide_it(iban: str, tail: str) -> None:
    for written in (iban, _grouped(iban)):
        assert _found(f"IBAN {written}{tail}") == ("iban",)


def test_a_cell_counts_once_in_the_total_and_once_under_each_kind() -> None:
    cells = [
        "123-45-6789 and 219-09-9999",
        "a@b.co 123-45-6789 4111111111111111 NO9386011117947 214-555-1234",
        "nothing here",
    ]
    assert _counts(cells) == (3, 2, {"email": 1, "ssn": 2, "pan": 1, "iban": 1, "us_phone": 1})
    assert [h.detector_id for h in count_cells(pd.Series(cells)).detectors] == list(_KINDS)


def test_null_and_empty_cells_are_not_checked() -> None:
    cells = [None, "", float("nan"), pd.NA, " ", "x", "a@b.co"]
    assert _counts(cells) == (3, 1, {"email": 1})
    assert _counts([]) == (0, 0, {})
    assert _counts([None, ""]) == (0, 0, {})


@pytest.mark.parametrize(
    "series",
    [
        pd.Series(["a@b.co", None, "x", "a@b.co"], dtype="string"),
        pd.Series(["a@b.co", None, "x", "a@b.co"], dtype="category"),
        pd.Series(["a@b.co", None, "x", "a@b.co"], dtype=pd.ArrowDtype(pa.large_string())),
        pd.Series([b"a@b.co", None, b"x", bytearray(b"a@b.co")], dtype=object),
    ],
    ids=["string", "category", "arrow", "bytes"],
)
def test_every_text_dtype_reads_alike_and_is_left_unchanged(series: pd.Series) -> None:
    before = series.copy()
    assert _counts(series) == (3, 2, {"email": 2})
    pd.testing.assert_series_equal(series, before)


def test_counts_add_up_over_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cell_scan, "_BATCH", 3)
    cells = ["a@b.co", "x", None, "123-45-6789", "", "y", "a@b.co", "z"]
    assert _counts(cells) == (6, 3, {"email": 2, "ssn": 1})


def test_a_column_arrow_cannot_hold_is_still_counted() -> None:
    cells = ["\ud800 SSN 123-45-6789", "a@b.co", "\udfff", "x"]
    assert _counts(cells) == (4, 2, {"email": 1, "ssn": 1})


def test_the_result_and_the_logs_hold_no_cell_text(caplog: pytest.LogCaptureFixture) -> None:
    planted = ["jane.roe@example.com", "219-09-9999", "DE89370400440532013000"]
    with caplog.at_level(logging.DEBUG), warnings.catch_warnings():
        warnings.simplefilter("error")
        scan = count_cells(pd.Series([*planted, "\ud800 219-09-9999"]))
    shown = repr(scan) + caplog.text
    pieces = {value[i : i + 4] for value in planted for i in range(len(value) - 3)}
    assert scan.cells_hit == 4
    assert not [piece for piece in pieces if piece in shown]


_AROUND = ["", " ", ".", ", ", "é", "漢字", "😀", "\u00a0", "\n", "\x00", "(", ")", "-", "a", "1"]
_SOUP = "0123456789" * 3 + "ABDEOabcox" + "@ .-()+_\n" + "é\uff11😀"


def _generated_cells() -> list[str]:
    rng = random.Random(7)

    def digits(n: int) -> str:
        return "".join(rng.choice("0123456789") for _ in range(n))

    cells = []
    for _ in range(400):
        values = [
            f"u{digits(2)}@h{digits(1)}.org",
            f"{rng.randrange(100, 665)}-{rng.randrange(10, 99)}-{rng.randrange(1000, 9999)}",
            _card("4" + digits(5), rng.choice((13, 16, 19))),
            _grouped(_card("5" + str(rng.randrange(1, 6)) + digits(5), 16)),
            _grouped(_card("4" + digits(5), 16)).replace(" ", "-"),
            (lambda c: f"{c[:4]} {c[4:10]} {c[10:]}")(_card("37" + digits(5), 15)),
            _iban("DE", digits(18)),
            _grouped(_iban("GB", "WEST" + digits(14))),
            f"(2{digits(2)}) 5{digits(2)}-{digits(4)}",
            f"2{digits(2)}.5{digits(2)}.{digits(4)}",
            f"+1 2{digits(2)}-5{digits(2)}-{digits(4)}",
        ]
        cells += [rng.choice(_AROUND) + value + rng.choice(_AROUND) for value in values]
        cells.append("".join(rng.choice(_SOUP) for _ in range(rng.randrange(1, 40))))
    return cells


def test_the_fast_first_step_drops_no_matching_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    cells = _generated_cells()
    one_by_one = [_found(cell) for cell in cells]
    together = _counts(cells)
    monkeypatch.setattr(cell_scan, "_could_match", lambda batch: batch)
    assert one_by_one == [_found(cell) for cell in cells]
    assert together == _counts(cells)
    assert set(together[2]) == set(_KINDS) and min(together[2].values()) > 100


_HOSTILE = {
    "local run": "a" * 200_000 + "@",
    "dotted local": "a." * 100_000 + "@",
    "dotted domain": "a@" + "a." * 100_000,
    "many at signs": "a@" * 100_000,
    "digit run": "1" * 200_000 + "-",
    "card groups": "4111 " * 40_000,
    "dashed groups": "123-" * 50_000,
    "iban heads": "DE12 " * 40_000,
    "iban tail": "AB12" + " A" * 100_000,
    "open parens": "(214" * 50_000 + ")555-",
}


@pytest.mark.serial
@pytest.mark.parametrize("cell", _HOSTILE.values(), ids=_HOSTILE.keys())
def test_a_hostile_cell_is_checked_in_bounded_time(cell: str) -> None:
    start = time.perf_counter()
    count_cells(pd.Series([cell]))
    assert time.perf_counter() - start < 20
