"""AES block weights: one AES-256 block per index of a small domain.

    weight_i = AES-256-ECB_K(u64_be(0) || u64_be(i))     for i in 0 .. count - 1

AES is a permutation of blocks, so the `count` weights are distinct.

Sources: AES-256 as a pseudorandom permutation on one block per input (FIPS 197; each block is
independent, so ECB mode is a plain batch of block encryptions and no chaining or counter state is
shared between indices). The cipher is PyCA's `Cipher(algorithms.AES, modes.ECB)`. Ordering a
domain by these weights is the prefix cipher of Black and Rogaway, "Ciphers with Arbitrary Finite
Domains" (2002), Method 1.
"""

from __future__ import annotations

import numpy as np
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_KEY_BYTES = 32


def aes_block_weights(key: bytes, count: int) -> np.ndarray:
    """The `(count, 2)` big-endian 64-bit words of the blocks of the indices `0 .. count - 1`."""
    try:
        if len(key) != _KEY_BYTES:
            raise ValueError("the block weight key must be 32 bytes (AES-256)")
        blocks = np.zeros((count, 2), dtype=">u8")
        blocks[:, 1] = np.arange(count, dtype=np.uint64)
        encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # noqa: S305
        return np.frombuffer(encryptor.update(blocks.tobytes()), dtype=">u8").reshape(count, 2)
    except BaseException:
        del key  # a traceback keeps this frame: the key must not be among its locals
        raise
