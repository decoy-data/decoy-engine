"""T1, T1b, T1c, T1d and the `_host_order` cells of T15: the keyed order of a prefix's hosts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from decoy_engine.determinism._block_weights import aes_block_weights
from decoy_engine.determinism._derive import derive
from decoy_engine.execution._strategies._ip_prefix import _host_order as order

_MASK_KEY = bytes(range(32))
_TABLE_LABEL = b"\xff" + b"ip-prefix-table/v1"
_FF1_BITS = [20, 24, 32, 64, 80, 128]
_TABLE_BITS = range(8, 20)


def _table_key(scope: bytes, namespace: str = "ns") -> bytes:
    return derive(_MASK_KEY, namespace, _TABLE_LABEL + scope)


def _ff1_key(namespace: str = "ns") -> bytes:
    return derive(_MASK_KEY, namespace, b"\xff" + b"ip-prefix-key/v1")


def _limit(bits: int) -> int:
    return min((1 << bits) // 64, 128)


def _sample(bits: int, size: int) -> list[int]:
    rng = np.random.default_rng(bits)
    return rng.choice(1 << bits, size=size, replace=False).tolist()


def _spy(monkeypatch: pytest.MonkeyPatch, name: str) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    real: Callable[..., Any] = getattr(order, name)

    def record(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(order, name, record)
    return calls


# --- scope ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("family", "keep", "prefix", "expected"),
    [
        (4, 0, 0, "0400"),
        (4, 13, 0x0A000000 >> 19, "040d0a00"),
        (4, 16, 0x0A00, "04100a00"),
        (4, 24, 0xC63364, "0418c63364"),
        (6, 1, 1, "060180"),
        (6, 64, 0x20010DB8_00120000, "064020010db800120000"),
    ],
)
def test_the_scope_bytes(family: int, keep: int, prefix: int, expected: str) -> None:
    assert order.scope_bytes(family, keep, prefix).hex() == expected


def test_two_keep_lengths_give_one_prefix_different_weights() -> None:
    prefix_13, prefix_16 = 0x0A000000 >> 19, 0x0A000000 >> 16
    short, long = order.scope_bytes(4, 13, prefix_13), order.scope_bytes(4, 16, prefix_16)
    assert short[2:] == long[2:] == b"\x0a\x00"
    weights = [aes_block_weights(_table_key(s), 1 << 16) for s in (short, long)]
    assert (weights[0] != weights[1]).any(axis=1).all()


def test_the_block_weights_are_aes_of_the_index_and_distinct() -> None:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key = _table_key(b"x")
    weights = aes_block_weights(key, 512)
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # noqa: S305
    blocks = b"".join(i.to_bytes(16, "big") for i in range(512))
    assert weights.astype(">u8").tobytes() == encryptor.update(blocks)
    assert len({tuple(row) for row in weights.tolist()}) == 512


def test_a_key_of_another_size_is_refused() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        aes_block_weights(b"\0" * 16, 4)


# --- T1: the host map -------------------------------------------------------------------


@pytest.mark.parametrize("bits", _TABLE_BITS)
def test_the_table_map_is_one_cycle_through_every_host(bits: int) -> None:
    count = 1 << bits
    successors = order.table_next(_table_key(bytes([bits])), bits, range(count))
    assert sorted(successors) == list(range(count))
    seen, host = 0, 0
    while True:
        host, seen = successors[host], seen + 1
        if host == 0:
            break
    assert seen == count  # one cycle, so no host maps to itself


@pytest.mark.parametrize("bits", _FF1_BITS)
@seed(20261226)
@settings(max_examples=20, deadline=None, database=None)
@given(data=st.data())
def test_the_ff1_map_keeps_in_range_has_no_fixed_point_and_no_collision(
    bits: int, data: st.DataObject
) -> None:
    hosts = data.draw(
        st.lists(st.integers(0, (1 << bits) - 1), min_size=1, max_size=8, unique=True)
    )
    successors = order.ff1_next(_ff1_key(), order.scope_bytes(6, 0, 0), bits, hosts)
    assert all(0 <= s < 1 << bits for s in successors)
    assert all(s != h for s, h in zip(successors, hosts, strict=True))
    assert len(set(successors)) == len(hosts)


def test_the_ff1_map_is_the_next_rank() -> None:
    bits, key, scope = 20, _ff1_key(), order.scope_bytes(4, 12, 0xC63)
    first = order.ff1_next(key, scope, bits, [5])
    chain = [5, *first]
    for _ in range(3):
        chain += order.ff1_next(key, scope, bits, [chain[-1]])
    tweak = order.build_ff1_tweak(order.FF1_TWEAK_SCOPE_IP_PREFIX, scope.hex())
    ranks = [int(order.fpe_encrypt_value(f"{h:020b}", key, "01", tweak), 2) for h in chain]
    assert [(r - ranks[0]) % (1 << bits) for r in ranks] == [0, 1, 2, 3, 4]


def _agreement(a: list[int], b: list[int]) -> int:
    return sum(x == y for x, y in zip(a, b, strict=True))


@pytest.mark.parametrize("bits", [8, 16])
def test_two_prefixes_and_two_namespaces_give_unrelated_table_orders(bits: int) -> None:
    hosts = range(1 << bits)
    scope, other = order.scope_bytes(4, 32 - bits, 1), order.scope_bytes(4, 32 - bits, 2)
    base = order.table_next(_table_key(scope), bits, hosts)
    assert _agreement(base, order.table_next(_table_key(other), bits, hosts)) < 10
    assert _agreement(base, order.table_next(_table_key(scope, "ns2"), bits, hosts)) < 10


def test_two_scopes_and_two_namespaces_give_unrelated_ff1_orders() -> None:
    hosts = list(range(64))
    scope, other = order.scope_bytes(4, 8, 1), order.scope_bytes(4, 8, 2)
    base = order.ff1_next(_ff1_key(), scope, 24, hosts)
    assert _agreement(base, order.ff1_next(_ff1_key(), other, 24, hosts)) == 0
    assert _agreement(base, order.ff1_next(_ff1_key("ns2"), scope, 24, hosts)) == 0


# --- T1b: the boundary ------------------------------------------------------------------


def test_the_boundary_is_twenty_host_bits() -> None:
    assert [b for b in range(8, 129) if order.uses_ff1(b)] == list(range(20, 129))


def test_nineteen_bits_take_weights_and_twenty_take_ff1(monkeypatch: pytest.MonkeyPatch) -> None:
    weights = _spy(monkeypatch, "aes_block_weights")
    encrypt = _spy(monkeypatch, "fpe_encrypt_value")
    order.table_next(_table_key(b"a"), 19, [1])
    assert (len(weights), len(encrypt)) == (1, 0)
    order.ff1_next(_ff1_key(), b"a", 20, [1])
    assert (len(weights), len(encrypt)) == (1, 1)
    assert len(encrypt[0][0]) == 20


def test_every_length_that_takes_ff1_is_in_its_domain() -> None:
    for bits in range(8, 40):
        if order.uses_ff1(bits):
            order.ff1_next(_ff1_key(), b"a", bits, [1])


# --- T1c: only the stated prefix is kept ------------------------------------------------


@pytest.mark.parametrize("keep", [16, 8])
def test_hosts_that_share_more_than_the_prefix_are_placed_apart(keep: int) -> None:
    bits = 32 - keep
    rng = np.random.default_rng(keep)
    # Pairs inside one /28: they share every host bit but the last four.
    blocks = rng.choice(1 << (bits - 4), size=2000, replace=False).tolist()
    pairs = [(b << 4 | 3, b << 4 | 12) for b in blocks]
    hosts = [h for pair in pairs for h in pair]
    scope = order.scope_bytes(4, keep, 1)
    if order.uses_ff1(bits):
        out = order.ff1_next(_ff1_key(), scope, bits, hosts)
    else:
        out = order.table_next(_table_key(scope), bits, hosts)
    shared = [bits - (a ^ b).bit_length() for a, b in zip(out[::2], out[1::2], strict=True)]
    assert sum(shared) / len(shared) < 2


# --- T1d: the direct way and the table agree --------------------------------------------


@pytest.mark.parametrize("bits", _TABLE_BITS)
def test_the_direct_way_and_the_table_agree(bits: int) -> None:
    weights = aes_block_weights(_table_key(bytes([bits])), 1 << bits)
    table = order._successor_table(weights)
    last = int(np.lexsort((weights[:, 1], weights[:, 0]))[-1])
    hosts = list(range(1 << bits)) if bits <= 12 else [*_sample(bits, 2000), last]
    assert order._direct(weights, hosts) == [int(table[h]) for h in hosts]


@pytest.mark.parametrize("bits", _TABLE_BITS)
def test_direct_way_equals_sorted_table_on_both_sides_of_the_switch_point(bits: int) -> None:
    """Keep 24 to 13: `table_next` gives the sorted table's hosts at the limit and above it."""
    key = _table_key(order.scope_bytes(4, 32 - bits, 7))
    table = order._successor_table(aes_block_weights(key, 1 << bits))
    hosts = _sample(bits, _limit(bits) + 1)
    at_limit = order.table_next(key, bits, hosts[:-1])
    above = order.table_next(key, bits, hosts)
    assert at_limit == [int(table[h]) for h in hosts[:-1]]
    assert above == [int(table[h]) for h in hosts]


