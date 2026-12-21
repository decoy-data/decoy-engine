"""Unit coverage of the multi-parent merge (`out_of_core/_multi_parent.py`).

`merge_parent_relations` folds N deduplicated parent relations into one first-hit-wins
relation keyed by edge rank; `resolve_incoming` groups a table's incoming edges by child
tuple and binds each multi-parent group's first edge to the merged relation. The parity
contract against the oracle is `tests/parity/test_phase_d_dmp_multi_parent_ooc.py`; this file
pins the mechanism.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core import _multi_parent as multi_parent_mod
from decoy_engine.execution.out_of_core import _scratch as scratch_mod
from decoy_engine.execution.out_of_core import build_parent_key_relation
from decoy_engine.execution.out_of_core._multi_parent import (
    merge_parent_relations,
    resolve_incoming,
)
from decoy_engine.execution.out_of_core._relation import ParentKeyRelation
from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge

_SEED = b"\x00" * 8


def _seed(strategy: str = "passthrough", namespace: str | None = None) -> ColumnSeed:
    return ColumnSeed(
        namespace=namespace,
        strategy=strategy,
        provider=strategy,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=namespace is not None,
        provider_config=(),
        coherent_with=(),
    )


def _plan(tables: dict[str, dict[str, ColumnSeed]]) -> Any:
    return SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=_SEED,
            per_table=tuple(
                (t, TableSeed(per_column=tuple(cols.items()), per_group=()))
                for t, cols in tables.items()
            ),
        )
    )


def _edge(parent: str, child_cols: tuple[str, ...] = ("ref",)) -> RelationshipEdge:
    return RelationshipEdge(
        parent_table=parent,
        parent_columns=tuple(f"k{i}" if i else "k" for i in range(len(child_cols))),
        child_table="X",
        child_columns=child_cols,
        namespace="ns",
        orphan_policy=OrphanPolicy.PRESERVE,
    )


def _relation(
    tmp_path: Path, parent: str, keys: list[Any], *, dtype: pa.DataType | None = None
) -> ParentKeyRelation:
    """A passthrough relation: masked value == key, so precedence is visible as a table name
    suffix only through which parent's relation a key came from."""
    plan = _plan({parent: {"k": _seed()}})
    table = pa.table({"k": pa.array(keys, dtype or pa.string())})
    return build_parent_key_relation(
        plan=plan, parent=table, edge=_edge(parent), temp_dir=tmp_path / parent
    )


def _relation_tagged(tmp_path: Path, parent: str, keys: list[str]) -> ParentKeyRelation:
    """A relation whose masked value carries the parent's name, so the winner is readable."""
    path = tmp_path / parent / "rel.parquet"
    path.parent.mkdir(parents=True)
    from decoy_engine.execution._fk_keys import fk_join_key_tuple

    pq.write_table(
        pa.table(
            {
                "__decoy_fk_join_key": pa.array(
                    [fk_join_key_tuple((k,)) for k in keys], pa.string()
                ),
                "__decoy_masked_key": pa.array([f"{parent}:{k}" for k in keys], pa.string()),
            }
        ),
        path,
    )
    return ParentKeyRelation(path=path, max_sort_payload_row_bytes=len(parent) + 10)


def _rows(relation: ParentKeyRelation) -> dict[str, str]:
    table = pq.read_table(relation.path)
    return dict(zip(table.column(0).to_pylist(), table.column(1).to_pylist(), strict=True))


def test_merge_keeps_one_row_per_key_and_the_lowest_rank_wins(tmp_path: Path) -> None:
    first = _relation_tagged(tmp_path, "P1", ["a", "shared"])
    second = _relation_tagged(tmp_path, "P2", ["b", "shared", "both23"])
    third = _relation_tagged(tmp_path, "P3", ["c", "shared", "both23"])
    merged = merge_parent_relations(
        (first, second, third), temp_dir=tmp_path / "m", memory_limit=None
    )
    values = set(_rows(merged).values())
    assert values == {"P1:a", "P1:shared", "P2:b", "P2:both23", "P3:c"}
    assert merged.masked_key_columns == first.masked_key_columns
    assert merged.max_sort_payload_row_bytes == max(
        r.max_sort_payload_row_bytes for r in (first, second, third)
    )
    assert [p.name for p in merged.path.parent.glob("*.parquet")] == [
        merged.path.name
    ]  # scratch removed


def test_merge_of_one_relation_is_the_relation_itself(tmp_path: Path) -> None:
    only = _relation_tagged(tmp_path, "P1", ["a"])
    assert merge_parent_relations((only,), temp_dir=tmp_path / "m", memory_limit=None) is only


