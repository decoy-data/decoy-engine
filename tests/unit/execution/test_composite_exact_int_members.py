"""A composite group keys on exact source ints only while the frame still holds the source.

A null-bearing integer member is widened by pandas, so the group reads its exact Arrow ints. A node
that writes the column changes what the frame holds: the group after it must key from the frame,
as it does for a job with no nulls, and a node after the group must not key from the source ints.
"""

from __future__ import annotations

import pyarrow as pa

from tests.unit.execution import _c5c_a_support as sup
from tests.unit.execution.test_c5c_a_gate_and_writers import (
    composite_before_faker_job,
    faker_before_composite_job,
)


def test_a_group_after_a_writer_keys_the_same_with_or_without_a_null() -> None:
    nullable = faker_before_composite_job([1, None, 3])
    clean = faker_before_composite_job([1, 2, 3])
    for column in ("n", "z"):
        got, want = sup.column(nullable, column), sup.column(clean, column)
        assert [got[0], got[2]] == [want[0], want[2]]
    assert sup.column(nullable)[1] is None


def test_a_node_after_a_group_keys_from_the_group_output_not_the_source_ints() -> None:
    values: list[int | None] = [1, None, 3]
    got = sup.column(composite_before_faker_job(values))
    exact_keyed = sup.column(
        sup.run(
            sup.plan_of({"n": sup.faker_seed(provider="person_last_name")}),
            pa.table({"n": pa.array(values, type=pa.int64())}),
        )
    )
    assert got != exact_keyed
