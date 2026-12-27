"""Sentry: every mask strategy, provider and Faker type the engine names has a `letter_case` choice.

`contracts/letter_case.py` holds closed accept lists. Each name in a live registry is either in
its accept list or in a refused table here with the reason, and in only one, so a new strategy or
provider fails until someone decides. No other module applies the map.
"""

from __future__ import annotations

from pathlib import Path

from decoy_engine.contracts.letter_case import LETTER_CASE_PROVIDERS, LETTER_CASE_STRATEGIES
from decoy_engine.execution._errors import strategy_names
from decoy_engine.providers_v2 import get_default_registry

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"

_CODE = "a code: case is part of the value"
_SOURCE = "source text is kept, read or moved"
_USER = "the user writes the text"
_TYPED = "numbers, dates or groups"
REFUSED_STRATEGIES = {
    **dict.fromkeys(("hash", "fpe", "tokenize", "group_key", "code_set", "ip_prefix"), _CODE),
    **dict.fromkeys(("passthrough", "truncate", "shuffle", "text_redact", "text_mask"), _SOURCE),
    **dict.fromkeys(("email_mask", "joint_mask", "geo_generalize", "formula", "derived"), _SOURCE),
    **dict.fromkeys(("redact", "categorical", "constant"), _USER),
    **dict.fromkeys(("bucketize", "bucket_perturb", "date_shift", "windowed_date"), _TYPED),
    **dict.fromkeys(("top_code", "derived_aggregate", "grouped_series"), _TYPED),
    **dict.fromkeys(("from_parent", "lookup"), "the parent decides"),
    "nested": "only through its faker children",
}

_IDENTIFIER = "an identifier or a code"
_SYNTHETIC = [
    "account_number",
    "cusip",
    "ein",
    "iban",
    "icd10",
    "member_id",
    "mrn",
    "ndc",
    "npi",
    "pan",
    "plan_id",
    "ssn",
]
_COMPOSITE = ["address", "city_state_zip", "custom", "name_email", "person", "provider"]
REFUSED_PROVIDERS = {
    **{f"synthetic_{kind}": _IDENTIFIER for kind in _SYNTHETIC},
    **{f"composite_{kind}": "members are built from each other" for kind in _COMPOSITE},
    **dict.fromkeys(("uuid", "address_zip", "person_phone"), _IDENTIFIER),
    **dict.fromkeys(("random_choice", "random_int_range"), "a computed draw"),
    "person_dob": "a date",
    "address_full": "no pool",
}


def _decided(names: set[str], accepted: frozenset[str], refused: dict[str, str]) -> None:
    assert not accepted & set(refused)
    assert names - accepted - set(refused) == set(), "choose: accept it or refuse it with a reason"
    assert (accepted | set(refused)) - names == set(), "a listed name the registry does not have"


def test_every_mask_strategy_has_a_choice() -> None:
    _decided(set(strategy_names()), LETTER_CASE_STRATEGIES, REFUSED_STRATEGIES)


def test_every_provider_has_a_choice() -> None:
    _decided(
        set(get_default_registry().known_providers()), LETTER_CASE_PROVIDERS, REFUSED_PROVIDERS
    )


def test_the_pool_build_is_the_one_caller_of_the_map() -> None:
    callers = {
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if "apply_letter_case(" in path.read_text(encoding="utf-8")
    }
    assert callers == {"contracts/letter_case.py", "generation/pool/_builder.py"}
