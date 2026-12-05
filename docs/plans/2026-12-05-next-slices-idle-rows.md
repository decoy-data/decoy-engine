# Next slices for three idle 1.0 rows (engine)

Status: plan (re-anchor of three passed plans on engine main `cb8036513`, 2026-12-05; section 3
is revision 4, a redesign)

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
PER-COLUMN-ROUTING section 2). S2 reuses the sequential route's native handler dispatch
(`SeqNativeRun`) and adds no second loop, partition or assembler.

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

## 3. PER-COLUMN-ROUTING S2 rev 4: native columns run inside the oracle loop

Passed plan: branch `plan/per-column-routing`, `docs/plans/2026-11-22-per-column-routing.md`
(`f4305d49a`), slice S2. S0 (#829) and S1 (#941) are merged.

Revisions 1 to 3 of this section split a full-frame table into a native half and a Python half,
ran them apart and merged the results. Three review rounds each found new ways the merged result
differs from the oracle's (row errors, field nullability, metrics, pandas dtype hints, row-error
order). Revision 4 removes the cause: nothing is split and nothing is merged. Sections 3.2 to 3.6
of the earlier revisions, `SliceSplit`, `merge_slice_result`, the `native_fields` keyword and the
coordinator's `deferred_columns` keyword are all withdrawn.

Guarantee (unchanged): a full-frame table whose columns are part native and part Python runs the
native columns on the kernels and the rest on the Python handlers, and `run_pipeline` returns what
it returns today. Non-goals: tables the slice declines for a table-wide reason (several tables,
relationships, a lazy source); those keep today's route and are 1.x (UNIFIED-MULTI-TABLE).

### 3.1 The design

The engine already runs native kernels inside an oracle loop. On the sequential route,
`SeqNativeRun` (`_sequential_native.py:165`) decides once per column whether the column's kernel
may run (`prepare_table`, `:216`), and each strategy handler asks it for the native result
(`_strategies/_hash.py:80` and the same lines in the fpe, categorical, bucket_perturb, faker,
text_redact, text_mask, group_key and date_shift handlers). The handler keeps the rest: it assigns
the returned list to the frame exactly as it assigns its own result, and it owns the warnings and
the row errors. A column with no native decision gets `None` back and runs in Python. The kernel
is Arrow in, Arrow out; the input is rebuilt from the frame column at the pinned source type.

The full-frame oracle does not use this yet only because `PandasExecutionAdapter.run` builds its
`StrategyContext` without `seq_native` (`_pandas_adapter.py:229`). Rev 4 passes it in.

So for a mixed table:

- The oracle's own node loop runs every node in work order. It owns the frame, the dtype of each
  assigned column, the row-error drain after each node, the warnings, the metrics, the projection
  policy and the final table.
- For a column with a native decision, the handler calls the kernel through `SeqNativeRun` in
  place of its Python computation. Nothing else on the path changes.
- There is one decision record: the `ColumnDecision` table inside `SeqNativeRun`. Every handler
  reads it and no step works it out again. It takes the place of rev 2's `SliceSplit`. Driver
  grouping is not needed: a created column reads its drivers from the frame, in work order, as it
  does today.

When native handlers are offered (the one new rule):

`native_handlers_for(declined, ...) -> SeqNativeRun | None`, a function in
`_pipeline_full_frame.py`. It returns a prepared run when all of these hold, else `None`:

1. the unified slice was on offer and returned a decline record (`_pipeline_full_frame.py:131-144`),
   so the lane flag is on and the job has one resident mask table with no relationship;
2. the record names a column (`table_wide` is false);
3. `prepare_table` gives at least one native decision.

With `None`, the run is today's run, line for line. `unified_slice_enabled=False` therefore still
gives the pure Python oracle, and it is the reference for every parity test.

### 3.2 Choke point

Rule: a full-frame run gets native handlers only through `native_handlers_for`.
Enforced by construction: `PandasExecutionAdapter.run` takes `seq_native` as a keyword that
defaults to `None`, and the only full-frame caller that passes a value is the one call in
`_pipeline_full_frame.py`.
Guard: a sentry cell (in `tests/sentry/test_oracle_step_choke_point.py`, same AST walk) that
finds every call passing `seq_native=` under `execution/` and allows two files:
`_sequential.py` and `_pipeline_full_frame.py`.
Mutation: pass `seq_native=` from `_pipeline_multi_table.py` with a run built there (the cell
fails).

