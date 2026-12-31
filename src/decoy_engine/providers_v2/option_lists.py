"""The one list of the options each built-in provider reads beyond the pool settings.

Plan compile refuses any other key on a column of the provider (`plan/checks/_option_keys.py`). The
computed draws declare theirs in `_faker_draw_contracts`.
"""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import (
    Checked,
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    option_row,
    option_table,
)
from decoy_engine.contracts.value_keyed import (
    COMPOSITE_DOMAIN_POOL_DEFAULT,
    COMPOSITE_EMAIL_FORMAT_DEFAULT,
)
from decoy_engine.generation._dob_anchor import MAXIMUM_AGE
from decoy_engine.providers_v2._faker_draw_contracts import FAKER_DRAW_CONTRACTS
from decoy_engine.providers_v2._option_rules import (
    DEFAULT_MAX_NB_CHARS,
    DEFAULT_MAXIMUM_AGE,
    DEFAULT_MINIMUM_AGE,
    ages_problem,
    domain_pool_problem,
    email_format_problem,
    formatted_problem,
    layout_problem,
    numerify_problem,
    word_list_problem,
)

__all__ = ["BUNDLE_ITEM_KEYS", "PROVIDER_OPTION_KEYS"]

_BOOLEAN = (OptionType.BOOLEAN,)
_TEXT = (OptionType.TEXT,)
_WHOLE = (OptionType.WHOLE_NUMBER,)
_LIST = (OptionType.LIST,)

_EMAIL_FORMAT = OptionSpec(
    SafeText.const("email_format"),
    _TEXT,
    default=COMPOSITE_EMAIL_FORMAT_DEFAULT,
    valid=SafeText.const(
        "text with no placeholder but {first}, {last} and {domain}, or one character of them, such as "
        "{first[0]}. Each configured domain and a name of two letters have that character"
    ),
    rule=email_format_problem,
    checked=Checked.ROW,
)
_DOMAIN_POOL = OptionSpec(
    SafeText.const("domain_pool"),
    _LIST,
    default=COMPOSITE_DOMAIN_POOL_DEFAULT,
    null=NullMeans.NOT_SET,
    valid=SafeText.const("a list of one or more texts"),
    rule=domain_pool_problem,
    checked=Checked.ROW,
)
_KEEP = OptionSpec(
    SafeText.const("keep"),
    _LIST,
    owner="decoy_engine.plan.checks._composite_keep:check_composite_keep",
    checked=Checked.OWNER,
)


def _numerify(default: str) -> OptionSpec:
    return OptionSpec(
        SafeText.const("text"),
        _TEXT,
        default=default,
        valid=SafeText.const("text with one or more of the placeholders # % $ ! @"),
        rule=numerify_problem,
        checked=Checked.ROW,
    )


