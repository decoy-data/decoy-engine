"""A fixed-width `statistical` column as one persistent stream (GEN-STREAM-ALL S3a-1).

`sample_column` seeds row `i` with `col_seed + start + i`, so a batch drawn with `start=offset`
equals the same rows of one whole-column draw. The stream holds no draw state; batches may arrive
in any partition. `FidelitySample` keeps the first rows of each scored column so the table-end
fidelity gate can score a bounded sample instead of the whole column.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from decoy_engine.generation.statistical._sample import sample_column

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from decoy_engine.generation.statistical._spec import StatisticalSpec


class StatisticalStream:
    def __init__(self, spec: StatisticalSpec, col_seed: int) -> None:
        self._spec = spec
        self._col_seed = col_seed

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return sample_column(self._spec, size, col_seed=self._col_seed, start=offset)

    def next_batch_from(
        self, offset: int, size: int, siblings: Mapping[str, list[Any]]
    ) -> list[Any]:
        # An unconditioned column reads no sibling; admission refuses `condition_on`.
        return self.next_batch(offset, size)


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


class FidelitySample:
    """The first `cap` values of each scored column, in the pre-cast form legacy scores."""

    def __init__(self, names: Iterable[str], cap: int) -> None:
        self.data: dict[str, list[Any]] = {name: [] for name in names}
        self._cap = cap

    def add(self, name: str, values: list[Any]) -> None:
        kept = self.data.get(name)
        if kept is not None and len(kept) < self._cap:
            kept.extend(values[: self._cap - len(kept)])


__all__ = ["FidelitySample", "StatisticalStream", "open_statistical_stream"]
