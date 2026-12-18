"""Chunked native route: faker over source families that the keyed route declines.

Since MASK-VALUE-KEYED S2 every masking faker is value-keyed, so the position-keyed cases over
integer, unsigned, boolean and float sources were removed with the lane they exercised. What
stays: a declined family runs the chunked oracle leg and gives the oracle's output.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native import _faker_null_mask
from tests._declared_schema import UNDECLARED_ON_PURPOSE_SETTINGS
from tests.native._b8_support import (
    FORCE,
    identical,
    run_one,
    with_force,
)
from tests.native._c5c_i_support import (
    FLOATS,
    SIGNED,
    UNSIGNED,
    int_table,
    type_id,
    typed_array,
)
from tests.native._chunked_entry_support import (
    force_oracle,
    force_whole_oracle,
    make_config,
    passthrough,
)
from tests.native._chunked_faker_support import nd_faker


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests pin the whole-table oracle route's admission and parity. The mixed route has
    its own tests in `test_mixed_chunked.py`."""
    force_whole_oracle(monkeypatch)


def columns(namespace: str | None = None) -> list[dict[str, Any]]:
    """A value-keyed faker (the default) beside an integer passthrough."""
    faker: dict[str, Any] = {
        "name": "f",
        "strategy": "faker",
        "provider": "person_first_name",
        "pool_size": 400,
    }
    if namespace is not None:
        faker["namespace"] = namespace
    return [faker, passthrough("p")]


# ---------------------------------------------------------------------------
# 4. Families that stay declined, with the oracle's output.
# ---------------------------------------------------------------------------

_DECLINED: dict[str, pa.Array] = {
    "timestamp": pa.array([1, None, 3, 4], pa.timestamp("us")),
    "date32": pa.array([1, None, 3, 4], pa.date32()),
    "date64": pa.array([86_400_000, None, 3 * 86_400_000, 4 * 86_400_000], pa.date64()),
    "time64": pa.array([1_000, None, 3_000, 4_000], pa.time64("us")),
    "decimal256": pa.array([1, None, 3, 4], pa.decimal256(40, 2)),
    "duration": pa.array([1, None, 3, 4], pa.duration("us")),
    "decimal128": pa.array([1, None, 3, 4], pa.decimal128(10, 2)),
    "binary": pa.array([b"a", None, b"c", b"d"], pa.binary()),
    "list": pa.array([[1], None, [3], [4]], pa.list_(pa.int64())),
    "struct": pa.array([{"a": 1}, None, {"a": 3}, {"a": 4}], pa.struct([("a", pa.int64())])),
    "float16": pa.array([1.0, None, 3.0, 4.0], pa.float16()),
    "dictionary": pa.array(["a", None, "b", "a"]).dictionary_encode(),
    "null": pa.nulls(4),
}


def _outcome(config: dict[str, Any], chunks: list[pa.Table]) -> tuple[Any, list[Any]]:
    """The run's result or the exception it raised, plus its route decision either way."""
    evidence: list[Any] = []
    try:
        return run_one(config, chunks, route_evidence_sink=evidence), evidence
    except Exception as exc:
        return exc, evidence


def assert_declines_with_the_oracle_outcome(
    cols: list[dict[str, Any]], table: pa.Table, reason_prefix: str
) -> None:
    gs = dict(UNDECLARED_ON_PURPOSE_SETTINGS)
    got, ev = _outcome(make_config(cols, global_settings=gs), [table])
    want, _ = _outcome(
        make_config([*cols, force_oracle(FORCE)], global_settings=gs), [with_force(table)]
    )
    if ev:
        assert ev[0].native_admitted is False
        assert reason_prefix in (ev[0].reroute_reason or "")
    else:
        # A nested source fails in the profiler before any route decision, on both legs.
        assert isinstance(got, Exception)
    if isinstance(want, Exception):
        assert type(got) is type(want) and str(got) == str(want)
    else:
        assert not isinstance(got, Exception), got
        assert identical(got.out[0], want.out[0].drop_columns([FORCE]))


@pytest.mark.parametrize("kind", sorted(_DECLINED))
def test_4_keyed_faker_over_a_declined_family_runs_the_oracle_leg(kind: str) -> None:
    array = _DECLINED[kind]
    table = pa.table({"f": array, "p": pa.array(range(len(array)), pa.int64())})
    assert_declines_with_the_oracle_outcome(
        columns(), table, f"faker_source_type_not_string:f:{array.type}"
    )


@pytest.mark.parametrize("typ", [pa.int64(), pa.uint8(), pa.bool_(), pa.float64()], ids=type_id)
def test_4_deterministic_faker_over_an_ordinary_iterable_still_declines(typ: pa.DataType) -> None:
    # C5c-ii opened bool/int/uint to deterministic Faker, but only from a producer that guarantees
    # the stream schema. An ordinary list carries no guarantee, so it declines up-front; float is
    # still an out-of-family decline. The trusted-producer admit case lives in the C5c-ii suite.
    table = int_table(typ, typed_array(typ, nulls=False))
    cols = [nd_faker(deterministic=True, namespace="ns_det"), passthrough("p")]
    reason = (
        "faker_source_type_not_string:f:"
        if typ == pa.float64()
        else "faker_conversion_schema_not_guaranteed:f"
    )
    assert_declines_with_the_oracle_outcome(cols, table, reason)


def test_4_the_admitted_set_is_exactly_the_planned_families() -> None:
    from decoy_engine.execution.native._faker_null_mask import POSITIONAL_FAKER_SOURCE_TYPES

    assert frozenset([*SIGNED, *UNSIGNED, pa.bool_(), *FLOATS]) == POSITIONAL_FAKER_SOURCE_TYPES


@pytest.mark.parametrize("dtype", ["object", "string", "arrow"])
@pytest.mark.parametrize("arrow_type", [pa.string(), pa.large_string()])
def test_string_mask_skips_the_conversion_and_equals_it(
    dtype: str, arrow_type: pa.DataType
) -> None:
    import pandas as pd

    values = ["a", None, "nan", "", "b"]
    series = {
        "object": pd.Series(values, dtype=object),
        "string": pd.Series(values, dtype="string"),
        "arrow": pd.Series(values, dtype=pd.ArrowDtype(pa.string())),
    }[dtype]
    raw = pa.Table.from_pandas(pd.DataFrame({"f": series}), preserve_index=False)
    raw = raw.cast(pa.schema([pa.field("f", arrow_type)], metadata=raw.schema.metadata))
    fast = _faker_null_mask.faker_missing_mask(raw, "f")
    converted = _faker_null_mask.to_pandas_fk_safe(raw, set())["f"].isna().to_list()
    assert fast.to_pylist() == converted == [False, True, False, False, False]
