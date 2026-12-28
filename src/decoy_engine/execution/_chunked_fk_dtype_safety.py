"""Predicate 12's EXACT cross-route-safe FK-key dtype set (chunked-FK
cascade-safety fix, 2026-09-02 plan).

`hash` is the only FK self-mask strategy admitted onto the chunked route
(`_chunked_fk.gate_fk_child_edges` condition (a), narrowed to hash-only by
this fix); a FK key's hash stays byte-identical across the chunked-route
boundary ONLY for a specific dtype set. The EXISTING coarse `_dtype_family`
comparison (`_chunked_fk.py`) is too permissive for that claim: it collapses
`date32`/`date64`, every timestamp unit/tz, and every decimal width/scale
into one family string, so it would admit `date64`-as-`date32`,
`decimal256`-as-`decimal128`, and a fixed-offset tz as IANA -- each a real
cross-route divergence. This module
is the single EXACT predicate both stages of the two-stage check share:

  - `gate_fk_child_edges` (`_chunked_fk.py`) calls `declared_dtype_is_fk_hash_
    safe` at COMPILE time on the operator-DECLARED dtype string (a trusted
    assertion, like the existing family check).
  - The per-chunk runtime guard (`_chunked_fk_dtype.py`) calls
    `arrow_type_is_fk_hash_safe` on the chunk's REAL Arrow type, closing the
    gap a misdeclaration would otherwise leave open.

Declared-string parsing does NOT reuse `pa.type_for_alias`: it does not parse
parameterized timestamp/decimal strings on the pinned PyArrow 24 (confirmed
empirically -- `pa.type_for_alias("timestamp[us, tz=UTC]")` and
`pa.type_for_alias("decimal128(4, -1)")` both raise). Instead each
parameterized alias is parsed with an anchored regex and CONSTRUCTED via the
real PyArrow type constructor (`pa.timestamp(...)` / `pa.decimalNN(...)`),
which validates precision/scale/unit bounds for free; the constructed type is
then judged by the exact same `arrow_type_is_fk_hash_safe` predicate the real
per-chunk data is judged by, so "declared" and "real" can never silently
diverge on what counts as safe.

Extracted as a standalone sibling (rather than folded into either consumer)
specifically to avoid a circular import: `_chunked_fk_dtype.py` already
imports FROM `_chunked_fk.py`, so the reverse direction is unavailable.
"""

from __future__ import annotations

import zoneinfo

import pyarrow as pa

from decoy_engine.contracts.declared_dtype import declared_arrow_type


def arrow_type_is_fk_hash_safe(arrow_type: pa.DataType) -> bool:
    """True iff `arrow_type` is in predicate 12's EXACT cross-route-safe set
    for hash-only FK self-masking: string, large_string, any signed/unsigned
    integer width, bool, `date32` ONLY, a timestamp (any of s/ms/us/ns) with a
    non-empty `zoneinfo.ZoneInfo`-resolvable tz, or a decimal (32/64/128 -- NOT
    256-bit) with scale >= 0.

    Dictionary-wrapped types are rejected BEFORE unwrapping -- deliberately
    NOT the family helper's dictionary-unwrap-then-compare behavior
    (`_chunked_fk_dtype._arrow_dtype_family`), which is a coarse compatibility
    check, not a cross-route byte-parity proof. Hash on a dictionary-encoded
    key is not proven safe here (deferred; see the plan's non-goals).
    """
    if pa.types.is_dictionary(arrow_type):
        return False
    if pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type):
        return True
    if pa.types.is_integer(arrow_type):
        return True
    if pa.types.is_boolean(arrow_type):
        return True
    if pa.types.is_date32(arrow_type):
        return True
    if pa.types.is_date64(arrow_type):
        return False
    if pa.types.is_timestamp(arrow_type):
        tz = arrow_type.tz
        if not tz or not tz.strip():
            return False  # tz-naive: no shared instant to canonicalize on
        try:
            zoneinfo.ZoneInfo(tz)
        except Exception:
            # Kept broad on purpose: a handler that fails closed by returning False refuses the
            # edge. Narrowing needs OSError (ZoneInfo("America") raises IsADirectoryError on
            # Python 3.10) and AttributeError (pa.decimal32 is absent before pyarrow 18; the
            # floor is 14).
            return False  # fixed-offset (e.g. "+02:00") or unresolvable
        return True
    if pa.types.is_decimal256(arrow_type):
        return False  # 256-bit excluded regardless of scale
    if pa.types.is_decimal(arrow_type):
        # Covers decimal32/64/128 (decimal256 already excluded above). Scale
        # 0 is hash-identical too -- the bound is >= 0, not > 0.
        return bool(arrow_type.scale >= 0)
    return False


# Kept under its old name: the FK edge checks and the per-chunk guard import it from here.
declared_fk_arrow_type = declared_arrow_type


def declared_fk_hash_dtype_is_safe(dtype: str) -> bool:
    """True iff the operator-DECLARED dtype string names a type in predicate
    12's exact cross-route-safe set. Returns False for anything unparseable
    (fail closed: an unrecognized or ambiguous declaration is unprovable, same
    posture as the bare-decimal sentinel the coarse family check already
    uses).
    """
    constructed = declared_arrow_type(dtype)
    return constructed is not None and arrow_type_is_fk_hash_safe(constructed)
