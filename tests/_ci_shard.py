"""Split the suite across CI jobs by test file.

`--ci-shard=I/N` keeps the test files whose path hashes to shard I of N (1-based) and
deselects the rest. Unset or empty keeps everything.
It is a command-line option and not an environment variable on purpose: xdist passes the
controller's arguments to its workers, but a child pytest that a test starts does not inherit
it, so those children still collect their whole target. The hash is of the repo-relative path, so
every xdist worker and every pass (parallel and serial) of one job picks the same files, and the
N jobs together run each file exactly once.
"""

import zlib

SHARD_OPTION = "--ci-shard"


def parse_shard(value: str) -> tuple[int, int] | None:
    """`I/N` as (I, N); None for unset or empty. A malformed value raises ValueError."""
    if not value:
        return None
    head, sep, tail = value.partition("/")
    if not sep or not head.isdecimal() or not tail.isdecimal():
        raise ValueError(f"{SHARD_OPTION} wants I/N, got {value!r}")
    index, count = int(head), int(tail)
    if not 1 <= index <= count:
        raise ValueError(f"{SHARD_OPTION} wants 1 <= I <= N, got {value!r}")
    return index, count


def shard_of(rel_path: str, count: int) -> int:
    """The 1-based shard that owns this repo-relative posix path."""
    return zlib.crc32(rel_path.encode()) % count + 1


def selected(rel_path: str, shard: tuple[int, int] | None) -> bool:
    return shard is None or shard_of(rel_path, shard[1]) == shard[0]
