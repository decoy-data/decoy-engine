"""Generate the positional PRF known-answer file from the Python reference.

`positional_prf_kat.json` is read by the Python pinning test
(`tests/unit/determinism/test_positional_prf.py`) and, from S2b, by the Rust test. The Python test
recomputes every value from `cryptography` AES-ECB and HKDF directly, so a wrong reference cannot
pin itself. Re-run this only when the PRF definition changes (a new `positional-prf/vN` tag), never
to chase a mismatch.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from decoy_engine.determinism import (
    POSITIONAL_SITES,
    DeterminismError,
    derive_positional_indices,
    positional_prf_key,
)
from decoy_engine.determinism._positional_prf import POSITIONAL_PRF_TAG

ROOT8 = bytes(range(8))
ROOT32 = bytes(range(32))
MULTIBYTE = "café.地区"
POSITIONS = [0, 1, 2, 2**32, 2**63, 2**64 - 1]
POOL_SIZES = [1, 7, 10_000, 2**31, 2**56]


def _key_cases() -> list[dict[str, Any]]:
    pairs = [(r, ns) for r in (ROOT8, ROOT32) for ns in ("foo", "ab", "a", MULTIBYTE)]
    return [
        {"root_hex": r.hex(), "namespace": ns, "key_hex": positional_prf_key(r, ns).hex()}
        for r, ns in pairs
    ]


def _index_cases() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for site, code in POSITIONAL_SITES.items():
        for root in (ROOT8, ROOT32):
            for pool_size in POOL_SIZES:
                indices = derive_positional_indices(
                    root,
                    MULTIBYTE,
                    site=site,
                    positions=np.array(POSITIONS, dtype=np.uint64),
                    pool_size=pool_size,
                )
                out.append(
                    {
                        "name": f"{site}_root{len(root)}_pool{pool_size}",
                        "root_hex": root.hex(),
                        "namespace": MULTIBYTE,
                        "site": site,
                        "code": code,
                        "positions": [str(p) for p in POSITIONS],
                        "pool_size": pool_size,
                        "expected_index": [int(i) for i in indices],
                    }
                )
    return out


def _error_cases() -> list[dict[str, Any]]:
    specs = [
        ("root_wrong_length_16", bytes(16), "pool.city", 1000),
        ("root_wrong_length_0", b"", "pool.city", 1000),
        ("namespace_empty", ROOT32, "", 1000),
        ("pool_size_zero", ROOT32, "pool.city", 0),
        ("pool_size_negative", ROOT32, "pool.city", -5),
        ("pool_size_above_max", ROOT32, "pool.city", 2**56 + 1),
        # The pool-size check runs first, as in derive_index.
        ("pool_invalid_beats_root", bytes(16), "pool.city", 0),
    ]
    out: list[dict[str, Any]] = []
    for name, root, namespace, pool_size in specs:
        try:
            derive_positional_indices(
                root,
                namespace,
                site="faker_nondeterministic",
                positions=np.zeros(1, dtype=np.uint64),
                pool_size=pool_size,
            )
        except DeterminismError as exc:
            code = exc.code
        else:  # pragma: no cover - a missing refusal is a contract regression
            raise AssertionError(f"{name}: expected a DeterminismError")
        out.append(
            {
                "name": name,
                "root_hex": root.hex(),
                "namespace": namespace,
                "pool_size": pool_size,
                "expected_error_code": code,
            }
        )
    return out


def main() -> None:
    fixture = {
        "tag": POSITIONAL_PRF_TAG,
        "sites": dict(POSITIONAL_SITES),
        "key_cases": _key_cases(),
        "index_cases": _index_cases(),
        "error_cases": _error_cases(),
    }
    path = Path(__file__).parent / "positional_prf_kat.json"
    path.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
