"""MASK-VALUE-KEYED S3: the exact-integer source of every composite member.

pandas widens an Arrow integer column that holds a null to float64, which rounds a value above
2**53. The composite handler reads each member through `sampling_source`, and the adapter registers
every widened integer member (not only the first column of the node) so the framed key holds the
value's exact bytes.
"""

from __future__ import annotations

import struct
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._exact_int_sources import (
    exact_int_faker_sources,
    keys_on_source_value,
)
from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution._strategies._composite import CompositeHandler
from decoy_engine.generation.composite import CompositeCustom
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry

_BIG = 2**53 + 1
_KEY = bytes(range(32))
_JOB = (0x1122334455667788).to_bytes(8, "big")
_BUNDLE = [
    {"column": "a", "provider": "person_first_name"},
    {"column": "b", "provider": "person_last_name"},
    {"column": "c", "provider": "person_email"},
]


def _seed(
    strategy: str = "faker",
    *,
    provider: str | None = "person_first_name",
    deterministic: bool = True,
    when: str | None = None,
    config: tuple[tuple[str, Any], ...] = (),
    coherent_with: tuple[str, ...] = (),
) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns",
        strategy=strategy,
        provider=provider,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=deterministic,
        provider_config=config,
        coherent_with=coherent_with,
        when=when,
    )


def _scalar(column: str, **kw: Any) -> WorkNode:
    plan = _seed(**kw)
    return WorkNode("t", (column,), "scalar", plan.strategy, plan.provider, plan)


def _group(columns: tuple[str, ...]) -> WorkNode:
    plan = _seed(
        "<composite>",
        provider="composite_custom",
        config=(("bundle", _BUNDLE),),
        coherent_with=columns[1:],
    )
    return WorkNode("t", columns, "composite", "<composite>", "composite_custom", plan)


class TestPredicate:
    @pytest.mark.parametrize(
        ("node", "expected"),
        [
            (_scalar("x"), True),
            (_scalar("x", deterministic=False), False),
            (_scalar("x", when="x > 1"), True),  # a gated faker is still keyed on its source
            (_scalar("x", strategy="hash", provider=None, deterministic=False), True),
            (_scalar("x", strategy="hash", provider=None, when="x > 1"), False),
            (_scalar("x", strategy="categorical", provider=None), False),
            (_scalar("x", strategy="redact", provider=None), False),
            (_group(("a", "b", "c")), True),
        ],
        ids=[
            "faker",
            "faker-position",
            "faker-gated",
            "hash",
            "hash-gated",
            "categorical",
            "redact",
            "composite",
        ],
    )
    def test_the_predicate_per_strategy(self, node: WorkNode, expected: bool) -> None:
        assert keys_on_source_value(node) is expected

    def test_a_composite_fk_group_is_not_a_value_keyed_node(self) -> None:
        from decoy_engine.plan._types import GroupSeed

        node = WorkNode(
            "t", ("a", "b"), "composite_fk_group", "<group>", "<group>", GroupSeed("ns", ("a", "b"))
        )
        assert keys_on_source_value(node) is False


def _widened_source() -> tuple[pa.Table, pd.DataFrame]:
    """An Arrow table whose second and third members are integers that pandas widens."""
    source = pa.table(
        {
            "a": pa.array(["x", "y", "z"]),
            "b": pa.array([_BIG, None, 5], type=pa.int64()),
            "c": pa.array([None, 7, 8], type=pa.int64()),
        }
    )
    return source, source.to_pandas()


class TestRegistration:
    def test_a_three_member_group_registers_both_widened_integers(self) -> None:
        source, frame = _widened_source()
        assert frame["b"].dtype == "float64"
        registered = exact_int_faker_sources("t", source, frame, [_group(("a", "b", "c"))])
        assert set(registered) == {("t", "b"), ("t", "c")}
        assert registered[("t", "b")].to_pylist() == [_BIG, None, 5]

    def test_an_earlier_writer_hides_only_its_own_member(self) -> None:
        source, frame = _widened_source()
        earlier = _scalar("b", strategy="redact", provider=None, deterministic=False)
        registered = exact_int_faker_sources("t", source, frame, [earlier, _group(("a", "b", "c"))])
        # `b` holds the redact output by now, so its frame value is the key; `c` is untouched.
        assert set(registered) == {("t", "c")}

    def test_a_node_that_does_not_key_on_source_registers_nothing(self) -> None:
        source, frame = _widened_source()
        node = _scalar("b", deterministic=False)
        assert exact_int_faker_sources("t", source, frame, [node]) == {}


def _handler_ctx(columns: tuple[str, ...], exact: dict[tuple[str, str], Any]) -> StrategyContext:
    return StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(
            bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", columns),)),)
        ),
        job_seed=_JOB,
        mask_key=_KEY,
        current_table="t",
        exact_int_sources=exact,
    )


def _framed(*values: Any) -> bytes:
    out = b""
    for value in values:
        if value is None:
            out += b"\x00"
        else:
            body = faker_key_bytes(value)
            out += b"\x01" + struct.pack(">I", len(body)) + body
    return out


def _run(
    source: pa.Table, frame: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> tuple[pd.DataFrame, list[Any]]:
    columns = ("a", "b", "c")
    node = _group(columns)
    exact = exact_int_faker_sources("t", source, frame, [node])
    seen: list[Any] = []
    real = CompositeCustom.generate_bundle

    def spy(self: CompositeCustom, spec: Any, count: int, **kw: Any) -> Any:
        seen.extend(kw["frames"])
        return real(self, spec, count, **kw)

    with monkeypatch.context() as scope:
        scope.setattr(CompositeCustom, "generate_bundle", spy)
        out, _ = CompositeHandler().run(frame.copy(), node, _handler_ctx(columns, exact))
    return out, seen


def test_a_null_beside_a_large_integer_keeps_its_exact_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """2**53+1 sits in a non-first int64 member, with a null in another row of that column.

    The widened float frame holds 2**53, which keys as a different integer. The surviving row must
    still draw the bundle of the null-free run, and its frame must hold the exact bytes of
    2**53+1: a pool-slot collision between two keys cannot show a rounded one, so the bytes are
    compared, not the delivered names.
    """
    clean = pa.table(
        {"a": pa.array(["x"]), "b": pa.array([_BIG], type=pa.int64()), "c": pa.array(["p"])}
    )
    with_null = pa.table(
        {
            "a": pa.array(["x", "y"]),
            "b": pa.array([_BIG, None], type=pa.int64()),
            "c": pa.array(["p", "q"]),
        }
    )
    assert with_null.to_pandas()["b"].dtype == "float64"
    alone, alone_keys = _run(clean, clean.to_pandas(), monkeypatch)
    beside, beside_keys = _run(with_null, with_null.to_pandas(), monkeypatch)
    assert faker_key_bytes(_BIG) != faker_key_bytes(2**53)
    assert beside_keys[0] == alone_keys[0] == _framed("x", _BIG, "p")
    assert beside_keys[1] == _framed("y", None, "q")
    for column in ("a", "b", "c"):
        assert beside[column].iloc[0] == alone[column].iloc[0]
    # The null member of the second row stays null, and its populated siblings still draw.
    assert pd.isna(beside["b"].iloc[1])
    assert not pd.isna(beside["a"].iloc[1])
