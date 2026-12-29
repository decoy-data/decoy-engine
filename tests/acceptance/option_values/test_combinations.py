"""Values that are wrong, or right, only together with another option, a column or an adapter."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from faker import Faker

from decoy_engine.generation._dob_anchor import DOB_ANCHOR
from decoy_engine.generation.composite._email import _SAMPLE_NAMES
from decoy_engine.plan import PlanCompileError, run_config_only_checks
from decoy_engine.providers_v2 import get_default_registry
from tests.acceptance.option_values._jobs import ENTRIES, column_of, job, provider_job, run

NEW = "strategy_option_value_invalid"
MARKER = "ZzMarker7731"
LONG = ["apple", "grape", "peach"]


def _refused(entry: str, config: dict[str, Any]) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as exc:
        ENTRIES[entry](config)
    assert MARKER not in f"{exc.value}{exc.value!r}{exc.value.__context__}{exc.value.__cause__}"
    return exc.value


def _cells(result: Any, name: str) -> list[Any]:
    cells: list[Any] = result.outputs["b"][name].to_pylist()
    return cells


@pytest.mark.parametrize("entry", ["config_only_raw", "compile", "run"])
@pytest.mark.parametrize(
    "options",
    [
        {"max_nb_chars": 5, "ext_word_list": LONG},
        {"max_nb_chars": 24, "ext_word_list": ["a" * 24]},
        {"max_nb_chars": 20, "ext_word_list": ["a", ""]},
        # The shortest sentence is three words, two spaces and a full stop.
        {"max_nb_chars": 27, "ext_word_list": ["a" * 8]},
        {"ext_word_list": ["a" * 66]},
    ],
    ids=str,
)
def test_a_word_list_that_never_fits_the_limit_is_refused(
    tmp_path: Path, entry: str, options: dict[str, Any]
) -> None:
    error = _refused(entry, provider_job(tmp_path, "lorem_text", options))
    assert (error.code, error.path) == (
        NEW,
        "tables.b.columns.city.provider_config.ext_word_list",
    )
    assert "max_nb_chars" in str(error)


@pytest.mark.parametrize(
    "options",
    [
        {"max_nb_chars": 6, "ext_word_list": LONG},
        {"max_nb_chars": 5, "ext_word_list": ["toolong", "ab", "cd"]},
        {"max_nb_chars": 28, "ext_word_list": ["a" * 8, "b" * 8]},
        {"max_nb_chars": 26, "ext_word_list": ["a" * 8, "b" * 8], "locale": "ja_JP"},
        {"ext_word_list": ["a" * 65, "b" * 65]},
    ],
    ids=str,
)
def test_a_word_list_that_fits_the_limit_runs(tmp_path: Path, options: dict[str, Any]) -> None:
    cells = _cells(run(provider_job(tmp_path, "lorem_text", options)), "city")
    # Faker adds the full stop of a text made of words after it has counted.
    assert all(0 < len(cell) <= options.get("max_nb_chars", 200) + 1 for cell in cells)


@pytest.mark.parametrize("entry", ["config_only_raw", "compile", "run"])
@pytest.mark.parametrize(
    "options",
    [
        {"email_format": "{first:{domain." + MARKER + "}}"},
        {"email_format": "{first:{last}}@{domain}"},
        {"email_format": "{first:.{domain[0]}s}@{domain}", "domain_pool": ["3.example", "a.test"]},
        {"email_format": "{first." + MARKER + "}@{domain}"},
        {"email_format": "{" + MARKER + "}@{domain}"},
        {"email_format": "{first:" + MARKER + "}@{domain}"},
        {"email_format": "{first[-1]}@{domain}"},
        {"email_format": "{first:99999999999}@{domain}"},
        {"email_format": "{first" + MARKER},
        {"email_format": "{domain[0]!q}", "domain_pool": ["a.test"]},
        {"email_format": "{first[9999]}@{domain}"},
        # The shortest first name has two letters.
        {"email_format": "{first[2]}@{domain}"},
        {"email_format": "{first.upper}@{domain}"},
        {"email_format": "{first}{domain[6]}@{domain}", "domain_pool": ["long.example", "a.test"]},
    ],
    ids=str,
)
def test_a_format_the_composite_cannot_fill_is_refused(
    tmp_path: Path, entry: str, options: dict[str, Any]
) -> None:
    error = _refused(entry, provider_job(tmp_path, "composite_name_email", options))
    place = "tables.b.columns.first_name.provider_config.email_format"
    assert (error.code, error.path) == (NEW, place)


def test_an_index_that_every_domain_has_runs(tmp_path: Path) -> None:
    options = {
        "domain_pool": ["abcdefghijkl.example"],
        "email_format": "{first!s:.3}{domain[11]}@{domain}",
    }
    result = run(provider_job(tmp_path, "composite_name_email", options))
    assert all(cell.endswith("l@abcdefghijkl.example") for cell in _cells(result, "email"))


def test_a_format_part_that_every_domain_fills_runs(tmp_path: Path) -> None:
    options = {
        "domain_pool": ["3.example"],
        "email_format": "{first[1]}{first:.{domain[0]}s}@{domain}",
    }
    cells = _cells(run(provider_job(tmp_path, "composite_name_email", options)), "email")
    assert all(3 <= cell.index("@") <= 4 and cell.endswith("@3.example") for cell in cells)


@pytest.mark.parametrize(("lists", "at"), [("first_names", 0), ("last_names", 1)])
def test_no_name_of_a_composite_is_shorter_than_the_sample(lists: str, at: int) -> None:
    fake: Any = Faker("en_US")
    source = (fake.first_name, fake.last_name)[at].__self__
    names = [n for kind in ("", "_male", "_female") for n in getattr(source, lists + kind, ())]
    assert min(len(name.lower()) for name in names) == len(_SAMPLE_NAMES[1][at])


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("charset", ["CQZ9CQZ9", "Q", "0123456789Q0", "Q\u00e9"])
@pytest.mark.parametrize("checksum", [None, "luhn"])
def test_a_charset_that_cannot_encrypt_is_refused_with_and_without_a_checksum(
    tmp_path: Path, entry: str, charset: str, checksum: str | None
) -> None:
    options = {"charset": charset, "checksum": checksum}
    error = _refused(entry, job(tmp_path, column_of("fpe", options)))
    assert error.path == "tables.b.columns.card.provider_config.charset"
    assert error.code.startswith(("fpe_charset_", "fpe_checksum_charset_"))
    assert charset not in f"{error}{error!r}{error.message}"


def _orders(tmp_path: Path, *children: tuple[str, dict[str, Any]], **top: Any) -> dict[str, Any]:
    """Table `b` with nested fpe columns and, with `top`, the fpe column `card`."""
    group = {"charset": "digits", "fpe_join_group": "g"}
    config = provider_job(tmp_path, "person_name", {})
    columns = config["tables"][1]["columns"]
    for at, column in enumerate(columns):
        for name, extra in children:
            if column["name"] == name:
                child = {"target": "$.v", "strategy": "fpe", "strategy_config": group}
                columns[at] = {
                    "name": name,
                    "strategy": "nested",
                    "provider_config": {**child, **extra},
                }
        if column["name"] == "card" and top:
            columns[at] = {"name": "card", "strategy": "fpe", "provider_config": group, **top}
    return config


@pytest.mark.parametrize("entry", ["config_only", "compile"])
def test_a_nested_member_has_the_namespace_that_its_column_is_bound_to(
    tmp_path: Path, entry: str
) -> None:
    config = _orders(tmp_path, ("city", {}), namespace="shared")
    config["namespaces"] = {"shared": {"declared_by": ["b.city"]}}
    ENTRIES[entry](config)
    config["namespaces"] = {"other": {"declared_by": ["b.city"]}}
    assert _refused(entry, config).code == "fpe_join_group_namespace_mismatch"


def test_the_namespace_of_a_child_wins_over_the_one_of_its_column(tmp_path: Path) -> None:
    config = _orders(tmp_path, ("city", {"namespace": "own"}), namespace="own")
    config["namespaces"] = {"other": {"declared_by": ["b.city"]}}
    ENTRIES["compile"](config)


def test_a_member_without_a_namespace_is_compared_when_the_profile_is_known(tmp_path: Path) -> None:
    config = _orders(tmp_path, ("city", {}), namespace="shared")
    ENTRIES["config_only"](config)  # a relationship of the profile can still bind the column
    assert _refused("compile", config).code == "fpe_join_group_namespace_mismatch"


@pytest.mark.parametrize("entry", ["config_only", "compile"])
def test_two_nested_members_with_different_bindings_are_refused(tmp_path: Path, entry: str) -> None:
    config = _orders(tmp_path, ("city", {}), ("zip", {}))
    config["namespaces"] = {"one": {"declared_by": ["b.city"]}, "two": {"declared_by": ["b.zip"]}}
    assert _refused(entry, config).code == "fpe_join_group_namespace_mismatch"


class _Plugin:
    backend_type = "plugin"
    backend_version = "1"


@pytest.mark.parametrize("nested", [False, True])
def test_a_provider_of_the_caller_keeps_the_name_of_a_join_group(nested: bool) -> None:
    default = get_default_registry()
    caps = default.get_capabilities("person_name")
    registry = default.override("person_name", _Plugin(), caps)
    options = {"fpe_join_group": "billing"}
    column: dict[str, Any] = {"name": "c", "strategy": "faker", "provider": "person_name"}
    if nested:
        child = {"target": "$.v", "strategy": "faker", "strategy_config": options}
        column |= {"strategy": "nested", "provider_config": child}
    else:
        column["provider_config"] = options
    config = {"tables": [{"name": "t", "columns": [column]}]}
    run_config_only_checks(config, registry=registry)
    with pytest.raises(PlanCompileError):
        run_config_only_checks(config)


def _generated(bounds: dict[str, Any]) -> dict[str, Any]:
    column = {"name": "n", "type": "derived", "expression": "42", "bounds": bounds}
    return {"tables": [{"name": "g", "row_count": 3, "generate_columns": [column]}]}


def test_a_generated_bound_with_an_unknown_name_is_refused() -> None:
    run_config_only_checks(_generated({"max": 10}))
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(_generated({"mx": 10}))
    assert exc.value.code == "derived_bounds_invalid"


@pytest.mark.parametrize("entry", ["config_only_raw", "compile", "run"])
@pytest.mark.parametrize(
    "options", [{"maximum_age": DOB_ANCHOR.year - 1}, {"minimum_age": 9999, "maximum_age": 9999}]
)
def test_an_age_before_the_first_year_is_refused(
    tmp_path: Path, entry: str, options: dict[str, Any]
) -> None:
    error = _refused(entry, provider_job(tmp_path, "person_dob", options))
    assert error.code == NEW and str(DOB_ANCHOR.year - 2) in str(error)


def test_the_highest_age_runs(tmp_path: Path) -> None:
    oldest = DOB_ANCHOR.year - 2
    options = {"minimum_age": oldest, "maximum_age": oldest}
    cells = _cells(run(provider_job(tmp_path, "person_dob", options)), "city")
    assert all(date(1, 1, 1) <= cell <= date(3, 1, 1) for cell in cells)
