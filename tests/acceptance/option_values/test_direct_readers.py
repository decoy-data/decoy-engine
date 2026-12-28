"""The readers of a strategy's own options refuse what plan compile refuses."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine import DecoyError
from decoy_engine.transforms.code_set import CodeSetConfig
from decoy_engine.transforms.geo_generalize import GeoGeneralizeConfig
from decoy_engine.transforms.joint_mask import validate_joint_mask_config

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
