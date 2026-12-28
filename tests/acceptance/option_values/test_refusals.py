"""A wrong option value is refused before a run, on every public entry, without repeating it."""

from __future__ import annotations

import json
import logging
import traceback
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import DecoyError
from tests.acceptance.option_values._jobs import (
    ENTRIES,
    GOOD,
    NESTED_FORMS,
    column_of,
    job,
    nested_column,
)

NEW = "strategy_option_value_invalid"
MARKER = "zz-Marker-7731"
WHOLE = "a whole number of 2 or more"
YES_NO = "true or false"

# What a refusal says is needed -> the weights of two categories that lack it.
WEIGHTS: dict[str, list[Any]] = {
    "one number for each category": [[1], [1, 2, 3], [], "11", 3, {"x": 1, "y": 2}],
    "numbers only": [[True, 1], ["1", 2], [1, None]],
    "without a negative number": [[-1, 2]],
    "at least one number above 0": [[0, 0]],
    "a finite sum": [[1e308, 1e308]],
    "gets no slot of the draw": [[1, 1.0e-30], [2_000_001, 1]],
}
# (strategy, the options that differ from the good set, the option at fault, code, text it shows)
K_THRESHOLD: list[Any] = [True, False, 0, -5, 1.5, 1, "20000", 20000.0, "abc", None, [2], {}]
REFUSED: list[tuple[str, dict[str, Any], str, str, str]] = [
    *(("geo_generalize", {"k_threshold": v}, "k_threshold", NEW, WHOLE) for v in K_THRESHOLD),
    *(
        ("geo_generalize", {"type": v}, "type", "geo_generalize_unsupported_type", "zip, lat_lng")
        for v in ("zipp", "ZIP", "", None, 1, ["zip"])
    ),
    *(
        ("geo_generalize", {"cascade": v}, "cascade", f"geo_generalize_{code}", "suppress")
        for v, code in (
            (["zip3", "stat", "suppress"], "invalid_cascade_level"),
            (["zip3", ["state"], "suppress"], "invalid_cascade_level"),
            (["h3_resolution_9", "suppress"], "invalid_cascade_level"),
            (["zip3", "state"], "missing_suppress"),
            (["suppress", "zip3"], "invalid_cascade"),
            (["zip3", "suppress", "suppress"], "invalid_cascade"),
            ([], "invalid_cascade"),
            ("suppress", "invalid_cascade"),
            (None, "invalid_cascade"),
            (3, "invalid_cascade"),
        )
    ),
    *(
        (strategy, {option: v}, option, NEW, YES_NO)
        for strategy, option in (
            ("fpe", "validate_luhn"),
            ("fpe", "preserve_separators"),
            ("truncate", "from_end"),
            ("code_set", "chapter_preserve"),
        )
        for v in ("true", "false", "no", "yes", "", 0, 1, 1.0, [], {})
    ),
    ("fpe", {"preserve_separators": None}, "preserve_separators", NEW, YES_NO),
    ("fpe", {"validate_luhn": True, "charset": "alphanum"}, "validate_luhn", NEW, "digits"),
    *(
        ("code_set", {"code_set": v}, "code_set", code, "hcpcs, icd10, mcc, ndc")
        for v, code in (
            ("icd9", "code_set_corpus_not_found"),
            ("ICD10", "code_set_corpus_not_found"),
            ("cpt", "code_set_reserved_licensed_name"),
            ("", "code_set_name_missing"),
            (None, "code_set_name_missing"),
        )
    ),
    *(
        ("code_set", {"mode": v}, "mode", NEW, "mask, gen")
        for v in ("msk", "GEN", None, 1, ["gen"])
    ),
    *(
        ("bucket_perturb", {"bucket": v}, "bucket", NEW, "week, month, quarter")
        for v in ("mont", "Month", "", None, 3, ["month"])
    ),
    *(
        ("categorical", {"weights": v}, "weights", NEW, shown)
        for shown, values in WEIGHTS.items()
        for v in values
    ),
    *(
        ("joint_mask", {"columns": v}, "columns", "joint_mask_columns_missing", "a list of the")
        for v in (None, [], {}, "", (), False, 0)
    ),
    *(
        ("joint_mask", {"reference": v}, "reference", f"joint_mask_reference_{code}", "customer:")
        for v, code in (
            ("us_zip5_city_stat", "not_found"),
            ("us_zip3_population", "not_found"),
            ("customer:", "not_found"),
            ("", "missing"),
            ([], "missing"),
            (None, "missing"),
        )
    ),
    ("joint_mask", {"reference": 5}, "reference", NEW, "customer:"),
    *(
        ("joint_mask", {"key_by": v}, "key_by", code, "column of the table")
        for v, code in (
            ("carrd", NEW),
            (5, NEW),
            (["card"], NEW),
            ("", "joint_mask_key_by_missing"),
            ([], "joint_mask_key_by_missing"),
            (None, "joint_mask_key_by_missing"),
        )
    ),
    *(
        ("joint_mask", {"key_by": v, "mode": "gen"}, "key_by", code, "text")
        for v, code in ((None, "joint_mask_key_by_missing"), (5, NEW))
    ),
    *(
        ("faker", {"locale": v}, "locale", NEW, "en_US")
        for v in ("en_USA", "xx_XX", 5, True, ["en_US"], {})
    ),
]
_IDS = [f"{s}-{json.dumps(o, default=str)}" for s, o, *_ in REFUSED]


