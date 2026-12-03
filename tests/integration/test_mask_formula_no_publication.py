"""EXPR-ENGINE P2 (AT-P2d): no mask formula configuration can publish source values.

A mask `formula` with no usable text used to warn and copy the source column, so a job succeeded
and wrote the raw cells. It now refuses at plan compile, before the sink writes a byte, and again
at the handler when a caller skipped the plan check.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution import ExecutionError, run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from tests.unit.execution import _c5c_a_support as sup

CANARY = "CANARY-7731"


def _chain(exc: BaseException) -> list[BaseException]:
    out: list[BaseException] = []
    todo: list[BaseException | None] = [exc]
    while todo:
        e = todo.pop()
        if e is not None and e not in out:
            out.append(e)
            todo += [e.__cause__, e.__context__]
    return out


def _job(tmp_path: Path) -> dict[str, Any]:
    source = tmp_path / "t.csv"
    pd.DataFrame({"c": [f"{CANARY}-{i}" for i in range(100)]}).to_csv(source, index=False)
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "t": {"type": "file", "format": "csv", "has_header": True, "path": str(source)}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "c", "strategy": "formula", "provider_config": {"formula": ""}}
                ],
            }
        ],
        "relationships": [],
    }


def test_publication_leg_writes_nothing(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    out = tmp_path / "out"
    with caplog.at_level(logging.DEBUG), pytest.raises(Exception) as caught:
        run_pipeline(_job(tmp_path), None, engine_version="p2", sink=ParquetTransactionalSink(out))
    assert getattr(caught.value, "code", None) == "mask.formula_missing"
    assert not out.exists()
    for link in _chain(caught.value):
        assert CANARY not in str(link)
    assert CANARY not in caplog.text


@pytest.mark.parametrize("config", [(("formula", ""),), (("formula", "   "),), ()])
def test_direct_leg_refuses_with_the_missing_code(
    config: tuple[tuple[str, Any], ...], caplog: pytest.LogCaptureFixture
) -> None:
    plan = sup.plan_of({"c": sup.seed_of("formula", **dict(config))})
    table = pa.table({"c": [f"{CANARY}-{i}" for i in range(5)]})
    with caplog.at_level(logging.DEBUG), pytest.raises(ExecutionError) as caught:
        sup.run(plan, table)
    assert caught.value.code == "mask.formula_missing"
    for link in _chain(caught.value):
        assert CANARY not in str(link)
    assert CANARY not in caplog.text


@pytest.mark.parametrize("formula", ["", "   ", "value +", "lambda: 1"])
def test_gate_selecting_no_row_still_refuses_an_unusable_formula(formula: str) -> None:
    """A compiled plan run directly: the `when:` gate must not let the column through unmasked."""
    plan = sup.plan_of(
        {
            "c": sup.seed_of("formula", when="g == 1", formula=formula),
            "g": sup.seed_of("passthrough"),
        }
    )
    table = pa.table({"c": [f"{CANARY}-{i}" for i in range(5)], "g": pa.array([0] * 5)})
    with pytest.raises(ExecutionError) as caught:
        sup.run(plan, table)
    assert caught.value.code in {"mask.formula_missing", "mask.formula_invalid"}
    assert CANARY not in str(caught.value)
