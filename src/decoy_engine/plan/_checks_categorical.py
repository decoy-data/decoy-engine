"""Plan-compile check for categorical (mask) columns (Sprint 13 / coercion-13, S3).

Added as its own module to avoid growing plan/_checks.py past its size
ceiling (see the SP-10 comment in tests/sentry/test_module_size.py).

Sprint 13 GATE-1 Q4 (PO-approved, 2026-07-03): close the sibling silent-
corruption leak in the same pass as truncate. `CategoricalStrategyHandler.run`
(`execution/_strategies/_categorical.py`) does
``categories = list(cfg.get("categories", []))``. When ``categories`` is a
plain string (e.g. the Studio picker's free-text field emitted with no
coercion), ``list(...)`` iterates its CHARACTERS rather than raising or
treating it as one category: the output silently becomes single characters
resampled from the string, not the configured category set. This module
rejects that shape at compile time. The handlers additionally raise
`StrategyError` on the same shape as a defense-in-depth backstop.

`from_profile: true` is refused (MASK-VALUE-KEYED): a masking rule draws from categories fixed
in the rule, never from the other source values.

This module exports exactly one function: `check_categorical_categories`.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    Expected,
    Name,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._error_base import raise_bare
from decoy_engine.contracts.column_shape import ColumnShape, ColumnShapes
from decoy_engine.contracts.value_keyed import category_label_kind
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._strategy_sites import strategy_sites

_SHAPE_KIND = {ColumnShape.TEXT: "str", ColumnShape.INTEGER: "int", ColumnShape.FLOAT: "float"}


def _check_gated_label_kind(
    col_entry: dict[str, Any],
    pc: dict[str, Any],
    categories: Any,
    shapes: ColumnShapes | None,
    table_name: Any,
    col_name: Any,
) -> None:
    """Under a `when`, rows the gate leaves keep their source values beside the labels, so the
    label kind must be the source column's kind. Refused here when the source kind is known;
    the gate's write-back refuses the same mix at run time when it is not."""
    if not col_entry.get("when") or shapes is None:
        return
    if not isinstance(categories, (list, tuple)) or not categories:
        return
    source_kind = _SHAPE_KIND.get(shapes.get((str(table_name), str(col_name)), ColumnShape.UNKNOWN))
    label_kind = category_label_kind(categories)
    if source_kind is None or label_kind is None or source_kind == label_kind:
        return
    refusal = config_refusal(
        config_root_position(
            "tables", Name(table_name), "columns", Name(col_name), "provider_config", "categories"
        ),
        Problem.MISMATCH,
        hint=(
            f"Under 'when' the labels must be of the source column's kind "
            f"(source is {source_kind}, labels are {label_kind})"
        ),
    )
    raise_bare(refusal_error(reasons.plan.CATEGORICAL_CATEGORIES_NOT_LIST, refusal))


def check_categorical_categories(
    config: dict[str, Any], shapes: ColumnShapes | None = None
) -> None:
    """Reject categorical (mask) columns whose categories cannot be parsed as a list.

    Compile-check ownership table row #24 (Sprint 13 / coercion-13 S3,
    GATE-1 Q4, 2026-07-03). Two failure modes, both config-only:

    1. `categories` is present but not a list/tuple (most notably a plain
       string): `list("gold,silver")` iterates characters, silently
       corrupting the output instead of raising or masking with the
       intended category set. Raises `categorical_categories_not_list`.
    2. `categories` is missing, `None`, or an empty list/tuple: the handler
       already raises `StrategyError(categorical_requires_categories)` at
       execution time; surfacing it at compile time gives the same signal
       before a run starts. Raises `categorical_categories_missing`.

    A truthy `from_profile` is refused first, under `categorical_categories_missing`.
    A nested child's `strategy_config` is checked the same way.

    Config-only (no profile, no source data): safe to run in both compile
    branches and in `run_config_only_checks`. Validation never mutates
    (per engine rule).

    Args:
        config: Raw pipeline config dict.

    Raises:
        PlanCompileError: `categories` is not a proper non-empty list and
            `from_profile` is not set.
    """
    tables = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    for table_entry in tables:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in table_entry.get("columns", []) or []:
            if not isinstance(col_entry, dict):
                continue
            if col_entry.get("strategy") != "categorical":
                continue
            col_name = col_entry.get("name", "?")
            pc = col_entry.get("provider_config")
            if not isinstance(pc, dict):
                pc = {}

            at_categories = config_root_position(
                "tables",
                Name(table_name),
                "columns",
                Name(col_name),
                "provider_config",
                "categories",
            )
            if pc.get("from_profile"):
                # A masking rule draws from categories fixed in the rule; deriving them (and
                # weights) from the other source values would key the draw on the data around it.
                at_profile = config_root_position(
                    "tables",
                    Name(table_name),
                    "columns",
                    Name(col_name),
                    "provider_config",
                    "from_profile",
                )
                refusal = config_refusal(
                    at_profile,
                    Problem.NOT_ALLOWED,
                    hint="A masking categorical rule needs a fixed 'categories' list written in the rule",
                )
                raise_bare(refusal_error(reasons.plan.CATEGORICAL_CATEGORIES_MISSING, refusal))

            categories = pc.get("categories")

            if categories is not None and not isinstance(categories, (list, tuple)):
                # Value-free: the refusal names the position and the kind of value, never the value.
                refusal = config_refusal(
                    at_categories, Problem.WRONG_TYPE, expected=Expected.LIST, got=categories
                )
                raise_bare(refusal_error(reasons.plan.CATEGORICAL_CATEGORIES_NOT_LIST, refusal))

            if (
                isinstance(categories, (list, tuple))
                and categories
                and category_label_kind(categories) is None
            ):
                # One allowlist (`category_label_kind`): all strings, all integers or all floats.
                refusal = config_refusal(
                    at_categories,
                    Problem.WRONG_TYPE,
                    expected=Expected.LIST,
                    hint="Labels must be all strings, all integers (int64) or all floats",
                )
                raise_bare(refusal_error(reasons.plan.CATEGORICAL_CATEGORIES_NOT_LIST, refusal))

            _check_gated_label_kind(col_entry, pc, categories, shapes, table_name, col_name)

            if categories is None or len(categories) == 0:
                refusal = config_refusal(
                    at_categories, Problem.MISSING, expected=Expected.NON_EMPTY_LIST
                )
                raise_bare(refusal_error(reasons.plan.CATEGORICAL_CATEGORIES_MISSING, refusal))
    # A nested child (the single form or a rule) is held to the same checks as a top-level column:
    # the site walk finds each categorical child and the body above runs on it as a plain column.
    # Its `path` names the column's `provider_config`, as the child carries no column of its own.
    children = [
        site for site in strategy_sites(config) if site.nested and site.strategy == "categorical"
    ]
    if children:
        check_categorical_categories(
            {
                "tables": [
                    {
                        "name": site.table,
                        "columns": [
                            {
                                "name": site.column,
                                "strategy": "categorical",
                                "provider_config": site.config,
                            }
                        ],
                    }
                    for site in children
                ]
            }
        )
