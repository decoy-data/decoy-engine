"""Configs and compile helpers shared by the behavior-version tests (1.1d BV-E1)."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import compile_plan
from decoy_engine.plan._types import Plan
from decoy_engine.profile import Profile

GOLDEN = Path(__file__).parent / "golden"
# The engine version field is producer metadata: golden files fix it so an upgrade does not move them.
FIXED_ENGINE_VERSION = "bv-golden"
# A distinctive value: a refusal must name the key, never echo what was submitted for it.
CANARY = "9.9-bv-canary-TOKEN"


def profile() -> Profile:
    return Profile(
        schema_version=1,
        tables=(),
        relationships=(),
        profiled_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        decoy_engine_version="bv",
    )


def mask_config(root: Path | None = None) -> dict[str, Any]:
    """The mask config. With `root`, its source file exists there, for routes that read it."""
    src, out = "./t.csv", "./out.csv"
    if root is not None:
        (root / "t.csv").write_text("id,ssn,note\n1,111,x\n2,222,y\n", encoding="utf-8")
        src, out = str(root / "t.csv"), str(root / "out.csv")
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": src}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "ssn", "strategy": "hash", "namespace": "ssn_ns"},
                    {"name": "note", "strategy": "redact"},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": out}},
    }


def generate_config() -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 20261016},
        "sources": {},
        "tables": [
            {
                "name": "seq",
                "row_count": 12,
                "generate_columns": [
                    {"name": "plain", "type": "sequence", "start": 1},
                    {
                        "name": "padded",
                        "type": "sequence",
                        "start": 100,
                        "step": 7,
                        "prefix": "INV-",
                        "pad_length": 6,
                    },
                ],
            }
        ],
        "targets": {"seq": {"type": "file", "format": "csv", "path": "./seq.csv"}},
    }


CONFIGS = {"mask": mask_config, "generate": generate_config}


def with_version(config: dict[str, Any], value: object) -> dict[str, Any]:
    out = copy.deepcopy(config)
    out["global_settings"]["behavior_version"] = value
    return out


def compile_raw(config: dict[str, Any]) -> Plan:
    return compile_plan(
        config, profile(), decoy_engine_version=FIXED_ENGINE_VERSION, sources=NO_SOURCES
    )


def output_digests(config: dict[str, Any]) -> dict[str, str]:
    """Digests of the rows a mask run and a generate run produce, for the same input and seed."""
    import hashlib
    import json

    import pyarrow as pa

    from decoy_engine.execution import run_pipeline
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

    table = pa.table({"id": ["1", "2"], "ssn": ["111", "222"], "note": ["x", "y"]})
    result = run_pipeline(
        config,
        sources={"t": table},
        engine_version="bv",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    rows = result.outputs["t"].to_pylist()
    return {"mask": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}