def _refusal(entry: str, config: dict[str, Any]) -> DecoyError:
    with pytest.raises(DecoyError) as exc:
        ENTRIES[entry](config)
    return exc.value


def _options(strategy: str, changed: dict[str, Any]) -> dict[str, Any]:
    return {**GOOD[strategy][2], **changed}


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize(("strategy", "changed", "option", "code", "shown"), REFUSED, ids=_IDS)
def test_a_wrong_value_is_refused_with_its_place_and_the_valid_values(
    tmp_path: Path,
    entry: str,
    strategy: str,
    changed: dict[str, Any],
    option: str,
    code: str,
    shown: str,
) -> None:
    config = job(tmp_path, column_of(strategy, _options(strategy, changed)))
    error = _refusal(entry, config)
    name = GOOD[strategy][0]
    assert (error.code, error.path) == (code, f"tables.b.columns.{name}.provider_config.{option}")
    assert option in str(error) and shown in str(error)
    assert not list(tmp_path.glob("*.out"))


@pytest.mark.parametrize("kind", ["parquet", "csv"])
@pytest.mark.parametrize("value", [True, 0, -5, 1.5, 1])
def test_no_full_zip_is_written_for_a_wrong_threshold(
    tmp_path: Path, kind: str, value: Any
) -> None:
    options = _options("geo_generalize", {"k_threshold": value})
    config = job(tmp_path, column_of("geo_generalize", options), kind=kind)
    assert _refusal("run", config).code == NEW


@pytest.mark.parametrize("form", NESTED_FORMS)
@pytest.mark.parametrize("entry", ["config_only_raw", "compile", "run"])
@pytest.mark.parametrize(
    ("strategy", "changed", "option"),
    [
        ("geo_generalize", {"k_threshold": 0}, "k_threshold"),
        ("geo_generalize", {"cascade": ["zip3"]}, "cascade"),
        ("fpe", {"preserve_separators": "no"}, "preserve_separators"),
        ("truncate", {"from_end": "false"}, "from_end"),
        ("code_set", {"chapter_preserve": "false"}, "chapter_preserve"),
        ("code_set", {"code_set": "icd9"}, "code_set"),
        ("bucket_perturb", {"bucket": "mont"}, "bucket"),
        ("categorical", {"weights": [1]}, "weights"),
        ("faker", {"locale": "en_USA"}, "locale"),
    ],
)
def test_a_nested_child_is_held_to_the_same_values(
    tmp_path: Path, form: str, entry: str, strategy: str, changed: dict[str, Any], option: str
) -> None:
    config = job(tmp_path, nested_column(strategy, _options(strategy, changed), form))
    error = _refusal(entry, config)
    place = "strategy_config" if form == "single" else "rules[0].strategy_config"
    assert error.path == f"tables.b.columns.city.provider_config.{place}.{option}"


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("options", ["absent", None, {}])
@pytest.mark.parametrize(
    ("strategy", "option", "code"),
    [
        ("geo_generalize", "type", "geo_generalize_unsupported_type"),
        ("code_set", "code_set", "code_set_name_missing"),
        ("joint_mask", "columns", "joint_mask_columns_missing"),
    ],
)
def test_a_column_without_options_reports_the_first_one_it_needs(
    tmp_path: Path, entry: str, options: Any, strategy: str, option: str, code: str
) -> None:
    column = column_of(strategy, None if options == "absent" else options)
    if options is None:
        column["provider_config"] = None
    error = _refusal(entry, job(tmp_path, column))
    name = GOOD[strategy][0]
    assert (error.code, error.path) == (code, f"tables.b.columns.{name}.provider_config.{option}")


