"""TYPE-ROUNDTRIP S1: what shuffle's exact output does beside the other nodes (AT-7b, AT-8 REMAP,
AT-20, AT-22, AT-22b).

A column a later node reads keeps today's path, an FK child follows the published parent key,
and a REMAP side frame never records.
"""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.execution.native._determinism_protocol import provider_for
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry
from tests._declared_schema import UNDECLARED_ON_PURPOSE
from tests.parity import _d2b_shapes as s
from tests.unit.execution.strategies import _shuffle_exact_support as sup
from tests.unit.execution.when import _write_support as ws

ROUTES = ["full", "sequential"]


# AT-22 / AT-22b a later reader of the column sees what is published


@pytest.mark.parametrize("route", ROUTES)
def test_at22_a_derived_reader_keeps_the_exact_column(route: str) -> None:
    # EXACT-PRODUCED-INTS E1: a column a `derived` expression reads is ingested as exact integers,
    # so it stays int64 (it was rounded to double above 2**53 before) and the expression sees the
    # exact value.
    c = pa.array([2**53 + 1, 1, None, 2, 3, 4], pa.int64())
    out = sup.run(sup.derived_job(c, "case_when(c > 9007199254740992, 1, 0)"), route).outputs["T"]
    got = out.column("c")
    assert str(got.type) == "int64"
    assert got.to_pylist() == c.take(pa.array(sup.expected_indices(c))).to_pylist()
    published = got.to_pylist()
    want = [None if v is None else int(v > 9007199254740992) for v in published]
    assert out.column("d").to_pylist() == want
    assert 1 in want  # the 2**53 + 1 row compares exactly


@pytest.mark.parametrize("route", ROUTES)
def test_at22b_a_gated_derived_reader_keeps_the_column_on_todays_path(route: str) -> None:
    c = pa.array([1.5, float("nan"), 2.5, 3.5, -1.0], pa.float64())
    out = sup.run(sup.derived_job(c, "c", when="flag == 1 or c > 0"), route).outputs["T"]
    assert out.column("d").to_pylist() == out.column("c").to_pylist()
    assert out.column("c").to_pylist().count(None) == 1  # NaN is null on today's path


# AT-7(b) a bundle that writes the shuffled column wins


@pytest.mark.parametrize("route", ROUTES)
def test_at7b_a_bundle_writing_the_column_leaves_no_source_value(route: str) -> None:
    n = 6
    table = pa.table(
        {
            "first_name": pa.array([f"src-first{i}" for i in range(n)]),
            "last_name": pa.array([f"src-last{i}" for i in range(n)]),
            "email": pa.array([f"src{i}@x.test" for i in range(n)]),
        }
    )
    plan = s.make_plan(
        {"t": s.table_seed({"first_name": ws.bundle(), "email": sup.shuffle_seed()})}
    )
    names = NamespaceRegistry(bindings=(NamespaceBinding("nm", (("t", ("first_name",)),)),))
    out = sup.run(
        s.Shape(plan, s.graph(), {"t": table}, UNDECLARED_ON_PURPOSE), route, names
    ).outputs["t"]
    assert not any("@x.test" in str(v) for v in out.column("email").to_pylist())


# AT-8 REMAP side frame


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("name", ["some_orphans", "all_orphans"])
def test_at8_remap_through_a_shuffled_parent_is_unchanged(name: str, route: str) -> None:
    keys = {"some_orphans": ["s1", "s2", "zz1", "zz2", "s3"], "all_orphans": ["zz1", "zz2", "zz3"]}
    res = sup.run(sup.remap_job(keys[name]), route)
    assert res.outputs["orders"].column("customer_id").to_pylist() == PIN_REMAP[name]
    assert res.outputs["customers"].column("customer_id").type == pa.string()


PIN_REMAP = {
    "some_orphans": ["s3", "s5", "zz1", "zz2", "s2"],
    "all_orphans": ["zz3", "zz2", "zz1"],
}


# AT-20 an FK child follows the published parent key


@pytest.mark.parametrize("route", ROUTES)
def test_at20_the_child_key_is_the_published_parent_key(route: str) -> None:
    shape, rows = sup.fk_job()
    parent = shape.sources["customers"].column("id")
    perm_n = int((~sup.missing_positions(parent)).sum())
    perm = provider_for("mask.shuffle").permutation(sup.mask_key(), sup.NS, "id", perm_n)
    assert not np.array_equal(perm, np.argsort(perm))
    assert any(perm[i] != np.argsort(perm)[i] for i in range(perm_n))
    res = sup.run(shape, route)
    published = res.outputs["customers"].column("id")
    assert published.type == pa.int64()
    child = res.outputs["orders"].column("customer_id").to_pylist()
    assert child == [published[i].as_py() for i in rows]
    assert 2**53 + 1 in published.to_pylist()
