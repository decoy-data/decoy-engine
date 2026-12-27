"""The one place a route hands a strategy its key.

Every route selects a strategy and then calls `strategy_context` (routes that carry a
`StrategyContext`) or `strategy_key` (routes that carry key bytes). A handler, a transform and a
kernel wrapper read the key they are given and never the mask root. The rules and their sources
are in `determinism._purpose` (NIST SP 800-57 Part 1 Rev. 5, section 5.2: one key, one purpose).
"""

from __future__ import annotations

import copy
from typing import Any

from decoy_engine import reasons
from decoy_engine._opaque import OpaqueBox
from decoy_engine.config import engine_namespace
from decoy_engine.determinism import MIN_ROOT_BYTES, strategy_root
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.keyprovider import KEY_REQUIRED_GUIDANCE, KeyedStrategyRequiresSecret


def seed_is_keyed(seed: Any) -> bool:
    """Whether a compiled column derives from a secret key (the shared per-column predicate)."""
    from decoy_engine.secret_providers._requirements import plan_column_is_keyed

    return plan_column_is_keyed(seed)


def step_is_keyed(strategy: str, *, positional: bool) -> bool:
    """`seed_is_keyed` for a chunked native step, which carries parameters and no seed: a faker
    step draws by value unless it is positional. `categorical` is keyed either way."""
    from decoy_engine.secret_providers._requirements import column_is_keyed

    by_value = strategy == "faker" and not positional
    return column_is_keyed(strategy, deterministic=by_value, vault=False, provider_config={})


def _refuse_engine_namespace(namespace: str | None, column: str | None) -> None:
    """Refuse a column about to run under a namespace reserved for the engine."""
    if engine_namespace(namespace):
        raise ExecutionError(code=reasons.runtime.NAMESPACE_RESERVED, column=column)


def strategy_key(
    mask_root: bytes,
    strategy: str,
    *,
    keyed: bool,
    namespace: str | None,
    column: str | None = None,
) -> bytes:
    """The key `strategy` runs under.

    The mask root for `hash`; the strategy's root otherwise. A root is never made from a key
    shorter than a mask root: a keyed column is refused, and a column that derives nothing from a
    secret keeps the seed it was given.
    """
    try:
        _refuse_engine_namespace(namespace, column)
        if strategy == "hash":
            return mask_root
        if len(mask_root) < MIN_ROOT_BYTES:
            if keyed:
                raise KeyedStrategyRequiresSecret(KEY_REQUIRED_GUIDANCE)
            return mask_root
        return strategy_root(mask_root, strategy)
    except BaseException:
        del mask_root  # a traceback keeps this frame: the root must not be among its locals
        raise


def strategy_box(key_box: OpaqueBox, strategy: str, *, namespace: str | None) -> OpaqueBox:
    """`key_box` scoped to `strategy`, for a pool built ahead of the draw: a route's resolved key.

    Admission has refused a keyed column without a secret before a route resolves its key, so a
    short key here is a job seed and is handed on as it is.
    """
    return OpaqueBox(strategy_key(key_box.item(0), strategy, keyed=False, namespace=namespace))


def strategy_context(
    ctx: Any, seed: Any, *, strategy: str | None = None, column: str | None = None
) -> Any:
    """A copy of `ctx` whose `mask_key` is the key of the seed's strategy; the sinks stay shared.

    `strategy` names a group node (`<composite>`, `<group>`) whose seed names another strategy.
    A context that carries no `mask_root` is an error: nothing reaches a handler unscoped.
    """
    scoped = copy.copy(ctx)
    # The key is not bound to a name here: a traceback of this frame holds none.
    object.__setattr__(
        scoped,
        "mask_key",
        strategy_key(
            ctx.mask_root,
            strategy or seed.strategy,
            keyed=seed_is_keyed(seed),
            namespace=getattr(seed, "namespace", None),
            column=column,
        ),
    )
    return scoped
