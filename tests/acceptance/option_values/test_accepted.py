"""The option values that stay accepted, and what they write."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.plan import run_config_only_checks
from tests.acceptance.option_values._jobs import GOOD, column_of, compiled, job, parsed, run

# (strategy, options that differ from the good set)
ACCEPTED: list[tuple[str, dict[str, Any]]] = [
    ("geo_generalize", {"k_threshold": 2}),
    ("geo_generalize", {"k_threshold": 20_000}),
    ("geo_generalize", {"cascade": ["state", "zip3", "zip5", "suppress"]}),
    ("geo_generalize", {"cascade": ["suppress"]}),
    ("fpe", {"validate_luhn": True, "preserve_separators": True}),
    ("fpe", {"validate_luhn": True, "charset": "0123456789"}),
    ("fpe", {"validate_luhn": None, "preserve_separators": True}),
    ("fpe", {"validate_luhn": False, "charset": "alphanum"}),
    ("fpe", {"validate_luhn": True, "charset": "ALPHANUM", "checksum": "vin"}),
    ("truncate", {"from_end": True}),
    ("truncate", {"from_end": True, "keep": "head"}),
    ("truncate", {"from_end": None}),
    ("code_set", {"chapter_preserve": True}),
    ("code_set", {"chapter_preserve": None}),
    ("code_set", {"mode": "gen"}),
    ("bucket_perturb", {"bucket": "week"}),
    ("bucket_perturb", {"bucket": "month"}),
    ("bucket_perturb", {"bucket": "quarter"}),
    ("categorical", {"weights": None}),
    ("categorical", {"weights": [1, 0.5]}),
    ("categorical", {"weights": [0, 3]}),
    ("categorical", {"weights": [1, 1_999_999]}),
    ("joint_mask", {"mode": "gen", "key_by": "no_such_column"}),
    ("joint_mask", {"mode": "gen", "key_by": "card"}),
    ("faker", {"locale": None}),
    ("faker", {"locale": ""}),
    ("faker", {"locale": "en_GB"}),
    ("faker", {"locale": "en-GB"}),
    ("faker", {"locale": "en_gb"}),
    ("faker", {"locale": "de"}),
]


@pytest.mark.parametrize(("strategy", "changed"), ACCEPTED, ids=str)
def test_an_accepted_value_validates(
    tmp_path: Path, strategy: str, changed: dict[str, Any]
) -> None:
    config = job(tmp_path, column_of(strategy, {**GOOD[strategy][2], **changed}))
    run_config_only_checks(config)
    compiled(config)


@pytest.mark.parametrize(
    ("strategy", "changed"),
    [(s, c) for s, c in ACCEPTED if c.get("checksum") is None],
    ids=str,
)
def test_an_accepted_value_runs(tmp_path: Path, strategy: str, changed: dict[str, Any]) -> None:
    config = job(tmp_path, column_of(strategy, {**GOOD[strategy][2], **changed}))
    assert run(config).outputs["b"].num_rows == 3


def test_a_shared_postal_code_of_two_rows_is_kept_at_the_lowest_threshold(tmp_path: Path) -> None:
    options = {**GOOD["geo_generalize"][2], "k_threshold": 2}
    config = job(tmp_path, column_of("geo_generalize", options))
    assert run(config).outputs["b"]["zip"].to_pylist() == ["606", "941", "100"]


@pytest.mark.parametrize(
    ("strategy", "option"),
    [
        ("fpe", "validate_luhn"),
        ("truncate", "from_end"),
        ("code_set", "chapter_preserve"),
        ("categorical", "weights"),
        ("faker", "locale"),
    ],
)
def test_a_null_that_means_not_set_gives_the_output_of_leaving_it_out(
    tmp_path: Path, strategy: str, option: str
) -> None:
    name, _, options = GOOD[strategy]
    out = [
        run(job(tmp_path, column_of(strategy, given))).outputs["b"][name].to_pylist()
        for given in (options, {**options, option: None})
    ]
    assert out[0] == out[1]


def test_null_options_give_the_output_and_the_plan_hash_of_no_options(tmp_path: Path) -> None:
    column = column_of("faker", None)
    out = [
        (run(config).outputs["b"].to_pydict(), compiled(parsed(config)).pipeline_config_hash)
        for config in (
            job(tmp_path, column),
            job(tmp_path, {**column, "provider_config": None}),
            job(tmp_path, {**column, "provider_config": {}}),
        )
    ]
    assert out[0] == out[1] == out[2]


def test_a_customer_table_and_a_customer_code_set_are_not_opened_by_validation(
    tmp_path: Path,
) -> None:
    joint = {**GOOD["joint_mask"][2], "reference": "customer:/no/such/table.parquet"}
    codes = {"code_set": "ICD:10", "corpus_source": "customer:/no/such/codes.parquet"}
    for strategy, options in (("joint_mask", joint), ("code_set", codes)):
        run_config_only_checks(job(tmp_path, column_of(strategy, options)))


@pytest.mark.parametrize("flag", [{}, {"declared_integer_output": None}], ids=["absent", "null"])
def test_a_null_engine_setting_on_a_declared_integer_column_runs(
    tmp_path: Path, flag: dict[str, None]
) -> None:
    declared = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}
    column = column_of("bucketize", {"width": 10, **flag}, **declared)
    config = job(tmp_path, column, kind="csv")
    run_config_only_checks(config)
    assert run(config).outputs["b"]["amount"].to_pylist() == [10, 20, 40]
