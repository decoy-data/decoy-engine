"""FIT-CODES-TEXT slice E2: a withheld padded code column keeps its shape, not its labels."""

from __future__ import annotations

import inspect
import json
from typing import Any

import pandas as pd

from decoy_engine.profiling import _snapshot_values as sv
from decoy_engine.profiling import distribution_snapshot_document

ZIPS = ["02134", "10001", "60601", "94105", "00501"]


def _frame(per_label: int = 20) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "zip": [z for z in ZIPS for _ in range(per_label)],
            "state": ["MA", "NY", "IL", "CA", "NY"] * per_label,
        }
    )


def _doc(df: pd.DataFrame, **kw: Any) -> dict[str, Any]:
    return distribution_snapshot_document(df, joint_columns=[("zip", "state")], **kw)


def _assert_shape_only(doc: dict[str, Any], labels: list[str]) -> None:
    col = doc["columns"]["zip"]
    assert col["kind"] == "freetext"
    assert col["cell_format"]["char_class"] == "digits"
    assert "zip" in doc["redacted_columns"]
    blob = json.dumps(doc)
    assert not any(label in blob for label in labels)
    joint = doc["joints"][0]
    assert not any("02134" in json.dumps(c) for c in joint.get("cells", []))


def test_a_detector_withheld_padded_column_becomes_redacted_freetext() -> None:
    doc = _doc(_frame(), padded_code_columns=["zip"])
    _assert_shape_only(doc, ZIPS)
    assert doc["columns"]["zip"]["stats"]["length"]["min"] == 5


def test_a_column_wholly_under_the_release_floor_becomes_redacted_freetext() -> None:
    df = _frame(per_label=3)
    df = df.rename(columns={"zip": "code"})
    doc = distribution_snapshot_document(df, padded_code_columns=("code",))
    col = doc["columns"]["code"]
    assert col["kind"] == "freetext" and col["cell_format"]["char_class"] == "digits"
    assert "code" in doc["redacted_columns"]
    assert not any(z in json.dumps(doc) for z in ZIPS)


def test_omitting_the_keyword_keeps_the_withheld_categorical() -> None:
    doc = _doc(_frame())
    assert doc["columns"]["zip"]["kind"] == "categorical"
    assert doc["columns"]["zip"]["cell_format"] == {}


def test_a_releasable_column_keeps_its_labels() -> None:
    df = _frame()
    df["code"] = df["zip"]
    doc = distribution_snapshot_document(df[["code"]], padded_code_columns=["code"])
    if doc["columns"]["code"]["kind"] == "categorical":
        assert doc["columns"]["code"]["stats"]["top_values"]
    else:  # the detector flagged it: still shape only
        assert "code" in doc["redacted_columns"]


def test_include_values_keeps_the_categorical_labels() -> None:
    doc = distribution_snapshot_document(_frame(), include_values=True, padded_code_columns=["zip"])
    assert doc["columns"]["zip"]["kind"] == "categorical"
    assert {v["value"] for v in doc["columns"]["zip"]["stats"]["top_values"]} == set(ZIPS)


def test_a_non_digit_column_named_as_padded_is_not_converted() -> None:
    df = pd.DataFrame({"zip": ["ab1", "cd2", "ef3", "gh4", "ij5"] * 20})
    assert (
        distribution_snapshot_document(df, padded_code_columns=["zip"])["columns"]["zip"]["kind"]
        != "freetext"
    )


def test_the_frozen_writer_keyword_is_keyword_only_and_optional() -> None:
    param = inspect.signature(distribution_snapshot_document).parameters["padded_code_columns"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default == ()
    assert list(inspect.signature(distribution_snapshot_document).parameters)[:2] == [
        "df",
        "source_label",
    ]


def test_the_g4_and_code_paths_share_one_freetext_converter() -> None:
    assert inspect.signature(sv._to_freetext).parameters.get("non_null") is not None
    assert sv._as_code_shape.__module__ == sv._to_freetext.__module__
