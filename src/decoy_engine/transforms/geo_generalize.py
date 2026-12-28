"""geo_generalize strategy (SP-08 / P5.S.geo_generalize.1+2): geographic generalization.

Two generalization types:

ZIP (type="zip"):
  Implements k-threshold geographic generalization for ZIP-format columns per the
  HIPAA Safe Harbor de-identification standard (45 CFR 164.514(b)(2)). Each row
  is generalized to the most specific level whose in-dataset count satisfies the
  k-threshold; if no level satisfies the threshold, the value is suppressed.

  Input: `zip_codes.read_zip5` says which cells are a ZIP code. Any other non-blank cell is
  suppressed and counted.

  Cascade levels (ZIP type):
    zip5      -- retain the full 5-digit ZIP (satisfies threshold when >= k records
                 in the dataset share this ZIP5).
    zip3      -- generalise to the 3-digit prefix, only when the shipped census table
                 shows more than 20,000 people for it (45 CFR 164.514(b)(2)(i)(B));
                 otherwise this level is skipped.
    state     -- generalise to the 2-letter state abbreviation derived from the
                 ZIP5. Satisfies threshold when >= k records in the dataset share
                 the same state.
    suppress  -- replace with empty string ("") when no level satisfies the threshold.

  Restricted ZIP3 prefixes:
    The ``us_zip3_population`` reference table holds the 2020 Census population of each 3-digit
    prefix (all ZCTAs with the same first three digits). A prefix is restricted when it has
    20,000 people or fewer, when it was on the earlier list from 2000 Census data, or when the
    table does not know it. Built by ``scripts/reference_tables/build_us_zip3.py``.

Lat/Lng (type="lat_lng"):
  Implements H3 geospatial generalization (SP-08b / P5.S.geo_generalize.2). Each row
  truncates a "lat,lng" coordinate pair to an H3 cell at a configurable resolution,
  then cascades to coarser resolutions if the in-dataset count is below k_threshold.

  Cascade levels (lat_lng type):
    h3_resolution_9  -- H3 cell at resolution 9 (~174m average edge length, ~0.105 km2 area).
    h3_resolution_7  -- H3 cell at resolution 7 (~1.22km average edge length, ~5.16 km2 area).
    h3_resolution_5  -- H3 cell at resolution 5 (~8.54km average edge length, ~252 km2 area).
    suppress         -- replace with empty string ("") when no level satisfies the threshold.

  Output is the H3 cell INDEX STRING (not lat/lng coordinates; that would defeat
  generalization). Requires the optional `geo` extra: ``pip install decoy-engine[geo]``.

  H3 resolution scale (from https://h3geo.org/docs/core-library/restable/):
    resolution 9 ~150m edge, resolution 7 ~1km edge, resolution 5 ~9km edge.

Pattern: HIPAA Safe Harbor ZIP cascade (45 CFR 164.514(b)(2), HHS HIPAA Privacy Rule).
  See: https://www.hhs.gov/hipaa/for-professionals/privacy/special-topics/de-identification/

Pattern: H3 geospatial indexing (Uber, Apache-2.0, h3-py library).
  H3 hierarchical hexagonal grid; each cell at resolution R is fully contained in its
  parent at resolution R-1. Same (lat, lng, resolution) -> same stable cell index.
  See: https://h3geo.org/docs/
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._config_text import Problem, config_position, config_refusal
from decoy_engine._execution_error import ExecutionError
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import Checked, OptionSpec, OptionType, joined_names
from decoy_engine.internal.cell_text import parse_latlng
from decoy_engine.plan._errors import refusal_error
from decoy_engine.reference_tables import load_table
from decoy_engine.transforms.zip_codes import LARGE_AREA_PEOPLE, read_zip5

_LOG = logging.getLogger(__name__)

# Supported geo types.
GEO_TYPE_NAMES = (SafeText.const("zip"), SafeText.const("lat_lng"))
_SUPPORTED_TYPES = frozenset(map(str, GEO_TYPE_NAMES))

# The cascade level that ends every cascade.
_SUPPRESS_NAME = SafeText.const("suppress")
# The other levels, as text for a message. For lat_lng each has its H3 resolution.
ZIP_LEVEL_NAMES = (SafeText.const("zip5"), SafeText.const("zip3"), SafeText.const("state"))
_H3_RESOLUTIONS = (
    (SafeText.const("h3_resolution_9"), 9),
    (SafeText.const("h3_resolution_7"), 7),
    (SafeText.const("h3_resolution_5"), 5),
)
H3_LEVEL_NAMES = tuple(name for name, _ in _H3_RESOLUTIONS)
_H3_LEVEL_TO_RESOLUTION: dict[str, int] = {str(name): res for name, res in _H3_RESOLUTIONS}

# All valid cascade level names across all types.
_ZIP_LEVELS = frozenset(map(str, (*ZIP_LEVEL_NAMES, _SUPPRESS_NAME)))
_H3_LEVELS = frozenset(map(str, (*H3_LEVEL_NAMES, _SUPPRESS_NAME)))

# Default HIPAA Safe Harbor population threshold: a geographic unit of 20,000 persons or fewer
# must be generalised to a coarser level (45 CFR 164.514(b)(2)(i)(B)).
HIPAA_K_THRESHOLD: int = LARGE_AREA_PEOPLE
# A group of one row is every row, so the lowest count that hides anything is 2.
MIN_K_THRESHOLD = 2

# Cascade level label for suppressed rows (no cascade level satisfied the threshold).
_SUPPRESS_LABEL = "suppressed"
# The value written into the DataFrame when a row is suppressed.
_SUPPRESS_VALUE = ""

# Cache for the restricted ZIP3 set so repeated calls do not reload from disk.
_RESTRICTED_ZIP3: frozenset[str] | None = None


def _load_restricted_zip3() -> frozenset[str]:
    """Every 3-digit prefix that must not be written, from the shipped census table.

    The complement of the prefixes known to be large, so a prefix the table does not hold is
    restricted too. Cached after the first call. Concurrent first calls build the same set.
    """
    global _RESTRICTED_ZIP3
    if _RESTRICTED_ZIP3 is not None:
        return _RESTRICTED_ZIP3
    tbl = load_table("us_zip3_population")
    rows = zip(tbl.column("zip3"), tbl.column("population"), tbl.column("small_2000"), strict=True)
    shown = {z3 for z3, population, small in rows if population > LARGE_AREA_PEOPLE and not small}
    _RESTRICTED_ZIP3 = frozenset(f"{n:03d}" for n in range(1000)) - shown
    return _RESTRICTED_ZIP3


@dataclass(frozen=True)
class GeoGeneralizeConfig:
    """Configuration for a geo_generalize cascade operation.

    Attributes:
        type: Generalization type. ``"zip"`` (HIPAA Safe Harbor cascade, SP-08)
            or ``"lat_lng"`` (H3 geospatial generalization, SP-08b).
        cascade: Ordered cascade levels. Must end with ``"suppress"``.
            Supported levels for ``type="zip"``:
                ``zip5``          -- retain full 5-digit ZIP.
                ``zip3``          -- generalise to 3-digit prefix (skipped if restricted).
                ``state``         -- generalise to 2-letter state abbreviation.
                ``suppress``      -- emit empty string; terminates the cascade.
            Supported levels for ``type="lat_lng"``:
                ``h3_resolution_9``  -- H3 cell at resolution 9 (~150m).
                ``h3_resolution_7``  -- H3 cell at resolution 7 (~1km).
                ``h3_resolution_5``  -- H3 cell at resolution 5 (~9km).
                ``suppress``         -- emit empty string; terminates the cascade.
        k_threshold: Minimum record count required to retain a generalization level.
            Default: 20000 (HIPAA Safe Harbor per 45 CFR 164.514(b)(2)).
            For lat_lng H3 use, a lower threshold (e.g. 5) is typical since H3
            resolution-9 cells cover only ~0.1 km2.
    """

    type: str
    cascade: tuple[str, ...]
    k_threshold: int = HIPAA_K_THRESHOLD

    def __init__(
        self,
        type: str,
        cascade: list[str] | tuple[str, ...],
        k_threshold: int = HIPAA_K_THRESHOLD,
    ) -> None:
        # frozen=True requires object.__setattr__ for __init__ overrides.
        object.__setattr__(self, "type", type)
        object.__setattr__(self, "cascade", tuple(cascade))
        object.__setattr__(self, "k_threshold", k_threshold)

    @classmethod
    def from_dict(cls, cfg: dict[str, Any]) -> GeoGeneralizeConfig:
        """Parse a config dict; raise PlanCompileError on invalid input.

        Called at execution time, pre-mutation, before any row is processed.
        Validation is fail-closed: an invalid config raises before touching data.

        Args:
            cfg: Config dict with keys ``type``, ``cascade``, and optionally
                ``k_threshold``.

        Raises:
            PlanCompileError: Invalid ``type``, empty ``cascade``, missing ``suppress``
                as cascade terminator, or invalid cascade level for the given type.
        """
        validate_geo_generalize_config(cfg)
        return cls(
            type=cfg["type"],
            cascade=list(cfg["cascade"]),
            k_threshold=cfg.get("k_threshold", HIPAA_K_THRESHOLD),
        )


@dataclass(frozen=True)
class CascadeEvidence:
    """Frozen per-run evidence of cascade decisions (one entry per input row).

    Attributes:
        decisions: Tuple of cascade-level labels, one per input row.
            Labels are string level names: ``"zip5"``, ``"zip3"``, ``"state"``,
            or ``"suppressed"``. Immutable after construction.
        unreadable: Number of non-blank cells of a ZIP column that are not a ZIP code. Each one
            has the decision ``"suppressed"``.
        blank: Number of blank or null cells of a ZIP column, also ``"suppressed"``.

    Frozen: evidence does not change after the masking pass.
    """

    decisions: tuple[str, ...]
    unreadable: int = 0
    blank: int = 0


def rows_below_first_step(evidence: CascadeEvidence, cascade: tuple[str, ...]) -> dict[str, int]:
    """Rows per decision, for the rows that did not stay at the first step of ``cascade``.

    A ZIP cell that is no ZIP code, or that is blank, took no step, so it does not count.
    """
    first = _SUPPRESS_LABEL if cascade[0] == "suppress" else cascade[0]
    counts = Counter(evidence.decisions)
    counts[_SUPPRESS_LABEL] -= evidence.unreadable + evidence.blank
    del counts[first]
    return {decision: rows for decision, rows in counts.items() if rows}


def cascade_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a `cascade` that the `type` cannot run, or None.

    A cascade is a list of the levels of its type. `suppress` is in it once and is the last level:
    every value stops there, so a level after it would never be used.
    """
    cascade = cfg.get("cascade")
    if not isinstance(cascade, (list, tuple)) or not cascade:
        return reasons.plan.GEO_GENERALIZE_INVALID_CASCADE
    if "suppress" not in cascade:
        return reasons.plan.GEO_GENERALIZE_MISSING_SUPPRESS
    levels = _ZIP_LEVELS if cfg.get("type") == "zip" else _H3_LEVELS
    if any(not isinstance(level, str) or level not in levels for level in cascade):
        return reasons.plan.GEO_GENERALIZE_INVALID_CASCADE_LEVEL
    if cascade.index("suppress") != len(cascade) - 1:
        return reasons.plan.GEO_GENERALIZE_INVALID_CASCADE
    return None


