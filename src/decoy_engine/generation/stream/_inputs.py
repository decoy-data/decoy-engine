"""Run-level inputs a column stream needs beyond its own config.

A file-backed `lookup` column needs its pinned list and that list's content digest to reproduce
the seed the resident draw uses. The lists, the compiled statistical specs and the pinned
snapshots reach the core through `legacy_kwargs`; `ColumnInputs` names them once so
`make_column_stream` takes one typed argument instead of the loose dict.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from decoy_engine.generation.kinds import LookupList


@dataclass(frozen=True)
class ColumnInputs:
    """The pinned inputs of one run, keyed by `(table, column)`.

    `pinned` is the resident pinned-execution flag. Ordinary compiled plans use false.
    """

    pinned: bool = False
    lookup_lists: Mapping[tuple[str, str], LookupList] = field(default_factory=dict)
    statistical_specs: Mapping[tuple[str, str], Any] = field(default_factory=dict)
    snapshot_artifacts: tuple[Any, ...] = ()
    snapshot_index_for_column: Mapping[tuple[str, str], int] = field(default_factory=dict)

    @classmethod
    def from_legacy_kwargs(cls, kwargs: Mapping[str, Any]) -> ColumnInputs:
        """Read the inputs the resident generator takes as keyword arguments."""
        return cls(
            lookup_lists=kwargs.get("lookup_lists") or {},
            statistical_specs=kwargs.get("statistical_specs") or {},
            snapshot_artifacts=tuple(kwargs.get("snapshot_artifacts") or ()),
            snapshot_index_for_column=kwargs.get("snapshot_index_for_column") or {},
        )


__all__ = ["ColumnInputs"]
