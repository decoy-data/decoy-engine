"""One row of a closed option list: a name and the options it reads, as engine-owned text.

`transforms.option_lists` holds the rows of the mask strategies and `providers_v2.option_lists`
those of the built-in providers. The names are `SafeText`, so the plan check that refuses an unknown
option (`plan/checks/_option_keys.py`) can put them in its message.

An `OptionSpec` describes one option: its type, valid values, default and what a null means. The
description is data. A rule that has an owner elsewhere is pointed to, not copied. Plan compile
judges the options with `Checked.ROW` from their description (`plan/checks/_option_values.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, cast

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText

__all__ = [
    "Checked",
    "NullMeans",
    "OptionRow",
    "OptionSpec",
    "OptionType",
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


@dataclass(frozen=True)
class OptionSpec:
    """One option of a strategy. `name` is a `SafeText`.

    `choices` are the only values of a text option; as `SafeText` they can be shown. `minimum` and
    `maximum` bound a number. `valid` says in words what is valid when type and choices do not.
    `rule` returns the reason code of a value that has the right type and is still wrong, given all
    options of the mapping. `owner` names the code that holds the rule, as `module:name`.
    `names_column` marks text that names a column of the table, except when the option and value
    of `any_text_when` are set. `excludes` are options that cannot be set beside this one.
    `weakens` marks an option whose wrong value would have shown more than the config asks for.
    `reason` is the code of a wrong value and `missing` that of a required option that is not set,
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
    rule: Callable[[Mapping[str, Any]], str | None] | None = None
    owner: str | None = None
    checked: Checked = Checked.PART
    names_column: bool = False
    any_text_when: tuple[str, str] | None = None
    excludes: tuple[str, ...] = ()
    weakens: bool = False
    reason: str = reasons.plan.STRATEGY_OPTION_VALUE_INVALID
    missing: str | None = None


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


def option_row(name: object, *options: object) -> OptionRow:
    """A row of `SafeText.const` values. An option is an `OptionSpec`, or its bare name."""
    specs = tuple(
        option if isinstance(option, OptionSpec) else OptionSpec(option) for option in options
    )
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
