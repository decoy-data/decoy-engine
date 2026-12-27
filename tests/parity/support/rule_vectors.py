"""Approved rule vectors: literal inputs and outputs a route must reproduce.

GROUP-KEY: a null group_by value gets a null key (decided 2026-12-02); real
"<NA>", "None" and "nan" strings keep their own keys. The keys were recorded once with
`~/scratch/group-key-null/record_vector.py` (column `k`, length 16, no prefix, the native
test mask key from `tests/native/_chunked_entry_support.py`) and reviewed against the scalar
formula `derive(root, "group_key/k", str(value).encode())[:8].hex()`. Recorded again 2026-12-26
from the full-frame route, with `root` the `group_key` strategy root of that mask key
(KEY-LABEL-SEPARATION).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GroupKeyVector:
    inputs: tuple[str | None, ...]
    keys: tuple[str | None, ...]


GROUP_KEY_NULL = GroupKeyVector(
    inputs=(None, "<NA>", "None", "nan"),
    keys=(None, "ea37609940e5b689", "128df76f1aaf4626", "9f8a5895a9c2df8d"),
)
