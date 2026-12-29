"""A folder of Parquet parts with `read_as_text`: each part's whole numbers as their digits."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import run_pipeline
from decoy_engine.profile._lazy_build import build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.profile._parts_support import config, descriptor

WIDE = 2**53 + 1


def _folder(tmp_path: Path, *parts: pa.Array) -> dict[str, object]:
    folder = tmp_path / "t"
    folder.mkdir()
    for number, ids in enumerate(parts):
        rows = pa.table({"id": ids, "n": pa.array(range(len(ids)), pa.int64())})
        pq.write_table(rows, folder / f"part-{number}.parquet")
    return descriptor(folder, parts=True) | {"read_as_text": ["id"]}


def _two_widths(tmp_path: Path) -> dict[str, object]:
    """The parts store the ID in two integer types, which is one type once it is text."""
    return _folder(tmp_path, pa.array([7, None], pa.int32()), pa.array([WIDE], pa.int64()))


def test_every_reader_gives_the_digits(tmp_path: Path) -> None:
    source = build_lazy_source("t", _two_widths(tmp_path))
    assert source is not None
    digits = ["7", None, str(WIDE)]
    assert source.schema.field("id").type == pa.string()
    assert source.to_table().column("id").to_pylist() == digits
    assert source.to_table(["id"]).column("id").to_pylist() == digits
    assert source.to_table(["n"]).num_rows == 3
    streamed = pa.Table.from_batches(source.iter_batches(2))
    assert streamed.column("id").to_pylist() == digits
    opened = source.open_batches(2, columns=["id"])
    try:
        assert opened.facts.schema.field("id").type == pa.string()
        assert pa.Table.from_batches(opened.batches).column("id").to_pylist() == digits
    finally:
        opened.close()


def test_a_folder_masks_like_the_same_ids_in_a_csv_file(tmp_path: Path) -> None:
    csv = tmp_path / "t.csv"
    csv.write_text(f"id,n\n7,0\n{WIDE},0\n")
    rules = [
        {
            "name": "t",
            "columns": [
                {"name": "id", "strategy": "hash", "namespace": "ids"},
                {"name": "n", "strategy": "redact"},
            ],
        }
    ]
    sources = [
        _folder(tmp_path, pa.array([7], pa.int32()), pa.array([WIDE], pa.int64())),
        {"type": "file", "format": "csv", "path": str(csv), "has_header": True},
    ]
    masked = []
    for source in sources:
        job = config({"t": source}, rules, tmp_path)
        masked.append(
            run_pipeline(
                job,
                {"t": build_lazy_source("t", source)},
                engine_version="t",
                key_provider=THROWAWAY_KEY_PROVIDER,
            )
        )
    from_parts, from_csv = (run.outputs["t"].column("id").to_pylist() for run in masked)
    assert from_parts == from_csv
    assert "7" not in from_parts


@pytest.mark.parametrize("read", ["schema", "to_table"])
def test_a_fraction_in_any_part_is_refused(tmp_path: Path, read: str) -> None:
    found = _folder(tmp_path, pa.array([1], pa.int64()), pa.array([1.5], pa.float64()))
    source = build_lazy_source("t", found)
    with pytest.raises(PipelineValidationError) as raised:
        source.schema if read == "schema" else source.to_table()
    assert raised.value.code == reasons.config.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED
