"""Arrow type predicates, the type walker and the exact key cast, shared across layers (bottom
leaf; imports only pyarrow).

`string` and `large_string` are the same logical UTF-8 type with 32-bit or 64-bit offsets, and
a parquet read keeps whichever the file declared, so every check for "text" must accept both.

`exact_key_cast` is the cast the out-of-core FK join uses to unify one output column's chunk
types (`cast_fk_chunk`). It is not a matching rule: which key values are equal is decided by the
join tokens in `decoy_engine.internal.fk_tokens`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from itertools import pairwise
from typing import Any, Final

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

# Calendar years 1 to 9999 as day counts since 1970-01-01 (the date32 value). The one definition:
# the date contracts and the canary derive their ranges from these.
CALENDAR_FIRST_DAY_NUMBER = -719_162
CALENDAR_LAST_DAY_NUMBER = 2_932_896

# The fixed read buffer of a bounded Parquet open.
INPUT_BUFFER_BYTES = 8 * 1024 * 1024


# The native-hash kernel's admitted input set (decoy-engine-native/src/canonicalize.rs::
# is_admitted_type), mirrored exactly: a value the compiled derive_batch can canonicalize without
# falling back to the pure-Python per-value path. Float and a tz-naive timestamp are NOT
# admitted; a tz-AWARE timestamp is (any unit).
_ADMITTED_NATIVE_HASH_TYPES = (
    pa.utf8(),
    pa.large_utf8(),
    pa.bool_(),
    pa.int8(),
    pa.int16(),
    pa.int32(),
    pa.int64(),
    pa.uint8(),
    pa.uint16(),
    pa.uint32(),
    pa.uint64(),
)


def is_admitted_native_hash_type(arrow_type: pa.DataType) -> bool:
    """Whether `arrow_type` is in the compiled hash kernel's admitted set."""
    if pa.types.is_timestamp(arrow_type):
        return arrow_type.tz is not None
    return arrow_type in _ADMITTED_NATIVE_HASH_TYPES


def is_variable_width(arrow_type: pa.DataType) -> bool:
    """True for a type whose cells have no fixed bit width (text, binary, lists)."""
    try:
        arrow_type.bit_width  # noqa: B018 (variable-width types raise)
    except ValueError:
        return True
    return False


def is_date_leaf(t: pa.DataType) -> bool:
    """True for `date32`, `date64` and `timestamp`: the types whose cells are calendar dates.

    Not `pa.types.is_temporal`, which also takes `time64`, `duration` and the interval types."""
    return pa.types.is_date32(t) or pa.types.is_date64(t) or pa.types.is_timestamp(t)


def is_date_dictionary(t: pa.DataType) -> bool:
    """True for a top-level dictionary whose entries are dates or timestamps."""
    return pa.types.is_dictionary(t) and is_date_leaf(t.value_type)


def is_admitted_date_shape(t: pa.DataType) -> bool:
    """The only date shapes the checked source read reads: a plain date leaf, or a top-level
    dictionary of one. The type gate and the later cell checks ask this one question."""
    return is_date_leaf(t) or is_date_dictionary(t)


def is_known_leaf(t: pa.DataType) -> bool:
    """True for a leaf type known to hold no calendar date: numbers, text, bytes, booleans,
    nulls, decimals, times of day, durations and intervals."""
    types: Any = pa.types
    predicates = (
        "is_null", "is_boolean", "is_integer", "is_floating", "is_decimal", "is_string",
        "is_large_string", "is_binary", "is_large_binary", "is_fixed_size_binary", "is_time",
        "is_duration", "is_interval", "is_string_view", "is_binary_view",
    )  # fmt: skip
    return any(
        (predicate := getattr(types, name, None)) is not None and predicate(t)
        for name in predicates
    )


def is_unclassified(t: pa.DataType) -> bool:
    """True for a type this module cannot place: not a date, not a known date-free leaf and not
    a nested kind `type_kind` names. A layout added by a later pyarrow lands here, so the source
    read refuses it instead of passing it as date-free."""
    return type_kind(t) == "other" and not is_date_leaf(t) and not is_known_leaf(t)


