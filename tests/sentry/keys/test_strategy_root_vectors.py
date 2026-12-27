"""Every strategy root against RFC 5869 computed with `hmac` and `hashlib` alone.

The expected side takes the salt and each label from the literals below, never from the product's
HKDF or label table, so the tests that use `strategy_root` as their reference rest on this one.
"""

from __future__ import annotations

import hashlib
import hmac

from decoy_engine.determinism import ROOT_STRATEGIES, STRATEGY_NAMES, strategy_root

_MASK_ROOT = bytes(range(32))
_SALT = b"decoy-engine/strategy-root/v1"


def _rfc5869_32(ikm: bytes, info: bytes) -> bytes:
    """Extract, then the first expand block: 32 bytes of HKDF-SHA256."""
    prk = hmac.new(_SALT, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


def _info(name: str) -> bytes:
    return f"mask-strategy/{name.strip('<>')}/v1".encode("ascii")


def test_every_own_root_is_rfc5869_of_the_mask_root() -> None:
    own = sorted(STRATEGY_NAMES - ROOT_STRATEGIES)
    assert own
    for name in own:
        assert strategy_root(_MASK_ROOT, name) == _rfc5869_32(_MASK_ROOT, _info(name)), name
    assert len({strategy_root(_MASK_ROOT, name) for name in own}) == len(own)


def test_the_fpe_root_of_a_fixed_key_is_pinned() -> None:
    assert strategy_root(_MASK_ROOT, "fpe").hex() == (
        "0d2d77b77d3975205141965a0defa807a68c16d776f38fc95ef4aca20309fd53"
    )
