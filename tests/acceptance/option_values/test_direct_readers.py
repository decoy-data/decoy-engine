"""The readers of a strategy's own options refuse what plan compile refuses."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine import DecoyError
from decoy_engine.transforms.code_set import CodeSetConfig
from decoy_engine.transforms.derived import DerivedConfig
from decoy_engine.transforms.derived_aggregate import DerivedAggregateConfig
from decoy_engine.transforms.geo_generalize import GeoGeneralizeConfig
from decoy_engine.transforms.group_key import GroupKeyConfig
from decoy_engine.transforms.grouped_series import GroupedSeriesConfig
from decoy_engine.transforms.joint_mask import validate_joint_mask_config
from decoy_engine.transforms.windowed_date import WindowedDateConfig

MARKER = "zz-Marker-7731"
NEW = "strategy_option_value_invalid"
GEO = {"type": "zip", "cascade": ["zip5", "suppress"]}
CODES = {"code_set": "icd10"}
JOINT = {"columns": ["zip"], "reference": "us_zip5_city_state", "key_by": "id"}


def _refused(read: Any, options: dict[str, Any]) -> str:
    with pytest.raises(DecoyError) as exc:
        read(options)
    assert MARKER not in f"{exc.value} {exc.value!r}"
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    return str(exc.value.code)


@pytest.mark.parametrize("value", [True, False, 0, -5, 1, 1.5, "20000", 20000.0, None, MARKER, [2]])
def test_a_wrong_threshold_is_refused(value: Any) -> None:
    assert _refused(GeoGeneralizeConfig.from_dict, {**GEO, "k_threshold": value}) == NEW


@pytest.mark.parametrize("value", [["zip"], MARKER, None, 1])
def test_a_wrong_geo_type_is_refused(value: Any) -> None:
    code = _refused(GeoGeneralizeConfig.from_dict, {**GEO, "type": value})
    assert code == "geo_generalize_unsupported_type"


def test_a_valid_geo_config_is_read_as_written() -> None:
    assert GeoGeneralizeConfig.from_dict(GEO).k_threshold == 20_000
    assert GeoGeneralizeConfig.from_dict({**GEO, "k_threshold": 2}).k_threshold == 2


@pytest.mark.parametrize("value", ["false", "true", "", 0, 1, [], MARKER])
def test_a_chapter_preserve_that_is_no_boolean_is_refused(value: Any) -> None:
    assert _refused(CodeSetConfig.from_dict, {**CODES, "chapter_preserve": value}) == NEW


@pytest.mark.parametrize(("value", "read"), [(True, True), (False, False), (None, False)])
def test_a_valid_chapter_preserve_is_read(value: Any, read: bool) -> None:
    config = CodeSetConfig.from_dict({**CODES, "chapter_preserve": value})
    assert config.chapter_preserve is read


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ({"columns": ["zip3"], "reference": "us_zip3_population"}, "reference_not_found"),
        ({"reference": MARKER}, "reference_not_found"),
        *(({"reference": v}, "reference_missing") for v in (None, "", [])),
        *(({"key_by": v}, "key_by_missing") for v in (None, "", [])),
        *(({"columns": v}, "columns_missing") for v in (None, False, {}, (), [], "")),
    ],
    ids=str,
)
def test_a_wrong_joint_mask_config_is_refused(changed: dict[str, Any], code: str) -> None:
    assert _refused(validate_joint_mask_config, {**JOINT, **changed}) == f"joint_mask_{code}"


@pytest.mark.parametrize("value", [5, True, [MARKER]])
def test_a_key_by_that_is_no_text_is_refused(value: Any) -> None:
    assert _refused(validate_joint_mask_config, {**JOINT, "key_by": value}) == NEW


@pytest.mark.parametrize("value", [5, True, [MARKER]])
def test_a_reference_that_is_no_text_is_refused(value: Any) -> None:
    assert _refused(validate_joint_mask_config, {**JOINT, "reference": value}) == NEW


def test_an_unknown_code_set_is_reported_before_its_other_options() -> None:
    code = _refused(CodeSetConfig.from_dict, {"code_set": "icd9", "chapter_preserve": "false"})
    assert code == "code_set_corpus_not_found"


def test_a_valid_joint_mask_config_passes() -> None:
    validate_joint_mask_config(dict(JOINT))


SERIES = {"group_by": "g", "order_by": "o"}
DERIVED = {"expression": "a + 1"}


@pytest.mark.parametrize(
    ("read", "options", "code"),
    [
        *(
            (GroupKeyConfig, {"group_by": "g", "length": v}, NEW)
            for v in (16.9, "16", True, None, MARKER)
        ),
        (GroupKeyConfig, {"group_by": "g", "length": 15}, "group_key_length_odd"),
        (GroupKeyConfig, {"group_by": "g", "length": 66}, "group_key_length_out_of_range"),
        (GroupKeyConfig, {"group_by": "g", "prefix": None}, NEW),
        *((GroupKeyConfig, {"group_by": v}, "group_key_group_by_missing") for v in (None, "", 0)),
        (GroupKeyConfig, {"group_by": [MARKER]}, "group_key_missing_group_by_ref"),
        *((GroupedSeriesConfig, {**SERIES, "start": v}, NEW) for v in (1.9, True, None, MARKER)),
        (GroupedSeriesConfig, {**SERIES, "step": 11}, "grouped_series_step_out_of_range"),
        (GroupedSeriesConfig, {**SERIES, "max_step": 0}, "grouped_series_step_out_of_range"),
        (
            GroupedSeriesConfig,
            {**SERIES, "order_by": "g"},
            "grouped_series_group_by_equals_order_by",
        ),
        *((DerivedConfig, {"expression": v}, "derived_expression_missing") for v in (None, "", [])),
        (DerivedConfig, {"expression": True}, NEW),
        (DerivedConfig, {**DERIVED, "bounds": {"max": True}}, "derived_bounds_invalid"),
        (DerivedConfig, {**DERIVED, "bounds": {"max": MARKER}}, "derived_bounds_invalid"),
        (DerivedConfig, {**DERIVED, "bounds": {"min": 2, "max": 1}}, "derived_bounds_inverted"),
        (
            DerivedAggregateConfig,
            {"op": "sum", "column": 7},
            "derived_aggregate_missing_column_ref",
        ),
        (WindowedDateConfig, {"anchor": 7, "max_days": 5}, "windowed_date_missing_anchor_ref"),
    ],
)
def test_a_wrong_value_of_a_computed_strategy_is_refused(
    read: Any, options: dict[str, Any], code: str
) -> None:
    assert _refused(read.from_dict, options) == code


def test_valid_values_of_a_computed_strategy_are_read_as_written() -> None:
    key = GroupKeyConfig.from_dict({"group_by": "g"})
    assert (key.length, key.prefix) == (16, "")
    walk = GroupedSeriesConfig.from_dict({**SERIES, "generator": "monotone_walk"})
    assert (walk.start, walk.step, walk.max_step) == (1, 1, 10)
    assert GroupedSeriesConfig.from_dict({**SERIES, "start": -2}).start == -2
    bounds = DerivedConfig.from_dict({**DERIVED, "bounds": {"min": None, "max": "1e3"}}).bounds
    assert bounds == {"max": 1000.0}
    assert DerivedConfig.from_dict({"expression": 0}).expression == "0"


@pytest.mark.parametrize("value", ["shiped", "Customer:/x", "customer:", ""])
def test_a_corpus_source_that_names_no_source_is_refused(value: str) -> None:
    assert _refused(CodeSetConfig.from_dict, {**CODES, "corpus_source": value}) == NEW
