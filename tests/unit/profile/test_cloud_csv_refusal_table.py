"""`.table` of a cloud CSV refusal is the caller's table, or empty; never the provider's name."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.errors import PipelineValidationError
from tests.unit.profile.test_cloud_to_frame_bounded import _serve, _source

pytest.importorskip("botocore")

FAULTS = {"nul": b"id,v\n1,a\x00\n", "empty": b"", "utf8": b"id,v\n1,a\xeb\n"}


@pytest.mark.parametrize("table", [None, "people"], ids=["no-table", "table"])
@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("read", ["to_frame", "sample", "schema"])
@pytest.mark.parametrize("fault", list(FAULTS))
def test_the_table_field_holds_the_table_or_nothing(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str, fault: str, table: str | None
) -> None:
    _serve(monkeypatch, provider, FAULTS[fault])
    source: Any = _source(provider, "csv")
    source._table = table

    with pytest.raises(PipelineValidationError) as info:
        if read == "schema":
            source.schema()
        elif read == "sample":
            source.sample_frame(50)
        else:
            source.to_frame()

    assert info.value.table == table
