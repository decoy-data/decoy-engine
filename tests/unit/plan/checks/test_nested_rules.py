"""F07 E3b: plan checks for the nested `rules` form, through both compile entry points."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.strategy_requirements import requirement_applies, requirements_for
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import PlanCompileError, compile_plan, run_config_only_checks
from decoy_engine.plan.checks import check_required_strategy_settings
from decoy_engine.profile import Profile
from decoy_engine.secret_providers._requirements import column_is_keyed
from tests._refusal_text import assert_summary_text
from tests.native._chunked_entry_support import key_provider

COL = "tables.customers.columns.name"


def _config(provider_config: dict[str, Any], **column: Any) -> dict[str, Any]:
    entry = {
        "name": "name",
        "strategy": "nested",
        "namespace": "ns",
        "provider_config": provider_config,
        **column,
    }
    return {"tables": [{"name": "customers", "columns": [entry]}]}


def _rule(target: str = "$.a", strategy: str = "redact", **extra: Any) -> dict[str, Any]:
    return {"target": target, "strategy": strategy, **extra}


def _refused(config: dict[str, Any], profile: Profile) -> list[PlanCompileError]:
    errors = []
    for call in (
        lambda: run_config_only_checks(config),
        lambda: compile_plan(config, profile, decoy_engine_version="0.1.0", sources=NO_SOURCES),
    ):
        with pytest.raises(PlanCompileError) as exc:
            call()
        errors.append(exc.value)
    return errors


@pytest.mark.parametrize(
    ("provider_config", "code"),
    [
        ({"rules": [_rule()], "target": "$.a"}, "nested_rules_and_target_both_set"),
        ({"rules": [_rule()], "strategy": "redact"}, "nested_rules_and_target_both_set"),
        ({"rules": []}, "nested_rules_empty"),
        ({"rules": "oops"}, "nested_rules_empty"),
        ({"rules": [_rule("$.a"), _rule("$.a", "hash")]}, "nested_rule_target_duplicate"),
        (
            {"rules": [_rule("$.a", "code_set"), _rule("$.b", "code_set")]},
            "nested_rules_code_set_repeated",
        ),
    ],
)
def test_malformed_rules_are_refused_at_both_entry_points(
    provider_config: dict[str, Any], code: str, simple_profile: Profile
) -> None:
    for error in _refused(_config(provider_config), simple_profile):
        assert error.code == code
        assert error.path.startswith(f"{COL}.provider_config")


def test_the_duplicate_target_names_the_second_rule(simple_profile: Profile) -> None:
    config = _config({"rules": [_rule("$.a"), _rule("$.b"), _rule("$.a", "hash")]})
    for error in _refused(config, simple_profile):
        assert error.path == f"{COL}.provider_config.rules[2].target"


class TestChildRefusalsReachRulesAfterTheFirst:
    def test_top_code_in_the_second_rule(self, simple_profile: Profile) -> None:
        config = _config({"rules": [_rule("$.a"), _rule("$.b", "top_code")]})
        for error in _refused(config, simple_profile):
            assert error.code == "top_code_unsupported_in_nested"
            assert error.path == f"{COL}.provider_config.rules[1].strategy"

    def test_date_shift_group_by_in_the_second_rule(self, simple_profile: Profile) -> None:
        config = _config(
            {
                "rules": [
                    _rule("$.a", "date_shift"),
                    _rule("$.b", "date_shift", strategy_config={"group_by": "id"}),
                ]
            }
        )
        for error in _refused(config, simple_profile):
            assert error.code == "date_shift_group_by_unsupported_in_nested"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.group_by"

    def test_bucket_perturb_date_format_in_the_second_rule(self, simple_profile: Profile) -> None:
        config = _config(
            {
                "rules": [
                    _rule("$.a"),
                    _rule("$.b", "bucket_perturb", strategy_config={"date_format": 5}),
                ]
            }
        )
        for error in _refused(config, simple_profile):
            assert error.code == "bucket_perturb_date_format_unsupported"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.date_format"

    def test_date_shift_preserve_values_in_the_second_rule(self, simple_profile: Profile) -> None:
        config = _config(
            {
                "rules": [
                    _rule("$.a"),
                    _rule("$.b", "date_shift", strategy_config={"preserve_values": "bad"}),
                ]
            }
        )
        for error in _refused(config, simple_profile):
            assert error.code == "date_shift_preserve_values_invalid"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.preserve_values"

    def test_a_keyed_second_rule_makes_the_column_keyed(self) -> None:
        rules = {"rules": [_rule("$.a"), _rule("$.b", "hash")]}
        keyed = column_is_keyed("nested", deterministic=False, vault=False, provider_config=rules)
        assert keyed
        unkeyed = {"rules": [_rule("$.a"), _rule("$.b", "redact")]}
        assert not column_is_keyed(
            "nested", deterministic=False, vault=False, provider_config=unkeyed
        )


class TestRequiredSettingsForRules:
    def test_a_rules_column_needs_no_top_level_target_or_strategy(self) -> None:
        check_required_strategy_settings(_config({"rules": [_rule()]}), sources=NO_SOURCES)

    def test_the_single_form_without_target_is_refused_as_before(self) -> None:
        with pytest.raises(PlanCompileError) as exc:
            check_required_strategy_settings(_config({"strategy": "redact"}), sources=NO_SOURCES)
        assert exc.value.code == "nested_target_unset"
        assert exc.value.path == f"{COL}.provider_config.target"

    @pytest.mark.parametrize(
        ("rule", "code", "leaf"),
        [
            ({"strategy": "redact"}, "nested_target_unset", "target"),
            ({"target": "$.b"}, "nested_strategy_unset", "strategy"),
            ({"target": "", "strategy": "redact"}, "nested_target_unset", "target"),
        ],
    )
    def test_a_rule_missing_a_setting_is_refused_at_its_own_path(
        self, rule: dict[str, Any], code: str, leaf: str, simple_profile: Profile
    ) -> None:
        config = _config({"rules": [_rule("$.a"), rule]})
        for error in _refused(config, simple_profile):
            assert error.code == code
            assert error.path == f"{COL}.provider_config.rules[1].{leaf}"

    def test_unless_present_skips_the_row_only_when_the_value_exists(self) -> None:
        rows = requirements_for("nested")
        assert all(r.unless_present == ("provider_config", "rules") for r in rows)
        with_rules = {"provider_config": {"rules": [_rule()]}}
        without = {"provider_config": {"strategy": "redact"}}
        assert not any(requirement_applies(r, with_rules) for r in rows)
        assert all(requirement_applies(r, without) for r in rows)


def test_a_valid_rules_column_passes_config_only_checks() -> None:
    run_config_only_checks(_config({"rules": [_rule("$.a"), _rule("$.b", "hash")]}))


class TestRuleKeysAreAClosedSet:
    @pytest.mark.parametrize("key", ["when", "namspace", "group_by"])
    def test_an_unknown_rule_key_is_refused_at_its_own_path(
        self, key: str, simple_profile: Profile
    ) -> None:
        config = _config({"rules": [_rule("$.a"), _rule("$.b", **{key: "x"})]})
        for error in _refused(config, simple_profile):
            assert error.code == "nested_rule_key_unknown"
            assert error.path == f"{COL}.provider_config.rules[1].{key}"

    @pytest.mark.parametrize("value", [5, "", "  ", ["ns"], {}])
    def test_a_namespace_that_is_not_a_non_blank_string_is_refused(
        self, value: Any, simple_profile: Profile
    ) -> None:
        config = _config({"rules": [_rule("$.a"), _rule("$.b", "hash", namespace=value)]})
        for error in _refused(config, simple_profile):
            assert error.code == "nested_rule_namespace_invalid"
            assert error.path == f"{COL}.provider_config.rules[1].namespace"

    def test_a_string_namespace_passes(self) -> None:
        run_config_only_checks(_config({"rules": [_rule("$.b", "hash", namespace="customer")]}))


class TestSingleFormNamespace:
    """The single form holds its written child namespace to the same rule as a rule's."""

    @staticmethod
    def _single(**extra: Any) -> dict[str, Any]:
        return {"target": "$.a", "strategy": "redact", **extra}

    @pytest.mark.parametrize("value", [None, "", "  ", 5, ["ns"], {}])
    def test_a_namespace_that_is_not_a_non_blank_string_is_refused(
        self, value: Any, simple_profile: Profile
    ) -> None:
        config = _config(self._single(namespace=value))
        for error in _refused(config, simple_profile):
            assert error.code == "nested_rule_namespace_invalid"
            assert error.path == f"{COL}.provider_config.namespace"
            assert_summary_text(error)

    def test_an_absent_or_string_namespace_passes(self) -> None:
        run_config_only_checks(_config(self._single()))
        run_config_only_checks(_config(self._single(namespace="customer")))


