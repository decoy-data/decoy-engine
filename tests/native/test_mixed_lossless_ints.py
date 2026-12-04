"""PER-COLUMN-ROUTING S1: the Python half keeps the whole table's lossless-integer rules.

The mixed route hands the pandas adapter a plan trimmed to the Python columns. The adapter names
the integers it must ingest exactly from the plan, so a column only a native node's `when:` reads
must still be named from the full plan: a null in the chunk would otherwise widen it to float64
and round a value beyond 2**53."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from tests.native._c8_i_support import run_native
from tests.native._chunked_entry_support import (
    FORCE_ORACLE_VALUE,
    NEEDS_COMPANION,
    force_oracle,
    force_whole_oracle,
    make_config,
    passthrough,
    redact,
)

pytestmark = NEEDS_COMPANION

_BIG = 2**53 + 1


def _whole_oracle(config: dict[str, Any], chunk: pa.Table) -> pa.Table:
    with pytest.MonkeyPatch.context() as patch:
        force_whole_oracle(patch)
        out, _ = run_native(config, [chunk])
    return out[0]


def test_native_when_read_integer_stays_exact_in_the_python_half() -> None:
    config = make_config(
        [
            {**redact("a"), "when": "n > 0"},
            {**redact("n", redact_with=0), "when": "a == 'absent'"},
        ]
    )
    chunk = pa.table({"a": ["x", "y"], "n": pa.array([_BIG, None], pa.int64())})
    mixed, decision = run_native(config, [chunk])
    assert decision.native_admitted
    assert {r.column for r in decision.node_routes if r.route == "oracle"} == {"n"}
    got, want = mixed[0].column("n"), _whole_oracle(config, chunk).column("n")
    assert got.type == want.type == pa.int64()
    assert got.to_pylist() == want.to_pylist() == [_BIG, None]


def test_integer_read_by_no_predicate_stays_exact_beside_a_python_column() -> None:
    config = make_config([redact("a"), force_oracle("f"), passthrough("n")])
    chunk = pa.table(
        {
            "a": ["x", "y"],
            "f": [FORCE_ORACLE_VALUE] * 2,
            "n": pa.array([_BIG, None], pa.int64()),
        }
    )
    mixed, decision = run_native(config, [chunk])
    assert decision.native_admitted
    got, want = mixed[0].column("n"), _whole_oracle(config, chunk).column("n")
    assert got.type == want.type == pa.int64()
    assert got.to_pylist() == want.to_pylist() == [_BIG, None]