# The options of the strategy: plan compile and `validate_geo_generalize_config` judge the same three.
GEO_GENERALIZE_OPTIONS = (
    OptionSpec(
        SafeText.const("type"),
        (OptionType.TEXT,),
        required=True,
        choices=GEO_TYPE_NAMES,
        checked=Checked.ROW,
        reason=reasons.plan.GEO_GENERALIZE_UNSUPPORTED_TYPE,
    ),
    OptionSpec(
        SafeText.const("cascade"),
        (OptionType.LIST,),
        required=True,
        valid=SafeText.literal_template(
            "a list of levels that ends with suppress. The levels of type zip are {zip}, and those "
            "of type lat_lng are {h3}",
            texts={"zip": joined_names(ZIP_LEVEL_NAMES), "h3": joined_names(H3_LEVEL_NAMES)},
        ),
        rule=cascade_problem,
        checked=Checked.ROW,
        reason=reasons.plan.GEO_GENERALIZE_INVALID_CASCADE,
    ),
    OptionSpec(
        SafeText.const("k_threshold"),
        (OptionType.WHOLE_NUMBER,),
        default=HIPAA_K_THRESHOLD,
        minimum=MIN_K_THRESHOLD,
        valid=SafeText.const("a whole number of 2 or more"),
        checked=Checked.ROW,
        weakens=True,
    ),
)


