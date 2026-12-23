"""BD-E2 D1: the masked output of five FK-lane fixtures, pinned as canonical bytes.

`to_pandas_fk_safe` ingestion sits at the whole-frame and sequential routes. A change there that
rounds a key past 2**53, widens a null-bearing key to float64, changes a key's width or pandas
dtype hint, or drops an output table changes the digest map of its cell. The golden file maps
each `<fixture>/<route>` cell to `{output table: sha256 of canonical bytes}`. Parquet file bytes
are not pinned (writer layout moves with pyarrow); the canonical form is the Arrow schema, the
pandas metadata without `creator` and `pandas_version`, and the rows.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from tests._declared_schema import declare_rest
from tests.native._chunked_entry_support import key_provider

GOLDEN_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "golden" / "fk_lane_bytes.json"
Route = Literal["full_frame", "sequential"]
ROUTES: tuple[Route, ...] = ("full_frame", "sequential")


def _t(**cols: tuple[pa.DataType, list[Any]]) -> pa.Table:
    return pa.table({n: pa.array(v, t) for n, (t, v) in cols.items()})


def _note(n: int) -> list[str]:
    return [f"note-{i}" for i in range(n)]


def _single_fk() -> tuple[dict[str, pa.Table], list[dict[str, Any]]]:
    tables = {
        "customers": _t(id=(pa.int64(), [1, 2, 3, 4]), note=(pa.string(), _note(4))),
        "orders": _t(
            id=(pa.int64(), [10, 11, 12, 13, 14]),
            customer_id=(pa.int64(), [1, 2, 2, 3, 4]),
            note=(pa.string(), _note(5)),
        ),
    }
    return tables, [_rel("customers", ["id"], "orders", ["customer_id"])]


def _composite_fk() -> tuple[dict[str, pa.Table], list[dict[str, Any]]]:
    tables = {
        "parent": _t(
            a=(pa.int64(), [1, 1, 2]), b=(pa.int32(), [7, 8, 7]), note=(pa.string(), _note(3))
        ),
        "child": _t(
            id=(pa.int64(), [1, 2, 3, 4]),
            a=(pa.int64(), [1, 1, 2, 2]),
            b=(pa.int32(), [7, 8, 7, 7]),
            note=(pa.string(), _note(4)),
        ),
    }
    return tables, [_rel("parent", ["a", "b"], "child", ["a", "b"])]


def _self_fk() -> tuple[dict[str, pa.Table], list[dict[str, Any]]]:
    tables = {
        "employees": _t(
            id=(pa.int64(), [1, 2, 3, 4]),
            manager_id=(pa.int64(), [None, 1, 1, 2]),
            note=(pa.string(), _note(4)),
        )
    }
    return tables, [_rel("employees", ["id"], "employees", ["manager_id"])]


def _nullable_fk() -> tuple[dict[str, pa.Table], list[dict[str, Any]]]:
    tables = {
        "employees": _t(id=(pa.int64(), [1, 2, 3]), note=(pa.string(), _note(3))),
        "reviews": _t(
            id=(pa.int64(), [1, 2, 3, 4, 5, 6]),
            reviewer_id=(pa.int64(), [1, None, 2, 3, None, 1]),
            note=(pa.string(), _note(6)),
        ),
    }
    return tables, [_rel("employees", ["id"], "reviews", ["reviewer_id"])]


def _big_key() -> tuple[dict[str, pa.Table], list[dict[str, Any]]]:
    big = [2**53 + 1, 2**53 + 3, 2**63 - 1]
    ubig = [2**63 + 5, 2**63 + 7]
    tables = {
        "p": _t(id=(pa.int64(), big), note=(pa.string(), _note(3))),
        "c": _t(
            id=(pa.int64(), [1, 2, 3, 4]),
            p_id=(pa.int64(), [big[0], big[2], None, big[1]]),
            note=(pa.string(), _note(4)),
        ),
        "u": _t(id=(pa.uint64(), ubig), note=(pa.string(), _note(2))),
        "uc": _t(
            id=(pa.int64(), [1, 2, 3]),
            u_id=(pa.uint64(), [ubig[0], None, ubig[1]]),
            note=(pa.string(), _note(3)),
        ),
    }
    return tables, [_rel("p", ["id"], "c", ["p_id"]), _rel("u", ["id"], "uc", ["u_id"])]


def _rel(parent: str, pcols: list[str], child: str, ccols: list[str]) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": pcols},
        "children": [{"table": child, "columns": ccols}],
        "orphan_policy": "preserve",
        "namespace": f"ns_{parent}_{child}",
    }


FIXTURES: dict[str, Callable[[], tuple[dict[str, pa.Table], list[dict[str, Any]]]]] = {
    "single_fk": _single_fk,
    "composite_fk": _composite_fk,
    "self_fk": _self_fk,
    "nullable_fk": _nullable_fk,
    "big_key": _big_key,
}
CELLS = [(f, r) for f in FIXTURES for r in ROUTES]


def _config(tmp_path: Path, tables: dict[str, pa.Table], rels: list[dict[str, Any]]) -> dict:
    for name, table in tables.items():
        pq.write_table(table, tmp_path / f"{name}.parquet")
    raw = {
        "version": 2,
        "global_settings": {"seed": 11},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in tables
        },
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.out")}
            for n in tables
        },
        "tables": [
            {
                "name": n,
                "columns": [
                    *(
                        {"name": c, "strategy": "passthrough"}
                        for c in t.column_names
                        if c != "note"
                    ),
                    {"name": "note", "strategy": "redact"},
                ],
            }
            for n, t in tables.items()
        ],
        "relationships": rels,
    }
    return PipelineConfig.model_validate(declare_rest(raw)).model_dump()


def canonical_bytes(table: pa.Table) -> bytes:
    schema = table.schema
    pandas_meta = json.loads((schema.metadata or {}).get(b"pandas", b"{}"))
    obj = {
        "fields": [
            [
                f.name,
                str(f.type),
                f.nullable,
                sorted((k.hex(), v.hex()) for k, v in (f.metadata or {}).items()),
            ]
            for f in schema
        ],
        "pandas": {
            "index_columns": pandas_meta.get("index_columns"),
            "columns": [
                {k: c.get(k) for k in ("name", "pandas_type", "numpy_type", "metadata")}
                for c in pandas_meta.get("columns", [])
            ],
        },
        "meta": sorted(
            (k.hex(), v.hex()) for k, v in (schema.metadata or {}).items() if k != b"pandas"
        ),
        "rows": table.to_pylist(),
    }
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _digests(outputs: dict[str, pa.Table]) -> dict[str, str]:
    return {n: hashlib.sha256(canonical_bytes(t)).hexdigest() for n, t in outputs.items()}


def _run(fixture: str, route: Route, tmp_path: Path) -> dict[str, pa.Table]:
    tables, rels = FIXTURES[fixture]()
    result = run_pipeline(
        _config(tmp_path, tables, rels),
        dict(tables),
        engine_version="bd-e2",
        key_provider=key_provider(),
        auto_chunk=False,
        tuning=RunTuning(unified_slice=False),
        execution_mode=route,
    )
    return dict(result.outputs)


def _golden() -> dict[str, dict[str, str]]:
    return json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("fixture", "route"), CELLS, ids=[f"{f}-{r}" for f, r in CELLS])
def test_fk_lane_output_bytes(fixture: str, route: Route, tmp_path: Path) -> None:
    cell = f"{fixture}/{route}"
    outputs = _run(fixture, route, tmp_path)
    got = _digests(outputs)
    want = _golden().get(cell, {})
    if got != want:
        shown = {
            n: canonical_bytes(t).decode() for n, t in outputs.items() if got[n] != want.get(n)
        }
        pytest.fail(
            json.dumps(
                {
                    "cell": cell,
                    "digests": got,
                    "missing": sorted(set(want) - set(got)),
                    "differ": shown,
                }
            )
        )


def test_golden_has_exactly_the_cells() -> None:
    assert sorted(_golden()) == sorted(f"{f}/{r}" for f, r in CELLS)
