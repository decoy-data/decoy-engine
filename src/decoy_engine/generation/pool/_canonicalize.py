"""_canonicalize_source: per-row source-value canonicalization for derive_index.

**LOAD-BEARING:** the per-dtype rules below are part of the determinism
envelope per cross-sprint contracts risk R3. Any change is a
`SEED_PROTOCOL_VERSION` bump conversation, not a per-sprint decision.
The integer encoding changed under the v1 -> v2 bump (F-series
corrections): it was a fixed 8-byte two's-complement form that (a)
overflowed for |value| >= 2**63 and (b) missed `numpy.integer` scalars
(`pd.Series.iloc[i]` returns them), silently routing them through the
str fallback so `42` and `numpy.int64(42)` canonicalized differently.

Per-dtype rules (S5 spec §5.1, stabilised at v2; unchanged through v3):

| dtype family | canonical encoding |
|--------------|--------------------|
| str / object | UTF-8 with Unicode NFC normalization, from the pinned Unicode data (`PINNED_UNICODE_VERSION`) |
| int (any width, incl. numpy) | length-prefixed signed two's complement, `(bit_length+8)//8` bytes (reserves a sign byte; NOT minimal, see `_encode_int`) |
| bool | b"\\x00" / b"\\x01" |
| datetime (tz-aware) | ISO 8601 UTC with "+00:00" offset, UTF-8 |
| datetime (tz-naive) | HARD ERROR (timezone_naive_datetime); the keyed faker alone reads them through `faker_key_values` below |
| date | ISO 8601 YYYY-MM-DD UTF-8 |
| float | HARD ERROR (float_canonicalization_unsupported) per PO call; the keyed faker alone reads floats through `faker_key_values` below |
| Decimal | UTF-8 of canonical string form |
| null | HARD ERROR (null_canonicalization_unreachable; nulls preserve upstream) |

Float hard-error rationale (PO-locked at S5 PQ-call): IEEE-754 binary
representation drift across platforms is a real concern; binary equality
is not what customers usually mean. The hard error forces the
conversation upstream (bin / stringify) rather than baking a fragile
rule into the determinism envelope.
"""

from __future__ import annotations

import math
import numbers
import struct
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pandas as pd
import pyarrow as pa
import unicodedata2

from decoy_engine import reasons
from decoy_engine.generation.pool._errors import GenerationError

# The Unicode data both routes normalize with. The native companion's normalization crate is
# locked to this version (tests/parity/test_phase_d_d1a_hash_native.py); the stdlib
# `unicodedata` follows the interpreter and composes new characters differently, so a keyed
# faker picked different fakes on the two routes. A moved pin is a determinism change.
PINNED_UNICODE_VERSION = "17.0.0"
if unicodedata2.unidata_version != PINNED_UNICODE_VERSION:  # pragma: no cover - install guard
    raise ImportError(
        "unicodedata2 does not carry the pinned Unicode data "
        f"(want {PINNED_UNICODE_VERSION}, found {unicodedata2.unidata_version})"
    )


def _encode_int(n: int) -> bytes:
    """Length-prefixed signed-two's-complement big-endian encoding.

    Body width is `(n.bit_length() + 8) // 8` bytes. The `+ 8` always reserves a
    full sign byte, so this is NOT strictly minimal: a negative power of two is one
    byte wider than a DER-minimal encoding (`-128` -> `ff80`, not `80`). The exact
    sizing is the frozen contract; a compiled port must reproduce it, not substitute
    a DER-minimal encoder (see docs/native/derive-index-contract.md). The 4-byte
    big-endian length frame keeps the encoding injective for arbitrary magnitude
    (Python ints are unbounded; numpy integer scalars coerce losslessly via `int()`),
    replacing the prior fixed 8-byte form that raised OverflowError for
    |value| >= 2**63.
    """
    nbytes = (n.bit_length() + 8) // 8  # +8 reserves a sign byte; >=1
    body = n.to_bytes(nbytes, "big", signed=True)
    return len(body).to_bytes(4, "big") + body


