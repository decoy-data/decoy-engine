"""Target descriptors and the input and output checks of the starter config.

Split out of `_starter_config` to keep that module under the size budget. `_starter_config`
imports these names, and re-exports the public ones.
"""

from __future__ import annotations

import copy
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from decoy_engine import reasons
from decoy_engine.config import (
    NAMESPACE_PLACEHOLDER_PREFIX,
    FixedWidthLayout,
    PipelineConfig,
    PipelineConfigError,
    TargetDescriptor,
    duplicate_target_groups,
    parse_pipeline_config,
    relationship_shape_error,
)
from decoy_engine.contracts.output_width import hash_width, redact_width
from decoy_engine.profiling.scan_set import ScanSet, TableScan
from decoy_engine.safe_output import ConfigProblem

_TARGETS: TypeAdapter[dict[str, TargetDescriptor]] = TypeAdapter(dict[str, TargetDescriptor])
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")
_CHECK_NAMESPACE = "starter-check"
# The strategies that write text whatever the source field's type is.
_TEXT_WRITERS = frozenset({"hash", "redact", "faker", "fpe", "truncate", "geo_generalize"})
# A faker value has no fixed length; this is wider than the values the starter's providers make.
_FAKER_WIDTH = 128
_WIDENED = (
    "In the masked file this field is {width} characters wide, so every later field starts "
    "further on. Check what reads the file."
)


def check_relationship_shapes(scan: ScanSet, relationships: Sequence[Mapping[str, Any]]) -> None:
    columns = {t.name: [f.name for f in t.profile.fields] for t in scan.tables}
    for position, rel in enumerate(relationships):
        found = relationship_shape_error(rel, columns)
        if found is not None:
            code, path = found
            raise PipelineConfigError.from_problems(
                [
                    ConfigProblem(
                        code,
                        f"relationships[{position}]",
                        f"A declared relationship does not fit the scanned tables ({path}).",
                    )
                ],
                prefix="starter config input is invalid",
            )


def allocate_targets(scan: ScanSet, given: Mapping[str, Any]) -> dict[str, Any]:
    """The one place a target path is made. Raises ValueError (names only) on a bad input."""
    readers: dict[str, int] = {}
    for table in scan.tables:
        if table.descriptor["type"] == "file":
            readers[table.descriptor["path"]] = readers.get(table.descriptor["path"], 0) + 1
    out: dict[str, Any] = {}
    used_dirs: set[str] = set()
    for table in scan.tables:
        name = table.name
        if name in given:
            explicit = given[name]
            if not isinstance(explicit, Mapping) or not explicit:
                raise ValueError(f"the target given for table {name!r} is empty or not a mapping")
            out[name] = copy.deepcopy(dict(explicit))
        else:
            shared = table.descriptor["type"] == "file" and readers[table.descriptor["path"]] > 1
            out[name] = _default_target(table, used_dirs, shared)
    return out


def _default_target(table: TableScan, used_dirs: set[str], shared: bool) -> dict[str, Any]:
    descriptor = table.descriptor
    target: dict[str, Any] = {"type": "file", "format": descriptor["format"]}
    if descriptor["type"] == "file":
        path = Path(descriptor["path"])
        middle = f".{_UNSAFE_NAME.sub('_', table.name)}" if shared else ""
        stem, suffix = path.stem, path.suffix
        if descriptor.get("parts") is not None:
            # A folder keeps its whole name, and its output goes beside it, never in it.
            if path.name in ("", ".."):
                path = Path(os.path.abspath(path))
            stem, suffix = path.name, ".parquet"
        target["path"] = str(path.with_name(f"{stem}{middle}.masked{suffix}"))
        if descriptor.get("layout"):
            target["layout"] = copy.deepcopy(descriptor["layout"])
    else:
        # Cloud inputs are written to a local folder; two table names must not share a file.
        base = _UNSAFE_NAME.sub("_", table.name)
        name, n = base, 1
        while name in used_dirs:
            n += 1
            name = f"{base}-{n}"
        used_dirs.add(name)
        target["path"] = f"masked/{name}.{descriptor['format']}"
    return target


