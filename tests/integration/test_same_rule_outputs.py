"""The differences `plan/checks/_same_rule.py` hides change no masked value.

Each default it drops, and each strategy it lists as one that reads no namespace, is run both ways.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PipelineConfig
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan.checks._same_rule import _DEFAULTS, _READS_NO_NAMESPACE, same_rule

TEXT = ["mail ann@example.com now", "call 212-555-0147", "nothing here"]
CASES: dict[str, tuple[list[Any], dict[str, Any]]] = {
    "bucket_perturb": (["2024-03-05", "2024-07-19"], {"date_format": "%Y-%m-%d"}),
    "bucketize": ([12, 57, 99], {"width": 10}),
    "code_set": (["E11.9", "I10"], {"code_set": "icd10"}),
    "geo_generalize": (["60601", "94110"], {"type": "zip", "cascade": ["zip3", "suppress"]}),
    "redact": (TEXT, {}),
    "text_mask": (TEXT, {}),
    "text_redact": (TEXT, {}),
    "top_code": ([12, 57, 99], {"cap": 50, "over_label": "51 or more"}),
    "truncate": (TEXT, {"length": 3}),
}


def _entry(strategy: str, namespace: str | None = "n", **options: Any) -> dict[str, Any]:
    config = {**CASES[strategy][1], **options}
    return {
        "name": "k",
        "strategy": strategy,
        "namespace": namespace,
        "provider_config": config,
    }


def _masked(folder: Path, entry: dict[str, Any]) -> list[Any]:
    end = {"type": "file", "format": "parquet"}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {**end, "path": str(folder / "t.parquet")}},
        "targets": {"t": {**end, "path": str(folder / "t.out.parquet")}},
        "tables": [{"name": "t", "columns": [entry]}],
    }
    source = pa.table({"k": CASES[entry["strategy"]][0]})
    pq.write_table(source, folder / "t.parquet")
    config = PipelineConfig.model_validate(raw).model_dump()
    done = run_pipeline(config, {"t": source}, engine_version="0.1.0")
    return done.outputs["t"].column("k").to_pylist()


@pytest.mark.parametrize(
    ("strategy", "option"), [(s, o) for s, defaults in _DEFAULTS.items() for o in defaults]
)
def test_a_written_default_masks_like_an_omitted_one(
    tmp_path: Path, strategy: str, option: str
) -> None:
    bare = _entry(strategy)
    written = _entry(strategy, **{option: _DEFAULTS[strategy][option]})
    assert same_rule(("b", written), ("a", bare), link="n")
    assert _masked(tmp_path, written) == _masked(tmp_path, bare)


@pytest.mark.parametrize("strategy", sorted(_READS_NO_NAMESPACE))
def test_a_strategy_listed_without_a_namespace_reads_none(tmp_path: Path, strategy: str) -> None:
    one, other = _entry(strategy, "n"), _entry(strategy, "m")
    assert same_rule(("b", one), ("a", other), link="n")
    bare = _entry(strategy, None)
    assert _masked(tmp_path, one) == _masked(tmp_path, other) == _masked(tmp_path, bare)
