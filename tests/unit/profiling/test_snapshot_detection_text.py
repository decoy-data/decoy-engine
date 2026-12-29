"""A fit can give the detectors the text of the file while the statistics read the typed frame.

`detection_text` holds the same columns and rows as the frame. All values are made up.
"""

from __future__ import annotations

import io
import json
import warnings
from typing import Any

import pandas as pd
import pytest

from decoy_engine.profiling import _snapshot_values as sv
from decoy_engine.profiling import distribution_snapshot_document
from decoy_engine.profiling.eval.corpus import build_extended_fixtures, build_ood_fixtures

ROWS = 400
TEXT = pd.DataFrame(
    {
        "ssn": [f"0{12345000 + 11 * (i % 20)}" for i in range(ROWS)],
        "born": [f"19800{101 + i % 20}" for i in range(ROWS)],
        "price": [f"{30000 + 10 * (i % 20)}.00" for i in range(ROWS)],
        "city": [["Ayr", "Bath", "Cork"][i % 3] for i in range(ROWS)],
    }
)
TYPED = pd.DataFrame(
    {
        "ssn": TEXT["ssn"].astype("int64"),
        "born": pd.to_datetime(TEXT["born"], format="%Y%m%d"),
        "price": TEXT["price"].astype("float64"),
        "city": TEXT["city"],
    }
)


def _kinds(doc: dict[str, Any]) -> dict[str, str]:
    return {name: col["kind"] for name, col in doc["columns"].items()}


def test_the_text_decides_what_is_withheld_and_the_frame_gives_the_statistics() -> None:
    plain = distribution_snapshot_document(TYPED)
    doc = distribution_snapshot_document(TYPED, detection_text=TEXT)
    assert plain["redacted_columns"] == ["born", "price"]
    assert doc["redacted_columns"] == ["ssn", "born"]
    assert _kinds(doc) == _kinds(plain)
    held = json.dumps(doc["columns"]["ssn"]) + json.dumps(doc["columns"]["born"])
    assert [v for v in TEXT["ssn"].unique() if v.lstrip("0") in held] == []
    raw = distribution_snapshot_document(TYPED, detection_text=TEXT, include_values=True)
    full = distribution_snapshot_document(TYPED, include_values=True)
    assert raw["columns"] == full["columns"]
    assert raw["redacted_columns"] == ["ssn", "born"]


def test_an_empty_cell_in_a_number_column_gives_no_warning() -> None:
    """A library warning reaches the terminal of a person who runs `decoy fit`."""
    text = pd.DataFrame({"price": ["1.50", None, "30387.00", "2"] * 20})
    typed = pd.DataFrame({"price": text["price"].astype("float64")})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        doc = distribution_snapshot_document(typed, detection_text=text)
    assert doc["columns"]["price"]["null_count"] == 20


def test_the_column_order_and_index_of_the_text_do_not_matter() -> None:
    moved = TEXT[list(reversed(TEXT.columns))].set_axis(range(5, ROWS + 5), axis=0)
    assert distribution_snapshot_document(
        TYPED, detection_text=moved
    ) == distribution_snapshot_document(TYPED, detection_text=TEXT)


def test_an_empty_cell_and_a_row_cap_are_read_in_both_frames() -> None:
    typed, text = TYPED.copy(), TEXT.copy()
    typed["ssn"] = typed["ssn"].astype("float64")
    typed.loc[7, "ssn"] = None
    text.loc[7, "ssn"] = None
    doc = distribution_snapshot_document(typed, detection_text=text, profile_row_cap=50)
    assert doc["redacted_columns"] == ["ssn", "born"]


_BAD: dict[str, tuple[pd.DataFrame, str]] = {
    "a missing column": (TEXT.drop(columns="ssn"), "same columns"),
    "another column": (TEXT.rename(columns={"ssn": "CANARY"}), "same columns"),
    "a repeated column": (TEXT[["ssn", *TEXT.columns]], "same columns"),
    "fewer rows": (TEXT.head(ROWS - 1), "same number of rows"),
    "no text for a cell": (TEXT.assign(ssn=None), "no text for a filled cell"),
}


