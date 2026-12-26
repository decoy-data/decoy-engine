"""The one reader of a nested column's child strategy and child config.

A `nested` column keeps its child under `provider_config` (`target`, `strategy`,
`strategy_config`, `namespace`), or a list of them under `rules`. Every site that needs the child
calls `nested_children` instead of reading those keys, so a new child form reaches every site at
once.
`tests/sentry/defects/test_nested_child_choke_point.py` fails on a module that reads the keys
itself.

The reader takes the provider-config mapping, not a column entry: the multi-table runner reads
the child from a seed's provider config, which has no column around it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

SINGLE_FORM_PATH: Final = "provider_config"
UNSET: Final = object()


@dataclass(frozen=True)
class NestedChild:
    """One child strategy of a nested column.

    Values are the raw config values: a site that validates them keeps doing so, so a refusal
    keeps its code and text. `index` is `None` for the single form. `config_path` is the prefix
    a refusal path uses below the column, so the single form keeps its path text exactly.
    """

    index: int | None
    target: Any
    strategy: Any
    strategy_config: Any
    namespace: Any
    references: tuple[Any, ...]
    config_path: str
    # The child's own `strategy_config.provider`, `UNSET` when the key is absent. The single form
    # reads it for a faker child only; another strategy's config is left as written.
    provider: Any = UNSET


def nested_children(provider_config: Mapping[str, Any]) -> tuple[NestedChild, ...]:
    """The children of a nested column: one per rule for the `rules` form, else the single child.

    A `rules` value that is empty or not a list gives no children; the plan check refuses it
    before a run, and the handler fails closed if one still arrives.
    """
    if "rules" in provider_config:
        rules = provider_config["rules"]
        return (
            tuple(_rule_child(i, r) for i, r in enumerate(rules)) if isinstance(rules, list) else ()
        )
    strategy = provider_config.get("strategy")
    cfg = provider_config.get("strategy_config")
    return (
        NestedChild(
            index=None,
            target=provider_config.get("target"),
            strategy=strategy,
            strategy_config=cfg,
            namespace=provider_config.get("namespace"),
            references=(),
            config_path=SINGLE_FORM_PATH,
            provider=_own_provider(cfg) if strategy == "faker" else UNSET,
        ),
    )


def _own_provider(strategy_config: Any) -> Any:
    if not isinstance(strategy_config, Mapping):
        return UNSET
    return strategy_config.get("provider", UNSET)


def _rule_child(index: int, rule: Any) -> NestedChild:
    get = rule.get if isinstance(rule, Mapping) else (lambda _key: None)
    return NestedChild(
        index=index,
        target=get("target"),
        strategy=get("strategy"),
        strategy_config=get("strategy_config"),
        namespace=get("namespace"),
        references=(),
        config_path=f"{SINGLE_FORM_PATH}.rules[{index}]",
        provider=_own_provider(get("strategy_config")),
    )


def effective_provider(child: NestedChild, column_provider: str | None) -> str | None:
    """The provider a child runs with: the one precedence rule for plan checks and the handler.

    The child's own `strategy_config.provider` wins (the plan refuses a single form whose column
    names a different one). When that key is present but is not a non-blank string the answer is
    `None`, never the column's provider, so a bad value is not hidden. An absent key uses the
    column's provider.
    """
    if child.provider is UNSET:
        return column_provider if isinstance(column_provider, str) else None
    own = child.provider
    return own if isinstance(own, str) and own.strip() else None


@dataclass(frozen=True)
class EffectiveChild:
    """What a child runs with once the column's inherited settings are applied."""

    provider: str | None
    strategy_config: Any
    cardinality_mode: Any


def effective_child(
    child: NestedChild, column_provider: str | None, column_cardinality_mode: Any
) -> EffectiveChild:
    """The one place a child's provider, config and cardinality mode are resolved.

    Execution builds the child seed from this and the plan checks read the same values from each
    strategy site, so a check cannot accept a child that the run then refuses. A child's own
    `provider` key routes the provider and is not a setting the child passes on, so it is removed
    from the config. The cardinality mode is the column's: a child has no mode of its own.
    """
    config = child.strategy_config
    if (child.index is not None or child.provider is not UNSET) and isinstance(config, Mapping):
        config = {k: v for k, v in config.items() if k != "provider"}
    return EffectiveChild(
        effective_provider(child, column_provider), config, column_cardinality_mode
    )