def validate_geo_generalize_config(cfg: Mapping[str, Any]) -> None:
    """Refuse a config with a value that `GEO_GENERALIZE_OPTIONS` does not accept.

    Called at execution time, pre-mutation, before any row is processed. Plan compile refuses the
    same values first.

    Raises:
        PlanCompileError: Any validation failure. It never shows the value.
    """
    for spec in GEO_GENERALIZE_OPTIONS:
        found = spec.problem(cfg)
        if found is not None:
            at = config_position("provider_config", str(spec.name))
            raise refusal_error(
                reasons.plan.STRATEGY_OPTION_VALUE_REASONS[found.reason],
                config_refusal(at, Problem.NOT_ALLOWED),
            )


# ── ZIP5 -> ZIP3 -> state helper ──────────────────────────────────────────────


def _build_state_map() -> dict[str, str]:
    """Build a zip5 -> state-abbreviation map from a ZIP reference table column.

    Looks up via the shipped us_zip5_city_state table. A ZIP5 that is not in the table
    (unknown/synthetic ZIP) maps to an empty string. A table that cannot load refuses the run:
    an empty map would blank every state and over-suppress the output.
    """
    try:
        tbl = load_table("us_zip5_city_state")
    except (OSError, ValueError):
        tbl = None
    # Raised after the handler closes so the error carries no cause or context (a path or OS text).
    if tbl is None:
        raise ExecutionError(
            code=reasons.runtime.REFERENCE_TABLE_UNAVAILABLE,
            message="reference table 'us_zip5_city_state' could not be loaded.",
        )

    return dict(zip(map(str, tbl.column("zip")), map(str, tbl.column("state")), strict=True))


