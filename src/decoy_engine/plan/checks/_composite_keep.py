"""Plan check: an address group that keeps a column (GEO-KEEP rules K1 to K6).

`keep: [state]` on the masked members of a `composite_city_state_zip` or `composite_address`
group leaves that column as the source has it. The kept column is an ordinary `passthrough`
column of the same table that the group reads and never writes. This check refuses a group that
could not honor that, from the config and its resolved provider bindings: it reads no source, no
schema and no profile. Whether a column is a composite member is the registry's answer, so the
check reads the `ProviderBindings` of the config (`config_bindings`), and `decoy validate`,
`compile_plan` and `run_pipeline` refuse the same config the same way before any data is touched.

Every refusal has the code `composite_keep_invalid`. Its text is the registry summary. Its `path`
names the table, the column and the violated rule (`tables.t.columns.city.dtype`), and never a
value. The one reader of the `keep` key is in `generation.composite._locality`.

K1 the provider can keep a role. K2 the list is distinct role names. K3 each kept column is a
plain `passthrough` column nothing else writes, and every member of the group has an admitted
text declaration. K4 the masked group and the kept roles are the provider's output columns. K5
every masked member carries the same list. K6 no one-to-one mode.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.declared_casting import CONTRACT_FIELDS
from decoy_engine.contracts.declared_dtype import declared_arrow_type
from decoy_engine.generation.composite import keep_declaration
from decoy_engine.generation.composite._custom import BUNDLE_TEXT, BundleProblem, bundle_problem
from decoy_engine.generation.composite._locality import KEEP_KEY
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.column_access import (
    ChildKey,
    ProviderBindings,
    TableWrites,
    config_child_keys,
    may_write,
    written_columns_by_table,
)

__all__ = ["check_composite_groups", "check_composite_keep"]

# The one-to-one cardinality modes a keep group does not support (K6).
_ONE_TO_ONE_MODES = frozenset({"unique", "match_source_cardinality"})
# A specific contract field is named before the general ones, since a sentinel or an output
# formatter usually needs a parse contract beside it and the refusal should name the directive.
_DIRECTIVE_FIRST = ("sentinel_to_null", "output_format")
_CONTRACT_ORDER = (
    *_DIRECTIVE_FIRST,
    *(f for f in CONTRACT_FIELDS if f not in _DIRECTIVE_FIRST),
)


def _refuse(table: str, column: str, rule: str) -> PlanCompileError:
    at = config_root_position("tables", Name(table), "columns", Name(column), Name(rule))
    refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(reasons.plan.COMPOSITE_KEEP_INVALID, refusal)


def _refuse_keep_list(table: str, column: str) -> PlanCompileError:
    at = config_root_position(
        "tables", Name(table), "columns", Name(column), "provider_config", Name(KEEP_KEY)
    )
    refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(reasons.plan.COMPOSITE_KEEP_INVALID, refusal)


def _entries(table: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        c["name"]: c
        for c in table.get("columns") or []
        if isinstance(c, Mapping) and isinstance(c.get("name"), str)
    }


def _provider_config(entry: Mapping[str, Any]) -> Mapping[str, Any]:
    config = entry.get("provider_config")
    return config if isinstance(config, Mapping) else {}


def _declares_keep(entry: Mapping[str, Any]) -> bool:
    return keep_declaration(_provider_config(entry))[0]


def _groups(
    table: str, entries: Mapping[str, Mapping[str, Any]], bindings: ProviderBindings
) -> dict[tuple[str, ...], list[str]]:
    """The composite groups of a table by their sorted masked members, each with its member names.

    Only a column bound as a composite takes part, so a composite name the caller rebinds to a
    scalar backend keeps its scalar `provider_config` (a truncate `keep`). A column that names
    `keep` forms a group on its own when it has no `coherent_with`, so K4 can refuse it."""
    groups: dict[tuple[str, ...], list[str]] = {}
    for name, entry in entries.items():
        binding = bindings.of(table, name)
        if binding is None or not binding.composite:
            continue
        group = binding.group
        if len(group) == 1 and not _declares_keep(entry):
            continue
        members = groups.setdefault(group, [])
        if name not in members:
            members.append(name)
    return groups


def _keep_list(table: str, column: str, value: object, allowed: tuple[str, ...]) -> list[str]:
    """K2: a list of distinct role names the provider can keep."""
    if (
        not isinstance(value, (list, tuple))
        or not value
        or not all(isinstance(v, str) for v in value)
        or len(set(value)) != len(value)
        or not set(value) <= set(allowed)
    ):
        raise _refuse_keep_list(table, column)
    return list(value)


def _check_member(table: str, column: str, entry: Mapping[str, Any]) -> None:
    """K3 admission of one member: an exact text declaration and no parsing or output contract."""
    dtype = entry.get("dtype")
    declared = declared_arrow_type(dtype) if isinstance(dtype, str) else None
    if declared is None or not is_text(declared):
        raise _refuse(table, column, "dtype")
    for field in _CONTRACT_ORDER:
        if entry.get(field) is not None:
            raise _refuse(table, column, field)


def _check_group(
    table: str,
    entries: Mapping[str, Mapping[str, Any]],
    group: tuple[str, ...],
    members: list[str],
    writes: Mapping[str, TableWrites],
    edges: tuple[ChildKey, ...] | None,
    bindings: ProviderBindings,
) -> None:
    head = members[0]
    bound = bindings.of(table, head)
    declaring = [m for m in members if _declares_keep(entries[m])]
    # K1 and K2, for every member that declares a list, in column order: a malformed list is
    # refused at its own member whichever column comes first. A composite with no fixed outputs
    # (a declared bundle, or one only the caller's registry knows) keeps no role.
    if bound is None or bound.outputs is None or not bound.keepable:
        raise _refuse_keep_list(table, declaring[0])
    outputs = bound.outputs
    lists = {
        m: _keep_list(table, m, keep_declaration(_provider_config(entries[m]))[1], bound.keepable)
        for m in declaring
    }
    kept = tuple(lists[declaring[0]])
    # K4: the masked group and the kept roles are the provider's output columns, and a kept
    # role is never also a masked member.
    if set(kept) & set(group) or tuple(sorted({*group, *kept})) != outputs:
        raise _refuse(table, head, "coherent_with")
    # A member `coherent_with` names must be a column of the table.
    for member in group:
        if member not in entries:
            raise _refuse(table, head, "coherent_with")
    # K5: every masked member of the group carries the same list.
    for member in group:
        if tuple(lists.get(member, ())) != kept:
            raise _refuse_keep_list(table, member)
    # K6: ordinary reuse only.
    for member in group:
        if entries[member].get("cardinality_mode") in _ONE_TO_ONE_MODES:
            raise _refuse(table, member, "cardinality_mode")
    # K3: each kept column is a plain passthrough column nothing else writes.
    for name in kept:
        entry = entries.get(name)
        if entry is None or entry.get("strategy") != "passthrough":
            raise _refuse(table, name if entry is not None else head, "strategy")
        if entry.get("when") is not None:
            raise _refuse(table, name, "when")
        if edges is None or may_write(writes, table, name):
            raise _refuse(table, name, "strategy")
    # K3: every member, in role order, has an admitted declaration.
    for role in outputs:
        _check_member(table, role, entries[role])
    # K3: a masked member is never the child of a relationship.
    for edge in edges or ():
        if edge.child_table == table:
            for member in sorted(set(group) & set(edge.child_columns)):
                raise _refuse(table, member, "relationships")


def check_composite_keep(
    config: Mapping[str, Any], *, bindings: ProviderBindings, registry: Any
) -> None:
    """Refuse the first group of the config that keeps a column in a way K1 to K6 do not allow.

    Config-only: nothing here reads a source. `bindings` are the config's bindings under
    `registry`, the provider registry the run builds its work list with: they say which entries
    are composites for the group scan, and the writer query reads the same registry. A config
    with no `keep` is not read past the group scan."""
    tables = config.get("tables")
    if not isinstance(tables, list):
        return
    pending: list[tuple[str, dict[str, Mapping[str, Any]], tuple[str, ...], list[str]]] = []
    for table in tables:
        if not isinstance(table, Mapping) or not isinstance(table.get("name"), str):
            continue
        entries = _entries(table)
        for group, members in _groups(table["name"], entries, bindings).items():
            if any(_declares_keep(entries[m]) for m in members):
                pending.append((table["name"], entries, group, members))
    if not pending:
        return
    edges = config_child_keys(config)
    writes = written_columns_by_table(
        config, schemas={}, edges=edges if edges is not None else (), registry=registry
    )
    for table, entries, group, members in pending:
        _check_group(table, entries, group, members, writes, edges, bindings)


_ONE_RULE = SafeText.const(
    "Two columns of one composite group write different options, and the group can use one set only. "
    "Write the same options on each column of the group, or on the first one."
)


def _written_options(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The options a member writes for its group. `keep` has its own rule (K5). A bundle is read by
    column, so the order of its items is no difference."""
    options = {k: v for k, v in _provider_config(entry).items() if v is not None and k != KEEP_KEY}
    bundle = options.get("bundle")
    if isinstance(bundle, list) and all(isinstance(item, Mapping) for item in bundle):
        options["bundle"] = {
            str(item.get("column")): (item.get("provider"), item.get("config") or {})
            for item in bundle
        }
    return options