@pytest.mark.parametrize("entry", ["config_only", "run"])
def test_a_foreign_key_child_is_held_to_its_own_options(tmp_path: Path, entry: str) -> None:
    """The rule of a child does not run, and a wrong value in it is refused all the same."""
    config = job(tmp_path, column_of("fpe", {"preserve_separators": "no"}))
    config["tables"][0]["columns"][0] = {"name": "id", "strategy": "hash", "namespace": "n"}
    config["relationships"] = [
        {
            "parent": {"table": "a", "columns": ["id"]},
            "children": [{"table": "b", "columns": ["card"]}],
            "orphan_policy": "remap",
            "namespace": "n",
        }
    ]
    assert _refusal(entry, config).code == NEW


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("weight", [float("nan"), float("inf")])
def test_a_weight_that_is_no_finite_number_is_refused(
    tmp_path: Path, entry: str, weight: float
) -> None:
    options = _options("categorical", {"weights": [weight, 1]})
    code = _refusal(entry, job(tmp_path, column_of("categorical", options))).code
    assert code in (NEW, "config_value_not_json")


@pytest.mark.parametrize("entry", ENTRIES)
def test_from_parent_takes_no_options(tmp_path: Path, entry: str) -> None:
    column = {"name": "card", "strategy": "from_parent", "provider_config": {"locale": MARKER}}
    config = job(tmp_path, column)
    config["relationships"] = [
        {
            "parent": {"table": "a", "columns": ["id"]},
            "children": [{"table": "b", "columns": ["card"]}],
            "orphan_policy": "remap",
            "namespace": "n",
        }
    ]
    config["tables"][0]["columns"][0] = {"name": "id", "strategy": "hash", "namespace": "n"}
    assert MARKER not in str(_refusal(entry, config))


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize(
    ("strategy", "option"),
    [
        ("geo_generalize", "k_threshold"),
        ("geo_generalize", "type"),
        ("geo_generalize", "cascade"),
        ("fpe", "validate_luhn"),
        ("fpe", "preserve_separators"),
        ("truncate", "from_end"),
        ("code_set", "chapter_preserve"),
        ("code_set", "code_set"),
        ("code_set", "mode"),
        ("bucket_perturb", "bucket"),
        ("categorical", "weights"),
        ("joint_mask", "reference"),
        ("joint_mask", "key_by"),
        ("faker", "locale"),
    ],
)
@pytest.mark.parametrize("wrap", [str, lambda text: [text]], ids=["text", "list"])
def test_the_value_is_in_no_text_a_user_sees(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    entry: str,
    strategy: str,
    option: str,
    wrap: Any,
) -> None:
    caplog.set_level(logging.DEBUG)
    config = job(tmp_path, column_of(strategy, _options(strategy, {option: wrap(MARKER)})))
    error = _refusal(entry, config)
    record = {name: str(getattr(error, name, "")) for name in ("code", "path", "message")}
    trace = "".join(traceback.format_exception_only(type(error), error))
    seen = [str(error), repr(error), json.dumps(record), caplog.text, trace]
    assert error.__cause__ is None and error.__context__ is None
    assert not any(MARKER in text for text in seen)
