"""One row of a closed option list: a name and the options it reads, as engine-owned text.

`transforms.option_lists` holds the rows of the mask strategies and `providers_v2.option_lists`
those of the built-in providers. The names are `SafeText`, so the plan check that refuses an unknown
option (`plan/checks/_option_keys.py`) can put them in its message.

An `OptionSpec` describes one option: its type, valid values, default and what a null means. The
description is data. A rule that has an owner elsewhere is pointed to, not copied. Plan compile
judges the options with `Checked.ROW` from their description (`plan/checks/_option_values.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any, NamedTuple, cast

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText

__all__ = [
    "Checked",
    "NullMeans",
    "OptionProblem",
    "OptionRow",
    "OptionSpec",
    "OptionType",
    "Sibling",
    "joined_names",
    "option_row",
    "option_table",
]


class OptionType(Enum):
    """The exact type of a value as YAML gives it. A boolean is not a number."""

    BOOLEAN = "boolean"
    WHOLE_NUMBER = "whole number"
    NUMBER = "number"
    TEXT = "text"
    LIST = "list"
    MAPPING = "mapping"
    ANY = "any"

    def holds(self, value: Any) -> bool:
        """Whether `value` is of this type. A boolean, a quoted number and `7.0` are not whole
        numbers, and `"false"` is not a boolean."""
        if self is OptionType.BOOLEAN:
            return type(value) is bool
        if self is OptionType.WHOLE_NUMBER:
            return type(value) is int
        if self is OptionType.NUMBER:
            return isinstance(value, (float, Decimal))
        if self is OptionType.TEXT:
            return isinstance(value, str)
        if self is OptionType.LIST:
            return isinstance(value, (list, tuple))
        if self is OptionType.MAPPING:
            return isinstance(value, Mapping)
        return True


class NullMeans(Enum):
    """What a written null does."""

    NOT_SET = "not set"
    REFUSED = "refused"
    # It has an effect of its own (`redact_with: null` writes empty cells) or is not refused before
    # a run yet.
    OWN_EFFECT = "own effect"


class Checked(Enum):
    """Who refuses a wrong value before a run."""

    ROW = "row"  # `check_strategy_options`, from this description
    OWNER = "owner"  # the check of the code that `OptionSpec.owner` names
    PART = "part"  # nobody, for at least one wrong value


class Sibling(NamedTuple):
    """Another option of the same row, and one of its values."""

    option: str
    value: str


class OptionProblem(NamedTuple):
    """Why a value is refused: the reason code, and what is valid in words when the rule can say it
    better than the description."""

    reason: str
    valid: object = None


@dataclass(frozen=True)
class OptionSpec:
    """One option of a strategy. `name` is a `SafeText`.

    `choices` are the only values of a text option; as `SafeText` they can be shown. `minimum` and
    `maximum` bound a number. `valid` says in words what is valid when type and choices do not.
    `rule` returns the reason code or the `OptionProblem` of a value that has the right type and is
    still wrong, given all options of the mapping. `is_missing` says when a required option is not
    set, when that is more than a null, an empty text or an empty list. `owner` names the code that holds the rule,
    as `module:name`.
    `names_column` marks text that names a column of the table, except when the sibling
    `any_text_when` has its value. `excludes` are options that cannot be set beside this one, and
    `null_refused_beside` are options beside which a null is refused.
    `false_means_missing` marks a required option that every false value (`0`, `false`) leaves unset.
    `weakens` marks an option whose wrong value would have shown more than the config asks for.
    `reason` is the code of a wrong value, `range_reason` that of a number outside the bounds when it
    has one of its own, and `missing` that of a required option that is not set,
    which plan compile then reports whoever checks the value.
    """

    name: object
    types: tuple[OptionType, ...] = ()
    default: Any = None
    required: bool = False
    null: NullMeans = NullMeans.REFUSED
    choices: Collection[object] = ()
    minimum: int | None = None
    maximum: int | None = None
    valid: object = None
    rule: Callable[[Mapping[str, Any]], str | OptionProblem | None] | None = None
    is_missing: Callable[[Mapping[str, Any]], bool] | None = None
    owner: str | None = None
    checked: Checked = Checked.PART
    names_column: bool = False
    holds_names: bool = False  # text or a list that names something other than one column
    holds_options: bool = False  # a mapping, or a list of mappings, of further options
    any_text_when: Sibling | None = None
    false_means_missing: bool = False
    excludes: tuple[str, ...] = ()
    null_refused_beside: tuple[str, ...] = ()
    weakens: bool = False
    reason: str = reasons.plan.STRATEGY_OPTION_VALUE_INVALID
    range_reason: str | None = None
    missing: str | None = None

    @property
    def siblings(self) -> tuple[str, ...]:
        """The other options of the row that this description names."""
        when = () if self.any_text_when is None else (self.any_text_when.option,)
        return (*when, *self.excludes, *self.null_refused_beside)

    def not_given(self, written: Mapping[str, Any]) -> bool:
        """Whether a required option is not set."""
        if self.is_missing is not None:
            return self.is_missing(written)
        value = written.get(str(self.name))
        return not value if self.false_means_missing else value in (None, "", [])

    def problem(self, written: Mapping[str, Any]) -> OptionProblem | None:
        """Why the strategy cannot use the value that `written` has for this option, or None.

        Plan compile and the readers of a strategy's own config ask this. Whether a text names a
        column, and what an adapter can draw, needs more than the options and is not judged here."""
        if self.required and self.not_given(written):
            return OptionProblem(self.missing or self.reason)
        if str(self.name) not in written:
            return None
        value = written[str(self.name)]
        if value is None and self.null is NullMeans.NOT_SET:
            return None
        if not any(kind.holds(value) for kind in self.types) or (
            self.choices and value not in map(str, self.choices)
        ):
            return OptionProblem(self.reason)
        found = self.rule(written) if self.rule is not None else None
        if found is not None:
            return OptionProblem(found) if isinstance(found, str) else found
        if (self.minimum is not None and value < self.minimum) or (
            self.maximum is not None and value > self.maximum
        ):
            return OptionProblem(self.range_reason or self.reason)
        return None


@dataclass(frozen=True)
class OptionRow:
    """A strategy, provider or option, and the options it reads."""

    name: SafeText
    specs: tuple[OptionSpec, ...]

    @property
    def options(self) -> tuple[SafeText, ...]:
        return tuple(cast(SafeText, spec.name) for spec in self.specs)

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(str(option) for option in self.options)

    def written(self, options: Mapping[Any, Any]) -> dict[str, Any]:
        """The options of this row that `options` sets. A key the row does not list is left out."""
        return {key: value for key, value in options.items() if key in self.keys}


# Every option of a row whose value is a name: filled as the catalogs build their rows.
_NAME_OPTIONS: set[str] = set()


# Every option of a row whose value holds further options, the only values the name walk enters.
_NESTED_OPTIONS: set[str] = set()


def nested_options() -> frozenset[str]:
    """The option keys whose values are option structures; any other value is a literal."""
    return frozenset(_NESTED_OPTIONS)


def register_name_options(keys: Iterable[str]) -> None:
    """Record option keys whose values are names, for a catalog that builds no `OptionRow`."""
    for key in keys:
        _NAME_OPTIONS.add(key)


def name_options() -> frozenset[str]:
    """The option keys, across all rows built, whose values are names."""
    return frozenset(_NAME_OPTIONS)


def option_row(name: object, *options: object) -> OptionRow:
    """A row of `SafeText.const` values. An option is an `OptionSpec`, or its bare name.

    Raises:
        ValueError: a description names a sibling that the row does not have, or a value that the
            sibling does not take.
    """
    specs = tuple(
        option if isinstance(option, OptionSpec) else OptionSpec(option) for option in options
    )
    by_name = {str(spec.name): spec for spec in specs}
    register_name_options(k for k, s in by_name.items() if s.names_column or s.holds_names)
    for key in (k for k, s in by_name.items() if s.holds_options):
        _NESTED_OPTIONS.add(key)
    for spec in specs:
        if any(sibling not in by_name for sibling in spec.siblings):
            raise ValueError("the description of an option names an option that its row lacks")
        when = spec.any_text_when
        if when is not None and when.value not in map(str, by_name[when.option].choices):
            raise ValueError("the description of an option names a value its sibling does not take")
    return OptionRow(cast(SafeText, name), specs)


def option_table(*rows: OptionRow) -> Mapping[str, OptionRow]:
    """The rows by name."""
    return {str(row.name): row for row in rows}


def joined_names(names: Collection[object]) -> object:
    """`SafeText` names as one text, with a comma between them."""
    listed: object = SafeText.const("")
    for place, name in enumerate(names):
        listed = (
            name
            if place == 0
            else SafeText.literal_template("{a}, {b}", texts={"a": listed, "b": name})
        )
    return listed
