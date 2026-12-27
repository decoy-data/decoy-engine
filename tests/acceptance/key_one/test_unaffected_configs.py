"""KEY-ONE AT-E9: a config with no affected `faker` rule keeps its dump, hash and output.

The three digests were recorded on engine main `994dec8ec`, before the resolver existed. They
must hold on every later head. A move means the choke point changed a config it should not touch.
OUTPUT_DIGEST was re-recorded on engine main `f9453c689` (#1030 draws positional categorical values
from the positional PRF); this branch gives the same digest as that main.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine import pipeline_config_hash
from decoy_engine._canonical import canonical_json_bytes
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

# Re-recorded 2026-12-16 (MASK-VALUE-KEYED S2): the `categorical` rule is value-keyed, so its dump
# carries `deterministic: true` and its rows follow the keyed pick.
DUMP_DIGEST = "80dfb281449008731fa5efa505718fc22b4a0f7f451f671bab829ffd06614483"
CONFIG_HASH = "3273d4a57a856fd41931e237c57e826c4a44411b179ff1b851f66737661b7790"
# Re-recorded 2026-12-26 (strategy roots): the `categorical` rows follow the pick under the
# `categorical` root; the `hash` and `redact` cells keep their bytes.
OUTPUT_DIGEST = "fd59d268c751685d3843c617b64732e90fbf0b2a41f194398fe9c830f2f9295b"

_CSV = "id,ssn,note,dept\n1,111,x,a\n2,222,y,b\n3,111,z,a\n"


def _config(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "people.csv").write_text(_CSV, encoding="utf-8")
    return {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "people": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / "people.csv"),
            }
        },
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "ssn", "strategy": "hash", "namespace": "ssn_ns"},
                    {"name": "note", "strategy": "redact"},
                    {
                        "name": "dept",
                        "strategy": "categorical",
                        "namespace": "dept_ns",
                        "provider_config": {"categories": ["a", "b", "c"]},
                    },
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }


def _dump(tmp_path: Path) -> dict[str, Any]:
    return PipelineConfig.model_validate(_config(tmp_path)).model_dump()


def test_unaffected_configs_keep_their_dump(tmp_path: Path) -> None:
    dump = _dump(tmp_path)
    # Source and target paths are data binding and differ per run; the digest covers the rest.
    portable = {k: v for k, v in dump.items() if k not in ("sources", "targets")}
    assert hashlib.sha256(canonical_json_bytes(portable)).hexdigest() == DUMP_DIGEST
    assert [c["deterministic"] for c in dump["tables"][0]["columns"]] == [False, False, False, True]
    assert pipeline_config_hash(dump) == CONFIG_HASH


def test_unaffected_configs_keep_their_output(tmp_path: Path) -> None:
    table = pa.table(
        {
            "id": ["1", "2", "3"],
            "ssn": ["111", "222", "111"],
            "note": ["x", "y", "z"],
            "dept": ["a", "b", "a"],
        }
    )
    result = run_pipeline(
        _dump(tmp_path),
        sources={"people": table},
        engine_version="key-one-e2",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    rows = result.outputs["people"].to_pylist()
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest() == OUTPUT_DIGEST