# ── Core cascade function ─────────────────────────────────────────────────────


def cascade_zip_column(
    df: pd.DataFrame,
    column: str,
    config: GeoGeneralizeConfig,
) -> tuple[pd.DataFrame, CascadeEvidence]:
    """Generalise a ZIP column per the HIPAA Safe Harbor k-threshold cascade.

    For each row, attempts cascade levels in order until one satisfies the
    k-threshold (count of records sharing that generalization >= k_threshold)
    or ``suppress`` is reached.

    In-dataset counts are computed once, before the first row.

    The ZIP3 level is skipped for restricted prefixes (45 CFR 164.514(b)(2)(i)(B),
    see ``_load_restricted_zip3``) even when the in-dataset count would satisfy
    the threshold.

    A cell that is no ZIP code (see ``read_zip5``) is suppressed and never counts
    toward a level. A blank or null cell comes out empty.

    Args:
        df: Source DataFrame. Must contain ``column``.
        column: Column name holding the ZIP values.
        config: Validated :class:`GeoGeneralizeConfig`.

    Returns:
        ``(result_df, evidence)`` -- a copy of ``df`` with ``column``
        replaced by generalized values, and a :class:`CascadeEvidence`
        instance with one decision label per row.

    Note:
        Does NOT mutate ``df``. Returns a copy with only ``column`` modified.
    """
    cells = df[column]
    present = [None if null else v for v, null in zip(cells, cells.isna(), strict=True)]
    result_values, evidence = cascade_zip_cells(present, config)
    result_df = df.copy()
    # An empty list would become a float column, so a table without rows names its type.
    result_df[column] = result_values or pd.Series(
        [], index=df.index, dtype=pd.ArrowDtype(pa.string())
    )
    return result_df, evidence


