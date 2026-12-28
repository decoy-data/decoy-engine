"""Apply `letter_case` to the values a provider draws (`contracts/letter_case.py`).

A value is cased as it leaves the provider, so a pool, a uniqueness check and a row all see the
text that is delivered. A null stays null; any other value that is not text is refused. A byte cap
for a provider's value grows with it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine.contracts.letter_case import apply_letter_case
from decoy_engine.generation.pool._errors import GenerationError

__all__ = ["cased", "cased_provider", "covers_letter_case"]

# The most the map grows the UTF-8 length of one character (U+03B0 under `upper`).
_GROWTH = 3


def cased(value: Any, word: str) -> Any:
    """`value` in the case `word`."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise GenerationError(
            code=reasons.runtime.LETTER_CASE_REQUIRES_TEXT,
            message="A provider of a column with letter_case returned a value that is not text.",
        )
    return apply_letter_case(value, word)


def cased_provider(provider: Callable[..., Any], word: str | None) -> Callable[..., Any]:
    """`provider` itself without a word; with one, the same calls with each value cased."""
    if word is None:
        return provider

    def draw(**kwargs: Any) -> Any:
        return cased(provider(**kwargs), word)

    return draw


def covers_letter_case(cap: Callable[..., int | None]) -> Callable[..., int | None]:
    """A byte cap for one column's drawn value, made to cover the column's `letter_case`."""

    def bound(col: Mapping[str, Any], *args: Any) -> int | None:
        drawn = cap(col, *args)
        return drawn if drawn is None or not col.get("letter_case") else drawn * _GROWTH

    return bound
