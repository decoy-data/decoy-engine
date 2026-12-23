"""The exact Arrow type a declared `dtype` string names: one resolver, one vocabulary.

Chunked-FK cascade safety and the GEO-KEEP member admission (`K3`) both read an operator's
declared `dtype` and need the same answer, so the resolver lives here and each caller imports it.
Parameterized spellings are parsed with an anchored regex and built with the real PyArrow
constructor (`pa.timestamp`, `pa.decimalNN`), which checks precision, scale and unit for us.
`pa.type_for_alias` is not used: on the pinned PyArrow it does not parse parameterized timestamp
or decimal strings.

`STRING_FAMILY_PREFIXES` is the loose, prefix-matched text vocabulary the coarse family checks
(`_chunked_fk_vocab._dtype_family`, the declared-casting `string` family) share. A caller that
needs an exact answer calls `declared_arrow_type` and never matches a prefix.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import pyarrow as pa

# What a PyArrow type constructor raises for a bad unit, precision or scale (`ArrowInvalid` is a
# `ValueError`), or for a decimal width this PyArrow does not build (`AttributeError`).
_CONSTRUCTOR_REFUSALS = (ValueError, TypeError, OverflowError, AttributeError, pa.ArrowException)

STRING_FAMILY_PREFIXES: tuple[str, ...] = ("str", "string", "object", "utf8", "large_string")

# Non-parameterized declared aliases that map straight to one concrete Arrow
# type. Deliberately includes the loose "string" aliases the coarse family
# helper (`_chunked_fk_vocab._dtype_family`) also accepts (str/object/utf8): every
# one of them resolves, at runtime, to either `pa.string()` or
# `pa.large_string()`, and BOTH are individually in the safe set below, so
# accepting any of them here cannot admit an unsafe type. `date64` is
# deliberately ABSENT (only `date32` is safe); a bare "date"/"datetime" (no
# explicit width) is UNPROVABLE by design, mirroring the bare-decimal
# sentinel's fail-closed precedent (`_chunked_fk_vocab._DECIMAL_UNPROVABLE_FAMILY`).
_DECLARED_SIMPLE_SAFE_ALIASES: dict[str, pa.DataType] = {
    "bool": pa.bool_(),
    "boolean": pa.bool_(),
    "string": pa.string(),
    "large_string": pa.large_string(),
    "utf8": pa.string(),
    "str": pa.string(),
    "object": pa.string(),
    "date32": pa.date32(),
    "int8": pa.int8(),
    "int16": pa.int16(),
    "int32": pa.int32(),
    "int64": pa.int64(),
    "uint8": pa.uint8(),
    "uint16": pa.uint16(),
    "uint32": pa.uint32(),
    "uint64": pa.uint64(),
}

# PyArrow's own `str()` form: "timestamp[us]" or "timestamp[us, tz=UTC]". The
# tz capture is intentionally greedy-to-close-bracket (`.+?` would also work,
# but `.+` anchored by the trailing `\]$` is unambiguous here) so a tz string
# containing no `]` -- every legal IANA key and fixed-offset string -- passes
# through verbatim, case preserved (`re.IGNORECASE` only affects the literal
# keywords "timestamp"/"tz", not group contents).
_TIMESTAMP_DECLARED_RE = re.compile(
    r"^timestamp\[(?P<unit>s|ms|us|ns)(?:,\s*tz=(?P<tz>.+))?\]\Z", re.IGNORECASE
)

# PyArrow's own `str()` form with an explicit width: "decimal128(P, S)" (also
# decimal32/64/256). Width is captured so a 256-bit declaration can be
# rejected regardless of scale (via the shared real-type predicate below),
# rather than silently constructing a 128-bit type for a 256-bit declaration.
_DECIMAL_WITH_WIDTH_DECLARED_RE = re.compile(
    r"^decimal(32|64|128|256)\(\s*(\d+)\s*,\s*(-?\d+)\s*\)\Z", re.IGNORECASE
)

# SQL-style, no width: "decimal(P, S)" / "numeric(P, S)". Ambiguous between a
# 128-bit and 256-bit backing store; constructed as decimal128 (the common
# case) and rejected as unprovable if that construction fails (e.g. precision
# > 38, which would need decimal256 -- itself excluded from the safe set
# regardless of scale, so falling back to it would never help).
_DECIMAL_BARE_WIDTH_DECLARED_RE = re.compile(
    r"^(?:decimal|numeric)\(\s*(\d+)\s*,\s*(-?\d+)\s*\)\Z", re.IGNORECASE
)

# Keyed by the widths the pattern above admits. A table, so no type is built by a computed name;
# lambdas, so a PyArrow without a width refuses at the call instead of failing this import.
_DECIMAL_CONSTRUCTORS: dict[str, Callable[[int, int], pa.DataType]] = {
    "32": lambda precision, scale: pa.decimal32(precision, scale),
    "64": lambda precision, scale: pa.decimal64(precision, scale),
    "128": lambda precision, scale: pa.decimal128(precision, scale),
    "256": lambda precision, scale: pa.decimal256(precision, scale),
}


def declared_arrow_type(dtype: str) -> pa.DataType | None:
    """The Arrow type an operator-DECLARED dtype string names, or None when unparseable."""
    raw = dtype.strip()
    lowered = raw.lower()

    simple = _DECLARED_SIMPLE_SAFE_ALIASES.get(lowered)
    if simple is not None:
        return simple

    ts_match = _TIMESTAMP_DECLARED_RE.match(raw)
    if ts_match is not None:
        unit = ts_match.group("unit").lower()
        tz = ts_match.group("tz")
        try:
            return pa.timestamp(unit, tz=tz) if tz else pa.timestamp(unit)
        except _CONSTRUCTOR_REFUSALS:
            return None

    width_match = _DECIMAL_WITH_WIDTH_DECLARED_RE.match(raw)
    if width_match is not None:
        width, precision, scale = width_match.groups()
        try:
            return _DECIMAL_CONSTRUCTORS[width](int(precision), int(scale))
        except _CONSTRUCTOR_REFUSALS:
            return None

    bare_match = _DECIMAL_BARE_WIDTH_DECLARED_RE.match(raw)
    if bare_match is not None:
        precision, scale = bare_match.groups()
        try:
            return pa.decimal128(int(precision), int(scale))
        except _CONSTRUCTOR_REFUSALS:
            return None

    return None  # unrecognized / unprovable (e.g. bare "decimal", "binary")


__all__ = ["STRING_FAMILY_PREFIXES", "declared_arrow_type"]
