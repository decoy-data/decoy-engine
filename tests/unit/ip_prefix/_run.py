"""Drivers and the oracle for the `ip_prefix` handler tests."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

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
from decoy_engine.transforms.fpe import build_ff1_tweak, fpe_decrypt_value, fpe_encrypt_value
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

MASK_KEY = THROWAWAY_KEY_PROVIDER.mask_key()
# What a route hands the handler for `MASK_KEY`.
ROOT = strategy_root(MASK_KEY, "ip_prefix")
NAMESPACE = "ns_ip"
KEEPS = {"keep_bits_v4": 16, "keep_bits_v6": 48}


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
        strategy="ip_prefix",
        provider=None,
        backend_type="transform",
        backend_version="v1",
        cardinality_mode="reuse",
        provider_config=tuple(sorted(provider_config.items())),
    )


def run_column(
    values: list[Any] | pd.Series,
    keeps: dict[str, Any] = KEEPS,
    *,
    mask_key: bytes = ROOT,
    namespace: str = NAMESPACE,
) -> tuple[list[Any], list[Any]]:
    series = values if isinstance(values, pd.Series) else pd.Series(values, dtype=object)
    out, warnings = SCALAR_HANDLERS["ip_prefix"].run(
        pd.DataFrame({"a": series}), "a", seed(keeps, namespace), context(mask_key)
    )
    return out["a"].tolist(), warnings


def oracle(cell: str, keeps: dict[str, int] = KEEPS, *, namespace: str = NAMESPACE) -> str:
    """The output of one address computed without the strategy's modules: it sorts."""
    address = ipaddress.ip_address(cell)
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    family = address.version
    keep = keeps["keep_bits_v4" if family == 4 else "keep_bits_v6"]
    bits = address.max_prefixlen - keep
    prefix, host = int(address) >> bits, int(address) & ((1 << bits) - 1)
    length = (keep + 7) // 8
    scope = bytes([family, keep]) + (prefix << (8 * length - keep)).to_bytes(length, "big")
    if bits >= 20:
        ff1_key = derive(ROOT, namespace, b"\xff\x10ip_prefix/key/v1")
        tweak = build_ff1_tweak(4, scope.hex())
        rank = int(fpe_encrypt_value(f"{host:0{bits}b}", ff1_key, "01", tweak), 2)
        after = f"{(rank + 1) % (1 << bits):0{bits}b}"
        written = int(fpe_decrypt_value(after, ff1_key, "01", tweak), 2)
    else:
        table_key = derive(ROOT, namespace, b"\xff\x10ip_prefix/table/v1" + scope)
        encryptor = Cipher(algorithms.AES(table_key), modes.ECB()).encryptor()  # noqa: S305
        blocks = encryptor.update(b"".join(i.to_bytes(16, "big") for i in range(1 << bits)))
        order = sorted(range(1 << bits), key=lambda i: blocks[16 * i : 16 * i + 16])
        written = order[(order.index(host) + 1) % len(order)]
    return str(type(address)(prefix << bits | written))


def column(name: str = "ip", keeps: dict[str, int] = KEEPS) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "ip_prefix",
        "namespace": NAMESPACE,
        "provider_config": dict(keeps),
    }


def single_table(
    values: list[Any], tmp_path: Path, columns: list[dict[str, Any]] | None = None
) -> tuple[dict[str, Any], pa.Table]:
    columns = columns or [column()]
    source = pa.table({c["name"]: pa.array(values, type=pa.string()) for c in columns})
    path = tmp_path / "s.parquet"
    pq.write_table(source, path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": f"{path}.out"}},
    }
    return PipelineConfig.model_validate(raw).model_dump(), source


def run_single(
    values: list[Any], tmp_path: Path, columns: list[dict[str, Any]] | None = None, **options: Any
) -> pa.Table:
    config, source = single_table(values, tmp_path, columns)
    options.setdefault("auto_chunk", False)
    options.setdefault("key_provider", THROWAWAY_KEY_PROVIDER)
    result = run_pipeline(config, sources={"t": source}, engine_version="t", **options)
    return result.outputs["t"]
