"""The scan declaration: what `scan_sources` is given for a sources-only or full-pipeline config.

Split out of `_declared_columns` for size. It holds the shape checks, the frozen copies of the
descriptors and the CSV names resolved once under the bound file access.
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from decoy_engine._execution_error import name_repr
from decoy_engine._lexeme import LEXEME_KEY, with_declared
from decoy_engine.config import PipelineConfig, PipelineConfigError
from decoy_engine.fileaccess import FileAccess
from decoy_engine.profile._csv_reader import CsvDialect, resolve_csv_dialect

# Keys a sources-only scan file may carry; any other `PipelineConfig` field marks a full pipeline.
_SCAN_KEYS = frozenset({"sources", "relationships", "version"})
_PIPELINE_ONLY = frozenset(PipelineConfig.model_fields) - _SCAN_KEYS
# What a resolved dialect writes back into a descriptor: its own fields and the names file.
# The declared columns stay as the descriptor carries them.
_DIALECT_KEYS = frozenset(
    {*(f.name for f in dataclasses.fields(CsvDialect)), "column_names_file"} - {LEXEME_KEY}
)


@dataclasses.dataclass(frozen=True)
class ScanDeclaration:
    """What `scan_sources` is given for a scan config. The mappings are read-only views of
    copies, two levels deep (nested lists inside a descriptor are plain copies).
    `unchecked_relationships` counts full-pipeline relationships set aside (a generate end has
    no rows to count)."""

    descriptors: Mapping[str, Mapping[str, Any]]
    tables: tuple[str, ...]
    relationships: tuple[Mapping[str, Any], ...]
    # Each kept relationship's place in the user's file, for `scan_sources(relationship_positions=)`.
    relationship_positions: tuple[int, ...] = ()
    unchecked_relationships: int = 0
    ignored_keys: tuple[str, ...] = ()


def _frozen_descriptors(descriptors: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any]:
    return MappingProxyType(
        {n: MappingProxyType(copy.deepcopy(dict(d))) for n, d in descriptors.items()}
    )


def _scan_shape(config: Mapping[str, Any]) -> tuple[dict[str, Any], list[Mapping[str, Any]]]:
    """The raw `sources` and `relationships`; a wrong shape is refused by name, never value."""
    if not isinstance(config, Mapping):
        raise PipelineConfigError("scan config must be a mapping")
    version = config.get("version", 2)
    if type(version) is not int or version != 2:
        raise PipelineConfigError("scan config version must be the integer 2")
    sources = config.get("sources")
    if not isinstance(sources, Mapping) or not sources:
        raise PipelineConfigError("scan config sources must be a non-empty mapping")
    for name in (n for n, raw in sources.items() if not isinstance(raw, Mapping)):
        raise PipelineConfigError(f"source for table {name_repr(name)} must be a mapping")
    relationships = config.get("relationships", [])
    if not isinstance(relationships, list):
        raise PipelineConfigError("scan config relationships must be a list")
    for position, raw in enumerate(relationships, 1):
        if not isinstance(raw, Mapping):
            raise PipelineConfigError(f"relationship {position} must be a mapping")
    return dict(sources), list(relationships)


def scan_declaration(config: Mapping[str, Any], tables: Sequence[str] | None) -> ScanDeclaration:
    # Imported here because the profiling package imports this one.
    from decoy_engine.profiling.scan_set import validate_scan_inputs

    sources, relationships = _scan_shape(config)
    ignored = tuple(k for k in config if k in _PIPELINE_ONLY)
    if not ignored:
        unknown = next((k for k in config if k not in _SCAN_KEYS), None)
        if unknown is not None:
            raise PipelineConfigError(
                f"scan config has an unknown top-level key {name_repr(unknown)}"
            )
    checked = validate_scan_inputs(sources, tables, relationships, full_pipeline=bool(ignored))
    positions = tuple(d.position for d in checked.declared)
    return ScanDeclaration(
        _frozen_descriptors(with_declared(checked.descriptors, config)),
        tuple(checked.selected),
        tuple(MappingProxyType(copy.deepcopy(dict(relationships[p - 1]))) for p in positions),
        positions,
        checked.unchecked,
        ignored,
    )


def _csv_inline(name: str, descriptor: Mapping[str, Any], file_access: FileAccess | None) -> Any:
    """A CSV descriptor rewritten from its resolved dialect: a `column_names_file` is read here
    and its names written inline, the same dialect. Any other descriptor is returned as it is."""
    if descriptor.get("type") != "file" or descriptor.get("format") != "csv":
        return descriptor
    dialect = resolve_csv_dialect(descriptor, table=name, file_access=file_access)
    resolved = {
        k: v for k, v in dataclasses.asdict(dialect).items() if k in _DIALECT_KEYS and v is not None
    }
    kept = {k: v for k, v in descriptor.items() if k not in _DIALECT_KEYS}
    return (
        kept
        | resolved
        | ({"column_names": list(dialect.column_names)} if dialect.column_names else {})
    )


def inline_names(scan: ScanDeclaration, file_access: FileAccess | None) -> ScanDeclaration:
    """`scan` with each CSV dialect resolved once under the bound file access; no data file is
    opened, and the scan never reads a names file again."""
    from decoy_engine.profiling.scan_set import validate_scan_inputs

    sources = {n: _csv_inline(n, d, file_access) for n, d in scan.descriptors.items()}
    descriptors = validate_scan_inputs(sources, scan.tables, ()).descriptors
    return dataclasses.replace(scan, descriptors=_frozen_descriptors(descriptors))


__all__ = ["ScanDeclaration", "inline_names", "scan_declaration"]
