"""With ordinary names, every rule that names a table, column or reference says exactly what it said
before names went through the name policy, byte for byte. A refused name shows as `<name>`."""

from __future__ import annotations

import pytest

from tests.unit.config._rule_message_cases import cases, rule_messages

# Recorded from the engine before the names were rendered, with `account.name` as every name.
_EXPECTED = {
    "no_sources_block": "config has at least one mask-kind table ('account.name') but no `sources:` block; mask tables require a declared source",
    "cycle": "reference cycle in generate config: account.name -> p -> account.name",
    "unknown_table": "table 't': reference column 'who' points to unknown table 'account.name'",
    "unknown_column": "table 't': reference column 'who' points to account.name.'nope', but 'account.name' declares no such column",
    "mask_kind_parent": "table 't': reference column 'who' points to mask-kind table 'account.name'; generate-to-mask FK is deferred to V2.1. Use a generate parent, or wait for V2.1.",
    "seed_table": "subset seed names table 'account.name', which is not a declared mask-kind table with a source in this config",
    "source_is_a_target": "subset input of source 'account.name' is also a mask target of this pipeline; subsetting runs BEFORE masking (subset-then-mask), it cannot consume masked output",
    "generate_with_columns": "table 'account.name': a generate table (generate_columns) must not also declare mask columns",
    "generate_no_row_count": "table 'account.name': a generate table requires a non-negative row_count",
    "mask_no_columns": "table 'account.name': a mask table requires at least one column (or use generate_columns + row_count to generate)",
    "mask_with_row_count": "table 'account.name': row_count is only valid on a generate table (with generate_columns)",
    "drop_masked_column": "table 'account.name': drop_column transform drops columns ['account.name'] that also have mask strategies declared. Either drop the columns OR mask them, not both -- mask strategies run AFTER transforms, so the strategy would land on a missing column and fail mid-run.",
    "subset_no_keys": "subset seed for table 'account.name': mode='sample' requires non-empty key_columns",
    "subset_both": "subset seed for table 'account.name': mode='sample' requires exactly one of fraction/count",
    "subset_no_predicates": "subset seed for table 'account.name': mode='filter' requires non-empty predicates",
    "subset_no_key_tuples": "subset seed for table 'account.name': mode='keys' requires non-empty key_columns and keys",
    "subset_tuple_width": "subset seed for table 'account.name': every key tuple must have length 1 (== len(key_columns))",
    "fixed_width_duplicate": "fixed_width layout: duplicate column name 'account.name'",
    "fixed_width_overlap": "fixed_width layout: column 'account.name' (start=1) overlaps a preceding column or is out of order (preceding column ends at 4); columns must be listed in ascending, non-overlapping start order",
}


def test_every_case_is_recorded() -> None:
    assert set(_EXPECTED) == set(cases("x"))


@pytest.mark.parametrize("label", _EXPECTED)
def test_an_ordinary_name_gives_the_same_text(label: str) -> None:
    assert rule_messages("account.name")[label] == _EXPECTED[label]


@pytest.mark.parametrize("label", _EXPECTED)
def test_a_refused_name_is_in_no_rule_message(label: str) -> None:
    message = rule_messages("postgres://db.internal/app?password=made-up-pw-93")[label]
    assert message != "accepted"
    assert "made-up-pw-93" not in message
