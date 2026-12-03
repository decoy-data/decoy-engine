"""What pyarrow's `to_pandas` does with the pandas descriptor of one field (pyarrow 24 channels).

`descriptor_verdict` reads the three channels that can change a column when the `b"pandas"` blob
is applied: the zone channel (`_add_any_metadata`), the extension channel
(`_get_extension_dtypes`) and the label channel (`_deserialize_column_index`). The verdict is
`identity` when none of them changes the field, `meaning_change` when one does, and `malformed`
when pyarrow would raise on the descriptor. It follows pyarrow's rules, not a list of spellings,
so it needs `pandas_dtype` and cannot sit with the parser in `_pandas_meta`.

pyarrow lets `types_mapper` and Arrow extension types take precedence over a descriptor. The
verdict ignores that, so it is the same on every route and can only be stricter than a route with
a mapper. Only `io/source_dates.py` calls it.
"""

from __future__ import annotations

from typing import Any, Literal

import pandas as pd
import pyarrow as pa
from pandas.api.extensions import ExtensionDtype
from pandas.api.types import pandas_dtype

from decoy_engine._pandas_meta import SourceMeta

# What `pandas_dtype` raises for a token it cannot read (an unknown name, a bad parameter).
_DTYPE_ERRORS = (TypeError, ValueError, KeyError, AttributeError, ImportError, NotImplementedError)

Verdict = Literal["identity", "meaning_change", "malformed"]

# The numpy_type tokens pyarrow converts without asking pandas for a dtype.
_NUMPY_TOKENS = frozenset(
    {"int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64"}
    | {"float16", "float32", "float64", "object", "bool"}
)


def _is_text(arrow_type: pa.DataType) -> bool:
    string_view = getattr(pa.types, "is_string_view", lambda _t: False)
    return bool(
        pa.types.is_string(arrow_type)
        or pa.types.is_large_string(arrow_type)
        or string_view(arrow_type)
    )


def _zone_fires(field: pa.Field, meta: SourceMeta) -> bool:
    if not pa.types.is_timestamp(field.type):
        return False
    for entry in meta.zone_entries(field.name):
        if entry["pandas_type"] != "datetimetz" or not entry["metadata"]:
            continue
        zone = entry["metadata"].get("timezone")
        if zone and zone != field.type.tz:
            return True
    return False


def _extension_dtype(entry: dict[str, Any], field: pa.Field) -> ExtensionDtype | None:
    """The extension dtype this entry sets for `field`, or None when it sets none."""
    numpy_type = entry["numpy_type"]
    if numpy_type in _NUMPY_TOKENS:
        return None
    dtype = pandas_dtype(numpy_type)
    if not isinstance(dtype, ExtensionDtype) or not hasattr(dtype, "__from_arrow__"):
        return None
    if isinstance(dtype, pd.StringDtype) and pa.types.is_dictionary(field.type):
        return None
    return dtype


def _extension_identity(dtype: ExtensionDtype, field: pa.Field) -> bool:
    if isinstance(dtype, pd.ArrowDtype):
        stored = dtype.pyarrow_dtype
        # The pandas Arrow-backed date64 writer stores date32, and reads back as date64[ms].
        return stored == field.type or (
            pa.types.is_date64(stored) and pa.types.is_date32(field.type)
        )
    return isinstance(dtype, pd.StringDtype) and _is_text(field.type)


def _extension_verdict(field: pa.Field, meta: SourceMeta) -> Verdict:
    for entry in meta.extension_entries(field.name):
        try:
            dtype = _extension_dtype(entry, field)
        except _DTYPE_ERRORS:
            return "malformed"
        if dtype is not None:  # the first entry that sets a dtype wins
            return "identity" if _extension_identity(dtype, field) else "meaning_change"
    return "identity"


def _label_verdict(field: pa.Field, meta: SourceMeta) -> Verdict:
    try:
        labels = meta.labels()
    except TypeError:
        return "malformed"
    if labels.get(field.name, field.name) != field.name:
        return "meaning_change"
    # A stored index field leaves the frame, so its label cannot collide with a data column.
    live = set(meta.names) - meta.stored_index
    collides = any(
        key != field.name and key in live and name == field.name for key, name in labels.items()
    )
    return "meaning_change" if collides else "identity"


def descriptor_verdict(field: pa.Field, meta: SourceMeta) -> Verdict:
    """The verdict on the descriptor of `field`, given a structurally valid blob."""
    if _zone_fires(field, meta):
        return "meaning_change"
    ext = _extension_verdict(field, meta)
    if ext != "identity":
        return ext
    return _label_verdict(field, meta)


def asks_arrow_date64(field: pa.Field, meta: SourceMeta) -> bool:
    """Whether the descriptor of a `date64` field gives it `ArrowDtype(date64[ms])`, whose scalar
    access floors a negative tick to its day. Any other descriptor leaves the bare Python date."""
    if not pa.types.is_date64(field.type):
        return False
    for entry in meta.extension_entries(field.name):
        try:
            dtype = _extension_dtype(entry, field)
        except _DTYPE_ERRORS:
            return False
        if dtype is not None:  # the first entry that sets a dtype wins
            return isinstance(dtype, pd.ArrowDtype) and pa.types.is_date64(dtype.pyarrow_dtype)
    return False
