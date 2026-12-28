"""Plan-compile check for fpe_join_group columns (SP-46).

Added as its own module to mirror the per-strategy check decomposition
pattern established in SP-10c (see _checks_group_key.py, _checks_grouped_series.py).
Keeping it separate avoids growing _checks.py past its allowlisted ceiling.

This module exports exactly one function: ``check_fpe_join_groups``,
which validates that every fpe_join_group declared across the pipeline
config is structurally sound. It is imported by plan/_compile.py alongside
the other check functions from the sibling _checks_*.py modules.

Checks (each a distinct PlanCompileError code):

  fpe_join_group_singleton
      A group has fewer than two members (decision D). A single-member group
      has no cross-column joining effect; the operator must either add a second
      member or remove the key.

  fpe_join_group_non_fpe_member
      A column that carries fpe_join_group uses a strategy other than 'fpe'.
      The group name only affects the FPE tweak; no other strategy reads it.

  fpe_join_group_config_mismatch
      Members of the same group differ in charset, preserve_separators,
      validate_luhn, or checksum. Joining requires byte-identical ciphertext
      for equal plaintexts; a config difference would make that impossible.

  fpe_join_group_namespace_mismatch
      Members of the same group declare different namespaces. The FPE key
      is derived from (job_seed, namespace), so members must share a namespace
      to share a key. Different namespaces produce different keys regardless
      of the shared tweak.

Config-only (no profile, no source data): safe to run in both compile
branches and in ``run_config_only_checks``. Validation never mutates.

Returns a tuple of manifest warning strings (one per active group) that
the caller can include in PlanCompileResult.warnings to create an
auditable opt-in record.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    Refusal,
    config_refusal,
    config_root_position,
)
from decoy_engine._error_base import raise_bare
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._option_keys import is_callers_provider
from decoy_engine.plan.checks._strategy_sites import StrategySite, column_sites, site_segments
from decoy_engine.transforms._fpe_checksum import keep_bin_problem, keep_bin_value, raw_keep_bin

if TYPE_CHECKING:
    from decoy_engine.relationships import NamespaceRegistry

# FPE config keys that must match across all members of the same join group, each
# with the fpe handler's default applied, so an omitted key compares equal to its
# explicit default (an omitted charset == charset:"digits"; both join). Differing
# values would cause the same plaintext to encrypt to different ciphertexts under
# the same key and tweak, breaking the join property. `keep_bin` is read only after
# `check_column_keep_bin` has refused a bad one, so its normaliser never raises.
_SNAPSHOT: dict[str, Callable[[dict[str, Any]], Any]] = {
    "charset": lambda pc: pc.get("charset", "digits"),
    "preserve_separators": lambda pc: bool(pc.get("preserve_separators", True)),
    "validate_luhn": lambda pc: bool(pc.get("validate_luhn", False)),
    "checksum": lambda pc: pc.get("checksum") or None,
    "keep_bin": keep_bin_value,
}


def _refuse_nested_keep_bin(col_entry: dict[str, Any], table_name: Any) -> None:
    """A nested child never honours `keep_bin`: the outer strategy is not fpe, so unmask
    could not reverse it, and a non-fpe child would ignore it."""
    col_name = col_entry.get("name", "?")
    for site in column_sites(table_name, col_entry):
        if not site.nested:
            continue
        child_cfg = site.config
        if not isinstance(child_cfg, dict) or raw_keep_bin(child_cfg) is None:
            continue
        at_child = config_root_position(
            "tables",
            Name(table_name),
            "columns",
            Name(col_name),
            "provider_config",
            "strategy_config",
            "keep_bin",
        )
        refusal = config_refusal(
            at_child,
            Problem.NOT_ALLOWED,
            hint="keep_bin is not allowed on a nested child strategy",
        )
        raise_bare(refusal_error(reasons.plan.FPE_KEEP_BIN_NON_FPE_STRATEGY, refusal))


def check_column_keep_bin(col_entry: dict[str, Any], table_name: str) -> None:
    """Refuse a column whose `keep_bin` the strategy cannot honour.

    `keep_bin` is an fpe option (Luhn checksum mode only); on any other strategy it
    would be silently ignored, so it is refused there too. Messages name the table,
    column and config key, never a data value.
    """
    pc = col_entry.get("provider_config")
    _refuse_nested_keep_bin(col_entry, table_name)
    if not isinstance(pc, dict) or raw_keep_bin(pc) is None:
        return
    col_name = col_entry.get("name", "?")
    at_keep_bin = config_root_position(
        "tables", Name(table_name), "columns", Name(col_name), "provider_config", "keep_bin"
    )
    if col_entry.get("strategy") != "fpe":
        stray = config_refusal(
            at_keep_bin,
            Problem.NOT_ALLOWED,
            hint="keep_bin is an fpe option (checksum: luhn) and this column uses another strategy",
        )
        raise_bare(refusal_error(reasons.plan.FPE_KEEP_BIN_NON_FPE_STRATEGY, stray))
    problem = keep_bin_problem(pc)
    if problem == "invalid":
        invalid = config_refusal(
            at_keep_bin,
            Problem.NOT_ALLOWED,
            hint="fpe keep_bin must be the integer 6 or 8 (or absent/null for off).",
        )
        raise_bare(refusal_error(reasons.plan.FPE_KEEP_BIN_INVALID, invalid))
    if problem == "requires_luhn":
        needs_luhn = config_refusal(
            at_keep_bin,
            Problem.NOT_ALLOWED,
            hint=(
                "fpe keep_bin needs checksum: luhn and the digits charset; the kept prefix is "
                "the first digits of a Luhn-checked card number."
            ),
        )
        raise_bare(refusal_error(reasons.plan.FPE_KEEP_BIN_REQUIRES_LUHN, needs_luhn))


def _refusal(at: ConfigPosition) -> Refusal:
    return config_refusal(at, Problem.NOT_ALLOWED)


_UNKNOWN = object()


def _config_bindings(config: dict[str, Any]) -> NamespaceRegistry | None:
    """The bindings of a config that has no profile yet, or None when it is refused later."""
    from decoy_engine.profile import Profile
    from decoy_engine.relationships import build_namespace_registry

    empty = Profile(1, (), (), datetime.fromtimestamp(0, UTC), "")
    try:
        return build_namespace_registry(config, empty)
    except PlanCompileError:
        return None  # a compile reports it, unless its profile settles it


def _member_namespace(site: StrategySite, bindings: NamespaceRegistry | None, final: bool) -> Any:
    """The namespace of the member's seed. `_UNKNOWN` when `bindings` are not `final` and hold
    none: a profile can still bind the column."""
    from decoy_engine.relationships._namespace import seed_namespace

    if not site.nested or site.namespace:
        return site.namespace
    # A child without a namespace of its own runs under the scope of its column.
    entry = {**site.entry, "name": site.column}
    found = None if bindings is None else seed_namespace(bindings, site.table, entry)
    return found if final or found is not None else _UNKNOWN


def check_fpe_join_groups(
    config: dict[str, Any],
    *,
    namespaces: NamespaceRegistry | None = None,
    registry: Any = None,
) -> tuple[str, ...]:
    """Validate fpe_join_group declarations; return manifest warning strings.

    Compile-check ownership table row #21 (SP-46, 2026-06-29).

    Walks all columns and nested children across all tables, collecting those that declare
    ``fpe_join_group``.  Validates the collected groups
    against the four structural invariants (singleton, non-fpe member,
    config homogeneity, namespace homogeneity).

    For every valid group found, appends a warning string to the returned
    tuple.  The caller (plan/_compile.py) includes these in
    ``PlanCompileResult.warnings`` so the decision to waive per-column
    domain separation appears in the job manifest.

    Args:
        config: Raw pipeline config dict.
        namespaces: The bindings of the compile. Without them a nested member that inherits a
            namespace which only a profile can bind is not compared.
        registry: The run's provider registry (default when omitted).

    Raises:
        PlanCompileError: On the first structural violation found.

    Returns:
        Manifest warning strings, one per active join group.
    """
    tables = config.get("tables", []) if isinstance(config.get("tables"), list) else []

    # Collect members per group name: list of {table, column, strategy, namespace, cfg}
    groups: dict[str, list[dict[str, Any]]] = {}

    for table_entry in tables:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in table_entry.get("columns", []) or []:
            if not isinstance(col_entry, dict):
                continue
            for site in column_sites(table_name, col_entry):
                pc = site.config
                group_name = pc.get("fpe_join_group") if isinstance(pc, dict) else None
                if not group_name or not isinstance(group_name, str):
                    continue
                if site.strategy == "faker" and is_callers_provider(site, registry):
                    continue  # the key is an option of that provider
                # Before the snapshot, so a bad keep_bin gets its own code here too.
                check_column_keep_bin(col_entry, table_name)
                groups.setdefault(group_name, []).append(
                    {
                        "table": table_name,
                        "column": col_entry.get("name", "?"),
                        "place": site_segments(site),
                        "strategy": site.strategy,
                        "site": site,
                        "cfg_snap": {key: read(pc) for key, read in _SNAPSHOT.items()},
                    }
                )

    bindings = namespaces
    if bindings is None and groups:
        bindings = _config_bindings(config)
    manifest_warnings: list[str] = []

    for group_name, members in groups.items():
        # ---- D: singleton hard error -----------------------------------------
        if len(members) < 2:
            # One member has no other column to join with.
            at = config_root_position(*members[0]["place"], "fpe_join_group")
            raise refusal_error(reasons.plan.FPE_JOIN_GROUP_SINGLETON, _refusal(at))

        # ---- non-fpe member --------------------------------------------------
        for m in members:
            if m["strategy"] != "fpe":
                # The group name affects the FPE tweak and nothing else.
                at = config_root_position(*m["place"], "fpe_join_group")
                raise refusal_error(reasons.plan.FPE_JOIN_GROUP_NON_FPE_MEMBER, _refusal(at))

        # ---- config homogeneity ----------------------------------------------
        first = members[0]
        for m in members[1:]:
            if m["cfg_snap"] != first["cfg_snap"]:
                # Equal values of two members have to encrypt to equal values.
                at = config_root_position(*m["place"])
                raise refusal_error(reasons.plan.FPE_JOIN_GROUP_CONFIG_MISMATCH, _refusal(at))

        # ---- namespace homogeneity -------------------------------------------
        final = namespaces is not None
        scopes = [(m, _member_namespace(m["site"], bindings, final)) for m in members]
        known = [(m, scope) for m, scope in scopes if scope is not _UNKNOWN]
        if len({namespace for _, namespace in known}) > 1:
            ns_detail = ", ".join(f"{m['table']}.{m['column']}={ns!r}" for m, ns in known)
            raise PlanCompileError(
                code=reasons.plan.FPE_JOIN_GROUP_NAMESPACE_MISMATCH,
                path=f"tables.*.columns.*.provider_config.fpe_join_group.{group_name}",
                message=(
                    f"fpe_join_group {group_name!r}: members resolve to different "
                    f"namespaces ({ns_detail}). The FPE key is derived from "
                    "(job_seed, namespace); members must share the same namespace "
                    "to share the same key. Declare the same namespace on all "
                    "members, or bind them through a FK relationship."
                ),
            )

        # ---- manifest record for a valid active group ------------------------
        member_labels = ", ".join(f"{m['table']}.{m['column']}" for m in members)
        manifest_warnings.append(
            f"fpe_join_group {group_name!r} active (members: {member_labels}): "
            "cross-column FPE domain separation intentionally waived"
        )

    return tuple(manifest_warnings)
