"""Shared runtime `pool_size` coalesce (DE-11).

The runtime analog of `plan._pool_size.resolve_pool_size`: ONE definition of "read an effective
pool size out of a free-form provider-config mapping" so every runtime reader agrees. The
definition lives in `contracts.value_keyed`, which also writes the effective size into a kind
scope; this module keeps the import path the pool package and its tests use.
"""

from __future__ import annotations

from decoy_engine.contracts.value_keyed import DEFAULT_POOL_SIZE, resolve_runtime_pool_size

__all__ = ["DEFAULT_POOL_SIZE", "resolve_runtime_pool_size"]