def type_children(t: pa.DataType) -> list[pa.DataType]:
    """The types directly inside `t`: the one place the type checks learn Arrow's nesting rules."""
    if isinstance(t, pa.BaseExtensionType):
        return [t.storage_type]
    if pa.types.is_dictionary(t):
        return [t.value_type]
    if pa.types.is_map(t):
        return [t.field(0).type]  # the entries struct, whose fields are key and item
    if pa.types.is_struct(t) or pa.types.is_union(t):
        return [t.field(i).type for i in range(t.num_fields)]
    if hasattr(t, "value_type"):  # list, large list, fixed-size list and the list views
        return [t.value_type]
    return [t.field(i).type for i in range(getattr(t, "num_fields", 0))]  # any other layout


_KIND_PREDICATES: Final = (
    ("dictionary", "is_dictionary"),
    ("map", "is_map"),
    ("list_view", "is_list_view"),
    ("large_list_view", "is_large_list_view"),
    ("list", "is_list"),
    ("large_list", "is_large_list"),
    ("fixed_size_list", "is_fixed_size_list"),
    ("struct", "is_struct"),
    ("union", "is_union"),
    ("run_end_encoded", "is_run_end_encoded"),
)
# Every kind `type_kind` can answer: guard tests iterate it so a new kind cannot go unhandled.
TYPE_KINDS: Final = ("extension", *(kind for kind, _ in _KIND_PREDICATES), "other")


def type_kind(t: pa.DataType) -> str:
    """The kind of `t`'s outermost type, from a closed set the source-date refusal reports.

    Optional predicates (list views arrive in pyarrow 16) are read with `getattr`, so the floor
    pyarrow imports and answers this."""
    types: Any = pa.types
    if isinstance(t, pa.BaseExtensionType):
        return "extension"
    for kind, name in _KIND_PREDICATES:
        predicate = getattr(types, name, None)
        if predicate is not None and predicate(t):
            return kind
    return "other"


def type_nodes(t: pa.DataType) -> Iterator[pa.DataType]:
    """`t` and every type nested inside it, at any depth."""
    yield t
    for child in type_children(t):
        yield from type_nodes(child)


def is_text(t: pa.DataType) -> bool:
    """True for `string` and `large_string`."""
    return pa.types.is_string(t) or pa.types.is_large_string(t)


def holds_text(t: pa.DataType) -> bool:
    """Text, plain or dictionary-encoded: the encoding is not a different kind of cell."""
    return is_text(t.value_type if pa.types.is_dictionary(t) else t)


def is_text_or_view(t: pa.DataType) -> bool:
    """`is_text`, or `string_view`, which pyarrow has from version 16."""
    view = getattr(pa.types, "is_string_view", None)
    return is_text(t) or (view is not None and bool(view(t)))


def holds_text_or_view(t: pa.DataType) -> bool:
    """`holds_text`, or `string_view`, plain or dictionary-encoded."""
    return is_text_or_view(t.value_type if pa.types.is_dictionary(t) else t)


def is_binary_or_view(t: pa.DataType) -> bool:
    """True for `binary`, `large_binary` and `binary_view`; not for a fixed width."""
    view = getattr(pa.types, "is_binary_view", None)
    plain = pa.types.is_binary(t) or pa.types.is_large_binary(t)
    return plain or (view is not None and bool(view(t)))


def is_whole_number(kind: pa.DataType) -> bool:
    """Whether the type holds whole numbers only: an integer, or a decimal with scale 0. These are the
    types that `read_as_text` takes."""
    return bool(pa.types.is_integer(kind) or (pa.types.is_decimal(kind) and kind.scale == 0))


