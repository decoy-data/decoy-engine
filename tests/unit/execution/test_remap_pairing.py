"""The REMAP pairing proof: judged over every parent, unknown types refuse, mints check types."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core.remap._mint import mint_remap_values
from decoy_engine.internal.remap_pairing import RemapPairing, remap_key_classes, remap_pairing_of
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge
from tests._remap_pairing import pairing_for

CODE = "out_of_core_fk_key_dtype_unsupported"


def _edge(policy: OrphanPolicy = OrphanPolicy.REMAP) -> RelationshipEdge:
    return RelationshipEdge("p", ("k",), "c", ("k",), "ns", policy)


def test_every_parent_is_judged_not_only_the_first() -> None:
    edge = _edge()
    with pytest.raises(ExecutionError) as caught:
        remap_key_classes(edge, [("p", [pa.int64()]), ("q", [pa.bool_()])], [pa.int64()])
    assert caught.value.code == CODE


def test_an_unknown_type_refuses() -> None:
    edge = _edge()
    for parents, child in (
        ([("p", [None])], [pa.int64()]),
        ([("p", [pa.int64()])], [None]),
        ([("p", [pa.int64()]), ("q", [None])], [pa.int64()]),
    ):
        with pytest.raises(ExecutionError) as caught:
            remap_key_classes(edge, parents, child)  # type: ignore[arg-type]
        assert caught.value.code == "orphan_remap_parent_missing"


def test_pairing_of_empty_schemas_refuses_for_remap_only() -> None:
    with pytest.raises(ExecutionError) as caught:
        remap_pairing_of((_edge(),), {})
    assert caught.value.code == "orphan_remap_parent_missing"
    assert remap_pairing_of((_edge(OrphanPolicy.PRESERVE),), {}) is None


def test_the_pairing_carries_the_child_types() -> None:
    pairing = pairing_for(_edge(), [pa.int64()])
    assert isinstance(pairing, RemapPairing) and pairing.child_types == (pa.int64(),)


def test_mint_refuses_keys_that_were_not_judged() -> None:
    seed: Any = ColumnSeed(
        namespace=None,
        strategy="passthrough",
        provider="passthrough",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(),
        coherent_with=(),
    )
    judged = pairing_for(_edge(), [pa.int64()])
    with pytest.raises(ExecutionError) as caught:
        mint_remap_values(
            judged,
            [pa.array([True])],
            [seed],
            b"\x00" * 8,
            child_table="c",
            child_columns=["k"],
        )
    assert caught.value.code == CODE


_TYPES = [
    pa.bool_(),
    pa.int8(),
    pa.int32(),
    pa.int64(),
    pa.uint16(),
    pa.uint64(),
    pa.float32(),
    pa.float64(),
    pa.string(),
    pa.large_string(),
    pa.timestamp("s"),
    pa.timestamp("ns"),
    pa.timestamp("us", tz="UTC"),
    pa.timestamp("ns", tz="UTC"),
    pa.timestamp("us", tz="Europe/Paris"),
    pa.date32(),
    pa.decimal128(10, 2),
    pa.decimal128(12, 2),
    pa.decimal128(10, 3),
    pa.decimal32(5, 2),
    pa.decimal64(9, 2),
    pa.binary(),
]


def test_pair_rule_is_an_equivalence() -> None:
    """The chunked route proves declared-with-declared and real-with-declared on each table, so
    real parent pairs with real child only if the rule is symmetric and transitive."""
    from decoy_engine.internal.remap_pairing import remap_type_holds

    for a in _TYPES:
        for b in _TYPES:
            assert remap_type_holds(a, b) == remap_type_holds(b, a), (a, b)
            for c in _TYPES:
                if remap_type_holds(a, b) and remap_type_holds(b, c):
                    assert remap_type_holds(a, c), (a, b, c)