def _check_bundle(table: str, name: str, entry: Mapping[str, Any]) -> None:
    bundle = _provider_config(entry).get("bundle")
    found = bundle_problem(bundle) if isinstance(bundle, list) and bundle else None
    if found is None:
        return
    column = ("tables", Name(table), "columns", Name(name), "provider_config", "bundle")
    raise _bundle_refusal(
        found, config_root_position(*column, *(() if found.item is None else (found.item,)))
    )


def _bundle_refusal(found: BundleProblem, at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED)
    code = reasons.plan.COMPOSITE_BUNDLE_REASONS[found.code]
    return refusal_error(code, refusal, text=BUNDLE_TEXT[found.code])


def check_composite_groups(
    config: Mapping[str, Any], *, bindings: ProviderBindings, registry: Any
) -> None:
    """Refuse a `composite_custom` bundle that cannot be drawn, then a group whose columns write
    different options. A run reads the options of the group's first column and no others."""
    from decoy_engine.providers_v2 import get_default_registry

    default = get_default_registry()
    for table in config.get("tables") or ():
        if not isinstance(table, Mapping) or not isinstance(table.get("name"), str):
            continue
        entries = _entries(table)
        for name, entry in entries.items():
            provider = entry.get("provider")
            if provider != "composite_custom" or entry.get("strategy") != "faker":
                continue
            own = registry.has(provider) and registry.get_adapter(provider)
            if own is default.get_adapter(provider):
                _check_bundle(table["name"], name, entry)
        for members in _groups(table["name"], entries, bindings).values():
            head = next((m for m in members if entries[m].get("coherent_with")), members[0])
            used = _written_options(entries[head])
            for member in members:
                own = _written_options(entries[member])
                if (
                    not own
                    or own == used
                    or entries[member]["provider"] != entries[head]["provider"]
                ):
                    continue
                at = config_root_position(
                    "tables", Name(table["name"]), "columns", Name(member), "provider_config"
                )
                raise refusal_error(
                    reasons.plan.COMPOSITE_WIRING_INCONSISTENT,
                    config_refusal(at, Problem.MISMATCH),
                    text=_ONE_RULE,
                    reference=head,
                )