def narrow_text(array: pa.Array) -> pa.Array:
    """Return `array` as a `string` array: `string` unchanged, `large_string` safely cast.

    The one owner of offset-width normalization for kernels that have a `string` fast path.
    The cast copies offsets and leaves the value bytes alone, so it does not check UTF-8: the
    caller still validates. It raises `pa.ArrowInvalid` when the text does not fit 32-bit
    offsets, and `TypeError` for any other type.
    """
    if pa.types.is_string(array.type):
        return array
    if pa.types.is_large_string(array.type):
        return array.cast(pa.string())
    raise TypeError(f"narrow_text needs a string or large_string array, got {array.type}")


# Largest total payload a 32-bit-offset `string` array can hold (a patch target for tests).
_OFFSET_LIMIT = 2**31 - 1


def _text_cuts(array: pa.Array) -> list[int] | None:
    """Row boundaries (first 0, last `len`) so that each span fits 32-bit offsets.

    Reads only the 64-bit offsets, never the payload: a span within the limit needs two
    reads, a larger one is cut greedily. None when a single value exceeds the limit.
    """
    if not len(array):
        return [0, 0]
    raw = np.frombuffer(array.buffers()[1], dtype=np.int64)
    offsets = raw[array.offset : array.offset + len(array) + 1]
    if offsets[-1] - offsets[0] <= _OFFSET_LIMIT:
        return [0, len(array)]
    cuts = [0]
    while cuts[-1] < len(array):
        start = cuts[-1]
        end = int(np.searchsorted(offsets, offsets[start] + _OFFSET_LIMIT, side="right")) - 1
        if end <= start:
            return None
        cuts.append(end)
    return cuts


def split_narrow_text(array: pa.Array) -> list[pa.Array] | None:
    """Split a `large_string` array into ordered `string` slices that each fit 32-bit offsets.

    None when a single value exceeds the limit, because no row split can narrow it.
    """
    cuts = _text_cuts(array)
    if cuts is None:
        return None
    return [array.slice(a, b - a).cast(pa.string()) for a, b in pairwise(cuts)]


def split_wide_batch(batch: pa.RecordBatch) -> list[pa.RecordBatch]:
    """Cut a record batch at the row boundaries its `large_string` columns need.

    A batch whose text fits is returned whole. Every column is sliced at the same rows, so
    order, nulls and the other columns are untouched. A column holding one unsplittable value
    adds no cut: its slice stays `large_string` for the width state to promote.
    """
    cuts = {0, batch.num_rows}
    for column in batch.columns:
        if pa.types.is_large_string(column.type):
            cuts |= set(_text_cuts(column) or ())
    bounds = sorted(cuts)
    if len(bounds) <= 2:
        return [batch]
    return [batch.slice(a, b - a) for a, b in pairwise(bounds)]


class TextWidthState:
    """The offset width of one pass-through text column across batches, in source order.

    Starts narrow. `observe` returns a batch as `string` slices while every value fits, and
    the first value that does not promotes the state to `large_string` for good. There is no
    source pre-scan: each batch is judged from its own offsets when it arrives.

    A `fixed` state belongs to a sink that fixes its schema before batch one: it never narrows
    or splits, so the column keeps the source `large_string` field, as in the previous release.
    """

    def __init__(self, *, fixed: bool = False) -> None:
        self.wide = False
        self.fixed = fixed

    @property
    def arrow_type(self) -> pa.DataType:
        return pa.large_string() if self.wide else pa.string()

    def observe(self, array: pa.Array) -> list[pa.Array]:
        if self.fixed or not is_text(array.type):
            return [array]
        if not self.wide and pa.types.is_large_string(array.type):
            parts = split_narrow_text(array)
            if parts is not None:
                return parts
            self.wide = True
        if self.wide and pa.types.is_string(array.type):
            return [array.cast(pa.large_string())]
        return [array]

    def observe_column(self, column: pa.Array | pa.ChunkedArray) -> pa.ChunkedArray:
        """Narrow every chunk of one column, keeping a single type across the whole call.

        A promotion partway through leaves the earlier `string` parts behind, so they are
        cast to `large_string` once the state is wide. A non-text column passes through.
        """
        chunks = array_chunks(column)
        if not is_text(column.type):
            return pa.chunked_array(chunks, type=column.type)
        parts = [part for chunk in chunks for part in self.observe(chunk)]
        if self.wide:
            parts = [p.cast(pa.large_string()) if pa.types.is_string(p.type) else p for p in parts]
        return pa.chunked_array(parts, type=self.arrow_type)


