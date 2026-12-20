"""One type table for both consumers of the proven-type rule (EXACT-PRODUCED-INTS E3).

The store keeps a proof's type through a read and the leaf builds cells at it. Both ask
`keeps_proven_type`, and `test_n8_typed_cells` and `test_n8_proven_type` run this one table, so the
two cannot drift. `ELIGIBLE` types hold integers only, in plain lists and non-empty structs.
"""

from __future__ import annotations

import pyarrow as pa

_ITEM_META = pa.field("item", pa.int32(), metadata={b"k": b"v"})

ELIGIBLE: dict[str, pa.DataType] = {
    "list_int64": pa.list_(pa.int64()),
    "large_list_int32": pa.large_list(pa.int32()),
    "fixed_size_list_uint8": pa.list_(pa.uint8(), 3),
    "list_of_list": pa.list_(pa.list_(pa.int16())),
    "list_of_struct": pa.list_(pa.struct([("a", pa.int64()), ("b", pa.uint32())])),
    "struct_of_list": pa.struct([("a", pa.int64()), ("b", pa.list_(pa.int8()))]),
    "list_with_child_metadata": pa.list_(_ITEM_META),
}

INELIGIBLE: dict[str, pa.DataType] = {
    "flat_int": pa.int64(),
    "list_of_float": pa.list_(pa.float64()),
    "list_of_string": pa.list_(pa.string()),
    "list_of_bool": pa.list_(pa.bool_()),
    "mixed_int_string_struct": pa.struct([("a", pa.int64()), ("b", pa.string())]),
    "mixed_int_timestamp_struct": pa.struct([("a", pa.int64()), ("t", pa.timestamp("s"))]),
    "struct_of_list_and_timestamp": pa.struct(
        [("a", pa.list_(pa.int64())), ("t", pa.timestamp("s"))]
    ),
    "empty_struct": pa.struct([]),
    "list_of_empty_struct": pa.list_(pa.struct([])),
    "map": pa.map_(pa.string(), pa.int64()),
    "list_of_map": pa.list_(pa.map_(pa.string(), pa.int64())),
    "list_of_dictionary": pa.list_(pa.dictionary(pa.int8(), pa.int64())),
    "dictionary": pa.dictionary(pa.int8(), pa.int64()),
    "string": pa.string(),
}

if hasattr(pa, "list_view"):
    INELIGIBLE["list_view"] = pa.list_view(pa.int64())
    INELIGIBLE["large_list_view"] = pa.large_list_view(pa.int64())
    INELIGIBLE["list_of_list_view"] = pa.list_(pa.list_view(pa.int64()))
