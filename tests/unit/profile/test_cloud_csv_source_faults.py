"""A cloud CSV object that cannot be read is refused with the local reader's reasons."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.errors import PipelineValidationError
from decoy_engine.validation_result import CODES
from tests.unit.profile.test_cloud_to_frame_bounded import _serve, _source, _value_free

pytest.importorskip("botocore")

FAULTS = {
    "empty": (b"", CODES.SOURCE_FILE_EMPTY),
    "utf8-header": (b"zz_marker\xeb,v\n1,a\n", CODES.SOURCE_FILE_NOT_UTF8),
    "utf8-body": (b"id,v\n1,zz_marker\xeb\n", CODES.SOURCE_FILE_NOT_UTF8),
    "open-quote": (b'id,v\n1,"zz_marker\n2,b\n', CODES.SOURCE_FILE_UNTERMINATED_QUOTE),
    "open-quote-no-line-end": (b'id,v\n1,"zz_marker', CODES.SOURCE_FILE_UNTERMINATED_QUOTE),
}


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("read", ["to_frame", "sample", "schema"])
@pytest.mark.parametrize("fault", list(FAULTS))
def test_a_cloud_read_gives_the_reason_and_the_table(
    monkeypatch: pytest.MonkeyPatch, provider: str, read: str, fault: str
) -> None:
    data, code = FAULTS[fault]
    _serve(monkeypatch, provider, data)
    source: Any = _source(provider, "csv")
    source._table = "people"

    with pytest.raises(PipelineValidationError) as info:
        if read == "schema":
            source.schema()
        elif read == "sample":
            source.sample_frame(50)
        else:
            source.to_frame()

    error: Any = info.value
    assert (error.code, error.table) == (code, "people")
    _value_free(error)
    assert "zz_marker" not in str(error)
