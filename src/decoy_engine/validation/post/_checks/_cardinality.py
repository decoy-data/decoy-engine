"""cardinality scan (engine-v2 S10): output distinct count vs the strategy contract.

Per the 8-scan table: `unique` mode -> a delivered one-to-one map (hard fail when it is not);
`match_source_cardinality` -> the same check as a WARN. Records a `DistinctCount` (source +
output) per masked column. A deterministic `faker` column in `reuse` mode is a keyed many-to-one
pick, so it also gets a `cardinality_collisions` WARN when distinct source values merged into
shared outputs.

Every verdict reads one input, `delivered_pairs`: the aligned source values and the delivered
output values at the same surviving rows, so quarantine and cast drops cannot turn a correct
delivery into a failure (a one-to-one map stays one-to-one when rows are removed). Sources are
counted by `faker_key_bytes`, the key the draw used. A column the scan cannot judge (no aligned
source, a length mismatch, a `when:` gate) gets a `cardinality_not_checked` warning and no verdict.
The informational `DistinctCount` source count prefers `ColumnProfile.distinct_count`; it feeds no
verdict.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

from decoy_engine import reasons
from decoy_engine.generation.pool import effective_pool_size, faker_key_bytes
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.validation.post._scan import ScanContext, ScanOutcome, column_values
from decoy_engine.validation.post._types import DistinctCount

if TYPE_CHECKING:
    from decoy_engine.plan._types import ColumnSeed
    from decoy_engine.profile import ColumnProfile

_NAME = "cardinality"


def _source_name(seed: ColumnSeed) -> str:
    """The warning's `provider`: the provider, or the strategy for a scalar transform."""
    return seed.provider or seed.strategy


def run_cardinality(ctx: ScanContext) -> ScanOutcome:
    distinct_counts: dict[str, DistinctCount] = {}
    warnings: list[QualityWarning] = []
    failed = False

    profile_lookup: dict[tuple[str, str], ColumnProfile] = {
        (table.name, col.name): col for table in ctx.profile.tables for col in table.columns
    }

    for table_name, table_seed in ctx.plan.seed_envelope.per_table:
        out_table = ctx.outputs.get(table_name)
        if out_table is None:
            continue
        for col_name, seed in table_seed.per_column:
            if col_name not in out_table.column_names:
                continue
            out_non_null = [v for v in column_values(out_table, col_name) if v is not None]
            output_distinct = len(set(out_non_null))
            source_distinct = _source_distinct(ctx, profile_lookup, table_name, col_name)
            key = f"{table_name}.{col_name}"
            distinct_counts[key] = DistinctCount(
                source_distinct=source_distinct, output_distinct=output_distinct
            )

            if seed.strategy != "faker":
                continue
            mode = seed.cardinality_mode
            if mode not in ("unique", "match_source_cardinality", "reuse"):
                continue
            if seed.when:
                # The rule masks only the gated rows and the scan cannot tell which, so a count
                # over all rows would include passthrough values.
                if mode != "reuse":
                    warnings.append(_not_checked(table_name, col_name, seed, "when_gated"))
                continue
            pairs = delivered_pairs(ctx, table_name, col_name)
            if pairs is None:
                if mode != "reuse":
                    warnings.append(_not_checked(table_name, col_name, seed, "no_aligned_source"))
                continue
            verdict = mode_verdict(*pairs)
            if mode == "unique" and not verdict.one_to_one:
                failed = True
            elif mode == "match_source_cardinality" and not verdict.one_to_one:
                warnings.append(
                    QualityWarning(
                        code=reasons.warning.CARDINALITY_MATCH_DEVIATION,
                        provider=_source_name(seed),
                        column=col_name,
                        detail={
                            "table": table_name,
                            "source_distinct": verdict.source_distinct,
                            "output_distinct": verdict.output_distinct,
                        },
                    )
                )
            elif mode == "reuse" and seed.deterministic:
                collision = _collision_warning(table_name, col_name, seed, verdict)
                if collision is not None:
                    warnings.append(collision)

    return ScanOutcome(
        name=_NAME, failed=failed, distinct_counts=distinct_counts, warnings=tuple(warnings)
    )