@pytest.mark.parametrize("label", list(_BAD))
def test_text_that_does_not_match_the_frame_is_refused(label: str) -> None:
    text, words = _BAD[label]
    with pytest.raises(ValueError, match=words) as info:
        distribution_snapshot_document(TYPED, detection_text=text)
    assert "CANARY" not in str(info.value) and "ssn" not in str(info.value)


def test_text_that_is_no_frame_is_refused() -> None:
    with pytest.raises(TypeError, match="detection_text must be a DataFrame"):
        distribution_snapshot_document(TYPED, detection_text={"ssn": []})  # type: ignore[arg-type]


def test_the_detectors_run_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[pd.DataFrame | None] = []
    real = sv.profile_columns

    def spy(frame: pd.DataFrame, *args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs["text"])
        return real(frame, *args, **kwargs)

    monkeypatch.setattr(sv, "profile_columns", spy)
    distribution_snapshot_document(TYPED, detection_text=TEXT)
    assert len(calls) == 1 and calls[0] is not None


def test_a_date_only_the_typed_read_knows_is_withheld() -> None:
    days = [f"{1 + i % 20:02d} January 1980" for i in range(ROWS)]
    text = pd.DataFrame({"event": days})
    typed = pd.DataFrame({"event": pd.to_datetime(text["event"], format="%d %B %Y")})
    assert distribution_snapshot_document(text)["redacted_columns"] == []
    assert distribution_snapshot_document(typed)["redacted_columns"] == ["event"]
    doc = distribution_snapshot_document(typed, detection_text=text)
    assert doc["redacted_columns"] == ["event"]


@pytest.mark.parametrize(
    ("form", "withheld"),
    [("+{}", True), ("{}", True), ("{}.0", True), ("{}.00", False), ("{}.000000", False)],
)
def test_only_a_number_written_with_decimals_is_kept_by_its_text(form: str, withheld: bool) -> None:
    """Every form reads as the same number. Two or more written decimals say it is an amount."""
    text = pd.DataFrame({"total": [form.format(30000 + 10 * (i % 20)) for i in range(ROWS)]})
    typed = pd.DataFrame({"total": text["total"].astype("float64")})
    assert distribution_snapshot_document(typed)["redacted_columns"] == ["total"]
    doc = distribution_snapshot_document(typed, detection_text=text)
    assert doc["redacted_columns"] == (["total"] if withheld else [])


@pytest.mark.parametrize("missing", ["NA", "nan", "", "none given"])
def test_the_text_of_an_empty_typed_cell_does_not_count(missing: str) -> None:
    # 45 of 100 filled cells match; the text of the empty ones would move the rate over or under.
    codes = [str(30000 + i % 9) if i % 20 < 9 else str(i % 9) for i in range(ROWS)]
    empty = [i % 2 == 0 for i in range(ROWS)]
    typed = pd.DataFrame({"total": pd.Series(codes).astype("float64").mask(pd.Series(empty))})
    text = pd.DataFrame({"total": [missing if e else c for c, e in zip(codes, empty, strict=True)]})
    other = pd.DataFrame({"total": [None if e else c for c, e in zip(codes, empty, strict=True)]})
    zips = pd.DataFrame({"total": ["30001" if e else c for c, e in zip(codes, empty, strict=True)]})
    expected = distribution_snapshot_document(typed, detection_text=other)
    assert distribution_snapshot_document(typed, detection_text=text) == expected
    assert distribution_snapshot_document(typed, detection_text=zips) == expected


def test_text_only_adds_withheld_columns_over_the_detection_corpus() -> None:
    fixtures = [*build_extended_fixtures()[::12], *build_ood_fixtures()]
    checked = 0
    for fixture in fixtures:
        written = fixture.df.to_csv(index=False)
        typed = pd.read_csv(io.StringIO(written))
        text = pd.read_csv(io.StringIO(written), dtype=str)
        alone = set(distribution_snapshot_document(typed)["redacted_columns"])
        both = set(distribution_snapshot_document(typed, detection_text=text)["redacted_columns"])
        assert alone <= both, fixture.name
        checked += len(alone)
    assert checked > 100
