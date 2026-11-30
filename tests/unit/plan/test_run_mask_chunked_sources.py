"""`run_mask_chunked(sources=)`: the caller's schemas reach the chunked compile.

The keyword carries the other tables of the config and the masked table's own schema when the
input holds no chunk. A first chunk always outranks the caller's schema for the masked table.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_mask_chunked
from decoy_engine.contracts.column_shape import SourceFacts
from decoy_engine.plan import PlanCompileError
from tests.native._chunked_entry_support import key_provider

FLOAT = pa.schema([("x", pa.float64())])
TEXT = pa.schema([("x", pa.string())])


def _table(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "columns": [{"name": "x", "strategy": "bucketize", "provider_config": {"width": 10}}],
    }


def _config(*names: str) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "tables": [_table(n) for n in names],
        "relationships": [],
        "namespaces": {},
    }


def _facts(**schemas: pa.Schema) -> SourceFacts:
    return SourceFacts(schemas=schemas)


def _run(config: dict[str, Any], chunks: list[pa.Table], **kw: Any) -> list[pa.Table]:
    return list(
        run_mask_chunked(
            config, chunks, table="t", engine_version="t", key_provider=key_provider(), **kw
        )
    )


def test_a_other_table_schema_lets_a_two_table_config_run() -> None:
    chunk = pa.table({"x": pa.array([1.5, 22.5], pa.float64())})
    out = _run(_config("t", "u"), [chunk], sources=_facts(u=FLOAT))
    assert sum(t.num_rows for t in out) == 2


def test_b_zero_chunks_keep_the_callers_schema_for_the_masked_table() -> None:
    assert _run(_config("t"), [], sources=_facts(t=FLOAT)) == []


def test_c_first_chunk_schema_outranks_the_callers_schema() -> None:
    # A text schema for `x` would refuse bucketize, so the run passes only if the chunk wins.
    chunk = pa.table({"x": pa.array([1.5, 22.5], pa.float64())})
    out = _run(_config("t"), [chunk], sources=_facts(t=TEXT))
    assert sum(t.num_rows for t in out) == 2


@pytest.mark.parametrize("sources", [None, _facts()], ids=["none", "empty-facts"])
def test_d_without_facts_every_case_is_refused(sources: SourceFacts | None) -> None:
    chunk = pa.table({"x": pa.array([1.5], pa.float64())})
    with pytest.raises(PlanCompileError) as two_tables:
        _run(_config("t", "u"), [chunk], sources=sources)
    assert two_tables.value.code == "column_shape_required"
    with pytest.raises(PlanCompileError) as zero_chunks:
        _run(_config("t"), [], sources=sources)
    assert zero_chunks.value.code == "column_shape_required"


def test_e_empty_input_with_an_undeclared_column_is_refused_like_the_pipeline_entry() -> None:
    from decoy_engine import run_mask_pipeline_chunked

    wide = pa.schema([("x", pa.float64()), ("extra", pa.int64())])
    with pytest.raises(Exception) as pipeline:
        list(
            run_mask_pipeline_chunked(
                _config("t"),
                [],
                table="t",
                source_schema=wide,
                engine_version="t",
                key_provider=key_provider(),
            )
        )
    with pytest.raises(Exception) as native:
        _run(_config("t"), [], sources=_facts(t=wide))
    assert getattr(pipeline.value, "code", None) == "source_file.undeclared_column"
    assert getattr(native.value, "code", None) == getattr(pipeline.value, "code", None)


def test_f_empty_input_with_duplicate_field_names_is_refused_like_the_pipeline_entry() -> None:
    from decoy_engine import run_mask_pipeline_chunked

    dup = pa.schema([("x", pa.float64()), ("x", pa.float64())])
    with pytest.raises(Exception) as pipeline:
        list(
            run_mask_pipeline_chunked(
                _config("t"),
                [],
                table="t",
                source_schema=dup,
                engine_version="t",
                key_provider=key_provider(),
            )
        )
    with pytest.raises(Exception) as native:
        _run(_config("t"), [], sources=_facts(t=dup))
    assert type(native.value) is type(pipeline.value)
