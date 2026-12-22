"""determinism_sample scan (engine-v2 S10): deterministic columns are stable.

For a deterministic-mode column the masking contract is "same source value ->
same masked value". This scan audits that single-run-observable invariant over a
sample (up to `ctx.sample_size` rows): if any source value maps to two different
output values, the column is non-deterministic and the job hard-fails.

NOTE (design choice flagged for Dennis at end-of-sprint): the spec phrased this as
"replay the determinism / cross-run reproducibility." Cross-RUN byte-identity is
not observable from a single run's output (and re-deriving it would re-implement
each strategy and couple the validator to S9). The within-run "same source -> same
masked" invariant is the strongest single-run-auditable form and is what S9's
deterministic path guarantees; cross-run reproducibility is already S9-tested and
S13-gated. If Dennis wants a true re-derive replay, that is a follow-up.

A composite group (`coherent_with`) draws by its whole source tuple, so one member value
can map to different outputs in rows whose other members differ. The unit audited is the
group: the same source tuple must give the same output tuple. Tuples compare as the canonical
framed bytes masking keys on (`frame_members`), so a struct or list member, unhashable as a Python
value, is compared like any other.
"""

from __future__ import annotations

import pyarrow as pa

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.generation.composite import admitted_kept_roles, frame_members
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper
from decoy_engine.validation.post._scan import ScanContext, ScanOutcome

_NAME = "determinism_sample"


def _audited_group(
    col_name: str, coherent_with: tuple[str, ...], kept: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """The columns that are keyed together: the group of a composite member, else the column.

    A role the group keeps is part of the draw's key, so the same masked pair under two kept
    values is two source tuples."""
    return tuple(sorted({col_name, *coherent_with, *kept}))


def _frames(
    table: pa.Table, table_name: str, group: tuple[str, ...], sample_size: int
) -> list[bytes | None]:
    """The first `sample_size` rows of `group` as one framed key per row."""
    members = [
        arrow_to_series(
            table.column(c).slice(0, sample_size),
            on_unrepresentable=source_column_unrepresentable(table_name),
            types_mapper=exact_int_types_mapper,
        )
        for c in group
    ]
    return frame_members(members)


def run_determinism_sample(ctx: ScanContext) -> ScanOutcome:
    failed = False
    for table_name, table_seed in ctx.plan.seed_envelope.per_table:
        out_table = ctx.outputs.get(table_name)
        src_table = ctx.sources.get(table_name)
        if out_table is None or src_table is None:
            continue
        audited: set[tuple[str, ...]] = set()
        strategies = {name: seed.strategy for name, seed in table_seed.per_column}
        for col_name, seed in table_seed.per_column:
            if not seed.deterministic:
                continue
            kept = admitted_kept_roles(seed.provider, seed.provider_config, strategies)
            group = _audited_group(col_name, seed.coherent_with, kept)
            if group in audited:
                continue
            audited.add(group)
            if any(
                c not in out_table.column_names or c not in src_table.column_names for c in group
            ):
                continue
            if src_table.num_rows != out_table.num_rows:
                continue
            mapping: dict[bytes | None, bytes | None] = {}
            sources = _frames(src_table, table_name, group, ctx.sample_size)
            masked_rows = _frames(out_table, table_name, group, ctx.sample_size)
            for source, masked in zip(sources, masked_rows, strict=True):
                if source is None:
                    continue
                if source in mapping and mapping[source] != masked:
                    failed = True
                    break
                mapping[source] = masked
            if failed:
                break
        if failed:
            break
    return ScanOutcome(name=_NAME, failed=failed)
