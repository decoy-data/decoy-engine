"""The `path::qualified.function[#n]` call-site reference of a draw-site catalogue entry.

Shared by the catalogue tests under `tests/native` and the value-keyed sentries, so a sentry does
not import a test module for it.
"""

from __future__ import annotations

import re
from typing import NamedTuple

_CALL_SITE = re.compile(r"(?P<path>[\w/]+\.py)::(?P<qual>\w+(?:\.\w+)*)(?:#(?P<n>[1-9]\d*))?\Z")


class CallSite(NamedTuple):
    path: str
    qualified: str
    ordinal: int | None

    @property
    def base(self) -> str:
        return f"{self.path}::{self.qualified}"


def parse_call_site(reference: str) -> CallSite:
    match = _CALL_SITE.match(reference)
    if match is None:
        raise ValueError(f"call site {reference!r} is not path::function[#n]")
    n = match.group("n")
    return CallSite(match.group("path"), match.group("qual"), int(n) if n else None)
