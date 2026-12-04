"""Config for the GEN-VECTOR-STREAMS S3 pipeline parity test."""

from __future__ import annotations

from typing import Any

from tests.parity import _f0_fixtures as fx

PARENT_ROWS = 1000
CHILD_ROWS = 9000


def at8_config() -> dict[str, Any]:
    ref = {"type": "reference", "reference_table": "t", "reference_column": "id"}
    child: list[dict[str, Any]] = [
        {
            "name": "w",
            **ref,
            "distribution": "weighted",
            "weights": [float(i + 1) for i in range(PARENT_ROWS)],
            "null_probability": 0.3,
        },
        {"name": "s", **ref, "distribution": "sequential"},
        {"name": "d", "type": "inherit", "via": "w", "column": "cat"},
    ]
    parent = [
        {"name": "id", "type": "sequence", "start": 1},
        {"name": "cat", "type": "categorical", "categories": ["a", "b", "c", "d"]},
    ]
    return fx.config([fx.table("c", CHILD_ROWS, child), fx.table("t", PARENT_ROWS, parent)])