def _built(high: dict[int, int], low: dict[int, int]) -> np.ndarray:
    """256 distinct weights: host `h` has the first half `1000 * (h + 1)` unless named."""
    weights = np.zeros((256, 2), dtype=np.uint64)
    weights[:, 0] = np.arange(1, 257, dtype=np.uint64) * 1000
    for host, value in high.items():
        weights[host, 0] = value
    for host, value in low.items():
        weights[host, 1] = value
    return weights


# (queried host, first halves, second halves, the host the full 128 bits give)
TIES = {
    "the queried host ties with another": (10, {200: 11_000}, {200: 1}, 200),
    "two candidates tie for the next weight": (10, {201: 12_000}, {11: 2, 201: 1}, 201),
    "the two smallest tie at the wrap-around": (255, {1: 1000}, {0: 2, 1: 1}, 1),
}


@pytest.mark.parametrize("name", TIES)
def test_a_tie_that_matters_takes_the_table(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    host, high, low, expected = TIES[name]
    weights = _built(high, low)
    monkeypatch.setattr(order, "aes_block_weights", lambda key, count: weights)
    assert order._direct(weights, [host]) is None
    assert order.table_next(b"k" * 32, 8, [host]) == [expected]


def test_a_tie_that_does_not_matter_leaves_the_direct_answer() -> None:
    weights = _built({200: 100_000}, {200: 1})  # ties with host 99, far from host 10
    assert order._direct(weights, [10]) == [11]


def test_the_wrap_around_is_the_smallest_weight() -> None:
    assert order._direct(_built({}, {}), [255, 0]) == [0, 1]


def test_the_comparison_is_unsigned() -> None:
    weights = _built({10: 2**63 - 1, 20: 2**63, 30: 2**64 - 1}, {})
    assert order._direct(weights, [10, 20, 30]) == [20, 30, 0]


# --- T15: work counts -------------------------------------------------------------------


@pytest.mark.parametrize("bits", [8, 13, 16])
def test_one_weights_call_and_a_sort_only_above_the_limit(
    bits: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    weights = _spy(monkeypatch, "aes_block_weights")
    sorts = _spy(monkeypatch, "_successor_table")
    key, hosts = _table_key(b"w"), _sample(bits, _limit(bits) + 1)
    order.table_next(key, bits, hosts[:-1])
    assert (len(weights), len(sorts)) == (1, 0)
    order.table_next(key, bits, hosts)
    assert (len(weights), len(sorts)) == (2, 1)


def test_ff1_runs_twice_per_host(monkeypatch: pytest.MonkeyPatch) -> None:
    encrypt = _spy(monkeypatch, "fpe_encrypt_value")
    decrypt = _spy(monkeypatch, "fpe_decrypt_value")
    order.ff1_next(_ff1_key(), b"w", 24, [1, 2, 3])
    assert (len(encrypt), len(decrypt)) == (3, 3)
