"""T2: reading a cell as an address and writing one back."""

from __future__ import annotations

import numpy as np
import pytest

from decoy_engine.execution._strategies._ip_prefix._address import (
    NOT_AN_ADDRESS,
    Address,
    read_address,
    write_address,
)

_V4 = Address(4, 0xC6336417)  # 198.51.100.23
_V6 = Address(6, 0x20010DB8_00000000_00000000_00000001)

# (cell, the address it holds, the canonical text)
ADDRESSES = [
    ("198.51.100.23", _V4, "198.51.100.23"),
    ("::ffff:198.51.100.23", _V4, "198.51.100.23"),
    ("::FFFF:c633:6417", _V4, "198.51.100.23"),
    ("0:0:0:0:0:ffff:c633:6417", _V4, "198.51.100.23"),
    ("2001:DB8::1", _V6, "2001:db8::1"),
    ("2001:db8:0:0:0:0:0:1", _V6, "2001:db8::1"),
    ("2001:0db8::0001", _V6, "2001:db8::1"),
    ("10.0.0.1", Address(4, 0x0A000001), "10.0.0.1"),
    ("127.0.0.1", Address(4, 0x7F000001), "127.0.0.1"),
    ("169.254.1.1", Address(4, 0xA9FE0101), "169.254.1.1"),
    ("224.0.0.251", Address(4, 0xE00000FB), "224.0.0.251"),
    ("192.0.2.1", Address(4, 0xC0000201), "192.0.2.1"),
    ("255.255.255.255", Address(4, 0xFFFFFFFF), "255.255.255.255"),
    ("0.0.0.0", Address(4, 0), "0.0.0.0"),  # noqa: S104
    ("::", Address(6, 0), "::"),
    ("::1", Address(6, 1), "::1"),
    ("64:ff9b::198.51.100.23", Address(6, 0x0064FF9B << 96 | 0xC6336417), "64:ff9b::c633:6417"),
    ("::198.51.100.23", Address(6, 0xC6336417), "::c633:6417"),
    (
        "2002:c633:6417::1",
        Address(6, 0x2002C633_6417 << 80 | 1),
        "2002:c633:6417::1",
    ),
    (
        "2001:0:c633:6417::1",
        Address(6, 0x20010000_C6336417 << 64 | 1),
        "2001:0:c633:6417::1",
    ),
    (np.str_("198.51.100.23"), _V4, "198.51.100.23"),
]

NOT_ADDRESSES = [
    "198.051.100.23",
    "01.2.3.4",
    " 198.51.100.23",
    "198.51.100.23 ",
    "198.51. 100.23",
    "198.51.100.23\n",
    "fe80::1%eth0",
    "fe80::1%25en0",
    "198.51.100.0/24",
    "198.51.100.23:443",
    "[2001:db8::1]:443",
    "[2001:db8::1]",
    "3325256727",
    "0xC6.0x33.0x64.0x17",
    "198.51.100",
    "\uff11\uff19\uff18.51.100.23",
    "198.51.100.\u0662\u0663",
    "198.51.100.23\u00e9",
    "198.51.100.256",
    "2001:db8::00001",
    "1::2::3",
    "0000:0000:0000:0000:0000:ffff:198.051.100.230",
    "1" * 46,
    "198.51.100.23, 203.0.113.9",
    "example.com",
    "-",
    "",
]


@pytest.mark.parametrize(("cell", "address", "text"), ADDRESSES, ids=repr)
def test_an_address_cell_reads_as_its_number_and_writes_canonically(
    cell: str, address: Address, text: str
) -> None:
    assert read_address(cell) == address
    assert write_address(address) == text
    assert read_address(text) == address


@pytest.mark.parametrize("cell", NOT_ADDRESSES, ids=repr)
def test_a_cell_that_is_not_an_address_reads_as_none(cell: str) -> None:
    assert read_address(cell) is None


@pytest.mark.parametrize("cell", [None, 3325256727, b"\xc6\x33\x64\x17", 1.5, True], ids=repr)
def test_a_cell_that_is_not_text_reads_as_none(cell: object) -> None:
    assert read_address(cell) is None


def test_the_longest_text_form_is_read() -> None:
    cell = "0000:0000:0000:0000:0000:ffff:255.255.255.255"
    assert len(cell) == 45
    assert read_address(cell) == Address(4, 0xFFFFFFFF)


def test_an_ipv6_value_in_the_mapped_block_is_written_in_hexadecimal_fields() -> None:
    assert write_address(Address(6, 0xFFFFC6336417)) == "::ffff:c633:6417"


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0x20010DB8_00000000_00010000_00000001, "2001:db8::1:0:0:1"),  # first run on a tie
        (0x20010DB8_00000001_00000000_00000001, "2001:db8:0:1::1"),  # the longest run
        (0x20010DB8_00000001_00010001_00010001, "2001:db8:0:1:1:1:1:1"),  # one zero field stays
    ],
)
def test_the_zero_run_of_rfc_5952(value: int, text: str) -> None:
    assert write_address(Address(6, value)) == text


def test_the_text_of_a_cell_that_is_not_an_address_is_an_address() -> None:
    assert write_address(read_address(NOT_AN_ADDRESS)) == NOT_AN_ADDRESS
