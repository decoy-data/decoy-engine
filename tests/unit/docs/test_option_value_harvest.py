"""The shipped and documented day-bound settings satisfy the day-bound rule."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from decoy_engine.profiling.recommendations import DETECTOR_DESCRIPTORS
from decoy_engine.transforms.date_shift import (
    bounds_only,
    shift_window_problem,
    window_days_problem,
)

_ROOT = Path(__file__).resolve().parents[3]
_STRATEGIES = ("date_shift", "text_mask", "windowed_date")


def _entries(node: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    if isinstance(node, dict):
        name = node.get("strategy", node.get("mask"))
        if isinstance(name, str) and name in _STRATEGIES:
            yield name, node.get("provider_config", node.get("params")) or {}
        for value in node.values():
            yield from _entries(value)
    elif isinstance(node, list):
        for value in node:
            yield from _entries(value)


def _documented() -> Iterator[Any]:
    for path in sorted((_ROOT / "docs").glob("*.md")):
        for block in re.findall(r"^```yaml\n(.*?)^```", path.read_text("utf-8"), re.M | re.S):
            try:
                yield from _entries(yaml.safe_load(block))
            except yaml.YAMLError:
                continue


def _shipped() -> Iterator[tuple[str, dict[str, Any]]]:
    files = [
        *sorted((_ROOT / "src/decoy_engine/disguises").glob("*.yaml")),
        *sorted((_ROOT / "testflight/jobs").glob("*/manifest.yaml")),
    ]
    for path in files:
        yield from _entries(yaml.safe_load(path.read_text("utf-8")))
    yield from _documented()
    for descriptor in DETECTOR_DESCRIPTORS.values():
        if descriptor.default is not None and descriptor.default[0] in _STRATEGIES:
            yield descriptor.default[0], dict(descriptor.default[1])


def _problem(strategy: str, cfg: dict[str, Any]) -> str | None:
    if strategy == "windowed_date":
        return window_days_problem(cfg, own=None)
    return shift_window_problem(bounds_only(cfg) if strategy == "text_mask" else cfg)


def test_every_shipped_day_bound_satisfies_the_rule() -> None:
    entries = list(_shipped())
    assert {"date_shift"} <= {name for name, _ in entries}
    assert [(name, cfg) for name, cfg in entries if _problem(name, cfg) is not None] == []


@pytest.mark.parametrize("cfg", [{"jitter_days": 0}, {"max_days": "7"}])
def test_the_harvest_judges_a_refused_value(cfg: dict[str, Any]) -> None:
    assert _problem("date_shift", cfg) is not None
