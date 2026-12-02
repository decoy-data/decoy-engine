"""CODE-SET-NATIVE S2, AT-13: one predicate decides which code_set source types a route may read.

The out-of-core gate, the kernel backstop, the preflight and the chunked gate all call
`code_set_source_admitted`; the chunked route passes `null_free=False` because it never has a
per-chunk null count. The old chunked list `_SAFE_CODE_SET_SOURCE_CHECKS` is gone.
"""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine.execution import _chunked_code_set
from decoy_engine.execution._chunked_code_set import unsafe_code_set_source_columns
from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution.out_of_core import code_set_source_admitted

_TYPES = {
    "string": (pa.string(), True, True),
    "large_string": (pa.large_string(), True, True),
    "dictionary_of_string": (pa.dictionary(pa.int32(), pa.string()), False, False),
    "int64": (pa.int64(), False, True),
    "uint8": (pa.uint8(), False, True),
    "float64": (pa.float64(), False, False),
    "bool": (pa.bool_(), False, False),
    "date32": (pa.date32(), False, False),
    "decimal": (pa.decimal128(5, 2), False, False),
    "null": (pa.null(), False, False),
}


@pytest.mark.parametrize("name", list(_TYPES))
def test_the_predicate_gives_the_documented_answer(name: str) -> None:
    arrow_type, admitted_unproven, admitted_null_free = _TYPES[name]
    assert code_set_source_admitted(arrow_type, null_free=False) is admitted_unproven
    assert code_set_source_admitted(arrow_type, null_free=True) is admitted_null_free


def _node() -> WorkNode:
    from decoy_engine.plan._types import ColumnSeed

    seed = ColumnSeed(
        namespace="cs",
        strategy="code_set",
        provider="code_set",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(("code_set", "mcc"),),
        coherent_with=(),
    )
    return WorkNode(
        table="t",
        columns=("c",),
        kind="scalar",
        strategy="code_set",
        provider=None,
        plan_slice=seed,
    )


@pytest.mark.parametrize("name", list(_TYPES))
def test_the_chunked_route_judges_every_type_as_the_predicate_with_null_free_false(
    name: str,
) -> None:
    arrow_type, admitted_unproven, _ = _TYPES[name]
    schema = pa.schema([pa.field("c", arrow_type)])
    unsafe = unsafe_code_set_source_columns([_node()], schema, table="t")
    assert (unsafe == []) is admitted_unproven


def test_the_chunked_route_keeps_no_second_list_of_types() -> None:
    assert not hasattr(_chunked_code_set, "_SAFE_CODE_SET_SOURCE_CHECKS")


def test_a_code_set_column_missing_from_the_schema_is_still_unsafe_on_the_chunked_route() -> None:
    schema = pa.schema([pa.field("other", pa.string())])
    assert unsafe_code_set_source_columns([_node()], schema, table="t") == ["c"]
