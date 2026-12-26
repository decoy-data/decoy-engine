"""One row of a closed option list: a name and the options it reads, as engine-owned text.

`transforms.option_lists` holds the rows of the mask strategies and `providers_v2.option_lists`
those of the built-in providers. The names are `SafeText`, so the plan check that refuses an unknown
option (`plan/checks/_option_keys.py`) can put them in its message.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from decoy_engine._safe_text import SafeText

__all__ = ["OptionRow", "option_row", "option_table"]


@dataclass(frozen=True)
class OptionRow:
    """A strategy, provider or option, and the names of the options it reads."""

    name: SafeText
    options: tuple[SafeText, ...]

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(str(option) for option in self.options)


def option_row(name: object, *options: object) -> OptionRow:
    """A row of `SafeText.const` values."""
    return OptionRow(cast(SafeText, name), cast("tuple[SafeText, ...]", options))


def option_table(*rows: OptionRow) -> Mapping[str, OptionRow]:
    """The rows by name."""
    return {str(row.name): row for row in rows}
