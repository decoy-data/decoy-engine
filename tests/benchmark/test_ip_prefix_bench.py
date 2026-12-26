"""Informational cost of `ip_prefix` per distinct address. No threshold is asserted.

The budget is 2 ms per distinct address of 100 000 addresses spread evenly over the IPv4 space
in one frame. Each case is a tenth of that: 100 000 rows holding 10 000 distinct addresses spread
over a tenth of the space, so a prefix holds as many addresses as in the whole workload.

    pytest tests/benchmark/test_ip_prefix_bench.py -m benchmark -s
"""

from __future__ import annotations

import ipaddress
import time

import pytest

from tests.unit.ip_prefix import _run as r

pytestmark = pytest.mark.benchmark

DISTINCT = 10_000


@pytest.mark.parametrize(("family", "keep"), [(4, 24), (4, 16), (4, 13), (4, 8), (6, 64)], ids=str)
def test_cost_per_distinct_address(family: int, keep: int) -> None:
    width = 32 if family == 4 else 128
    address = ipaddress.IPv4Address if family == 4 else ipaddress.IPv6Address
    cells = [str(address(i * ((1 << width) // (DISTINCT * 10)))) for i in range(DISTINCT)]
    keeps = {"keep_bits_v4": keep if family == 4 else 16, "keep_bits_v6": 64}
    frame = cells * 10
    r.run_column(frame, keeps)
    taken = []
    for _ in range(3):
        start = time.perf_counter()
        r.run_column(frame, keeps)
        taken.append((time.perf_counter() - start) * 1000 / DISTINCT)
    taken.sort()
    print(f"\nIPv{family} keep {keep}: median {taken[1]:.3f} ms, largest {taken[-1]:.3f} ms")