def test_merge_refuses_differing_masked_key_types(tmp_path: Path) -> None:
    ints = _relation(tmp_path, "P1", [1, 2], dtype=pa.int64())
    floats = _relation(tmp_path, "P2", [2.0, 3.0], dtype=pa.float64())
    with pytest.raises(ExecutionError) as exc:
        merge_parent_relations((ints, floats), temp_dir=tmp_path / "m", memory_limit=None)
    assert exc.value.code == "out_of_core_fk_key_dtype_unsupported"
    # The text is the catalog summary: neither a type nor a value rides in it.
    assert str(exc.value) == str(
        reasons.safe_reason_summary(exc.value.code.namespace, exc.value.code)
    )
    assert "1" not in str(exc.value).replace("int64", "").replace("sequential", "")
    assert not (tmp_path / "m").exists() or not list((tmp_path / "m").rglob("*.parquet"))


def test_resolve_incoming_passes_singletons_through_and_groups_by_child_tuple(
    tmp_path: Path,
) -> None:
    a1, a2 = _relation_tagged(tmp_path, "A1", ["x"]), _relation_tagged(tmp_path, "A2", ["y"])
    b = _relation_tagged(tmp_path, "B", ["z"])
    e_a1, e_a2, e_b = _edge("A1", ("ref",)), _edge("A2", ("ref",)), _edge("B", ("other",))
    relations = {e_a1: a1, e_a2: a2, e_b: b}
    edges = resolve_incoming(
        (e_a1, e_b, e_a2), relations, temp_dir=tmp_path / "m", memory_limit=None
    )
    assert edges == (e_a1, e_b)  # the first edge represents its group; relative order kept
    assert relations[e_b] is b  # a singleton is untouched
    assert set(_rows(relations[e_a1]).values()) == {"A1:x", "A2:y"}  # rebound to the merge
    assert e_a2 not in relations  # the other member is gone from the mapping ...
    assert not a1.path.exists() and not a2.path.exists()  # ... and both member files from disk
    assert b.path.exists()


def test_resolve_incoming_refuses_edges_that_disagree_on_the_orphan_policy(tmp_path: Path) -> None:
    """The planner's `orphan_policy_conflict` rule, re-checked where a hand-built graph could
    bypass it: nothing is merged, nothing is unlinked, and the code is the planner's."""
    first = _edge("P1")
    second = RelationshipEdge(
        **{**first.__dict__, "parent_table": "P2", "orphan_policy": OrphanPolicy.REMAP}
    )
    relations = {
        first: _relation_tagged(tmp_path, "P1", ["a"]),
        second: _relation_tagged(tmp_path, "P2", ["b"]),
    }
    with pytest.raises(ExecutionError) as exc:
        resolve_incoming(
            [first, second], relations, temp_dir=tmp_path / "merged", memory_limit=None
        )
    assert exc.value.code == "orphan_policy_conflict"
    assert str(exc.value) == str(
        reasons.safe_reason_summary(exc.value.code.namespace, exc.value.code)
    )
    assert set(relations) == {first, second}
    assert all(r.path.exists() for r in relations.values())
    assert not (tmp_path / "merged").exists()


def test_resolve_incoming_with_no_multi_parent_group_builds_nothing(tmp_path: Path) -> None:
    b = _relation_tagged(tmp_path, "B", ["z"])
    e_b = _edge("B")
    relations = {e_b: b}
    assert resolve_incoming((e_b,), relations, temp_dir=tmp_path / "m", memory_limit=None) == (e_b,)
    assert relations == {e_b: b} and b.path.exists()
    assert not (tmp_path / "m").exists()


# -- the merged relation is published only once it is built (S2a-1c-ii-b) --------------------


def _merge_inputs(tmp_path: Path) -> tuple[tuple[ParentKeyRelation, ...], Path]:
    members = (
        _relation_tagged(tmp_path, "P1", ["a", "shared"]),
        _relation_tagged(tmp_path, "P2", ["b", "shared"]),
    )
    return members, tmp_path / "m"


def _left_over(group: Path) -> list[Path]:
    return [*group.glob("*.part"), *group.glob("duckdb-*")]


def test_failed_rebuild_keeps_the_earlier_merged_relation(tmp_path, monkeypatch) -> None:
    """A retry that fails before it writes anything must not delete the merged relation a good
    build left at the same path."""
    members, group = _merge_inputs(tmp_path)
    first = merge_parent_relations(members, temp_dir=group, memory_limit=None)
    before = first.path.read_bytes()

    def refuse(*, temp_dir, memory_limit=None):
        raise OSError("injected: connection setup failed")

    monkeypatch.setattr(multi_parent_mod, "connect_duckdb", refuse)
    with pytest.raises(OSError, match="injected"):
        merge_parent_relations(
            (_relation_tagged(tmp_path, "P3", ["x"]), _relation_tagged(tmp_path, "P4", ["y"])),
            temp_dir=group,
            memory_limit=None,
        )
    assert first.path.read_bytes() == before
    assert _left_over(group) == []


