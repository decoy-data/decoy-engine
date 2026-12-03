Status: plan

# TYPE-ROUNDTRIP S1: `shuffle` writes the source type and exact values

Owner: Cam. Author: Opus (planner). Date: 2026-12-03. Row: TYPE-ROUNDTRIP (group mask, 1.0). Slice: S1 of S0 to S3. Risk: R2 (output types and some output values change for `shuffle`; no key, seed, vault, plan hash or route change). Plan review: Dennis (up to 2 rounds), then Codex. Code gate: Codex and Dennis.

Parent plan: the row plan TYPE-ROUNDTRIP rev 6 (dev-loop state `plans/TYPE-ROUNDTRIP.md`, Codex delta GO on rev 6). This file is the S1 slice of it, re-anchored at the current `origin/main` and narrowed to S1. Where this file and rev 6 differ, this file wins for S1 (section 11 lists the differences). S0 merged as engine #924 (`a8afeaac`).

Review history: rev 2 (2026-12-03) applies Dennis round 1: B1 pins the gather row order in AT-2 and AT-20 (independent `provider_for` permutation, 9+ distinct values, inverse and second-draw mutations); M1 fixes the baseline counts to 27 full and 42 chunked rows. Rev 3 applies Codex round 1: nested field metadata scrubbed in the chunk types (4.4, AT-18); a fixed int cell with a precondition that its order differs from the inverse and a second draw, and AT-20 children reference every parent row; AT-8 kind and table mutations moved to isolated unit cells; AT-19(b) pinned on its own; `named_reads` = `access.reads` with real AT-23 mutations; the U8 parity test migrates to `ExactColumn`. Rev 4 applies the advisor redesign after Codex round 2: the cast is deleted and the assembler falls back to today's path for a type that differs from its scrubbed output type (N5b, AT-18, new AT-2 `list<struct>` cell); AT-20 pins fixed inputs and asserts the permutation is not self-inverse. Rev 5: Codex exact-head check at b3c31a14 closed both round 2 blockers; the AT-2 cast-regression cell now pins two list rows holding two structs and one struct, so restoring the cast fails validation on PyArrow 25.0.1.

