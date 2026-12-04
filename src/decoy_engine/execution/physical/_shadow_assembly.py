"""Whole-column output reconciliation for the shadow coordinator's per-node loop.

Split out of `_shadow_coordinator.py` to keep that orchestration module under its
600-LOC cap (the same reason `_shadow_generation` / `_shadow_mixed` /
`_shadow_full_frame` were split out). `_assemble_column` is a pure function --
it reconciles a native operator's concatenated per-batch output onto the pandas
oracle's own schema-inference for this slice's degenerate shapes -- so it lives
here with the strategy-classification constants it reads.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine._arrow_types import TextWidthState, array_chunks, is_text, join_text_parts
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._row_errors import RowError, RowErrorRecord
from decoy_engine.execution._strategies import top_code_warning
from decoy_engine.execution.native._fpe_route import fpe_config_from_params, fpe_residual_warnings
from decoy_engine.execution.native._operator_params import FpeParams, TextMaskParams, TopCodeParams
from decoy_engine.execution.native._text_mask_route import text_mask_sub_floor_warning

if TYPE_CHECKING:
    from decoy_engine.execution.physical._plan import ExecutionBinding
    from decoy_engine.execution.physical._shadow_operators import OperatorCallEvidence
    from decoy_engine.generation.pool._events import QualityWarning

__all__ = [
    "assemble_column",
    "batch_when_mask",
    "fpe_node_warnings",
    "per_node_warnings",
    "rebase_row_errors",
    "text_mask_node_warnings",
    "top_code_node_warnings",
]

# Tokenizing strategies build a fresh column: empty -> float64, all-null -> null,
# else -> string (passthrough is separate). bucket_perturb differs ONLY on empty
# (it passes its source object series through -> Arrow null), so it is split out.
# group_key never emits all-null (a null cell keys on "None") but its empty ->
# float64 rule matches, so it belongs here (the empty golden pins this).
# date_shift assigns a fresh list (`df[column] = out`), so it is tokenizing too.
# Derived from the operator registry (`full_frame_assembly`); edit the registry.
_TOKENIZING_STRATEGIES = frozenset(
    spec.strategy for spec in OPERATORS.values() if spec.full_frame_assembly == "tokenizing"
)
_NULL_ON_EMPTY_STRATEGIES = frozenset(
    spec.strategy for spec in OPERATORS.values() if spec.full_frame_assembly == "null_on_empty"
)


def assemble_column(
    strategy: str,
    parts: list[pa.Array | pa.ChunkedArray],
    *,
    output_type: pa.DataType | None = None,
) -> pa.Array | pa.ChunkedArray:
    """Reconcile the concatenated native output onto the oracle's own
    pandas-round-trip schema for this slice's two degenerate shapes (C3): a
    zero-row column and an all-null (non-empty) column. `_batches` always
    returns at least one batch, so `parts` is never empty.

    Reads the type off `combined` itself (the REAL Arrow array the native
    operator produced), not a profile-resolved label: a profile built via a
    pandas read reports a null-bearing integer column as `float64` already
    (pandas' own int+NaN promotion happening one layer up, at profiling
    time), while the resident Arrow array the coordinator actually operates
    on stays `int64` with a validity bitmap -- Arrow has no trouble
    representing that. Using the array's own type is what makes this
    reconciliation track the oracle's real behavior instead of the
    profiler's.

    `output_type` is the compiled field type of a date_shift node. A non-text field (a typed
    date) keeps the native array's type; zero rows give `double`, as the oracle's pandas round
    trip does. `None` keeps the text rules below.
    """
    if output_type is not None and not is_text(output_type):
        combined = join_text_parts(parts)
        return pa.array([], type=pa.float64()) if len(combined) == 0 else combined
    if strategy not in _TOKENIZING_STRATEGIES and strategy not in _NULL_ON_EMPTY_STRATEGIES:
        # passthrough is value-identity: every pandas-built route writes the column as the source
        # holds it (UF-DOMAIN S1, `table_from_pandas_keeping_source_types`), so the shadow output
        # is the native column, with text narrowed by the O3 rule as the assembler does. Text
        # keeps the chunks the narrowing made: one array over 2 GiB cannot hold 32-bit offsets.
        if parts and is_text(parts[0].type):
            chunks = [chunk for part in parts for chunk in array_chunks(part)]
            return TextWidthState().observe_column(pa.chunked_array(chunks))
        return join_text_parts(parts)
    # A part can carry several text pieces; the total stays chunked when it would not fit 32-bit offsets.
    combined = join_text_parts(parts)
    n = len(combined)
    if strategy in _TOKENIZING_STRATEGIES:
        # redact / truncate / hash emit strings the native kernel produced: an
        # empty column round-trips through the pandas oracle as `float64`, an
        # all-null one as `null`, a normal one stays exactly as produced.
        if n == 0:
            return pa.array([], type=pa.float64())
        return pa.nulls(n, type=pa.null()) if combined.null_count == n else combined
    # empty + all-null -> null, else string
    return pa.nulls(n, type=pa.null()) if combined.null_count == n else combined


def fpe_node_warnings(
    binding: ExecutionBinding, source: pa.Table, column: str
) -> list[QualityWarning]:
    """An fpe node's residual-risk warnings, computed once from the WHOLE source column (the
    unified route's oracle invocation scope, C6a §3e); `[]` for any other operator. The kernel
    computes no warnings and they never ride the output, so the fingerprint is unchanged."""
    params = binding.params
    if not isinstance(params, FpeParams):
        return []
    return list(
        fpe_residual_warnings(
            source.column(column), config=fpe_config_from_params(params), column=column
        )
    )


def text_mask_node_warnings(
    binding: ExecutionBinding, notices: Mapping[str, int], column: str
) -> list[QualityWarning]:
    """A text_mask node's one aggregate sub-floor warning, built from `notices` accumulated across
    this column's batches (the unified route's oracle invocation scope is the whole column, C6b-i);
    `[]` for any other operator or when no sub-floor span was handled. The counts come from the
    masking the kernel actually did (transported on `StepResult`), not recomputed, and the warning
    never rides the output, so the fingerprint is unchanged."""
    if not isinstance(binding.params, TextMaskParams) or not notices:
        return []
    return [
        text_mask_sub_floor_warning(
            notices, policy=binding.params.sub_floor_span_policy, column=column
        )
    ]


def top_code_node_warnings(
    binding: ExecutionBinding, column: str, evidence: OperatorCallEvidence
) -> list[QualityWarning]:
    """A top_code node's one aggregate warning, from the over and under counts accumulated across
    this column's batches (the oracle's whole-column scope); `[]` for any other operator or when
    nothing was generalized. The warning never rides the output."""
    if not isinstance(binding.params, TopCodeParams):
        return []
    warning = top_code_warning(column, evidence.top_code_over, evidence.top_code_under)
    return [] if warning is None else [warning]


def per_node_warnings(
    binding: ExecutionBinding, source: pa.Table, column: str, evidence: OperatorCallEvidence
) -> list[QualityWarning]:
    """Every Python-computed warning a node contributes after its batch loop: fpe's residual-risk
    warnings (from the whole source column) and text_mask's one aggregate sub-floor warning (from
    the counts accumulated on `evidence`). One call keeps the coordinator's per-node epilogue a
    single line; both sources ride `ExecutionResult.warnings`, never the output."""
    return [
        *fpe_node_warnings(binding, source, column),
        *text_mask_node_warnings(binding, evidence.text_mask_sub_floor_notices, column),
        *top_code_node_warnings(binding, column, evidence),
    ]


def batch_when_mask(
    when_masks: Mapping[str, pa.Array] | None, node_id: str, row_offset: int, num_rows: int
) -> pa.Array | None:
    """The batch's slice of a node's whole-table `when:` mask, or `None` for a node with no
    mask. `row_offset` is the batch's table-global start, so the slice lines up with the batch."""
    if not when_masks or node_id not in when_masks:
        return None
    return when_masks[node_id].slice(row_offset, num_rows)


def rebase_row_errors(
    table: str, batch_errors: Iterable[RowError], row_offset: int
) -> list[RowErrorRecord]:
    """Attribute a batch's local row errors to `table` and rebase their indices to table-global
    positions: the oracle records `row_index` over the whole column."""
    return [
        RowErrorRecord(
            table=table,
            column=e.column,
            row_index=e.row_index + row_offset,
            trigger=e.trigger,
            reason=e.reason,
        )
        for e in batch_errors
    ]