# The options each provider of the default registry reads beyond the pool settings. Faker passes
# them to its provider method as arguments; an identifier provider and a composite read them from
# the provider spec.
PROVIDER_OPTION_KEYS: Mapping[str, OptionRow] = option_table(
    option_row(SafeText.const("address_city")),
    option_row(SafeText.const("address_full")),
    option_row(SafeText.const("address_state")),
    option_row(SafeText.const("address_street")),
    # Only the pt_BR `postcode` takes it; another locale refuses it at the run.
    option_row(
        SafeText.const("address_zip"),
        OptionSpec(
            SafeText.const("formatted"),
            _BOOLEAN,
            default=True,
            valid=SafeText.const("true or false, with the locale pt_BR"),
            rule=formatted_problem,
            checked=Checked.ROW,
        ),
    ),
    option_row(SafeText.const("composite_address"), _KEEP),
    option_row(SafeText.const("composite_city_state_zip"), _KEEP),
    option_row(
        SafeText.const("composite_custom"),
        OptionSpec(
            SafeText.const("bundle"),
            _LIST,
            holds_options=True,
            required=True,
            owner="decoy_engine.generation.composite._custom:composite_custom",
        ),
    ),
    option_row(
        SafeText.const("composite_name_email"),
        _EMAIL_FORMAT,
        _DOMAIN_POOL,
    ),
    option_row(
        SafeText.const("composite_person"),
        _EMAIL_FORMAT,
        _DOMAIN_POOL,
    ),
    option_row(SafeText.const("composite_provider")),
    option_row(
        SafeText.const("lorem_text"),
        OptionSpec(
            SafeText.const("max_nb_chars"),
            _WHOLE,
            default=DEFAULT_MAX_NB_CHARS,
            minimum=5,
            valid=SafeText.const("a whole number of 5 or more"),
            checked=Checked.ROW,
        ),
        OptionSpec(
            SafeText.const("ext_word_list"),
            _LIST,
            null=NullMeans.NOT_SET,
            valid=SafeText.const(
                "a list of one or more texts that can stay below max_nb_chars. With a limit below 25 no "
                "text is empty and one is shorter than the limit. From 25, a sentence of three of them is"
            ),
            rule=word_list_problem,
            checked=Checked.ROW,
        ),
    ),
    option_row(
        SafeText.const("person_dob"),
        OptionSpec(
            SafeText.const("minimum_age"),
            _WHOLE,
            default=DEFAULT_MINIMUM_AGE,
            minimum=0,
            maximum=MAXIMUM_AGE,
            valid=SafeText.const("a whole number from 0 to 2024 and not above maximum_age"),
            rule=ages_problem,
            checked=Checked.ROW,
        ),
        OptionSpec(
            SafeText.const("maximum_age"),
            _WHOLE,
            default=DEFAULT_MAXIMUM_AGE,
            minimum=0,
            maximum=MAXIMUM_AGE,
            valid=SafeText.const("a whole number from 0 to 2024 and not below minimum_age"),
            rule=ages_problem,
            checked=Checked.ROW,
        ),
        # Described only: a config has no form for a time zone object.
        OptionSpec(SafeText.const("tzinfo"), (OptionType.ANY,), null=NullMeans.NOT_SET),
    ),
    option_row(
        SafeText.const("person_email"),
        OptionSpec(
            SafeText.const("domain"),
            _TEXT,
            null=NullMeans.NOT_SET,
            valid=SafeText.const("text"),
            checked=Checked.ROW,
        ),
        OptionSpec(SafeText.const("safe"), _BOOLEAN, default=True, checked=Checked.ROW),
    ),
    option_row(SafeText.const("person_first_name")),
    option_row(SafeText.const("person_first_name_female")),
    option_row(SafeText.const("person_first_name_male")),
    option_row(SafeText.const("person_full_name")),
    option_row(SafeText.const("person_last_name")),
    option_row(SafeText.const("person_name")),
    option_row(SafeText.const("person_phone")),
    option_row(SafeText.const("synthetic_account_number")),
    option_row(SafeText.const("synthetic_cusip")),
    option_row(SafeText.const("synthetic_ein")),
    option_row(SafeText.const("synthetic_iban")),
    option_row(SafeText.const("synthetic_icd10")),
    option_row(SafeText.const("synthetic_member_id"), _numerify("MBR########")),
    option_row(
        SafeText.const("synthetic_mrn"),
        OptionSpec(
            SafeText.const("mrn_digit_count"),
            _WHOLE,
            default=8,
            minimum=1,
            valid=SafeText.const("a whole number of 1 or more"),
            checked=Checked.ROW,
        ),
        OptionSpec(
            SafeText.const("mrn_alpha_prefix"),
            _TEXT,
            default="",
            valid=SafeText.const("text"),
            checked=Checked.ROW,
        ),
        OptionSpec(
            SafeText.const("allow_leading_zero"),
            _BOOLEAN,
            default=False,
            null=NullMeans.NOT_SET,
            checked=Checked.ROW,
        ),
    ),
    option_row(
        SafeText.const("synthetic_ndc"),
        OptionSpec(
            SafeText.const("ndc_segment_layout"),
            _LIST,
            null=NullMeans.NOT_SET,
            valid=SafeText.const("one of [4, 4, 2], [5, 3, 2], [5, 4, 1], [5, 4, 2]"),
            rule=layout_problem,
            checked=Checked.ROW,
        ),
    ),
    option_row(SafeText.const("synthetic_npi")),
    option_row(SafeText.const("synthetic_pan")),
    option_row(SafeText.const("synthetic_plan_id"), _numerify("PLN######")),
    option_row(SafeText.const("synthetic_ssn")),
    *(contract.option_row for contract in FAKER_DRAW_CONTRACTS),
)

# The keys of one `composite_custom` bundle item. Its `config` holds the options of its provider.
BUNDLE_ITEM_KEYS = option_row(
    SafeText.const("A composite_custom bundle item"),
    OptionSpec(SafeText.const("column"), holds_names=True),
    SafeText.const("provider"),
    OptionSpec(SafeText.const("config"), holds_options=True),
)