def _source_distinct(
    ctx: ScanContext,
    profile_lookup: Mapping[tuple[str, str], ColumnProfile],
    table_name: str,
    col_name: str,
) -> int:
    col_profile = profile_lookup.get((table_name, col_name))
    if col_profile is not None and col_profile.distinct_count is not None:
        return int(col_profile.distinct_count)
    src_table = ctx.sources.get(table_name)
    if src_table is None:
        return 0
    return len({v for v in column_values(src_table, col_name) if v is not None})


class Verdict(NamedTuple):
    """Counts over the delivered (source, output) pairs of one column."""

    source_distinct: int
    output_distinct: int
    pair_distinct: int
    null_outputs: int

    @property
    def one_to_one(self) -> bool:
        """Every distinct source has its own output, no output was nulled, and nothing else mixed."""
        return (
            self.null_outputs == 0
            and self.source_distinct == self.output_distinct == self.pair_distinct
        )


def delivered_pairs(
    ctx: ScanContext, table: str, column: str
) -> tuple[list[bytes], list[Any]] | None:
    """The source key bytes and the output values at the delivered rows whose source is present.

    `ctx.sources` is the source the runner aligned to the delivered output (quarantine and cast
    drops removed), so equal positions are the same row. A source is missing by the rule the
    masking path reads (`faker_missing_mask`: pandas' own `isna()` of the converted column), so a
    NaN in a NumPy-backed float column is missing, as the handler delivers null for it, and a NaN
    in an Arrow-extension float column is a value. None (not checked) when the source or the column
    is missing or the lengths differ.
    """
    from decoy_engine.execution.native._faker_null_mask import faker_missing_mask

    source = ctx.sources.get(table)
    out = ctx.outputs.get(table)
    if source is None or out is None:
        return None
    if column not in source.column_names or column not in out.column_names:
        return None
    if source.num_rows != out.num_rows:
        return None
    keys: list[bytes] = []
    outputs: list[Any] = []
    missing = faker_missing_mask(source, column).to_pylist()
    for src, delivered, absent in zip(
        column_values(source, column), column_values(out, column), missing, strict=True
    ):
        if not absent:
            keys.append(faker_key_bytes(src))
            outputs.append(delivered)
    return keys, outputs


def mode_verdict(source_keys: Sequence[bytes], outputs: Sequence[Any]) -> Verdict:
    """Distinct sources, distinct outputs and distinct (source, output) pairs of the delivery."""
    try:
        populated = [o for o in outputs if o is not None]
        return Verdict(
            source_distinct=len(set(source_keys)),
            output_distinct=len(set(populated)),
            pair_distinct=len({(k, o) for k, o in zip(source_keys, outputs, strict=True)}),
            null_outputs=len(outputs) - len(populated),
        )
    except BaseException:
        del source_keys
        raise


def _not_checked(table: str, column: str, seed: ColumnSeed, reason: str) -> QualityWarning:
    return QualityWarning(
        code=reasons.warning.CARDINALITY_NOT_CHECKED,
        provider=_source_name(seed),
        column=column,
        detail={"table": table, "reason": reason},
    )


def _collision_warning(
    table_name: str, col_name: str, seed: ColumnSeed, verdict: Verdict
) -> QualityWarning | None:
    """A `cardinality_collisions` warning for a deterministic faker `reuse` column that merged
    sources. Deterministic faker picks `pool.values[derive_index(...)]`, so two distinct sources can
    share an output. The detail holds names and counts only."""
    distinct_lost = verdict.source_distinct - verdict.output_distinct
    if distinct_lost <= 0:
        return None
    return QualityWarning(
        code=reasons.warning.CARDINALITY_COLLISIONS,
        provider=_source_name(seed),
        column=col_name,
        detail={
            "table": table_name,
            "source_distinct": verdict.source_distinct,
            "output_distinct": verdict.output_distinct,
            "distinct_lost": distinct_lost,
            "pool_size": effective_pool_size(seed.pool_size, dict(seed.provider_config)),
        },
    )