class TestFakerRuleProvider:
    def test_a_faker_rule_without_a_provider_anywhere_is_refused(
        self, simple_profile: Profile
    ) -> None:
        config = _config({"rules": [_rule("$.a"), _rule("$.b", "faker")]})
        for error in _refused(config, simple_profile):
            assert error.code == "nested_rule_faker_provider_missing"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.provider"

    @pytest.mark.parametrize("value", [5, "", " ", None, ["person_email"]])
    @pytest.mark.parametrize("strategy", ["faker", "hash"])
    def test_a_provider_key_that_is_not_a_non_blank_string_is_refused_even_with_a_column_provider(
        self, value: Any, strategy: str, simple_profile: Profile
    ) -> None:
        rule = _rule("$.b", strategy, strategy_config={"provider": value})
        config = _config({"rules": [_rule("$.a"), rule]}, provider="person_email")
        for error in _refused(config, simple_profile):
            assert error.code == "nested_rule_provider_invalid"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.provider"

    def test_an_unknown_rule_provider_is_refused_at_the_rule(self, simple_profile: Profile) -> None:
        rule = _rule("$.b", "faker", strategy_config={"provider": "no_such_provider"})
        for error in _refused(_config({"rules": [_rule("$.a"), rule]}), simple_profile):
            assert error.code == "unknown_provider"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.provider"

    def test_a_non_poolable_rule_provider_is_refused_at_the_rule(
        self, simple_profile: Profile
    ) -> None:
        rule = _rule("$.b", "faker", strategy_config={"provider": "address_full"})
        for error in _refused(_config({"rules": [_rule("$.a"), rule]}), simple_profile):
            assert error.code == "non_poolable_provider_with_pool_backend"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config.provider"

    def test_a_non_poolable_column_provider_reaches_a_faker_rule(
        self, simple_profile: Profile
    ) -> None:
        config = _config({"rules": [_rule("$.b", "faker")]}, provider="address_full")
        for error in _refused(config, simple_profile):
            assert error.code == "non_poolable_provider_with_pool_backend"

    def test_the_rule_provider_or_the_column_provider_satisfies_it(self) -> None:
        own = _rule("$.b", "faker", strategy_config={"provider": "person_email"})
        run_config_only_checks(_config({"rules": [own]}))
        run_config_only_checks(_config({"rules": [_rule("$.b", "faker")]}, provider="person_email"))


