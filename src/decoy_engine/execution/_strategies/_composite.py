"""composite routing for the execution adapter (engine-v2 S9, MASK-VALUE-KEYED S3).

A composite WorkNode (kind == "composite") writes multiple coherent output
columns in ONE pass via the S8 `CompositeGenerator.generate_bundle` (S9 spec
§6.2). The registry binding for a composite is a `CompositeAdapter` whose
`generate()` raises `composite_requires_bundle_path`; the actual generator is
built here via the factory + the whole-tuple namespace the registry resolved
(`namespace_registry.for_column(table, sorted(output_columns))`).

Every composite draws by source value from the mask key. The key of a row is the whole tuple of
the group's source members in stable provider-role order (fixed providers: their canonical column
order; `composite_custom`: the bundle's slot order, then any member the bundle does not name in
the head's declaration order). Each member is framed as one presence byte (`00` null, `01`
present) and, when present, the length as four unsigned big-endian bytes and `faker_key_bytes` of
the value. The length prefix keeps `("ab", "c")` apart from `("a", "bc")` and the presence byte keeps
a null apart from an empty string. A row whose members are all null has no key and delivers a null
bundle; a null member of a populated row keeps its own null. Members read through
`sampling_source`, so an integer beside a null keys by its exact Arrow value.
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text
from decoy_engine._execution_error import name_repr, names_text
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._runner import WorkNode
from decoy_engine.generation.composite import (
    COMPOSITES,
    frame_members,
    keep_warning_counts,
    kept_roles,
)
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.profile._csv_reader import source_refusal
from decoy_engine.providers_v2._adapter import ProviderSpec


def _member_order(
    node: WorkNode,
    bundle_columns: Sequence[str],
    kept: Sequence[str] = (),
) -> list[str]:
    """The group's members in provider-role order: the bundle's slots first, then the rest.

    A fixed provider has no bundle, so its members keep their canonical (sorted) order: the
    group's own columns exactly as main reads them, whether or not they are provider roles. A
    group that keeps a role also reads it: the sorted union of the group and the kept roles. The
    kept role is a column of the table but not a member of the group. A member a custom bundle
    does not name follows the slots in the head's `coherent_with` order, then sorted.
    """
    group = set(node.columns)
    ordered = [c for c in bundle_columns if c in group]
    declared = node.plan_slice.coherent_with if isinstance(node.plan_slice, ColumnSeed) else ()
    rest = [c for c in (*declared, *node.columns) if c in group and c not in ordered]
    if bundle_columns:
        return [*ordered, *dict.fromkeys(rest)]
    if not kept:
        return list(node.columns)
    return sorted({*node.columns, *kept})


class CompositeHandler:
    """Runs a composite node's generate_bundle and writes its output columns."""

    name: str = "<composite>"

    def run(
        self,
        df: pd.DataFrame,
        node: WorkNode,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        coherent_namespace = ctx.namespace_registry.for_column(node.table, node.columns)
        if coherent_namespace is None:
            raise ExecutionError(
                code=reasons.runtime.COMPOSITE_NAMESPACE_UNRESOLVED,
                message=(
                    f"composite group ({name_repr(node.table)}, {names_text(node.columns)}) has no namespace "
                    "binding; build_namespace_registry should auto-bind the whole tuple."
                ),
            )
        col_seed = node.plan_slice
        if not isinstance(col_seed, ColumnSeed):
            raise ExecutionError(
                code=reasons.runtime.UNSUPPORTED_STRATEGY,
                message=f"composite node {names_text(node.columns)} has no ColumnSeed plan slice.",
            )

        descriptor = COMPOSITES.get(node.provider or "")
        if descriptor is None:
            raise ExecutionError(
                code=reasons.runtime.UNSUPPORTED_STRATEGY,
                message=f"unknown composite provider {node.provider!r}.",
            )
        provider_config = dict(col_seed.provider_config)
        bundle_columns: list[str] = []
        if descriptor.variable_output:
            # The bundle declaration (a list of {column, provider, optional config} dicts) rides
            # in provider_config["bundle"]. Plan-compile has validated the wiring and the
            # generator's own constructor rejects a malformed bundle; only the container type is
            # checked here, because generation must not raise execution errors.
            bundle_decl = provider_config.get("bundle") or []
            if not isinstance(bundle_decl, list):
                raise ExecutionError(
                    code=reasons.runtime.COMPOSITE_CUSTOM_BUNDLE_SHAPE,
                    message=(
                        f"composite_custom on {names_text(node.columns)}: provider_config['bundle'] "
                        f"must be a list, got {type(bundle_decl).__name__}."
                    ),
                )
        generator = descriptor.factory(coherent_namespace, ctx.registry, provider_config)
        if descriptor.variable_output:
            # The generator's constructor has accepted the bundle, so every item is a dict.
            bundle_columns = [item["column"] for item in provider_config.get("bundle") or []]

        # Every role is read before any output is written, so a bundle that overwrites one
        # member cannot change the key of the rows after it. A kept role is read, never written.
        kept = kept_roles(col_seed.provider_config)
        order = _member_order(node, bundle_columns, kept)
        # The generator reads a typed source for every output column, not only the group's roles:
        # a lone fixed head or a custom slot outside its group still has its source in the frame.
        # The frame keys on `order` alone, so grouped bytes do not depend on the extra sources.
        source_columns = dict.fromkeys((*order, *generator.output_columns))
        if [c for c in source_columns if c not in df.columns]:
            raise ExecutionError(code=reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
        if kept:
            _require_text_members(ctx, node, order, df)
        member_sources = {c: df[c] for c in source_columns}
        members = [member_sources[c] for c in order]
        null_by_member = {c: m.isna().to_numpy() for c, m in zip(order, members, strict=True)}
        frames = frame_members(members)

        # The group keys by value from the mask key, never by position from the job seed.
        spec = ProviderSpec(
            locale=None,
            deterministic=True,
            namespace=coherent_namespace,
            seed=ctx.mask_key,
            extra=dict(col_seed.provider_config),
        )
        bundle = generator.generate_bundle(
            spec,
            len(df),
            deterministic=True,
            frames=frames,
            member_sources=member_sources,
        )
        # The column the provider is declared on must be written: an unwritten one keeps its raw
        # source value. A `coherent_with` member the bundle does not write is the declared key-only
        # shape (it has its own strategy), so only the head is held to this.
        head = set(node.columns) - set(col_seed.coherent_with)
        if head - set(bundle) - set(kept):
            raise ExecutionError(code=reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
        # Counted before any write: the sources must be the values the draw saw.
        warnings = _keep_warnings(node, provider_config, order, members, frames)
        op = ctx.current_operation  # the compiled operation, stamped by the dispatcher
        declared = None if op is None or op.wildcard else op.writes
        for out_col in bundle:
            # A generated key outside the declared outputs is refused before any assignment.
            if out_col not in df.columns or (declared is not None and out_col not in declared):
                # A composite that cannot write a declared output column is a
                # wiring error, not a silent partial-write (Dennis slice-2h M1).
                raise ExecutionError(
                    code=reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING,
                    message=(
                        f"composite {node.provider!r} produced output column {name_repr(out_col)} "
                        f"which is not in the frame; columns={names_text(node.columns)}."
                    ),
                )
        for out_col, series in bundle.items():
            written = list(series)
            own_nulls = null_by_member.get(out_col)
            if own_nulls is not None:
                # A member keeps its own null: the bundle was drawn from the rest of the tuple.
                written = [pd.NA if own_nulls[i] else v for i, v in enumerate(written)]
            df[out_col] = written
        return df, warnings


def _require_text_members(
    ctx: StrategyContext, node: WorkNode, roles: Sequence[str], df: pd.DataFrame
) -> None:
    """Refuse a keep group whose bound columns are not text, before any draw.

    The plan rule (K3) admits a keep group from its declarations. A transform can still bind a
    declared name to another array (a derive creating the column), and a loader can hand over
    another type than it declared. So every role the node reads must be a text column of the
    schema the run holds for the table (after every transform) and hold text now. `string` and
    `large_string` are one text family: a reader's width is never a refusal. The refusal is the
    source-declaration one and carries the table only: no column name, type or value."""
    schema = ctx.source_schemas.get(node.table)
    if schema is None or not all(
        role in schema.names
        and is_text(schema.field(role).type)
        and pd.api.types.is_string_dtype(df[role].dtype)
        for role in roles
    ):
        raise source_refusal(
            reasons.config.SOURCE_FILE_DECLARED_COLUMN_MISSING,
            node.table,
            "has an address group member that is not a text column",
        )


def _keep_warnings(
    node: WorkNode,
    provider_config: dict[str, object],
    order: Sequence[str],
    members: Sequence[pd.Series],
    frames: Sequence[bytes | None],
) -> list[QualityWarning]:
    """The two value-free counts of a group that keeps a role (empty for any other group)."""
    kept = kept_roles(provider_config)
    if not kept:
        return []
    unknown, small = keep_warning_counts(
        dict(zip(order, members, strict=True)), kept, [f is not None for f in frames]
    )
    where = {"table": node.table}
    column, provider = node.columns[0], node.provider or "composite"
    warnings: list[QualityWarning] = []
    if unknown:
        warnings.append(
            QualityWarning(
                code=reasons.warning.LOCALITY_KEEP_UNKNOWN_VALUE,
                provider=provider,
                column=column,
                detail={**where, "rows": unknown},
            )
        )
    if small:
        warnings.append(
            QualityWarning(
                code=reasons.warning.LOCALITY_SMALL_CANDIDATE_SET,
                provider=provider,
                column=column,
                detail={**where, "rows": small},
            )
        )
    return warnings