### 3.3 Acceptance tests

All through `run_pipeline`. The reference is the same input with `unified_slice_enabled=False`.

- **P5 mixed on full frame.** 2,000 rows, one `shuffle` column and nine `hash` columns. The nine
  report a native `executed_backend` in the `sequential_hash` entries and the `shuffle` column
  runs in Python. A spy shows the hash kernel was called nine times and the Python hash function
  not at all. Red first: today all ten run in Python. The same holds at 120,000 rows.
- **P5b an all-native table still takes the slice (guard).** A table the slice admits today. A spy
  shows `native_handlers_for` is not reached and the result equals the base.
- **P5c a table-wide decline gets no native handlers (guard).** A two-table job. `seq_native` is
  `None` at the adapter and the result equals the base.
- **P5d a cheap-admission column decline still succeeds.** A table the slice declines at the cheap
  gate with a column-level record (a column whose pandas round trip is not value-identical). The
  run succeeds and equals the reference. Failure mode: the kernel input rebuild aborts a job that
  runs today (`SEQUENTIAL_INPUT_TYPE_DRIFT`). If this cell cannot be made green without a new
  admission rule, add rule 4 to 3.1 ("the decline came from the resident gate") and say so in the
  PR body.
- **P16 typed Python error (guard).** A Python handler stub raises `ExecutionError(code=X)` on a
  mixed table. The run fails with code `X`. Nothing is published.
- **P30 whole-result parity.** One helper, `assert_same_result(mixed, reference)`, in
  `tests/physical/test_full_frame_mixed.py`. It compares the table values; every field's type,
  nullability and field metadata; the schema metadata, with the pandas block; the `row_errors`
  records in order; the `warnings` in order; and every `quality_metrics` key and value except the
  route evidence keys (the `sequential_<strategy>` entries, the slice decline block, `execution`,
  `execution_plan`, timings). For a failing run it compares the exception type, code and
  `records`. It asserts that the mixed run called a kernel, so a silent all-Python run cannot
  pass. A cell of its own shows the helper fails on an extra or a missing metrics key. Matrix,
  each cell with native `hash` columns beside the column named:

  | Cell | Other column | What it catches |
  |---|---|---|
  | a | `shuffle`; the hashed source field is non-nullable | field nullability |
  | b | `code_set` | `code_set_corpora` in the result |
  | c | a Python `date_shift` that preserves sentinel rows | `date_preserve` in the result |
  | d | `shuffle`; a native `date_shift` over an all-null `date32` column | the field stays `date32` |
  | e | `shuffle`, zero rows | empty-table types and metadata |
  | f | a Python column that warns, beside a native column that warns | warning order |
  | g | `shuffle`; the hashed source column is a pandas `StringDtype` column | the pandas dtype hint of a natively masked column |
  | h | a Python node that returns a row error, placed before a native `date_shift` that reports one | row-error order and the records on `RowErrorsFailedError`; no output is published; no input literal in the message |
  | i | a grouped Python `date_shift` (over `date64`) whose `group_by` is a native `hash` column, policy `error` | the Python node reads the source value; no projection error |

  Every cell is red first: today no kernel is called on these tables.
- **P17 label, engine half.** `RouteSummary.executed_backends` for the P5 table holds a native
  backend and a Python one. The CLI half is S3. If the summary needs an edit to read the
  `sequential_<strategy>` entries on a full-frame run, it is at most 10 lines in
  `pipeline/_route_summary.py` (`_disposition_backends`, `:309`).
- **P-bench.** 90,000 rows, nine `hash` columns and one `shuffle` column, three runs, wall time
  and peak RSS, against today's main. Target from the passed plan: at most 0.5 of today's time.
  The number goes in `docs/records/2026-12-xx-per-column-routing-bench.md`. This design converts
  each native column from the frame to Arrow and back, so it is slower than the unified slice. If
  the target is missed, the builder reports the measured ratio and stops; the owner decides
  whether the slice ships or the row's full-frame half moves to 1.x.

Mutations on the final head: the choke-point mutation in 3.2; `native_handlers_for` ignores
`table_wide` (P5c fails); the adapter drops the `seq_native` keyword (P5 fails); the helper's
kernel-call assertion is removed (the control cell fails).

Existing proof this design leans on: the sequential route's native-on and native-off runs are
already compared by `tests/parity/` (for example `test_date_shift_typed_seq.py`), handler by
handler. P30 adds the full-frame loop on top of the same handlers.

