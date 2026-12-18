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

import struct
from collections.abc import Sequence
from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._exact_int_sources import sampling_source
from decoy_engine.execution._runner import WorkNode
from decoy_engine.generation.composite import COMPOSITES
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2._adapter import ProviderSpec

_ABSENT = b"\x00"
_PRESENT = b"\x01"


def frame_members(members: Sequence[pd.Series[Any]]) -> list[bytes | None]:
    """One framed key per row from the source members, in role order; `None` for an all-null row."""
    nulls = [m.isna().to_numpy() for m in members]
    values = [m.tolist() for m in members]
    framed: list[bytes | None] = []
    for row in range(len(members[0]) if members else 0):
        parts: list[bytes] = []
        for member_nulls, member_values in zip(nulls, values, strict=True):
            if member_nulls[row]:
                parts.append(_ABSENT)
                continue
            body = faker_key_bytes(member_values[row])
            parts += [_PRESENT, struct.pack(">I", len(body)), body]
        framed.append(None if all(n[row] for n in nulls) else b"".join(parts))
    return framed


def _member_order(node: WorkNode, bundle_columns: Sequence[str]) -> list[str]:
    """The group's members in provider-role order: the bundle's slots first, then the rest.

    A fixed provider has no bundle, so its members keep their canonical (sorted) order. A member a
    custom bundle does not name follows the slots in the head's `coherent_with` order, then sorted.
    """
    group = set(node.columns)
    ordered = [c for c in bundle_columns if c in group]
    declared = node.plan_slice.coherent_with if isinstance(node.plan_slice, ColumnSeed) else ()
    rest = [c for c in (*declared, *node.columns) if c in group and c not in ordered]
    return [*ordered, *dict.fromkeys(rest)] if bundle_columns else list(node.columns)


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
                    f"composite group ({node.table!r}, {node.columns}) has no namespace "
                    "binding; build_namespace_registry should auto-bind the whole tuple."
                ),
            )
        col_seed = node.plan_slice
        if not isinstance(col_seed, ColumnSeed):
            raise ExecutionError(
                code=reasons.runtime.UNSUPPORTED_STRATEGY,
                message=f"composite node {node.columns} has no ColumnSeed plan slice.",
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
                        f"composite_custom on {node.columns}: provider_config['bundle'] "
                        f"must be a list, got {type(bundle_decl).__name__}."
                    ),
                )
        generator = descriptor.factory(coherent_namespace, ctx.registry, provider_config)
        if descriptor.variable_output:
            # The generator's constructor has accepted the bundle, so every item is a dict.
            bundle_columns = [item["column"] for item in provider_config.get("bundle") or []]

        # Every member is read before any output is written, so a bundle that overwrites one
        # member cannot change the key of the rows after it.
        missing = [c for c in node.columns if c not in df.columns]
        if missing:
            raise ExecutionError(
                code=reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING,
                message=(
                    f"composite {node.provider!r} group {node.columns} has member columns "
                    f"{missing} that are not in the frame."
                ),
            )
        order = _member_order(node, bundle_columns)
        members = [sampling_source(ctx, c, df[c], deterministic=True) for c in order]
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
        bundle = generator.generate_bundle(spec, len(df), deterministic=True, frames=frames)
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
                        f"composite {node.provider!r} produced output column {out_col!r} "
                        f"which is not in the frame; columns={node.columns}."
                    ),
                )
        for out_col, series in bundle.items():
            written = list(series)
            own_nulls = null_by_member.get(out_col)
            if own_nulls is not None:
                # A member keeps its own null: the bundle was drawn from the rest of the tuple.
                written = [pd.NA if own_nulls[i] else v for i, v in enumerate(written)]
            df[out_col] = written
        return df, []
