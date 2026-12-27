"""Drivers for the `email_mask` handler and route tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import derive, strategy_root
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

MASK_KEY = THROWAWAY_KEY_PROVIDER.mask_key()
# What a route hands the handler for `MASK_KEY`.
ROOT = strategy_root(MASK_KEY, "email_mask")
OTHER_KEY = bytes(range(32))
NAMESPACE = "ns_email"
ENGINE_VERSION = "email-mask-test"


def handler() -> Any:
    return SCALAR_HANDLERS["email_mask"]


def context(mask_key: bytes = ROOT) -> StrategyContext:
    return StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=(7).to_bytes(8, "big"),
        mask_key=mask_key,
    )


def seed(provider_config: dict[str, Any], namespace: str | None = NAMESPACE) -> ColumnSeed:
    return ColumnSeed(
        namespace=namespace,
        strategy="email_mask",
        provider=None,
        backend_type="transform",
        backend_version="v1",
        cardinality_mode="reuse",
        provider_config=tuple(sorted(provider_config.items())),
    )


def run_column(
    values: list[Any] | pd.Series,
    keep: str = "domain",
    *,
    mask_key: bytes = ROOT,
    namespace: str = NAMESPACE,
) -> tuple[list[Any], list[Any]]:
    series = values if isinstance(values, pd.Series) else pd.Series(values, dtype=object)
    out, warnings = handler().run(
        pd.DataFrame({"e": series}), "e", seed({"keep": keep}, namespace), context(mask_key)
    )
    return out["e"].tolist(), warnings


def token(
    token_input: str,
    keep: str = "domain",
    *,
    mask_key: bytes = ROOT,
    namespace: str = NAMESPACE,
) -> str:
    """The token computed without the handler, from the label, `keep` and `derive`."""
    label = b"\xff\x10email_mask/key/v1" + len(keep).to_bytes(4, "big") + keep.encode()
    subkey = derive(mask_key, namespace, label)
    return derive(subkey, namespace, token_input.encode("utf-8", "surrogatepass")).hex()[:20]


def config(path: str, keep: str = "domain") -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"t": {"type": "file", "format": "parquet", "path": path}},
        "tables": [{"name": "t", "columns": [column(keep)]}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": path + ".out"}},
    }


def column(keep: str = "domain", name: str = "email") -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "email_mask",
        "namespace": NAMESPACE,
        "provider_config": {"keep": keep},
    }


def write(table: pa.Table, path: Path) -> str:
    pq.write_table(table, path)
    return str(path)


def single_table(
    values: list[Any], tmp_path: Path, keep: str = "domain"
) -> tuple[dict[str, Any], pa.Table]:
    source = pa.table({"email": pa.array(values, type=pa.string())})
    raw = config(write(source, tmp_path / "s.parquet"), keep)
    return PipelineConfig.model_validate(raw).model_dump(), source


def run_single(
    values: list[Any], tmp_path: Path, keep: str = "domain", **options: Any
) -> list[Any]:
    cfg, source = single_table(values, tmp_path, keep)
    options.setdefault("auto_chunk", False)
    result = run_pipeline(cfg, sources={"t": source}, engine_version=ENGINE_VERSION, **options)
    return result.outputs["t"].column("email").to_pylist()
