"""Elementwise `exp` and `log` that give the same bytes on every platform.

Pattern: Cody-Waite range reduction with a series on the reduced argument (fdlibm e_exp.c and
e_log.c structure)

`np.exp` and `np.log` pick a SIMD kernel per CPU and numpy build, so x86_64 and arm64 can differ in
the last bit, and so can the system libm behind `math.exp`. The copula's normal functions feed
generated values, so they need one answer everywhere. These versions use only `+ - * /`, `rint`,
`frexp` and `ldexp`, each an exactly rounded IEEE operation that numpy
runs one element at a time without fusing a multiply into an add. The error is about one ulp, the
same class as the libm routines they replace. Cody and Waite, Software Manual for the Elementary
Functions (1980); the constants are fdlibm's.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

_LN2_HI = 6.93147180369123816490e-01  # low 21 bits zero, so k * _LN2_HI is exact for |k| < 2^21
_LN2_LO = 1.90821492927058770002e-10
_INV_LN2 = 1.44269504088896338700e00
# exp(r) = sum r^n / n!, for |r| <= ln(2) / 2, truncated where the next term is below 2^-64.
_EXP_COEFFS = tuple(1.0 / math.factorial(n) for n in range(13, 1, -1))
# log(m) = 2 s (1 + z/3 + z^2/5 + ...), s = (m - 1) / (m + 1), z = s^2, for m in [sqrt(1/2), sqrt(2)].
_LOG_COEFFS = tuple(1.0 / (2 * n + 1) for n in range(11, 0, -1))
_EXP_UNDERFLOW = -745.2  # below this the result rounds to zero
_EXP_OVERFLOW = 709.79


def exp(x: npt.ArrayLike) -> FloatArray:
    """`e ** x`, elementwise; 0 below the underflow limit, inf above the overflow limit."""
    a = np.asarray(x, dtype=np.float64)
    safe = np.where(np.isfinite(a) & (a > _EXP_UNDERFLOW) & (a < _EXP_OVERFLOW), a, 0.0)
    k = np.rint(safe * _INV_LN2)
    r = (safe - k * _LN2_HI) - k * _LN2_LO
    poly = np.full_like(r, _EXP_COEFFS[0])
    for coefficient in _EXP_COEFFS[1:]:
        poly = poly * r + coefficient
    poly = poly * r + 1.0
    poly = poly * r + 1.0
    out: FloatArray = np.ldexp(poly, k.astype(np.int32))
    out = np.where(a <= _EXP_UNDERFLOW, 0.0, out)
    out = np.where(a >= _EXP_OVERFLOW, np.inf, out)
    return np.where(np.isnan(a), np.nan, out)


def log(x: npt.ArrayLike) -> FloatArray:
    """Natural log of a positive finite `x`, elementwise; the caller guarantees `x > 0`."""
    a = np.asarray(x, dtype=np.float64)
    mantissa, exponent = np.frexp(a)
    low = mantissa < math.sqrt(0.5)
    mantissa = np.where(low, mantissa * 2.0, mantissa)
    e = np.where(low, exponent - 1, exponent).astype(np.float64)
    s = (mantissa - 1.0) / (mantissa + 1.0)
    z = s * s
    series = np.full_like(z, _LOG_COEFFS[0])
    for coefficient in _LOG_COEFFS[1:]:
        series = series * z + coefficient
    series = series * z + 1.0
    log_mantissa = 2.0 * s * series
    out: FloatArray = e * _LN2_HI + (e * _LN2_LO + log_mantissa)
    return out