class TestNestedTextMaskRunsTheTopLevelStrategyCheck:
    """A nested `text_mask` child is held to the same detector and strategy check."""

    @pytest.mark.parametrize(
        "strategy_config",
        [
            {"detectors": ["emial"], "unmatched_span_policy": "passthrough"},
            {"per_detector_strategy": {"ssn": "date_shift"}},
        ],
    )
    @pytest.mark.parametrize("form", ["rules", "single"])
    def test_a_bad_nested_text_mask_is_refused_by_both_entry_points(
        self, strategy_config: dict[str, Any], form: str, simple_profile: Profile
    ) -> None:
        child = {"target": "$.note", "strategy": "text_mask", "strategy_config": strategy_config}
        config = _config({"rules": [child]} if form == "rules" else child)
        for error in _refused(config, simple_profile):
            assert error.code in {
                "mask.text_mask_detector_unknown",
                "mask.text_mask_strategy_unsupported",
            }
            at = f"{COL}.provider_config" + (".rules[0]" if form == "rules" else "")
            assert error.path is not None and error.path.startswith(f"{at}.strategy_config.")

    def test_a_valid_nested_text_mask_passes(self) -> None:
        child = {
            "target": "$.note",
            "strategy": "text_mask",
            "strategy_config": {"detectors": ["email"]},
        }
        run_config_only_checks(_config({"rules": [child]}))


