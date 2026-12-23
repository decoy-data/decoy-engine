"""GEO-KEEP G2: the composite handler for a group that keeps a role.

The kept role is read into the frame and never written. A frame that lacks it is refused with
the existing coded error, and a keep group whose bound columns are not one text type is refused
before any draw.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution import ExecutionError
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution._strategies._composite import CompositeHandler
from decoy_engine.generation.composite import (
    CompositeAddress,
    CompositeCityStateZip,
    frame_members,
    locality,
)
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.plan.column_access import column_access
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry

_SEED = (0xABCDEF).to_bytes(8, "big")
_MASKED = ("city", "zip")


def _seed(*, keep: bool) -> ColumnSeed:
    return ColumnSeed(
        namespace=None,
        strategy="<composite>",
        provider="composite_city_state_zip",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(("keep", ["state"]),) if keep else (),
        coherent_with=("zip",),
    )


def _node(*, keep: bool = True) -> WorkNode:
    return WorkNode(
        table="t",
        columns=_MASKED,
        kind="composite",
        strategy="<composite>",
        provider="composite_city_state_zip",
        plan_slice=_seed(keep=keep),
    )


def _ctx(schema: dict[str, pa.DataType] | None) -> StrategyContext:
    registry = NamespaceRegistry(
        bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", _MASKED),)),)
    )
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=registry,
        job_seed=_SEED,
    )
    if schema is not None:
        ctx.source_schemas["t"] = pa.schema(list(schema.items()))
    return ctx


def _frame() -> pd.DataFrame:
    return pd.DataFrame({"city": ["Houston"] * 3, "state": ["TX"] * 3, "zip": ["77001"] * 3})


def test_a_kept_state_is_read_and_not_written() -> None:
    text = {"city": pa.string(), "state": pa.string(), "zip": pa.string()}
    frame, warnings = CompositeHandler().run(_frame(), _node(), _ctx(text))
    assert list(frame["state"]) == ["TX"] * 3
    assert all(c != "Houston" for c in frame["city"])
    assert all(
        (c, "TX", z) in locality().triple_set
        for c, z in zip(frame["city"], frame["zip"], strict=True)
    )
    assert warnings == []


def test_a_projected_away_kept_state_is_refused_as_a_missing_column() -> None:
    text = {"city": pa.string(), "zip": pa.string()}
    with pytest.raises(ExecutionError) as err:
        CompositeHandler().run(_frame().drop(columns=["state"]), _node(), _ctx(text))
    assert err.value.code == "composite_output_column_missing"


@pytest.mark.parametrize(
    "types",
    [
        {"city": pa.binary(), "state": pa.string(), "zip": pa.string()},
        {"city": pa.int64(), "state": pa.string(), "zip": pa.string()},
        {"city": pa.null(), "state": pa.string(), "zip": pa.string()},
    ],
)
def test_bound_columns_that_are_not_one_text_type_are_refused_before_a_draw(
    types: dict[str, pa.DataType],
) -> None:
    with pytest.raises(Exception) as err:
        CompositeHandler().run(_frame(), _node(), _ctx(types))
    assert getattr(err.value, "code", None) == "source_file.declared_column_missing"
    assert "Houston" not in str(err.value)


def test_each_role_may_have_its_own_text_width() -> None:
    mixed = {"city": pa.string(), "state": pa.large_string(), "zip": pa.string()}
    frame, _ = CompositeHandler().run(_frame(), _node(), _ctx(mixed))
    assert list(frame["state"]) == ["TX"] * 3


def test_a_text_schema_with_a_non_text_array_is_refused_before_a_draw() -> None:
    """A transform rebinds `city` to integers after the source schema said text."""
    text = {"city": pa.string(), "state": pa.string(), "zip": pa.string()}
    frame = _frame()
    frame["city"] = [100, 200, 300]
    with pytest.raises(Exception) as err:
        CompositeHandler().run(frame, _node(), _ctx(text))
    assert getattr(err.value, "code", None) == "source_file.declared_column_missing"
    assert frame["city"].tolist() == [100, 200, 300]


def test_a_keep_group_with_no_schema_is_refused() -> None:
    with pytest.raises(Exception) as err:
        CompositeHandler().run(_frame(), _node(), _ctx(None))
    assert getattr(err.value, "code", None) == "source_file.declared_column_missing"


def test_a_group_that_keeps_nothing_needs_no_schema_and_masks_the_state() -> None:
    node = WorkNode(
        table="t",
        columns=("city", "state", "zip"),
        kind="composite",
        strategy="<composite>",
        provider="composite_city_state_zip",
        plan_slice=_seed(keep=False),
    )
    registry = NamespaceRegistry(
        bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", node.columns),)),)
    )
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=registry,
        job_seed=_SEED,
    )
    frame, _ = CompositeHandler().run(_frame(), node, ctx)
    assert all(s != "TX" for s in frame["state"])


def test_the_declared_access_of_a_keep_member_reads_the_kept_state_and_never_writes_it() -> None:
    entry = {
        "name": "city",
        "strategy": "faker",
        "provider": "composite_city_state_zip",
        "coherent_with": ["zip"],
        "provider_config": {"keep": ["state"]},
    }
    access = column_access(entry, get_default_registry())
    assert {"city", "zip", "state"} <= access.reads
    assert access.writes == frozenset({"city", "zip"})
    plain = dict(entry, provider_config={}, coherent_with=["zip", "state"])
    assert column_access(plain, get_default_registry()).writes == frozenset(
        {"city", "state", "zip"}
    )


def test_a_group_with_no_keep_builds_the_frames_main_builds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AT-K10: with no `keep` the frame members are `node.columns` in sorted order, as on main."""
    from decoy_engine.generation.composite import frame_members
    from decoy_engine.generation.composite._city_state_zip import CompositeCityStateZip

    seen: list[list[bytes | None]] = []
    real = CompositeCityStateZip.generate_bundle

    def record(self: Any, spec: Any, count: int, **kw: Any) -> Any:
        seen.append(list(kw["frames"]))
        return real(self, spec, count, **kw)

    monkeypatch.setattr(CompositeCityStateZip, "generate_bundle", record)
    node = WorkNode(
        table="t",
        columns=("city", "state", "zip"),
        kind="composite",
        strategy="<composite>",
        provider="composite_city_state_zip",
        plan_slice=_seed(keep=False),
    )
    registry = NamespaceRegistry(
        bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", node.columns),)),)
    )
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=registry,
        job_seed=_SEED,
    )
    data = pd.DataFrame(
        {
            "city": ["Houston", None, "Dallas"],
            "state": ["TX", "TX", None],
            "zip": ["77001", "x", "75201"],
        }
    )
    expected = frame_members([data[c] for c in sorted(node.columns)])
    CompositeHandler().run(data, node, ctx)
    assert seen == [expected]


