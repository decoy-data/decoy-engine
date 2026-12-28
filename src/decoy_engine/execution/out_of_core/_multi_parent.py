"""Multi-parent FK on the out-of-core route: one first-hit-wins parent relation per child tuple.

A child column tuple may declare FK edges to several parent tables (the polymorphic
association). The pandas oracle resolves it by merging the parents' source-to-masked maps
with `dict.setdefault` in `graph.edges` order (`_pandas_adapter._resolve_fk_node`): the first
parent holding a key wins, a row is an orphan only when no parent holds it, and REMAP mints
through the first edge's parent. The out-of-core route joins a child against ONE deduplicated
parent relation per edge, so N parents would mean N joins with the later one overwriting; this
module instead folds the N member relations into one relation with exactly the oracle's
precedence, and the child is then joined as a single-parent child by the unchanged joiners.

Pattern: the priority union. `UNION ALL` the members tagged with their edge rank, keep the
minimum rank per join key, join back for that row's masked columns: the standard SQL
rendering of a COALESCE-in-declared-order lookup over several lookup tables. The three-step
STAGE / `min(rank) GROUP BY key` / JOIN-BACK form is `_relation._build_relation`'s, kept for
the same reason it was chosen there: a `min` over an integer has fixed-size aggregate state
that DuckDB's external hash aggregate spills cleanly, and landing the winners to disk between
the two statements keeps the aggregate and the join from ever being co-resident blocking
operators. Nothing here re-implements a join, a sort or spill; DuckDB owns them.

The members' masked key columns must carry identical Arrow types. The oracle's merged column
is typed from its values (pandas), which a fixed-schema streaming route cannot reproduce byte
for byte, so a type mismatch is refused with the sanctioned `out_of_core_fk_key_dtype_unsupported`
before any output exists; the job runs on the sequential route instead.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from decoy_engine import reasons
from decoy_engine._execution_error import name_text, names_text
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_keys import FK_KEY_DTYPE_UNSUPPORTED_CODE
from decoy_engine.execution.out_of_core._duckdb import PRIVATE_COPY as _PRIVATE_COPY
from decoy_engine.execution.out_of_core._duckdb import connect_duckdb
from decoy_engine.execution.out_of_core._join import _sql_string
from decoy_engine.execution.out_of_core._relation import ParentKeyRelation
from decoy_engine.execution.out_of_core._scratch import (
    duckdb_spill_child,
    precreate_private,
    publish_part,
    read_footer,
)
from decoy_engine.fileaccess import scratch_native

if TYPE_CHECKING:
    from decoy_engine.relationships._graph import RelationshipEdge

_RANK = "__decoy_edge_rank"


def resolve_incoming(
    incoming_edges: Sequence[RelationshipEdge],
    parent_relations: dict[RelationshipEdge, ParentKeyRelation],
    *,
    temp_dir: Path,
    memory_limit: str | None,
) -> tuple[RelationshipEdge, ...]:
    """One joinable edge per child tuple, its relation bound in `parent_relations`.

    Edges sharing `child_columns` are one multi-parent group, in the order they arrive
    (`graph.edges` order, the oracle's precedence). The group's first edge represents it:
    `parent_relations[first]` is rebound to the merged relation, so every downstream
    consumer (REMAP seeds, the WARN and FAIL identity, the per-column component map) reads
    the first parent exactly as the oracle does, and the other members' entries are removed. A
    member file is removed only when no remaining entry still points at it: every edge from the
    same parent columns shares one file, which a sibling child, another column of this child or
    a second group may still read. A singleton group passes through untouched. A group whose
    edges disagree on the orphan policy is refused with the planner's own code,
    `orphan_policy_conflict`, before anything is merged.
    """
    groups: dict[tuple[str, ...], list[RelationshipEdge]] = {}
    for edge in incoming_edges:
        groups.setdefault(edge.child_columns, []).append(edge)
    representatives: list[RelationshipEdge] = []
    merged_count = 0
    for members in groups.values():
        first = members[0]
        representatives.append(first)
        if len(members) == 1:
            continue
        policies = {edge.orphan_policy for edge in members}
        if len(policies) > 1:
            # The planner rejects this at graph build (`orphan_policy_conflict`); a graph
            # that bypassed it must not be resolved under the first edge's policy silently.
            raise ExecutionError(
                code=reasons.runtime.ORPHAN_POLICY_CONFLICT,
                message=(
                    f"out-of-core multi-parent FK: the edges into {name_text(first.child_table)}."
                    f"{names_text(first.child_columns)} declare different orphan policies "
                    f"({sorted(p.value for p in policies)}); one policy per child tuple is "
                    "required, as the planner enforces at graph build."
                ),
            )
        member_relations = tuple(parent_relations[edge] for edge in members)
        parent_relations[first] = merge_parent_relations(
            member_relations,
            parent_tables=tuple(edge.parent_table for edge in members),
            temp_dir=temp_dir / f"group_{merged_count}",
            memory_limit=memory_limit,
        )
        merged_count += 1
        for edge in members[1:]:
            del parent_relations[edge]
        # The merged copy supersedes the members, but edges from one parent's columns share one
        # file (`_relation._edge_stem`); the runner's teardown removes a file still in use here.
        in_use = {relation.path for relation in parent_relations.values()}
        for relation in member_relations:
            if relation.path not in in_use:
                relation.path.unlink(missing_ok=True)
    return tuple(representatives)


def merge_parent_relations(
    relations: Sequence[ParentKeyRelation],
    *,
    parent_tables: Sequence[str] = (),
    temp_dir: Path,
    memory_limit: str | None,
) -> ParentKeyRelation:
    """Fold member relations (in precedence order) into one first-hit-wins relation."""
    if len(relations) == 1:
        return relations[0]
    first = relations[0]
    masked_columns = first.masked_key_columns
    first_types = _masked_types(first)
    for relation in relations[1:]:
        if relation.masked_key_columns != masked_columns:
            raise AssertionError("multi-parent members must share one child tuple arity")
        types = _masked_types(relation)
        if types != first_types:
            raise ExecutionError(
                code=FK_KEY_DTYPE_UNSUPPORTED_CODE,
                message=(
                    "out-of-core multi-parent FK: the parents' masked key types differ "
                    f"({', '.join(map(str, first_types))} vs {', '.join(map(str, types))}); "
                    "a fixed output schema cannot reproduce the oracle's value-typed merged "
                    "column byte for byte, so the job is rejected rather than allowed to drift. "
                    "Run it with execution_mode='sequential'."
                ),
            )
    out_path = temp_dir / "merged_key_relation.parquet"
    columns = ", ".join([first.join_key_column, *masked_columns])
    members_sql = " UNION ALL ".join(
        f"SELECT {rank} AS {_RANK}, {columns} FROM read_parquet({_sql_string(str(r.path))}, hive_partitioning = false)"
        for rank, r in enumerate(relations)
    )
    # Written to a part file of this build's own (made exclusively), renamed onto the final name
    # once the whole relation is built: a failed or concurrent build never touches another's file.
    with publish_part(temp_dir, "merged_key_relation", out_path) as part_path:
        # Staged and winners files live in the build's own spill child, whose removal removes them.
        with duckdb_spill_child(temp_dir) as spill:
            staged_path = Path(spill.local_path("merged_key_staged.parquet"))
            winners_path = Path(spill.local_path("merged_key_winners.parquet"))
            conn = connect_duckdb(temp_dir=spill, memory_limit=memory_limit)
            try:
                staged = precreate_private(staged_path)
                scratch_native(
                    conn.execute, f"COPY ({members_sql}) TO ? ({_PRIVATE_COPY})", [staged]
                )
                staged_sql = (
                    f"read_parquet({_sql_string(str(staged_path))}, hive_partitioning = false)"
                )
                winners = precreate_private(winners_path)
                scratch_native(
                    conn.execute,
                    f"""
                    COPY (
                        SELECT {first.join_key_column}, min({_RANK}) AS __decoy_win_rank
                        FROM {staged_sql}
                        GROUP BY {first.join_key_column}
                    ) TO ? ({_PRIVATE_COPY})
                    """,
                    [winners],
                )
                masked_select = ", ".join(f"s.{col} AS {col}" for col in masked_columns)
                out = precreate_private(part_path)
                scratch_native(
                    conn.execute,
                    f"""
                    COPY (
                        SELECT s.{first.join_key_column}, {masked_select}
                        FROM {staged_sql} s
                        JOIN read_parquet({_sql_string(str(winners_path))}, hive_partitioning = false) w
                          ON s.{first.join_key_column} = w.{first.join_key_column}
                         AND s.{_RANK} = w.__decoy_win_rank
                    ) TO ? ({_PRIVATE_COPY})
                    """,
                    [out],
                )
            finally:
                scratch_native(conn.close)
        merged = ParentKeyRelation(
            path=out_path,
            join_key_column=first.join_key_column,
            masked_key_columns=masked_columns,
            max_sort_payload_row_bytes=max(r.max_sort_payload_row_bytes for r in relations),
            source_key_types=first.source_key_types,
            member_key_types=tuple(
                (
                    parent_tables[i] if i < len(parent_tables) else f"parent {i + 1}",
                    r.source_key_types,
                )
                for i, r in enumerate(relations)
            ),
        )
    return merged


def _masked_types(relation: ParentKeyRelation) -> tuple[str, ...]:
    schema = read_footer(relation.path).schema.to_arrow_schema()
    return tuple(str(schema.field(name).type) for name in relation.masked_key_columns)


__all__ = ["merge_parent_relations", "resolve_incoming"]