def cascade_zip_cells(
    cells: Iterable[Any], config: GeoGeneralizeConfig
) -> tuple[list[str], CascadeEvidence]:
    """`cascade_zip_column` on plain values, where None is a null: the output cells and evidence.

    The counts are those of `cells`, so a caller with a part of a column passes only a config for
    which `zip_codes.reads_own_cell_only` holds."""
    restricted = _load_restricted_zip3()

    parsed = ["" if v is None else read_zip5(v) for v in cells]
    unreadable, blank = parsed.count(None), parsed.count("")
    zip5_values = [z5 or "" for z5 in parsed]

    # In-dataset counts, once, before any generalization. Only ZIP codes count.
    zip5_counts = Counter(z5 for z5 in zip5_values if z5)
    zip3_counts = Counter(z5[:3] for z5 in zip5_values if z5)

    # State-level map (zip5 -> state abbreviation).
    # Loaded only when the cascade asks for state, so a run without it never needs the table.
    state_map = _build_state_map() if "state" in config.cascade else {}
    state_values = [state_map.get(z5, "") for z5 in zip5_values]
    state_counts = Counter(s for s in state_values if s)

    k = config.k_threshold
    result_values: list[str] = []
    decisions: list[str] = []

    for z5, state in zip(zip5_values, state_values, strict=True):
        if not z5:
            result_values.append(_SUPPRESS_VALUE)
            decisions.append(_SUPPRESS_LABEL)
            continue
        level_out, decision = _cascade_one_row(
            z5=z5,
            z3=z5[:3],
            state=state,
            cascade=config.cascade,
            k=k,
            zip5_counts=zip5_counts,
            zip3_counts=zip3_counts,
            state_counts=state_counts,
            restricted=restricted,
        )
        result_values.append(level_out)
        decisions.append(decision)

    return result_values, CascadeEvidence(tuple(decisions), unreadable, blank)


def _cascade_one_row(
    z5: str,
    z3: str,
    state: str,
    cascade: tuple[str, ...],
    k: int,
    zip5_counts: dict[str, int],
    zip3_counts: dict[str, int],
    state_counts: dict[str, int],
    restricted: frozenset[str],
) -> tuple[str, str]:
    """Cascade one row through the configured levels; return (output_value, label)."""
    for level in cascade:
        if level == "zip5":
            count = zip5_counts.get(z5, 0)
            if count >= k:
                return z5, "zip5"

        elif level == "zip3":
            # Skip this level for restricted prefixes regardless of count.
            if z3 in restricted:
                # Log the fact, not the prefix: a restricted zip3 is a quasi-identifier
                # taken straight from the customer's rows.
                _LOG.debug(
                    "geo_generalize: a zip3 prefix is restricted "
                    "(45 CFR 164.514(b)(2)(i)(B)); skipping zip3 level."
                )
                continue
            # A prefix that is not restricted has more than LARGE_AREA_PEOPLE people, so only a
            # k_threshold above it reads the count (`zip_codes.reads_own_cell_only` relies on it).
            effective_count = max(LARGE_AREA_PEOPLE, zip3_counts.get(z3, 0))
            if effective_count >= k:
                return z3, "zip3"

        elif level == "state":
            if state:
                count = state_counts.get(state, 0)
                if count >= k:
                    return state, "state"

        elif level == "suppress":
            return _SUPPRESS_VALUE, _SUPPRESS_LABEL

    # Fallback: suppress if cascade list has no 'suppress' (should not happen
    # after validate_geo_generalize_config, but be fail-safe).
    return _SUPPRESS_VALUE, _SUPPRESS_LABEL


# ── H3 lat/lng generalization (SP-08b) ────────────────────────────────────────


def _require_h3() -> Any:
    """Import h3 or raise a clear ImportError naming the geo extra.

    Fail-closed guard: called at function entry by any code that needs h3.
    The error message names the optional extra so the operator knows how to
    fix it without reading source code.

    Raises:
        ImportError: h3 is not installed; names the [geo] extra.
    """
    try:
        import h3 as _h3

        return _h3
    except (ImportError, TypeError):
        raise ImportError(
            "geo_generalize with type='lat_lng' requires the h3 library. "
            "Install it with: pip install 'decoy-engine[geo]'  "
            "or: uv add 'decoy-engine[geo]'"
        )


