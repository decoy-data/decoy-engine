"""Approved rule vectors: literal inputs and outputs a route must reproduce.

GROUP-KEY: a null group_by value gets a null key (owner decision, 2026-12-02); real
"<NA>", "None" and "nan" strings keep their own keys. The keys were recorded once with
`~/scratch/group-key-null/record_vector.py` (column `k`, length 16, no prefix, the native
test mask key from `tests/native/_chunked_entry_support.py`) and reviewed against the scalar
formula `derive(mask_key, "group_key/k", str(value).encode())[:8].hex()`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GroupKeyVector:
    inputs: tuple[str | None, ...]
    keys: tuple[str | None, ...]


GROUP_KEY_NULL = GroupKeyVector(
    inputs=(None, "<NA>", "None", "nan"),
    keys=(None, "c5e7e87aa79ff4ce", "48c35de5fbcb10f5", "88c3cdbc72fcf71d"),
)
