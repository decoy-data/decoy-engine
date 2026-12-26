"""What a run publishes in a relationship child key column that declares a mask, on every route.

For a refused shape the assertion is on the output first: a build without the rule fails here
because a source key is in the published child column.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PipelineConfig
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import PlanCompileError

KEYS = ["alice1", "bobby2", "carol3", "davey4"]
ORPHAN = "orpha9"
WIDE = ("full_frame", "sequential", "auto")
ALL = (*WIDE, "out_of_core")
RULE = "relationship_child_rule_mismatch"
POLICY = "relationship_orphan_policy_unmasked"

PASS = {"strategy": "passthrough"}
FOLLOW = {"strategy": "from_parent"}
HASH = {"strategy": "hash", "namespace": "n"}
FAKER = {"strategy": "faker", "provider": "person_email", "namespace": "n"}
SHUFFLE = {"strategy": "shuffle", "namespace": "n", "deterministic": True}
LONG = {"strategy": "truncate", "provider_config": {"length": 9}}
SHORT = {"strategy": "truncate", "provider_config": {"length": 4}}
GATED = {**HASH, "when": "g == 'x'"}

Table = tuple[list[str], dict[str, Any]]


def _run(
    tmp_path: Path, mode: str, tables: dict[str, Table], *links: tuple[str, str, str], **extra: Any
) -> dict[str, list[Any]]:
    sources: dict[str, pa.Table] = {}
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {},
        "targets": {},
        "tables": [],
        "relationships": [
            {
                "parent": {"table": parent, "columns": ["k"]},
                "children": [{"table": child, "columns": ["k"]}],
                "orphan_policy": policy,
                "namespace": "n",
            }
            for parent, child, policy in links
        ],
        **extra,
    }
    for name, (keys, rule) in tables.items():
        gate = ["x" if i % 2 == 0 else "y" for i in range(len(keys))]
        sources[name] = pa.table({"k": keys, "g": gate})
        path = tmp_path / f"{name}.parquet"
        pq.write_table(sources[name], path)
        raw["sources"][name] = {"type": "file", "path": str(path), "format": "parquet"}
        out = str(tmp_path / f"{name}.out.parquet")
        raw["targets"][name] = {"type": "file", "path": out, "format": "parquet"}
        columns = [{"name": "k", **rule}, {"name": "g", **PASS}]
        raw["tables"].append({"name": name, "columns": columns})
    config = PipelineConfig.model_validate(raw).model_dump()
    result = run_pipeline(config, sources, engine_version="0.1.0", execution_mode=mode)
    return {name: result.outputs[name].column("k").to_pylist() for name in tables}


REFUSED: dict[str, tuple[str, tuple[str, ...], dict[str, Table], tuple[tuple[str, str, str], ...]]]
REFUSED = {
    "unmasked parent": (RULE, ALL, {"a": (KEYS, PASS), "b": (KEYS, HASH)}, (("a", "b", "fail"),)),
    "gated parent": (RULE, WIDE, {"a": (KEYS, GATED), "b": (KEYS, HASH)}, (("a", "b", "fail"),)),
    "short key": (RULE, ALL, {"a": (KEYS, LONG), "b": (KEYS, HASH)}, (("a", "b", "fail"),)),
    "orphan under an unmasked middle": (
        RULE,
        ALL,
        {"a": (KEYS, HASH), "b": (KEYS, PASS), "c": ([*KEYS, ORPHAN], HASH)},
        (("a", "b", "fail"), ("b", "c", "remap")),
    ),
    "orphan kept above remap": (
        POLICY,
        ALL,
        {"a": (KEYS, HASH), "b": ([*KEYS, ORPHAN], HASH), "c": ([ORPHAN], HASH)},
        (("a", "b", "preserve"), ("b", "c", "remap")),
    ),
    "orphan kept above fail": (
        POLICY,
        ALL,
        {"a": (KEYS, HASH), "b": ([*KEYS, ORPHAN], HASH), "c": ([ORPHAN], HASH)},
        (("a", "b", "warn"), ("b", "c", "fail")),
    ),
    "lone orphan under shuffle": (
        POLICY,
        WIDE,
        {"a": (KEYS, SHUFFLE), "b": ([*KEYS, ORPHAN], FOLLOW)},
        (("a", "b", "remap"),),
    ),
}
REFUSED_RUNS = [
    pytest.param(name, mode, id=f"{name}-{mode}")
    for name, row in REFUSED.items()
    for mode in row[1]
]


@pytest.mark.parametrize(("name", "mode"), REFUSED_RUNS)
def test_no_source_key_is_published_under_a_declared_mask(
    tmp_path: Path, name: str, mode: str
) -> None:
    code, _, tables, links = REFUSED[name]
    child = list(tables)[-1]
    source = tables[child][0]
    published: list[Any] = []
    refusal = None
    try:
        published = _run(tmp_path, mode, tables, *links)[child]
    except PlanCompileError as exc:
        refusal = exc.code
    kept = [i for i, (out, src) in enumerate(zip(published, source, strict=False)) if out == src]
    assert not kept, f"source keys published in the masked child, rows {kept}"
    assert refusal == code


def test_a_shared_member_of_a_self_reference_is_not_published_under_a_declared_mask(
    tmp_path: Path,
) -> None:
    table = pa.table({"org": ["A", "A"], "id": ["1", "2"], "boss": ["2", "1"]})
    pq.write_table(table, tmp_path / "e.parquet")
    end = {"type": "file", "format": "parquet"}
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 7},
            "sources": {"e": {**end, "path": str(tmp_path / "e.parquet")}},
            "targets": {"e": {**end, "path": str(tmp_path / "e.out.parquet")}},
            "tables": [
                {"name": "e", "columns": [{"name": c, **HASH} for c in ("org", "id", "boss")]}
            ],
            "relationships": [
                {
                    "parent": {"table": "e", "columns": ["org", "id"]},
                    "children": [{"table": "e", "columns": ["org", "boss"]}],
                    "orphan_policy": "fail",
                    "namespace": "n",
                }
            ],
        }
    ).model_dump()
    published: list[Any] = []
    refusal = None
    try:
        result = run_pipeline(config, {"e": table}, engine_version="0.1.0")
        published = result.outputs["e"].column("org").to_pylist()
    except PlanCompileError as exc:
        refusal = exc.code
    assert "A" not in published, "source values published"
    assert refusal == RULE


ACCEPTED = [
    pytest.param(parent, child, mode, id=f"{label}-{mode}")
    for label, parent, child, modes in (
        ("hash-hash", HASH, HASH, ALL),
        ("hash-from_parent", HASH, FOLLOW, WIDE),
        ("hash-passthrough", HASH, PASS, ALL),
        ("hash-faker", HASH, FAKER, ALL),
        ("faker-from_parent", FAKER, FOLLOW, WIDE),
        ("truncate-truncate", SHORT, SHORT, ALL),
    )
    for mode in modes
]


@pytest.mark.parametrize(("parent", "child", "mode"), ACCEPTED)
def test_an_accepted_child_takes_the_masked_parent_key(
    tmp_path: Path, parent: dict[str, Any], child: dict[str, Any], mode: str
) -> None:
    out = _run(tmp_path, mode, {"a": (KEYS, parent), "b": (KEYS[::-1], child)}, ("a", "b", "fail"))
    assert out["b"] == out["a"][::-1]
    assert not set(out["b"]) & set(KEYS)


@pytest.mark.parametrize("mode", ALL)
def test_remap_masks_an_orphan_down_a_chain(tmp_path: Path, mode: str) -> None:
    tables = {"a": (KEYS, HASH), "b": ([*KEYS, ORPHAN], HASH), "c": ([ORPHAN, KEYS[0]], HASH)}
    out = _run(tmp_path, mode, tables, ("a", "b", "remap"), ("b", "c", "remap"))
    assert out["c"] == [out["b"][-1], out["a"][0]]
    assert ORPHAN not in out["b"] and not set(out["c"]) & {ORPHAN, *KEYS}


@pytest.mark.parametrize("mode", ALL)
def test_an_unmasked_key_declared_on_both_ends_still_runs(tmp_path: Path, mode: str) -> None:
    out = _run(tmp_path, mode, {"a": (KEYS, PASS), "b": (KEYS, PASS)}, ("a", "b", "fail"))
    assert out["b"] == KEYS