Rules consulted: `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `bugfix.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `proportionality.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `architecture.md` (placement and fan-out), `workspace-and-vcs.md` (commit messages).

Anchors: a path with no prefix is under `src/decoy_engine/` in decoy-engine. Line numbers were read at `origin/main` `138045824` (2026-12-03) in the worktree `wt-type-rt-s1`. Builders re-measure at their slice base.

Builders and testers: read `/home/cam/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md` first and fill its section 5 done-state list in the report. Never run pytest or Python on the devbox (.55); every test runs on a node through `vm-run`. Commits: Conventional Commits subject, 72 characters max, short, final line `cam`. Lint own edits (`ruff check`, `ruff format --check`, `mypy`) on a node before each commit.

## 1. Frame

On the pandas routes, `shuffle` sends a column Arrow -> pandas -> `object` list -> `from_pandas` inference. The S0 matrix (`tests/sentry/baselines/type-roundtrip-drift.json`) records what that does today, full-frame route:

| Source | Today (S0 baseline, `shuffle|<source>|<null>|full`) | Class |
|---|---|---|
| `int64` with a null, holding 2**53+1 | `double`, 2**53+1 rounded (`!values`) | data loss |
| `int8`, `int32` with a null | `double` | type drift |
| `int8`, `int32` with no null | `int64` | type drift |
| `uint64` with no null, holding 2**64-1 or 2**63+5 | uncoded `OverflowError`, the job fails | function break |
| `uint64` with a null | `double`, values rounded | data loss |
| `float`, `double` holding NaN | NaN becomes null (`!values`); `float` also becomes `double` | data change |
| `decimal128(12,2)`, `decimal256(40,4)` | re-inferred precision (`decimal128(8,2)`, `decimal128(10,4)`) | type drift |
| `date64` | `date32` | type drift |
| `timestamp[ns]` | `timestamp[us]`, nanoseconds lost (`!values`) | data loss |
| `timestamp[ms, tz=UTC]` | `timestamp[us, tz=UTC]` | type drift |
| `list<int64>` holding `[2**53+1, null]` | `list<double>`, value rounded | data loss |
| `struct<a: int16>` | `struct<a: int64>`; with a null `struct<a: double>` (`!values`) | type drift, data change |

That is 27 full-route rows (every listed source in both null variants, except `c_i64_null`, which drifts only with a null). The 42 `shuffle|*|chunked` rows are `refused:strategy_not_chunk_safe`: `shuffle` is not chunk-safe by design, the refusal is coded and value-free, and S1 does not change it.

`hash` on the same inputs is exact because it reads its input from the source Arrow column kept on the side (`execution/_exact_int_sources.py`) and pandas only carries what it produced. `shuffle` does the opposite: its output is its input values, and they ride pandas both ways.

## 2. Guarantee and non-goals

Guarantee G1 (S1). On every pandas route that runs handlers (full frame, sequential, and the physical shadow that delegates to the pandas adapter), an ungated, non-nested `shuffle` column whose type holds no dictionary at any depth and whose type equals its scrubbed output type (no child field metadata, no rewritten extension type), and that no later node names, leaves with:

- the source column's Arrow type (after the O3 text rule: `large_string` leaves as `string` while it fits 32-bit offsets, as a carried column does);
- the source column's exact multiset of non-missing values;
- every row the frame reads as missing (Arrow null, float NaN) in its own position with its own source value (null stays null, NaN stays NaN);
- the same permutation of the other rows as today.

Supporting guarantees:

- G3. An exact output never brings back a source value under a rule that changed it: a gather is recorded only for a column no earlier node wrote, and any later write to the column drops it.
- G5. Errors stay coded and value-free. An exact column whose length differs from the source rows raises `output_assembly_rows_changed` with counts only.
- G6. A column that S1 does not cover takes today's frame path, unchanged. S1 is never worse than today for any column.

Non-goals (follow-ups in section 10):

- N1. Ingest into pandas does not change.
- N2. A `when:`-gated `shuffle` keeps today's path.
- N3. `redact` is S2. No other strategy changes.
- N4. A `shuffle` on a column an earlier node wrote (a composite chain) keeps today's path.
- N5. A dictionary-typed column (top level or nested) keeps today's path (`string` out).
- N5b. A column whose type carries field metadata below the top level keeps today's path. Its exact type would need a rebuild with scrubbed child fields, and the cast that does that corrupts some nested types on PyArrow 25.0.1 (apache/arrow#51639).
- N6. A shuffled column that a later node names (expression, `when:` predicate, source read, or unknown reads) keeps today's path, so the later node reads what is published.
- N7. Chunked and out-of-core routes: `shuffle` stays refused there.

## 3. Behavior and failure modes

### 3.1 Behavior after S1

| Input | Today | After S1 |
|---|---|---|
| `shuffle` on `int64 [2**53+1, 1, 2, null]` | `double`, 2**53+1 rounded | `int64`, exact multiset, null in place |
| `shuffle` on `int8` / `int32` (null or not) | `double` or `int64` | `int8` / `int32` |
| `shuffle` on null-free `uint64` holding 2**64-1 | uncoded `OverflowError` | `uint64`, exact; the job succeeds |
| `shuffle` on `float` / `double` with NaN (and null) | NaN becomes null; `float` becomes `double` | source type; NaN and null stay in their rows |
| `shuffle` on decimal, `date64`, `timestamp[ns]`, `timestamp[ms, tz]`, `list<int64>`, `struct<a: int16>` | re-inferred type, some values changed | source type, exact values |
| `shuffle` on `large_string` | `string` | `string` (O3, unchanged) |
| `shuffle` on a nested column with child field metadata (for example `struct<a: int16>` whose child field `a` holds metadata) | frame path | unchanged (N5b) |
| `shuffle` on `dictionary<int32, string>`, nested dictionary | `string` | `string` (N5, unchanged) |
| `shuffle` with `when:` | frame path | unchanged (N2) |
| `shuffle` column named by a later `derived`, `when:` or `reads_unknown` node | frame path | unchanged (N6) |
| `shuffle` on an FK parent key | frame path, key ingests exact (`lossless_int_columns`) | exact output; equals the frame values the child map reads |
| `shuffle` on a chunked or out-of-core job | `refused:strategy_not_chunk_safe` | unchanged (N7) |
| every other strategy | unchanged | unchanged |

### 3.2 Failure modes and their guards

| # | Failure mode | Class | Guard |
|---|---|---|---|
| F1 | A later node rewrites a shuffled column, but the gathered output still publishes source rows | leak | `begin_node` drops outputs for every column in the next node's `writes` (rule 1 in 4.3); AT-6 |
| F1b | A wildcard node (`ResolvedOperation.wildcard`) rewrites the shuffled column though `writes` names another column | leak | a wildcard node drops every output for its table and marks the table all-written; AT-6(b) |
| F2 | The gather is built from a column an earlier node wrote, so the source value replaces the masked one | leak | `gather` records nothing when the column or table is already in the written set; AT-7 |
| F3 | A gated call records an output that covers only the selected rows | data loss | the record helper ignores calls with `ctx.gate_positions` set; AT-8, AT-14 |
| F3b | A nested call (`ctx.nested_outer_column` set) records against the outer column | function break | the record helper ignores nested calls; AT-8 |
| F4 | REMAP runs the parent's `shuffle` on an orphan-keys frame inside the FK child's node (`_strategies/_orphan.py:139-151`), with `ctx.current_table` set to the parent; a same-named FK column matches the child's write set | leak or function break | recording opens only inside a `scalar` node, only for `ctx.current_table` equal to the node table, only at the node's row count; AT-8 unit cells and the REMAP end-to-end cell |
| F5 | The gather uses Arrow validity while the frame treats NaN as missing, so a NaN row moves | data change | the take index is identity at every row the frame reads as missing; AT-2 NaN cells |
| F6 | The permutation changes (determinism break) | determinism | the handler's RNG draw and frame write are untouched; `TestMaskShuffleGolden` stays green with its file unedited; AT-3 |
| F7 | A gathered text column skips O3 and leaves as `large_string` | route difference | the assembler applies one text rule to carried and exact columns; AT-2 `large_string` cell |
| F7b | A gathered column keeps source field metadata that can hold raw sample values | leak (in-memory result) | exact columns are passed to `attach_output_metadata` as `hinted`, not `carried`, so the top-level field carries no field metadata; an exact column whose type differs from its scrubbed output type (child field metadata, or an extension type `output_schema` rewrites) is removed from `arrow_columns` in the assembler and takes today's frame path (N5b); AT-18 |
| F7d | A dictionary column keeps dictionary entries of rows a filter or quarantine removed | leak (removed value) | `take_arrow_columns` resolves no `Gather` for a type holding a dictionary at any depth; AT-19 |
| F7e | A later node (`derived`, `when:` predicate, source read) reads the frame value, so its result can contradict the exact published value | data loss (inconsistent row) | `begin_node` drops a `Gather` for every column in the next node's `named_reads` (all of the table's on `reads_unknown`); AT-22, AT-22b |
| F7f | An FK child maps through the parent's frame values, which differ from the published gathered key | data loss (FK mismatch) | FK key columns ingest as exact nullable integers (`execution/_fk_keys.py`, `lossless_int_columns`), so frame and gather agree; AT-20 |
| F8 | The pandas metadata blob names a dtype for a gathered column that makes `to_pandas` fail on read-back | function break | AT-10 reads every output back through Parquet and `to_pandas()`; resolution pre-decided in 4.4 |
| F9 | A handler route does not pass exact columns to the assembler, so it keeps the old types | function break | AST sentry AT-11 fails closed on every assembler call without `arrow_columns=<...>.take_arrow_columns(...)` |
| F10 | Hand-built test contexts (golden doubles, about 20 test files) have no store | function break (tests) | handlers record through `record_gather`, which does nothing when `getattr(ctx, "exact_outputs", None) is None`; AT-3 |
| F11 | Sequential route: recorded outputs of written tables stay in memory | memory | `take_arrow_columns` pops the table's entries; AT-6(c) |
| F12 | Values in an error | leak | the only new error path is the assembler's existing `_rows_changed` (counts only); AT-9 |
| F13 | The new module is imported eagerly from `work_order/__init__.py` and brings back the import cycle the lazy exports prevent | function break (import) | `_LAZY_EXPORTS` entry only; a leaf-import cell in `tests/sentry/layout/test_execution_import_order.py`; AT-24 |

## 4. Design

### 4.1 Established solutions

The row plan ran the external search on 2026-12-02 (rev 6, section 4.1): Arrow's pandas integration page (https://arrow.apache.org/docs/python/pandas.html: an integer column with nulls becomes `float64` under the default conversion; `types_mapper` is the supported fix), the pandas PyArrow guide (https://pandas.pydata.org/docs/user_guide/pyarrow.html: `ArrowDtype` and `dtype_backend="pyarrow"` hold every Arrow type), and Arrow compute `take` as the standard typed gather (the same operation DuckDB selection vectors and Polars `gather` perform). The search is one day old and the problem is unchanged, so S1 reuses it.

Choice, from the row plan: leave ingest alone (blanket `ArrowDtype` ingest would move masked values and determinism goldens on every route; that is ARROW-MOVE and a V2 program) and hand the assembler an exact Arrow column through the slot it already has (`arrow_columns`). For `shuffle` the exact column is `source.column(c).take(indices)`, the pattern the engine already uses for exact reordering (`execution/out_of_core/_external_sort.py` identity `take`; `_exact_int_sources.sampling_source`). A cast back to the source type at write was rejected: it cannot restore a value pandas already rounded and would hide the loss behind a correct type.

Custom code left: one small per-run store with one entry kind in S1 and a write-set invalidation rule (about 80 lines). Nothing outside the engine knows this work order's write sets; the store reads `ResolvedOperation` instead of keeping its own list.

ARROW-MOVE (1.x, after this row) later runs `shuffle` on the Arrow column with the same permutation. S1's gather already gives the same output, so ARROW-MOVE changes speed, not bytes, and nothing in S1 blocks it.

### 4.2 Design notes

- One place per fact. Which columns a node writes and names is already resolved once in `ResolvedOperation` (`execution/work_order/operations.py`); the store reads it. Which strategy gives an exact output is said by that strategy's handler (one call), not by a list elsewhere.
- Single choke point. Every handler on both pandas routes runs through `WorkOrderRun.dispatch` (`execution/work_order/commits.py:51-61`), called at `_pandas_adapter.py:280` and `_sequential.py:429`. The store opens and closes each node there, so invalidation is by construction, not per route.
- Closed variants. The store type is `ExactOutput = Gather | Given`. S1 builds and uses `Gather`. `Given` is declared in S1 so the assembler's input type is final, but nothing records one until S2 (redact). No callable, no flag argument. Proportionality: `Given` has its consumer in S2 of this plan, which lands before the row closes.
- Established pattern: the input-side twin `exact_int_sources` (keyed by `(table, column)`, released by table), and Arrow `take`.

### 4.3 The exact-output store

New leaf module `execution/work_order/exact_outputs.py`. Module-level imports: `numpy`, `pyarrow`, `dataclasses`, `typing` only, like `work_order/rows.py`. `StrategyContext` and `ResolvedOperation` are named under `TYPE_CHECKING` only.

```python
@dataclass(frozen=True)
class Gather:
    indices: np.ndarray  # int64, len == node rows; output row i = source row indices[i]

