"""A linked job with a declared type on a column that is not a key, or a `redact` with a number,
writes to a sink that asks for its written keys to be checked, and writes what the resident run
gives: the types, the values, the empty cells and the cast counts. All values are made up.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig, written_keys_admitted
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.profile import build_lazy_source
from tests.unit.execution.post_scan import test_written_keys as written

ROWS, PARENTS = 400, 40
INTEGER = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
DATE = {"logical_type": "date", "parse_format": {"id": "date/iso8601/v1"}}

# name -> the source cells of the non-key column and what the config says of it
_CELLS: dict[str, tuple[list[str], dict[str, Any]]] = {
    "integer": ([str(i % 7) if i % 11 else "" for i in range(ROWS)], INTEGER),
    "integer_null_policy": (
        [str(i) if i % 13 else "x" for i in range(ROWS)],
        {**INTEGER, "error_policy": "null"},
    ),
    "integer_all_empty": ([""] * ROWS, INTEGER),
    "text": ([f"NA{i}" if i % 5 else "NA" for i in range(ROWS)], TEXT),
    "date": ([f"2020-01-{i % 28 + 1:02d}" if i % 9 else "" for i in range(ROWS)], DATE),
    "redact_number": (
        [f"v{i}" if i % 9 else "" for i in range(ROWS)],
        {"strategy": "redact", "provider_config": {"redact_with": 0}},
    ),
    "redact_fraction": (
        [f"v{i}" if i % 9 else "" for i in range(ROWS)],
        {"strategy": "redact", "provider_config": {"redact_with": 1.5}},
    ),
    "redact_number_all_empty": (
        [""] * ROWS,
        {"strategy": "redact", "provider_config": {"redact_with": 0}},
    ),
    "redact_fraction_all_empty": (
        [""] * ROWS,
        {"strategy": "redact", "provider_config": {"redact_with": 1.5}},
    ),
}
# The type a sink is given for a column empty in every row: the replacement's.
_EMPTY_TYPES = {"redact_number_all_empty": pa.int64(), "redact_fraction_all_empty": pa.float64()}


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(written.SECRET_VAR, "5a" * 32)


def _job(tmp_path: Path, cells: str, keys: str, fmt: str) -> dict[str, Any]:
    values, declared = _CELLS[cells]
    parent_ids = [f"pat{i:07d}" for i in range(PARENTS)]
    tables = {
        "p": pa.table({"id": parent_ids}),
        "c": pa.table(
            {
                "pid": [parent_ids[i % PARENTS] for i in range(ROWS)],
                "v": pa.array([v or None for v in values], pa.string()),
            }
        ),
    }
    sources = {}
    for name, table in tables.items():
        path = tmp_path / f"{name}.{fmt}"
        if fmt == "csv":
            pacsv.write_csv(table, path)
        else:
            pq.write_table(table, path)
        sources[name] = {"type": "file", "format": fmt, "path": str(path)}
        if fmt == "csv":
            sources[name]["has_header"] = True
    key: dict[str, Any] = {"strategy": keys, "namespace": "k"}
    if keys == "fpe":
        key["provider_config"] = {"charset": "alphanum"}
    column = {"name": "v", "strategy": "passthrough", **declared}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{written.SECRET_VAR}"},
        "sources": sources,
        "tables": [
            {"name": "p", "columns": [{"name": "id", **key}]},
            {"name": "c", "columns": [{"name": "pid", **key}, column]},
        ],
        "relationships": [written._link("p", "id", "c", "pid", "k")],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"{tmp_path}/o-{n}.parquet"}
            for n in tables
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _run(config: dict[str, Any], **kwargs: Any) -> Any:
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    return run_pipeline(config, sources, engine_version="typed-keys", **kwargs)


@pytest.mark.parametrize("fmt", ["parquet", "csv"])
@pytest.mark.parametrize(
    ("keys", "route"), [("hash", "out_of_core"), ("fpe", "sequential")], ids=["disk", "in_order"]
)
@pytest.mark.parametrize("cells", _CELLS)
def test_a_sink_run_writes_what_the_resident_run_does(
    cells: str, keys: str, route: str, fmt: str, tmp_path: Path
) -> None:
    config = _job(tmp_path, cells, keys, fmt)
    lazy = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    assert written_keys_admitted(config, lazy)
    whole = _run(config)
    sink = written.WrittenSink()

    streamed = _run(config, sink=sink)

    assert streamed.quality_metrics["execution"]["execution_mode"] == route
    assert streamed.outputs == {} and sink.committed
    for name, table in whole.outputs.items():
        got = sink.tables[name]
        expected = table.schema.remove_metadata()
        for index, field in enumerate(expected):
            # A column empty in every row has no type of its own in a resident table; a sink
            # was given the replacement's type before the first row was read.
            if pa.types.is_null(field.type) and cells in _EMPTY_TYPES:
                expected = expected.set(index, field.with_type(_EMPTY_TYPES[cells]))
        assert got.schema.remove_metadata() == expected, name
        assert got.to_pydict() == table.to_pydict(), name
    for key in ("declared_casting", "post_scan_integrity"):
        ours, theirs = streamed.quality_metrics.get(key), whole.quality_metrics.get(key)
        if key == "post_scan_integrity":
            ours, theirs = (ours or {}).get("verdict"), (theirs or {}).get("verdict")
        assert ours == theirs, key
    assert "post_scan_gate_deferred" not in streamed.quality_metrics


@pytest.mark.parametrize(
    "declared",
    [
        {**INTEGER, "error_policy": "quarantine"},
        {
            "logical_type": "decimal",
            "parse_format": {"id": "decimal/ascii-dot/v1"},
            "precision": 10,
            "scale": 2,
        },
        {**INTEGER, "output_format": {"id": "integer/ascii/v1", "width": 6, "pad": "0"}},
    ],
    ids=["quarantine", "decimal", "output_format"],
)
def test_a_declaration_that_needs_the_whole_output_is_not_admitted(
    declared: dict[str, Any], tmp_path: Path
) -> None:
    config = _job(tmp_path, "integer", "hash", "parquet")
    config["tables"][1]["columns"][1] = {"name": "v", "strategy": "passthrough", **declared}
    lazy = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}

    assert not written_keys_admitted(config, lazy)


def test_a_sequential_run_holds_no_cast_batch_when_it_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route evicts a table's frame after it writes it, and its whole cast batch with it, whether
    or not a column check judged the table."""
    from decoy_engine.declared_casting._boundary import DeclaredCastRun

    monkeypatch.setenv(written.SECRET_VAR, "5a" * 32)
    held: list[tuple[str, ...]] = []
    real = DeclaredCastRun.finish

    def finish(self: DeclaredCastRun) -> Any:
        held.append(tuple(self._whole))
        return real(self)

    monkeypatch.setattr(DeclaredCastRun, "finish", finish)
    config = _job(tmp_path, "integer", "fpe", "parquet")

    result = _run(config, sink=written.WrittenSink())

    assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
    assert held == [()]
