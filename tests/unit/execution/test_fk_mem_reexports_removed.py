"""The pure re-exports on `_chunked_fk` and `_mem_estimate` are gone (row 24zk, D8).

Each name now has one import path, its owner module. A name that resolved through the
old module again would mean a shim crept back in.
"""

from __future__ import annotations

import importlib

import pytest

_REMOVED = [
    ("_chunked_fk", "fk_hash_strategy_columns_for_table", "_chunked_fk_runtime"),
    ("_chunked_fk", "fk_passthrough_columns_for_table", "_chunked_fk_runtime"),
    ("_chunked_fk", "reject_lossy_chunked_fk_passthrough", "_chunked_fk_runtime"),
    ("_chunked_fk", "_DECIMAL_UNPROVABLE_FAMILY", "_chunked_fk_vocab"),
    ("_chunked_fk", "CHUNK_SAFE_STRATEGIES", "_chunked_fk_vocab"),
    ("_chunked_fk", "DTYPE_INVARIANT_STRATEGIES", "_chunked_fk_vocab"),
    ("_chunked_fk", "NAMESPACE_REQUIRING_STRATEGIES", "_chunked_fk_vocab"),
    ("_chunked_fk", "_dtype_family", "_chunked_fk_vocab"),
    ("_mem_estimate", "is_fixed_width_dtype", "_mem_estimate_dtypes"),
]


@pytest.mark.parametrize(("old", "name", "owner"), _REMOVED)
def test_old_path_no_longer_resolves_and_owner_has_the_name(
    old: str, name: str, owner: str
) -> None:
    old_module = importlib.import_module(f"decoy_engine.execution.{old}")
    # `from <module> import <name>` raises ImportError exactly when the attribute is missing.
    assert not hasattr(old_module, name), f"{old}.{name} resolves again"
    assert hasattr(importlib.import_module(f"decoy_engine.execution.{owner}"), name)
