"""`_detmath` and the normal functions give the same bytes on every platform.

The digests were taken on x86_64 Linux and on arm64 macOS and matched. A drift in `exp`, `log`,
`ndtr` or `ndtri` on any platform changes a digest. Inputs are built from exact operations only
(`ldexp`, integer division), so they are identical everywhere.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np

from decoy_engine.generation.copula import _detmath
from decoy_engine.generation.copula._normal import ndtr, ndtri

_REF = json.loads(Path(__file__).with_name("_normal_reference.json").read_text(encoding="utf-8"))


def _digest(values: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(values).tobytes()).hexdigest()


def _log_inputs() -> np.ndarray:
    i = np.arange(100001)
    return np.ldexp(1.0 + (i % 1013) / 1013.0, (i % 1900) - 1070)


def _p_inputs() -> np.ndarray:
    i = np.arange(5000)
    mant = 1.0 + (i % 997) / 997.0
    p = np.concatenate(
        [
            np.ldexp(mant, -(i % 990) - 12),
            np.linspace(0.001, 0.999, 5000),
            1 - np.ldexp(mant[:3000], -(i[:3000] % 50) - 4),
        ]
    )
    return p[(p > 0) & (p < 1)]


def _ulps(got: np.ndarray, want: np.ndarray) -> float:
    return float(np.max(np.abs(got - want) / np.spacing(np.abs(want) + 1e-320)))


def test_exp_and_log_stay_within_a_few_ulps_of_libm() -> None:
    x = np.linspace(-700.0, 709.0, 50001)
    assert _ulps(_detmath.exp(x), np.array([math.exp(v) for v in x])) <= 2
    y = _log_inputs()
    assert _ulps(_detmath.log(y), np.array([math.log(v) for v in y])) <= 3


def test_exp_limits() -> None:
    out = _detmath.exp(np.array([-800.0, 800.0, np.nan, 0.0, -np.inf, np.inf]))
    assert out[0] == 0.0 and out[1] == np.inf and np.isnan(out[2]) and out[3] == 1.0
    assert out[4] == 0.0 and out[5] == np.inf


def test_exp_and_log_bytes_are_pinned() -> None:
    assert _digest(_detmath.exp(np.linspace(-745, 709, 100001))) == (
        "ed3a0072cdbb8e4186953cab14c7e1e3655ec0b2a2308f2ba14702f1b9398ce4"
    )
    assert _digest(_detmath.log(_log_inputs())) == (
        "c3ed33b46b0c941bb6efddb619afaefb97c79dd3714413ffecb52bd14460f32f"
    )


def test_normal_function_bytes_are_pinned() -> None:
    z = np.array([float(a) for a, _ in _REF["cdf"]])
    p = np.array([float(a) for a, _ in _REF["inv"]])
    assert _digest(ndtr(z)) == "bc2ab3292d1a08036fb44ecbe143ccd3e600c999fb278ec524e95b1b9739735e"
    assert _digest(ndtr(np.linspace(-40, 10, 200001))) == (
        "2ea454955f6cfb2354f9ab4dc4ef230b2f7188c8a355698ccf576ac51d8090be"
    )
    assert _digest(ndtri(p)) == "57639db870c3e7530ff99c5865a066a7574dadbc823485a869efccd9e59cd943"
    assert _digest(ndtri(_p_inputs())) == (
        "11e2faa36a51764e681b515def21c9b88e3817033e4982b8eddf7f448e495844"
    )
