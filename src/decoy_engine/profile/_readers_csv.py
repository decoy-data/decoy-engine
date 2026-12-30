"""CSV `ProfileSource` reader and its row-count estimator.

Split out of `profile/_readers.py` to keep that module under the size goal.
`_readers` re-exports `CsvFileSource` and `estimate_csv_rows`, so import them
from there; this module only holds the CSV cluster. The read itself (dialect, headerless
width scan, lexeme converters) is `_csv_reader._read_csv_rows`, shared with `read_csv_source`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pandas as pd
import pyarrow as pa

from decoy_engine import fileaccess
from decoy_engine.config._csv_dialect import CsvDialect
from decoy_engine.fileaccess import FileAccess
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.profile._csv_reader import _read_csv_rows, csv_compression
from decoy_engine.profile._policy_bound import _PolicyBound

if TYPE_CHECKING:
    from decoy_engine.profile._readers import RowCount

# How many lines to sample when estimating a CSV's mean row width. Bounded so
# the estimate stays cheap even on a large object (local read, or one ranged
# fetch on cloud). Small samples are fine: the estimate is coarse by design.
_CSV_ESTIMATE_LINES = 1_000


@dataclass(frozen=True)
class CsvFileSource(_PolicyBound):
    """`ProfileSource` for a local CSV file.

    CSV has no footer, so the row count is an O(1) byte-size estimate:
    `(filesize - header_bytes) // mean_row_bytes`, with mean row width measured
    from a bounded header sample. The estimate is flagged (`exact=False`). The
    bounded sample is `pd.read_csv(nrows=...)`.

    `has_header` / `column_names` / `delimiter` mirror the `FileSource` fields
    (same contract) so a headerless or non-comma file profiles with the names
    its mask rules key on, not pandas' positional `0,1,2...`.
    """

    path: Path
    has_header: bool = True
    column_names: list[str] | None = None
    delimiter: str = ","
    lexeme_columns: tuple[str, ...] = ()
    access: FileAccess | None = field(default=None, compare=False, repr=False)
    field_key: str = field(default="source.path", compare=False)
    table: str = field(default="source", compare=False)

    def __post_init__(self) -> None:
        if self.access is None:
            object.__setattr__(self, "access", fileaccess.capture())

    def _read(self, nrows: int | None = None) -> pd.DataFrame:
        dialect = CsvDialect(
            self.has_header,
            tuple(self.column_names) if self.column_names is not None else None,
            self.delimiter,
            self.lexeme_columns,
        )
        return cast(
            pd.DataFrame,
            _read_csv_rows(
                self._handle,
                dialect,
                table=self.table,
                nrows=nrows,
                compression=csv_compression(self.path),
            ),
        )

    def row_count(self) -> RowCount:
        header_bytes = 0
        line_bytes: list[int] = []
        with self._handle() as handle:
            total = handle.stat().st_size
            with handle.open_binary() as fh:
                if self.has_header:
                    # A header row is not a data row; its bytes are excluded from
                    # the per-row mean. A headerless file has no such line to skip.
                    header_bytes = len(fh.readline())
                for _ in range(_CSV_ESTIMATE_LINES):
                    line = fh.readline()
                    if not line:
                        break
                    line_bytes.append(len(line))
        return estimate_csv_rows(total, header_bytes, line_bytes)

    def schema(self) -> pa.Schema:
        head = self._read(nrows=_CSV_ESTIMATE_LINES)
        return pa.Table.from_pandas(head, preserve_index=False).schema

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return self._read(nrows=sample_rows)

    def to_frame(self) -> pd.DataFrame:
        return self._read()


def estimate_csv_rows(total_bytes: int, header_bytes: int, line_bytes: list[int]) -> RowCount:
    """Estimate CSV data rows from file size and a bounded line-width sample.

    Divides the post-header byte budget by the mean sampled line width. The
    result is clamped to at least the number of sampled lines so a downstream
    bounded sample can never exceed the reported row count (the ColumnProfile
    `distinct_count <= row_count` invariant). Always flagged `exact=False`.
    """
    # Deferred: _readers imports this module, so a top-level import would cycle.
    from decoy_engine.profile._readers import RowCount

    sampled = len(line_bytes)
    if sampled == 0:
        # Header-only or empty file: zero data rows (estimate, but confidently so).
        return RowCount(0, exact=False)
    mean_row_bytes = sum(line_bytes) / sampled
    data_bytes = max(total_bytes - header_bytes, 0)
    estimate = int(data_bytes / mean_row_bytes) if mean_row_bytes > 0 else sampled
    return RowCount(max(estimate, sampled), exact=False)


def blank_lead(window: bytes) -> int:
    """The length of the blank lines before the header, with a BOM; 0 when there are none."""
    text = window.removeprefix(b"\xef\xbb\xbf")
    cut = text.rfind(b"\n", 0, len(text) - len(text.lstrip())) + 1
    return len(window) - len(text) + cut if cut else 0


def past_blank_lead(buffer: bytes, width: int, size: int) -> tuple[int, bytes]:
    """(bytes still to fetch, the sample). A blank-led object is sampled `width` bytes past its
    lead, so it is judged on the same bytes as the object without the blank lines."""
    lead = blank_lead(buffer)
    if not lead:
        return 0, buffer
    end = min(lead + width, size)
    if len(buffer) < end:
        return end - len(buffer), buffer
    cut = buffer[:end]
    return 0, cut if b"\n" in cut[lead:] else buffer  # a header longer than `width` keeps all


def _csv_row_count_from_window(size: int, window: bytes) -> RowCount:
    """Estimate CSV rows from the object size and a leading byte window.

    Splits the window into header + data lines to measure mean row width, then
    scales to the full object size, flagged and computed as the local CSV estimate is. Blank lines
    before the header count as neither header nor data, and a window that then holds the whole
    object is counted by its lines.
    """
    from decoy_engine.profile._readers import RowCount

    lead = blank_lead(window)
    lines = window[lead:].split(b"\n")
    if not lines:
        return RowCount(0, exact=False)
    if lead and len(window) >= size:
        return RowCount(sum(1 for line in lines[1:] if line.strip()), exact=False)
    header_bytes = lead + len(lines[0]) + 1  # + the split-stripped newline
    # Drop the header and a possibly-truncated final fragment; keep whole lines.
    data_lines = [len(line) + 1 for line in lines[1:-1] if line]
    return estimate_csv_rows(size, header_bytes, data_lines)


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
