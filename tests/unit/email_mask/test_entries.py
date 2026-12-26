"""T4e: every entry that compiles refuses a bad `email_mask` config before it reads a source."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import run_mask_pipeline_chunked, run_pipeline
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.plan import PlanCompileError
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.email_mask._support import ENDS, REFUSED_JOBS, column, job

# The declared-cast boundary of a run reads these lone keys before the plan rules do.
_CAST_CODE = {
    "column error_policy": "declared_cast_contract_invalid",
    "column output_format": "declared_cast_format_unknown",
    "column sentinel_to_null": "declared_cast_contract_invalid",
}

# Chunked cells that do not end in the chunk-safety gate on an `email_mask` table.
_OTHER_CHUNKED_CODE = {
    ("parent hash", "chunked"): ENDS,
    ("parent hash", "native chunked"): ENDS,
    ("self reference", "chunked"): "chunked_fk_orphan_policy_not_remap",
    ("self reference", "native chunked"): "chunked_fk_orphan_policy_not_remap",
}


class _Unread(Mapping):
    """Sources whose every table read fails the test."""

    def __getitem__(self, key: str) -> pa.Table:
        raise AssertionError("a source was read")

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0


class _Chunks:
    """One chunk of the masked table's declared columns, and whether it was pulled."""

    def __init__(self, table: dict[str, Any]) -> None:
        self.read = False
        self.schema = pa.schema([(c["name"], pa.string()) for c in table["columns"]])

    def __iter__(self) -> Iterator[pa.Table]:
        self.read = True
        yield pa.table({name: ["x"] for name in self.schema.names}, schema=self.schema)


def _pipeline(mode: str) -> Callable[[dict[str, Any]], object]:
    return lambda config: run_pipeline(
        config,
        _Unread(),
        engine_version="t",
        execution_mode=mode,
        key_provider=THROWAWAY_KEY_PROVIDER,
    )


def _chunked(config: dict[str, Any], chunks: _Chunks) -> object:
    return list(
        run_mask_pipeline_chunked(
            config,
            chunks,
            table=config["tables"][0]["name"],
            engine_version="t",
            source_schema=chunks.schema,
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    )


def _native_chunked(config: dict[str, Any], chunks: _Chunks) -> object:
    return list(
        run_mask_chunked(
            config,
            chunks,
            table=config["tables"][0]["name"],
            engine_version="t",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    )


_PIPELINE = ("full_frame", "sequential", "auto", "stream")
_CHUNKED = {"chunked": _chunked, "native chunked": _native_chunked}


@pytest.mark.parametrize("mode", _PIPELINE)
@pytest.mark.parametrize(
    ("name", "config", "code"),
    [case[:3] for case in REFUSED_JOBS],
    ids=[case[0] for case in REFUSED_JOBS],
)
def test_the_pipeline_refuses_before_it_reads(
    mode: str, name: str, config: dict[str, Any], code: str
) -> None:
    with pytest.raises(PlanCompileError) as caught:
        _pipeline(mode)(config)
    assert str(caught.value.code) == _CAST_CODE.get(name, code).removeprefix("plan.")


@pytest.mark.parametrize("entry", sorted(_CHUNKED))
@pytest.mark.parametrize(
    ("name", "config", "code"),
    [case[:3] for case in REFUSED_JOBS],
    ids=[case[0] for case in REFUSED_JOBS],
)
def test_a_chunked_entry_refuses_before_any_output(
    entry: str, name: str, config: dict[str, Any], code: str
) -> None:
    chunks = _Chunks(config["tables"][0])
    with pytest.raises(PlanCompileError) as caught:
        _CHUNKED[entry](config, chunks)
    # A masked table that runs `email_mask` is refused by the chunk-safety gate, with no chunk
    # pulled. A table that does not is compiled after its first chunk, where the rule applies.
    expected = _OTHER_CHUNKED_CODE.get(
        (name, entry), _CAST_CODE.get(name, "strategy_not_chunk_safe")
    )
    assert str(caught.value.code) == expected.removeprefix("plan.")
    assert chunks.read is (name == "parent hash")


@pytest.mark.parametrize("mode", ["full_frame", "sequential", "auto"])
def test_a_column_that_is_not_text_is_refused_by_shape(mode: str, tmp_path: Path) -> None:
    source = pa.table({"email": pa.array([1, 2], type=pa.int64())})
    path = tmp_path / "s.parquet"
    pq.write_table(source, path)
    config = job(column())
    config["sources"]["users"] = {"type": "file", "format": "parquet", "path": str(path)}
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(
            config,
            {"users": source},
            engine_version="t",
            execution_mode=mode,
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    assert str(caught.value.code) == "column_shape_mismatch"
