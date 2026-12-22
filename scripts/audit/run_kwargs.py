"""Audit boundary adapter for `run_pipeline` call kwargs (stub, red first)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def normalize_run_kwargs(raw: Mapping[str, Any]) -> dict[str, Any]:
    return dict(raw)


def oracle_run_kwargs(call_kwargs: Mapping[str, Any]) -> dict[str, Any]:
    return dict(call_kwargs)
