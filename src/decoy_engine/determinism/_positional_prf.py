"""Positional PRF: a keyed index draw from a row number (NATIVE-THREADS-DEFAULT S2a).

    K     = HKDF-SHA256(salt = b"decoy-engine/positional-prf/v1", ikm = root,
                        info = u32_be(len(ns_utf8)) || ns_utf8, L = 32)
    block = u64_be(code) || u64_be(position)                      # one 16-byte AES block
    index = u64_be(AES-256-ECB_K(block)[0:8]) mod pool_size

The reference for the compiled kernel that S2b adds. Nothing in a run calls it yet.

Sources: AES-256 as a pseudorandom permutation on one block per input (FIPS 197; each block is
independent, so ECB mode is a plain batch of block encryptions and no chaining or counter state is
shared between rows). Under the PRP/PRF switching lemma the gap to a random function is
q^2 / 2^129 for q draws. HKDF-SHA256 is RFC 5869, through `_hkdf.py` (PyCA `cryptography`). The
cipher is PyCA's `Cipher(algorithms.AES, modes.ECB)`. The salt differs from the HMAC envelope's
(`_derive.py`) and `info` is length-prefixed, so a key here never equals an HMAC key and
`("ab",)` never frames like `("a",)` plus more bytes.

`code` names the draw site and comes from `POSITIONAL_SITES`, never from a string at run time.
Errors carry a code and no root, key or position, and the frames a traceback keeps have dropped
the root.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType

import numpy as np
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from decoy_engine import reasons
from decoy_engine.determinism._derive import DeterminismError, check_pool_size
from decoy_engine.determinism._hkdf import hkdf_sha256

POSITIONAL_PRF_TAG = "positional-prf/v1"
_SALT = b"decoy-engine/positional-prf/v1"
_ROOT_LENGTHS = (8, 32)

# Site codes are part of the draw: moving one changes every index of that site.
POSITIONAL_SITES = MappingProxyType(
    {
        "faker_nondeterministic": 1,
        "categorical_nondeterministic": 2,
        "faker_computed_position": 3,
    }
)


def positional_prf_key(root: bytes, namespace: str) -> bytes:
    """The 32-byte AES key for one (root, namespace). Refuses what `derive` refuses."""
    try:
        if len(root) not in _ROOT_LENGTHS:
            raise DeterminismError(
                code=reasons.runtime.SEED_WRONG_LENGTH,
                message="root must be 8 (job_seed) or 32 (mask_key) bytes",
            )
        if not namespace:
            raise DeterminismError(
                code=reasons.runtime.NAMESPACE_EMPTY, message="namespace must be non-empty"
            )
        ns = namespace.encode("utf-8")
        info = len(ns).to_bytes(4, "big") + ns
        return hkdf_sha256(ikm=root, salt=_SALT, info=info, length=32)
    except BaseException:
        del root  # a traceback keeps this frame: the root must not be among its locals
        raise


@dataclass(frozen=True)
class PositionalPrfContext:
    """The key for one (root, namespace), built once per batch."""

    _key: bytes = field(repr=False)

    @classmethod
    def for_namespace(cls, root: bytes, namespace: str) -> PositionalPrfContext:
        try:
            return cls(_key=positional_prf_key(root, namespace))
        except BaseException:
            del root
            raise

    def indices(self, site: str, positions: np.ndarray, *, pool_size: int) -> np.ndarray:
        """`uint64` indices in `[0, pool_size)`, one per entry of the `uint64` `positions`."""
        check_pool_size(pool_size)
        code = _site_code(site)
        if positions.dtype != np.uint64 or positions.ndim != 1:
            raise TypeError("positions must be a one-dimensional uint64 array")
        blocks = np.empty((positions.shape[0], 2), dtype=">u8")
        blocks[:, 0] = code
        blocks[:, 1] = positions
        encryptor = Cipher(algorithms.AES(self._key), modes.ECB()).encryptor()  # noqa: S305
        cipher = np.frombuffer(encryptor.update(blocks.tobytes()), dtype=">u8").reshape(-1, 2)
        return cipher[:, 0].astype(np.uint64) % np.uint64(pool_size)


def derive_positional_indices(
    root: bytes, namespace: str, *, site: str, positions: np.ndarray, pool_size: int
) -> np.ndarray:
    """One-shot form of `PositionalPrfContext.for_namespace(...).indices(...)`.

    The pool size is checked first, as `derive_index` does, so an invalid size wins over a bad root.
    """
    try:
        check_pool_size(pool_size)
        context = PositionalPrfContext.for_namespace(root, namespace)
        return context.indices(site, positions, pool_size=pool_size)
    except BaseException:
        del root
        raise


def _site_code(site: str) -> int:
    try:
        return POSITIONAL_SITES[site]
    except KeyError:
        raise ValueError("unknown positional site") from None
