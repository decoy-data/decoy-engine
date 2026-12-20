"""redact strategy (engine-v2 S9): replace non-null values with a constant.

Logic carried from V1 `transforms/redact.py` (config key `redact_with`, default
"REDACTED"; nulls preserved; extension dtype dropped to object so the string
writes cleanly). No backend, no determinism keying.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.execution.work_order.exact_outputs import is_nested_child
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.exact_values import CellColumn, produced_array
from decoy_engine.internal.pandas_compat import arrow_to_series
from decoy_engine.kernel import redact_array
from decoy_engine.plan._types import ColumnSeed

_DEFAULT_REDACT_WITH = "REDACTED"

# Arrow type to the nullable pandas dtype the frame holds. A float literal stays NumPy float64,
# which already carries its nulls as NaN.
_FRAME_DTYPES = {pa.int64(): pd.Int64Dtype(), pa.bool_(): pd.BooleanDtype()}


def redact_with_of(cfg: dict[str, Any]) -> Any:
    """The replacement value `run` writes: `redact_with`, else the default."""
    return cfg.get("redact_with", _DEFAULT_REDACT_WITH)


def redact_with_is_string(cfg: dict[str, Any]) -> bool:
    """Whether `run` writes a string: the one rule the native requirements, the chunked schema
    rule and the chunked source-type gate share. The native kernels take strings only. On the
    pandas routes a literal `redact_keeps_type` admits has a fixed type."""
    return isinstance(redact_with_of(cfg), str)


def redact_output_type(redact_with: Any) -> pa.DataType:
    """The Arrow type `redact_array` gives the literal. `from_pandas` matches its own inference,
    which reads degenerate scalars (None, NaN) as nulls rather than typed values."""
    return pa.array([redact_with], from_pandas=True).type


def redact_keeps_type(redact_with: Any) -> bool:
    """Whether `run` writes the literal's type to the frame: a plain int in the int64 range, a
    float that is not NaN, or a bool. Config literals are plain Python scalars."""
    kind = type(redact_with)
    if kind not in (int, float, bool):
        return False
    if kind is int and not -(2**63) <= redact_with < 2**63:
        return False
    return redact_output_type(redact_with) in (pa.int64(), pa.float64(), pa.bool_())


class RedactHandler:
    """Replace every non-null value in the column with a fixed string."""

    name: str = "redact"
    namespace_required: bool = False
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (option("redact_with", "str", "XXXX"),)
    offer_in_wizard: bool = True

    def output_string_width(self, provider_config: Sequence[tuple[str, Any]]) -> int | None:
        """The UTF-8 width of every non-null cell `run` writes, None when it is not a str."""
        value = redact_with_of(provider_config_to_dict(provider_config))
        return len(value.encode("utf-8")) if isinstance(value, str) else None

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        cfg = provider_config_to_dict(plan.provider_config)
        redact_with = redact_with_of(cfg)
        col = df[column]
        try:
            masked = redact_array(pa.array(col, from_pandas=True), redact_with=redact_with)
        except pa.ArrowException:
            cells = CellColumn()
            for missing in col.isna():
                cells.append(None if missing else redact_with)
            df[column] = produced_array(cells)
        else:
            if redact_keeps_type(redact_with) and not is_nested_child(ctx):
                # A Python list loses the integer type when the column holds a null, and every
                # later reader of the frame reads this column. `.array` keeps the write by position.
                typed = masked.cast(redact_output_type(redact_with))
                df[column] = arrow_to_series(
                    typed,
                    on_unrepresentable=source_column_unrepresentable(),
                    types_mapper=_FRAME_DTYPES.get,
                    name=column,
                ).array
            else:
                cells = CellColumn()
                for cell in masked.to_pylist():
                    cells.append(cell)
                df[column] = produced_array(cells)
        return df, []
