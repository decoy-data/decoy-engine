"""The text option rule: which `text_redact` and `text_mask` option keys and values are accepted."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.detection.detectors import SPAN_DETECTOR_IDS
from decoy_engine.transforms.text_options import (
    NER_ENTITY_IDS,
    TEXT_MASK_OPTION_KEYS,
    TEXT_REDACT_OPTION_KEYS,
    OptionFault,
    OptionFinding,
    text_mask_option_finding,
    text_redact_option_finding,
)

F = OptionFault

ACCEPTED = [
    None,
    {},
    {"token": "<X>"},
    {"token": ""},
    {"label_token": True},
    {"label_token": False},
    {"detectors": None},
    {"detectors": []},
    {"detectors": ["email", "ssn"]},
    {"detectors": ("email",)},
    {"ner": None},
    {"ner": True},
    {"ner": False},
    {"ner": {"model": "en_core_web_md"}},
    {"ner": {"model": None, "entities": None}},
    {"ner": {"entities": []}},
    {"ner": {"entities": ["person_name", "location"]}},
]

REFUSED = [
    (5, OptionFinding(F.NOT_A_MAPPING)),
    ({"tokn": "X"}, OptionFinding(F.UNKNOWN_KEY)),
    ({"ner_model": "en_core_web_md"}, OptionFinding(F.UNKNOWN_KEY)),
    ({5: "X"}, OptionFinding(F.UNKNOWN_KEY)),
    ({"token": 5}, OptionFinding(F.WRONG_TYPE, "token")),
    ({"token": None}, OptionFinding(F.WRONG_TYPE, "token")),
    ({"token": True}, OptionFinding(F.WRONG_TYPE, "token")),
    ({"token": ["x"]}, OptionFinding(F.WRONG_TYPE, "token")),
    ({"label_token": "false"}, OptionFinding(F.WRONG_TYPE, "label_token")),
    ({"label_token": 1}, OptionFinding(F.WRONG_TYPE, "label_token")),
    ({"label_token": None}, OptionFinding(F.WRONG_TYPE, "label_token")),
    ({"detectors": "email"}, OptionFinding(F.WRONG_TYPE, "detectors")),
    ({"detectors": 3}, OptionFinding(F.WRONG_TYPE, "detectors")),
    ({"detectors": {"email": True}}, OptionFinding(F.WRONG_TYPE, "detectors")),
    ({"detectors": ["email", 5]}, OptionFinding(F.WRONG_TYPE, "detectors", None, 1)),
    ({"detectors": [["email"]]}, OptionFinding(F.WRONG_TYPE, "detectors", None, 0)),
    ({"detectors": ["emial"]}, OptionFinding(F.UNKNOWN_ID, "detectors", None, 0)),
    ({"detectors": ["email", "EMAIL"]}, OptionFinding(F.UNKNOWN_ID, "detectors", None, 1)),
    ({"detectors": ["person_name"]}, OptionFinding(F.UNKNOWN_ID, "detectors", None, 0)),
    ({"ner": "yes"}, OptionFinding(F.WRONG_TYPE, "ner")),
    ({"ner": 1}, OptionFinding(F.WRONG_TYPE, "ner")),
    ({"ner": {}}, OptionFinding(F.EMPTY, "ner")),
    ({"ner": {"modle": "m"}}, OptionFinding(F.UNKNOWN_KEY, "ner")),
    ({"ner": {"model": 5}}, OptionFinding(F.WRONG_TYPE, "ner", "model")),
    ({"ner": {"entities": "person_name"}}, OptionFinding(F.WRONG_TYPE, "ner", "entities")),
    ({"ner": {"entities": ["PERSON"]}}, OptionFinding(F.UNKNOWN_ID, "ner", "entities", 0)),
    ({"ner": {"entities": ["location", 5]}}, OptionFinding(F.WRONG_TYPE, "ner", "entities", 1)),
]


@pytest.mark.parametrize("options", ACCEPTED, ids=repr)
def test_an_accepted_config_has_no_finding(options: Any) -> None:
    assert text_redact_option_finding(options) is None


@pytest.mark.parametrize(("options", "finding"), REFUSED, ids=lambda v: repr(v)[:60])
def test_a_refused_config_names_the_fault_and_the_place(
    options: Any, finding: OptionFinding
) -> None:
    assert text_redact_option_finding(options) == finding


def test_a_finding_holds_no_value_and_no_written_key() -> None:
    canary = "sk-live-canary-0123456789"
    for options in (
        {"token": [canary]},
        {"detectors": [canary]},
        {"detectors": canary},
        {canary: 1},
        {"ner": {canary: 1}},
        {"ner": {"entities": [canary]}},
        {"ner": canary},
    ):
        found = text_redact_option_finding(options)
        assert found is not None
        assert canary not in repr(found)


_OTHER = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=False),
    st.text(max_size=8),
    st.lists(st.integers(), max_size=2),
    st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
)
_ACCEPTS = {
    "token": lambda v: type(v) is str,
    "label_token": lambda v: type(v) is bool,
    "detectors": lambda v: (
        v is None or (type(v) is list and all(i in SPAN_DETECTOR_IDS for i in v))
    ),
    "ner": lambda v: v is None or type(v) is bool,
}


@pytest.mark.parametrize("key", TEXT_REDACT_OPTION_KEYS)
@settings(deadline=None)
@given(value=_OTHER)
def test_a_value_of_another_type_is_refused_for_every_key(key: str, value: Any) -> None:
    found = text_redact_option_finding({key: value})
    if _ACCEPTS[key](value):
        assert found is None
    elif key == "detectors" and type(value) is list:
        assert found is not None and found.key == key and found.index is not None
    else:
        assert found is not None and found.key == key


def test_every_text_redact_key_has_a_type_rule() -> None:
    assert set(_ACCEPTS) == set(TEXT_REDACT_OPTION_KEYS)


@settings(deadline=None)
@given(key=st.text(max_size=12))
def test_a_key_outside_the_set_is_refused(key: str) -> None:
    refused = text_redact_option_finding({key: "x"})
    assert (refused is None) == (key == "token")
    if key not in TEXT_REDACT_OPTION_KEYS:
        assert refused == OptionFinding(F.UNKNOWN_KEY)
    if key not in TEXT_MASK_OPTION_KEYS:
        assert text_mask_option_finding({key: "x"}) == OptionFinding(F.UNKNOWN_KEY)


@settings(deadline=None)
@given(
    item=st.text(max_size=12).filter(lambda s: s not in SPAN_DETECTOR_IDS),
    before=st.lists(st.sampled_from(sorted(SPAN_DETECTOR_IDS)), max_size=3),
)
def test_a_detector_id_outside_the_set_is_refused_at_its_index(
    item: str, before: list[str]
) -> None:
    found = text_redact_option_finding({"detectors": [*before, item]})
    assert found == OptionFinding(F.UNKNOWN_ID, "detectors", None, len(before))


@settings(deadline=None)
@given(item=st.text(max_size=12).filter(lambda s: s not in NER_ENTITY_IDS))
def test_an_entity_id_outside_the_set_is_refused(item: str) -> None:
    found = text_redact_option_finding({"ner": {"entities": [item]}})
    assert found == OptionFinding(F.UNKNOWN_ID, "ner", "entities", 0)
    assert text_mask_option_finding({"ner": {"entities": [item]}}) == found


@settings(deadline=None)
@given(
    token=st.text(max_size=8),
    label=st.booleans(),
    detectors=st.one_of(
        st.none(), st.lists(st.sampled_from(sorted(SPAN_DETECTOR_IDS)), max_size=4)
    ),
    ner=st.one_of(st.none(), st.booleans()),
)
def test_a_config_built_from_accepted_values_passes(
    token: str, label: bool, detectors: list[str] | None, ner: bool | None
) -> None:
    options = {"token": token, "label_token": label, "detectors": detectors, "ner": ner}
    assert text_redact_option_finding(options) is None


TEXT_MASK_ACCEPTED = [
    None,
    {},
    {"token": "T", "unmatched_span_policy": "passthrough", "detectors": ["email"]},
    {"per_detector_strategy": {"email": "redact"}, "sub_floor_span": "redact"},
    {"min_days": -3, "max_days": 3},
    {"ner": True},
    {"ner": {"model": "en_core_web_md", "entities": ["person_name"]}},
]
TEXT_MASK_REFUSED = [
    ("x", OptionFinding(F.NOT_A_MAPPING)),
    ({"ner_model": "en_core_web_md"}, OptionFinding(F.UNKNOWN_KEY)),
    ({"label_token": True}, OptionFinding(F.UNKNOWN_KEY)),
    ({"ner": {}}, OptionFinding(F.EMPTY, "ner")),
    ({"ner": "yes"}, OptionFinding(F.WRONG_TYPE, "ner")),
    ({"ner": {"entities": ["PERSON"]}}, OptionFinding(F.UNKNOWN_ID, "ner", "entities", 0)),
]


@pytest.mark.parametrize("options", TEXT_MASK_ACCEPTED, ids=repr)
def test_text_mask_accepts_its_keys_and_the_shared_ner_rule(options: Any) -> None:
    assert text_mask_option_finding(options) is None


@pytest.mark.parametrize(("options", "finding"), TEXT_MASK_REFUSED, ids=lambda v: repr(v)[:60])
def test_text_mask_refuses_an_unread_key_and_a_refused_ner(
    options: Any, finding: OptionFinding
) -> None:
    assert text_mask_option_finding(options) == finding
