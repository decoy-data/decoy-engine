"""Split the suite across CI jobs by test file.

`DECOY_TEST_SHARD=I/N` keeps the test files whose path hashes to shard I of N (1-based) and
deselects the rest. Unset or empty keeps everything. The hash is of the repo-relative path, so
every xdist worker and every pass (parallel and serial) of one job picks the same files, and the
N jobs together run each file exactly once.
"""

import os
import zlib

SHARD_ENV = "DECOY_TEST_SHARD"


def parse_shard(value: str) -> tuple[int, int] | None:
    """`I/N` as (I, N); None for unset or empty. A malformed value raises ValueError."""
    if not value:
        return None
    head, sep, tail = value.partition("/")
    if not sep or not head.isdecimal() or not tail.isdecimal():
        raise ValueError(f"{SHARD_ENV} wants I/N, got {value!r}")
    index, count = int(head), int(tail)
    if not 1 <= index <= count:
        raise ValueError(f"{SHARD_ENV} wants 1 <= I <= N, got {value!r}")
    return index, count


def shard_of(rel_path: str, count: int) -> int:
    """The 1-based shard that owns this repo-relative posix path."""
    return zlib.crc32(rel_path.encode()) % count + 1


def selected(rel_path: str, shard: tuple[int, int] | None) -> bool:
    return shard is None or shard_of(rel_path, shard[1]) == shard[0]


def shard_from_env() -> tuple[int, int] | None:
    return parse_shard(os.environ.get(SHARD_ENV, ""))
