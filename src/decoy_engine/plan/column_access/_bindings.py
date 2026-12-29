"""The provider binding of every declared column, resolved against one provider registry.

Whether a provider name is a composite is the registry's answer, and a caller may rebind a
composite name to a scalar backend. So nothing that depends on the binding is decided from a
catalogue lookup or a config string. `resolve_provider_bindings` decides it once per registry and
returns it as a `ProviderBindings`: for each column, composite or not, its group, the column the
group runs from, what the group writes, the roles it keeps, and whether it is refused.

A composite column is refused when the group it runs in does not write it, or when the writes
cannot be named (a malformed bundle, a composite with no declaration). Such a column would keep
its source value, and a foreign-key child takes its value from the FK dispatch before the
composite handler could see it, so the refusal cannot wait for the handler.

Two sources feed the one resolver: the config (`config_declarations`), for `decoy validate` and
the entries that hold a config, and the compiled plan (`plan_bindings`), for execution.
`build_work_list` builds every work node from the plan's bindings, so a plan that is refused has
no work list and no route can dispatch it. The one refusal has two renderings: `checked` raises
`PlanCompileError` for validation, `runnable` raises `ExecutionError` for a run.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._execution_error import ExecutionError
from decoy_engine.contracts.group_options import join_group_options
from decoy_engine.generation.composite import COMPOSITES, kept_roles
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.column_access._declarations import (
    composite_group,
    declared_access,
    provider_is_composite,
)

__all__ = [
    "ColumnBinding",
    "ProviderBindings",
    "config_declarations",
    "plan_bindings",
    "resolve_provider_bindings",
]

_Declarations = Iterable[tuple[str, Iterable[Any]]]


@dataclass(frozen=True)
class ColumnBinding:
    """How one declared column is bound under the registry it was resolved against."""

    table: str
    column: str
    provider: str | None
    composite: bool
    # The sorted masked members the column runs with: its work node. `(column,)` for a scalar.
    group: tuple[str, ...]
    # The first declared member of `group`. Its declaration is the one the group runs from.
    head: str
    # What this column's own declaration writes; None when that cannot be named.
    writes: frozenset[str] | None
    # The bound composite's fixed output columns; None for a scalar or a declared bundle.
    outputs: tuple[str, ...] | None
    # The roles the bound composite can keep, and the ones this declaration keeps: a role the
    # composite allows, on a column of the table declared `passthrough`.
    keepable: tuple[str, ...]
    kept_roles: tuple[str, ...]
    refused: bool


@dataclass(frozen=True)
class ProviderBindings:
    """Every column's binding, in declaration order. The last declaration of a name wins."""

    columns: tuple[ColumnBinding, ...]
    _index: dict[tuple[str, str], ColumnBinding] = field(
        init=False, repr=False, compare=False, default_factory=dict
    )

    def __post_init__(self) -> None:
        for binding in self.columns:
            self._index[(binding.table, binding.column)] = binding

    def table(self, table: str) -> tuple[ColumnBinding, ...]:
        """The bindings of one table, one per declaration and in declaration order."""
        return tuple(b for b in self.columns if b.table == table)

    def of(self, table: str, column: str) -> ColumnBinding | None:
        return self._index.get((table, column))

    def is_composite(self, table: str, column: str) -> bool:
        binding = self.of(table, column)
        return binding is not None and binding.composite

    def kept_roles(self, table: str, column: str) -> tuple[str, ...]:
        """The roles the declaration of `column` keeps; none for a scalar or an unknown column."""
        binding = self.of(table, column)
        return binding.kept_roles if binding is not None else ()

    @property
    def refused(self) -> bool:
        return self._first_refused() is not None

    def _first_refused(self) -> ColumnBinding | None:
        return next((b for b in self.columns if b.refused), None)

    def checked(self) -> ProviderBindings:
        """These bindings, or the refusal as validation reports it: a `PlanCompileError` whose
        path names the first refused column's `provider`."""
        bad = self._first_refused()
        if bad is not None:
            at = config_root_position(
                "tables", Name(bad.table), "columns", Name(bad.column), "provider"
            )
            raise refusal_error(
                reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING,
                config_refusal(at, Problem.NOT_ALLOWED),
            )
        return self

    def runnable(self) -> ProviderBindings:
        """These bindings, or the refusal as a run reports it: a code-only `ExecutionError`."""
        if self._first_refused() is not None:
            raise ExecutionError(code=reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
        return self


def _provider_config(entry: Mapping[str, Any]) -> Mapping[str, Any]:
    config = entry.get("provider_config")
    return config if isinstance(config, Mapping) else {}


def _scalar(table: str, entry: Mapping[str, Any]) -> ColumnBinding:
    name, provider = entry["name"], entry.get("provider")
    return ColumnBinding(
        table=table,
        column=name,
        provider=provider if isinstance(provider, str) else None,
        composite=False,
        group=(name,),
        head=name,
        writes=frozenset(),
        outputs=None,
        keepable=(),
        kept_roles=(),
        refused=False,
    )


def _composite(
    table: str, entry: Mapping[str, Any], head: Mapping[str, Any], strategies: Mapping[str, Any]
) -> ColumnBinding:
    name, provider = entry["name"], entry["provider"]
    group = composite_group(entry)
    access = declared_access(entry, True)
    # The group runs from its head's declaration over the whole group, as the work node does.
    ran = declared_access({**head, "coherent_with": [c for c in group if c != head["name"]]}, True)
    descriptor = COMPOSITES.get(provider)
    keepable = tuple(descriptor.keep_roles) if descriptor is not None else ()
    return ColumnBinding(
        table=table,
        column=name,
        provider=provider,
        composite=True,
        group=group,
        head=head["name"],
        writes=None if access.writes_unknown else access.writes,
        outputs=(
            tuple(descriptor.output_columns)
            if descriptor is not None and not descriptor.variable_output
            else None
        ),
        keepable=keepable,
        kept_roles=tuple(
            role
            for role in kept_roles(_provider_config(entry))
            if role in keepable and strategies.get(role) == "passthrough"
        ),
        # Fail closed: a bundle that cannot be named may leave any member unwritten.
        refused=ran.writes_unknown or name not in ran.writes,
    )


def resolve_provider_bindings(tables: _Declarations, registry: Any) -> ProviderBindings:
    """Bind every declaration in `tables` (`(table name, its column entries)`) under `registry`.

    Never raises: a refusal is a fact of the result, which the caller renders."""
    bound: list[ColumnBinding] = []
    for table, raw in tables:
        entries = join_group_options(
            [e for e in raw if isinstance(e, Mapping) and isinstance(e.get("name"), str)]
        )
        strategies = {e["name"]: e.get("strategy") for e in entries}
        heads: dict[tuple[str, ...], Mapping[str, Any]] = {}
        for entry in entries:
            if provider_is_composite(entry.get("provider"), registry):
                heads.setdefault(composite_group(entry), entry)
        for entry in entries:
            if provider_is_composite(entry.get("provider"), registry):
                head = heads[composite_group(entry)]
                bound.append(_composite(table, entry, head, strategies))
            else:
                bound.append(_scalar(table, entry))
    return ProviderBindings(tuple(bound))


def config_declarations(config: Mapping[str, Any]) -> Iterator[tuple[str, Iterable[Any]]]:
    """The column entries of each named table of a pipeline config."""
    tables = config.get("tables")
    if not isinstance(tables, list):
        return
    for table in tables:
        if isinstance(table, Mapping) and isinstance(table.get("name"), str):
            yield table["name"], table.get("columns") or []


def _seed_entry(name: str, seed: Any) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": seed.strategy,
        "provider": seed.provider,
        "provider_config": dict(seed.provider_config),
        "coherent_with": list(seed.coherent_with),
        "when": seed.when,
    }


def plan_bindings(plan: Any, registry: Any) -> ProviderBindings:
    """The bindings of the plan that is executed, under the registry that executes it.

    The dispatched columns come first, so a group's head is the seed its work node runs from.
    The columns a composite foreign key collapsed into a group seed follow: they have no node of
    their own, and their declarations are judged all the same."""
    return resolve_provider_bindings(
        (
            (
                table,
                [
                    *(_seed_entry(name, seed) for name, seed in seeds.per_column),
                    *(_seed_entry(name, seed) for name, seed in seeds.per_group_member),
                ],
            )
            for table, seeds in plan.seed_envelope.per_table
        ),
        registry,
    )
