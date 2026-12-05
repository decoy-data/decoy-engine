# Next slices for three idle 1.0 rows (engine)

Status: plan (re-anchor of three passed plans on engine main `cb8036513`, 2026-12-05)

Rows: 24zj PROP-SURFACE (W7), DATE-SHIFT-TYPED (T3b), PER-COLUMN-ROUTING (S2).
Risk tier: R2 for each slice (W7: frozen public API; T3b and S2: which code masks a column).
Approver: Senior then Outside review of each section as a delta, before its build. No author
self-certification.
Rules consulted: universal rules, risk and exceptions, development loop, scope discipline,
proportionality, API and compatibility, architecture (layout and size), testing (test depth).

Each section changes only what today's main makes wrong in the passed plan. The passed plan stays
the source for everything this file does not name. The CLI half is in the CLI repo, same branch
name, same file name.

Rules for all three slices:

- No baseline, allowlist, ratchet or module ceiling grows. A slice that needs one stops and reports.
- Acceptance tests are written first and are red on the slice base, except the cells marked guard.
- No test runs on the devbox. Follow `TEST-RUNBOOK.md`. Builders run T0 only.
- Commit titles in Conventional Commits, final line `cam`.

Established solutions: no new design problem. Each slice follows its passed plan, which holds the
search and the reuse inventory (PROP-SURFACE-WIDE section 2; DATE-SHIFT-TYPED 17.10;
PER-COLUMN-ROUTING section 2). S2 reuses the S1 functions on main and adds no second partition or
assembler.

## 1. 24zj W7: last root cut (build-ready now)

