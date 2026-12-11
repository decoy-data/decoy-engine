"""Rule sets for `decoy init`: parse and check the rule files of one area.

A rule file (`ProjectRules`, `kind: decoy-rules/v1`) holds `PolicyRule` entries. A rule may set
exactly what a reviewer can write by hand for a column, so `parse_rule_set` checks every rule
against the strategy catalog at load time with the review's own entry writer, `column_entry`. It
flattens the rule decision into review options (the inverse of the placement `column_entry` does,
driven by each catalog option's `location`), builds an entry, and checks that the entry reads back
as the same decision. A rule that names an unknown or not offered strategy, an option the strategy
does not declare, a wrong value or a reserved namespace is refused at load, with the area and the
rule id.

The problems of all files of an area are reported together as one `ValidationError`. A file
whose structure is wrong is reported before its rules are checked against the catalog. A message holds the
area, a file name, a rule id (a slug), a catalog option name and fixed text. A location holds
fixed field names and list positions, and shows any other key as `<key>`. No cell value and no
value from a rule file is in either.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from pydantic import ValidationError as _ModelError
from pydantic_core import InitErrorDetails, PydanticCustomError, ValidationError

from decoy_engine import reasons
from decoy_engine.config import refuse_namespace_placeholder
from decoy_engine.config.policy import (
    ColumnDecision,
    PolicyRule,
    PrecedenceLevel,
    ProjectRules,
    selector_level,
)
from decoy_engine.execution import StrategyInfo, strategy_catalog
from decoy_engine.validation.starter_review import ReviewInputError, column_entry

__all__ = ["RuleSet", "parse_rule_set"]

_PROBE_COLUMN: Final = "column"
_NER_PREFIX: Final = "ner_"
_BLOCK = str(reasons.config.POLICY_BLOCK_INVALID)
_SELECTOR = str(reasons.config.POLICY_SELECTOR_INVALID)
_CLASSIFICATION = str(reasons.config.POLICY_UNKNOWN_CLASSIFICATION)
_ENTRY = str(reasons.config.ENTRY_INVALID)
_RULE_CODES: Final = frozenset({_BLOCK, _SELECTOR, _CLASSIFICATION, _ENTRY})
# The decision members a rule carries beside the strategy and the namespace. Each is read by a
# catalog option of the same name at the `column` location, and is passed only when it differs
# from the `ColumnDecision` default.
_COLUMN_MEMBERS: Final = ("provider", "deterministic", "allow_collisions")
# Names a location may show: the field names of the rule file. Any other key shows as `<key>`.
_FIXED_NAMES: Final = frozenset(
    {"kind", "rules", "id", "select", "why", "table", "column", "classification"}
    | set(ColumnDecision.model_fields)
)
# The `Slug` shape of a rule id. A rule id is shown in a message only when it matches.
_RULE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

_Problem = tuple[str, tuple[str | int, ...], str]


@dataclass(frozen=True)
class RuleFile:
    """One checked rule file: its name and its rules, in file order."""

    name: str
    rules: tuple[PolicyRule, ...]


@dataclass(frozen=True)
class RuleSet:
    """Experimental: the checked rule files of one area (`client`, `global` or `file`).

    `levels` maps each rule id to its precedence level. Rule ids are unique inside the area.
    """

    area: str
    files: tuple[RuleFile, ...]
    levels: Mapping[str, PrecedenceLevel]

    @property
    def rules(self) -> tuple[PolicyRule, ...]:
        """Every rule of the area: files in the order given, rules in file order."""
        return tuple(rule for file in self.files for rule in file.rules)


def parse_rule_set(area: str, files: Sequence[tuple[str, Any]]) -> RuleSet:
    """Experimental: check the parsed files of one area and return the `RuleSet`.

    `files` holds `(file name, parsed YAML document)` pairs; the caller reads the files. Raises
    one `pydantic_core.ValidationError` that lists every problem of the area.
    """
    _require_text(area)
    catalog = {info.name: info for info in strategy_catalog()}
    problems: list[_Problem] = []
    seen: set[str] = set()
    parsed: list[RuleFile] = []
    for name, document in files:
        _require_text(name)
        model, found = _model_of(area, name, document)
        problems.extend(found)
        if model is None:
            continue
        for index, rule in enumerate(model.rules):
            loc = (area, name, "rules", index)
            if rule.id in seen:
                text = _text(area, name, rule.id, _BLOCK, "The id is used twice in the area.")
                problems.append((_BLOCK, (*loc, "id"), text))
            seen.add(rule.id)
            detail = _catalog_problem(rule, catalog)
            if detail is not None:
                problems.append((_ENTRY, loc, _text(area, name, rule.id, _ENTRY, detail)))
        parsed.append(RuleFile(name, tuple(model.rules)))
    if problems:
        details: list[InitErrorDetails] = [
            {"type": PydanticCustomError(code, "{text}", {"text": text}), "loc": loc, "input": None}
            for code, loc, text in problems
        ]
        raise ValidationError.from_exception_data("RuleSet", details)
    rules = [rule for file in parsed for rule in file.rules]
    levels = MappingProxyType({rule.id: selector_level(rule.select) for rule in rules})
    return RuleSet(area, tuple(parsed), levels)


def _require_text(value: object) -> None:
    """The caller passes a printable area slug and file name; anything else is a code error."""
    if not isinstance(value, str) or not value or not value.isprintable():
        raise ValueError("an area and a file name must be non-empty printable text")


def _text(area: str, file: str, rule_id: str | None, code: str, detail: str) -> str:
    where = f"area {area}, file {file}" + (f", rule {rule_id}" if rule_id else "")
    return f"{where}: {reasons.lookup(code)[0].summary} {detail}".rstrip()


def _model_of(area: str, name: str, document: Any) -> tuple[ProjectRules | None, list[_Problem]]:
    if not isinstance(document, Mapping):
        text = _text(area, name, None, _BLOCK, "The file is not a mapping.")
        return None, [(_BLOCK, (area, name), text)]
    try:
        return ProjectRules.model_validate(dict(document)), []
    except _ModelError as err:
        lines = err.errors(include_input=False, include_url=False, include_context=False)
    found: list[_Problem] = []
    for line in lines:
        raw_loc = line["loc"]
        loc = tuple(p if isinstance(p, int) or p in _FIXED_NAMES else "<key>" for p in raw_loc)
        own_code = line["type"] in _RULE_CODES
        code = line["type"] if own_code else (_SELECTOR if "select" in raw_loc else _BLOCK)
        # A coded line carries fixed registry text; a built-in pydantic line carries nothing safe.
        detail = line["msg"] if own_code else "The value has the wrong shape or an unknown key."
        text = _text(area, name, _rule_id(document, raw_loc), code, detail)
        found.append((code, (area, name, *loc), text))
    return None, found


def _rule_id(document: Mapping[str, Any], loc: tuple[str | int, ...]) -> str | None:
    """The id of the rule at `loc`, when the file gives one that has the slug shape."""
    rules = document.get("rules")
    if len(loc) < 2 or loc[0] != "rules" or not isinstance(loc[1], int):
        return None
    if not isinstance(rules, list) or not 0 <= loc[1] < len(rules):
        return None
    rule = rules[loc[1]]
    rule_id = rule.get("id") if isinstance(rule, Mapping) else None
    if isinstance(rule_id, str) and _RULE_ID.fullmatch(rule_id):
        return rule_id
    return None


def _catalog_problem(rule: PolicyRule, catalog: Mapping[str, StrategyInfo]) -> str | None:
    """Why the review would not write this rule as a column entry, or None when it would."""
    decision = rule.decision()
    info = catalog.get(rule.strategy)
    if info is None or not info.offer_in_wizard:
        return "The strategy is unknown or not offered for review."
    options = _flatten(decision, info)
    if isinstance(options, str):
        return options
    try:
        refuse_namespace_placeholder(rule.namespace)
    except PydanticCustomError:
        return "Option: namespace. The namespace holds a reserved placeholder."
    refused: str | None = None
    try:
        entry = column_entry(
            rule.strategy, _PROBE_COLUMN, options=options, namespace=rule.namespace
        )
    except ReviewInputError as err:
        # The cause text stays with the review; the option key names where the rule is wrong.
        refused = "The review does not accept the rule." + (
            f" Option: {err.option}." if err.option else ""
        )
    if refused is not None:
        return refused
    return None if _reads_back(entry, decision) else "The entry does not read back as the rule."


def _flatten(decision: ColumnDecision, info: StrategyInfo) -> dict[str, Any] | str:
    """The review options that say `decision`, or the reason a catalog option is missing.

    The inverse of the placement in `column_entry`: a `column` option reads the decision member of
    that name, a `provider_config` option reads that key, and a `provider_config.ner` option named
    `ner_<k>` reads `provider_config["ner"][<k>]`. A refusal never repeats a key the file chose.
    """
    offered = {(o.location, o.name) for o in info.options}
    options: dict[str, Any] = {}
    for member in _COLUMN_MEMBERS:
        value = getattr(decision, member)
        if value == ColumnDecision.model_fields[member].default:
            continue
        if ("column", member) not in offered:
            return f"Option: {member}. The strategy does not offer it."
        options[member] = value
    for key, value in decision.provider_config.items():
        if key == "ner" and isinstance(value, Mapping):
            pairs = [("provider_config.ner", _NER_PREFIX + str(k), v) for k, v in value.items()]
        else:
            pairs = [("provider_config", key, value)]
        for location, name, item in pairs:
            if (location, name) not in offered or name in options:
                return "A provider_config key is not an option the strategy offers."
            options[name] = item
    return options


def _reads_back(entry: Mapping[str, Any], decision: ColumnDecision) -> bool:
    """True when the entry, cut to the `ColumnDecision` fields, equals the rule's decision.

    The one allowed difference is the namespace `column_entry` fills in (the column name) when
    the rule gives none and the strategy needs one.
    """
    own = {k: entry[k] for k in ColumnDecision.model_fields if k in entry}
    try:
        got = ColumnDecision.model_validate(own, strict=False)
    except _ModelError:
        return False
    if decision.namespace is None and got.namespace == _PROBE_COLUMN:
        got = got.model_copy(update={"namespace": None})
    return got == decision