### 3.4 Placement and design notes

No new source file. `native_handlers_for` goes in `_pipeline_full_frame.py` (300 lines), beside
the slice call whose decline it reads. New test file `tests/physical/test_full_frame_mixed.py`,
beside `test_unified_slice_parity.py`.

Design notes: none of the split machinery is added. The pattern followed is the one already in
the tree (`SeqNativeRun` behind `StrategyContext.seq_native`). One place per fact: the per-column
decision is in `SeqNativeRun`; the offer rule is in `native_handlers_for`. The run object is
passed down as one typed keyword, not as loose flags.

### 3.5 Files, size and slices

| File | Change | Lines |
|---|---|---|
| `execution/_pandas_adapter.py` (695 of 700) | `run` gains `seq_native: SeqNativeRun | None = None` and passes it to the `StrategyContext` | +2 |
| `execution/_pipeline_full_frame.py` (300) | `native_handlers_for`; build the run from the decline; add `run.metrics()` to the result metrics | about +35 |
| `execution/_pipeline_generate_mask.py` (419), `execution/_pipeline_multi_table.py` (466) | carry the one keyword to the adapter call (`_pipeline_multi_table.py:425`) | about +6 |
| `execution/pipeline/_route_summary.py` | only if P17 needs it | at most +10 |
| `docs/execution-backends.md`, `docs/compatibility-contract.md` | "Mixed tables" on full frame; `sequential_<strategy>` entries can now appear on a full-frame run | about +40 |
| `docs/records/2026-12-xx-per-column-routing-bench.md` | the P-bench record | new |
| `changelog.d/per-column-routing-s2.md` | `### Changed` | +6 |

About 55 source lines and 450 test lines. One slice, S2. If the build passes 120 source lines,
stop and report. No module passes its ceiling: `_pandas_adapter.py` ends at 697 of 700.

S2a is withdrawn. The coordinator's `deferred_columns` keyword has no caller in this design, and
code with no production caller does not merge. If S2a has merged, revert it in S2's PR.

Gates: R2 with the owner's PCR-1 answer: a full suite on the merge head and the mutations above.
Overlap: check the open RUN-STREAM E7 and E8 diffs for `_pipeline_generate_mask.py`,
`_pipeline_multi_table.py` and `_pipeline_full_frame.py` before starting; if they edit the same
call, S2 rebases on them. None with text-redact S1c or BUCKET A5a.

## 4. Enumerations (what the deltas add to the passed plans)

### Exit paths

- W7: two new `ImportError` paths at import time (`decoy_engine/__init__.py:89` and `:258` go).
  No runtime exit changes.
- T3b: no new exit. The year-10000 cell still raises the door error (T3b-6 in 17.7). A row error
  on a mixed chunk still raises `RowErrorsFailedError` before the chunk is yielded.
- S2: no new exit code. Every exit is the oracle's own (P16, P30 cell h). One existing code can
  now be reached on a full-frame run: the kernel input rebuild's abort
  (`_sequential_native.py:604-622`); P5d guards the case where today's job would start to fail.

### Routes

- W7: N/A: no route code is touched, only root exports.
- T3b: the chunked native route and the mixed chunked route (`_chunked_entry.py:211-218`). The
  unified slice (T3a), sequential (T2) and out-of-core routes do not change.
- S2: the full-frame oracle run that follows a column-level slice decline
  (`_pipeline_full_frame.py:131-144`). The unified slice, chunked, sequential and out-of-core
  routes do not change.

### FK shapes

- W7 and T3b: N/A: neither touches key columns or relationships. A table in an FK relationship
  still goes to the chunked oracle (`fk_relationship_not_native_route`).
- S2: N/A: native handlers are offered only after the slice was on offer, which needs one table
  and no relationship; a job with an FK edge gets `None` (P5c covers the table-wide case).

### Fields

- W7: no config or result field. Two names leave the root `__all__`.
- T3b: no new field. `node_routes[].route` for a typed column reads `native_kernel`, and its
  decline record is gone.
- S2: no new field. The existing `sequential_<strategy>` metrics entries can appear on a
  full-frame run.

### Output surfaces

