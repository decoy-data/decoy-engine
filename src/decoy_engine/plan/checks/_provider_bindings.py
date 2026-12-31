"""Plan check: the config's column declarations judged with one provider registry.

`resolve_provider_bindings` (`plan.column_access`) decides each binding. This module adds the
rules that need the config beside it: the GEO-KEEP group rules (`check_composite_keep`), which
read a column's `dtype` and the relationships and so cannot be judged from a compiled plan.

`config_bindings` is for a caller that reports a refusal itself (`compile_plan`, `decoy
validate`). `admit_provider_bindings` is for a run entry that holds the config and the caller's
registry, before any source is read. Neither is what stops an unadmitted plan: `build_work_list`
resolves the bindings of the plan it is given, so a refused plan has no work list.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine.config._entry_names import refuse_config_names
from decoy_engine.plan.checks._composite_keep import check_composite_groups, check_composite_keep
from decoy_engine.plan.checks._containers import check_config_containers
from decoy_engine.plan.column_access import (
    ProviderBindings,
    config_declarations,
    resolve_provider_bindings,
)

__all__ = ["admit_provider_bindings", "config_bindings"]


def config_bindings(config: Mapping[str, Any], registry: Any) -> ProviderBindings:
    """The bindings of `config` under `registry`, after the keep-group rules have passed.

    `registry=None` is the default registry, which is what `decoy validate` binds with. A refused
    binding is left in the result for the caller to render (`checked` or `runnable`)."""
    # The container rule comes first: every later check reads lists of mappings.
    check_config_containers(config)
    refuse_config_names(config)
    if registry is None:
        from decoy_engine.providers_v2 import get_default_registry

        registry = get_default_registry()
    bindings = resolve_provider_bindings(config_declarations(config), registry)
    check_composite_keep(config, bindings=bindings, registry=registry)
    if not bindings.refused:  # that refusal names the column that no composite writes
        check_composite_groups(config, bindings=bindings, registry=registry)
    return bindings


def admit_provider_bindings(config: Mapping[str, Any], registry: Any) -> ProviderBindings:
    """`config_bindings` for a run: a refused binding raises `ExecutionError`."""
    return config_bindings(config, registry).runnable()
