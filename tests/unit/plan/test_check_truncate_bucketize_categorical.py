"""Sprint 13 / coercion-13 S3: fail-closed compile checks for truncate and its
GATE-1 Q4 siblings (bucketize custom-width, categorical char-iteration).

Each strategy gets a TDD-shaped pair: a test proving the historical HANDLER
silently passed through / corrupted the column on the bad config (the leak),
and a test proving the new compile check now rejects the same config loudly
before a run ever starts. The handler-level proof lives in the execution
test files (test_truncate_keep_mask_char.py, test_hash_bucketize.py,
test_categorical_char_iteration.py); this file is the plan-compile half.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan._checks_bucketize import check_bucketize_config
from decoy_engine.plan._checks_categorical import check_categorical_categories
from decoy_engine.plan._checks_truncate import check_truncate_config
from decoy_engine.plan._errors import PlanCompileError


def _config(strategy: str, provider_config: dict[str, Any], *, column: str = "c") -> dict[str, Any]:
    return {
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": column,
                        "strategy": strategy,
                        "provider": "p",
                        "provider_config": provider_config,
                    }
                ],
            }
        ]
    }


class TestCheckTruncateConfig:
    def test_string_length_rejected(self) -> None:
        """The exact shape a Studio picker's uncoerced numeric field
        produces (Sprint 13 finding 0.1/0.2): length arrives as a string."""
        cfg = _config("truncate", {"length": "3"})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_length_invalid"
        assert exc.value.path == "tables.t.columns.c.provider_config.length"
        assert "got string" in exc.value.message
        assert "3" not in str(exc.value)

    def test_missing_length_rejected(self) -> None:
        cfg = _config("truncate", {})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_length_invalid"

    def test_zero_length_rejected(self) -> None:
        cfg = _config("truncate", {"length": 0})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_length_invalid"

    def test_negative_length_rejected(self) -> None:
        cfg = _config("truncate", {"length": -1})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_length_invalid"

    def test_invalid_keep_rejected(self) -> None:
        cfg = _config("truncate", {"length": 3, "keep": "middle"})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_keep_invalid"

    def test_multi_char_mask_char_rejected(self) -> None:
        cfg = _config("truncate", {"length": 3, "mask_char": "XY"})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_mask_char_invalid"

    def test_non_string_mask_char_rejected(self) -> None:
        cfg = _config("truncate", {"length": 3, "mask_char": 42})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_mask_char_invalid"

    def test_unencodable_mask_char_rejected_value_free(self) -> None:
        cfg = _config("truncate", {"length": 3, "mask_char": "\ud800"})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_mask_char_invalid"

    def test_rejected_mask_char_not_echoed(self) -> None:
        cfg = _config("truncate", {"length": 3, "mask_char": "CANARY"})
        with pytest.raises(PlanCompileError) as exc:
            check_truncate_config(cfg)
        assert exc.value.code == "truncate_mask_char_invalid"
        assert "CANARY" not in str(exc.value)

    def test_valid_length_only_compiles(self) -> None:
        check_truncate_config(_config("truncate", {"length": 3}))  # no raise

    def test_valid_keep_and_mask_char_compile(self) -> None:
        check_truncate_config(
            _config("truncate", {"length": 4, "keep": "tail", "mask_char": "*"})
        )  # no raise

    def test_other_strategies_untouched(self) -> None:
        check_truncate_config(_config("hash", {"truncate": "not-an-int"}))  # no raise


class TestCheckBucketizeConfig:
    def test_custom_sentinel_with_string_width_rejected(self) -> None:
        """Sprint 13 D4: the Studio picker's '(custom)' sentinel reaching
        the engine alongside an uncoerced string width."""
        cfg = _config("bucketize", {"preset": "(custom)", "width": "10"})
        with pytest.raises(PlanCompileError) as exc:
            check_bucketize_config(cfg)
        assert exc.value.code == "bucketize_width_unresolvable"

    def test_unknown_preset_rejected(self) -> None:
        cfg = _config("bucketize", {"preset": "by_fortnight"})
        with pytest.raises(PlanCompileError) as exc:
            check_bucketize_config(cfg)
        assert exc.value.code == "bucketize_width_unresolvable"

    def test_string_width_rejected(self) -> None:
        cfg = _config("bucketize", {"width": "10"})
        with pytest.raises(PlanCompileError) as exc:
            check_bucketize_config(cfg)
        assert exc.value.code == "bucketize_width_unresolvable"

    def test_zero_width_rejected(self) -> None:
        cfg = _config("bucketize", {"width": 0})
        with pytest.raises(PlanCompileError) as exc:
            check_bucketize_config(cfg)
        assert exc.value.code == "bucketize_width_unresolvable"

    def test_missing_width_and_preset_rejected(self) -> None:
        cfg = _config("bucketize", {})
        with pytest.raises(PlanCompileError) as exc:
            check_bucketize_config(cfg)
        assert exc.value.code == "bucketize_width_unresolvable"

    def test_bool_width_rejected(self) -> None:
        cfg = _config("bucketize", {"width": True})
        with pytest.raises(PlanCompileError) as exc:
            check_bucketize_config(cfg)
        assert exc.value.code == "bucketize_width_unresolvable"

    def test_known_preset_compiles(self) -> None:
        check_bucketize_config(_config("bucketize", {"preset": "by_decade"}))  # no raise

    def test_valid_numeric_width_compiles(self) -> None:
        check_bucketize_config(_config("bucketize", {"width": 10}))  # no raise

    def test_valid_float_width_compiles(self) -> None:
        check_bucketize_config(_config("bucketize", {"width": 2.5}))  # no raise


class TestCheckCategoricalCategories:
    def test_string_categories_rejected(self) -> None:
        """Sprint 13 D5: a free-text Studio field submits categories as a
        bare string; list("gold,silver") iterates characters at runtime."""
        cfg = _config("categorical", {"categories": "gold,silver,bronze"})
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(cfg)
        assert exc.value.code == "categorical_categories_not_list"

    def test_missing_categories_rejected(self) -> None:
        cfg = _config("categorical", {})
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(cfg)
        assert exc.value.code == "categorical_categories_missing"

    def test_empty_list_categories_rejected(self) -> None:
        cfg = _config("categorical", {"categories": []})
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(cfg)
        assert exc.value.code == "categorical_categories_missing"

    def test_from_profile_is_refused_on_a_masking_categorical(self) -> None:
        """MASK-VALUE-KEYED S2: a pick keyed on the source value needs a fixed category list."""
        for provider_config in ({"from_profile": True}, {"from_profile": True, "categories": "x"}):
            with pytest.raises(PlanCompileError) as exc:
                check_categorical_categories(_config("categorical", provider_config))
            assert exc.value.code == "categorical_categories_missing"

    def test_valid_list_categories_compiles(self) -> None:
        check_categorical_categories(
            _config("categorical", {"categories": ["gold", "silver", "bronze"]})
        )  # no raise

    def test_valid_tuple_categories_compiles(self) -> None:
        check_categorical_categories(
            _config("categorical", {"categories": ("gold", "silver")})
        )  # no raise


def _nested(child: dict[str, Any], *, rules: bool) -> dict[str, Any]:
    pc: dict[str, Any] = (
        {"rules": [{"target": "$.a", "when": "$.k == 1", **child}]}
        if rules
        else {"target": "$.a", **child}
    )
    return _config("nested", pc)


class TestNestedCategorical:
    """A nested child is held to the checks of a top-level categorical (one site walk)."""

    @pytest.mark.parametrize("rules", [False, True], ids=["single_child", "rule"])
    @pytest.mark.parametrize(
        ("strategy_config", "code"),
        [
            ({"from_profile": True, "categories": "abc"}, "categorical_categories_missing"),
            ({"from_profile": True}, "categorical_categories_missing"),
            ({"categories": "abc"}, "categorical_categories_not_list"),
            ({}, "categorical_categories_missing"),
        ],
        ids=["from_profile_string", "from_profile", "string", "missing"],
    )
    def test_a_malformed_nested_categorical_is_refused(
        self, rules: bool, strategy_config: dict[str, Any], code: str
    ) -> None:
        child = {"strategy": "categorical", "strategy_config": strategy_config}
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(_nested(child, rules=rules))
        assert exc.value.code == code

    @pytest.mark.parametrize("rules", [False, True], ids=["single_child", "rule"])
    def test_a_well_formed_nested_categorical_passes(self, rules: bool) -> None:
        child = {"strategy": "categorical", "strategy_config": {"categories": ["a", "b"]}}
        check_categorical_categories(_nested(child, rules=rules))


_SENTINEL = "SENTINEL-s3cr3t-https://user:pw@host/x"


class TestCategoriesRefusalIsValueFree:
    """The refusal names the position and the kind of value, never the submitted literal."""

    @pytest.mark.parametrize("form", ["top_level", "single_child", "rule"])
    def test_compile_refusal_omits_a_bare_string_categories(self, form: str) -> None:
        if form == "top_level":
            cfg = _config("categorical", {"categories": _SENTINEL})
        else:
            child = {"strategy": "categorical", "strategy_config": {"categories": _SENTINEL}}
            cfg = _nested(child, rules=form == "rule")
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(cfg)
        assert exc.value.code == "categorical_categories_not_list"
        assert "wrong type; expected a list, got string" in exc.value.message
        assert _SENTINEL not in str(exc.value)
        assert "SENTINEL" not in str(exc.value)

    @pytest.mark.parametrize(
        ("provider_config", "code"),
        [
            ({"from_profile": True, "categories": _SENTINEL}, "categorical_categories_missing"),
            ({}, "categorical_categories_missing"),
        ],
        ids=["from_profile", "missing"],
    )
    def test_the_other_refusals_omit_the_literal(
        self, provider_config: dict[str, Any], code: str
    ) -> None:
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(_config("categorical", provider_config))
        assert exc.value.code == code
        assert "SENTINEL" not in str(exc.value)

    def test_runtime_backstop_omits_a_bare_string_categories(self) -> None:
        """The one runtime validation (both routes call it) prints the type, not the value."""
        from decoy_engine.execution._errors import StrategyError
        from decoy_engine.execution._strategies._categorical import _categorical_config

        with pytest.raises(StrategyError) as exc:
            _categorical_config({"categories": _SENTINEL})
        assert exc.value.code == "categorical_categories_not_list"
        assert "str" in str(exc.value)
        assert "SENTINEL" not in str(exc.value)

    @pytest.mark.parametrize("form", ["top_level", "single_child", "rule"])
    def test_a_mixed_label_list_is_refused_value_free_at_compile(self, form: str) -> None:
        labels = [1, "PRIVATE_CATEGORY_MARKER"]
        if form == "top_level":
            cfg = _config("categorical", {"categories": labels})
        else:
            child = {"strategy": "categorical", "strategy_config": {"categories": labels}}
            cfg = _nested(child, rules=form == "rule")
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(cfg)
        assert exc.value.code == "categorical_categories_not_list"
        assert "PRIVATE_CATEGORY_MARKER" not in str(exc.value)


class TestGatedLabelKind:
    """Under `when`, kept source values sit beside the labels, so the kinds must match."""

    @staticmethod
    def _gated(labels: list[Any]) -> dict[str, Any]:
        cfg = _config("categorical", {"categories": labels})
        cfg["tables"][0]["columns"][0]["when"] = "c == 'picked'"
        return cfg

    def test_a_label_of_another_kind_than_a_known_source_is_refused_value_free(self) -> None:
        from decoy_engine.contracts.column_shape import ColumnShape

        shapes = {("t", "c"): ColumnShape.TEXT}
        with pytest.raises(PlanCompileError) as exc:
            check_categorical_categories(self._gated([7]), shapes)
        assert "source is str, labels are int" in str(exc.value)
        check_categorical_categories(self._gated(["X"]), shapes)  # same kind: no raise
        check_categorical_categories(self._gated([7]), {("t", "c"): ColumnShape.UNKNOWN})
