"""A single-form nested faker child with `strategy_config.provider` writes what the rule writes.

`nested` runs on the full-frame and sequential routes; both chunked entries refuse it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._chunked import run_mask_pipeline_chunked
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.plan import PlanCompileError
from tests.native._chunked_entry_support import key_provider
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution.test_text_option_routes import _linked

NAMES = ["Smith", "Jones", "Smith", "Lee", None] * 4
CELLS = pa.array(
    [None if n is None else json.dumps({"x": n, "i": i}) for i, n in enumerate(NAMES)], pa.string()
)
PROVIDER = "person_last_name"


def _column(form: str, *, own: bool, column: bool, namespace: str | None) -> dict[str, Any]:
    child: dict[str, Any] = {"target": "$.x", "strategy": "faker"}
    if own:
        child["strategy_config"] = {"provider": PROVIDER}
    out: dict[str, Any] = {
        "strategy": "nested",
        "provider_config": child if form == "single" else {"rules": [child]},
    }
    if column:
        out["provider"] = PROVIDER
    if namespace is not None:
        out["namespace"] = namespace
    return out


@pytest.mark.parametrize("namespace", [None, "people"])
@pytest.mark.parametrize("column", [False, True], ids=["own", "both"])
@pytest.mark.parametrize("mode", ["full_frame", "sequential"])
def test_the_single_form_writes_the_rule_form_output(
    mode: str, column: bool, namespace: str | None, tmp_path: Path
) -> None:
    rules = _column("rules", own=True, column=False, namespace=namespace)
    single = _column("single", own=True, column=column, namespace=namespace)
    expected = _linked(rules, CELLS, mode, tmp_path)
    assert _linked(single, CELLS, mode, tmp_path) == expected
    masked = [json.loads(c)["x"] for c in expected if c is not None]
    assert masked != [n for n in NAMES if n is not None]
    assert masked[0] == masked[2]


@pytest.mark.parametrize("entry", ["native", "oracle"])
def test_both_chunked_entries_refuse_the_single_form(entry: str, tmp_path: Path) -> None:
    column = {"name": "c", **_column("single", own=True, column=False, namespace=None)}
    table = pa.table({"c": CELLS})
    cfg = support.make_cfg([column], path=support.write_source(table, tmp_path / "t.parquet"))
    kwargs: dict[str, Any] = {
        "table": support.TABLE,
        "engine_version": support.ENGINE_VERSION,
        "key_provider": key_provider(),
    }
    with pytest.raises(PlanCompileError) as err:
        if entry == "native":
            list(run_mask_chunked(cfg, [table], **kwargs))
        else:
            list(run_mask_pipeline_chunked(cfg, [table], source_schema=table.schema, **kwargs))
    assert err.value.code == "strategy_not_chunk_safe"
