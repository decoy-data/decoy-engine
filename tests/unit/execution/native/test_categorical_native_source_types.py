"""MASK-VALUE-KEYED S2: no native categorical admission takes a float or a timestamp.

The keyed categorical pick hashes `faker_key_bytes(value)`, which the native index kernel can
reproduce for a string source only. A float or timestamp source must reach the Python pick, so
each admission of the native categorical operator (the out-of-core and chunked reader, the
sequential adapter and the shared string-source rule) declines it by source type.
"""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine.execution._sequential_native_ops import _categorical_admit
from decoy_engine.execution.native._real_type_admission import string_source_type_rejection
from decoy_engine.execution.out_of_core._categorical_native import decline_reason
from decoy_engine.plan._types import ColumnSeed

NOT_STRING = [
    pa.float32(),
    pa.float64(),
    pa.timestamp("us"),
    pa.timestamp("ns"),
    pa.timestamp("us", "UTC"),
    pa.date32(),
    pa.decimal128(10, 2),
    pa.int64(),
    pa.bool_(),
    pa.large_string(),
]


def _seed() -> ColumnSeed:
    return ColumnSeed(
        namespace="mask.categorical",
        strategy="categorical",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(("categories", ("a", "b", "c")),),
    )


@pytest.mark.parametrize("typ", NOT_STRING, ids=str)
def test_every_admission_declines_a_source_that_is_not_string(typ: pa.DataType) -> None:
    schema = pa.schema([pa.field("c", typ)])
    assert string_source_type_rejection("categorical", "c", schema) is not None
    assert decline_reason("c", schema, _seed())[1] is not None
    assert _categorical_admit("c", typ, _seed()) is not None


def test_a_string_source_is_admitted_by_the_same_admissions() -> None:
    schema = pa.schema([pa.field("c", pa.string())])
    assert string_source_type_rejection("categorical", "c", schema) is None
    assert decline_reason("c", schema, _seed())[1] is None
    assert _categorical_admit("c", pa.string(), _seed()) is None