class TestTheCheckListOfAPlanIsUnchanged:
    def test_a_rules_check_adds_no_name_to_the_frozen_list(
        self, simple_config: dict, simple_profile: Profile
    ) -> None:
        plan = compile_plan(
            simple_config, simple_profile, decoy_engine_version="0.1.0", sources=NO_SOURCES
        )
        assert "nested_rules" not in plan.plan_compile.checks_passed
        assert "nested_rules" not in run_config_only_checks(simple_config)


class TestNestedRefusalsAreValueFree:
    SECRET = "https://user:hunter2@host"

    @pytest.mark.parametrize(
        "config",
        [
            {"detectors": [SECRET]},
            {"per_detector_strategy": {SECRET: "redact"}},
        ],
    )
    def test_a_nested_text_mask_refusal_names_the_rule_and_no_config_value(
        self, config: dict[str, Any], simple_profile: Profile
    ) -> None:
        rule = {"target": "$.a", "strategy": "text_mask", "strategy_config": config}
        for error in _refused(_config({"rules": [_rule("$.b"), rule]}), simple_profile):
            assert "hunter2" not in f"{error} {error.path} {error.message}"
            assert error.path.startswith(f"{COL}.provider_config.rules[1].strategy_config.")
            assert_summary_text(error)


class TestComputedDrawRulesAreHeldToTheTopLevelChecks:
    """A rule is checked with the config execution runs: provider routed, mode inherited."""

    @staticmethod
    def _faker_rule(**config: Any) -> dict[str, Any]:
        return {"target": "$.a", "strategy": "faker", "strategy_config": config}

    def test_a_valid_range_rule_compiles_through_both_entries(
        self, simple_profile: Profile
    ) -> None:
        rule = self._faker_rule(provider="random_int_range", min=3, max=9)
        config = _config({"rules": [_rule("$.b"), rule]})
        run_config_only_checks(config)
        # The profile declares a relationship; compile refuses a config that omits its policy.
        config["relationships"] = [
            {
                "parent": {"table": "customers", "columns": ["customer_id"]},
                "children": [{"table": "orders", "columns": ["customer_id"]}],
                "orphan_policy": "fail",
                "namespace": "customer_identity",
            }
        ]
        compile_plan(config, simple_profile, decoy_engine_version="0.1.0", sources=NO_SOURCES)

    def test_a_range_that_cannot_run_is_refused_for_the_range(
        self, simple_profile: Profile
    ) -> None:
        rule = self._faker_rule(provider="random_int_range", min=9, max=3)
        for error in _refused(_config({"rules": [_rule("$.b"), rule]}), simple_profile):
            assert error.code == "computed_draw_range_invalid"
            assert error.path == f"{COL}.provider_config.rules[1].strategy_config"
            assert "provider" not in error.message.lower().replace("provider_config", "")

    def test_an_inherited_cardinality_mode_is_refused_like_a_top_level_column(
        self, simple_profile: Profile
    ) -> None:
        rule = self._faker_rule(min=3, max=9)
        config = _config(
            {"rules": [rule]},
            provider="random_int_range",
            cardinality_mode="match_source_cardinality",
        )
        for error in _refused(config, simple_profile):
            assert error.code == "computed_draw_mode_unsupported"
            assert error.path == f"{COL}.cardinality_mode"


class TestMalformedRuleTypesAreRefusedBeforeShapes:
    @pytest.mark.parametrize("strategy", [[], {}, 5])
    def test_a_rule_strategy_of_the_wrong_type_is_refused_by_code(
        self, strategy: Any, simple_profile: Profile
    ) -> None:
        rule = {"target": "$.a", "strategy": strategy}
        for error in _refused(_config({"rules": [rule]}), simple_profile):
            assert error.code == "nested_strategy_unset"
            assert error.path == f"{COL}.provider_config.rules[0].strategy"


