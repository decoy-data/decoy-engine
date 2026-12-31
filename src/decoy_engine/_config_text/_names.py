"""The one refusal of a name that holds a URL with a password, wherever a name comes in.

A table, column, reference, namespace or layout name is data the engine repeats: in messages,
logs, plans and records. A name that holds `scheme://user:password@` is refused
(`holds_url_password` says what counts; a host is not needed). The refusal gives the position,
made of field words and indexes, and never the name.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NoReturn

from decoy_engine import reasons
from decoy_engine._config_text._refusal import (
    ConfigPosition,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text._locator import holds_url_password
from decoy_engine.errors import PipelineValidationError


def _refuse(position: ConfigPosition) -> NoReturn:
    refusal = config_refusal(position, Problem.NOT_ALLOWED, code=reasons.config.NAME_HOLDS_PASSWORD)
    raise PipelineValidationError(
        message=refusal.text, path=refusal.key, code=reasons.config.NAME_HOLDS_PASSWORD
    )


def refuse_name(name: object, *segments: str | int) -> None:
    """Refuse `name` at the position `segments` spell when it holds a URL with a password."""
    if isinstance(name, str) and holds_url_password(name):
        _refuse(config_root_position(*segments))


def refuse_names(names: Iterable[object], *segments: str | int, label: object = None) -> None:
    """`refuse_name` for each of `names`, each at `segments` and its index. `label` is what a
    caller calls the frame that holds them, checked first."""
    refuse_name(label, "frame", "name")
    for index, name in enumerate(names):
        refuse_name(name, *segments, index)


def refused_table(name: str) -> str:
    """`name`, a table key a caller handed over, after `refuse_name`."""
    refuse_name(name, "sources")
    return name


def refuse_decisions(decisions: Iterable[Any]) -> None:
    """`refuse_name` for the table and column each review decision names."""
    for index, decision in enumerate(decisions):
        refuse_name(getattr(decision, "table", None), "decisions", index, "table")
        refuse_name(getattr(decision, "column", None), "decisions", index, "column")


__all__ = ["refuse_decisions", "refuse_name", "refuse_names", "refused_table"]
