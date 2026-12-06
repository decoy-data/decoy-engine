"""Counts Python list conversions of Arrow data, for the AT-9 guard on both strategies."""

from __future__ import annotations

import sys
from typing import Any


class ListConversions:
    """Counts `to_pylist` calls through the profile hook (pyarrow's classes cannot be patched)."""

    def __init__(self) -> None:
        self.calls = 0

    def __enter__(self) -> ListConversions:
        sys.setprofile(self._hook)
        return self

    def __exit__(self, *_exc: object) -> None:
        sys.setprofile(None)

    def _hook(self, _frame: Any, event: str, arg: Any) -> None:
        if event == "c_call" and getattr(arg, "__name__", "") == "to_pylist":
            self.calls += 1
