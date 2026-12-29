"""A folder of Parquet part files read as one table.

Pattern: dataset discovery over a directory of files, as `pyarrow.dataset` does (files whose
name starts with `.` or `_` are not data), and a Spark file index, which lists once, filters
file names by a glob (`pathGlobFilter`) and reads that fixed list. Unlike both, every part must
have one schema: nothing is cast or filled.

`_listing` says what a part is, `_agree` whether the parts are one table, `_source` reads them.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from decoy_engine.profile.parts._listing import LocalPartsFolder
from decoy_engine.profile.parts._source import PartsLazySource

if TYPE_CHECKING:
    from decoy_engine.fileaccess import FileAccess

__all__ = ["PartsLazySource", "parts_source"]


def parts_source(
    path: str | Path,
    pattern: str,
    *,
    table: str,
    file_access: FileAccess | None = None,
    field_key: str = "source.path",
    read_as_text: tuple[str, ...] = (),
) -> PartsLazySource:
    """The lazy source over the files of folder `path` whose names match `pattern`
    (`*` any run of characters, `?` one). Nothing is read until facts or rows are asked for."""
    folder = Path(path)
    return PartsLazySource(
        folder,
        file_access,
        field_key,
        pattern=pattern,
        table=table,
        read_as_text=read_as_text,
        folder=LocalPartsFolder(str(folder), pattern, table, field_key),
    )
