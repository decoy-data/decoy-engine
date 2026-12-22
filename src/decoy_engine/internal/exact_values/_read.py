"""The public exact read of an Arrow table (stub, replaced in the next commit)."""

from __future__ import annotations

from collections.abc import Callable
from typing import NoReturn

import pandas as pd
import pyarrow as pa


def table_to_pandas_exact(
    table: pa.Table, *, on_unrepresentable: Callable[[str | None], NoReturn] | None = None
) -> pd.DataFrame:
    """Experimental: the data columns of `table` as pandas (stub: a plain conversion)."""
    return table.to_pandas()
