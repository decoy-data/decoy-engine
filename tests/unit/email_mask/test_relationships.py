"""T11: `email_mask` keys across a relationship, end to end."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import ConfigError
from decoy_engine.execution import RunTuning
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan import PlanCompileError
from decoy_engine.verification.postmask._blocked import PostScanBlockedError
from tests.unit.email_mask import _run as r
from tests.unit.email_mask.test_address import TABLE

PARENT_KEYS = [cell for cell, _, _ in TABLE]
ORPHAN = "Nobody@Orphan.org"
CASE_VARIANT = "alice@ACME.com"
CHILD_KEYS = [None, *PARENT_KEYS[::-1], ORPHAN, CASE_VARIANT, PARENT_KEYS[0], None]
MODES: list[dict[str, Any]] = [
    {"execution_mode": "full_frame"},
    {"execution_mode": "sequential"},
    {"execution_mode": "auto", "out_of_core_threshold_rows": 1},
    {"execution_mode": "full_frame", "tuning": RunTuning(unified_slice=False)},
]


def _job(
    tmp_path: Path,
    tables: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]],
    edges: list[tuple[str, list[str], str, list[str], str]],
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """`tables` is name -> (column name -> values, column configs); `edges` carry the policy."""
    sources = {
        name: pa.table({c: pa.array(v, type=pa.string()) for c, v in data.items()})
        for name, (data, _) in tables.items()
    }
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            name: {
                "type": "file",
                "format": "parquet",
                "path": r.write(table, tmp_path / f"{name}.parquet"),
            }
            for name, table in sources.items()
        },
        "targets": {
            name: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{name}.out")}
            for name in sources
        },
        "tables": [{"name": name, "columns": cols} for name, (_, cols) in tables.items()],
        "relationships": [
            {
                "parent": {"table": p, "columns": pc},
                "children": [{"table": c, "columns": cc}],
                "orphan_policy": policy,
                "namespace": r.NAMESPACE,
            }
            for p, pc, c, cc, policy in edges
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), sources


def _run(cfg: dict[str, Any], sources: dict[str, pa.Table], **options: Any) -> Any:
    return run_pipeline(cfg, sources=sources, engine_version=r.ENGINE_VERSION, **options)


def _column(result: Any, table: str, column: str) -> list[Any]:
    return result.outputs[table].column(column).to_pylist()


def _rule(cell: str, keep: str) -> str:
    return r.run_column([cell], keep)[0][0]


def _pair(tmp_path: Path, keep: str, policy: str, child: list[Any]) -> tuple[Any, Any]:
    return _job(
        tmp_path,
        {
            "p": ({"email": PARENT_KEYS}, [r.column(keep)]),
            "c": ({"owner": child}, [r.column(keep, "owner")]),
        },
        [("p", ["email"], "c", ["owner"], policy)],
    )


@pytest.mark.parametrize("options", MODES, ids=["full_frame", "sequential", "auto", "slice off"])
@pytest.mark.parametrize("policy", ["remap", "preserve", "warn"])
@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_a_child_takes_the_parent_output_and_an_orphan_follows_its_policy(
    keep: str, policy: str, options: dict[str, Any], tmp_path: Path
) -> None:
    cfg, sources = _pair(tmp_path, keep, policy, CHILD_KEYS)
    result = _run(cfg, sources, **options)
    parent = dict(zip(PARENT_KEYS, _column(result, "p", "email"), strict=True))
    want = []
    for cell in CHILD_KEYS:
        if cell is None:
            want.append(None)
        elif cell in parent:
            want.append(parent[cell])
        else:
            want.append(_rule(cell, keep) if policy == "remap" else cell)
    assert _column(result, "c", "owner") == want
    warned = [w for w in result.warnings if "orphan" in w.code]
    assert bool(warned) is (policy == "warn")


def test_a_remapped_orphan_that_differs_only_in_domain_case_equals_the_parent_output(
    tmp_path: Path,
) -> None:
    cfg, sources = _pair(tmp_path, "domain", "remap", CHILD_KEYS)
    result = _run(cfg, sources)
    written = dict(zip(CHILD_KEYS, _column(result, "c", "owner"), strict=True))
    assert written[CASE_VARIANT] == written[PARENT_KEYS[0]] == _column(result, "p", "email")[0]


@pytest.mark.parametrize("options", MODES, ids=["full_frame", "sequential", "auto", "slice off"])
def test_fail_publishes_nothing(options: dict[str, Any], tmp_path: Path) -> None:
    cfg, sources = _pair(tmp_path, "domain", "fail", CHILD_KEYS)
    with pytest.raises(ExecutionError) as caught:
        _run(cfg, sources, **options)
    assert caught.value.code == "orphan_fk_violation"
    assert not list(tmp_path.glob("*.out"))


@pytest.mark.parametrize("options", MODES, ids=["full_frame", "sequential", "auto", "slice off"])
def test_a_composite_key_a_chain_and_a_self_reference(
    options: dict[str, Any], tmp_path: Path
) -> None:
    keys = [f"user{i}@Acme.com" for i in range(9)]
    ids = [str(i) for i in range(9)]
    hashed = {"name": "id", "strategy": "hash", "namespace": "ns_id"}
    email = [r.column("domain")]
    cfg, sources = _job(
        tmp_path,
        {
            "p": ({"id": ids, "email": keys}, [hashed, *email]),
            "c": ({"id": ids[::-1], "email": keys[::-1]}, [hashed, *email]),
            "a": ({"email": keys}, email),
            "b": ({"email": keys[::-1]}, email),
            "d": ({"email": keys[3:] + keys[:3]}, email),
            "t": (
                {"email": keys, "manager": [None, *keys[:8]]},
                [*email, r.column("domain", "manager")],
            ),
        },
        [
            ("p", ["id", "email"], "c", ["id", "email"], "fail"),
            ("a", ["email"], "b", ["email"], "remap"),
            ("b", ["email"], "d", ["email"], "fail"),
            ("t", ["email"], "t", ["manager"], "fail"),
        ],
    )
    result = _run(cfg, sources, **options)
    masked = dict(zip(keys, _column(result, "p", "email"), strict=True))
    assert masked == {k: _rule(k, "domain") for k in keys}
    assert _column(result, "c", "email") == [masked[k] for k in keys[::-1]]
    assert _column(result, "d", "email") == [masked[k] for k in keys[3:] + keys[:3]]
    assert _column(result, "t", "manager") == [None, *(masked[k] for k in keys[:8])]


@pytest.mark.parametrize(
    ("first", "second"), [("preserve", "preserve"), ("remap", "fail"), ("warn", "warn")]
)
def test_a_chain_in_an_accepted_policy_order_runs(first: str, second: str, tmp_path: Path) -> None:
    keys = ["a@acme.com", "b@acme.com"]
    cfg, sources = _job(
        tmp_path,
        {t: ({"email": keys}, [r.column()]) for t in ("a", "b", "c")},
        [("a", ["email"], "b", ["email"], first), ("b", ["email"], "c", ["email"], second)],
    )
    result = _run(cfg, sources)
    assert _column(result, "c", "email") == _column(result, "a", "email")


@pytest.mark.parametrize("first", ["preserve", "warn"])
@pytest.mark.parametrize("second", ["remap", "fail"])
def test_a_chain_with_a_kept_source_key_above_remap_or_fail_is_refused(
    first: str, second: str, tmp_path: Path
) -> None:
    keys = ["a@acme.com"]
    cfg, sources = _job(
        tmp_path,
        {t: ({"email": keys}, [r.column()]) for t in ("a", "b", "c")},
        [("a", ["email"], "b", ["email"], first), ("b", ["email"], "c", ["email"], second)],
    )
    with pytest.raises(PlanCompileError) as caught:
        _run(cfg, sources)
    assert caught.value.code == "email_mask_relationship_ends_differ"


def test_two_parent_keys_that_mask_alike_fail_the_key_check(tmp_path: Path) -> None:
    cfg, sources = _job(
        tmp_path,
        {
            "p": ({"email": ["a@acme.com", "a@ACME.com"]}, [r.column()]),
            "c": ({"email": ["a@acme.com"]}, [r.column()]),
        },
        [("p", ["email"], "c", ["email"], "fail")],
    )
    with pytest.raises(PostScanBlockedError) as caught:
        _run(cfg, sources)
    assert caught.value.code == "primary_key_duplicates_introduced"
    assert not list(tmp_path.glob("*.out"))


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("out_of_core", "out_of_core_parent_strategy_unsupported"),
        ("stream", "streaming_unavailable"),
    ],
)
def test_forced_routes_without_the_handler_refuse(mode: str, code: str, tmp_path: Path) -> None:
    cfg, sources = _pair(tmp_path, "domain", "remap", CHILD_KEYS)
    with pytest.raises((ConfigError, ExecutionError)) as caught:
        _run(cfg, sources, execution_mode=mode)
    assert code in f"{getattr(caught.value, 'code', '')} {caught.value}"
    assert not list(tmp_path.glob("*.out"))


def test_mismatched_ends_are_refused_on_forced_out_of_core(tmp_path: Path) -> None:
    cfg, sources = _job(
        tmp_path,
        {
            "p": ({"email": ["a@acme.com"]}, [r.column("domain")]),
            "c": ({"email": ["a@acme.com"]}, [r.column("domain_class")]),
        },
        [("p", ["email"], "c", ["email"], "fail")],
    )
    with pytest.raises(PlanCompileError) as caught:
        _run(cfg, sources, execution_mode="out_of_core")
    assert caught.value.code == "email_mask_relationship_ends_differ"
