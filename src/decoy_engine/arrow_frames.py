"""Public home of the Arrow-to-pandas conversion names (SOURCE-READ-BOUNDARY S1b).

A thin wrapper, like `decoy_engine.providers`: the implementation stays in
`decoy_engine.internal.pandas_compat`, so the root package imports from here and not from
`internal`. The names are experimental. The converters take a required `on_unrepresentable(column)`
callback that must raise; `table_to_pandas_exact` takes it as an optional keyword.
"""

from __future__ import annotations

from decoy_engine.internal.exact_values import table_to_pandas_exact
from decoy_engine.internal.pandas_compat import (
    arrow_to_frame,
    arrow_to_frame_pair,
    arrow_to_series,
    widened_columns,
)

__all__ = [
    "arrow_to_frame",
    "arrow_to_frame_pair",
    "arrow_to_series",
    "table_to_pandas_exact",
    "widened_columns",
]
