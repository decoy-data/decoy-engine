"""One config per `ConfigRuleError` site that names a table, column or reference."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic_core import ValidationError

from decoy_engine.config import PipelineConfig
from decoy_engine.config._fixed_width import FixedWidthLayout
from decoy_engine.config._subset import SubsetSeedConfig
from decoy_engine.config._tables import TableConfig


def _redact(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "redact"}


def _ids(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "row_count": 2,
        "generate_columns": [{"name": "id", "type": "sequence", "start": 1}],
    }


def _ref(name: str, table: str, column: str) -> dict[str, Any]:
    child = {
        "name": "who",
        "type": "reference",
        "reference_table": table,
        "reference_column": column,
    }
    return {"name": name, "row_count": 2, "generate_columns": [child]}


def _source(path: str = "a.csv") -> dict[str, Any]:
    return {"type": "file", "format": "csv", "path": path, "has_header": True}


def _config(*tables: dict[str, Any], sources: dict | None = None, **extra: Any) -> dict[str, Any]:
    targets = {t["name"]: {"type": "file", "format": "csv", "path": "o.csv"} for t in tables}
    return {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": sources or {},
        "tables": list(tables),
        "targets": targets,
        **extra,
    }


def cases(name: str) -> dict[str, tuple[type, dict[str, Any]]]:
    """`(model, input)` per site, with `name` as every table, column and reference name."""
    other = "z" if name == "p" else "p"
    masked = {"name": name, "columns": [_redact("id")]}
    seed = {"table": name}
    column = {"name": name, "start": 0, "width": 2}
    drop = {"op": "drop_column", "columns": [name]}
    return {
        "no_sources_block": (PipelineConfig, _config(masked)),
        "cycle": (PipelineConfig, _config(_ref(name, other, "who"), _ref(other, name, "who"))),
        "unknown_table": (PipelineConfig, _config(_ref("t", name, "id"))),
        "unknown_column": (PipelineConfig, _config(_ids(name), _ref("t", name, "nope"))),
        "mask_kind_parent": (
            PipelineConfig,
            _config(masked, _ref("t", name, "id"), sources={name: _source()}),
        ),
        "seed_table": (
            PipelineConfig,
            _config(
                _ids("g"),
                subset={"seeds": [{**seed, "mode": "sample", "key_columns": ["id"], "count": 1}]},
            ),
        ),
        "source_is_a_target": (
            PipelineConfig,
            {
                **_config(
                    masked,
                    sources={name: _source("o.csv")},
                    subset={
                        "seeds": [{**seed, "mode": "sample", "key_columns": ["id"], "count": 1}]
                    },
                )
            },
        ),
        "generate_with_columns": (TableConfig, {**_ids(name), "columns": [_redact("a")]}),
        "generate_no_row_count": (
            TableConfig,
            {"name": name, "generate_columns": _ids(name)["generate_columns"]},
        ),
        "mask_no_columns": (TableConfig, {"name": name}),
        "mask_with_row_count": (TableConfig, {**masked, "row_count": 2}),
        "drop_masked_column": (
            TableConfig,
            {"name": name, "columns": [_redact(name)], "transforms": [drop]},
        ),
        "subset_no_keys": (SubsetSeedConfig, {**seed, "mode": "sample", "count": 1}),
        "subset_both": (SubsetSeedConfig, {**seed, "mode": "sample", "key_columns": ["a"]}),
        "subset_no_predicates": (SubsetSeedConfig, {**seed, "mode": "filter"}),
        "subset_no_key_tuples": (SubsetSeedConfig, {**seed, "mode": "keys"}),
        "subset_tuple_width": (
            SubsetSeedConfig,
            {**seed, "mode": "keys", "key_columns": ["a"], "keys": [[1, 2]]},
        ),
        "fixed_width_duplicate": (FixedWidthLayout, {"columns": [column, {**column, "start": 2}]}),
        "fixed_width_overlap": (
            FixedWidthLayout,
            {"columns": [{**column, "name": "first", "width": 4}, {**column, "start": 1}]},
        ),
    }


def rule_messages(name: str) -> dict[str, str]:
    """The message of each case's rule, or a note when the input is refused otherwise."""
    found: dict[str, str] = {}
    for label, (model, raw) in cases(name).items():
        refuse: Callable[[Any], Any] = model.model_validate
        try:
            refuse(raw)
        except ValidationError as exc:
            errors = exc.errors(include_url=False)
            found[label] = " | ".join(
                str(e["ctx"]["error"]) if e["type"] == "value_error" else e["type"] for e in errors
            )
        else:
            found[label] = "accepted"
    return found
