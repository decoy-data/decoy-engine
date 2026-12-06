"""A `statistical` column as one persistent stream (GEN-STREAM-ALL S3a-1 and S3a-2).

`sample_column` seeds row `i` with `col_seed + start + i`, so a batch drawn with `start=offset`
equals the same rows of one whole-column draw. The stream holds no draw state; batches may arrive
in any partition. `FidelitySample` keeps the first rows of each scored column so the table-end
fidelity gate can score a bounded sample instead of the whole column.

A conditioned column reads its parent's batch (the post-mask, pre-cast values legacy holds in
`generated`) and counts the rows whose parent has no fitted combination across batches.
`StatisticalTableEnd` owns the table-end work: the unseen-parent records, then the fidelity gate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from decoy_engine.generation.statistical._sample import (
    FallbackTally,
    _conditional_lookup,
    sample_column,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from decoy_engine.generation.pool import QualityWarning
    from decoy_engine.generation.statistical._spec import StatisticalSpec
    from decoy_engine.generation.stream._inputs import ColumnInputs


class StatisticalStream:
    def __init__(self, spec: StatisticalSpec, col_seed: int) -> None:
        self._spec = spec
        self._col_seed = col_seed
        counted = spec.kind == "categorical" and spec.condition_on is not None
        self._conditional = _conditional_lookup(spec) if counted else {}
        self.tally: FallbackTally | None = FallbackTally() if counted else None

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return sample_column(self._spec, size, col_seed=self._col_seed, start=offset)

    def next_batch_from(
        self, offset: int, size: int, siblings: Mapping[str, list[Any]]
    ) -> list[Any]:
        if self._spec.condition_on is None:
            return self.next_batch(offset, size)
        # `parent_values` is indexed by the batch row, `start` seeds by the absolute row.
        parent = siblings.get(self._spec.condition_on)
        if self.tally is not None and parent is not None:
            self.tally.add(self._conditional, parent, size)
        return sample_column(
            self._spec, size, col_seed=self._col_seed, parent_values=parent, start=offset
        )


def open_statistical_stream(
    col: dict[str, Any], spec: StatisticalSpec, derive_key: Any, seed: int
) -> StatisticalStream:
    """The stream with the seed legacy `statistical_generate` uses, from the pinned digest.

    The digest keeps the seed from hashing `snapshot_file` off disk, so a file replaced or
    deleted after compile changes nothing.
    """
    from decoy_engine.generation._statistical_column import statistical_content_digests
    from decoy_engine.generators.derivation import GenDeriveContext

    ctx = GenDeriveContext.for_column(
        derive_key=derive_key,
        column_config=col,
        fallback_seed=seed,
        content_digests=statistical_content_digests(spec),
    )
    return StatisticalStream(spec, ctx.base_int("np"))


def statistical_mask_context(
    col: dict[str, Any], table: str, derive_key: Any, seed: int, inputs: ColumnInputs
) -> Any:
    """The null mask's seed context, built as legacy builds it (`null_seed_digests`).

    A statistical column's mask hashes `snapshot_file` off disk unless the run is pinned, so a
    file replaced after compile moves the mask and a deleted one fails here, before the first
    batch. The values keep the pinned digest.
    """
    from decoy_engine.generation._statistical_column import null_seed_digests
    from decoy_engine.generators.derivation import GenDeriveContext

    digests = null_seed_digests(col, table, inputs.pinned, inputs.statistical_specs, None, None)
    return GenDeriveContext.for_column(
        derive_key=derive_key, column_config=col, fallback_seed=seed, content_digests=digests
    )


class FidelitySample:
    """The first `cap` values of each scored column, in the pre-cast form legacy scores."""

    def __init__(self, names: Iterable[str], cap: int) -> None:
        self.data: dict[str, list[Any]] = {name: [] for name in names}
        self._cap = cap

    def add(self, name: str, values: list[Any]) -> None:
        kept = self.data.get(name)
        if kept is not None and len(kept) < self._cap:
            kept.extend(values[: self._cap - len(kept)])


class StatisticalTableEnd:
    """Everything a table's statistical columns do once its last batch is out.

    One per table: the fidelity sample the batches fill, and the unseen-parent tally of each
    conditioned column, in declared order.
    """

    def __init__(self, scored: Iterable[str], sample_rows: int) -> None:
        self.sample = FidelitySample(scored, sample_rows)
        self.tallies: dict[str, FallbackTally] = {}

    def register(self, column: str, stream: StatisticalStream) -> None:
        if stream.tally is not None:
            self.tallies[column] = stream.tally

    def finish(
        self,
        config: dict[str, Any],
        table: dict[str, Any],
        inputs: ColumnInputs,
        rows: int,
        on_warning: Callable[[QualityWarning], None] | None,
    ) -> None:
        """The unseen-parent records, then the fidelity record, as legacy orders them."""
        # Lazy: the gate pulls in pandas and the quality package.
        from decoy_engine.generation._statistical_column import (
            emit_unseen_parents,
            warn_on_table_fidelity,
        )

        name = table["name"]
        for column, tally in self.tallies.items():
            spec = inputs.statistical_specs[(name, column)]
            emit_unseen_parents(
                "statistical",
                name,
                spec.column,
                str(spec.condition_on),
                tally.counts(),
                rows,
                on_warning,
            )
        warn_on_table_fidelity(
            config,
            table["generate_columns"],
            self.sample.data,
            table_name=name,
            statistical_specs=dict(inputs.statistical_specs),
            snapshot_index_for_column=dict(inputs.snapshot_index_for_column),
            snapshot_artifacts=list(inputs.snapshot_artifacts),
            on_warning=on_warning,
        )


__all__ = [
    "FidelitySample",
    "StatisticalStream",
    "StatisticalTableEnd",
    "open_statistical_stream",
    "statistical_mask_context",
]
