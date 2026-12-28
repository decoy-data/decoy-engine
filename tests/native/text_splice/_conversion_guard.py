"""Counts Python list conversions of Arrow data, for the AT-9 guard on both strategies."""

from __future__ import annotations

import sys
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native._text_redact_kernel import companion_compat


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


def watch_list_arrays(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Record the length of every Python list handed to `pa.array` (a list-backed rebuild)."""
    # The known-answer check of a companion builds lists. It runs once per loaded module, so it
    # must be done before the count starts, also after a test that swapped the module.
    companion_compat()
    built: list[int] = []
    real_array = pa.array

    def watching(obj: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(obj, list):
            built.append(len(obj))
        return real_array(obj, *args, **kwargs)

    monkeypatch.setattr(pa, "array", watching)
    return built
