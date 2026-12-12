"""Rule sets for `decoy init`: parse and check the rule files of one area.

A rule file (`kind: decoy-rules/v1`) holds `PolicyRule` entries. A rule may set exactly what a
reviewer can write by hand for a column, so `parse_rule_set` checks every rule against the strategy
catalog at load time with the review's own entry writer, `column_entry`. It flattens the rule
decision into review options (the inverse of the placement `column_entry` does, driven by each
catalog option's `location`), builds an entry, and checks that the entry reads back as the same
decision. A rule that names an unknown or not offered strategy, an option the strategy does not
declare, a wrong value or a reserved namespace is refused at load.

`parse_rule_set` is the one validation boundary; the file model is private to this module. The
problems of all files of an area are reported together as one `ValidationError`. A file whose
structure is wrong is reported before its rules are checked against the catalog.

Nothing the file author chose reaches a message or a location: no file name, rule id, mapping key
or value. A file is named by its position in `files`, a rule by its position in the file's `rules`
list (both 0-based), and a location holds only the fixed area name, those positions and fixed field
names. The caller maps positions back to names under its own display rule.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic import ValidationError as _ModelError
from pydantic_core import InitErrorDetails, PydanticCustomError, ValidationError

from decoy_engine import reasons
from decoy_engine.config import refuse_namespace_placeholder
from decoy_engine.config.policy import (
    ColumnDecision,
    PolicyRule,
    PrecedenceLevel,
    Selector,
    selector_level,
)
from decoy_engine.execution import StrategyInfo, strategy_catalog
from decoy_engine.safe_output import validation_structure
from decoy_engine.validation.starter_review import ReviewInputError, column_entry

__all__ = ["RuleSet", "parse_rule_set"]

AREAS: Final = frozenset({"client", "global", "file"})
_MAX_RULES: Final = 200
_SCAN_SELECTOR_KEYS: Final = frozenset({"table", "column", "classification"})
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
# The shape of a rule file, for `_safe_loc`: a dict is an object with declared fields, a one-item
# tuple is a list of that item, and None is a leaf or a mapping the author keys freely.
_Node = dict[str, Any] | tuple[Any] | None
_SELECT: Final[_Node] = {
    name: ((None,) if name in ("classification", "tag", "logical_type", "role") else None)
    for name in Selector.model_fields
}
_RULE: Final[_Node] = {name: None for name in PolicyRule.model_fields} | {"select": _SELECT}
_FILE: Final[_Node] = {"kind": None, "rules": (_RULE,)}

_SELECTOR_HINT: Final = "A rule selects with table, column and classification only."
_SHAPE_HINT: Final = "The value has the wrong shape or an unknown key."

_Problem = tuple[str, tuple[str | int, ...], str]


class _ScanRule(PolicyRule):
    """A `PolicyRule` whose selector uses only the keys a scan can read."""

    @model_validator(mode="after")
    def _selector_keys_are_scannable(self) -> _ScanRule:
        unusable = sorted(self.select.present_keys() - _SCAN_SELECTOR_KEYS)
        if unusable:
            summary = reasons.lookup(_SELECTOR)[0].summary
            raise PydanticCustomError(
                _SELECTOR,
                "{summary} A scan cannot match the key {key}.",
                {"summary": summary, "key": unusable[0]},
            )
        return self


class _RuleFileModel(BaseModel):
    """One rule file, strict: unknown keys are refused and at most 200 rules."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    kind: Literal["decoy-rules/v1"]
    rules: list[_ScanRule] = Field(max_length=_MAX_RULES)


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
        """Every rule of the area, with files in the order given and rules in file order."""
        return tuple(rule for file in self.files for rule in file.rules)


def parse_rule_set(area: str, files: Sequence[tuple[str, Any]]) -> RuleSet:
    """Experimental: check the parsed files of one area and return the `RuleSet`.

    `area` is `client`, `global` or `file`. `files` holds `(file name, parsed YAML document)`
    pairs; the caller reads the files, and the names are kept on the result and never shown in an
    error. Raises one `pydantic_core.ValidationError` that lists every problem of the area.
    """
    if area not in AREAS:
        raise ValueError("the area must be client, global or file")
    catalog = {info.name: info for info in strategy_catalog()}
    problems: list[_Problem] = []
    seen: set[str] = set()
    parsed: list[RuleFile] = []
    for position, (name, document) in enumerate(files):
        if not isinstance(name, str) or not name or not name.isprintable():
            raise ValueError("a file name must be non-empty printable text")
        model = _model_of(area, position, document, problems)
        if model is None:
            continue
        for index, rule in enumerate(model.rules):
            if rule.id in seen:
                problems.append(
                    _problem(
                        area, position, _BLOCK, ("rules", index, "id"), "The id is used twice."
                    )
                )
            seen.add(rule.id)
            detail = _catalog_problem(rule, catalog)
            if detail is not None:
                problems.append(_problem(area, position, _ENTRY, ("rules", index), detail))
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


def _safe_loc(raw: Sequence[str | int]) -> tuple[str | int, ...]:
    """The one sanitizer: walk the location down the shape of a rule file. A part stays only when
    it is a declared field at that position, or a list position right after a declared list
    field. Every other part (an unknown key, a mapping key, anything below one) is `<key>`."""
    out: list[str | int] = []
    node: _Node = _FILE
    for part in raw:
        if isinstance(node, dict) and isinstance(part, str) and part in node:
            out.append(part)
            node = node[part]
        elif isinstance(node, tuple) and isinstance(part, int) and not isinstance(part, bool):
            out.append(part)
            node = node[0]
        else:
            out.append("<key>")
            node = None
    return tuple(out)


def _problem(area: str, file: int, code: str, loc: Sequence[str | int], detail: str) -> _Problem:
    """One problem at a location that is already safe (built by hand from positions and fixed
    names, or returned by `_safe_loc`), with fixed text naming the file and rule positions."""
    where = f"area {area}, file {file}"
    if len(loc) > 1 and loc[0] == "rules" and isinstance(loc[1], int):
        where += f", rule {loc[1]}"
    summary = reasons.lookup(code)[0].summary
    return code, (area, file, *loc), f"{where}: {summary} {detail}".rstrip()


def _model_of(
    area: str, file: int, document: Any, problems: list[_Problem]
) -> _RuleFileModel | None:
    if not isinstance(document, Mapping):
        problems.append(_problem(area, file, _BLOCK, (), "The file is not a mapping."))
        return None
    try:
        return _RuleFileModel.model_validate(dict(document))
    except _ModelError as err:
        lines = validation_structure(err)
    for err_type, raw_loc in lines:
        # The one read of a raw location: everything after this reads the safe one.
        loc = _safe_loc(raw_loc)
        own = err_type in _RULE_CODES
        in_selector = len(loc) > 2 and loc[0] == "rules" and loc[2] == "select"
        code = err_type if own else (_SELECTOR if in_selector else _BLOCK)
        # The text is the registry summary plus fixed text chosen by the code, never pydantic's.
        detail = _SELECTOR_HINT if code in (_SELECTOR, _CLASSIFICATION) else _SHAPE_HINT
        problems.append(_problem(area, file, code, loc, detail))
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
