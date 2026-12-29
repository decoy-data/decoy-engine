"""group_key column-level strategy (SP-10c / P5.P.group_key).

Derives a deterministic, consistent hex identifier for every row sharing the
same group_by column value. All rows whose group_by value equals ``V`` receive
the same output key; rows with different group_by values receive different keys
(under the seed and namespace used for derivation).

This closes the household-coherence gap (Mask M4): a ``group_key`` column on
a customer table (group_by = "household_id") gives every member of the same
household an identical stable synthetic key, enabling join-safe cross-table
linking without leaking the real household identifier.

Pattern: reuses the engine's HKDF-SHA256 + HMAC-SHA256 keyed derivation from
``decoy_engine.determinism._derive.derive()``. This is the same
"hash-for-joinability" primitive already used throughout the engine for FK-
preserving deterministic masking (documented in docs/determinism.md).

    derive(seed, namespace, source_bytes) -> 32 bytes

where:

  seed            = the 8-byte job seed from the plan
  namespace       = "group_key/<column_name>" (per-column isolation)
  source_bytes    = the text of the group_by column value (`group_text`), as UTF-8

The output bytes are hex-encoded and optionally prefixed. The HKDF step binds
the derivation to a per-column context; the HMAC step mixes the per-group
source value.

References:
  RFC 5869 (HKDF-SHA256): https://datatracker.ietf.org/doc/html/rfc5869
  RFC 2104 (HMAC-SHA256): https://datatracker.ietf.org/doc/html/rfc2104
  Engine determinism contract: decoy_engine.determinism._derive.derive

Security design:
  No custom crypto. All keyed derivation routes through the engine's
  ``derive()`` function (RFC 5869 HKDF-SHA256 extract + RFC 2104 HMAC-SHA256)
  from ``decoy_engine.determinism._derive``. This is the canonical primitive
  for all deterministic masking in the engine.

  The output set is a CLOSED function of (seed, namespace, group_by value):
  no eval(), no exec(), no dynamic code.

Determinism:
  Same 8-byte seed + same namespace + same group_by value -> byte-identical
  key string on every run (subject to SEED_PROTOCOL_VERSION, per the engine
  compatibility contract).

Validation timing:
  group_by + length: config-parse time (GroupKeyConfig.from_dict).
  group_by column existence: plan-compile time (check_group_key_refs).
  Validation never mutates (per engine rule).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine.determinism._derive import derive
from decoy_engine.determinism._purpose import purpose_source
from decoy_engine.expressions._exact_numbers import EXACT_FLOAT_INT
from decoy_engine.transforms.option_lists import refuse_wrong_options


@dataclass(frozen=True)
class GroupKeyConfig:
    """Configuration for a group_key column.

    Attributes:
        group_by: Name of the column whose value defines the group.
                  Rows with the same value share the same derived key.
        length:   Number of hex characters in the output key (default 16;
                  must be even and in [8, 64]).
        prefix:   Constant string prepended to every output key (default "").
    """

    group_by: str
    length: int
    prefix: str

    @classmethod
    def from_dict(cls, cfg: dict[str, Any]) -> GroupKeyConfig:
        """Parse and validate a group_key config dict.

        group_by and length are validated at parse time. Column-ref existence
        is validated at plan-compile time via check_group_key_refs.

        Args:
            cfg: Config dict with required key ``group_by``.

        Raises:
            PlanCompileError: ``group_by`` is missing, empty or not text, ``length`` is not an even
                whole number in [8, 64], or ``prefix`` is not text.
        """
        refuse_wrong_options("group_key", cfg, "group_by", "length", "prefix")
        return cls(
            group_by=cfg["group_by"], length=cfg.get("length", 16), prefix=cfg.get("prefix", "")
        )


def group_text(value: Any) -> str:
    """The text a filled group value is keyed on: `str`, but a whole float is written as an integer.

    An id column with an empty cell is often stored as float, so 101.0 is the id 101. From 2**53 on
    a float no longer holds one integer, so it keeps its own text.
    """
    if (
        isinstance(value, float | np.floating)
        and abs(value) < EXACT_FLOAT_INT
        and value == int(value)
    ):
        return str(int(value))
    return str(value)


# The derive source of the walk of the rows with no group value: not the text of any value.
_NO_GROUP_SOURCE = purpose_source("grouped_series/no-group/v1")


def no_group_value(values: pd.Series) -> np.ndarray:
    """True for each row with no group value: a null in any storage form, a NaN included.

    A nullable float column can hold a NaN that `isna` does not report beside its own null.
    """
    missing = values.isna().to_numpy(dtype=bool)
    if values.dtype.kind not in "fO":
        return missing
    nan = [isinstance(v, float | np.floating) and bool(np.isnan(v)) for v in values]
    return missing | np.array(nan, dtype=bool)


def group_label_source(label: Any) -> bytes:
    """What the step stream of one walk group is derived from. `None` is the missing group."""
    if label is None:
        return _NO_GROUP_SOURCE
    return group_text(label).encode("utf-8", errors="replace")


def apply_group_key(
    config: GroupKeyConfig,
    df: pd.DataFrame,
    seed: bytes,
    namespace: str,
) -> list[str | None]:
    """Derive a consistent key for each row based on its group_by column value.

    Pattern: HKDF-SHA256 + HMAC-SHA256 keyed derivation via
    ``decoy_engine.determinism._derive.derive()`` (RFC 5869 / RFC 2104).
    The same primitive the engine uses for FK-preserving deterministic masking.

    Each unique group_by value maps to a unique key (with overwhelming
    probability under the 32-byte HMAC output space). All rows sharing a
    group_by value receive the same key string.

    Args:
        config:    Parsed GroupKeyConfig.
        df:        DataFrame containing the group_by column.
        seed:      8-byte job seed (from plan.seed_envelope.job_seed).
        namespace: Per-column namespace string (e.g. "group_key/<col_name>")
                   used as the HKDF info parameter to isolate this column
                   from other derive() calls in the same job.

    Returns:
        List aligned to df rows. Each entry is ``config.prefix``
        followed by ``config.length`` lowercase hex characters, or None for a
        row whose group_by value is null (no sentinel string, so a null never
        shares a key with a real "None" or "<NA>" value).
    """
    try:
        group_col = config.group_by
        n_bytes = config.length // 2  # hex chars -> bytes

        # Cache: avoid re-deriving for the same group value in the same call.
        key_cache: dict[Any, str] = {}

        result: list[str | None] = []
        for raw_val in df[group_col]:
            if pd.isna(raw_val):
                result.append(None)
                continue
            if raw_val not in key_cache:
                raw_bytes = derive(seed, namespace, group_text(raw_val).encode("utf-8"))
                key_cache[raw_val] = config.prefix + raw_bytes[:n_bytes].hex()
            result.append(key_cache[raw_val])

        return result
    except BaseException:
        del seed
        raise
