"""grouped_series column-level strategy (SP-10c / P5.S.grouped_series.1).

Generates a per-group series that resets or accumulates within each partition
defined by a group_by column, ordered by an order_by column. Two generators
ship in SP-10c:

  cumcount     - 0-based (or start-based) counter that resets at each group
                 boundary. No RNG needed; output is position within the sorted
                 group.
  monotone_walk - values that are non-decreasing within each group. Each step
                  is a seeded non-negative integer drawn from numpy RNG, so
                  the walk is deterministic under a fixed seed.

Pattern: pandas groupby cumcount + derive()-seeded monotone walk. cumcount
positions follow pandas GroupBy.cumcount() (per-group sequencing as in the SDV
PAR method: Zhang, Patki and Veeramachaneni, "Sequential Models in the Synthetic
Data Vault", arXiv:2207.14406, 2022; method only, no SDV code: SDV is BUSL-1.1).
Per-group RNG seeds for monotone_walk come from
decoy_engine.determinism._derive.derive(seed, namespace, group_label)
(HKDF-SHA256 + HMAC-SHA256, RFC 5869 + RFC 2104), so two monotone_walk
columns with the same groups produce independent walks.

  pandas cumcount reference: https://pandas.pydata.org/docs/reference/
  api/pandas.core.groupby.GroupBy.cumcount.html (pandas 2.x, Apache-2.0).

  numpy seeded RNG: numpy.random.default_rng for non-negative step sampling
  (NumPy, BSD License; https://numpy.org/doc/stable/reference/random/
  generator.html#numpy.random.Generator.integers).

Security design:
  The generator set is a CLOSED enumeration (GROUPED_SERIES_GENERATORS).
  Only the two listed generator names can construct a valid config. No
  eval() or exec() anywhere in this module.

Determinism:
  cumcount: deterministic by group-sort position; no RNG.
  monotone_walk: deterministic under the same 8-byte seed; uses per-group
  sub-key derived from the seed bytes and group position index.

Validation timing:
  group_by + order_by + generator: config-parse time (GroupedSeriesConfig.from_dict).
  column-ref existence: plan-compile time (check_grouped_series_refs).
  Validation never mutates (per engine rule).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine.determinism._derive import derive
from decoy_engine.determinism._group_label import group_label_source
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.transforms.group_key import no_group_value
from decoy_engine.transforms.option_lists import refuse_wrong_options
from decoy_engine.transforms.option_lists._computed_rows import DEFAULT_MAX_STEP, DEFAULT_STEP

# Closed enumeration of allowed generator names.
GROUPED_SERIES_GENERATORS: frozenset[str] = frozenset({"cumcount", "monotone_walk"})


@dataclass(frozen=True)
class GroupedSeriesConfig:
    """Configuration for a grouped_series column.

    Attributes:
        group_by:  Name of the column that partitions rows into groups.
        order_by:  Name of the column that defines sort order within each
                   group.
        generator: Which series generator to apply. One of "cumcount"
                   (default) or "monotone_walk".
        start:     Starting value for the first row of each group (default 0
                   for cumcount, 1 for monotone_walk).
        step:      Step size between positions in cumcount; minimum step for
                   monotone_walk (default 1).
        max_step:  Upper bound for the step per row in monotone_walk (default
                   10). Ignored by cumcount.
    """

    group_by: str
    order_by: str
    generator: str
    start: int
    step: int
    max_step: int

    @classmethod
    def from_dict(cls, cfg: dict[str, Any]) -> GroupedSeriesConfig:
        """Parse and validate a grouped_series config dict.

        group_by, order_by, and generator (when provided) are validated at
        parse time. Column-ref existence is validated at plan-compile time via
        check_grouped_series_refs.

        Args:
            cfg: Config dict with required keys ``group_by`` and ``order_by``.

        Raises:
            PlanCompileError: ``group_by`` is missing or empty.
            PlanCompileError: ``order_by`` is missing or empty.
            PlanCompileError: ``group_by`` and ``order_by`` name the same column.
            PlanCompileError: ``generator`` is set but not in
                GROUPED_SERIES_GENERATORS.
        """
        refuse_wrong_options("grouped_series", cfg, "group_by", "order_by")

        generator = str(cfg.get("generator", "cumcount"))
        if generator not in GROUPED_SERIES_GENERATORS:
            raise PlanCompileError(
                code=reasons.plan.GROUPED_SERIES_GENERATOR_INVALID,
                path="provider_config.generator",
                message=(
                    f"'generator' must be one of "
                    f"{sorted(GROUPED_SERIES_GENERATORS)!r}; got {generator!r}."
                ),
            )

        # Defaults differ by generator: cumcount starts at 0, monotone_walk at 1.
        default_start = 0 if generator == "cumcount" else 1
        refuse_wrong_options("grouped_series", cfg, "start", "step", "max_step")

        return cls(
            group_by=cfg["group_by"],
            order_by=cfg["order_by"],
            generator=generator,
            start=cfg.get("start", default_start),
            step=cfg.get("step", DEFAULT_STEP),
            max_step=cfg.get("max_step", DEFAULT_MAX_STEP),
        )


def apply_grouped_series(
    config: GroupedSeriesConfig,
    df: pd.DataFrame,
    seed: bytes,
    namespace: str,
) -> pd.Series:
    """Generate a per-group series column from the group_by + order_by columns.

    Pattern: pandas GroupBy.cumcount() for cumcount; derive()-seeded numpy RNG
    for monotone_walk (SDV per-group sequencing model; see module docstring).

    Args:
        config:    Parsed GroupedSeriesConfig.
        df:        DataFrame containing group_by and order_by columns.
        seed:      8-byte job seed for RNG-backed generators (monotone_walk).
        namespace: Per-column namespace string (e.g. "grouped_series/<col>")
                   passed to derive() so two monotone_walk columns in the
                   same job produce independent step streams.

    Returns:
        A pandas Series aligned to ``df``'s index with the series values.
    """
    try:
        group_col = config.group_by
        order_col = config.order_by
        n = len(df)

        if n == 0:
            return pd.Series([], dtype=int)

        # Annotate with original position so we can map results back to input order.
        pos_col = "__decoy_row_pos__"
        working = df[[group_col, order_col]].copy()
        # One missing label before the sort, so the rows with no group value stay together.
        missing = no_group_value(working[group_col])
        if missing.any():
            working[group_col] = working[group_col].mask(missing)
        working[pos_col] = range(n)

        if config.generator == "cumcount":
            return _apply_cumcount(config, working, group_col, order_col, pos_col, n)
        # monotone_walk
        return _apply_monotone_walk(
            config, working, group_col, order_col, pos_col, n, seed, namespace
        )
    except BaseException:
        del seed
        raise


def _groups_in_order(
    sorted_df: pd.DataFrame, group_col: str, pos_col: str
) -> Iterator[tuple[Any, int]]:
    """The group value and the source position of each row, each from its own typed column.

    A row of a frame has one common type, so read by row an integer group beside a float column is
    a float: ids above 2**53 fall together, and the text of an id depends on the other column.
    Every missing label comes out as None, so the missing rows are one group.
    """
    groups = sorted_df[group_col]
    labels = [
        None if missing else label
        for label, missing in zip(groups.tolist(), groups.isna().tolist(), strict=True)
    ]
    return zip(labels, sorted_df[pos_col].tolist(), strict=True)


def _apply_cumcount(
    config: GroupedSeriesConfig,
    working: pd.DataFrame,
    group_col: str,
    order_col: str,
    pos_col: str,
    n: int,
) -> pd.Series:
    """cumcount: position within each group after sorting by order_by.

    Pattern: equivalent to pandas GroupBy.cumcount() with a custom start/step.
    Reference: pandas.core.groupby.GroupBy.cumcount (pandas 2.x, Apache-2.0).
    """
    sorted_df = working.sort_values([group_col, order_col], kind="stable")

    result: list[int] = [0] * n
    current_group: Any = object()  # sentinel, never equal to a real value
    counter = 0

    for g, orig_pos in _groups_in_order(sorted_df, group_col, pos_col):
        if g != current_group:
            current_group = g
            counter = 0
        result[orig_pos] = config.start + counter * config.step
        counter += 1

    return pd.Series(result, dtype=int)


def _apply_monotone_walk(
    config: GroupedSeriesConfig,
    working: pd.DataFrame,
    group_col: str,
    order_col: str,
    pos_col: str,
    n: int,
    seed: bytes,
    namespace: str,
) -> pd.Series:
    """monotone_walk: non-decreasing values within each group.

    Each step is a non-negative integer drawn from a seeded
    numpy.random.default_rng. Steps are in [config.step, config.max_step].
    The first value in each group is config.start.

    Per-group RNG seed: derive(seed, namespace, group_label_utf8)[:8]
    (HKDF-SHA256 + HMAC-SHA256). The namespace includes the column name so
    two monotone_walk columns produce independent step streams even when
    they share the same group_by column and group labels.
    """
    try:
        sorted_df = working.sort_values([group_col, order_col], kind="stable")

        result: list[int] = [0] * n
        current_group: Any = object()
        cumulative = config.start
        group_rng: np.random.Generator | None = None

        for g, orig_pos in _groups_in_order(sorted_df, group_col, pos_col):
            if g != current_group:
                current_group = g
                cumulative = config.start
                g_seed = int.from_bytes(
                    derive(seed, namespace, group_label_source(g))[:8],
                    "big",
                )
                group_rng = np.random.default_rng(g_seed)
            # First row of the group gets start; subsequent rows add a non-neg step.
            result[orig_pos] = cumulative
            if group_rng is not None:
                step = int(group_rng.integers(config.step, config.max_step + 1))
                cumulative += step

        return pd.Series(result, dtype=int)
    except BaseException:
        del seed
        raise