def cascade_latlng_column(
    df: pd.DataFrame,
    column: str,
    config: GeoGeneralizeConfig,
) -> tuple[pd.DataFrame, CascadeEvidence]:
    """Generalise a lat/lng column to H3 cell indexes via k-threshold cascade.

    Each row is parsed as ``"lat,lng"`` and encoded as an H3 cell at the highest
    configured resolution. If the in-dataset count of records sharing that cell
    is below ``k_threshold``, the cell is generalised to the next coarser resolution
    in the cascade until a resolution satisfies the threshold or ``suppress`` is
    reached.

    Output is the H3 cell index string (e.g. ``"8928308280fffff"``). This is
    deliberately NOT a lat/lng coordinate pair -- the cell index is the
    generalised value; converting back to lat/lng would restore partial precision
    and defeat the generalization.

    H3 resolution scale (from https://h3geo.org/docs/core-library/restable/):
      resolution 9 ~150m average edge, ~0.105 km2 area.
      resolution 7 ~1.22km average edge, ~5.16 km2 area.
      resolution 5 ~8.54km average edge, ~252 km2 area.

    Requires: h3 (``pip install decoy-engine[geo]``).

    Args:
        df: Source DataFrame. Must contain ``column`` with "lat,lng" string values.
        column: Column name holding the "lat,lng" coordinates.
        config: Validated :class:`GeoGeneralizeConfig` with ``type="lat_lng"``.

    Returns:
        ``(result_df, evidence)`` -- a copy of ``df`` with ``column``
        replaced by H3 cell index strings (or ``""`` for suppressed rows),
        and a :class:`CascadeEvidence` instance with one decision label per row.

    Raises:
        ImportError: h3 is not installed; names the [geo] extra (fail-closed).
    """
    h3 = _require_h3()

    raw_col = df[column].astype(str)
    # Parse (lat, lng) pairs once; None for unparseable values.
    parsed_coords: list[tuple[float, float] | None] = [parse_latlng(v) for v in raw_col]

    # For each cascade H3 resolution, compute the cell index per row and
    # count how many rows share that cell (in-dataset aggregator).
    resolutions: list[int] = []
    for level in config.cascade:
        if level in _H3_LEVEL_TO_RESOLUTION:
            resolutions.append(_H3_LEVEL_TO_RESOLUTION[level])

    # cell_at_res[resolution][row_index] = H3 cell string (or "" for parse failure)
    cell_at_res: dict[int, list[str]] = {}
    for res in resolutions:
        cells: list[str] = []
        for coords in parsed_coords:
            if coords is None:
                cells.append("")
            else:
                cells.append(h3.latlng_to_cell(coords[0], coords[1], res))
        cell_at_res[res] = cells

    # Count in-dataset occurrences of each cell at each resolution.
    cell_counts: dict[int, dict[str, int]] = {}
    for res in resolutions:
        counts: dict[str, int] = {}
        for cell in cell_at_res[res]:
            if cell:
                counts[cell] = counts.get(cell, 0) + 1
        cell_counts[res] = counts

    k = config.k_threshold
    result_values: list[str] = []
    decisions: list[str] = []

    for row_idx, coords in enumerate(parsed_coords):
        if coords is None:
            # Unparseable coordinate: suppress immediately (cannot generalize).
            result_values.append(_SUPPRESS_VALUE)
            decisions.append(_SUPPRESS_LABEL)
            continue

        out_val, decision = _cascade_one_latlng_row(
            row_idx=row_idx,
            cascade=config.cascade,
            k=k,
            cell_at_res=cell_at_res,
            cell_counts=cell_counts,
        )
        result_values.append(out_val)
        decisions.append(decision)

    result_df = df.copy()
    result_df[column] = result_values
    return result_df, CascadeEvidence(decisions=tuple(decisions))


def _cascade_one_latlng_row(
    row_idx: int,
    cascade: tuple[str, ...],
    k: int,
    cell_at_res: dict[int, list[str]],
    cell_counts: dict[int, dict[str, int]],
) -> tuple[str, str]:
    """Cascade one lat/lng row through H3 resolutions; return (output_cell, label)."""
    for level in cascade:
        if level == "suppress":
            return _SUPPRESS_VALUE, _SUPPRESS_LABEL
        res = _H3_LEVEL_TO_RESOLUTION.get(level)
        if res is None:
            continue  # unknown level; skip (validation should have caught it)
        cell = cell_at_res[res][row_idx]
        if not cell:
            continue  # parse failure at this resolution; skip
        count = cell_counts[res].get(cell, 0)
        if count >= k:
            return cell, level
    return _SUPPRESS_VALUE, _SUPPRESS_LABEL


# Public, immutable views of the valid config values for callers outside `transforms/`.
SUPPORTED_TYPES: tuple[str, ...] = tuple(sorted(_SUPPORTED_TYPES))
CASCADE_LEVELS: tuple[str, ...] = tuple(sorted(_ZIP_LEVELS | _H3_LEVELS))