def _canonicalize_source(value: Any) -> bytes:
    """Canonicalize a per-row source value to bytes for derive_index input.

    The dispatch is type-based (not dtype-based) so the helper works
    against pd.Series.iloc[i] outputs (which return Python scalars) and
    against bare Python values used in tests.

    Raises:
        GenerationError on float, timezone-naive datetime, or null. The message never
        names the value: it reaches job logs through every wrapper that forwards it.
    """
    if value is None:
        raise GenerationError(
            code=reasons.runtime.NULL_CANONICALIZATION_UNREACHABLE,
            message=(
                "_canonicalize_source received None. Nulls preserve at the "
                "mask layer (see PoolSampler.sample); they should not reach "
                "canonicalization."
            ),
        )
    if isinstance(value, bool):
        return b"\x01" if value else b"\x00"
    # `numbers.Integral` catches Python int AND numpy integer scalars
    # (numpy registers its int types with the ABC), so `pd.Series.iloc[i]`
    # numpy scalars take the int path instead of the str fallback. `int()`
    # coerces losslessly and gives unbounded magnitude.
    if isinstance(value, numbers.Integral):
        return _encode_int(int(value))
    if isinstance(value, float):
        raise GenerationError(
            code=reasons.runtime.FLOAT_CANONICALIZATION_UNSUPPORTED,
            message=(
                "A float source value cannot be canonicalized for "
                "deterministic mapping. IEEE-754 representation drifts "
                "across platforms; route through a stringified or binned "
                "integer column upstream. See S5 spec §5.1 + PQ-call."
            ),
        )
    if isinstance(value, Decimal):
        return str(value).encode("utf-8")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise GenerationError(
                code=reasons.runtime.TIMEZONE_NAIVE_DATETIME,
                message=(
                    "A source datetime has no tzinfo. Deterministic "
                    "canonicalization requires explicit UTC; localize "
                    "upstream or use a date if intra-day precision is "
                    "not needed."
                ),
            )
        from datetime import timezone

        return value.astimezone(timezone.utc).isoformat().encode("utf-8")
    if isinstance(value, date):
        return value.isoformat().encode("utf-8")
    # Default: string / object dtype. NFC normalization for cross-client
    # input stability.
    normalized: str = unicodedata2.normalize("NFC", str(value))
    return normalized.encode("utf-8")


def canonicalize_date_days(days: Any) -> pa.Array:
    """The digest input of each date, from its day number since 1970-01-01 (years 1 to 9999).

    Each value's UTF-8 bytes equal ``_canonicalize_source(date)``, the ISO form the per-row oracle
    keys on, so the batch route and the oracle draw the same offset. A caller passes only days a
    date partition has already range-checked."""
    return pa.array(days, type=pa.int32()).cast(pa.date32()).cast(pa.string())


# Largest magnitude below which every integer is an exact float, so an integral float below it
# keys exactly like the integer of the same value.
_EXACT_INT_FLOAT = 2**53


def _faker_key_value(value: Any) -> Any:
    """One source value as the keyed faker reads it: floats and naive timestamps get a key.

    The hash strategies refuse both, and `_canonicalize_source` still does. The default faker
    rule must accept every source type a position-keyed job accepted, so its key path alone
    maps them to a value `_canonicalize_source` takes:

    - An integral float of magnitude up to 2**53 (a null-padded integer column arrives as
      float) becomes the integer of that value, so it keys like the integer column does.
      -0.0 is 0.0.
    - Any other float becomes `f64:` plus the 16 hex digits of its big-endian IEEE-754 double
      bits, with every NaN as the one quiet NaN. Float32 widens exactly.
    - A timezone-naive datetime becomes `ts:` plus its wall-clock ISO 8601 text with no zone,
      so it is never read as UTC and never moves with a local zone.

    Everything else passes through unchanged. The result is plain int or str, so the compiled
    kernel and the reference canonicalize the same value to the same bytes.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, numbers.Real) and not isinstance(value, numbers.Integral):
        number = float(value)
        if math.isnan(number):
            return "f64:7ff8000000000000"
        if number.is_integer() and abs(number) <= _EXACT_INT_FLOAT:
            return int(number)
        return "f64:" + struct.pack(">d", number).hex()
    if isinstance(value, datetime) and value.tzinfo is None:
        return "ts:" + value.isoformat()
    return value


def faker_key_values(values: list[Any]) -> list[Any]:
    """`_faker_key_value` over a list; the keyed faker's only entry to float and naive keys."""
    return [_faker_key_value(v) for v in values]


# `pd.api.types.infer_dtype` answers that never hold a float or a naive datetime.
_PLAIN_KEY_KINDS = frozenset({"string", "integer", "boolean", "date", "decimal", "bytes"})


def _may_hold_faker_only_keys(source: pd.Series) -> bool:
    kind = source.dtype.kind
    if kind in "iub":
        return False
    if kind == "f":
        return True
    if kind == "M":
        return getattr(source.dt, "tz", None) is None
    return pd.api.types.infer_dtype(source, skipna=True) not in _PLAIN_KEY_KINDS


def faker_key_series(source: pd.Series) -> pd.Series:
    """`source` with each float and naive datetime replaced by its key value, else `source` itself.

    Both kernels then see plain int or str values, so the compiled and the reference route hash the
    same bytes. A column without such values takes no row loop.
    """
    if not _may_hold_faker_only_keys(source):
        return source
    raw = source.tolist()
    keyed = faker_key_values(raw)
    if all(k is r for k, r in zip(keyed, raw, strict=True)):
        return source
    return pd.Series(keyed, dtype=object)
