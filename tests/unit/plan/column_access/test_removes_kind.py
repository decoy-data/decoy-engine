"""`removes_kind`: whether a rule takes every value of a detected kind out (PRE-RUN-CHECK).

The table holds one answer per mask strategy and option that changes it. Only what the config
proves is yes.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan.column_access import removes_kind
from decoy_engine.plan.column_access._declarations import _SCALAR_STRATEGIES
from decoy_engine.providers_v2 import get_default_registry

_SSN = ("ssn", "regex")
_EMAIL = ("email", "regex")
_NAME = ("person_name", "regex")
_MODEL_EMAIL = ("email", "classifier")
_KEPT_TEXT = {"unmatched_span_policy": "passthrough"}

_ROWS: list[tuple[str, dict[str, Any], tuple[str, str] | None, bool]] = [
    ("passthrough", {}, _SSN, False),
    ("from_parent", {}, _SSN, False),
    ("unknown_strategy", {}, _SSN, False),
    # Each value is replaced by a keyed or random new one.
    *[
        (name, {}, kind, True)
        for name in (
            "bucket_perturb",
            "categorical",
            "code_set",
            "date_shift",
            "faker",
            "group_key",
            "grouped_series",
            "hash",
            "redact",
            "tokenize",
            "windowed_date",
        )
        for kind in (_EMAIL, None)
    ],
    ("categorical", {"from_profile": True}, _SSN, False),
    # The output is computed from the value, so it can stay readable.
    *[
        (name, {}, _SSN, False)
        for name in ("bucketize", "derived", "derived_aggregate", "formula", "nested")
    ],
    ("shuffle", {}, _SSN, False),
    # A part of the cell stays, so the rule answers for its own kind only.
    ("email_mask", {"keep": "domain"}, _EMAIL, True),
    ("email_mask", {"keep": "domain"}, _MODEL_EMAIL, True),
    ("email_mask", {"keep": "domain"}, _NAME, False),
    ("email_mask", {"keep": "domain"}, None, False),
    ("ip_prefix", {"keep_bits_v4": 24, "keep_bits_v6": 64}, ("ipv4", "regex"), True),
    ("ip_prefix", {"keep_bits_v4": 24, "keep_bits_v6": 64}, _SSN, False),
    ("ip_prefix", {"keep_bits_v4": 24, "keep_bits_v6": 64}, None, False),
    ("bucketize", {"width": 1000}, _SSN, False),
    ("top_code", {"cap": 89}, _SSN, False),
    ("nested", {"target": "$.a", "strategy": "hash"}, _SSN, False),
    ("fpe", {}, _SSN, True),
    ("fpe", {}, ("ipv4", "regex"), True),
    ("fpe", {}, _EMAIL, False),
    ("fpe", {}, None, False),
    ("fpe", {"charset": "alpha"}, _SSN, False),
    ("fpe", {"charset": "123456789"}, _SSN, False),
    ("fpe", {"charset": "alphanum"}, _EMAIL, False),
    ("fpe", {"charset": "ALPHANUM"}, _EMAIL, True),
    ("fpe", {"keep_bin": 6, "checksum": "luhn"}, ("pan", "regex"), True),
    ("truncate", {"length": 3}, _SSN, True),
    ("truncate", {"length": 8, "from_end": True}, _SSN, True),
    ("truncate", {"length": 9}, _SSN, False),
    ("truncate", {"length": 20}, ("us_phone", "regex"), False),
    ("truncate", {"length": 4}, ("us_zip", "regex"), True),
    ("truncate", {"length": 5}, ("us_zip", "regex"), False),
    ("truncate", {"length": 1}, _EMAIL, False),
    ("truncate", {"length": 1}, _NAME, False),
    ("truncate", {"length": 1}, None, False),
    ("geo_generalize", {"type": "zip", "cascade": ["zip5", "suppress"]}, _SSN, False),
    ("geo_generalize", {"type": "zip", "cascade": ["zip3", "suppress"]}, _SSN, True),
    ("geo_generalize", {"type": "lat_lng", "cascade": ["suppress"]}, _SSN, True),
    ("geo_generalize", {}, _SSN, False),
    ("joint_mask", {"columns": ["c", "d"]}, _SSN, True),
    ("joint_mask", {"columns": ["d"]}, _SSN, False),
    ("text_redact", {}, _SSN, True),
    ("text_redact", {}, None, False),
    ("text_redact", {}, _NAME, False),
    ("text_redact", {}, _MODEL_EMAIL, False),
    ("text_redact", {"detectors": ["ssn"]}, _EMAIL, False),
    ("text_redact", {"detectors": ["ssn"]}, _SSN, True),
    ("text_redact", {"detectors": []}, _SSN, True),
    ("text_redact", {"detectors": None}, _SSN, True),
    ("text_redact", {"detectors": "ssn"}, _SSN, False),
    ("text_mask", {}, _NAME, True),
    ("text_mask", {}, None, True),
    ("text_mask", {"per_detector_strategy": {"url": "passthrough"}}, _EMAIL, False),
    ("text_mask", _KEPT_TEXT, _SSN, True),
    ("text_mask", _KEPT_TEXT, _NAME, False),
    ("text_mask", {**_KEPT_TEXT, "detectors": ["ssn"]}, _EMAIL, False),
]


@pytest.mark.parametrize(("strategy", "options", "kind", "removed"), _ROWS)
def test_the_answer_of_each_strategy(
    strategy: str, options: dict[str, Any], kind: tuple[str, str] | None, removed: bool
) -> None:
    entry = {"name": "c", "strategy": strategy, "provider_config": options}
    assert removes_kind(entry, kind, get_default_registry()) is removed


def test_every_scalar_strategy_has_an_answer() -> None:
    assert set(_SCALAR_STRATEGIES) <= {row[0] for row in _ROWS}


def test_a_composite_provider_replaces_its_columns() -> None:
    entry = {"name": "c", "strategy": "faker", "provider": "composite_city_state_zip"}
    assert removes_kind(entry, _SSN, get_default_registry())
