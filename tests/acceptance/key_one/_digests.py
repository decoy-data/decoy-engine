"""KEY-ONE: output digests recorded before the `faker` default flips (plan section 7).

Each digest is the SHA-256 of the masked rows of one config shape, recorded on engine main
`adf0c1c5e` (E1 and E2 merged, no E3). They prove that a shape did not change when E3 moves the
default of a plain `faker` rule to value-keyed:

- POSITION_K: AT-E6, the plan fixture `K` with `deterministic: false` written out, seed 42.
- UNIQUE: AT-E7a, `cardinality_mode: unique` with no `deterministic` key.
- MATCH, SCALE: AT-E7b, `match_source_cardinality` and `scale_source_cardinality`.
- COMPOSITE, NESTED: AT-E11, a `coherent_with` group and a `nested` rule with a `faker` child.

A digest moves only when the engine draws a different value for the shape. Re-record one only
with a dated reason in the commit, never to make a red test green.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline

POSITION_K = "76ab096d30a4b126532fbe9240ebf7f63fdb7ca9bd75dc92a05994a5215ca2ae"
# Re-recorded 2026-12-16 (MASK-VALUE-KEYED S2): unique, match and scale are keyed one-to-one, so on
# the `people` fixture all three deliver the same rows. Recorded again 2026-12-26
# (KEY-LABEL-SEPARATION): the faker root draws, and the fourth first name is one under which the
# four names take four home slots, which `scale` needs.
UNIQUE = "3616cd647c20cc314dc21b6a567b2d7fd1c9c42b4ebf9659549fbc51e220ff42"
MATCH = UNIQUE
SCALE = UNIQUE
# Re-recorded 2026-12-18 for MASK-VALUE-KEYED S3 (decided 2026-12-11, plan section 14, Q6): the
# group now keys on the whole source tuple from the mask key. The S2 value was d685d504...625e.
# Recorded again 2026-12-26 for the composite root.
COMPOSITE = "8952c3eb930dae4193c56466a3a7156ac731816bff0c80603735130620329b61"
# Re-recorded 2026-12-16 (MASK-VALUE-KEYED S2): a nested faker child is value-keyed. Recorded
# again 2026-12-26 for the faker root.
NESTED = "56b18b4ec1aa5fefd0e4bbc7ab49cba587b107fd2f0679c3f12051e96380626b"

# The plan's shared `people` fixture.
PEOPLE: dict[str, list[Any]] = {
    "id": ["1", "2", "3", "4", "5"],
    "first_name": ["Ann", "Bob", "Ann", "Cy", "Eve"],
    "city": ["Oslo", "Rome", "Oslo", None, "Lima"],
}
COMPOSITE_TABLE: dict[str, list[Any]] = {
    "id": ["1", "2", "3"],
    "first_name": ["Ann", "Bob", "Ann"],
    "last_name": ["Ray", "Fox", "Ray"],
    "email": ["a@x.com", "b@x.com", "a@x.com"],
}
NESTED_TABLE: dict[str, list[Any]] = {
    "id": ["1", "2", "3"],
    "payload": ['{"name": "Ann"}', '{"name": "Bob"}', '{"name": "Ann"}'],
}


def faker_column(name: str, provider: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": "faker", "provider": provider, **extra}


def _passthrough(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "passthrough"}


def position_k_columns() -> list[dict[str, Any]]:
    """AT-E6: the plan fixture `K`, both rules in position mode."""
    return [
        _passthrough("id"),
        faker_column("first_name", "person_first_name", deterministic=False),
        faker_column("city", "address_city", deterministic=False),
    ]


def unique_columns() -> list[dict[str, Any]]:
    """AT-E7a: only `first_name` uses `faker`, `unique`, no `deterministic` key."""
    return cardinality_columns("unique")


def cardinality_columns(mode: str, **extra: Any) -> list[dict[str, Any]]:
    """AT-E7a and E7b: `first_name` under one cardinality mode, no `deterministic` key."""
    return [
        _passthrough("id"),
        faker_column("first_name", "person_first_name", cardinality_mode=mode, **extra),
        _passthrough("city"),
    ]


def composite_columns() -> list[dict[str, Any]]:
    """AT-E11: a runnable `coherent_with` person group, every member naming its peers."""
    members = ("first_name", "last_name", "email")
    return [
        _passthrough("id"),
        *(
            faker_column(
                name,
                "composite_name_email",
                namespace="grp",
                coherent_with=[m for m in members if m != name],
            )
            for name in members
        ),
    ]


def one_sided_composite_columns() -> list[dict[str, Any]]:
    """AT-E11: only `first_name` names its peers; `last_name` and `email` are named by it alone.

    The engine does not run this shape (a member with no `coherent_with` is a group of one), so
    it is checked at validation and in the secret walk, where E3 could misread such a member.
    """
    return [
        _passthrough("id"),
        faker_column(
            "first_name",
            "composite_name_email",
            namespace="grp",
            coherent_with=["last_name", "email"],
        ),
        faker_column("last_name", "composite_name_email", namespace="grp"),
        faker_column("email", "composite_name_email", namespace="grp"),
    ]


def nested_columns() -> list[dict[str, Any]]:
    """AT-E11: a `nested` rule with a `faker` child and no `deterministic` key."""
    rule = {
        "target": "$.name",
        "strategy": "faker",
        "strategy_config": {"provider": "person_first_name"},
    }
    return [
        _passthrough("id"),
        {
            "name": "payload",
            "strategy": "nested",
            "namespace": "payload",
            "provider_config": {"rules": [rule]},
        },
    ]


def output_digest(
    columns: list[dict[str, Any]], table: dict[str, list[Any]], tmp_path: Path, *, seed: int = 42
) -> str:
    """SHA-256 of the masked rows of `table` under a one-table `people` config, no secret."""
    config = {
        "version": 2,
        "global_settings": {"seed": seed},
        "sources": {
            "people": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / "people.csv"),
            }
        },
        "tables": [{"name": "people", "columns": columns}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    arrow = pa.table(table)
    pacsv.write_csv(arrow, tmp_path / "people.csv")  # the profile step reads the declared path
    dump = PipelineConfig.model_validate(config).model_dump()
    result = run_pipeline(dump, sources={"people": arrow}, engine_version="key-one-e3a")
    output = result.outputs["people"]
    # Row keys are sorted below, so a column swap would hide there; check the order first.
    assert output.column_names == list(table)
    rows = output.to_pylist()
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
