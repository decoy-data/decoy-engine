"""The keyed order of the hosts of one kept prefix, and the step to the next host.

A host part of `bits` bits has `N = 2**bits` hosts. `E` is a keyed bijection of them onto
`0 .. N - 1`, and the host written for `x` is `E^-1((E(x) + 1) mod N)`: the next host in the keyed
order, the last followed by the first. `E` is chosen by `bits` alone:

- 20 bits or more: FF1 over the host bits (NIST SP 800-38G, radix 2), the scope of the prefix in
  the tweak. NIST SP 800-38G Rev. 1 (second public draft) requires `radix**minlen >= 1_000_000`.
- fewer: the rank of the host's AES-256 block weight (Black and Rogaway, "Ciphers with Arbitrary
  Finite Domains", 2002, Method 1, the prefix cipher for a small domain).

The two sources cover `E`. The step `x -> E^-1((E(x) + 1) mod N)` is this module's own
composition over that permutation: it is a bijection because `E`, adding 1 modulo `N` and `E^-1`
are bijections, and it has no fixed point for `N >= 2` because `E(x) + 1` is not `E(x)` modulo `N`
and `E^-1` is injective.

Callers derive the keys. Nothing here derives one or holds one between calls.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from decoy_engine.determinism._block_weights import aes_block_weights
from decoy_engine.transforms.fpe import (
    FF1_TWEAK_SCOPE_IP_PREFIX,
    build_ff1_tweak,
    fpe_decrypt_value,
    fpe_encrypt_value,
)

__all__ = ["ff1_next", "scope_bytes", "table_next", "uses_ff1"]

_FF1_MIN_BITS = 20  # the smallest radix-2 domain of 1 000 000 or more


def uses_ff1(bits: int) -> bool:
    """Whether a host part of `bits` bits takes `ff1_next`; a shorter one takes `table_next`."""
    return bits >= _FF1_MIN_BITS


def scope_bytes(family: int, keep: int, prefix: int) -> bytes:
    """`family || keep || prefix`: what separates one kept prefix's order from another's.

    `prefix` is the kept bits as a number. It is written in `ceil(keep / 8)` bytes, big-endian,
    from the top bit, the unused low bits zero.
    """
    length = (keep + 7) // 8
    return bytes([family, keep]) + (prefix << (8 * length - keep)).to_bytes(length, "big")


def ff1_next(key: bytes, scope: bytes, bits: int, hosts: Sequence[int]) -> list[int]:
    """The next host of each host, `E` being FF1 over the `bits` host bits."""
    try:
        tweak = build_ff1_tweak(FF1_TWEAK_SCOPE_IP_PREFIX, scope.hex())
        count = 1 << bits
        successors = []
        for host in hosts:
            rank = int(fpe_encrypt_value(f"{host:0{bits}b}", key, "01", tweak, keep_bin=None), 2)
            after = f"{(rank + 1) % count:0{bits}b}"
            successors.append(int(fpe_decrypt_value(after, key, "01", tweak, keep_bin=None), 2))
        return successors
    except BaseException:
        del key  # a traceback keeps this frame: the key must not be among its locals
        raise


def table_next(key: bytes, bits: int, hosts: Sequence[int]) -> list[int]:
    """The next host of each host, `E` being the rank of the host's block weight.

    Few hosts are looked up one by one; more are read from the sorted order of the whole prefix.
    The choice changes the cost and never the result.
    """
    try:
        count = 1 << bits
        weights = aes_block_weights(key, count)
        if len(hosts) <= min(count // 64, 128):
            found = _direct(weights, hosts)
            if found is not None:
                return found
        successors = _successor_table(weights)
        return [int(successors[host]) for host in hosts]
    except BaseException:
        del key
        raise


def _direct(weights: np.ndarray, hosts: Sequence[int]) -> list[int] | None:
    """The host with the next larger weight, by the first 64 bits, one pass set per host.

    `None` when two weights that have to be told apart are equal in those bits.
    """
    high = weights[:, 0].astype(np.uint64)
    top = np.uint64(np.iinfo(np.uint64).max)
    found = []
    for host in hosts:
        # The distance above this host's weight, less one, modulo 2**64: the host itself wraps
        # to `top`, and the next larger weight is the smallest distance.
        distance = high - high[host] - np.uint64(1)
        nearest = int(distance.argmin())
        if np.count_nonzero(distance == top) != 1:
            return None
        if np.count_nonzero(distance == distance[nearest]) != 1:
            return None
        found.append(nearest)
    return found


def _successor_table(weights: np.ndarray) -> np.ndarray:
    """The next host of every host, by all 128 bits of the weights."""
    order = np.lexsort((weights[:, 1], weights[:, 0]))
    successors = np.empty(len(order), dtype=np.uint32)
    successors[order] = np.roll(order, -1)
    return successors
