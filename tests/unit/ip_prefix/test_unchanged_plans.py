"""T9: a config without `ip_prefix` compiles to the plan it compiled to without the rules."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import (
    compile_plan,
    pipeline_config_hash,
    plan_to_yaml,
    run_config_only_checks,
)
from decoy_engine.profile import Profile

_EMPTY = Profile(
    schema_version=1,
    tables=(),
    relationships=(),
    profiled_at=datetime(2026, 1, 1),
    decoy_engine_version="0.1.0",
)


def _col(name: str, strategy: str, **kw: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **kw}


def _files(*names: str) -> dict[str, Any]:
    return {x: {"type": "file", "format": "csv", "path": "/dev/null"} for x in names}


CONFIGS: dict[str, dict[str, Any]] = {
    "addresses": {
        "sources": _files("sessions"),
        "tables": [
            {
                "name": "sessions",
                "columns": [
                    _col("client_ip", "hash", namespace="client_ip"),
                    _col("server_ip", "redact"),
                    _col("id", "passthrough"),
                ],
            }
        ],
    },
    "related": {
        "sources": _files("p", "c"),
        "tables": [
            {"name": "p", "columns": [_col("ip", "hash", namespace="ns")]},
            {"name": "c", "columns": [_col("ip", "hash", namespace="ns")]},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["ip"]},
                "children": [{"table": "c", "columns": ["ip"]}],
                "orphan_policy": "remap",
            }
        ],
    },
}

# (checks run by `run_config_only_checks`, checks_passed, plan digest, config hash), captured
# from a compile without the `ip_prefix` rules.
_PINNED: dict[str, tuple[str, str, str, str]] = {
    "addresses": (
        "bdca230bea85daf02ca400689116c710985d8671a2e6f6223aa69853ba77a350",
        "4d575398ac02d0c7072b2660f348da9535404d867d4d869633a60560a9930d45",
        "b29d3661db1672be1d99808f61d4a815933dcde212f5a2cba49b53e1ac653e0d",
        "69f7abd9ed97149465bc6b9c767c14681a0bdefc8d18c688c02203ba46bac85c",
    ),
    "related": (
        "bdca230bea85daf02ca400689116c710985d8671a2e6f6223aa69853ba77a350",
        "4d575398ac02d0c7072b2660f348da9535404d867d4d869633a60560a9930d45",
        "e76a332218a524854168c1e78f4f3ad1e49bdd5cb34622ca0271746e79018e60",
        "4f727e1a9ca8079e91708f0eae60944710b7a8b8129d1b3449d492c566de131e",
    ),
}


def _facts(config: dict[str, Any]) -> tuple[str, str, str, str]:
    plan = compile_plan(config, _EMPTY, decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert plan.plan_compile.checks_skipped == ()
    assert plan.plan_compile.warnings == ()
    return (
        hashlib.sha256(" ".join(run_config_only_checks(config)).encode()).hexdigest(),
        hashlib.sha256(" ".join(plan.plan_compile.checks_passed).encode()).hexdigest(),
        hashlib.sha256(plan_to_yaml(plan).encode()).hexdigest(),
        pipeline_config_hash(config),
    )


@pytest.mark.parametrize("name", sorted(CONFIGS))
def test_the_compiled_plan_of_another_config_does_not_move(name: str) -> None:
    assert _facts(CONFIGS[name]) == _PINNED[name]