def refuse_shared_destinations(targets: Mapping[str, Any], table_names: Sequence[str]) -> None:
    """Refuse two tables writing one destination before the full validation reports it generically."""
    try:
        validated = _TARGETS.validate_python(dict(targets))
    except ValidationError:
        return  # a malformed target is reported by `_check`
    groups = duplicate_target_groups(validated, table_names)
    if groups:
        first, second = groups[0][:2]
        raise ValueError(f"tables {first!r} and {second!r} share one target destination")


def fit_fixed_width(target: dict[str, Any], columns: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Change a default fixed-width target layout so that it holds what `columns` write.

    A field that gets text becomes a `str` field, left-aligned and space-padded, so no token is
    read as padding. A field too narrow for its rule is widened and every later field moves by
    as much. Returns the note of each widened column.
    """
    layout = target.get("layout")
    if target.get("format") != "fixed_width" or not isinstance(layout, dict):
        return {}
    entries = {c["name"]: c for c in columns}
    said: dict[str, str] = {}
    fitted: list[dict[str, Any]] = []
    shift = 0
    for raw, field in zip(layout["columns"], FixedWidthLayout(**layout).columns, strict=True):
        moved = {**raw, "start": field.start + shift}
        fitted.append(moved)
        entry = entries.get(field.name, {})
        strategy, cfg = entry.get("strategy"), dict(entry.get("provider_config") or {})
        if strategy not in _TEXT_WRITERS:
            continue
        need = {"hash": hash_width(cfg), "faker": _FAKER_WIDTH}.get(strategy, 0)
        if strategy == "redact":
            need = redact_width(cfg) or 0
        width = max(field.width, need)
        moved.update(type="str", align="left", pad=" ", width=width)
        if width > field.width:
            shift += width - field.width
            said[field.name] = _WIDENED.format(width=width)
    layout["columns"] = fitted
    return said


def declared_key_namespaces(
    relationships: Sequence[Mapping[str, Any]],
) -> dict[tuple[str, str], tuple[str, bool]]:
    """(table, column) -> (namespace, is_placeholder) for every declared key column."""
    found: dict[tuple[str, str], tuple[str, bool]] = {}
    for position, rel in enumerate(relationships, start=1):
        declared = rel.get("namespace")
        placeholder = declared is None
        namespace = f"{NAMESPACE_PLACEHOLDER_PREFIX}{position}" if placeholder else str(declared)
        ends = [rel["parent"], *rel["children"]]
        for end in ends:
            for column in end["columns"]:
                slot = (end["table"], column)
                if slot in found and found[slot][0] != namespace:
                    raise PipelineConfigError.from_problems(
                        [
                            ConfigProblem(
                                str(reasons.config.NAMESPACE_AMBIGUITY),
                                f"relationships[{position - 1}]",
                                "A key column is named by two relationships with different "
                                "namespaces.",
                            )
                        ],
                        prefix="starter config input is invalid",
                    )
                found[slot] = (namespace, placeholder)
    return found


def _problems_of(raw: dict[str, Any]) -> tuple[ConfigProblem, ...] | None:
    """The value-free problems `raw` fails with, or None when it validates."""
    try:
        parse_pipeline_config(raw)
    except PipelineConfigError as err:
        return err.problems
    return None


def swap_placeholder_namespaces(config: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """A copy of `config` with every placeholder namespace set to a real one, and how many."""
    swapped = copy.deepcopy(config)
    placeholders = 0
    for table in swapped["tables"]:
        for column in table["columns"]:
            if str(column.get("namespace", "")).startswith(NAMESPACE_PLACEHOLDER_PREFIX):
                column["namespace"] = _CHECK_NAMESPACE
                placeholders += 1
    return swapped, placeholders


def check_starter_config(config: dict[str, Any]) -> PipelineConfig:
    """Validate the config; a placeholder must be the only thing that fails it.

    A failure here is a builder bug, so the error names codes and locations, never values.
    """
    expected = str(reasons.config.NAMESPACE_PLACEHOLDER_UNSET)
    swapped, placeholders = swap_placeholder_namespaces(config)
    failed = _problems_of(swapped)
    if failed is not None:
        raise PipelineConfigError.from_problems(failed, prefix="starter config failed validation")
    validated = parse_pipeline_config(swapped)
    if not placeholders:
        return validated
    problems = _problems_of(config)
    if problems is None:
        raise PipelineConfigError("starter config accepted a placeholder namespace")
    if problems and all(p.code == expected for p in problems):
        return validated
    raise PipelineConfigError.from_problems(problems, prefix="starter config failed validation")
