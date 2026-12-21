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
| datetime (tz-naive) | HARD ERROR (timezone_naive_datetime); the keyed faker alone keys them through `faker_key_bytes` below |
| date | ISO 8601 YYYY-MM-DD UTF-8 |
| float | HARD ERROR (float_canonicalization_unsupported) per PO call; the keyed faker alone keys floats through `faker_key_bytes` below |
| Decimal | UTF-8 of canonical string form |
| null | HARD ERROR (null_canonicalization_unreachable; nulls preserve upstream) |

Float hard-error rationale (PO-locked at S5 PQ-call): IEEE-754 binary
representation drift across platforms is a real concern; binary equality
is not what customers usually mean. The hard error forces the
conversation upstream (bin / stringify) rather than baking a fragile
rule into the determinism envelope.
"""

from __future__ import annotations

import numbers
import struct
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pyarrow as pa
import unicodedata2

from decoy_engine import reasons
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.fk_tokens import epoch_nanoseconds
from decoy_engine.internal.key_domain import KeyDomain, key_domain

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


def _text_bytes(text: str, surrogatepass: bool) -> bytes:
    """The NFC UTF-8 bytes of a text key; the one place a text key is encoded.

    Strict UTF-8 stays: a lone surrogate raises `UnreadableCellError` (`runtime/cell_unreadable`),
    whose text is fixed, instead of a `UnicodeEncodeError` that holds the character."""
    normalized: str = unicodedata2.normalize("NFC", text)
    encoded: bytes | None
    try:
        encoded = normalized.encode("utf-8", "surrogatepass" if surrogatepass else "strict")
    except UnicodeEncodeError:
        encoded = None
    if encoded is None:
        # Raised outside the handler: the encode error names the character, so it is not chained.
        raise UnreadableCellError
    return encoded


def _canonicalize_source(value: Any, *, surrogatepass: bool = False) -> bytes:
    """Canonicalize a per-row source value to bytes for derive_index input.

    The dispatch is type-based (not dtype-based) so the helper works
    against pd.Series.iloc[i] outputs (which return Python scalars) and
    against bare Python values used in tests.

    `surrogatepass` is a narrow opt-in for code_set and the drawing formula: a text cell holding a lone surrogate
    encodes as its three surrogatepass bytes instead of raising. Strict UTF-8 stays the default.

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
    return _text_bytes(str(value), surrogatepass)


def canonicalize_date_days(days: Any) -> pa.Array:
    """The digest input of each date, from its day number since 1970-01-01 (years 1 to 9999).

    Each value's UTF-8 bytes equal ``_canonicalize_source(date)``, the ISO form the per-row oracle
    keys on, so the batch route and the oracle draw the same offset. A caller passes only days a
    date partition has already range-checked."""
    return pa.array(days, type=pa.int32()).cast(pa.date32()).cast(pa.string())


# The derivation input of the value-keyed faker draw. A new domain starts with 0xFF, which never
# starts valid UTF-8 (text, date, Decimal and timezone-aware keys) and would need a ~4 GiB body to
# start an integer key (`u32be(length) + body`), so no old key can equal a new one.
_TAG_FLOAT = b"\xff\x01"
_TAG_NAIVE_TIMESTAMP = b"\xff\x02"
_QUIET_NAN = bytes.fromhex("7ff8000000000000")


def faker_key_bytes(value: Any, *, surrogatepass: bool = False) -> bytes:
    """The derivation input of one non-null source value for every value-keyed faker draw.

    The only function that decides faker key bytes. Every domain the hash strategies accept keeps
    its `_canonicalize_source` bytes, which stay frozen and keep refusing floats and naive
    timestamps. The faker alone also keys:

    - a float with an integer value (-0.0 is 0), as the integer, so `2.0` and `2` share a fake;
    - any other float as `FF 01` plus its big-endian binary64 bytes, every NaN as one quiet NaN;
    - a timezone-naive datetime as `FF 02` plus the integer key of its epoch nanoseconds, so one
      instant at second, microsecond or nanosecond precision is one key.

    `surrogatepass=True` is the opt-in of code_set and the drawing formula to encode a lone surrogate in text; every other
    caller keeps strict UTF-8.
    """
    if type(value) is str:  # the common cell: the text domain's bytes without the type checks
        return _text_bytes(value, surrogatepass)
    domain = key_domain(value)
    if domain is KeyDomain.FLOAT:
        number = float(value)
        if number != number:
            return _TAG_FLOAT + _QUIET_NAN
        if number.is_integer():
            return _encode_int(int(number))
        return _TAG_FLOAT + struct.pack(">d", number)
    if domain is KeyDomain.TS_NAIVE:
        return _TAG_NAIVE_TIMESTAMP + _encode_int(epoch_nanoseconds(value))
    return _canonicalize_source(value, surrogatepass=surrogatepass)
