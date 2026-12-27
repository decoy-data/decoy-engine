"""geo_generalize strategy handler (engine-v2 SP-08/SP-08b, 2026-06-28).

Thin V2 StrategyHandler wrapping ``decoy_engine.transforms.geo_generalize``.
Core logic (ZIP cascade, HIPAA Safe Harbor restricted-prefix check, H3 lat/lng
generalization, per-row evidence) lives in the transforms module for testability.

Per-row cascade decisions are surfaced as a ``QualityWarning`` with
code ``"geo_generalize_cascade"`` so the execution result carries an
auditable record of which rows were generalized and to what level. A ZIP column with cells that
are not a ZIP code adds a ``"geo_generalize_zip_unreadable"`` warning with their number.

Config keys accepted via ``plan.provider_config``:
  type         str       ``"zip"`` (SP-08) or ``"lat_lng"`` (SP-08b, requires [geo] extra).
  cascade      list[str] Ordered cascade levels ending with ``"suppress"``.
  k_threshold  int       Minimum count to retain a level. Default: 20000.

For type="lat_lng", the target column must contain "lat,lng" formatted strings.
Output is the H3 cell index string (not lat/lng coordinates).
Requires the optional [geo] extra (h3 library) when type="lat_lng".
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd

from decoy_engine import reasons
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.generation.pool._events import DetailInput, QualityWarning
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.transforms.geo_generalize import (
    CASCADE_LEVELS,
    HIPAA_K_THRESHOLD,
    SUPPORTED_TYPES,
    CascadeEvidence,
    GeoGeneralizeConfig,
    cascade_latlng_column,
    cascade_zip_column,
    rows_below_first_step,
)


class GeoGeneralizeHandler:
    """Geographic generalization: ZIP Safe Harbor cascade or H3 lat/lng cell snapping.

    Dispatches to the correct transform based on ``config.type``:
      - ``"zip"``     -> ``cascade_zip_column`` (HIPAA Safe Harbor, SP-08).
      - ``"lat_lng"`` -> ``cascade_latlng_column`` (H3 geospatial, SP-08b).

    Config validation runs at execution time, pre-mutation, fail-closed: an invalid
    ``provider_config`` raises ``PlanCompileError`` before any row is processed.
    Per-row cascade decisions are returned as a ``QualityWarning`` event so
    the execution adapter can surface them in ``ExecutionResult.warnings``.

    For ``type="lat_lng"``: requires the optional [geo] extra (h3 library).
    If h3 is absent, fails closed with a clear ImportError naming the extra.
    """

    name: str = "geo_generalize"
    namespace_required: bool = False
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option("type", "str", "zip", required=True, choices=SUPPORTED_TYPES),
        option(
            "cascade",
            "str_list",
            ("zip3", "state", "suppress"),
            required=True,
            choices=CASCADE_LEVELS,
        ),
        option("k_threshold", "int", HIPAA_K_THRESHOLD),
    )
    offer_in_wizard: bool = True

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        cfg = provider_config_to_dict(plan.provider_config)
        geo_cfg = GeoGeneralizeConfig.from_dict(cfg)

        if geo_cfg.type == "lat_lng":
            updated_df, evidence = cascade_latlng_column(df, column, geo_cfg)
        else:
            updated_df, evidence = cascade_zip_column(df, column, geo_cfg)

        counts = cascade_counts(evidence, geo_cfg.cascade)
        return updated_df, geo_generalize_warnings(counts, table=ctx.current_table, column=column)


_UNREADABLE = "unreadable"


def cascade_counts(evidence: CascadeEvidence, cascade: tuple[str, ...]) -> dict[str, int]:
    """What the warnings count: rows per decision below the first step, and unreadable cells.

    Counts only, so a route that works in parts adds them up per column."""
    counts = rows_below_first_step(evidence, cascade)
    if evidence.unreadable:
        counts[_UNREADABLE] = evidence.unreadable
    return counts


def geo_generalize_warnings(
    counts: Mapping[str, int], *, table: str, column: str
) -> list[QualityWarning]:
    """The warnings of one column. Every route builds them here."""
    below = {decision: rows for decision, rows in counts.items() if decision != _UNREADABLE}
    warnings: list[QualityWarning] = []
    if below:
        # Scalars only: a per-row map would carry row positions.
        detail: dict[str, DetailInput] = {"rows_generalized": sum(below.values())}
        detail.update((f"rows_{decision}", rows) for decision, rows in below.items())
        warnings.append(
            QualityWarning(
                code=reasons.warning.GEO_GENERALIZE_CASCADE,
                provider="geo_generalize",
                column=column,
                detail=detail,
            )
        )
    if counts.get(_UNREADABLE):
        warnings.append(
            QualityWarning(
                code=reasons.warning.GEO_GENERALIZE_ZIP_UNREADABLE,
                provider="geo_generalize",
                column=column,
                detail={"table": table, "rows": counts[_UNREADABLE]},
            )
        )
    return warnings
