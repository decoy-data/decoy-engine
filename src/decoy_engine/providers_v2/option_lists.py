"""The one list of the options each built-in provider reads beyond the pool settings.

Plan compile refuses any other key on a column of the provider (`plan/checks/_option_keys.py`). The
computed draws declare theirs in `_faker_draw_contracts`.
"""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import OptionRow, option_row, option_table
from decoy_engine.providers_v2._faker_draw_contracts import FAKER_DRAW_CONTRACTS

__all__ = ["BUNDLE_ITEM_KEYS", "PROVIDER_OPTION_KEYS"]

# The options each provider of the default registry reads beyond the pool settings. Faker passes
# them to its provider method as arguments; an identifier provider and a composite read them from
# the provider spec.
PROVIDER_OPTION_KEYS: Mapping[str, OptionRow] = option_table(
    option_row(SafeText.const("address_city")),
    option_row(SafeText.const("address_full")),
    option_row(SafeText.const("address_state")),
    option_row(SafeText.const("address_street")),
    # Only the pt_BR `postcode` takes it; another locale refuses it at the run.
    option_row(SafeText.const("address_zip"), SafeText.const("formatted")),
    option_row(SafeText.const("composite_address"), SafeText.const("keep")),
    option_row(SafeText.const("composite_city_state_zip"), SafeText.const("keep")),
    option_row(SafeText.const("composite_custom"), SafeText.const("bundle")),
    option_row(
        SafeText.const("composite_name_email"),
        SafeText.const("email_format"),
        SafeText.const("domain_pool"),
    ),
    option_row(
        SafeText.const("composite_person"),
        SafeText.const("email_format"),
        SafeText.const("domain_pool"),
    ),
    option_row(SafeText.const("composite_provider")),
    option_row(
        SafeText.const("lorem_text"),
        SafeText.const("max_nb_chars"),
        SafeText.const("ext_word_list"),
    ),
    option_row(
        SafeText.const("person_dob"),
        SafeText.const("minimum_age"),
        SafeText.const("maximum_age"),
        SafeText.const("tzinfo"),
    ),
    option_row(SafeText.const("person_email"), SafeText.const("domain"), SafeText.const("safe")),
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
    option_row(SafeText.const("synthetic_member_id"), SafeText.const("text")),
    option_row(
        SafeText.const("synthetic_mrn"),
        SafeText.const("mrn_digit_count"),
        SafeText.const("mrn_alpha_prefix"),
        SafeText.const("allow_leading_zero"),
    ),
    option_row(SafeText.const("synthetic_ndc"), SafeText.const("ndc_segment_layout")),
    option_row(SafeText.const("synthetic_npi")),
    option_row(SafeText.const("synthetic_pan")),
    option_row(SafeText.const("synthetic_plan_id"), SafeText.const("text")),
    option_row(SafeText.const("synthetic_ssn")),
    *(contract.option_row for contract in FAKER_DRAW_CONTRACTS),
)

# The keys of one `composite_custom` bundle item. Its `config` holds the options of its provider.
BUNDLE_ITEM_KEYS = option_row(
    SafeText.const("A composite_custom bundle item"),
    SafeText.const("column"),
    SafeText.const("provider"),
    SafeText.const("config"),
)
