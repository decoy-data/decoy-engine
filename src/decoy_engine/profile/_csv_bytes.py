"""The one bytes seam of the CSV reader (`_csv_reader`), for bytes the caller already holds."""

from __future__ import annotations

from typing import Any

import pandas as pd

from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.profile._csv_reader import CsvDialect, _read_csv_rows


def read_csv_bytes(
    raw: bytes,
    *,
    table: str,
    field_key: str = "lookup.file",
    **options: Any,
) -> pd.DataFrame:
    """Parse CSV bytes the caller already holds.

    With no option every cell is exact text. `dtype`, `exact_text` and `column_types` mean what
    they mean for `read_csv_source`; `columns` and `compression` are not taken here.

    The one bytes seam of the CSV reader (a pinned lookup file is read once through the file
    policy, then parsed from the plan's bytes with no second open). One fixed dialect: comma
    delimiter, a header row, UTF-8 (a BOM is stripped). It goes through `_read_csv_rows` over a `MemoryHandle`, so it shares the reader's
    parse and its strict failure handling: a malformed file raises `FileAccessReadError` naming
    only `field_key`, never a cell. `table` names the source in any `PipelineValidationError`.
    """
    if not options.keys() <= {"dtype", "exact_text", "column_types"}:
        raise TypeError("read_csv_bytes: takes only dtype, exact_text and column_types")
    handle = MemoryHandle(raw, field_key)
    frame = _read_csv_rows(
        lambda: handle,
        CsvDialect(has_header=True),
        table=table,
        compression=None,
        refuse_decoder=False,
        **(options or {"exact_text": True}),
    )
    assert isinstance(frame, pd.DataFrame)  # noqa: S101 - chunksize is None
    return frame


__all__ = ["read_csv_bytes"]
