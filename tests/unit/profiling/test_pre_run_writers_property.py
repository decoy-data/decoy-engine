"""The pre-run check against what a real run writes, over key relationships (PRE-RUN-CHECK).

One property: a column the check does not name holds no source value of a detected kind in the
output of the run. Each case runs the pipeline and the check on the same config. The keys are
made-up SSNs, so every source key is a value of a detected kind.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import PipelineValidationError
from decoy_engine.plan import PlanCompileError
from decoy_engine.verification import check_unmasked_columns

_IDS = [f"{501 + i}-22-{3000 + i}" for i in range(30)]
_ORPHANS = [f"{601 + i}-33-{4000 + i}" for i in range(6)]
_OTHER = [f"{701 + i}-44-{5000 + i}" for i in range(6)]
_SOURCE_VALUES = set(_IDS) | set(_ORPHANS) | set(_OTHER)
_US = ["US" if i % 2 else "DE" for i in range(len(_IDS))]


def _rule(name: str, strategy: str = "passthrough", **more: Any) -> dict[str, Any]:
    rule = {"name": name, "strategy": strategy, **more}
    if strategy == "hash":
        rule.setdefault("namespace", "ids")
    return rule


def _edge(parent: str, pcols: list[str], child: str, ccols: list[str], policy: str) -> Any:
    return {
        "parent": {"table": parent, "columns": pcols},
        "children": [{"table": child, "columns": ccols}],
        "orphan_policy": policy,
        "namespace": "ids",
    }


def _children(policy: str, ids: list[str]) -> list[str]:
    """Child keys: parent keys, plus orphans unless the policy refuses them."""
    return ids[:24] + (ids[:6] if policy == "fail" else _ORPHANS)


def _pair(policy: str, parent: dict[str, Any], child: list[dict[str, Any]]) -> Any:
    return (
        {
            "people": {"id": _IDS, "country": _US},
            "orders": {"owner": _children(policy, _IDS), "note": ["x"] * 30},
        },
        {"people": [parent, _rule("country")], "orders": [*child, _rule("note")]},
        [_edge("people", ["id"], "orders", ["owner"], policy)],
    )


def _chain(policy: str, parent: dict[str, Any], middle: list[dict[str, Any]], last: Any) -> Any:
    owners = _children(policy, _IDS)
    return (
        {
            "people": {"id": _IDS, "country": _US},
            "orders": {"owner": owners, "note": ["x"] * 30},
            "lines": {"buyer": owners, "note": ["x"] * 30},
        },
        {
            "people": [parent, _rule("country")],
            "orders": [*middle, _rule("note")],
            "lines": [*last, _rule("note")],
        },
        [
            _edge("people", ["id"], "orders", ["owner"], policy),
            _edge("orders", ["owner"], "lines", ["buyer"], policy),
        ],
    )


def _composite(policy: str, child: list[dict[str, Any]]) -> Any:
    keys = [(a, b) for a, b in zip(_IDS, _OTHER * 5, strict=True)]
    orphans = [] if policy == "fail" else [(o, p) for o, p in zip(_ORPHANS, _OTHER, strict=True)]
    rows = keys[:24] + (orphans or keys[:6])
    return (
        {
            "people": {"id": [a for a, _ in keys], "sub": [b for _, b in keys]},
            "orders": {
                "owner": [a for a, _ in rows],
                "owner_sub": [b for _, b in rows],
                "note": ["x"] * 30,
            },
        },
        {
            "people": [_rule("id", "hash"), _rule("sub", "hash")],
            "orders": [*child, _rule("note")],
        },
        [_edge("people", ["id", "sub"], "orders", ["owner", "owner_sub"], policy)],
    )


def _self(policy: str, ident: dict[str, Any], manager: list[dict[str, Any]]) -> Any:
    return (
        {"staff": {"id": _IDS, "manager": _children(policy, _IDS)}},
        {"staff": [ident, *manager]},
        [_edge("staff", ["id"], "staff", ["manager"], policy)],
    )


_US_ONLY = "country == 'US'"
_HASH = _rule("id", "hash")
_KEPT = _rule("id")
# The run refuses any other entry on the child of a masked key, unless it repeats the key's rule.
_FOLLOW = _rule("owner", "from_parent")
_CASES: dict[str, Any] = {}
for _policy in ("preserve", "remap", "warn", "fail"):
    _CASES |= {
        f"listed child, {_policy}": _pair(_policy, _HASH, [_FOLLOW]),
        f"unlisted child, {_policy}": _pair(_policy, _HASH, []),
        f"child with its own rule, kept parent, {_policy}": _pair(
            _policy, _KEPT, [_rule("owner", "hash")]
        ),
        f"gated parent, {_policy}": _pair(_policy, _rule("id", "hash", when=_US_ONLY), [_FOLLOW]),
        f"chain of from_parent, {_policy}": _chain(
            _policy, _HASH, [_FOLLOW], [_rule("buyer", "from_parent")]
        ),
        f"chain with own rules, kept parent, {_policy}": _chain(
            _policy, _KEPT, [_rule("owner", "redact")], [_rule("buyer", "hash")]
        ),
        f"chain with the parent's rule in the middle, {_policy}": _chain(
            _policy, _HASH, [_rule("owner", "hash")], [_rule("buyer", "from_parent")]
        ),
        f"chain with an unlisted middle, {_policy}": _chain(_policy, _HASH, [], [_rule("buyer")]),
        f"composite key, listed, {_policy}": _composite(
            _policy, [_FOLLOW, _rule("owner_sub", "from_parent")]
        ),
        f"composite key, unlisted, {_policy}": _composite(_policy, []),
        f"self-reference, {_policy}": _self(_policy, _HASH, [_rule("manager", "from_parent")]),
        f"self-reference, kept key, {_policy}": _self(_policy, _KEPT, [_rule("manager", "hash")]),
    }


@pytest.mark.parametrize("case", list(_CASES))
def test_a_column_that_is_not_named_holds_no_source_key(case: str, tmp_path: Path) -> None:
    data, rules, edges = _CASES[case]
    paths = {}
    for table, columns in data.items():
        paths[table] = tmp_path / f"{table}.csv"
        rows = [",".join(columns), *(",".join(r) for r in zip(*columns.values(), strict=True))]
        paths[table].write_text("\n".join(rows) + "\n")
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 7, "unconfigured_column_policy": "warn"},
            "sources": {
                t: {"type": "file", "format": "csv", "has_header": True, "path": str(p)}
                for t, p in paths.items()
            },
            "tables": [{"name": t, "columns": c} for t, c in rules.items() if c],
            "targets": {
                t: {"type": "file", "format": "csv", "path": str(tmp_path / f"{t}.out.csv")}
                for t in data
            },
            "relationships": edges,
        }
    ).model_dump()
    core = {
        "tables": [
            {
                "name": table,
                "fields": [
                    {
                        "name": name,
                        "pii_candidate": bool(set(values) & _SOURCE_VALUES),
                        "detector_hits": ["ssn"],
                        "model_hits": [],
                    }
                    for name, values in columns.items()
                ],
            }
            for table, columns in data.items()
        ]
    }
    verdict = check_unmasked_columns(config, core)
    named = {(f.table, f.column) for f in verdict.findings}
    sources = {t: pa.table(columns) for t, columns in data.items()}
    scalar_unlisted = "unlisted" in case and not case.startswith("composite")
    if scalar_unlisted or "kept parent" in case or "kept key" in case:
        # The run refuses these shapes. The check reads the config without a run, so it must
        # still name a child key that would hold its source values.
        with pytest.raises((PipelineValidationError, PlanCompileError)):
            run_pipeline(config, sources=sources, engine_version="test")
        assert named & {("orders", "owner"), ("staff", "manager")}
        return
    outputs = run_pipeline(config, sources=sources, engine_version="test").outputs
    for table, columns in data.items():
        for name in columns:
            if (table, name) in named:
                continue
            kept = set(outputs[table].column(name).to_pylist()) & _SOURCE_VALUES
            assert not kept, f"{table}.{name} is not named and holds source keys"
