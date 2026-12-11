"""Pipeline `policy` block: selectors, 5-level precedence and expansion (F16, row 81).

Exported here and not from `decoy_engine.config` or the top-level package. The production caller
is the `PipelineConfig` validator (slice E3); until then these names are used by tests only.
"""

from __future__ import annotations

from decoy_engine.config.policy._expand import (
    POLICY_EXPANSION_SCHEMA,
    DecisionSource,
    ExpansionInputs,
    FieldDecision,
    PolicyExpansion,
    RuleMatch,
    RulePick,
    expand_policy,
    expansion_to_dict,
    pick_rule,
)
from decoy_engine.config.policy._policy import (
    ColumnDecision,
    DisguisePin,
    PolicyConfig,
    PolicyRule,
    Prohibition,
)
from decoy_engine.config.policy._precedence import PrecedenceLevel, selector_level
from decoy_engine.config.policy._prohibit import ProhibitionMatch
from decoy_engine.config.policy._project_rules import ProjectRules
from decoy_engine.config.policy._selectors import FieldFacts, Selector

__all__ = [
    "POLICY_EXPANSION_SCHEMA",
    "ColumnDecision",
    "DecisionSource",
    "DisguisePin",
    "ExpansionInputs",
    "FieldDecision",
    "FieldFacts",
    "PolicyConfig",
    "PolicyExpansion",
    "PolicyRule",
    "PrecedenceLevel",
    "Prohibition",
    "ProhibitionMatch",
    "ProjectRules",
    "RuleMatch",
    "RulePick",
    "Selector",
    "expand_policy",
    "expansion_to_dict",
    "pick_rule",
    "selector_level",
]