@dataclass(frozen=True)
class Given:
    array: pa.Array      # S2; declared now so the assembler input type is final

ExactOutput = Gather | Given

@dataclass(frozen=True)
class ExactColumn:
    field: pa.Field
    array: pa.Array | pa.ChunkedArray

class ExactOutputs:
    """Per run. Exact Arrow outputs recorded by handlers, keyed by (table, column)."""
    def begin_node(self, op: ResolvedOperation, n_rows: int) -> None: ...
    def end_node(self) -> None: ...
    def gather(self, table: str, column: str, indices: np.ndarray) -> None: ...
    def take_arrow_columns(self, table: str, source: pa.Table) -> dict[str, ExactColumn]: ...

def record_gather(ctx: object, column: str, indices: np.ndarray) -> None: ...
```

S2 adds `give` and `record_given`; S1 does not add them (no dead code).

Rules:

1. `begin_node(op, n_rows)` runs for every node, before its handler.
   - Drop every recorded output for `(op.table, c)`, `c` in `op.writes` (F1).
   - Drop every recorded `Gather` for `(op.table, c)`, `c` in `op.named_reads`; drop all of the table's `Gather`s when `op.reads_unknown` (F7e).
   - If `op.wildcard`: drop every output for `op.table` and mark the table all-written (F1b).
   - Open recording only when `op.kind == "scalar"` and not `op.wildcard`. Keep the open table, write set and `n_rows`.
   `end_node()` adds the write set (or "all") to the run's written set for the table and closes recording.
2. `gather(table, column, indices)` records nothing (and returns) unless all hold: recording is open; `table` equals the open table; `column` is in the open write set; `len(indices)` equals the open `n_rows`; the column and the table are not in the written set (F2). Recording nothing keeps today's frame path for that column (G6).
3. `record_gather(ctx, column, indices)` reads `store = getattr(ctx, "exact_outputs", None)` and does nothing when it is `None` (F10), when `ctx.gate_positions is not None` (F3) or when `ctx.nested_outer_column` is set (F3b). Otherwise it calls `store.gather(ctx.current_table, column, indices)`. A REMAP call has `ctx.current_table` set to the parent and an orphan-frame length, and runs inside an `fk` node, so rule 1 and rule 2 refuse it (F4).
4. `take_arrow_columns(table, source)` pops the table's outputs (F11) and resolves each `Gather` to `ExactColumn(source.schema.field(c), source.column(c).take(pa.array(indices)))`, except when the source type holds a dictionary at any depth (F7d), which resolves to nothing. It does no length check; the assembler owns it.
5. `ResolvedOperation.named_reads: frozenset[str]` is a new field, placed before `fk_edges` and required (no default, so no constructor can forget it). `resolve_operation` sets it to `access.reads` for scalar, composite and passthrough nodes, and to `own` for the `fk` node and the composite node with no entry. `declared_access` already merges the `when:` predicate columns into `access.reads` (`plan/column_access/_declarations.py:425`), and every source anchor is in both `reads` and `source_reads` (`_date_shift`, `_declarations.py:195`), so no extra union is needed; adding one would be a second copy of the same fact. It uses the full `ColumnAccess.reads`, never `masked_reads`: `_declared` subtracts the predicate columns from `masked_reads` (`operations.py:84-86`), so a node whose expression and predicate both name `c` would keep the gather (Codex rev 5 finding, AT-22b). The five constructor calls are all in `operations.py`; no test builds a `ResolvedOperation` today.
6. `StrategyContext.exact_outputs: ExactOutputs | None = None` (`execution/_adapter.py`, beside `exact_int_sources` at line 283; type under `TYPE_CHECKING`). The default `None` keeps every hand-built context valid.
7. Hooks: `WorkOrderRun.__init__(self, order, exact_outputs=None)`. `dispatch` calls `begin_node(<the node's ResolvedOperation>, len(frames[node.table]))` before `call(...)` and `end_node()` in a `finally`, when a store is set. Builder: take the resolved-operation map from `WorkOrder` (`work_order/compile.py`) under whatever name it has. Both routes create one `ExactOutputs()` per run, pass it to `WorkOrderRun(order, exact_outputs=store)` (`_pandas_adapter.py:241`, `_sequential.py:293`) and set it on the context (`StrategyContext(..., exact_outputs=store)` at `_pandas_adapter.py:219` and `_sequential.py:317`).
8. Both routes pass `arrow_columns=store.take_arrow_columns(t, sources[t])` to the assembler: `_pandas_adapter.py:322` and `_sequential.py:497` (with `src`). A run with no recorded output passes the call's empty result, which the sentry accepts because the value is the call.

Handler change, `ShuffleStrategyHandler.run` (`execution/_strategies/_shuffle.py:48-85`): name the permutation once (`perm = rng.permutation(len(non_na_values))`), use it for `permuted` as today, then build `indices = np.arange(len(source), dtype=np.int64)`, `indices[non_na_positions] = non_na_positions[perm]`, and call `record_gather(ctx, column, indices)`. Rows the frame reads as missing keep their own index (F5). The frame write stays as it is (F6), so every later reader sees what it sees today. The comment says why: the frame copy cannot hold every Arrow type, so the output is taken from the source column.

Size check: `_pandas_adapter.py` is 683 lines with a hard max of 700 (`tests/sentry/baselines/module-size.json:45-47`); S1 adds about 3 lines there. `_sequential.py` is 661 of 680; S1 adds about 3. Never raise either ceiling; if a file would pass it, move the store setup into a helper in `exact_outputs.py`.

### 4.4 Assembler change

`table_from_pandas_keeping_source_types` (`execution/pipeline/_source_types.py:145-250`):

- `arrow_columns` changes type from `Mapping[str, pa.Array | pa.ChunkedArray]` to `Mapping[str, ExactColumn]` (no caller passes it today). `ExactColumn` is imported under `TYPE_CHECKING`, so `pipeline/` gains no runtime import of `work_order/`. The field is `ExactColumn.field` as given.
- O3 (F7): the `is_text` branch (lines 230-235) runs for an exact column too. Move it so one text rule covers carried and exact columns.
- Length (G5): every entry whose length differs from `n_rows` raises `_rows_changed` with counts only, before any output exists.
- Field metadata (F7b): `attach_output_metadata(..., carried=untouched_set, hinted=exact_set, carried_meta=hints)`. `carried` keeps field metadata (untouched columns only); `hinted` columns get the pandas dtype hint in the blob, but their field is rebuilt by `_field` with no field metadata at any depth. This keyword split is the only change in `safe_output/_file_metadata.py:304-327`.
- Nested field metadata in the array (F7b, N5b): `pa.Table.from_arrays` (`_source_types.py:250`) reuses an array whose type equals the schema type with metadata ignored, so a child field of a `list` or `struct` chunk would still carry source metadata. S1 does not cast and does not rebuild: a cast to the scrubbed type corrupts `list<struct<a:int64,n:null>>` on PyArrow 25.0.1 (`validate(full=True)` fails, apache/arrow#51639). Instead, after the length check, the assembler keeps an `arrow_columns` entry only if `output_schema(pa.schema([entry.field])).field(0).type.equals(entry.array.type, check_metadata=True)`. Any other entry is removed from `given` before `dropped` and `carried` are computed, so that column comes from the frame as today (the handler's frame write stays, F6). About 4 lines, no helper.
- Hint for an exact column: from the frame, as for any held column today. Pre-decided resolution if AT-10 shows a read-back failure: take the hint for exact columns from the source at zero rows (the `unread` path of `_carried_hint_frame`, lines 104-126), since a gathered column's type equals the source type. AT-10 is the red proof either way.
- Docstring: name `ExactOutputs.take_arrow_columns` as the producer.

### 4.5 Routes

- Native and unified-slice routes do not run the `shuffle` handler (`native/_route_decline_codes.py:228`, `KERNEL_LESS_WHOLE_COLUMN`). The native planner already declares `shuffle` type-preserving (`native/_requirements.py:47`, `_TYPE_PRESERVING`); after S1 the pandas route agrees with it.
- `_unified_slice_evidence.py:232` calls the assembler without `arrow_columns`; it runs no handler. It goes on the AT-11 allowlist with that reason.
- Chunked and out-of-core: `shuffle` is refused (`strategy_not_chunk_safe`). The chunked oracle leg (`execution/chunked/_oracle_step.py`) calls the pandas adapter per chunk, so it gets a store anyway; S2 relies on that.
- The physical shadow delegates to the pandas adapter (`physical/_shadow_assembly.py`), so it needs no change.

### 4.6 Placement

| New file | Directory | Layout-map line (CODEMAP "Where Things Go") | Sits beside |
|---|---|---|---|
| `exact_outputs.py` | `src/decoy_engine/execution/work_order/` | `CODEMAP.md:296` "Work-order resolution, ordering and commits: `execution/work_order/`, private by concern (resolution, compile, commits, snapshot rows)". Per-run commit state keyed by the work order's write sets | `commits.py` (`WorkOrderRun`) |
| `test_exact_outputs.py` | `tests/unit/execution/work_order/` (exists) | "Unit tests mirror `src/`". The CODEMAP work-order row names `tests/unit/execution/when/` as its test home; S1 adds `tests/unit/execution/work_order/` to that cell | `test_order_matches_main.py` |
| `test_shuffle_exact_output.py` | `tests/unit/execution/strategies/` (exists) | "Unit tests mirror `src/`" (`execution/_strategies/_shuffle.py`) | `test_faker_computed_routes.py` |
| `test_shuffle_exact_readers.py` | `tests/unit/execution/strategies/` | same | `test_shuffle_exact_output.py` |
| `test_assembler_exact_columns.py` | `tests/unit/execution/pipeline/` (exists) | "Unit tests mirror `src/`" (`execution/pipeline/_source_types.py`) | `test_lifecycle.py` |

`execution/` is at its fan-out freeze (`tests/sentry/layout/test_package_fanout.py`); the module goes in `execution/work_order/` (5 modules). `work_order/__init__.py` stays lazy: `_LAZY_EXPORTS` and the `TYPE_CHECKING` block only (`ExactOutputs`, `ExactColumn`, `record_gather`).

### 4.7 Choke point and guard

- Rule: an exact output reaches an output table only through `ExactOutputs.take_arrow_columns` and the assembler. Invalidation happens only in `WorkOrderRun.dispatch` (`begin_node`).
- Guard AT-11, fail closed: extend `tests/sentry/defects/test_output_assembly_one_path.py` with an AST walk over `src/decoy_engine/execution/`. Every call to `table_from_pandas_keeping_source_types` (also through an aliased import) passes `arrow_columns=` whose value is a call whose function attribute is `take_arrow_columns`, or its (module, function) is in an allowlist with a reason. Today's allowlist: `_unified_slice_evidence.py` (runs no handler). `arrow_columns=None`, `={}` or a missing keyword fails. A stale allowlist entry fails, as in the existing `ALLOWED`.
- Mutations that must turn it red: (1) delete `arrow_columns=...` at the `_sequential.py` call (AT-11 red, and AT-2's sequential cells); (2) add an unlisted assembler call in a scratch module under `execution/` (AT-11 red); (3) pass `arrow_columns={}` at `_pandas_adapter.py` (AT-11 red); (4) delete the `begin_node` call in `dispatch`: AT-11 still passes, AT-2 goes red because nothing records (recording is never open).

## 5. Acceptance tests

Each test is written first and fails at the slice base unless marked "guard". "Mutation" is the change that must turn it red; the builder runs each once on a node and records the red result in the PR. IDs follow the row plan so reviews can trace them.

### 5.1 Matrix ratchet

AT-1r `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` (from S0, unedited) with `tests/sentry/baselines/type-roundtrip-drift.json` minus exactly the 27 `shuffle|*|full` rows listed in section 1. The 42 `shuffle|*|chunked` rows stay. Expected: `test_every_drift_is_listed_with_its_exact_observed_output` passes, and so do the other three matrix tests. The S0 test code and its `_expected` rule do not change; only baseline rows are deleted. Any other row S1 makes stale is reported in the PR and deleted; any new drift row is a stop. Mutation: revert the `record_gather` call; the 27 cells drift again and the test fails as "an unlisted drift".

### 5.2 S1 tests

| AT | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| AT-2 exact, every type | deterministic `shuffle` with a namespace on each source type of the S0 matrix (`CANARY_CELLS` types, reuse its builder), with and without a null, full frame and sequential (`execution_mode="sequential"`, FK-free, as `test_u1_untouched_types_keep_source_type_sequential` does at `tests/parity/test_untouched_columns_keep_source_type.py:87`) | output type equals the source type after O3 (dictionary sources: `string`); row order pinned: the published column equals, row by row (by `repr`, so NaN compares), `source.column(c).take(expected)`, where the test builds `expected` on its own: `perm = provider_for("mask.shuffle").permutation(mask_key, namespace, column, n_valid)` (the derivation `TestMaskShuffleGolden` uses, `tests/native/test_determinism_goldens.py:188`), scattered over the frame's non-missing positions (`expected = arange(n)`, `expected[pos] = pos[perm]`); each column holds at least 9 distinct non-missing values plus the null (and NaN for floats), so no permutation is its own inverse by chance; multiset equality and null/NaN positions follow from that check. Dictionary sources: today's output (pinned) | (a) drop the `record_gather` call: types drift; (b) build `indices` from Arrow validity instead of the frame's missing mask: the NaN row moves; (c) skip O3 for exact text: `large_string` leaves as `large_string`; (d) inverse permutation in `indices` (`indices[pos[perm]] = pos`): rows misalign; (e) a second `rng.permutation` draw for `indices`: rows misalign. The per-type cells keep the row check, but a type with few distinct values (`bool`) cannot show misalignment, so one fixed cell pins it: an `int64` column of 12 distinct values plus a null, with a fixed key, namespace and column name. The test first asserts, as a precondition, that its `expected` differs from the inverse-permutation order and from the order a second draw gives, then asserts the published column equals `expected`. Mutations (d) and (e) must turn this cell red. One more cell: `list<struct<a: int64, n: null>>` with no field metadata, pinned as one chunk of two list rows holding two structs and one struct (more child structs than list rows, the shape the upstream reproducer needs), keeps its exact type, passes `validate(full=True)`, and each chunk type equals the source type compared with `check_metadata=True`; restoring the scrubbed-type cast fails this cell, but only at the PyArrow 25.0.1 pin (apache/arrow#51639), so the PR records the pin it ran on. Every AT-2 output column also passes `validate(full=True)`. Builder, at the slice base: confirm whether the Parquet reader keeps child field metadata on the S0 source types, and that AT-2 has no non-plain extension-type cell, since the guard sends those to today's path too |
| AT-3 permutation unchanged (guard) | `tests/native/test_determinism_goldens.py::TestMaskShuffleGolden` with the file unedited; plus a new cell: for a `string` column, the published order equals the handler's frame order | identical | use a fresh permutation for `indices`: the order differs; call `ctx.exact_outputs` directly instead of `record_gather`: the golden raises `AttributeError` |
| AT-4 big ints | `int64 [2**53+1, 2**53+3, null]`; `uint64 [2**64-1, 1, null]`; null-free `uint64 [2**63+5, 1, 2]`; `int32` and `int8` with and without a null | exact values and types; the null-free `uint64` job succeeds (today: uncoded `OverflowError`) | revert the gather |
| AT-5 nested and temporal | `list<int64> [[2**53+1, null], [1], null]`, `struct<a: int16>` with a null, `decimal128(38,10)`, `decimal256(40,4)`, `date64`, `timestamp[ns]` with nanoseconds, `timestamp[ms, tz=UTC]` | type and values exact | revert the gather |
| AT-6 later writer drops the output (F1, F1b, F11) | unit on `ExactOutputs`: (a) scalar node writing `c`, `gather`, `end_node`, then a second node writing `c`; (b) the same with a second node that is wildcard and writes only `d`; (c) `take_arrow_columns("t", src)` twice | (a), (b) `c` absent; (c) the second call is empty | (a) remove the writes drop in `begin_node`; (b) ignore `op.wildcard`; (c) read without popping |
| AT-7 earlier writer blocks a gather (F2) | unit: (a) a node writing `c`, then a `gather` for `c` in a later node; (a2) a wildcard node on `t`, then a `gather` for any column of `t`; (b) end to end: a composite or `joint_mask` whose output column a `shuffle` also targets, if the plan compiler admits it; if it refuses, (b) asserts the coded refusal and (a) carries F2 | (a), (a2) nothing recorded; (b) no source value of `c` that the first node replaced is in the output | drop the written-set check in `gather`; drop the all-written mark |
| AT-8 gated, nested and side-frame calls record nothing (F3, F3b, F4) | unit through `record_gather`, one isolated cell each: `ctx.gate_positions` set; `nested_outer_column` set; column outside the open write set; no open node; an `fk` node open; a `composite` node open; scalar node open with a different `ctx.current_table`; length one short of `n_rows`; `ctx` with no `exact_outputs` attribute. End to end: FK child `orders.customer_id` with orphan policy REMAP to parent `customers.customer_id` whose strategy is `shuffle`, same column name, orphans present, plus the all-orphan case, full frame and sequential | unit: nothing recorded in each cell, no exception; end to end: the run succeeds, the child column equals today's REMAP output (pinned at the slice base), no `output_assembly_rows_changed` | remove each condition in turn: its isolated unit cell records. The kind check is killed only by the `fk`-node and `composite`-node cells, which use a fresh store with an empty written set; the table check only by the scalar-node cell with a different `ctx.current_table` and a fresh store. The REMAP end-to-end cells are regression guards, not mutation targets: the parent `shuffle` already ran, so the written-set check also refuses the REMAP gather (`_orphan.py:139`) |
| AT-9 length check (G5) | assembler unit: `arrow_columns` with an `ExactColumn` one row short | `ExecutionError` with code `output_assembly_rows_changed`; message holds counts only (no cell value) | drop the length check: a short column is built or `from_arrays` raises an uncoded error |
| AT-10 read-back (F8) | every AT-2 full-frame output written with the engine's Parquet sink to a temp dir, read with `pq.read_table(path).to_pandas()` | no exception; `pq.read_table(path).schema` equals the in-memory output schema, except `date64`, which Parquet stores as `date32` (precedent `tests/native/test_c8_iii_b_numeric_refs.py:302`) | record the result at the slice base; if any read fails after the change, apply the pre-decided hint resolution in 4.4 and keep this test as its red proof |
| AT-11 one exact-output path (guard after build) | AST sentry, section 4.7 | passes | the four mutations in 4.7 |
| AT-14 gated shuffle unchanged (guard) | `shuffle` with a `when:` that selects every row (so the length rule cannot hide the gate rule), on an `int64` column with a null | output equals today's (pinned at the slice base) | drop only the gate check in `record_gather`: the pinned output differs |
| AT-18 field metadata scrubbed (F7b, N5b) | (top-level cell) source field metadata canary (a raw sample string) on a shuffled column's top-level field; (nested cell) the canary on a nested child field of a shuffled `struct` column; read in memory `result.outputs[t].schema`, `result.outputs[t].column(c).type` and the type of every chunk, including nested child fields (`type.field(i).metadata`, `value_field.metadata`); `validate(full=True)` on every output column | top-level cell: exact source type without metadata, no canary; nested cell: output type equals the type pinned at the slice base (today's path), no canary at any depth in the schema, the column type or any chunk type; every column validates; the pandas blob still names the column | pass exact columns as `carried`: the top-level canary shows in the schema; remove the assembler type-equality guard: the nested cell goes red (the canary rides in a chunk type, and the type differs from the pinned one) |
| AT-19 dictionary keeps today's path (F7d) | `shuffle` on (a) ordered `dictionary<int32, string>` `["low", "high"]`, (b) `list<dictionary<int32, string>>`, (c) a dictionary column with a canary in a row that quarantine removes; full frame and sequential | (a) and (c): output type `string`, values equal today's (pinned); (b): its own expected type and values pinned at the slice base (today the whole cell is shuffled and pandas re-infers it, so the outer `list` stays; the builder records the measured type, expected `list<string>`), and the child type holds no dictionary at any depth; no output holds the canary in any dictionary | resolve a `Gather` for a dictionary column: (a) leaves as a dictionary, (b) the child type is a dictionary, (c) the canary rides in `.dictionary` |
| AT-20 FK parent shuffled (F7f) | FK parent `customers.id` `int64` with 9 fixed distinct values including 2**53+1, plus a null, with `shuffle` under a fixed `mask_key` and namespace (all pinned in the test); child `orders.customer_id` with at least one row referencing every valid parent row (2**53+1 among them); full frame and sequential. Preconditions in the test: `perm = provider_for("mask.shuffle").permutation(...)` for those fixed inputs, `assert not np.array_equal(perm, np.argsort(perm))`, and at least one child references a parent row `i` where `perm[i] != np.argsort(perm)[i]` | for each child row, the child's output key equals the published parent key at the parent row that child referenced in the source (row by row, not membership); parent column `int64` | ingest the parent key without the exact list: the child key differs; inverse permutation in `indices`: the published parent key at the referenced row differs from the child key |
| AT-22 derived reads a shuffled column (F7e) | `c` `int64 [2**53+1, 1, null]` with `shuffle`; `d` `derived` `case_when(c > 9007199254740992, 1, 0)`; full frame and sequential | `c` keeps today's path (pinned); row by row, `d` equals the expression on the published `c` | skip the `named_reads` drop in `begin_node`: `c` is exact, `d` was computed on the rounded value, the row check fails |
| AT-22b gated derived reads a shuffled column (F7e) | `c` `double` with one valid NaN, `shuffle`; `flag` all 1; `d = c` with `when: flag == 1 or c > 0`; full frame and sequential | `c` keeps today's path (pinned); row by row, `d` equals the published `c` | build `named_reads` from `masked_reads` only: the predicate subtracts `c`, the gather survives, the published `c` holds NaN where `d` read null |
| AT-23 `named_reads` resolution | unit on `resolve_operation`: scalar `derived` whose expression names `a` and whose `when:` names `b`; a `date_shift` with `group_by: g`; an FK node; a composite with no entry | `named_reads` holds `a` and `b`; holds `g`; FK and no-entry composite give their own columns | remove the predicate columns from the resolved set (`access.reads - when_columns_of(...)`): the `b` cell fails; remove the anchor (`access.reads - access.source_reads`): the `g` cell fails; set it from `masked_reads`: both fail |
| AT-24 leaf import (F13) | `tests/sentry/layout/test_execution_import_order.py`: a cell that `exact_outputs` imports nothing from `decoy_engine` at module level outside `TYPE_CHECKING`, and that `work_order/__init__.py` still has no eager submodule import | passes | add an eager `from .exact_outputs import ExactOutputs` in `__init__.py`: red |

Placement of the tests: AT-6, AT-7(a, a2), AT-8 unit cells and AT-23 in `tests/unit/execution/work_order/test_exact_outputs.py`; AT-2 to AT-5, AT-10, AT-14 and AT-19 in `tests/unit/execution/strategies/test_shuffle_exact_output.py`; AT-7(b), AT-8 REMAP, AT-20, AT-22 and AT-22b in `tests/unit/execution/strategies/test_shuffle_exact_readers.py`; AT-9 and AT-18 in `tests/unit/execution/pipeline/test_assembler_exact_columns.py`. Each file under 600 lines.

Pinned "today's output" values (AT-8 REMAP, AT-14, AT-19, AT-22, AT-22b) are measured on a node at the slice base before any source change and written into the test as literals.

### 5.3 Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | the only new error is the assembler's `_rows_changed` (counts only); no new log line | AT-9; S0 matrix `test_no_source_value_reaches_an_error` | put the column name and a cell in the message: AT-9 fails |
| 2 | cleanup | `end_node` runs in a `finally` in `dispatch`; `take_arrow_columns` pops each table's entries | AT-6(c) | read without popping: AT-6(c) fails |
| 3 | state | per-run store only; invalidation at the one per-node point (`begin_node`); no persisted state | AT-6, AT-7 | remove the writes drop: AT-6(a) fails |
| 4 | route | full frame and sequential both pass `take_arrow_columns(...)` to the one assembler; chunked and OOC still refuse `shuffle` | AT-11 (AST, fail closed); AT-2 both routes | delete `arrow_columns=` at `_sequential.py`: AT-11 fails |
| 5 | referential | FK keys ingest exact, so the child map and the published parent key agree; REMAP side frames never record | AT-20; AT-8 REMAP cells | ingest the parent key without the exact list: AT-20 fails |
| 6 | untrusted input | N/A: no new config field or parser; the store reads compiled `ResolvedOperation` records only | | |
| 7 | toctou | N/A: single-threaded per run; the written set is read and updated in the same `dispatch` call, with no check-then-use across nodes | | |
| 8 | weak tests | exact type and `repr` multiset with null and NaN positions; pinned literals measured at the slice base; S0 ratchet fails on a stale or unlisted row; golden file unedited | AT-1r, AT-2, AT-3 | build `indices` from Arrow validity: AT-2 NaN cell fails |
| 9 | refactor | N/A: additive; the frame write in the handler is unchanged | | |
| 10 | frozen | output types of `shuffle` on pandas routes (ROUTE-OUTPUT-CONTRACT): class D pre-GA correction in the contract; no public symbol, seed, plan hash or reason code moves | AT-3 (determinism golden); testflight fingerprint check | a moved fingerprint on a job with no shuffled column is a stop |

## Enumerations

### Routes

| Route | Runs the `shuffle` handler | S1 change |
|---|---|---|
| full frame (`_pandas_adapter.py`) | yes | store, `dispatch` hooks, `arrow_columns=` |
| sequential (`_sequential.py`) | yes | same |
| physical shadow | through the pandas adapter | none needed |
| chunked oracle leg | refused (`strategy_not_chunk_safe`) | none; it gets a store via the adapter |
| chunked native, unified slice, native | no handler (`KERNEL_LESS_WHOLE_COLUMN`) | none; `_unified_slice_evidence.py` allowlisted in AT-11 |
| out-of-core | refused | none |

### Assembler call sites (walked by AT-11)

`_pandas_adapter.py:322`, `_sequential.py:497` (pass `take_arrow_columns`), `_unified_slice_evidence.py:232` (allowlisted: runs no handler). Grep at `138045824` found no other call; AT-11 walks the AST, so an aliased call is also seen.

### Node kinds at `begin_node`

`scalar` (records if not wildcard), `composite`, `fk`, `passthrough` (never record; drops still apply by `writes`, `named_reads`, `reads_unknown`, `wildcard`).

### Contexts that reach `record_gather`

dispatch call (records), gated copy from `gated_context` (`gate_positions` set, no record), nested child (`nested_outer_column` set, no record), REMAP inside an `fk` node (no record), hand-built test context without the field (no record).

### Exit paths

- Success with exact columns for the gathered `shuffle` columns.
- Success with no recorded output: today's frame path for that column.
- `output_assembly_rows_changed` (counts only) on a length mismatch in the assembler. No new reason code.

### FK shapes

- Shuffled column is an FK parent key (single column, same name or different name in the child): exact output; child map reads exact frame values (AT-20).
- Shuffled column is an FK child key: the node is `fk` kind, its handler is bypassed; nothing records.
- REMAP of orphan child keys through a parent `shuffle` (same-named column, some orphans, all orphans): runs inside the `fk` node; nothing records (AT-8).
- Composite FK keys: `fk` or `composite` kind; nothing records.
- Shuffled non-key column in a table with FKs: as a non-FK table.

### Fields

- New `ResolvedOperation.named_reads` (required, before `fk_edges`).
- New `StrategyContext.exact_outputs` (default `None`).
- New `WorkOrderRun.__init__(exact_outputs=None)` keyword.
- `table_from_pandas_keeping_source_types(arrow_columns=)` type changes to `Mapping[str, ExactColumn]`.
- `attach_output_metadata(hinted=)` new keyword.
- No config, plan or artifact field changes.

### Output surfaces

- In-memory output table (`result.outputs[t]`): type, values, field metadata (AT-2, AT-18).
- Parquet sink output and its pandas metadata blob (AT-10).
- Route evidence, run card, reason codes, quarantine output: unchanged; quarantine filters the assembled table as today (AT-19 c).
- Error messages: only the existing counts-only `_rows_changed` (AT-9).

## Reuse inventory

- `ResolvedOperation` (`work_order/operations.py`): writes, wildcard, kind, reads; one new field `named_reads`.
- `WorkOrderRun.dispatch` (`work_order/commits.py`): the existing per-node choke point.
- `table_from_pandas_keeping_source_types(arrow_columns=...)`: the existing, unused slot.
- `TextWidthState` (O3) and `_rows_changed` in `pipeline/_source_types.py`.
- `_field` scrubber in `safe_output/_file_metadata.py`.
- `exact_int_sources` conventions (`getattr(ctx, ..., None)`, release by table).
- S0 matrix and its `CANARY_CELLS` builder for AT-2; `_auto_chunk_support` helpers for runs.
- Arrow `ChunkedArray.take`.

## Frozen contracts

- ROUTE-OUTPUT-CONTRACT (`docs/compatibility-contract.md` section 3.4): `shuffle` output types change on pandas routes. Recorded as a class D pre-GA correction (section 7).
- Determinism goldens: unchanged (AT-3). Seed protocol, plan hash, reason codes, routes, vault format: unchanged.
- No public Python symbol or CLI surface changes.

## Slices

S1 is one PR in the engine. Content: sections 4 and 5. Size: about 150 source and 480 test lines (section 6). Tests: AT-1r to AT-24 listed in 5.2. Test scope: T0, T1, then T3 (full suite on the merge head, diffed against the saved main baseline) because of the contract surface and the sentry baseline edit. Neighbours: S2 (`redact`, engine) builds on this store; S3 (CLI repin) follows the release that carries S1 and S2.

## Pre-mortem

- A later-reader case outside `named_reads` (a reader that reads the frame without a declared read, for example a post-mask check inside the run) sees a frame value that differs from the published one. Only differs above 2**53 or for types pandas widens; values match otherwise. VERIFY greps the readers of `frames[t]` after dispatch and lists them in the PR.
- The pandas hint for a gathered `object` frame column makes Parquet read-back produce `object` dtype, or fail. AT-10 catches it; the resolution is pre-decided (4.4).
- `_pandas_adapter.py` passes its 700-line ceiling. Move the wiring into `exact_outputs.py`; never raise the ceiling.
- The S0 matrix shows other rows stale because the assembler change moves a non-shuffle column. That would mean the O3 or metadata change leaked into the carried path; stop and fix, not delete rows silently.
- Testflight fingerprints move for jobs without a shuffled column: stop (section 7).

## 6. Files and size

| File | Change | Estimate |
|---|---|---|
| `execution/work_order/exact_outputs.py` (new) | `Gather`, `Given`, `ExactColumn`, `ExactOutputs`, `record_gather` | +85 |
| `execution/work_order/__init__.py` | lazy export entries | +5 |
| `execution/work_order/commits.py` | store argument; `begin_node` / `end_node` in `dispatch` | +12 |
| `execution/work_order/operations.py` | `named_reads` field and its five constructor values | +10 |
| `execution/_adapter.py` | `exact_outputs` field | +4 |
| `execution/_pandas_adapter.py` | create store, pass it, `arrow_columns=` | +3 |
| `execution/_sequential.py` | same | +3 |
| `execution/pipeline/_source_types.py` | `ExactColumn` input, O3 for exact text, length check, `hinted=` | +12 / -6 |
| `safe_output/_file_metadata.py` | `hinted=` keyword | +8 / -3 |
| `execution/_strategies/_shuffle.py` | `perm`, `indices`, `record_gather` | +8 / -1 |
| `tests/sentry/baselines/type-roundtrip-drift.json` | delete 27 rows | about -80 |
| tests (five files above, AT-11, AT-24) | new | about +480 |
| `tests/parity/test_untouched_columns_keep_source_type.py` (`test_u8_arrow_columns_are_written_as_given`, line 242) | pass an `ExactColumn` instead of a bare Arrow array through `arrow_columns`; keep its value and column-order assertions | +3 / -1 |
| `docs/compatibility-contract.md`, `docs/strategies.md` (shuffle section), `changelog.d/type-roundtrip-s1.md`, `CODEMAP.md` work-order row | text | +20 |

Public names added: none. `ExactOutputs`, `ExactColumn`, `Gather`, `Given`, `record_gather` are private to `execution/work_order/`. `StrategyContext` gains a defaulted internal field.

Size: about 150 source lines and 480 test lines. Stop rule: S1 above 700 inserted lines (`git diff --stat`, the baseline JSON excluded) stops and reports.

Build order: (A) `exact_outputs.py`, `named_reads`, AT-6, AT-7(a, a2), AT-8 unit, AT-23, AT-24; (B) `dispatch` hooks, store wiring, assembler and metadata change, AT-9, AT-11, AT-18; (C) the shuffle handler, AT-2 to AT-5, AT-10, AT-14, AT-19, AT-20, AT-22, AT-22b, AT-8 REMAP, AT-7(b), matrix ratchet; (D) docs and changelog.

## 7. Frozen surfaces, docs and test depth

- No public symbol or signature changes.
- Output types and some output values change: a class D correction (data-loss and function-break fix) under `docs/compatibility-contract.md` section 4.7, allowed any time. Add one "Pre-GA correction (TYPE-ROUNDTRIP S1, <merge date>)" paragraph in section 1 next to the BUCKET-TOPCODE-NATIVE one (line 380): `shuffle` writes the source column's Arrow type and exact values on every pandas route; NaN stays NaN; `large_string` follows O3; before, a column with a null became `double` and values above 2**53 were rounded, a null-free `uint64` above 2**63 failed the job with an uncoded error, nanoseconds were lost, and decimal, `date64`, timestamp unit, list and struct child types were re-inferred. Exclusions keep the earlier output: gated and nested calls, a column an earlier node wrote, dictionary-typed columns at any depth, and a column a later node names. The permutation does not change. No seed protocol, plan hash, reason code, route or vault format moves. One sentence under ROUTE-OUTPUT-CONTRACT says the same for `shuffle`.
- `docs/strategies.md` "shuffle" section: add the output rule (source type and exact values, NaN and nulls in place, the exclusions above). This is the written rule ORACLE-SPEC asks for.
- `changelog.d/type-roundtrip-s1.md`: one "Fixed" entry with the behavior lines. No `Breaking:` line (pre-GA output correction, precedent UF-DOMAIN S1).
- Testflight goldens: run the testflight fingerprint check on a node at the S1 head. A job whose fingerprint moves because it holds a shuffled column is re-recorded with the reason in the PR. Any other moved job is a stop.
- Test depth: T0 per edit (the touched file's tests). T1 impact set at minimum: `tests/parity/`, `tests/unit/execution/work_order/`, `tests/unit/execution/strategies/`, `tests/unit/execution/pipeline/`, `tests/unit/execution/test_field_metadata_in_memory.py`, `tests/native/test_determinism_goldens.py`, `tests/sentry/defects/`, `tests/sentry/layout/`, `tests/physical/` (Linux node, `VMRUN_LINUX=1`). The S0 matrix carries the slow marker and runs at T2 and in the full suite. Full suite: yes, triggers are a frozen-contract surface (output types in ROUTE-OUTPUT-CONTRACT) and a sentry baseline edit. It diffs against the saved main baseline.

## 8. Owner questions

None. For visibility: shuffled columns change output type (for the better) on every pandas route, recorded as a pre-GA class D correction.

## 9. Answered technical questions (recommended option taken)

1. Chunked `shuffle` rows in the drift baseline: they stay. The refusal is the designed, coded behavior; the ratchet deletes only the 27 full-route rows.
2. Merge alone or stacked with S2: S1 merges alone, with its own full suite. S2 (redact) has no slice plan yet and should not hold S1.
3. `named_reads` shape: a required positional field before `fk_edges`, so no constructor gets a silent default.
4. `Given` in S1: declared (the assembler input type is final) but no `give` method or `record_given` until S2.
5. Sequential leg in the S0 matrix: not added (runtime). AT-2 covers sequential for `shuffle`.
6. Pandas dtype hint for an exact column: from the frame; if AT-10 is red, from the source at zero rows.
7. File at its size ceiling: never raise a ceiling; move wiring into `exact_outputs.py` if needed.

## 10. Follow-ups (outside S1)

- S2: `redact` with a non-string literal records a `Given` through the same store (row plan G2, AT-12 to AT-17, AT-21).
- S3: CLI repin to the engine release that carries S1 and S2.
- V2-LOG (from the row plan, unchanged): gated `shuffle` stitched into the source Arrow column; dictionary-typed `shuffle` with compaction after quarantine; exact values handed to later readers of a shuffled column (N6); `shuffle` over a column an earlier node wrote (N4); blanket Arrow-backed ingest; a carried dictionary column after a row filter keeps entries of filtered rows (predates this row).
- V2-LOG: exact shuffle for nested columns with child field metadata (rebuild with scrubbed fields), once a PyArrow release fixes apache/arrow#51639 or a rebuild that avoids `cast` is in place.
- Follow-up (predates S1): `_file_metadata.output_table` (`safe_output/_file_metadata.py:352`) runs `table.cast(target)` and can hit the same arrow#51639 corruption for an untouched nested column that carries child field metadata.
- ARROW-MOVE (1.x): `shuffle` as an Arrow permutation; S1 output is already what it will give.

## 11. Differences from row plan rev 6

- File paths follow what S0 merged: the matrix is `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` and the fixture is `tests/parity/support/_typed_columns.py`.
- Rev 6 said "S1 must delete every shuffle row". The matrix lists the chunked refusals as drift rows, so S1 deletes only the 27 full-route rows (9.1).
- New from the S0 baseline: `timestamp[ns]` loses nanoseconds, `timestamp[ms, tz]` changes unit, `struct<a: int16>` widens, `int8` widens. These are in AT-4 and AT-5 and in the contract text.
- New AT-23 (`named_reads` unit) and AT-24 (leaf import), which rev 6 named in prose only.
- S1 merges alone (9.2), and `give` / `record_given` move to S2 (9.4).
- Nested columns with child field metadata keep today's path (N5b) through an assembler type-equality guard; no cast (apache/arrow#51639).
- Line anchors re-measured at `138045824`: assembler `_source_types.py:145-250`, O3 branch 230-235, `attach_output_metadata` `_file_metadata.py:304-327`.
