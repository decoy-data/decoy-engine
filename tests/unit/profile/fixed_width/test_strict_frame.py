"""Fixed-width framing: a non-space outside the declared columns is refused, and lines of
different length are counted for one warning. `exact_record_width` unset turns both on, `true`
adds the exact length, `false` turns both off."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.errors import (
    FixedWidthBytePositionsError,
    FixedWidthParseError,
    FixedWidthRecordOverlongError,
)
from decoy_engine.profile._fixed_width_reader import read_fixed_width
from decoy_engine.profile._lazy_fixed_width import FixedWidthLazySource
from decoy_engine.profile._readers import FixedWidthFileSource
from decoy_engine.profile._types import LineSpread, spread_scope
from tests.unit.test_v2_fixed_width_source import _SENTINEL, _assert_sentinel_unreachable

# Column a is 0..3, position 4 is a gap, column b is 5..7. The layout is 8 characters wide.
COLUMNS = [{"name": "a", "start": 0, "width": 4}, {"name": "b", "start": 5, "width": 3}]
GOOD = b"abcd xyz"


def _layout(exact: bool | None = None) -> dict[str, Any]:
    return (
        {"columns": COLUMNS} if exact is None else {"columns": COLUMNS, "exact_record_width": exact}
    )


def _file(tmp_path: Path, *lines: bytes) -> Path:
    path = tmp_path / "f.dat"
    path.write_bytes(b"\n".join(lines) + b"\n")
    return path


def test_a_letter_in_a_gap_is_refused_without_the_letter(tmp_path: Path) -> None:
    path = _file(tmp_path, GOOD, b"abcd" + _SENTINEL.encode() + b"xyz")
    with pytest.raises(FixedWidthParseError) as info:
        read_fixed_width(path, _layout())
    assert info.value.code == reasons.runtime.FIXED_WIDTH_OUTSIDE_COLUMNS_NOT_BLANK
    assert "line 2" in str(info.value) and "position 4" in str(info.value)
    _assert_sentinel_unreachable(info.value)


def test_a_letter_past_the_last_column_is_refused(tmp_path: Path) -> None:
    path = _file(tmp_path, GOOD, GOOD + b"Q")
    with pytest.raises(FixedWidthParseError) as info:
        read_fixed_width(path, _layout())
    assert info.value.code == reasons.runtime.FIXED_WIDTH_OUTSIDE_COLUMNS_NOT_BLANK
    assert "line 2" in str(info.value) and "position 8" in str(info.value)


def test_spaces_past_the_last_column_on_every_line_are_read(tmp_path: Path) -> None:
    frame = read_fixed_width(_file(tmp_path, GOOD + b"   ", GOOD + b"   "), _layout())
    assert frame["b"].tolist() == ["xyz", "xyz"]


@pytest.mark.parametrize("exact", [False])
def test_false_turns_both_checks_off(tmp_path: Path, exact: bool) -> None:
    path = _file(tmp_path, GOOD, b"abcdQxyzQQ")
    with spread_scope() as seen:
        frame = FixedWidthFileSource(path, _layout(exact), table="t").to_frame()
    assert frame["b"].tolist() == ["xyz", "xyz"]
    assert seen == {}


def test_true_also_refuses_an_over_length_line_of_spaces(tmp_path: Path) -> None:
    with pytest.raises(FixedWidthRecordOverlongError):
        read_fixed_width(_file(tmp_path, GOOD, GOOD + b" "), _layout(True))


def test_true_still_refuses_a_letter_in_a_gap(tmp_path: Path) -> None:
    with pytest.raises(FixedWidthParseError) as info:
        read_fixed_width(_file(tmp_path, b"abcdQxyz"), _layout(True))
    assert info.value.code == reasons.runtime.FIXED_WIDTH_OUTSIDE_COLUMNS_NOT_BLANK


def test_a_short_line_is_refused_in_every_mode(tmp_path: Path) -> None:
    for exact in (None, True, False):
        with pytest.raises(FixedWidthParseError):
            read_fixed_width(_file(tmp_path, GOOD, b"abcd xy"), _layout(exact))


# Lines 2 and 4 are longer than line 1 by spaces: two lines differ, the first is line 2.
UNEVEN = (GOOD, GOOD + b"  ", GOOD, GOOD + b" ")
SPREAD = LineSpread(rows=2, first_line=2)


def _descriptor(path: Path) -> dict[str, Any]:
    return {"type": "file", "format": "fixed_width", "path": str(path), "layout": _layout()}


def test_a_whole_read_counts_the_lines_that_differ_from_the_first(tmp_path: Path) -> None:
    with spread_scope() as seen:
        FixedWidthFileSource(_file(tmp_path, *UNEVEN), _layout(), table="t").to_frame()
    assert seen == {"t": SPREAD}


def test_a_lazy_read_and_its_count_pass_give_the_same_numbers_once(tmp_path: Path) -> None:
    source = FixedWidthLazySource.from_descriptor(_descriptor(_file(tmp_path, *UNEVEN)), table="t")
    with spread_scope() as seen:
        assert source.num_rows == 4
        assert seen == {"t": SPREAD}
        table = source.to_table()
        assert table.num_rows == 4
    assert seen == {"t": SPREAD}


def test_a_count_read_gives_the_same_numbers(tmp_path: Path) -> None:
    with spread_scope() as seen:
        count = FixedWidthFileSource(_file(tmp_path, *UNEVEN), _layout(), table="t").row_count()
    assert count.value == 4
    assert seen == {"t": SPREAD}


def test_a_lazy_read_in_small_batches_gives_the_same_numbers(tmp_path: Path) -> None:
    source = FixedWidthLazySource.from_descriptor(_descriptor(_file(tmp_path, *UNEVEN)), table="t")
    with spread_scope() as seen:
        assert sum(b.num_rows for b in source.iter_batches(1)) == 4
    assert seen == {"t": SPREAD}


def test_a_capped_sample_read_records_nothing(tmp_path: Path) -> None:
    with spread_scope() as seen:
        FixedWidthFileSource(_file(tmp_path, *UNEVEN), _layout(), table="t").sample_frame(3)
    assert seen == {}


def test_equal_lines_record_nothing(tmp_path: Path) -> None:
    with spread_scope() as seen:
        FixedWidthFileSource(_file(tmp_path, GOOD, GOOD), _layout(), table="t").to_frame()
    assert seen == {}


def test_blank_lines_and_crlf_do_not_count_as_different(tmp_path: Path) -> None:
    path = tmp_path / "f.dat"
    path.write_bytes(GOOD + b"\r\n\r\n" + GOOD + b"\n\n" + GOOD)
    with spread_scope() as seen:
        FixedWidthFileSource(path, _layout(), table="t").to_frame()
    assert seen == {}


def test_a_read_outside_a_run_scope_records_nothing_and_does_not_fail(tmp_path: Path) -> None:
    frame = read_fixed_width(_file(tmp_path, *UNEVEN), _layout())
    assert len(frame) == 4


def test_a_line_shorter_than_the_first_but_as_long_as_the_layout_counts_too(tmp_path: Path) -> None:
    path = _file(tmp_path, GOOD + b"  ", GOOD, GOOD + b"  ")
    with spread_scope() as seen:
        FixedWidthFileSource(path, _layout(), table="t").to_frame()
    assert seen == {"t": LineSpread(rows=1, first_line=2)}


ONE = {"columns": [{"name": "a", "start": 0, "width": 1}]}


def test_crlf_and_an_unterminated_last_line_are_read(tmp_path: Path) -> None:
    path = tmp_path / "f.dat"
    path.write_bytes(b"A\r\nB\nC")
    assert read_fixed_width(path, ONE)["a"].tolist() == ["A", "B", "C"]


@pytest.mark.parametrize("exact", [None, True])
def test_an_extra_carriage_return_is_text_outside_the_columns(tmp_path: Path, exact: bool) -> None:
    path = tmp_path / "f.dat"
    path.write_bytes(b"A\r\nB\r\r\n")
    layout = ONE if exact is None else {**ONE, "exact_record_width": exact}
    with pytest.raises(FixedWidthParseError) as info:
        read_fixed_width(path, layout)
    assert "line 2" in str(info.value)


def test_a_last_line_that_ends_in_a_lone_carriage_return_keeps_it(tmp_path: Path) -> None:
    path = tmp_path / "f.dat"
    path.write_bytes(b"A\nB\r")
    with pytest.raises(FixedWidthParseError):
        read_fixed_width(path, ONE)
    assert read_fixed_width(path, {**ONE, "exact_record_width": False})["a"].tolist() == ["A", "B"]


# Layout: a (0,1) and b (1,3), four characters wide.
CHARS = {"columns": [{"name": "a", "start": 0, "width": 1}, {"name": "b", "start": 1, "width": 3}]}
# "é" is two bytes. Both lines are 5 bytes long, 4 and 5 characters (the 5th is a space).
BYTE_FILE = ("éxyz\nabcd \n").encode()


def _byte_file(tmp_path: Path, payload: bytes = BYTE_FILE) -> Path:
    path = tmp_path / "f.dat"
    path.write_bytes(payload)
    return path


def test_a_file_written_by_byte_positions_is_refused_with_a_line_number(tmp_path: Path) -> None:
    with pytest.raises(FixedWidthBytePositionsError) as info:
        read_fixed_width(_byte_file(tmp_path), CHARS)
    assert info.value.code == reasons.runtime.FIXED_WIDTH_BYTE_POSITIONS
    assert "line 2" in str(info.value) and "é" not in str(info.value)
    assert "characters" in str(info.value)


def test_the_count_and_the_lazy_read_refuse_the_same_file(tmp_path: Path) -> None:
    path = _byte_file(tmp_path)
    with pytest.raises(FixedWidthBytePositionsError):
        FixedWidthFileSource(path, CHARS, table="t").row_count()
    lazy = FixedWidthLazySource.from_descriptor(
        {"type": "file", "format": "fixed_width", "path": str(path), "layout": CHARS}, table="t"
    )
    with pytest.raises(FixedWidthBytePositionsError):
        _ = lazy.num_rows


def test_false_turns_the_byte_position_check_off(tmp_path: Path) -> None:
    frame = read_fixed_width(_byte_file(tmp_path), {**CHARS, "exact_record_width": False})
    assert len(frame) == 2


@pytest.mark.parametrize(
    "payload",
    [
        "éxyz\n".encode(),  # one line
        b"abcd\nabcd \n",  # plain ASCII: bytes are characters
        "éxyz\nabcd\n".encode(),  # bytes differ, so the length warning is the only word
        "éxyz\nabcd \nabcd  \n".encode(),  # three byte lengths
    ],
)
def test_other_files_are_not_refused_as_byte_written(tmp_path: Path, payload: bytes) -> None:
    assert len(read_fixed_width(_byte_file(tmp_path, payload), CHARS)) >= 1


def test_a_short_line_that_would_fit_in_bytes_names_the_byte_layout(tmp_path: Path) -> None:
    layout = {"columns": [{"name": "a", "start": 0, "width": 3}]}
    with pytest.raises(FixedWidthParseError) as info:
        read_fixed_width(_byte_file(tmp_path, "éx\n".encode()), layout)  # 2 characters, 3 bytes
    assert "written by byte positions" in str(info.value) and "é" not in str(info.value)
    with pytest.raises(FixedWidthParseError) as plain:
        read_fixed_width(_byte_file(tmp_path, b"ab\n"), layout)
    assert "byte positions" not in str(plain.value)
    with pytest.raises(FixedWidthParseError) as too_short:
        read_fixed_width(_byte_file(tmp_path, "é\n".encode()), layout)  # 1 character, 2 bytes
    assert "byte positions" not in str(too_short.value)


BOM = b"\xef\xbb\xbf"
# Width 2. With the mark removed both lines are 3 bytes long, of 2 and 3 characters.
TWO = {"columns": [{"name": "a", "start": 0, "width": 2}]}


def test_a_byte_order_mark_is_removed_before_the_first_line_is_measured(tmp_path: Path) -> None:
    path = _byte_file(tmp_path, BOM + "é \nab \n".encode())
    with pytest.raises(FixedWidthBytePositionsError):
        read_fixed_width(path, TWO)
    lazy = FixedWidthLazySource.from_descriptor(
        {"type": "file", "format": "fixed_width", "path": str(path), "layout": TWO}, table="t"
    )
    with pytest.raises(FixedWidthBytePositionsError):
        _ = lazy.num_rows
    with pytest.raises(FixedWidthBytePositionsError):
        FixedWidthFileSource(path, TWO, table="t").row_count()


def test_a_byte_order_mark_is_not_part_of_the_first_field(tmp_path: Path) -> None:
    path = _byte_file(tmp_path, BOM + b"ab\ncd\n")
    assert read_fixed_width(path, TWO)["a"].tolist() == ["ab", "cd"]
    sample = FixedWidthFileSource(path, TWO, table="t").sample_frame(1)
    assert sample["a"].tolist() == ["ab"]
    lazy = FixedWidthLazySource.from_descriptor(
        {"type": "file", "format": "fixed_width", "path": str(path), "layout": TWO}, table="t"
    )
    assert lazy.to_table().column("a").to_pylist() == ["ab", "cd"]


def test_only_one_byte_order_mark_is_removed(tmp_path: Path) -> None:
    path = _byte_file(tmp_path, BOM + BOM + b"ab\n")
    frame = read_fixed_width(path, {**TWO, "exact_record_width": False})
    assert frame["a"].tolist() == ["\ufeffa"]
