"""NO-OWN-VALUE S2-cover, AT-N14: a keyed faker child of a nested JSON column never keeps its leaf.

Each child runs the same masking handler as a top-level column, so it gets the rule. Delivery goes
through the public job entry with post-validation off, so the rule itself is what is checked, not
a leak check.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

CITY = ["Paris", "Lima", "Oslo"]
STATUS = ["open", "held", "closed"]
TABLE = "t"


def _choice_rule(field: str, elements: list[str]) -> dict[str, Any]:
    return {
        "target": f"$.{field}",
        "strategy": "faker",
        "strategy_config": {"provider": "random_choice", "elements": elements},
    }


def _deliver(
    rules: list[dict[str, Any]], docs: list[str], tmp_path: Path, **column: Any
) -> list[dict[str, Any]]:
    """The documents of the delivered `payload` column, parsed, in row order."""
    table = pa.table({"payload": pa.array(docs, type=pa.string())})
    pq.write_table(table, tmp_path / "t.parquet")
    raw = {
        "version": 2,
        "global_settings": {"seed": 11, "post_validation": False},
        "sources": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "targets": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
        "tables": [
            {
                "name": TABLE,
                "columns": [
                    {
                        "name": "payload",
                        "strategy": "nested",
                        "namespace": "payload",
                        "provider_config": {"rules": rules},
                        **column,
                    }
                ],
            }
        ],
    }
    config = PipelineConfig.model_validate(raw).model_dump()
    result = run_pipeline(
        config,
        {TABLE: table},
        engine_version="no-own-value-nested",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode="full_frame",
    )
    out = result.outputs[TABLE].column("payload").to_pylist()
    assert len(out) == len(docs)
    return [json.loads(cell) for cell in out]


@pytest.mark.parametrize("reverse", [False, True], ids=["city_first", "status_first"])
def test_at_n14_each_nested_choice_leaf_is_its_own_list_and_not_its_source(
    reverse: bool, tmp_path: Path
) -> None:
    rules = [_choice_rule("city", CITY), _choice_rule("status", STATUS)]
    if reverse:
        rules.reverse()
    pairs = [(c, s) for c in CITY for s in STATUS]
    docs = [json.dumps({"city": c, "status": s, "keep": "KEEP"}) for c, s in pairs]
    delivered = _deliver(rules, docs, tmp_path)
    for (city, status), out in zip(pairs, delivered, strict=True):
        assert out["city"] in CITY and out["city"] != city
        assert out["status"] in STATUS and out["status"] != status
        assert out["keep"] == "KEEP"


@pytest.mark.parametrize("scope", range(8))
def test_at_n14_a_nested_pool_leaf_never_keeps_its_source(scope: int, tmp_path: Path) -> None:
    rules = [
        {
            "target": "$.items[*].n",
            "strategy": "faker",
            "strategy_config": {"provider": "person_first_name"},
        }
    ]

    def docs_of(leaves: list[str]) -> list[str]:
        return [json.dumps({"items": [{"n": leaf}], "keep": "KEEP"}) for leaf in leaves]

    # The first run only learns the pool: every leaf it delivers is a value of the pool.
    seed_leaves = [f"src_{j}" for j in range(60)]
    first = _deliver(rules, docs_of(seed_leaves), tmp_path, pool_size=6, namespace=f"leaf{scope}")
    pool_values = sorted({d["items"][0]["n"] for d in first})
    assert len(pool_values) >= 3
    leaves = [pool_values[j % len(pool_values)] for j in range(len(pool_values) * 4)]
    delivered = _deliver(rules, docs_of(leaves), tmp_path, pool_size=6, namespace=f"leaf{scope}")
    for leaf, out in zip(leaves, delivered, strict=True):
        assert out["items"][0]["n"] != leaf
