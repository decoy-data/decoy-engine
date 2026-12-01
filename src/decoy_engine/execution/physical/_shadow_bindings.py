"""Task 4.4 C0: slice-only `ExecutionBinding` construction for `PhysicalNode`.

Called from the compiler's `_build_nodes` at compile time, for exactly the
native-admitted slice strategies the shadow coordinator shadows: passthrough,
redact, truncate, keyed hash (Task 4.4), (Task 4.6 slice 1) deterministic
faker over the faker operator's provider allowlist, and (Phase 5 Track B)
deterministic categorical over string categories, plus the two position-keyed
variants (the seeded non-deterministic categorical and the non-deterministic REUSE
faker), which `positional_categorical_bindable` / `positional_faker_bindable` admit
at this boundary because their `fallback_policy` is not native. Every other node is
left unbound (`PhysicalNode.execution is None`) -- out of scope for this slice.

Secrets never appear here: `KeyBinding` carries only the non-secret
`KeySource` token (`native/_capabilities.py:51`) plus the namespace, and
`PoolBinding` carries only `provider`/`plan_pool_size`. The resolved
`KeyProvider` and mask-key bytes live exclusively in the runtime
`ShadowContext` (`_shadow_context.py`), never on this frozen binding.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final, Literal

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.execution._adapter import provider_config_to_dict
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution.native import fpe_checksum_config_rejection
from decoy_engine.execution.native._capabilities import capabilities_for
from decoy_engine.execution.native._categorical_prepared import (
    prepare_categorical,
    prepare_positional_categorical,
)
from decoy_engine.execution.native._determinism_protocol import draw_site_by_id
from decoy_engine.execution.native._faker_deterministic_admission import faker_source_decline
from decoy_engine.execution.native._faker_positional_admission import (
    positional_faker_config_for_column,
)
from decoy_engine.execution.native._operator_params import (
    BucketizeParams,
    DateShiftParams,
    FakerParams,
    GroupKeyParams,
    OperatorParams,
    PassthroughParams,
    RedactParams,
    TextMaskParams,
    TextRedactParams,
    TopCodeParams,
    TruncateParams,
    is_positional_faker_seed,
    positional_faker_params,
    resolve_operator_params,
)
from decoy_engine.execution.native._provider_class import classify_provider
from decoy_engine.execution.native._requirements import resolve_input_arrow_type
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode
from decoy_engine.execution.physical._plan import ExecutionBinding, KeyBinding, PoolBinding
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.plan.column_access import group_by_sibling

if TYPE_CHECKING:
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.native._categorical_prepared import PreparedCategorical
    from decoy_engine.execution.native._requirements import NodeRequirements
    from decoy_engine.execution.physical._inputs import PhysicalPlanInputs

# The slice strategies the shadow coordinator admits (TASK-4.4-PLAN.md C2 +
# Task 4.6 slice 1's faker addition); a node outside this set is never bound,
# regardless of native admission.
# Derived from the operator registry; edit the registry.
SLICE_STRATEGIES: Final[frozenset[str]] = frozenset(OPERATORS)

# The Faker providers the slice can pool natively (read from the operator registry).
_FAKER_PROVIDER_ALLOWLIST = OPERATORS["faker"].provider_allowlist or frozenset()

OPERATOR_ID_BY_STRATEGY: Final[dict[str, str]] = {
    spec.strategy: spec.operator_id for spec in OPERATORS.values()
}

_SLICE_ADMITTED_REASON_PREFIX: Final = reasons.route.SLICE_NATIVE_ADMITTED

# The draw site each position-keyed variant runs, which names its determinism family.
_POSITIONAL_DRAW_SITE: Final = {
    "categorical": "mask.categorical_nondeterministic",
    "faker": "mask.faker_nondeterministic",
}

__all__ = [
    "OPERATOR_ID_BY_STRATEGY",
    "SLICE_STRATEGIES",
    "execution_binding_for_slice_node",
    "positional_categorical_bindable",
    "positional_faker_bindable",
]


def _batch_estimate(table: str, inputs: PhysicalPlanInputs) -> int | None:
    source = inputs.caller_sources.get(table)
    return source.num_rows if isinstance(source, pa.Table) else None


def _table_in_fk_relationship(table: str, inputs: PhysicalPlanInputs) -> bool:
    """Whether `table` sits on either side of an FK edge -- checked against
    BOTH the resolved `RelationshipGraph` (the post-namespace-resolution
    edge list `_compiler.relationship_role` also reads) and the raw
    config-declared relationships (mirroring the native pool route's own
    belt-and-suspenders guard, `native._dispatch._table_in_declared_
    relationship`). The shadow coordinator masks one table independently of
    its FK neighbors, so a faker node bound on an FK parent or child would
    diverge from the oracle's cross-table resolution
    (`_pandas_adapter.py:365`); rejecting both sides here, rather than only
    one, is what keeps this a narrower admission than the oracle's.
    """
    for edge in inputs.graph.edges:
        if edge.parent_table == table or edge.child_table == table:
            return True
    for rel_entry in inputs.config.get("relationships") or ():
        if not isinstance(rel_entry, Mapping):
            continue
        parent = rel_entry.get("parent")
        if isinstance(parent, Mapping) and parent.get("table") == table:
            return True
        for child_info in rel_entry.get("children") or ():
            if isinstance(child_info, Mapping) and child_info.get("table") == table:
                return True
    return False


def _resident_source_type(
    table: str, column: str, inputs: PhysicalPlanInputs
) -> pa.DataType | None:
    """The column's ACTUAL resident Arrow type, or `None` when the source is
    not a resident `pa.Table` (a `LazySource`, or absent). Read from the
    real array rather than the profile's coarse dtype label, matching the
    native route's own faker source-type guard (`native/_dispatch.py`'s
    `faker_source_type_not_string`): the profile collapses object/string/
    category to one label, which is not proof enough for the one-shot
    (non-streaming) shadow admission decision this slice makes at compile
    time.
    """
    source = inputs.caller_sources.get(table)
    if not isinstance(source, pa.Table):
        return None
    if column not in source.schema.names:
        # An uncovered faker column (config names a column the resident source
        # lacks) declines to bind here, exactly like the hash path, and defers
        # to the same downstream coverage gate -- never a bare KeyError.
        return None
    return source.schema.field(column).type


def _faker_pool_bindable(
    *,
    plan_slice: ColumnSeed,
    table: str,
    column: str,
    inputs: PhysicalPlanInputs,
    variant: Literal["pooled", "deterministic", "positional"] = "pooled",
) -> bool:
    """Boolean view of `_faker_pool_refusal` for callers that need no reason."""
    return (
        _faker_pool_refusal(
            plan_slice=plan_slice,
            table=table,
            column=column,
            inputs=inputs,
            variant=variant,
        )
        is None
    )


def _faker_pool_refusal(
    *,
    plan_slice: ColumnSeed,
    table: str,
    column: str,
    inputs: PhysicalPlanInputs,
    variant: Literal["pooled", "deterministic", "positional"],
) -> RouteDeclineCode | None:
    """The slice domain's remaining requirements beyond JC-5 (already proven
    by the caller's `requirements.fallback_policy == "native"` check): no
    `when` gate or vault persistence, a registered POOLABLE provider in the
    frozen C1 allowlist, a resident string/large_string source (or one of
    the variant's extra source types), and no FK participation for `table`. The allowlist is the one the
    chunked route's `real_type_rejection` reads, so the two routes cannot disagree on it.

    A `when:` predicate no longer refuses here (C8-iii-d-2): the per-column gate
    `when_native_rejection`, fronted by `when_columns_admitted`, is the one verdict that
    admits a positional+`when:` column on the unified route, so a non-admissible predicate
    declines the whole table to the full-frame oracle instead of binding a node that cannot run.
    """
    if plan_slice.vault:
        return RouteDeclineCode.FAKER_PROVIDER_NOT_NATIVE
    provider = plan_slice.provider
    if not isinstance(provider, str) or not provider:
        return RouteDeclineCode.FAKER_PROVIDER_NOT_NATIVE
    provider_native = (
        provider in _FAKER_PROVIDER_ALLOWLIST
        and classify_provider(provider, None, registry=inputs.registry) == "pool_native"
    )
    resident_type = _resident_source_type(table, column, inputs)
    # Source type first, as the chunked lane judges it: a non-string source is named for what it is.
    if resident_type is None:
        return RouteDeclineCode.FAKER_SOURCE_NOT_STRING
    source_refusal = faker_source_decline(
        resident_type, variant, provider_allowlisted=provider_native
    )
    if source_refusal is not None:
        return source_refusal
    if not provider_native or _table_in_fk_relationship(table, inputs):
        return RouteDeclineCode.FAKER_PROVIDER_NOT_NATIVE
    return None


def positional_categorical_bindable(
    plan_slice: ColumnSeed, table: str, column: str, inputs: PhysicalPlanInputs
) -> bool:
    """Whether a seeded non-deterministic categorical may bind natively: the config passes
    stage A (namespace, explicit all-string categories, buildable CDF, no `from_profile`),
    there is no vault, the resident source is `string`, and the table is in
    no FK relationship. Decided here, at the binding boundary, because the compiler binds
    every table of a multi-table shadow run without the single-table admission in front of it.

    A `when:` predicate no longer refuses here (C8-iii-d-2): `when_native_rejection`, fronted by
    `when_columns_admitted`, is the one verdict that admits a positional+`when:` column, so a
    non-admissible predicate declines the whole table to the full-frame oracle.
    """
    if plan_slice.deterministic or plan_slice.vault:
        return False
    artifact, _reason = prepare_positional_categorical(
        column,
        namespace=plan_slice.namespace,
        provider_config=provider_config_to_dict(plan_slice.provider_config),
    )
    return (
        artifact is not None
        and _resident_source_type(table, column, inputs) == pa.string()
        and not _table_in_fk_relationship(table, inputs)
    )


def _is_positional_faker(
    plan_slice: ColumnSeed, table: str, column: str, inputs: PhysicalPlanInputs
) -> bool:
    """Whether the compiled seed and the raw config both describe a position-keyed faker."""
    return (
        is_positional_faker_seed(plan_slice)
        and positional_faker_config_for_column(inputs.config, table, column) is not None
    )


def positional_faker_refusal(
    plan_slice: ColumnSeed, table: str, column: str, inputs: PhysicalPlanInputs
) -> RouteDeclineCode | None:
    """Why a position-keyed faker may not bind natively, or None when it may (and for a column
    that is not one). The domain is the chunked route's stage A (allowlisted provider) plus the
    unified conditions of `_faker_pool_refusal`; the slice's own determinism and cardinality mode
    are checked too, so a config and a compiled seed that disagree decline."""
    if not _is_positional_faker(plan_slice, table, column, inputs):
        return None
    return _faker_pool_refusal(
        plan_slice=plan_slice, table=table, column=column, inputs=inputs, variant="positional"
    )


def positional_faker_bindable(
    plan_slice: ColumnSeed, table: str, column: str, inputs: PhysicalPlanInputs
) -> bool:
    """Whether a non-deterministic REUSE faker may bind natively."""
    return (
        _is_positional_faker(plan_slice, table, column, inputs)
        and positional_faker_refusal(plan_slice, table, column, inputs) is None
    )


def _key_binding(key_source: str | None, params: OperatorParams) -> KeyBinding | None:
    """The non-secret key reference of a keyed operator. Its namespace is read from the
    resolved parameters, so the binding and the operator cannot disagree on it."""
    if isinstance(
        params,
        (
            PassthroughParams,
            RedactParams,
            TruncateParams,
            TextRedactParams,
            TextMaskParams,
            BucketizeParams,
            TopCodeParams,
        ),
    ):
        # text_mask is keyed on the mask key, but like text_redact its binding carries no
        # namespace-scoped KeyBinding (the mask key flows from the runtime context, and text_mask
        # keys its spans off the matched value, not a column namespace).
        return None
    if key_source is None or params.namespace is None:
        return None  # pragma: no cover - the per-operator guards leave neither unset
    return KeyBinding(key_source=key_source, namespace=params.namespace)


# A node the slice has no binding for and no more specific reason: a composite or group kind, a
# strategy outside the slice, or a binding input the config gate should have guaranteed.
_NOT_BOUND: Final = RouteDeclineCode.SLICE_STRATEGY_NOT_BOUND


def execution_binding_for_slice_node(
    work_node: WorkNode,
    *,
    table: str,
    inputs: PhysicalPlanInputs,
    requirements: NodeRequirements,
) -> ExecutionBinding | RouteDeclineCode:
    """The Task 4.4 C0 binding for one compiled `WorkNode`, or the `RouteDeclineCode` that
    names why it falls outside the shadowed slice: a different strategy, a composite/group
    node kind, or a strategy the native kernel did not admit at this node's resolved config
    (`requirements.fallback_policy != "native"`, whose reason `requirements.rejection` holds).
    """
    if work_node.kind != "scalar" or work_node.strategy not in SLICE_STRATEGIES:
        return requirements.rejection or _NOT_BOUND
    plan_slice = work_node.plan_slice
    if not isinstance(plan_slice, ColumnSeed):  # pragma: no cover - scalar nodes always carry one
        return _NOT_BOUND

    strategy = work_node.strategy
    column = work_node.columns[0]
    # A position-keyed variant resolves a non-native policy (the full-frame operators are
    # source-keyed), so its own predicate admits it here instead.
    faker_refusal = (
        positional_faker_refusal(plan_slice, table, column, inputs) if strategy == "faker" else None
    )
    positional = (
        strategy == "categorical"
        and positional_categorical_bindable(plan_slice, table, column, inputs)
    ) or (
        strategy == "faker"
        and faker_refusal is None
        and _is_positional_faker(plan_slice, table, column, inputs)
    )
    if requirements.fallback_policy != "native" and not positional:
        # A position-keyed faker that fails its own domain is named by that failure.
        return faker_refusal or requirements.rejection or _NOT_BOUND
    if requirements.output_arrow_schema is None:
        return RouteDeclineCode.SLICE_OUTPUT_TYPE_INDETERMINATE
    # No slice strategy declares a prepass (every admitted strategy is
    # row-local, non-global); a future strategy added to SLICE_STRATEGIES
    # without updating the shadow coordinator's "no prepasses" contract
    # (C1) must fail loudly here rather than bind silently. date_shift declares
    # no prepass: plan compile requires its date_format, and the declared-casting column that
    # may lack one is rejected by `date_shift_config_rejection`, so it returned above.
    if (
        requirements.required_prepasses
    ):  # pragma: no cover - unreachable while SLICE_STRATEGIES stays prepass-free
        raise AssertionError(
            f"{table}:{work_node.columns!r}: strategy {work_node.strategy!r} declared "
            f"required prepasses {requirements.required_prepasses!r}, which the shadow "
            "slice does not support; do not add it to SLICE_STRATEGIES."
        )

    cfg = provider_config_to_dict(plan_slice.provider_config)
    namespace = plan_slice.namespace
    caps = capabilities_for(strategy)

    # Admission (`requirements.fallback_policy == "native"`, checked above) already proved each
    # operator's config gate, so most of the guards below are defensive: a node that slipped
    # past them stays unbound and the shadow coordinator never runs it. The resolver below
    # resolves defaults; it never declines.
    prepared: PreparedCategorical | None = None
    pool_binding: PoolBinding | None = None
    if strategy == "hash":
        if caps.key_source is None or namespace is None:
            # hash_requires_namespace is enforced upstream of the native
            # route too (native_keyed_hash's own guard); a namespace-less
            # hash column never reaches here as a "native"-admitted node.
            return _NOT_BOUND
    elif strategy == "fpe":
        # fpe is mask-keyed and namespaced; a checksum the one decision declines leaves the node
        # unbound here, which sends that column (and a namespace-less one, which the oracle
        # raises `fpe_requires_namespace` for) to the full-frame oracle.
        if fpe_checksum_config_rejection(column, cfg, context="payload") is not None:
            return RouteDeclineCode.FPE_CHECKSUM_NOT_NATIVE
        if caps.key_source is None or namespace is None:
            return _NOT_BOUND
    elif strategy == "faker":
        # JC-5 already guarantees deterministic + reuse + a namespace; the pool size may be None
        # and then resolves to the default inside `resolve_faker_pool_identity`;
        # the position-keyed variant needs no configured namespace (it defaults per column).
        # Captured into locals so mypy narrows them instead of re-reading `plan_slice.*`
        # after the predicate call below, which it cannot prove leaves them unchanged.
        pool_size = plan_slice.pool_size
        provider = plan_slice.provider
        if caps.key_source is None or (namespace is None and not positional):
            return _NOT_BOUND  # pragma: no cover - JC-5 already guarantees these
        if not isinstance(provider, str) or not provider:
            return _NOT_BOUND  # pragma: no cover - faker always compiles a provider
        if not positional:
            pool_refusal = _faker_pool_refusal(
                plan_slice=plan_slice,
                table=table,
                column=column,
                inputs=inputs,
                # C5c-ii: the DETERMINISTIC variant keys from the source value, so it binds over
                # bool/int/uint beside string (the round-trip gate proved the pandas conversion
                # is value-identical). Float/temporal stay out: `_canonicalize_source` cannot
                # key them.
                variant="deterministic",
            )
            if pool_refusal is not None:
                return pool_refusal
        pool_binding = PoolBinding(provider=provider, plan_pool_size=pool_size)
    elif strategy == "categorical":
        # Deterministic, namespaced, string categories and a buildable CDF were proved by
        # `categorical_config_rejection`, which calls this same `prepare_categorical`.
        if caps.key_source is None or namespace is None:
            return _NOT_BOUND  # pragma: no cover - config gate guarantees both
        if positional:
            prepared, _reason = prepare_positional_categorical(
                column, namespace=namespace, provider_config=cfg
            )
        else:
            prepared, _reason = prepare_categorical(
                column, deterministic=True, namespace=namespace, provider_config=cfg
            )
        if prepared is None:
            return _NOT_BOUND  # pragma: no cover - config gate already proved it admissible
    elif strategy in ("bucket_perturb", "date_shift"):
        if caps.key_source is None or namespace is None:
            return _NOT_BOUND  # pragma: no cover - config gate guarantees both
        date_format = cfg.get("date_format")
        if not isinstance(date_format, str) or not date_format:
            return _NOT_BOUND  # pragma: no cover - config gate guarantees an explicit format
    elif strategy == "group_key":
        # group_key keys on a SIBLING column, not the target; `group_key_config_rejection`
        # already proved group_by is present and `length` is a valid even int in range.
        if group_by_sibling(cfg) is None:
            return _NOT_BOUND  # pragma: no cover - config gate guarantees a group_by
        if caps.key_source is None:
            return _NOT_BOUND  # pragma: no cover - group_key is mask-keyed

    params: OperatorParams
    if positional and strategy == "faker":
        params = positional_faker_params(plan_slice, table=table, column=column)
    else:
        params = resolve_operator_params(
            strategy,
            target=column,
            provider_config=cfg,
            namespace=namespace,
            prepared_categorical=prepared,
        )
    resolved_config: dict[str, Any] = dict(cfg)
    input_schema_column = column
    if isinstance(params, TruncateParams):
        resolved_config["keep"] = params.keep
    elif isinstance(params, GroupKeyParams):
        if not isinstance(params.length, int) or isinstance(params.length, bool):
            return _NOT_BOUND  # pragma: no cover - config gate guarantees an int length
        input_schema_column = params.group_by
    elif isinstance(params, DateShiftParams):
        # An explicit null bound is rejected at admission (`date_shift_<key>_not_int`).
        if not isinstance(params.min_days, int) or not isinstance(params.max_days, int):
            return _NOT_BOUND  # pragma: no cover - config gate guarantees int bounds
    key_binding = _key_binding(caps.key_source, params)
    if isinstance(params, FakerParams) and params.positional:
        # The draw keys on the job seed, from the selection namespace: the binding names that.
        if params.selection_namespace is None:
            return _NOT_BOUND  # pragma: no cover - positional_faker_params always sets it
        key_binding = KeyBinding(key_source="job_seed", namespace=params.selection_namespace)

    # Track A Option 2: resident-Arrow-authoritative typing. `inputs.caller_sources` is the
    # same resident table BOTH the unified-slice and pandas-oracle routes actually mask, so
    # binding this node's input type from it (rather than the profiler's separate
    # descriptor-backed re-read) is what lets a loosely-typed source (csv, fixed_width) admit
    # and stay byte-parity-safe. group_key's input is its SIBLING column (the coordinator
    # feeds `batch.column(group_by)` and admission checks that sibling's type), so the
    # binding carries the sibling's resident type, not the target's.
    input_type = (
        resolve_input_arrow_type(
            table, input_schema_column, inputs.profile, resident_sources=inputs.caller_sources
        )
        or pa.string()
    )
    input_schema = pa.schema([pa.field(input_schema_column, input_type)])

    return ExecutionBinding(
        operator_id=OPERATOR_ID_BY_STRATEGY[strategy],
        operator_reason=f"{_SLICE_ADMITTED_REASON_PREFIX}:{strategy}",
        resolved_config=tuple(sorted(resolved_config.items())),
        input_schema=input_schema,
        output_schema=requirements.output_arrow_schema,
        determinism_family=(
            draw_site_by_id(_POSITIONAL_DRAW_SITE[strategy]).family
            if positional
            else caps.draw_family
        ),
        determinism_version=inputs.plan.seed_protocol_version,
        key_binding=key_binding,
        diagnostic_obligations=requirements.diagnostic_reducers,
        required_prepasses=requirements.required_prepasses,
        batch_estimate=_batch_estimate(table, inputs),
        pool_binding=pool_binding,
        params=params,
        # Carried for every strategy so the run_operator guard fails closed on any unmasked `when`.
        when_expression=plan_slice.when,
    )