def test_a_failed_copy_keeps_the_earlier_merged_relation(tmp_path, monkeypatch) -> None:
    members, group = _merge_inputs(tmp_path)
    first = merge_parent_relations(members, temp_dir=group, memory_limit=None)
    before = first.path.read_bytes()
    real_connect = multi_parent_mod.connect_duckdb
    reached: list[str] = []

    class _FailsAtTheLastCopy:
        def __init__(self, conn: Any) -> None:
            self._conn = conn
            self.calls = 0

        def execute(self, sql: str, params: Any = None) -> Any:
            self.calls += 1
            if self.calls == 3:  # the final COPY, whose target is this build's part file
                reached.append(params[0])
                raise OSError("injected: copy failed")
            return self._conn.execute(sql, params)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._conn, name)

    monkeypatch.setattr(
        multi_parent_mod,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: _FailsAtTheLastCopy(
            real_connect(temp_dir=temp_dir, memory_limit=memory_limit)
        ),
    )
    with pytest.raises(FileAccessReadError):  # the scratch boundary's mapping of the OSError
        merge_parent_relations(members, temp_dir=group, memory_limit=None)
    (target,) = reached
    assert Path(target).parent == group and target.endswith(".part"), target
    assert first.path.read_bytes() == before
    assert _left_over(group) == []


def test_a_concurrent_merge_keeps_its_own_part_file(tmp_path, monkeypatch) -> None:
    """Two merges into one directory: the second one's early failure removes only its own part
    file, never the first one's."""
    members, group = _merge_inputs(tmp_path)
    real_connect = multi_parent_mod.connect_duckdb
    seen: dict[str, Any] = {}

    def refuse(*, temp_dir, memory_limit=None):
        raise OSError("injected: connection setup failed")

    class _PauseBeforeTheLastCopy:
        def __init__(self, conn: Any) -> None:
            self._conn = conn
            self.calls = 0

        def execute(self, sql: str, params: Any = None) -> Any:
            self.calls += 1
            if self.calls == 3 and "second" not in seen:
                seen["first_parts"] = sorted(group.glob("*.part"))
                monkeypatch.setattr(multi_parent_mod, "connect_duckdb", refuse)
                with pytest.raises(OSError, match="injected"):
                    merge_parent_relations(members, temp_dir=group, memory_limit=None)
                seen["second"] = True
                seen["after_second"] = sorted(group.glob("*.part"))
            return self._conn.execute(sql, params)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._conn, name)

    monkeypatch.setattr(
        multi_parent_mod,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: _PauseBeforeTheLastCopy(
            real_connect(temp_dir=temp_dir, memory_limit=memory_limit)
        ),
    )
    first = merge_parent_relations(members, temp_dir=group, memory_limit=None)
    assert len(seen["first_parts"]) == 1
    assert seen["after_second"] == seen["first_parts"], "the first merge's part file survives"
    assert first.path.exists() and _left_over(group) == []


def test_nothing_that_can_raise_follows_the_merge_publish(tmp_path, monkeypatch) -> None:
    members, group = _merge_inputs(tmp_path)
    first = merge_parent_relations(members, temp_dir=group, memory_limit=None)
    before = first.path.read_bytes()
    later = (_relation_tagged(tmp_path, "P3", ["x"]), _relation_tagged(tmp_path, "P4", ["y"]))

    def boom(self: Any, **_: Any) -> None:
        raise RuntimeError("injected")

    monkeypatch.setattr(ParentKeyRelation, "__init__", boom)
    with pytest.raises(RuntimeError, match="injected"):
        merge_parent_relations(later, temp_dir=group, memory_limit=None)
    assert first.path.read_bytes() == before
    assert _left_over(group) == []


def test_merge_part_file_is_removed_when_its_creation_fails(tmp_path, monkeypatch) -> None:
    members, group = _merge_inputs(tmp_path)
    group.mkdir(mode=0o700)  # adopting a missing directory closes descriptors of its own
    real_close = scratch_mod.os.close
    raised: list[bool] = []

    def close_then_fail(fd: int) -> None:
        real_close(fd)
        if not raised:
            raised.append(True)
            raise OSError("injected: close failed")

    monkeypatch.setattr(scratch_mod.os, "close", close_then_fail)
    with pytest.raises(OSError, match="injected"):
        merge_parent_relations(members, temp_dir=group, memory_limit=None)
    assert raised and _left_over(group) == []