def array_chunks(column: pa.Array | pa.ChunkedArray) -> list[pa.Array]:
    """The arrays that hold `column`'s rows, in order (an array is its own one chunk)."""
    return list(column.chunks) if isinstance(column, pa.ChunkedArray) else [column]


def columns_equal(left: pa.Array | pa.ChunkedArray, right: pa.Array | pa.ChunkedArray) -> bool:
    """Same type and same logical values. Chunk boundaries do not matter and nothing is combined."""
    return bool(left.type == right.type and left.equals(right))


def _byte_lengths(column: pa.Array | pa.ChunkedArray) -> np.ndarray[Any, Any]:
    """UTF-8 bytes of each row of a text column, null rows as zero."""
    lengths = pc.fill_null(pc.binary_length(column), 0)  # type: ignore[attr-defined, unused-ignore]
    return np.array(lengths.to_numpy(zero_copy_only=False), dtype=np.int64)


def _span_bytes(chunk: pa.Array) -> int:
    """Bytes a 32-bit text array holds between its first and last offset.

    A null row can sit over a nonempty span, and a concatenation copies the span."""
    if len(chunk) == 0:
        return 0
    offsets = np.frombuffer(chunk.buffers()[1], dtype=np.int32, count=chunk.offset + len(chunk) + 1)
    return int(offsets[chunk.offset + len(chunk)] - offsets[chunk.offset])


def join_text_parts(parts: Iterable[pa.Array | pa.ChunkedArray]) -> pa.Array | pa.ChunkedArray:
    """`parts` as one column: one array when its text fits 32-bit offsets, else the chunks.

    Never concatenates 32-bit text past `_OFFSET_LIMIT`, which Arrow would refuse."""
    parts = list(parts)
    chunks = [chunk for part in parts for chunk in array_chunks(part)]
    if not chunks:  # zero-chunk columns still have a type
        return pa.array([], parts[0].type)
    if pa.types.is_string(chunks[0].type) or pa.types.is_binary(chunks[0].type):
        if sum(_span_bytes(chunk) for chunk in chunks) > _OFFSET_LIMIT:
            return pa.chunked_array(chunks, type=chunks[0].type)
    return pa.concat_arrays(chunks)