- W7: the public import surface and `docs/frozen-surfaces.md:104`.
- T3b: masked chunks (same values and types as the oracle), `route_evidence_sink` records.
- S2: the masked table (same as today's), `quality_metrics`, `RouteSummary.executed_backends`,
  and through it the CLI run card (S3).

## 5. Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | S2 adds no message; row errors and their text are the oracle's own; T3b adds no message | P30 cell h; T3b-6 year-10000 cell | none new for S2: the handlers' value-free tests already cover their messages |
| 2 | cleanup | N/A: no new resource, temp file or registry entry; the W7 guard restores the default registry in its own teardown | | |
| 3 | state | N/A: no persisted or cross-run state; the column decisions are made once per run before any node runs | | |
| 4 | route | native handlers reach a full-frame run through one function (3.2); the oracle loop is the only loop | the `seq_native=` sentry cell; P5c | pass `seq_native=` from `_pipeline_multi_table.py`: the cell fails |
| 5 | referential | N/A: no FK table reaches T3b's native path or S2's offer (FK shapes above) | | |
| 6 | untrusted input | N/A: no new config key or parser; T3b reads the first chunk's Arrow type, which `validate_chunk_schema` already pins for later chunks | | |
| 7 | toctou | N/A: single-threaded per table; decisions are made once before any node runs and are not checked again | | |
| 8 | weak tests | S2 compares the whole result with the lane-off run and asserts a kernel ran; the flipped T3a guard gains the value comparison | P30; T3b-1, T3b-8 | remove the kernel-call assertion: the helper's control cell fails; key on the day number: T3b-4 fails |
| 9 | refactor | the `_guard` move in T3b has no logic change and is pinned by the existing chunk-schema tests; no test is edited for it | existing text_mask and bucket_perturb chunk-schema tests | the moved function skips the text_mask check: that test fails |
| 10 | frozen | W7 removes two root names with `Breaking:` lines; S2 and T3b change no public symbol | `test_public_signatures.py`; `test_root_surface.py` | delete one `Breaking:` line: the signature sentry fails |

## 6. Reuse inventory

| Need | Reused from main | New code |
|---|---|---|
| Decide per column whether a kernel may run | `SeqNativeRun.prepare_table` and its `ColumnDecision` records | none |
| Run a kernel for one column inside a handler | the `seq_native` branch of each strategy handler | none |
| Report which backend ran each column | `SeqNativeRun.metrics()`; `_route_summary._disposition_backends` | none |
| Which typed columns are native dates | `plan_native_date_shapes` (`declared_casting/_boundary.py`) | `table_native_date_shapes`, a per-table filter (plan row 12) |
| The typed-date resident rule | `date_shift_resident_decline` (`_operator_config_rejections.py`) | none |
| Root surface reasons and floors | `tests/sentry/release/_root_surface.py`, `sentry-limits.json` | none |

## 7. Frozen contracts and compatibility

- W7: the engine root is a frozen surface. Pre-GA, a removal is allowed with a `Breaking:` line
  (compatibility contract section 1). Two lines, one per name. `register_secret_provider` keeps its
  documented path.
- T3b: the output contract. Values and chunk types equal the oracle's, so no golden baseline
  moves. One line in `docs/compatibility-contract.md` (plan 17.7).
- S2: output and result equal today's. The `sequential_<strategy>` metrics entries, already a
  documented shape, can now appear on a full-frame run; `docs/compatibility-contract.md` says so.
  `unified_slice_activation` does not change, so the passed plan's `Breaking:` line B3 is dropped.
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
- S2: a handler's native branch assumes something only the sequential loop sets. Guard: P30 runs
  hash and date_shift natively on the full-frame loop; the builder also reads each handler's
  `seq_native` branch for a context field the full-frame adapter does not fill, before writing
  code, and reports any it finds.
- S2: the kernel input rebuild aborts a job that runs today. Guard: P5d.
- S2: the speed gain is small because of the frame-to-Arrow round trip per column. Guard: P-bench
  with a stop on a missed target.
- S2: a strategy the slice runs natively has no handler branch (for example `top_code`), so it
  stays in Python on a mixed table. That is a smaller gain, not a wrong result; it is logged for
  1.x.
- S2: a later full-frame caller passes its own `seq_native`. Guard: the sentry cell in 3.2.

## 9. Order

1. 24zj W7: start now.
2. PER-COLUMN-ROUTING S2 (rev 4): after its plan review. S2a stops.
3. DATE-SHIFT-TYPED T3b: start when BUCKET A5a merges.

Not built in 1.0 (V2-LOG): native handlers for a table the slice declines table-wide; a native
handler branch for the strategies that have none.