Passed plan: `docs/plans/PROP-SURFACE-WIDE-PLAN.md`, sections 4 (D1, D5), 7 and 8.
Merged before it: W0 to W6 (#894, #901, #914, #968, #973). The root `__all__` has 189 names.
`tests/sentry/baselines/root-surface.json` has two `pending:W7` rows and no other pending row.

Guarantee: after W7 the engine root exports only names with a recorded reason, and no row is
pending. Non-goal: any other root name, and the 1.x manifest (TNR-API-MANIFEST).

### 1.1 What changed since the plan passed

| Plan text | Main today | Decision |
|---|---|---|
| W7 deletes `register_secret_provider`, root and object | `docs/security/secret-providers.md:126-129` tells users to call it from `decoy_engine.secret_providers` to register the Vault provider. The F13 branches (#663, #678) call it the same way. It is the only public way to add a provider to the default registry (`secret_providers/_registry.py:56`) | It is a move, not a delete. The root binding goes. The object and its `secret_providers.__all__` row stay. This is plan rule F14: a reader turns a delete into a move |
| `ConnectorAuthError` at `errors.py:131`, `__all__` row at `errors.py:577` | class at `errors.py:132`, `__all__` row at `errors.py:512` | Delete root and object, as planned |
| exemption row at `tests/sentry/test_reason_registry.py:560` | row at `:561` | Delete the row |
| `ROOT_SURFACE` mapping in a test module | the table is `tests/sentry/baselines/root-surface.json`; rules in `tests/sentry/release/_root_surface.py` | Remove both `pending:W7` rows from the JSON |
| "`pending:` assert on" | `_root_surface.py:34` still accepts `"pending": r"W[2-7]"` | Remove the `pending` kind from the accepted kinds, so a new `pending:` row fails |

### 1.2 Behavior

1. `from decoy_engine import register_secret_provider` raises `ImportError`.
   `from decoy_engine.secret_providers import register_secret_provider` works as before.
2. `from decoy_engine import ConnectorAuthError` raises `ImportError`, and
   `decoy_engine.errors` has no `ConnectorAuthError`.
3. The root surface table has no `pending:` row, and a new one is refused.
4. `HEAD_FLOOR` follows D1: measured value minus five, never below what the removed names allow.

Consumers checked on main: the CLI (`origin/main` `09156ece`) imports neither name. The platform
names `ConnectorAuthError` only in `docs/guides/engine-capabilities.md:30`; the repin note in plan
section 8 covers it.

### 1.3 Acceptance tests (red first)

- `tests/unit/test_public_api.py`: add both names to `REMOVED_PUBLIC_NAMES` (the parametrized
  `ImportError` test at `:431` covers them). Add `("register_secret_provider",
  "decoy_engine.secret_providers")` to the `test_moved_names_import_from_home` table (`:513`).
- `test_deleted_objects_are_absent_from_home` (new, same file): `hasattr(decoy_engine.errors,
  "ConnectorAuthError")` is false. It does not list `register_secret_provider`.
- Guard, green on the base: a test that registers a stub provider through the home import and
  resolves one reference with its scheme. If the secret provider registry tests already do this,
  name that test in the PR body and add none. It stops a builder who follows the old plan text and
  deletes the object.
- `tests/sentry/release/test_root_surface.py`: `test_a_pending_reason_is_refused` (new): a table
  with one `pending:W7` row fails the reason check. Change the two cells at `:63` and `:79-80`,
  which build pending rows on purpose, so they assert a refusal. Delete
  `test_pending_names_are_not_reached` and `test_pending_alias_of_a_reached_object_is_caught` with
  the `pending` kind, and say so in the PR body.
- Remove `ConnectorAuthError` from `tests/unit/test_public_api.py:16,132`.

Failure modes the tests must catch (mutations on the final head):

- re-add `ConnectorAuthError` to the root `__all__` only (the root surface reason test fails);
- delete `register_secret_provider` from `secret_providers/__init__.py` (the home import cell and
  the registry guard fail);
- keep `"pending"` in the accepted kinds (`test_a_pending_reason_is_refused` fails);
- lower `HEAD_FLOOR` by more than the names removed (the floor gate on `sentry-limits.json` fails).

### 1.4 Files and size

| File | Change |
|---|---|
| `src/decoy_engine/__init__.py` | drop the two imports (`:37` docstring, `:89`, `:258`) and the two `__all__` rows (`:286`, `:439`) |
| `src/decoy_engine/errors.py` | delete the class (`:132`) and its `__all__` row (`:512`) |
| `tests/sentry/baselines/root-surface.json` | remove two rows |
| `tests/sentry/release/_root_surface.py`, `test_root_surface.py` | remove the `pending` kind; cells above |
| `tests/sentry/release/test_public_signatures.py`, `tests/sentry/baselines/sentry-limits.json` | `HEAD_FLOOR` per D1, both in this diff |
| `tests/unit/test_public_api.py`, `tests/sentry/test_reason_registry.py` | as above |
| `docs/frozen-surfaces.md:104` | drop `ConnectorAuthError`; state that `register_secret_provider` is at `decoy_engine.secret_providers` |
| `changelog.d/prop-surface-w7.md` | two `Breaking:` lines (one per root name), the measured populations and the final floor |

Do not edit `docs/security/secret-providers.md`: its import path is already the home.

No new file except the changelog fragment, and no new public name. About 40 source lines removed,
about 110 test and doc lines changed. One full engine suite on the merge head (frozen contract
trigger), diffed against the saved main baseline.
Overlap with open work: none. The F13 branches are 1.7 and import from the home.
After W7 merges and the CLI half lands with the repin, row 24zj closes.

## 2. DATE-SHIFT-TYPED T3b: typed dates native on the chunked route (wait for BUCKET A5a)

Passed plan: `~/.local/state/devloop/decoy/plans/DATE-SHIFT-TYPED--S1.md`, sections 17.4 (rows 12 to
18), 17.7 and 17.17. It got its GO in its one plan round (revision 8c). T1 (#949), T2 (#954) and
T3a (#970) are merged. This section is the delta for main after #941 (per-column chunked routing)
and #970.

Guarantee: `date_shift` on a `date32` column runs on the native kernel on the chunked route, with
the same values and chunk types as the oracle. Non-goals: `date64`, a `when:` predicate and a
declared parse format stay on the oracle (plan 17.12).

Start condition: BUCKET A5a is merged. A5a edits `native/_real_type_admission.py`,
`native/_requirements.py` and `native/_chunk_masking.py`; T3b rows 15 and 16 edit two of them.
Base T3b on main after A5a and read rows 15 and 16 against it again.

### 2.1 What changed since the plan passed

| Plan text | Main today | Decision |
|---|---|---|
| `_chunked_entry.py` is 625 of 641 lines; row 13 adds 4 | It is 641 of 641 | Row 13 may add 2 lines there and must pay for them. See 2.2 |
| `resolve_params_by_column` gains `date_shapes=` in T3a | Done (`_operator_params.py:387`). The chunked call at `_chunked_entry.py:213` does not pass it | Row 13 passes it |
| `real_type_decline` at `:327` | at `_real_type_admission.py:291`; date_shift falls in the `STRING_SOURCE_STRATEGIES` branch | Row 15 goes in front of that branch |
| A typed column on chunked sends the whole table to the oracle | The table is admitted as mixed. Only the typed column goes to the oracle, with the record `(DATE_SHIFT_TYPED_TYPE_NOT_NATIVE, column, table_wide=False)` | T3b-6 and the T3a guard change. See 2.3 |
| `sibling_resident_sources` in `_chunked_group_key_gate.py` | unchanged (`:46`, file is 94 lines) | Row 14 as planned |
| `table_native_date_shapes` (row 12) | not on main; `typed_date_columns` is at `_chunked_bucket_perturb.py:109` | Row 12 as planned |
| `keep_null_typed_columns` (row 18) called from `_masked` in `_chunked_entry.py` | `_mask_chunk_native` (`_chunk_masking.py:65`) already receives `raw_chunk` and `params_by_column` | Call it at the end of `_mask_chunk_native`, not in `_chunked_entry.py`. See 2.2 |

### 2.2 The `_chunked_entry.py` budget

The file is at its ceiling and the ceiling does not rise.

- Row 18's call moves into `_mask_chunk_native`: after the masked table is built, it calls
  `keep_null_typed_columns(raw_chunk.schema, masked, typed)`. `typed` is the set of columns whose
  resolved params are `DateShiftParams` with a `DATE` domain shape. The helper stays in
  `_chunked_schema_rule.py` as planned. This adds nothing to `_chunked_entry.py`.
- Row 13 is one keyword line, `date_shapes=table_native_date_shapes(plan, table)`, in the call at
  `:213`, plus one import line.
- Payment: the two per-chunk schema refusals inside `_guard` (`:229-241`, for bucket_perturb and
  text_mask columns) become one function in `_chunked_schema_rule.py` that takes the raw schema and
  the two column lists. They are chunk schema rules, so that module is where they belong. No logic
  change; the existing chunk-schema tests pin both refusals. This frees at least 4 lines.
- If the move needs a test edit, or frees fewer than 2 lines, the builder stops and reports. Under
  the plan's stop rule T3b then moves to 1.x and T3a stays (owner answer DST-T3B-1X).

`_chunk_masking.py` is 485 lines and `_chunked_schema_rule.py` 339. Both stay under 600.

### 2.3 Acceptance test changes

T3b-1 to T3b-5 and T3b-7 stay as in 17.7 and 17.17. These cells change:

- **T3a guard flips.** `tests/parity/test_date_shift_typed_unified.py`
  `test_t3a_8_the_chunked_route_still_declines_a_typed_column` asserts today that column `d` routes
  to the oracle. T3b renames it `test_the_chunked_route_runs_a_typed_column_natively`. It asserts
  that the route of `d` is `native_kernel`, that `decline_records` is empty and that the output
  field is `date32`. It also compares the values with a forced-oracle run, which the plan asked
  for in section 17 and the merged cell does not do. Red first.
- **T3b-6 `date64` control, restated for the mixed route.** A table with `d: date32` and
  `f: date64`, both `date_shift`, no `date_format`. Behaviour: the table is admitted, `d` is
  `native_kernel`, `f` is `oracle`, and the decline records are exactly
  `[(DATE_SHIFT_TYPED_TYPE_NOT_NATIVE, "f", False)]`. Every chunk equals the forced-oracle leg.
  Failure modes: a `date64` column reaches the typed kernel; or `f` drags `d` to the oracle.
- **T3b-8 typed column beside a Python column (new).** `d: date32` with `date_shift` and one
  column whose strategy has no native operator (`formula`). Behaviour: `d` runs natively inside a
  mixed table, and 120,000 rows split at 50,001 equal the forced-oracle leg. Failure mode: the
  typed column leaves `col_seed_by_name` with the Python columns (`_chunked_entry.py:211-212`), so
  it is masked twice or not at all. Red first (today `d` is a Python column).
- **T3b-3 `pa.nulls` case.** Same behaviour. The mutation "remove `keep_null_typed_columns`" now
  edits `_chunk_masking.py`.

Mutations added: `_mask_chunk_native` passes every column name to `keep_null_typed_columns` (T3b-1
red); the moved `_guard` function skips the text_mask check (an existing text_mask chunk-schema
test goes red; the builder names it in the PR body).

### 2.4 Files and size

Source: rows 12 to 18 as in 17.4, with rows 13 and 18 placed as in 2.2. About 65 lines added and
12 removed, in seven existing files. No new source file and no new public name. Tests about 290
(`tests/native/test_chunked_date_shift_typed.py` new, as planned). Docs and changelog about 9.
Total about 365, under the plan's 650 stop line. One full suite on the merge head (output
contract).
Overlap: BUCKET A5a (wait for it). None with E7, E8 or text-redact S1c: T3b does not edit
`native/_dispatch.py`, `_pipeline_context.py`, the planner or `_operator_registry.py`.

## 3. PER-COLUMN-ROUTING S2: mixed tables on the unified slice

Passed plan: branch `plan/per-column-routing`, `docs/plans/2026-11-22-per-column-routing.md`
(`f4305d49a`), slice S2, the section "Whole-table steps of the adapter", and tests P5, P16, P18,
P19, P20 and P-bench. S0 (#829) and S1 (#941) are merged. The coordinator design (a
`deferred_columns` keyword, refusals on the branches that cannot defer) still fits
`_shadow_coordinator.py:192-239`: the six branches are in the order the plan numbers them.

Guarantee (unchanged): a full-frame table whose columns are part native and part Python runs the
native columns on the kernels and the rest on the oracle, with output equal to today's. Non-goals
(unchanged), plus one added in 3.2.

### 3.1 What changed since the plan passed

| Plan text | Main today | Decision |
|---|---|---|
| `_unified_slice_admission.py` about 555 lines, S2 adds 25 | 599 lines. The goal is 600 and the file has no ceiling row | S2 adds no line to it. See 3.2 |
| `_unified_slice.py` about 490, S2 adds 30 | 564 lines | The new work goes in a new module. `_unified_slice.py` gains at most 15 lines |
| admission declines on the first unbound node at `:470` | `if binding is None: return _node_decline(node, table)` at `:487-489` | Not edited |
| P16 needs the ROUTE-LABEL-TRUTH carve-out from `unified_slice_unexpected_error` | That code is gone. Since #923 only the named Arrow and memory errors reroute (`_REROUTABLE`, `_unified_slice.py:99`). Every other error reaches the caller unchanged | P16 is a guard cell, green on the base. No source change for it |
| S1 builds `partition_columns`, `group_drivers_into_python`, `plan_for_nodes`, `assemble_mixed` | All four are on main (`pipeline/_column_partition.py:91,115,150`, `pipeline/_mixed_columns.py:36`) | S2 calls them |
| `_shadow_batch_runner.py` 350, `_shadow_coordinator.py` 289, `_shadow_full_frame.py` 394, `_unified_slice_evidence.py` 226 | 351, 334, 390, 246 | The planned edits fit. All stay under 600 |
| validators judge the coordinator result | `ShadowCoordinator.run` calls `_validated`, but the slice sets `validation_owner="unified_slice"` and judges its own rendered output | The mixed output is judged once, after `assemble_mixed`. Test P22 |
| new modules may go in `execution/` | `execution/` is frozen at 104 modules (CODEMAP "Where Things Go", row "Pipeline spine and routes") | The new module goes in `execution/pipeline/`. See 3.5 |

### 3.2 Where the split goes

New module `execution/pipeline/_slice_mixed.py` (about 120 lines). It does not import
`execution.physical`. It holds two functions:

- `split_for_slice(physical_table, order) -> ColumnPartition | RouteDeclineRecord`. It calls
  `partition_columns(table, native_ok, order)` with `native_ok(node) = node.execution is not None`.
  `group_drivers_into_python` then decides the halves, as on the chunked lane. A table with no
  Python node gives a partition that is not mixed, and the caller takes today's path.
- `run_python_half(...)`: runs the pandas adapter over `plan_for_nodes(plan, table,
  partition.python)` on the source frame, then `assemble_mixed` on the coordinator's partial table.

`_execute_admitted` (`_unified_slice.py:166`) calls `split_for_slice` right after
`compile_physical_plan`. For a mixed partition it calls `resident_contract_admission` with the
physical table trimmed to the native nodes and the source projected to the columns those nodes
cover. The gate's own coverage check then holds for the native half, and the gate is not edited.

Added non-goal: a decline from the gate on the native half declines the whole table, as today.
Moving that node to the Python half and trying again is not in S2. It is logged for 1.x.

### 3.3 Choke point

Rule: on the slice, the pandas adapter is called from one place.
Enforced by construction: `run_python_half` is the only function on the slice path that holds the
adapter. `_unified_slice.py` passes it through and does not call it.
Guard: `tests/sentry/test_oracle_step_choke_point.py` gains a second scanned set
(`_unified_slice.py`, `_unified_slice_evidence.py`, `pipeline/_slice_mixed.py`) whose one allowed
`adapter.run` site is in `pipeline/_slice_mixed.py`. The chunked set and its one site do not change.
Mutation: add an `adapter.run` call in `_unified_slice.py` (the guard goes red).

### 3.4 Acceptance tests

P5, P18, P19, P20 and both P-bench records stay as written in the passed plan. Changed and new
cells:

- **P16 typed Python error (guard).** A Python-half handler stub raises
  `ExecutionError(code=X)` on a mixed slice table. The run fails with code `X` and its exit code.
  Nothing is published. Green on the base by design; it pins #923 for the mixed path.
- **P22 one judgement (new).** A mixed table with a configured validator that only the Python
  column can fail. Behaviour: the validator sees the assembled table, runs once, and fails the
  run. Failure mode: the validator runs on the partial native table, where the Python column is
  absent, and passes. Mutation: judge before `assemble_mixed` (P22 red).
- **P23 the gate sees only the native half (new).** A mixed table whose Python column has a
  resident type no native strategy admits (`large_string` under `shuffle`). Behaviour: the slice
  admits the table as mixed. Failure mode: the trimmed gate still checks the Python column and
  declines with `SLICE_RESIDENT_TYPE_NOT_ADMITTED` or a coverage mismatch. Red first: today the
  first unbound node declines the table.
- **P24 a native-half decline keeps today's route (guard for the added non-goal).** A mixed table
  whose bound native node fails the gate (a null-bearing integer under `hash`). The whole table
  declines with the gate's code and runs on the oracle. Output equals today's.
- **P25 both lanes group the same way (new).** One config on the chunked lane and on the slice: the
  Python target sets are equal. A spy shows both called `group_drivers_into_python`.
- **P17 label, engine half.** `RouteSummary.executed_backends` for the P5 table holds a native
  backend and `pandas_oracle`. The CLI half is S3.

Mutations on the final head: the ones the passed plan names for S2 (P5, P19, P20), P22, the choke
point in 3.3, and "`native_ok` returns true for every node" (P5 red: the unbound node reaches the
coordinator).

### 3.5 Placement and design notes

| New file | Directory | CODEMAP line | Beside | First caller |
|---|---|---|---|---|
| `_slice_mixed.py` | `src/decoy_engine/execution/pipeline/` (20 modules, limit 25) | "Pipeline spine and routes": new route clusters go in `execution/pipeline/` | `_column_partition.py`, `_mixed_columns.py` | `_unified_slice.py`, same slice (S2b) |
| `test_unified_slice_mixed.py` | `tests/physical/` | "Physical seam" tests | `test_unified_slice_admission.py` | n/a |
| `deferred_columns` keyword (S2a) | the four `physical/` files | n/a | n/a | S2b. S2a merges before its caller; proportionality allows this when the plan names the later slice, and S2b lands before the row closes |

Design notes: one reason to change per module. The split and the Python half change when mixed
routing changes; the admission gate changes when a strategy's native domain changes. Keeping them
apart is why the gate is called on a trimmed table and not edited. One place per fact: the
partition rule is `partition_columns`, the assembly rule is `assemble_mixed`, and both lanes read
them. The builder checks `tests/sentry/layout/test_execution_import_order.py` for the new module's
imports before writing it; if `pipeline/` may not import the adapter, stop and report.

### 3.6 Files, size and slices

| File | Change | Lines |
|---|---|---|
| `execution/pipeline/_slice_mixed.py` | new, 3.2 | about +120 |
| `execution/_unified_slice.py` | call the split; trimmed gate call; pass the partial result to `run_python_half` | at most +15 |
| `execution/_unified_slice_evidence.py` | Python nodes get evidence with `executed_backend = pandas_oracle`; `mixed` flag | about +30 |
| `physical/_shadow_batch_runner.py`, `_shadow_coordinator.py`, `_shadow_full_frame.py`, `_shadow_result.py` | `deferred_columns`, as in the passed plan | about +40 |
| `_unified_slice_admission.py` | none | 0 |
| `docs/execution-backends.md`, `docs/compatibility-contract.md` | "Mixed tables"; the contract text now says a table is native or oracle, so add the mixed route, the `mixed` key and the per-column `executed_backend` | about +50 |
| `docs/records/2026-12-xx-per-column-routing-bench.md` | the P-bench record | new |
| `changelog.d/per-column-routing-s2.md` | `Breaking:` line B3 (`unified_slice_activation`), `### Changed` | +8 |

About 205 source lines and 700 test lines. That is more than one builder slice, and the two parts
carry different risk, so split:

- **S2a** (first): the `deferred_columns` keyword through the four `physical/` files, with P18, P19
  and P20 called on `ShadowCoordinator.run` directly. No caller passes the keyword yet, so no route
  changes. About 45 source, 300 test.
- **S2b** (after S2a): the new module, the `_unified_slice.py` call, evidence, docs and bench, with
  P5, P16, P17 and P22 to P25. About 160 source, 400 test.

Gates: R2 with the owner's PCR-1 answer. A full suite on each merge head; mutations on the S2b
final head.
Overlap: none with E7, E8, text-redact S1c or BUCKET A5a. S2 does not edit `native/_dispatch.py`,
`_pipeline_context.py`, the planner, `_operator_registry.py` or the chunked files. If RUN-STREAM E7
or E8 edits `_unified_slice.py`, S2b rebases on it. S2a is not affected.

## 4. Enumerations (what the deltas add to the passed plans)

### Exit paths

- W7: two new `ImportError` paths at import time (`decoy_engine/__init__.py:89` and `:258` go).
  No runtime exit changes.
- T3b: no new exit. The year-10000 cell still raises the door error (T3b-6 in 17.7). A row error
  on a mixed chunk still raises `RowErrorsFailedError` before the chunk is yielded.
- S2: a Python-half `ExecutionError` leaves with its own code (P16). A coordinator
  `SCHEMA_DIFF` on a deferred column becomes `UnifiedSliceInvariantError` and nothing is published
  (P19, P20). A gate decline on the native half returns the table to the oracle (P24).

### Routes

- W7: N/A: no route code is touched, only root exports.
- T3b: the chunked native route and the mixed chunked route (`_chunked_entry.py:211-218`). The
  unified slice (T3a), sequential (T2) and out-of-core routes do not change.
- S2: the unified slice for a single full-frame table (`_unified_slice.py:166`). The coordinator's
  synthesis, mixed synthesis and out-of-core branches refuse `deferred_columns`
  (`_shadow_coordinator.py:192-239`). Chunked (S1) does not change.

### FK shapes

- W7 and T3b: N/A: neither touches key columns or relationships. A table in an FK relationship
  still goes to the chunked oracle (`fk_relationship_not_native_route`).
- S2: N/A: the unified slice admits only a table with no relationship
  (`SLICE_TABLE_NOT_FULL_FRAME` and the cheap admission gate), so no FK shape reaches the split.

### Fields

- W7: no config or result field. Two names leave the root `__all__`.
- T3b: no new field. `node_routes[].route` for a typed column reads `native_kernel`, and its
  decline record is gone.
- S2: `ShadowRunResult.deferred_columns` (new, empty by default, `_shadow_result.py:23`), the
  `mixed` flag and per-node `executed_backend` in the slice evidence, and
  `unified_slice_activation` (changelog line B3).

### Output surfaces

- W7: the public import surface and `docs/frozen-surfaces.md:104`.
- T3b: masked chunks (same values and types as the oracle), `route_evidence_sink` records.
- S2: the masked table (same as today's oracle output), `quality_metrics` slice evidence,
  `RouteSummary.executed_backends`, and through it the CLI run card (S3).

## 5. Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | no new message carries a cell: S2 `SCHEMA_DIFF` names table and column only; T3b adds no message | P19; T3b-6 year-10000 cell | put a cell in the `SCHEMA_DIFF` detail: P19 fails |
| 2 | cleanup | N/A: no new resource, temp file or registry entry; the W7 guard restores the default registry in its own teardown | | |
| 3 | state | N/A: no persisted or cross-run state; the partition is computed once per run and passed down | | |
| 4 | route | one partition rule and one assembler for both lanes; one adapter call site per lane (3.3) | P25; `test_oracle_step_choke_point.py` | add an `adapter.run` call in `_unified_slice.py`: the sentry fails |
| 5 | referential | N/A: no FK table reaches T3b's native path or the slice split (FK shapes above) | | |
| 6 | untrusted input | N/A: no new config key or parser; T3b reads the first chunk's Arrow type, which `validate_chunk_schema` already pins for later chunks | | |
| 7 | toctou | N/A: single-threaded per table; the split is decided once before any node runs and is not checked again | | |
| 8 | weak tests | every parity cell compares with a forced-oracle leg, values and types; the flipped T3a guard gains the value comparison | T3b-1, T3b-8, P5 | key on the day number: T3b-4 fails; `native_ok` true for all: P5 fails |
| 9 | refactor | the `_guard` move in T3b has no logic change and is pinned by the existing chunk-schema tests; no test is edited for it | existing text_mask and bucket_perturb chunk-schema tests | the moved function skips the text_mask check: that test fails |
| 10 | frozen | W7 removes two root names with `Breaking:` lines; S2 adds changelog line B3; T3b changes no public symbol | `test_public_signatures.py`; `test_root_surface.py` | delete one `Breaking:` line: the signature sentry fails |

## 6. Reuse inventory

| Need | Reused from main | New code |
|---|---|---|
| Split a table into native and Python nodes | `partition_columns`, `group_drivers_into_python` (`pipeline/_column_partition.py`) | none |
| Trim a plan to some nodes | `plan_for_nodes` (same module) | none |
| Put the two halves together | `assemble_mixed` (`pipeline/_mixed_columns.py`) | none |
| Admit the native half | `resident_contract_admission`, called on a trimmed table | none |
| Which typed columns are native dates | `plan_native_date_shapes` (`declared_casting/_boundary.py`) | `table_native_date_shapes`, a per-table filter (plan row 12) |
| The typed-date resident rule | `date_shift_resident_decline` (`_operator_config_rejections.py`) | none |
| Root surface reasons and floors | `tests/sentry/release/_root_surface.py`, `sentry-limits.json` | none |

## 7. Frozen contracts and compatibility

- W7: the engine root is a frozen surface. Pre-GA, a removal is allowed with a `Breaking:` line
  (compatibility contract section 1). Two lines, one per name. `register_secret_provider` keeps its
  documented path.
- T3b: the output contract. Values and chunk types equal the oracle's, so no golden baseline
  moves. One line in `docs/compatibility-contract.md` (plan 17.7).
- S2: `unified_slice_activation` gains the mixed case (`Breaking:` line B3 from the passed plan).
  Output bytes equal today's. `docs/compatibility-contract.md` gains the mixed route text.
- No vault, seed, plan hash or reason code changes in any of the three. T3b and S2 use codes that
  are already registered.

## 8. Pre-mortem

- W7 breaks the next CLI repin. Cause: the CLI still imports a moved name from the root. Guard:
  the CLI half of this plan lands in the repin diff, and the full CLI suite runs on the paired
  heads.
- A builder follows the old plan text and deletes `register_secret_provider`. Guard: the home
  import cell and the registry guard in 1.3.
- T3b cannot find 2 free lines in `_chunked_entry.py`. Outcome: stop, report, T3b moves to 1.x.
  No ceiling rises.
- BUCKET A5a changes `real_type_decline` in a way row 15 did not expect. Guard: T3b starts after
  A5a and T3b-7 is written against the merged code.
- S2's trimmed gate hides a rule that needed the whole table (for example the null-bearing integer
  check reading a Python column). Guard: P24, and the reviewer reads each whole-table check in
  `resident_contract_admission` against the trimmed call.
- S2 evidence says native for a column the oracle ran. Guard: P5 asserts each column's
  `executed_backend`.
- S2a merges and S2b stalls, leaving a keyword no one passes. Guard: the row does not close
  without S2b; if S2b is dropped, S2a is reverted.

## 9. Order

1. 24zj W7: start now.
2. PER-COLUMN-ROUTING S2a: start after the delta review of section 3.
3. DATE-SHIFT-TYPED T3b: start when BUCKET A5a merges.
4. PER-COLUMN-ROUTING S2b: after S2a merges.

Not built in 1.0 (V2-LOG): the retry that moves a declined native node to the Python half on the
slice (3.2).