def combine_text(column: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    """`column` as one array when its text fits 32-bit offsets (as `combine_chunks` gives), else as is."""
    if isinstance(column, pa.Array):
        return column
    return join_text_parts([column])


def scatter_text(
    source: pa.Array | pa.ChunkedArray,
    mask: pa.Array,
    replacement: pa.Array | pa.ChunkedArray,
) -> pa.Array | pa.ChunkedArray:
    """`source` with the rows `mask` selects replaced, in order, by the rows of `replacement`.

    The result is cut where a source chunk ends and wherever its bytes (replacements plus the
    retained rows) would pass `_OFFSET_LIMIT`, so no step combines the source or the replacement
    past what fits. A row that is larger than the limit by itself takes its own piece."""
    chosen = np.asarray(mask.to_numpy(zero_copy_only=False), dtype=bool)
    row_bytes = _byte_lengths(source)
    row_bytes[chosen] = _byte_lengths(replacement)
    before = np.concatenate(([0], np.cumsum(row_bytes)))
    selected_before = np.concatenate(([0], np.cumsum(chosen)))
    pieces: list[pa.Array] = []
    first = 0
    for chunk in array_chunks(source):
        end = first + len(chunk)
        start = first
        while start < end:
            reach = int(np.searchsorted(before, before[start] + _OFFSET_LIMIT, side="right")) - 1
            stop = min(max(reach, start + 1), end)
            rows = chunk.slice(start - first, stop - start)
            count = int(selected_before[stop] - selected_before[start])
            if count:
                new = replacement.slice(int(selected_before[start]), count)
                new = pa.concat_arrays(array_chunks(new))
                rows = pc.replace_with_mask(rows, mask.slice(start, stop - start), new)  # type: ignore[attr-defined, unused-ignore]
            pieces.append(rows)
            start = stop
        first = end
    return join_text_parts(pieces) if pieces else source


def narrow_passthrough(values: pa.Array, width: TextWidthState) -> pa.Array:
    """Narrow one batch-sized text array under `width`, as exactly one array.

    The caller splits a batch wider than 32-bit offsets first (`split_wide_batch`), so a
    second part means a caller skipped that step.
    """
    parts = width.observe(values)
    if len(parts) != 1:
        raise AssertionError("a text array wider than 32-bit offsets must be split first")
    return parts[0]


def promoted_text_type(fixed: pa.DataType, state: TextWidthState | None) -> pa.DataType:
    """`large_string` for a text type whose width state was promoted, else `fixed` unchanged."""
    return pa.large_string() if state is not None and state.wide and is_text(fixed) else fixed


def widen_text_columns(
    chunks: Iterable[pa.Table],
    columns: frozenset[str],
    seen: dict[str, set[pa.DataType]] | None = None,
) -> Iterator[pa.Table]:
    """Give pass-through text columns the source `large_string` field again.

    A Parquet writer fixes its schema before the first chunk, so a sink keeps the source field
    as on main and every failure stays main's. Widening copies offsets only. `seen`, when given,
    collects the text type each named column had on arrival, so a caller can tell a column that
    stayed `string` from one that was promoted.
    """
    for chunk in chunks:
        for name in columns:
            idx = chunk.schema.get_field_index(name)
            if idx < 0 or not is_text(chunk.schema.field(idx).type):
                continue
            if seen is not None:
                seen.setdefault(name, set()).add(chunk.schema.field(idx).type)
            if pa.types.is_string(chunk.schema.field(idx).type):
                field = chunk.schema.field(idx).with_type(pa.large_string())
                chunk = chunk.set_column(idx, field, chunk.column(idx).cast(pa.large_string()))
        yield chunk


def large_text_names(types: Mapping[str, pa.DataType]) -> frozenset[str]:
    """The names whose type is `large_string`."""
    return frozenset(n for n, t in types.items() if pa.types.is_large_string(t))


def narrow_text_columns(table: pa.Table, arrived: Mapping[str, set[pa.DataType]]) -> pa.Table:
    """Cast to `string` the columns that only ever arrived as `string` (see `widen_text_columns`).

    A column that arrived as `large_string` was promoted and stays wide. The cast is per chunk
    and keeps the chunking, so no chunk grows past the 32-bit offsets it already fit.
    """
    for name, types in arrived.items():
        idx = table.schema.get_field_index(name)
        if types == {pa.string()} and idx >= 0:
            field = table.schema.field(idx).with_type(pa.string())
            table = table.set_column(idx, field, table.column(idx).cast(pa.string()))
    return table


def unify_text_widths(types: set[pa.DataType]) -> set[pa.DataType]:
    """Collapse `string` and `large_string` chunk types to `large_string` (a promoted column)."""
    if pa.string() in types and pa.large_string() in types:
        return types - {pa.string()}
    return types


def is_text_or_null(t: pa.DataType) -> bool:
    """`is_text`, or the `null` type of an all-null batch the reader could not type."""
    return is_text(t) or pa.types.is_null(t)


def exact_key_cast(chunk: pa.Array, target: pa.DataType) -> pa.Array:
    """Cast one key chunk to `target` without silent drift, or raise an Arrow error.

    pyarrow's safe cast rejects every int -> float conversion outside [-2**53, 2**53], even a
    value that is exactly representable, because it guards the whole doubtful range. An integer
    chunk is therefore widened unsafely and kept only when it casts straight back to the same
    integers; a key that would round raises `ArrowInvalid`. The error carries the types only:
    pyarrow's own text quotes the value, and that text is dropped.
    """
    if chunk.type.equals(target):
        return chunk
    if pa.types.is_integer(chunk.type) and pa.types.is_floating(target):
        widened = chunk.cast(target, safe=False)
        if not widened.cast(chunk.type, safe=False).equals(chunk):
            raise pa.ArrowInvalid(f"cannot cast a key chunk {chunk.type} -> {target} exactly")
        return widened
    try:
        return chunk.cast(target)
    except MemoryError:
        raise
    except pa.ArrowException as exc:
        failed = type(exc)
    raise failed(f"cannot cast a key chunk {chunk.type} -> {target} exactly")


# One int32 offset per row of a variable-width Arrow column.
_OFFSET_BYTES = 4


def arrow_column_bytes(arrow_type: pa.DataType, rows: int, width: float) -> int:
    """Bytes of one Arrow column's data buffers (no validity bitmap).

    A fixed-width column is `bit_width` bits a value, rounded up to whole bytes so a 1-bit
    boolean stays an integer count. A variable-width column holds one int32 offset a value
    plus `width` payload bytes a value (`width` is the mean, 0 when the caller has none).
    """
    try:
        bit_width = arrow_type.bit_width
    except ValueError:  # variable-width types have no bit width
        return int(rows * (_OFFSET_BYTES + width))
    return (rows * bit_width + 7) // 8


def pyarrow_error_classes() -> frozenset[type[BaseException]]:
    """The exception classes ``pyarrow.lib`` defines: fixed library names, never user data."""
    import pyarrow.lib as arrow_lib

    return frozenset(
        v
        for v in vars(arrow_lib).values()
        if isinstance(v, type)
        and issubclass(v, BaseException)
        and v.__module__ == arrow_lib.__name__
    )


def decode_run_ends(array: pa.Array, decodable: Callable[[pa.Array], pa.Array]) -> pa.Array:
    """`run_end_decode`, also where no kernel decodes the value type (PyArrow lacks one for view
    values): the values are then turned into `decodable(values)`, which a kernel must read."""
    try:
        return pc.call_function("run_end_decode", [array])
    except pa.ArrowNotImplementedError:
        values = decodable(array.values)
        rebuilt = pa.RunEndEncodedArray.from_arrays(array.run_ends, values)
        return pc.call_function("run_end_decode", [rebuilt.slice(array.offset, len(array))])


def _validity_only(values: pa.Array) -> pa.Array:
    """A boolean array that is null exactly where `values` holds no value."""
    held = pa.scalar(True)
    return pc.call_function(
        "if_else", [logical_validity(values), held, pa.scalar(None, pa.bool_())]
    )


def logical_validity(array: pa.Array | pa.ChunkedArray) -> pa.Array | pa.ChunkedArray:
    """A boolean per cell: False where the cell holds no value. The null count of an encoded
    array counts its indices or runs, not the values they stand for. No value is converted to
    Python, so a value that Python cannot hold still counts as one."""
    if isinstance(array, pa.ChunkedArray):
        return pa.chunked_array([logical_validity(c) for c in array.chunks], type=pa.bool_())
    kind = array.type
    if pa.types.is_dictionary(kind):
        entries = logical_validity(array.dictionary)
        return pc.fill_null(entries.take(array.indices), False)
    if pa.types.is_run_end_encoded(kind):
        return logical_validity(decode_run_ends(array, _validity_only))
    if isinstance(array, pa.ExtensionArray):
        return logical_validity(array.storage)
    return array.is_valid()


def valid_cells(array: pa.Array | pa.ChunkedArray) -> int:
    """How many cells hold a value (`logical_validity`)."""
    return int(pc.call_function("sum", [logical_validity(array)]).as_py() or 0)