def _declared_run(provider: str, columns: tuple[str, ...], data: pd.DataFrame) -> pd.DataFrame:
    """One handler run of `provider` over a group that declares only `columns`."""
    seed = ColumnSeed(
        namespace=None,
        strategy="<composite>",
        provider=provider,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(),
        coherent_with=(),
    )
    node = WorkNode(
        table="t",
        columns=columns,
        kind="composite",
        strategy="<composite>",
        provider=provider,
        plan_slice=seed,
    )
    registry = NamespaceRegistry(
        bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", columns),)),)
    )
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=registry,
        job_seed=_SEED,
    )
    out, _ = CompositeHandler().run(data.copy(), node, ctx)
    return out


def test_a_member_the_bundle_does_not_write_is_refused_and_never_reaches_output() -> None:
    """A singleton on `person_key` is framed as on main, then refused: the bundle writes no
    `person_key`, so its raw source value would stay in the output."""
    data = pd.DataFrame(
        {
            "person_key": ["RAW-1", "RAW-2"],
            "first_name": ["a", "b"],
            "last_name": ["d", "e"],
            "email": ["g@x.test", "h@x.test"],
        }
    )
    with pytest.raises(ExecutionError) as exc:
        _declared_run("composite_name_email", ("person_key",), data)
    assert exc.value.code == "composite_output_column_missing"
    assert "RAW-1" not in str(exc.value)


@pytest.mark.parametrize(
    ("provider", "declared", "undeclared"),
    [
        ("composite_city_state_zip", "city", "state"),
        ("composite_city_state_zip", "city", "zip"),
        ("composite_address", "city", "street_address"),
        ("composite_address", "city", "state"),
    ],
)
def test_an_undeclared_output_is_read_as_a_source_but_never_keys_the_frame(
    monkeypatch: pytest.MonkeyPatch, provider: str, declared: str, undeclared: str
) -> None:
    """The handler hands the generator a typed source for every output column, so an output
    outside the declared group is read and excluded. The frame, and so every grouped pick, keys on
    the declared members only. A frame that lacks an output column is refused before any draw."""
    cls = {"composite_city_state_zip": CompositeCityStateZip, "composite_address": CompositeAddress}
    seen: dict[str, Any] = {"calls": 0}
    real = cls[provider].generate_bundle

    def spy(self: Any, spec: Any, count: int, **kw: Any) -> Any:
        seen["calls"] += 1
        seen["frames"], seen["sources"] = kw["frames"], kw["member_sources"]
        return real(self, spec, count, **kw)

    monkeypatch.setattr(cls[provider], "generate_bundle", spy)
    cols = {"city": "Houston", "state": "TX", "zip": "77001", "street_address": "1 Main St"}
    data = pd.DataFrame(
        {
            c: [v]
            for c, v in cols.items()
            if provider == "composite_address" or c != "street_address"
        }
    )
    _declared_run(provider, (declared,), data)
    assert seen["frames"] == frame_members([data[declared]])
    assert set(seen["sources"]) == set(cls[provider].output_columns)
    assert seen["sources"][undeclared].tolist() == data[undeclared].tolist()

    seen["calls"] = 0
    with pytest.raises(ExecutionError) as exc:
        _declared_run(provider, (declared,), data.drop(columns=[undeclared]))
    assert exc.value.code == "composite_output_column_missing"
    assert seen["calls"] == 0
