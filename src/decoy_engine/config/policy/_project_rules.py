"""The rule file of a project: a list of `PolicyRule` and the selector keys a scan can match.

A rule file is the F16 rule model in its own document (`kind: decoy-rules/v1`), read at scaffold
time by `decoy init`. A scanned column has a table name, a column name and the detector id of the
scan's own suggestion, and no tag, declared type or relationship role, so a selector may use only
`table`, `column` and `classification`. A key that could never match would fail silently, so the
file refuses it by rule id and key. The refusal text is fixed registry text plus the rule id
(a slug) and the key name (one of a closed set).
"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from decoy_engine import reasons
from decoy_engine.config.policy._policy import MAX_RULES, PolicyRule

__all__ = ["ProjectRules"]

SCAN_SELECTOR_KEYS: Final = frozenset({"table", "column", "classification"})


class _ScanRule(PolicyRule):
    """A `PolicyRule` whose selector uses only the keys a scan can read."""

    @model_validator(mode="after")
    def _selector_keys_are_scannable(self) -> _ScanRule:
        unusable = sorted(self.select.present_keys() - SCAN_SELECTOR_KEYS)
        if unusable:
            summary = reasons.lookup(str(reasons.config.POLICY_SELECTOR_INVALID))[0].summary
            raise PydanticCustomError(
                str(reasons.config.POLICY_SELECTOR_INVALID),
                "{summary} Rule {rule} uses {key}, which a scan cannot match.",
                {"summary": summary, "rule": self.id, "key": unusable[0]},
            )
        return self


class ProjectRules(BaseModel):
    """Experimental: one rule file, `kind: decoy-rules/v1` and a list of rules.

    Strict: unknown keys are refused, and a file holds at most `MAX_RULES` rules. Rule ids must
    be unique across the files of one area; `parse_rule_set` checks that, as one file cannot.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    kind: Literal["decoy-rules/v1"]
    rules: list[_ScanRule] = Field(max_length=MAX_RULES)
