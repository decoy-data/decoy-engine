"""Frozen dataclasses describing a source-data profile.

All types here are immutable input/output for the planner: snapshots taken
once, compared by value, serialized to JSON for evidence and manifests.
Mutation is not supported; construct a new instance to "modify" a profile.

The split between data-shape fields (included in profile_hash) and sidecar
metadata (excluded) keeps repeat compiles byte-identical (S1 spec review,
2026-05-26). See the profile_hash docstring for the rationale and the
canonical-bytes definition.

PIIClass enumerates the built-in detector ids.
Custom-detector matches (CustomDetectorSpec ids in
decoy_engine.profiling.types) are not represented in this enum; columns
matched only by a custom detector carry pii_class=None at the Profile
layer. A V2+ extension can add a sibling custom_pii_class field if needed.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import NamedTuple

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.profiling._basis import key_claim_allowed


class PIIClass(str, Enum):
    """Built-in detector ids.

    Mirrors the detector_id values produced by every entry in
    decoy_engine.detection.detectors.REGISTERED_DETECTORS. The enum and the
    registry are kept in sync by tests/unit/profile/test_pii_detector_sync.py
    which fails if a new Pre-scan built-in lands without a matching enum
    member (resolution of slice-3 B1: first_name, last_name, address were
    added to REGISTERED_DETECTORS in the V1 detection sprint but never
    propagated to this enum, causing those columns to drop their tags
    silently during run_pii_detection=True walks).

    Custom detectors (CustomDetectorSpec ids conventionally prefixed
    "custom__") stay outside this enum by design.
    """

    # Core PII
    EMAIL = "email"
    SSN = "ssn"
    US_PHONE = "us_phone"
    US_ZIP = "us_zip"
    FIRST_NAME = "first_name"
    LAST_NAME = "last_name"
    PERSON_NAME = "person_name"
    ADDRESS = "address"
    ISO_DATE = "iso_date"
    US_DATE = "us_date"
    EU_DATE = "eu_date"
    # PCI / GDPR
    PAN = "pan"
    CVV = "cvv"
    IBAN = "iban"
    IPV4 = "ipv4"
    # HIPAA Safe Harbor + clinical
    ICD10 = "icd10"
    NPI = "npi"
    MRN = "mrn"
    URL = "url"
    FAX_NUMBER = "fax_number"
    HEALTH_PLAN_ID = "health_plan_id"
    LICENSE_NUM = "license_num"
    VEHICLE_ID = "vehicle_id"
    DEVICE_ID = "device_id"
    BIOMETRIC_ID = "biometric_id"


@dataclass(frozen=True)
class ColumnProfile:
    """Column-level statistics from a source-data walk.

    is_candidate_key_sampled enforces the H6 invariant: it is only True
    when the column passed a definitive (non-sampled) full-scan
    uniqueness check. Sample-only uniqueness reads are not load-bearing
    and the planner must not treat them as candidate keys. The
    __post_init__ rejects the contradictory combination.
    """

    name: str
    dtype: str
    row_count: int
    null_count: int
    distinct_count: int | None
    sampled: bool
    is_candidate_key_sampled: bool
    declared_pk: bool
    is_fk: bool
    fk_target: tuple[str, str] | None
    pii_class: PIIClass | None
    # HC-7: string-length stats, populated only for string/object-dtype
    # columns (None otherwise). Additive and defaulted None so every
    # existing construction is unaffected. Deliberately excluded from
    # profile_hash's data-shape bytes (see profile/_serialize.py) so
    # adding this field does not perturb the pinned hash for profiles
    # taken before it existed -- these are advisory stats (HC-7's
    # warn-only free-text gate), not identity-relevant data shape.
    avg_length: float | None = None
    max_length: int | None = None
    # What the data is, from the source format and Arrow type (`classify_column`). Unlike
    # `avg_length` it is in `profile_hash`: it changes masking and is not a function of `dtype`
    # (an Arrow date and a string both read as `object`). A profile saved before this field
    # loads as `unknown`, which fails closed.
    shape: ColumnShape = ColumnShape.UNKNOWN

    def __post_init__(self) -> None:
        if not key_claim_allowed(not self.sampled, self.is_candidate_key_sampled):
            raise ValueError(
                f"ColumnProfile {self.name!r}: is_candidate_key_sampled must be "
                "False when sampled=True. A definitive candidate-key flag "
                "requires a full-scan profile (sample_rows=None). See H6 in "
                "the engine-v2 S1 spec review."
            )
        # is_fk <-> fk_target consistency (slice 1).
        if self.is_fk != (self.fk_target is not None):
            raise ValueError(
                f"ColumnProfile {self.name!r}: is_fk={self.is_fk} but "
                f"fk_target={self.fk_target!r}; these must agree "
                "(both set or both unset)."
            )
        # Cardinality sanity (slice 1). A profile_source
        # implementation that violates either of these has a bug; failing
        # loud at construction time keeps that bug out of downstream consumers.
        if self.null_count > self.row_count:
            raise ValueError(
                f"ColumnProfile {self.name!r}: null_count={self.null_count} "
                f"exceeds row_count={self.row_count}."
            )
        if self.distinct_count is not None and self.distinct_count > self.row_count:
            raise ValueError(
                f"ColumnProfile {self.name!r}: distinct_count={self.distinct_count} "
                f"exceeds row_count={self.row_count}."
            )
        # HC-7 length-stat sanity: same fail-loud-at-construction posture as
        # the checks above. A negative length or a mean exceeding the max is
        # a walker bug, not a legitimate reading.
        if self.avg_length is not None and self.avg_length < 0:
            raise ValueError(
                f"ColumnProfile {self.name!r}: avg_length={self.avg_length} is negative."
            )
        if self.max_length is not None and self.max_length < 0:
            raise ValueError(
                f"ColumnProfile {self.name!r}: max_length={self.max_length} is negative."
            )
        if (
            self.avg_length is not None
            and self.max_length is not None
            and self.avg_length > self.max_length
        ):
            raise ValueError(
                f"ColumnProfile {self.name!r}: avg_length={self.avg_length} exceeds "
                f"max_length={self.max_length}."
            )


class KeyFields(NamedTuple):
    """The candidate-key, primary-key and foreign-key fields of one `ColumnProfile`."""

    is_candidate_key_sampled: bool
    declared_pk: bool
    is_fk: bool
    fk_target: tuple[str, str] | None


def column_key_fields(
    name: str,
    *,
    row_count: int,
    distinct_count: int | None,
    sampled: bool,
    declared_pk_cols: frozenset[str],
    fk_specs: dict[str, tuple[str, str]],
) -> KeyFields:
    """The key fields for column `name`; the one rule both profile walks use.

    `is_candidate_key_sampled` is True only when the profile is a full scan (`sampled` False),
    `distinct_count` is known and equals `row_count`, and there is at least one row (H6: an
    empty table is vacuously "distinct", which is not a useful signal for the planner).
    `ColumnProfile.__post_init__` also rejects `sampled` with a candidate key, so this and-chain
    is the only path that can return True.
    """
    return KeyFields(
        is_candidate_key_sampled=(
            not sampled
            and row_count > 0
            and distinct_count is not None
            and distinct_count == row_count
        ),
        declared_pk=name in declared_pk_cols,
        is_fk=name in fk_specs,
        fk_target=fk_specs.get(name),
    )


@dataclass(frozen=True)
class Relationship:
    """A foreign-key relationship between a parent column tuple and a child column tuple.

    Composite keys are represented by length>1 column tuples. Single-column
    relationships are length-1 tuples. parent_columns and child_columns must
    have the same length and both must be non-empty; the dataclass enforces
    this at construction (slice 1) so a malformed
    Relationship cannot survive a serialization round-trip even when no
    planner is in the loop. The plan-compile composite_columns_length_match
    check (#5) is the equivalent guard at the Plan layer. See the
    engine-v2 S1 spec.
    """

    parent_table: str
    parent_columns: tuple[str, ...]
    child_table: str
    child_columns: tuple[str, ...]
    namespace: str | None

    def __post_init__(self) -> None:
        if len(self.parent_columns) == 0 or len(self.child_columns) == 0:
            raise ValueError(
                f"Relationship {self.parent_table}->{self.child_table}: "
                "parent_columns and child_columns must both be non-empty."
            )
        if len(self.parent_columns) != len(self.child_columns):
            raise ValueError(
                f"Relationship {self.parent_table}.{self.parent_columns} -> "
                f"{self.child_table}.{self.child_columns}: parent_columns "
                f"length {len(self.parent_columns)} != child_columns length "
                f"{len(self.child_columns)}."
            )


@dataclass(frozen=True)
class TableProfile:
    """A table-level profile: a name, a row count, and an ordered column tuple.

    Column names are unique within the table (slice 1);
    duplicate names cause silent column loss in any dict-keyed consumer.
    The check fails loud at construction time.
    """

    name: str
    row_count: int
    columns: tuple[ColumnProfile, ...]
    # SC7a: whether row_count is an exact count (Parquet footer,
    # fixed_width framing pass) or a byte-size estimate (CSV, which has no
    # footer). Additive, defaulted True so existing constructions -- and any
    # source read in full -- are unaffected; route admission (SC7b) keys off
    # this to avoid trusting an estimated count at a hard reject threshold.
    row_count_exact: bool = True

    def __post_init__(self) -> None:
        names = [c.name for c in self.columns]
        if len(set(names)) != len(names):
            seen: set[str] = set()
            dupes: set[str] = set()
            for n in names:
                if n in seen:
                    dupes.add(n)
                seen.add(n)
            raise ValueError(
                f"TableProfile {self.name!r}: duplicate column names "
                f"{sorted(dupes)!r}; column names must be unique within a table."
            )


@dataclass(frozen=True)
class Profile:
    """Source-data profile: data-shape fields plus sidecar metadata.

    profile_hash is computed over the data-shape group only. Sidecar
    metadata (profiled_at, decoy_engine_version, profile_seed) is
    excluded so two profiles over identical source data produce equal
    hashes regardless of when or by which engine build they were taken.
    See the engine-v2 S1 spec and the profile_hash
    docstring for the canonical-bytes definition.

    Table names are unique within a Profile (slice 1).
    Cross-table FK validation (every Relationship.parent_table /
    .child_table references a real TableProfile and the named columns
    exist) is deferred to the planner: it is cross-cutting validation
    rather than a Profile-layer invariant, and the planner already owns
    the FK-DAG construction.
    """

    # Data-shape fields (hashed)
    schema_version: int
    tables: tuple[TableProfile, ...]
    relationships: tuple[Relationship, ...]

    # Sidecar metadata (NOT hashed)
    profiled_at: datetime
    decoy_engine_version: str
    profile_seed: int | None = field(default=None)

    def __post_init__(self) -> None:
        names = [t.name for t in self.tables]
        if len(set(names)) != len(names):
            seen: set[str] = set()
            dupes: set[str] = set()
            for n in names:
                if n in seen:
                    dupes.add(n)
                seen.add(n)
            raise ValueError(
                f"Profile: duplicate table names {sorted(dupes)!r}; "
                "table names must be unique within a Profile."
            )


@dataclass(frozen=True)
class LineSpread:
    """Lines of a fixed-width file that differ in length from its first line: how many, and the
    number of the first one."""

    rows: int
    first_line: int


# A read that reaches the end of a fixed-width file records its `LineSpread` here under the table
# name, so a whole read, a lazy read and a count pass of one file leave one entry and a run warns
# once. A read that stops early (a sample) records nothing. Outside a scope nothing is recorded.
_SPREADS: ContextVar[dict[str, LineSpread] | None] = ContextVar("fixed_width_spread", default=None)


@contextlib.contextmanager
def spread_scope() -> Iterator[dict[str, LineSpread]]:
    """The spreads that complete reads record inside the block, by table name."""
    seen: dict[str, LineSpread] = {}
    token = _SPREADS.set(seen)
    try:
        yield seen
    finally:
        _SPREADS.reset(token)


def note_spread(table: str | None, spread: LineSpread | None) -> None:
    """Record `spread` for `table`; a second read of the same file overwrites with equal numbers."""
    seen = _SPREADS.get()
    if seen is not None and table is not None and spread is not None:
        seen[table] = spread


def recorded_spreads() -> dict[str, LineSpread]:
    """A copy of what the current scope holds; nothing outside a scope."""
    return dict(_SPREADS.get() or {})
