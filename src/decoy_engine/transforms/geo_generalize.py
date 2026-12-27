"""geo_generalize strategy (SP-08 / P5.S.geo_generalize.1+2): geographic generalization.

Two generalization types:

ZIP (type="zip"):
  Implements k-threshold geographic generalization for ZIP-format columns per the
  HIPAA Safe Harbor de-identification standard (45 CFR 164.514(b)(2)). Each row
  is generalized to the most specific level whose in-dataset count satisfies the
  k-threshold; if no level satisfies the threshold, the value is suppressed.

  Input: a cell is a ZIP only as 5 digits, 9 digits, or 5 and 4 digits with a hyphen or a space
  between them (blanks around it are ignored), or as a number whose whole value has 5 or 9
  digits. Any other non-blank cell is suppressed and counted. A shorter number is not padded with
  zeros: 606 can be the prefix 606 or the ZIP 00606, and only the source can tell.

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
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from numbers import Real
from typing import Any

import pandas as pd

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.reference_tables import load_table

_LOG = logging.getLogger(__name__)

# Supported geo types.
_SUPPORTED_TYPES = frozenset({"zip", "lat_lng"})

# Valid cascade levels for the lat_lng type. The int value is the H3 resolution.
_H3_LEVEL_TO_RESOLUTION: dict[str, int] = {
    "h3_resolution_9": 9,
    "h3_resolution_7": 7,
    "h3_resolution_5": 5,
}

# All valid cascade level names across all types.
_ZIP_LEVELS = frozenset({"zip5", "zip3", "state", "suppress"})
_H3_LEVELS = frozenset(_H3_LEVEL_TO_RESOLUTION) | {"suppress"}

# Default HIPAA Safe Harbor population threshold: a geographic unit of 20,000 persons or fewer
# must be generalised to a coarser level (45 CFR 164.514(b)(2)(i)(B)).
HIPAA_K_THRESHOLD: int = 20_000

# The text forms of a ZIP code. ASCII digits only: `\d` also matches digits of other scripts.
_ZIP_TEXT = re.compile(r"([0-9]{5})(?:[- ]?[0-9]{4})?")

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
    shown = {z3 for z3, population, small in rows if population > HIPAA_K_THRESHOLD and not small}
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
            k_threshold=int(cfg.get("k_threshold", HIPAA_K_THRESHOLD)),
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

    Evidence is frozen: this dataclass uses ``frozen=True`` so Python raises
    ``FrozenInstanceError`` (a ``TypeError``) on any attempted mutation.
    Per engineering best-practices §2.1: evidence must not be mutated after
    the masking pass completes.
    """

    decisions: tuple[str, ...]
    unreadable: int = 0


def validate_geo_generalize_config(cfg: dict[str, Any]) -> None:
    """Validate a geo_generalize config dict; raise PlanCompileError on failure.

    Called at execution time, pre-mutation, before any row is processed.
    Validation is fail-closed: an invalid config raises before touching data.

    Checks:
      - ``type`` is one of the supported types (``"zip"`` or ``"lat_lng"``).
      - ``cascade`` is a non-empty list.
      - ``cascade`` ends with ``"suppress"`` (must have a terminator).
      - Each cascade level is valid for the given ``type``.

    Args:
        cfg: Raw config dict.

    Raises:
        PlanCompileError: Any validation failure.
    """
    geo_type = cfg.get("type")
    if geo_type not in _SUPPORTED_TYPES:
        raise PlanCompileError(
            code=reasons.plan.GEO_GENERALIZE_UNSUPPORTED_TYPE,
            path="provider_config.type",
            message=(
                f"geo_generalize: unsupported type {geo_type!r}. "
                f"Supported types: {sorted(_SUPPORTED_TYPES)}."
            ),
        )

    cascade = cfg.get("cascade")
    if not cascade:
        raise PlanCompileError(
            code=reasons.plan.GEO_GENERALIZE_INVALID_CASCADE,
            path="provider_config.cascade",
            message=(
                "geo_generalize: 'cascade' must be a non-empty list of levels. "
                "Example (zip): cascade: [zip5, zip3, state, suppress]. "
                "Example (lat_lng): cascade: [h3_resolution_9, h3_resolution_7, suppress]."
            ),
        )

    if "suppress" not in cascade:
        raise PlanCompileError(
            code=reasons.plan.GEO_GENERALIZE_MISSING_SUPPRESS,
            path="provider_config.cascade",
            message=(
                "geo_generalize: 'cascade' must include 'suppress' as a terminator. "
                "Without it there is no defined behavior when all levels are below threshold."
            ),
        )

    # Validate per-level names for the given type.
    valid_levels = _ZIP_LEVELS if geo_type == "zip" else _H3_LEVELS
    for level in cascade:
        if level not in valid_levels:
            raise PlanCompileError(
                code=reasons.plan.GEO_GENERALIZE_INVALID_CASCADE_LEVEL,
                path="provider_config.cascade",
                message=(
                    f"geo_generalize: cascade level {level!r} is not valid for "
                    f"type={geo_type!r}. Valid levels: {sorted(valid_levels)}."
                ),
            )


# ── ZIP5 -> ZIP3 -> state helper ──────────────────────────────────────────────


def _read_zip5(value: Any) -> str | None:
    """The 5-digit ZIP a cell holds, ``""`` for a blank cell, or None for a cell that is no ZIP.

    A number is read as the whole number it holds, because a null in the column makes 60601 a
    float. A bool, a fraction and an infinity are no ZIP. See the module docstring for the forms.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (Real, Decimal)):
        if value != value:  # NaN is how pandas writes a null
            return ""
        try:
            whole = int(value)
        except OverflowError:  # an infinity
            return None
        if whole != value or not 0 <= whole < 10**9:
            return None
        value = str(whole)
    if not isinstance(value, str):
        return "" if value is None or value is pd.NA or value is pd.NaT else None
    text = value.strip()
    if not text:
        return ""
    match = _ZIP_TEXT.fullmatch(text)
    return match[1] if match else None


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

    In-dataset counts are computed once before the cascade loop so the
    threshold check is applied consistently across all rows.

    The ZIP3 level is skipped for restricted prefixes (45 CFR 164.514(b)(2)(i)(B),
    see ``_load_restricted_zip3``) even when the in-dataset count would satisfy
    the threshold.

    A cell that is no ZIP code (see ``_read_zip5``) is suppressed and never counts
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
    restricted = _load_restricted_zip3()

    parsed = [_read_zip5(v) for v in df[column]]
    unreadable = sum(z5 is None for z5 in parsed)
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

    result_df = df.copy()
    result_df[column] = result_values

    evidence = CascadeEvidence(decisions=tuple(decisions), unreadable=unreadable)
    return result_df, evidence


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
            # A prefix that is not restricted has more than 20000 people. We use
            # that lower bound as the effective population count for the threshold check.
            # This means: if k_threshold <= 20000, any non-restricted prefix
            # passes; if k_threshold > 20000, fall back to the in-dataset count.
            effective_count = max(20000, zip3_counts.get(z3, 0))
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


def _parse_latlng(value: str) -> tuple[float, float] | None:
    """Parse a 'lat,lng' string into (lat, lng) floats; return None on failure."""
    try:
        parts = value.strip().split(",", 1)
        if len(parts) != 2:
            return None
        return float(parts[0].strip()), float(parts[1].strip())
    except (ValueError, AttributeError):
        return None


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
    parsed_coords: list[tuple[float, float] | None] = [_parse_latlng(v) for v in raw_col]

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
