"""MASK-VALUE-KEYED S5 (plan 4.4): a drawing formula draws under the namespace its column is bound to.

Real configs are validated and run; every delivered cell is compared with the reference draw for
the namespace the config assigns the column: a `namespaces:` block entry, a relationship binding,
or `mask.formula` when nothing binds it (two unbound columns still agree).
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv

from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import derive, strategy_root
from decoy_engine.execution import run_pipeline
from decoy_engine.generation.pool import faker_key_bytes
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

FORMULA = "randint(0, 1000000000)"
VALUES = ["alpha", "beta", "gamma", "alpha", "delta"]


def _expected(value: str, namespace: str) -> int:
    root = strategy_root(THROWAWAY_KEY_PROVIDER.mask_key(), "formula")
    seed = derive(root, namespace, faker_key_bytes(value))
    return random.Random(int.from_bytes(seed, "big")).randint(0, 1_000_000_000)


def _formula(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "formula", "provider_config": {"formula": FORMULA}}


def _run(
    tmp: Path, tables: dict[str, list[dict[str, Any]]], data: dict[str, pa.Table], **extra: Any
) -> dict[str, pa.Table]:
    for name, table in data.items():
        pacsv.write_csv(table, tmp / f"{name}.csv")
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            n: {"type": "file", "format": "csv", "has_header": True, "path": str(tmp / f"{n}.csv")}
            for n in tables
        },
        "tables": [{"name": n, "columns": cols} for n, cols in tables.items()],
        "targets": {
            n: {"type": "file", "format": "csv", "path": str(tmp / f"{n}.out.csv")} for n in tables
        },
        **extra,
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    result = run_pipeline(
        dump,
        sources=data,
        engine_version="mvk-s5",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode="full_frame",
    )
    return result.outputs


def _check(out: pa.Table, column: str, namespace: str) -> None:
    assert out[column].to_pylist() == [_expected(v, namespace) for v in VALUES], column


def test_namespaces_block_binds_a_drawing_formula(tmp_path: Path) -> None:
    out = _run(
        tmp_path,
        {"t": [_formula("a"), _formula("b"), _formula("c")]},
        {"t": pa.table({n: VALUES for n in "abc"})},
        namespaces={"blk": {"declared_by": ["t.a", "t.b"]}},
    )["t"]
    _check(out, "a", "blk")
    _check(out, "b", "blk")
    _check(out, "c", "mask.formula")


def test_relationship_binding_reaches_both_ends_of_a_drawing_formula(tmp_path: Path) -> None:
    out = _run(
        tmp_path,
        {"parent": [_formula("k")], "child": [_formula("k_ref")]},
        {"parent": pa.table({"k": VALUES}), "child": pa.table({"k_ref": VALUES})},
        relationships=[
            {
                "parent": {"table": "parent", "columns": ["k"]},
                "children": [{"table": "child", "columns": ["k_ref"]}],
                "orphan_policy": "preserve",
                "namespace": "rel_ns",
            }
        ],
    )
    _check(out["parent"], "k", "rel_ns")
    _check(out["child"], "k_ref", "rel_ns")


def test_unbound_drawing_formulas_still_share_the_default_scope(tmp_path: Path) -> None:
    out = _run(
        tmp_path,
        {"t": [_formula("a"), _formula("b")]},
        {"t": pa.table({"a": VALUES, "b": VALUES})},
    )["t"]
    _check(out, "a", "mask.formula")
    _check(out, "b", "mask.formula")
