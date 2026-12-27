"""A fit can give the detectors the text of the file while the statistics read the typed frame.

`detection_text` holds the same columns and rows as the frame. All values are made up.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import pytest

from decoy_engine.profiling import _snapshot_values as sv
from decoy_engine.profiling import distribution_snapshot_document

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
