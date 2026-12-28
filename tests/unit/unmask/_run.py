"""Mask a case on one route, then unmask it with the config the case declares."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine import unmask_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.unmask import UnmaskResult
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, build_config, with_an_edge
from tests.unit.unmask._cases import Case

ROUTES: dict[str, dict[str, Any]] = {**ROUTE_KWARGS, "auto": {}}


def texts(table: pa.Table, column: str) -> list[str | None]:
    """The cells as text: unmask returns text for every source type."""
    return [None if value is None else str(value) for value in table[column].to_pylist()]


def config_of(folder: Path, case: Case, kwargs: dict[str, Any]) -> tuple[dict[str, Any], Any]:
    tables = dict(case.tables)
    if case.relationships:
        kwargs["relationships"] = case.relationships
    with_an_edge(tables, kwargs)
    config = build_config(folder, tables, relationships=kwargs.pop("relationships", []))
    sources = {name: table for name, (table, _) in tables.items()}
    return PipelineConfig.model_validate(config).model_dump(), sources


def masked_and_unmasked(
    folder: Path, case: Case, route: str
) -> tuple[dict[str, Any], dict[str, pa.Table], UnmaskResult]:
    kwargs = dict(ROUTES[route])
    config, sources = config_of(folder, case, kwargs)
    as_run = copy.deepcopy(config)
    for table in as_run["tables"]:
        for entry in table["columns"]:
            if entry["name"] in case.masked_as_from_parent:
                entry.update(strategy="from_parent", namespace=None, provider_config={}, when=None)
                entry["vault"] = False
    result = run_pipeline(
        as_run,
        sources=sources,
        engine_version="unmask-origin",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **kwargs,
    )
    masked = dict(result.outputs)
    return config, masked, unmask_pipeline(config, masked, key_provider=THROWAWAY_KEY_PROVIDER)
