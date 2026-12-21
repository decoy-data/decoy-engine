"""The one locality table the address composites and the table build script share.

The rows are the shipped reference table `us_zip5_city_state` (GeoNames postal codes, CC BY 4.0),
read once per process through the reference-table loader. This module also owns the two
spelling normalizers, so the build script that orders the table and the runtime that looks a
state up agree on one definition (dev-rules/architecture.md: one place for one rule).

The normalizers canonicalize place spellings for lookup only. They never change a value that
is written to the output, and they log nothing, so no cell value can reach a log (F31).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache

from decoy_engine.reference_tables import load_table

_SHIPPED_TABLE = "us_zip5_city_state"
_WHITESPACE = re.compile(r"\s+")


def fold_text(value: str) -> str:
    """Strip, collapse runs of whitespace, casefold. The one spelling fold for places."""
    return _WHITESPACE.sub(" ", value.strip()).casefold()


def city_key(value: str) -> str:
    """The lookup and sort form of a city name."""
    return fold_text(value)


def state_aliases(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Map each folded state code and each folded state name to its code.

    `pairs` holds (code, name) tuples. A spelling that would map to two codes is refused
    here, at build time, not at lookup time.
    """
    aliases: dict[str, str] = {}
    for code, name in pairs:
        for spelling in (code, name):
            folded = fold_text(spelling)
            if aliases.setdefault(folded, code) != code:
                raise ValueError("a state spelling maps to two codes")
    return aliases


def state_code(value: object, aliases: Mapping[str, str] | None = None) -> str | None:
    """The state code for a state spelling, or None when the table does not know it.

    `tx`, ` TX `, `Texas` and `texas` give `TX`. `Tex`, `T.X.`, `N/A`, `AE`, `48`, empty
    text and null give None. Only text is looked up; any other type gives None.
    """
    if not isinstance(value, str):
        return None
    table = locality().state_aliases if aliases is None else aliases
    return table.get(fold_text(value))


@dataclass(frozen=True)
class Locality:
    """The loaded table: (city, state, zip) triples in id order, and the state alias map."""

    triples: tuple[tuple[str, str, str], ...]
    state_aliases: Mapping[str, str]


@lru_cache(maxsize=1)
def locality() -> Locality:
    """Load the locality table once for the process."""
    table = load_table(_SHIPPED_TABLE)
    cities = table.column("city")
    states = table.column("state")
    zips = table.column("zip")
    names = table.column("state_name")
    triples = tuple(zip(cities, states, zips, strict=True))
    aliases = state_aliases(dict.fromkeys(zip(states, names, strict=True)))
    return Locality(triples=triples, state_aliases=aliases)
