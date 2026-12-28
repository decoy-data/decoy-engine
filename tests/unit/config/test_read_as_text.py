"""`read_as_text` on a source: what it takes, what stays out of a dump, and the two plan hashes."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from decoy_engine.config import PipelineConfig
from decoy_engine.config._sources import FileSource, GCSSource, S3Source
from decoy_engine.plan._compile import _hash_config

# The same config on the commit before the setting existed.
PLAIN_HASH = "ab60a62a161878804ad052d161361c96a9a8f5a0a82736e8837f7a056c0d05b7"
PLACES: dict[str, dict[str, Any]] = {
    "file": {"type": "file", "path": "x.parquet"},
    "s3": {"type": "s3", "bucket": "b", "key": "x.parquet"},
    "gcs": {"type": "gcs", "bucket": "b", "object": "x.parquet"},
}


def _dump(kind: str, **extra: Any) -> dict[str, Any]:
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {"t": {**PLACES[kind], "format": "parquet", **extra}},
        "targets": {"t": {"type": "file", "format": "csv", "path": "o.csv"}},
        "tables": [{"name": "t", "columns": [{"name": "k", "strategy": "passthrough"}]}],
    }
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("kind", PLACES)
@pytest.mark.parametrize("empty", [None, []])
def test_no_declared_column_leaves_the_dump_and_the_hash_as_they_were(
    kind: str, empty: list[str] | None
) -> None:
    before = _dump(kind)
    assert "read_as_text" not in before["sources"]["t"]
    after = _dump(kind, read_as_text=empty)
    assert after == before
    assert _hash_config(after) == _hash_config(before)


def test_the_hash_of_a_config_without_the_setting_is_pinned() -> None:
    assert _hash_config(_dump("file")) == PLAIN_HASH


def test_the_hash_names_the_declared_columns_and_not_the_place() -> None:
    declared = {kind: _hash_config(_dump(kind, read_as_text=["b", "a"])) for kind in PLACES}
    assert len(set(declared.values())) == 1
    assert declared["file"] != _hash_config(_dump("file"))
    assert declared["file"] == _hash_config(_dump("file", read_as_text=["a", "b", "a"]))
    assert declared["file"] != _hash_config(_dump("file", read_as_text=["a"]))


@pytest.mark.parametrize("bad", ["k", [""], [1], [None], {"k": True}])
def test_only_a_list_of_names_is_accepted(bad: Any) -> None:
    with pytest.raises(ValidationError):
        _dump("file", read_as_text=bad)


@pytest.mark.parametrize("model", [FileSource, S3Source, GCSSource])
@pytest.mark.parametrize("mode", ["validation", "serialization"])
def test_both_json_schemas_list_the_fields(model: Any, mode: Any) -> None:
    fields = model.model_json_schema(mode=mode)["properties"]
    assert {"type", "format", "read_as_text"} <= set(fields)
