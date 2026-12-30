"""Profiling-layer dataclasses (column profile output).

Split out of the former `profiling/types.py` by the Pre-scan taxonomy rename: these
are the profiling-concern types. the former column profile type is now `ColumnProfile`
(the public artifact profile_columns produces); the detection-concern types it
embeds (`DetectorMatch`, `DetectionSignal`) are imported from
`decoy_engine.detection.types` (one-directional: detection is the base layer).

Kept as pure dataclasses (no Pydantic) so the engine stays lean. The platform
layer wraps these in Pydantic models at the API edge for FastAPI responses.
Everything here must be JSON-serializable via dataclasses.asdict.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Final

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.detection.types import DetectionSignal, DetectorMatch
from decoy_engine.internal.pandas_compat import WidenedTypeName
from decoy_engine.profiling._basis import Basis

# The pandas type of a column of these shapes is `object` when a cell is empty or the values are
# decimals, which reads as "mixed". The source says what they hold.
_HELD_AS_OBJECTS: Final = {
    ColumnShape.TEXT: "string",
    ColumnShape.BOOLEAN: "boolean",
    ColumnShape.DECIMAL: "decimal",
    ColumnShape.DECIMAL_WIDE: "decimal",
}

# What a null cell reads as in `TopValue.value`, so a literal cell can read the same.
NULL_CELL_TEXT: Final = "(null)"


@dataclass
class TopValue:
    value: str
    count: int
    pct: float


@dataclass
class Distribution:
    """Per-column value distribution for the Profile/Drill UI.

    Five shapes the renderer supports - driven by `kind`:
      - "numeric"      : 10 quantile bins, data = bucket counts
      - "date"         : decade bins, data = bucket counts, labels = decade ranges
      - "categorical"  : top 10 + "other", data = pct of column, labels = values
      - "pattern"      : 3 buckets (matches / no-match / null) for detector-fired columns
      - "freetext"     : 4 length buckets (<20, 20-50, 50-100, >100)

    `data` and `labels` are parallel arrays. min/max/mean only meaningful for
    numeric or date kinds; left as None otherwise.
    """

    kind: str  # "numeric" | "date" | "categorical" | "pattern" | "freetext"
    data: list[float] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    min: str | None = None  # stringified for JSON parity (numeric or ISO date)
    max: str | None = None
    mean: float | None = None  # numeric only


@dataclass
class SentinelFlag:
    """A value (or pattern) that parsed structurally but is suspicious."""

    kind: str  # "date_sentinel", "date_out_of_range", "numeric_sentinel", "string_sentinel"
    value: str
    count: int
    note: str  # human-readable explanation for FORECAST + UI


@dataclass
class FieldStats:
    """Everything the column profiler computed about one column."""

    name: str
    inferred_type: str  # "integer", "float", "string", "date", "boolean", "mixed"
    dtype_raw: str  # the underlying pandas dtype, for debugging
    row_count: int
    null_count: int
    null_rate: float
    distinct_count: int
    unique_rate: float
    is_likely_unique: bool

    # Numeric
    min_value: str | None = None
    max_value: str | None = None
    mean_value: str | None = None

    # String
    min_length: int | None = None
    max_length: int | None = None
    avg_length: float | None = None

    # Date (sniffed or native)
    date_min: str | None = None
    date_max: str | None = None
    date_format: str | None = None  # "iso_date", "us_date", "eu_date", "datetime", or None
    invalid_count: int | None = None
    sample_invalid: list[str] = field(default_factory=list)

    # Item 65 - surface-format hints consumed by the masking-strategy
    # post-pass so masked output preserves the source's shape.
    #   casing_pattern : 'upper' | 'lower' | 'title' | 'mixed' | 'digits_only' | None
    #   format_pattern : the dominant variant detected by a detector
    #                    (e.g. r'\\d{3}-\\d{2}-\\d{4}' for dashed SSN,
    #                    '%Y-%m-%d' strptime for ISO dates). None when
    #                    no detector with a variant fired.
    casing_pattern: str | None = None
    format_pattern: str | None = None
    # True when the match that supplied `format_pattern` is a date match whose every hit parses
    # under that format (`DetectorMatch.format_pattern_complete`). False for any other column and
    # for a profile written before the field existed.
    format_pattern_complete: bool = False

    # Plan B-2 - column-shape signals FORECAST's per-detector choosers
    # consume to pick mask params instead of using hardcoded defaults.
    # All four are Optional / sensibly-defaulted so persisted profiles
    # from before Plan B-2 deserialize cleanly via dict-spreading at the
    # platform edge.
    #
    #   alphabet            : 'digits' | 'alpha' | 'alphanum' | 'mixed' | None
    #                          Drives hash.truncate length + FPE radix.
    #                          None for non-string / empty columns.
    #   value_set_size_class: 'unique' | 'high' | 'medium' | 'low' |
    #                          'binary' | 'constant' | None.
    #                          Coarse cardinality bucket the chooser can
    #                          branch on without re-deriving from
    #                          unique_rate.
    #   numeric_range_class : 'small_int' | 'big_int' | 'decimal_money' |
    #                          'decimal_other' | None. Drives FPE vs
    #                          hash for numeric IDs; None for non-numeric.
    #   mode_value          : most common non-null value as a string.
    #                          Detects "default value pollution" alongside
    #                          mode_freq.
    #   mode_freq           : frequency of mode_value in 0.0..1.0.
    alphabet: str | None = None
    value_set_size_class: str | None = None
    numeric_range_class: str | None = None
    mode_value: str | None = None
    mode_freq: float = 0.0

    # Top values for distribution awareness
    top_values: list[TopValue] = field(default_factory=list)

    # Detector hits - what FORECAST will key on
    detector_matches: list[DetectorMatch] = field(default_factory=list)

    # Outliers / sentinels
    sentinels: list[SentinelFlag] = field(default_factory=list)

    # Heuristic 0.0 - 1.0 likelihood this column contains PII
    pii_score: float = 0.0

    # Value distribution for the Profile/Drill UI. Optional so old persisted
    # profiles (pre-PR3) deserialize cleanly via dict-spreading at the
    # platform edge.
    distribution: Distribution | None = None

    # Per-column detection-reasoning trail. Empty when no detector fires.
    # ML rows (column classifier, cell-level NER) append in Roadmap Item 8.
    detection_trail: list[DetectionSignal] = field(default_factory=list)

    # Gap-closure item 1: the winning detector's semantic domain, for
    # convenience grouping/filtering at the platform/web edge. None when no
    # detector fired. Derived from detector_matches[0]; never persisted as a
    # source of truth.
    domain: str | None = None

    # What the source says the column holds, so the starter writes a date format only for text.
    # An input to the starter in this process: `ColumnProfile.to_dict` drops it, so no stored
    # document carries it and a rebuilt field reads `unknown`.
    shape: ColumnShape = ColumnShape.UNKNOWN

    # The Arrow type the source column had before it was widened to read (`date32[day]` for a date
    # past year 9999), else None. Value-free: a type name. `to_dict` omits it when None.
    source_arrow_type: WidenedTypeName | None = None

    @property
    def shown_type(self) -> str:
        """The word a saved scan shows. `inferred_type`, which decides how a column is profiled
        and fitted, is not changed by it."""
        if self.inferred_type != "mixed":
            return self.inferred_type
        return _HELD_AS_OBJECTS.get(self.shape, self.inferred_type)


@dataclass
class ColumnProfile:
    """The artifact profile_columns produces. Input to FORECAST. JSON-serializable.

    Formerly the column profile dataclass; renamed by the Pre-scan taxonomy rename (the value is
    a per-source column profile). Wire/config identifiers are unchanged.
    """

    source_label: str  # "users.csv" / "public.orders" / etc.
    row_count: int  # rows actually scanned
    sample_strategy: str  # "full", "head", "random", "stratified"
    sample_row_cap: int | None = None
    fields: list[FieldStats] = field(default_factory=list)

    # Dataset-level
    reid_risk_columns: list[str] = field(default_factory=list)
    reid_risk_score: float = 0.0
    quasi_identifier_groups: list[list[str]] = field(default_factory=list)
    # ^^ data-driven (Plan B-1): the column combos that achieve
    # the minimum k-anonymity value k below. Multiple combos can
    # tie at the same k; all winning combos are listed. Empty
    # when the dataset has no low-cardinality categoricals
    # (re-id risk via quasi-id linkage isn't a concern).

    # k-anonymity (Plan B-1). Minimum group size across 2- and
    # 3-column combos of low-cardinality categorical candidates.
    # k=1 means at least one combo uniquely identifies a row
    # (re-id risk via linkage is high). k=None means no
    # candidates were eligible (either dataset is too small or
    # every column is either unique or constant).
    k_anonymity: int | None = None

    # Run metadata
    engine_version: str = "0.1.0"
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # What the field counts were taken over: `whole` only when the read reached the end of the
    # source. The default fails closed for a constructor or document that never said.
    basis: Basis = "sample"

    def to_dict(self) -> dict[str, Any]:
        """The raw JSON-ready dict, cell values included.

        For a document a person saves, commits or reads, use `profile_document`, which removes
        the values of value-sensitive columns unless `include_values=True`.
        """
        out = asdict(self)
        for field_doc in out["fields"]:
            field_doc.pop("shape", None)
            if field_doc["source_arrow_type"] is None:  # absent unless a column was widened
                field_doc.pop("source_arrow_type")
        return out
