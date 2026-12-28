"""The shipped and documented strategy options are ones the plan check accepts."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan.checks._option_keys import check_strategy_options
from decoy_engine.plan.column_access import config_declarations, resolve_provider_bindings
from decoy_engine.profiling.recommendations import DETECTOR_DESCRIPTORS
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.transforms.date_shift import (
    bounds_only,
    shift_window_problem,
    window_days_problem,
)
from decoy_engine.transforms.option_lists import STRATEGY_OPTION_KEYS

_ROOT = Path(__file__).resolve().parents[3]
_STRATEGIES = ("date_shift", "text_mask", "windowed_date")


def _entries(node: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    if isinstance(node, dict):
        name = node.get("strategy", node.get("mask"))
        if isinstance(name, str):
            yield name, node.get("provider_config", node.get("params")) or {}
        for value in node.values():
            yield from _entries(value)
    elif isinstance(node, list):
        for value in node:
            yield from _entries(value)


def _documented() -> Iterator[Any]:
    for path in sorted((_ROOT / "docs").glob("*.md")):  # the user pages, not plans or records
        for block in re.findall(r"^```yaml\n(.*?)^```", path.read_text("utf-8"), re.M | re.S):
            try:
                yield from _entries(yaml.safe_load(block))
            except yaml.YAMLError:
                continue


def _shipped() -> Iterator[tuple[str, dict[str, Any]]]:
    files = [
        *sorted((_ROOT / "examples").glob("*.yaml")),
        *sorted((_ROOT / "src/decoy_engine/disguises").glob("*.yaml")),
        *sorted((_ROOT / "testflight/jobs").glob("*/manifest.yaml")),
    ]
    for path in files:
        yield from _entries(yaml.safe_load(path.read_text("utf-8")))
    yield from _documented()
    for descriptor in DETECTOR_DESCRIPTORS.values():
        if descriptor.default is not None:
            yield descriptor.default[0], dict(descriptor.default[1])


def _problem(strategy: str, cfg: dict[str, Any]) -> str | None:
    if strategy == "windowed_date":
        return window_days_problem(cfg, own=None)
    return shift_window_problem(bounds_only(cfg) if strategy == "text_mask" else cfg)


def test_every_shipped_day_bound_satisfies_the_rule() -> None:
    entries = [(name, cfg) for name, cfg in _shipped() if name in _STRATEGIES]
    assert {"date_shift"} <= {name for name, _ in entries}
    assert [(name, cfg) for name, cfg in entries if _problem(name, cfg) is not None] == []


@pytest.mark.parametrize("cfg", [{"jitter_days": 0}, {"max_days": "7"}])
def test_the_harvest_judges_a_refused_value(cfg: dict[str, Any]) -> None:
    assert _problem("date_shift", cfg) is not None


def _judge(strategy: str, cfg: dict[str, Any]) -> None:
    """`check_strategy_options` on one column with these options, beside each column they name."""
    options = {k: v for k, v in cfg.items() if k != "provider"}
    column = {"name": "c", "strategy": strategy, "provider_config": options}
    if "provider" in cfg:
        column["provider"] = cfg["provider"]
    named = [{"name": v, "strategy": "passthrough"} for k, v in cfg.items() if k == "key_by"]
    config = {"tables": [{"name": "t", "columns": [column, *named]}]}
    registry = get_default_registry()
    bindings = resolve_provider_bindings(config_declarations(config), registry)
    check_strategy_options(config, bindings, registry)


def test_every_shipped_and_documented_option_is_accepted() -> None:
    entries = [(n, c) for n, c in _shipped() if n in STRATEGY_OPTION_KEYS and n != "nested" and c]
    assert {"geo_generalize", "code_set", "joint_mask", "fpe"} <= {name for name, _ in entries}
    refused = []
    for name, cfg in entries:
        try:
            _judge(name, cfg)
        except PlanCompileError as exc:
            refused.append((name, cfg, str(exc)))
    assert refused == []


def test_every_option_a_wizard_offers_is_accepted() -> None:
    for name, handler in SCALAR_HANDLERS.items():
        if name in ("nested", "faker") or not handler.offer_in_wizard:
            continue
        offered = [o for o in handler.wizard_options if o.location == "provider_config"]
        _judge(name, {o.name: o.example for o in offered})


def test_the_harvest_judges_an_option_value() -> None:
    with pytest.raises(PlanCompileError):
        _judge("truncate", {"length": 2, "from_end": "no"})
