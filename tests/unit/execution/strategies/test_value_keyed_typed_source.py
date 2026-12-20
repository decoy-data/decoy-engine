"""MASK-VALUE-KEYED S3: the exact-integer source of every composite member.

pandas widens an Arrow integer column that holds a null to float64, which rounds a value above
2**53. Ingest keeps every keyed integer member (not only the first column of the node) as an exact
nullable integer, so the framed key holds the value's exact bytes.
"""

from __future__ import annotations

import struct
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._exact_int_sources import keys_on_source_value, scalar_reads_live
from decoy_engine.execution._fk_keys import to_pandas_fk_safe
from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution._strategies import SCALAR_HANDLERS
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

    @pytest.mark.parametrize("strategy", sorted(SCALAR_HANDLERS))
    @pytest.mark.parametrize("deterministic", [True, False])
    @pytest.mark.parametrize("when", [None, "x > 1"])
    def test_the_two_predicates_agree_for_every_registered_strategy(
        self, strategy: str, deterministic: bool, when: str | None
    ) -> None:
        """One owner: `keys_on_source_value` of a scalar node is `scalar_reads_live` of its plan."""
        node = _scalar(
            "x", strategy=strategy, provider=None, deterministic=deterministic, when=when
        )
        assert isinstance(node.plan_slice, ColumnSeed)
        assert keys_on_source_value(node) is scalar_reads_live(node.plan_slice)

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


def _frame(source: pa.Table) -> pd.DataFrame:
    """The frame ingest builds when every integer member is keyed."""
    return to_pandas_fk_safe(source, ["b", "c"])


class TestIngest:
    def test_a_three_member_group_ingests_both_integers_exactly(self) -> None:
        source, plain = _widened_source()
        assert plain["b"].dtype == "float64"
        frame = _frame(source)
        assert str(frame["b"].dtype) == "Int64" and str(frame["c"].dtype) == "Int64"
        assert frame["b"].tolist()[0] == _BIG

    def test_the_group_names_every_member_as_keyed(self) -> None:
        from decoy_engine.execution._fk_keys import LosslessInts

        source, _ = _widened_source()
        lossless = LosslessInts({}, {}, {"t": frozenset(("a", "b", "c"))})
        assert lossless.for_table("t", source) == {"b", "c"}
        assert lossless.keyed_only("t", source) == {"b", "c"}


def _handler_ctx(columns: tuple[str, ...]) -> StrategyContext:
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
    seen: list[Any] = []
    real = CompositeCustom.generate_bundle

    def spy(self: CompositeCustom, spec: Any, count: int, **kw: Any) -> Any:
        seen.extend(kw["frames"])
        return real(self, spec, count, **kw)

    with monkeypatch.context() as scope:
        scope.setattr(CompositeCustom, "generate_bundle", spy)
        out, _ = CompositeHandler().run(frame.copy(), node, _handler_ctx(columns))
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
    alone, alone_keys = _run(clean, _frame(clean), monkeypatch)
    beside, beside_keys = _run(with_null, _frame(with_null), monkeypatch)
    assert faker_key_bytes(_BIG) != faker_key_bytes(2**53)
    assert beside_keys[0] == alone_keys[0] == _framed("x", _BIG, "p")
    assert beside_keys[1] == _framed("y", None, "q")
    for column in ("a", "b", "c"):
        assert beside[column].iloc[0] == alone[column].iloc[0]
    # The null member of the second row stays null, and its populated siblings still draw.
    assert pd.isna(beside["b"].iloc[1])
    assert not pd.isna(beside["a"].iloc[1])
