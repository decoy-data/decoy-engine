"""Which child keys a relationship waits for, and which reads no order can satisfy."""

from __future__ import annotations

from decoy_engine.relationships import key_order

A = ("a", ("k", "j"))
M = ("m", ("k", "j"))


def test_a_parent_key_waits_for_every_child_key_that_shares_a_column() -> None:
    for parent in (("m", ("k",)), ("m", ("j", "k")), M):
        child = ("b", tuple(f"c{i}" for i in range(len(parent[1]))))
        order = key_order([(A, M), (parent, child)])
        assert order.ordered == {M: frozenset(), child: frozenset({M})}
        assert not any(order.unordered.values())


def test_a_shared_column_name_in_another_table_is_no_wait() -> None:
    order = key_order([(A, M), (("x", ("k",)), ("b", ("k",)))])
    assert not any(order.ordered.values())


def test_a_self_reference_reads_its_own_shared_member_early() -> None:
    child = ("e", ("org", "boss"))
    order = key_order([(("e", ("org", "id")), child)])
    assert order.ordered[child] == frozenset()
    assert order.unordered[child] == {child}


def test_two_tables_that_read_each_other_have_no_order() -> None:
    one, two = ("a", ("org", "ref")), ("b", ("org", "ref"))
    order = key_order([(("a", ("org", "id")), two), (("b", ("org", "id")), one)])
    assert order.unordered == {one: {two}, two: {one}}
    assert not any(order.ordered.values())


def test_a_cycle_of_whole_keys_is_left_to_the_relationship_graph() -> None:
    one, two = ("a", ("k",)), ("b", ("k",))
    assert not any(key_order([(one, two), (two, one)]).unordered.values())