class TestNestedKeysAreClosed:
    """Each form of a nested column holds a closed key set: a key outside it is refused, such as
    an `ner` beside `strategy` or a misspelt `strategy_config`."""

    @pytest.mark.parametrize(
        "provider_config",
        [
            {"target": "$.a", "strategy": "text_redact", "ner": True},
            {"target": "$.a", "strategy": "text_redact", "provider_config": {"ner": True}},
            {"target": "$.a", "strategy": "text_redact", "strategy_confg": {"ner": True}},
            {"target": "$.a", "strategy": "redact", "sk-live-canary": 1},
            {"rules": [_rule("$.a", "text_redact")], "strategy_config": {"ner": True}},
            {"rules": [_rule("$.a", "text_redact")], "namespace": "customer"},
        ],
        ids=[
            "flat",
            "provider_config",
            "misspelt",
            "other",
            "beside_rules",
            "namespace_beside_rules",
        ],
    )
    def test_a_key_outside_the_form_is_refused_at_the_mapping(
        self, provider_config: dict[str, Any], simple_profile: Profile
    ) -> None:
        for error in _refused(_config(provider_config), simple_profile):
            assert error.code == "nested_key_unknown"
            assert error.path == f"{COL}.provider_config"
            assert "canary" not in repr(error) + str(error.path)
            assert_summary_text(error)

    def test_the_four_child_keys_pass_on_the_single_form(self) -> None:
        run_config_only_checks(
            _config(
                {
                    "target": "$.a",
                    "strategy": "text_redact",
                    "strategy_config": {"token": "T"},
                    "namespace": "customer",
                }
            )
        )


_FAKER_CHILD = {
    "target": "$.a",
    "strategy": "faker",
    "strategy_config": {"provider": "person_first_name"},
}
# The single form takes its provider from the column.
_FORMS: list[dict[str, Any]] = [
    {"target": "$.a", "strategy": "faker"},
    {"rules": [_FAKER_CHILD]},
]


def _masked_names(
    tmp_path: Path, form: dict[str, Any], *, inside: int | None = None, beside: int | None = None
) -> list[str]:
    table = pa.table({"name": [f'{{"a": "person {i}"}}' for i in range(40)]})
    path = tmp_path / "customers.parquet"
    pq.write_table(table, path)
    provider_config = {**form} if inside is None else {**form, "pool_size": inside}
    column: dict[str, Any] = {"provider": "person_first_name"}
    if beside is not None:
        column["pool_size"] = beside
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": {"customers": {"type": "file", "format": "parquet", "path": str(path)}},
        "targets": {"customers": {"type": "file", "format": "csv", "path": "/dev/null.c"}},
        **_config(provider_config, **column),
        "relationships": [],
        "namespaces": {},
    }
    result = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        {"customers": table},
        engine_version="nested-pool-size",
        execution_mode="full_frame",
        key_provider=key_provider(),
    )
    out: list[str] = result.outputs["customers"].column("name").to_pylist()
    return out


@pytest.mark.parametrize("form", _FORMS, ids=["single", "rules"])
class TestPoolSizeOfTheColumn:
    def test_it_sizes_the_pool_of_the_child_and_changes_nothing_else(
        self, tmp_path: Path, form: dict[str, Any]
    ) -> None:
        inside = _masked_names(tmp_path, form, inside=3)
        assert len(set(inside)) <= 3
        assert inside == _masked_names(tmp_path, form, beside=3)
        assert len(set(_masked_names(tmp_path, form))) > 3

    def test_a_misspelled_key_beside_it_is_refused(
        self, form: dict[str, Any], simple_profile: Profile
    ) -> None:
        for error in _refused(_config({**form, "pool_size": 3, "pol_size": 3}), simple_profile):
            assert error.code == "nested_key_unknown"


def test_a_pool_size_on_one_rule_is_refused(simple_profile: Profile) -> None:
    config = _config({"rules": [{**_FAKER_CHILD, "pool_size": 3}]})
    for error in _refused(config, simple_profile):
        assert error.code == "nested_rule_key_unknown"
