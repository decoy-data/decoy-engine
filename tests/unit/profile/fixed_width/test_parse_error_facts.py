"""A fixed-width parse error has a registered code and says where, without the line's content."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import read_fixed_width, reasons
from decoy_engine.errors import FixedWidthParseError
from decoy_engine.profile._lazy_fixed_width import FixedWidthLazySource
from decoy_engine.profile._readers import build_profile_source
from decoy_engine.reason_adapter import reason_from_exception

LAYOUT = {
    "columns": [
        {"name": "id", "start": 0, "width": 4, "type": "int"},
        {"name": "word", "start": 4, "width": 8, "type": "str"},
    ]
}
GOOD = "1   abcdefgh\n"
SECRET = "Zq9secret"
BAD = {
    "short": (f"2   {SECRET[:6]}\n", {"expected_length": 12, "found_length": 10}),
    "cast": (f"{SECRET[:4]}abcdefgh\n", {"column": "id"}),
}


def _file(tmp_path: Path, bad: str) -> Path:
    path = tmp_path / "t.txt"
    path.write_text(GOOD + bad, encoding="utf-8")
    return path


def _descriptor(path: Path) -> dict[str, Any]:
    return {"type": "file", "format": "fixed_width", "path": str(path), "layout": LAYOUT}


def _profile(path: Path) -> Any:
    return build_profile_source(_descriptor(path), field_key="sources.people.path", table="people")


def _lazy(path: Path) -> Any:
    return FixedWidthLazySource.from_descriptor(_descriptor(path), table="people")


READS = {
    "profile_full": lambda p: _profile(p).to_frame(),
    "profile_sample": lambda p: _profile(p).sample_frame(10),
    "lazy_full": lambda p: _lazy(p).to_table(),
    "lazy_batches": lambda p: list(_lazy(p).iter_batches(1)),
}


def _refusal(read: Any, path: Path) -> FixedWidthParseError:
    with pytest.raises(FixedWidthParseError) as caught:
        read(path)
    return caught.value


@pytest.mark.parametrize("kind", sorted(BAD))
@pytest.mark.parametrize("read", sorted(READS))
def test_the_error_says_table_line_and_lengths(tmp_path: Path, read: str, kind: str) -> None:
    bad, facts = BAD[kind]
    error = _refusal(READS[read], _file(tmp_path, bad))
    assert error.code == reasons.runtime.FIXED_WIDTH_PARSE_ERROR
    assert reason_from_exception(error).code == "fixed_width_parse_error"
    assert (error.table, error.line) == ("people", 2)
    for name, value in facts.items():
        assert getattr(error, name) == value
    text = str(error)
    assert text.startswith("table people: ") and "line 2" in text and "Fix " in text
    assert SECRET[:4] not in text


def test_a_short_line_counted_but_not_cast_names_its_table(tmp_path: Path) -> None:
    error = _refusal(lambda p: _lazy(p).num_rows, _file(tmp_path, BAD["short"][0]))
    assert (error.table, error.line, error.found_length) == ("people", 2, 10)


def test_a_read_of_a_bare_path_names_no_table(tmp_path: Path) -> None:
    error = _refusal(lambda p: read_fixed_width(p, LAYOUT), _file(tmp_path, BAD["short"][0]))
    assert error.table is None and error.line == 2
    assert "table " not in str(error)


def test_the_sample_is_read_with_sample_rows_by_keyword(tmp_path: Path) -> None:
    frame = _profile(_file(tmp_path, "")).sample_frame(sample_rows=1)
    assert list(frame["word"]) == ["abcdefgh"]


def test_the_builder_table_is_named_without_a_config_position(tmp_path: Path) -> None:
    path = _file(tmp_path, BAD["short"][0])
    source = build_profile_source(_descriptor(path), table="people")
    assert _refusal(lambda _: source.to_frame(), path).table == "people"


def test_an_integer_beyond_64_bits_names_its_column(tmp_path: Path) -> None:
    path = tmp_path / "big.txt"
    path.write_text("9" * 20 + "\n", encoding="utf-8")
    layout = {"columns": [{"name": "id", "start": 0, "width": 20, "type": "int"}]}
    source = FixedWidthLazySource.from_descriptor(
        {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout},
        table="people",
    )
    error = _refusal(lambda _: source.to_table(), path)
    assert (error.table, error.column) == ("people", "id")
    assert "9999" not in str(error)


def test_a_file_name_does_not_choose_the_kind_of_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("[overlong] input.txt").write_text(BAD["short"][0], encoding="utf-8")
    error = _refusal(lambda p: read_fixed_width(p, LAYOUT), Path("[overlong] input.txt"))
    assert error.code == reasons.runtime.FIXED_WIDTH_PARSE_ERROR
    assert (error.found_length, error.expected_length) == (10, 12)
