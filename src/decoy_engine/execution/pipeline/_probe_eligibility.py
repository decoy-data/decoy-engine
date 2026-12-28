"""Whether a memory probe child can stand in for a run, and saying so when nothing was measured.

The child gets the config and the sources, and none of the objects a caller passed beside them.
The causes are a closed list: no text from a runner or a job reaches the log or the warning.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import logging
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from typing import Any

from decoy_engine import reasons

_LOG = logging.getLogger(__name__)

# Not a cause: a job this small needs no measurement, so its result carries no warning.
NOT_NEEDED = "not_needed"

# Why memory could not be measured.
CAUSES = {
    "key_provider_object": "the mask key is a provider object; name "
    "global_settings.mask_secret_ref in the config to have memory measured.",
    "custom_registry": "the run uses a provider registry of the caller.",
    "faker_callback": "a column draws from a registered Faker callback.",
    "input_not_passed": "the run holds a derive_key, base_dir, instance_default_locale or "
    "quarantine file that a measuring process does not get.",
    "child_failed": "the measuring process did not finish.",
    "no_usable_fit": "the two measurements gave no usable slope.",
    "not_attempted": "this job's shape cannot be measured from a sample.",
}

# The run's held objects and the causes it has collected.
_RUN: ContextVar[tuple[Any, bool, dict[str, None]] | None] = ContextVar("probe_run", default=None)


@contextlib.contextmanager
def holding(
    registry: Any = None,
    derive_key: Any = None,
    base_dir: object = None,
    instance_default_locale: str | None = None,
) -> Any:
    """What the run was given beside its config, while it is planned and executed."""
    held = any(v is not None for v in (derive_key, base_dir, instance_default_locale))
    token = _RUN.set((registry, held, {}))
    try:
        yield
    finally:
        _RUN.reset(token)


def holding_run(ctx: Any, base_dir: object) -> contextlib.AbstractContextManager[Any]:
    return holding(ctx.registry, ctx.derive_key, base_dir, ctx.instance_default_locale)


def holds_run_inputs(capture: Callable[..., Any]) -> Callable[..., Any]:
    """`holding` for an entry that takes `registry` and `base_dir` as keywords."""

    @functools.wraps(capture)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with holding(registry=kwargs.get("registry"), base_dir=kwargs.get("base_dir")):
            return capture(*args, **kwargs)

    return wrapper


def probe_obstacle(config: Mapping[str, Any], handed: Mapping[str, Any]) -> str | None:
    """The cause that keeps a child from measuring `config`, or None. `handed` are the keywords
    the probe was called with."""
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.secret_providers import secret_requirements_for_config

    registry, holds_input, _ = _RUN.get() or (None, False, {})
    ref = (config.get("global_settings") or {}).get("mask_secret_ref")
    if not ref and ("key_provider" in handed or secret_requirements_for_config(config)):
        return "key_provider_object"
    default = get_default_registry()
    if any(r is not None and r is not default for r in (registry, handed.get("registry"))):
        return "custom_registry"
    if _callback_reachable(config.get("tables"), default):
        return "faker_callback"
    quarantine = config.get("quarantine") or {}
    if holds_input or "derive_key" in handed or quarantine.get("output_path"):
        return "input_not_passed"
    return None


def _callback_reachable(node: Any, registry: Any) -> bool:
    """True when any provider named under `node` can run a registered Faker callback."""
    from decoy_engine.providers_v2 import faker_callback_reachable

    if isinstance(node, list | tuple):
        return any(_callback_reachable(n, registry) for n in node)
    if not isinstance(node, Mapping):
        return False
    provider = node.get("provider")
    if isinstance(provider, str) and registry.has(provider):
        options = node.get("provider_config") or node.get("strategy_config") or {}
        adapter = registry.get_adapter(provider)
        if faker_callback_reachable(provider, adapter, options.get("locale")):
            return True
    return any(_callback_reachable(n, registry) for n in node.values())


def note_unmeasured(cause: str) -> None:
    """Log `cause` and keep it for the run's result."""
    _LOG.info("memory was not measured: %s", cause)
    if (run := _RUN.get()) is not None:
        run[2][cause] = None


def noted(probe: Callable[..., Any]) -> Callable[..., Any]:
    """Log a probe that needs no measurement; note the cause of one that could not measure."""

    @functools.wraps(probe)
    def wrapper(config: Any, sources: Any, **kwargs: Any) -> Any:
        try:
            result = probe(config, sources, **kwargs)
        except Exception:
            note_unmeasured("child_failed")
            raise
        if result.cause == NOT_NEEDED:
            _LOG.info("memory measurement not needed: both probe sizes hold the same rows")
        elif not result.conclusive and kwargs.get("deferred") is None:
            note_unmeasured(
                result.cause or ("no_usable_fit" if result.low_point else "child_failed")
            )
        return result

    return wrapper


def with_probe_notice(result: Any) -> Any:
    """`result` with one warning per cause that left this run's memory unmeasured."""
    from decoy_engine.generation.pool import QualityWarning

    notices = tuple(
        QualityWarning(
            code=reasons.warning.MEMORY_NOT_MEASURED,
            provider="memory_probe",
            column=None,
            detail={"cause": cause, "message": f"Memory was not measured: {CAUSES[cause]}"},
        )
        for cause in (_RUN.get() or (None, False, {}))[2]
    )
    if not notices:
        return result
    return dataclasses.replace(result, warnings=(*result.warnings, *notices))
