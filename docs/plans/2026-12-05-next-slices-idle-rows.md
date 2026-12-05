# Next slices for three idle 1.0 rows (engine)

Status: plan (re-anchor of three passed plans on engine main `cb8036513`, 2026-12-05; section 3
is revision 6)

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

## 3. PER-COLUMN-ROUTING S2 rev 6: native hash inside the oracle loop, on an exact allowlist

Passed plan: branch `plan/per-column-routing`, `docs/plans/2026-11-22-per-column-routing.md`
(`f4305d49a`), slice S2. S0 (#829) and S1 (#941) are merged.

History. Revisions 1 to 3 split the table and merged two results; each review found a new way
the merge differs from the oracle. Revisions 4 and 5 dropped the split: the oracle's own loop
runs every node and a native column's handler calls the kernel. Review agreed that this closes
the parity class, then found a new input-shape edge in each round (a stale type pin, a cast that
succeeds and hides a type change, a target that does not exist yet, a `when:` that selects no
row). Revision 6 stops adding checks and cuts scope to an allowlist. `SliceSplit`,
`merge_slice_result`, `native_fields`, the coordinator's `deferred_columns` (S2a), the type pin,
the forced cast, the source comparison and the `admitted` seam are all withdrawn.

Guarantee: on a full-frame table that the unified slice declined for one column, a `hash` column
on the allowlist below runs on the compiled kernel; every other column runs as today; and
`run_pipeline` returns what it returns today, with the contract's existing exception for compiled
hash (Unicode NFC, `docs/compatibility-contract.md:830`). A job that runs today still runs.

Non-goals, all 1.x: any strategy other than `hash`; any table with a `when:` on any column;
tables the slice declines table-wide (several tables, relationships, a lazy source).

### 3.1 The design

The oracle's node loop runs every node in work order and owns the frame, the dtype of each
assigned column, the row-error drain, the warnings, the metrics and the final table. The hash
handler already asks `ctx.seq_native` for a native result before it computes its own, and assigns
whichever list it gets with the same statement (`_strategies/_hash.py:80-103`). The full-frame
adapter passes no `seq_native` today (`_pandas_adapter.py:229`). S2 passes one in.

The object is `FullFrameNativeRun`, a subclass of `SeqNativeRun`, in a new module
`execution/sequential/_full_frame_native.py` (about 70 lines). `SeqNativeRun` and every other
file of the sequential route are not edited, so the sequential route, its `len(df)` admission
and its `group_key` path do not change.

**What the subclass decides (before the run, from the plan only).** It records a candidate for
each `hash` column of the table and for nothing else. Every other method it inherits finds no
decision and returns `None`, so every other strategy runs its Python code. `group_key` and every
strategy that creates its target are out by construction.

**The allowlist (at the node, from the frame as it is).** `hash_column` is overridden. It
returns the kernel's tokens only when all of these hold, else `None` and the Python hash runs:

| # | Condition | Why |
|---|---|---|
| 1 | the frame has rows, and the handler passed no exact-integer array (`exact is None`) | zero rows keep the existing `none` outcome; the exact-integer path is not on the list |
| 2 | the frame column's dtype is `object` or pandas `StringDtype` with Python storage | the two dtypes on the list |
| 3 | `pandas_column_to_kernel_input(df[column])` is a `pa.Array` of type `string` | this is the very call the Python hash makes for its own input (`_hash.py:95`); no type is requested, so nothing is cast |

The kernel gets the array from row 3. So the kernel and the Python hash are given the same
input by construction, whatever the source type, the pandas metadata or an earlier node did to
the column. There is no type pin, no cast and no comparison with the source. The token list is
assigned by the handler's existing statement, so the column's dtype after the node is the one the
Python path leaves.

Anything off the list is Python: an `int64[pyarrow]` frame column over a string source, a mixed
`str` and `int` object column (the call returns a list), an all-null object column (the type is
`null`), `large_string`, a nested child. A candidate that falls back is recorded with the
registered reason `full_frame_hash_not_on_allowlist`.

**When native hash is offered.** `native_handlers_for(declined, ...) -> FullFrameNativeRun |
None`, a function in `_pipeline_full_frame.py`. It returns a run when all of these hold, else
`None`:

1. the unified slice was on offer and returned a decline record (`_pipeline_full_frame.py:131-144`),
   so the lane flag is on and the job has one resident mask table with no relationship;
2. the record names a column (`table_wide` is false);
3. no column of the table has a `when:` (read from the plan's seeds);
4. the table has at least one `hash` column and the hash kernel loads.

With `None`, the run is today's run, line for line. `unified_slice_enabled=False` still gives the
pure Python oracle, the reference for every parity test.

**Evidence.** `FullFrameNativeRun.metrics()` returns one block, `full_frame_columns`: the table
and, for every masked column, its strategy and `executed_backend`. A hash candidate reports the
native backend when the kernel ran it, `pandas_oracle` with the reason when it fell back. Every
other masked column reports `pandas_oracle`. On a zero-row table every column reports the
existing `none` value. This is exact with no new instrumentation, because rule 3 of the offer
removes the one case where a handler is skipped on a table that has rows (`_when_gate.py:547`).
The route summary reads the block in `_executed_backends`, leaves `none` out, and so feeds the
public tuple and the backend mix from one source.

### 3.2 Choke point

Rule: a full-frame run gets a native handler only from `native_handlers_for`.
Enforced by construction: `FullFrameNativeRun` is built in one place. The keyword
`seq_native: SeqNativeRun | None = None` is typed on `ExecutionAdapter.run` (`_adapter.py:513`)
and only forwarded: by the single-table adapter call (`_pipeline_generate_mask.py:312`) and by
the adapter into its `StrategyContext`. The multi-table adapter call is not edited.
Guard: a sentry cell (in `tests/sentry/test_oracle_step_choke_point.py`, same AST walk): under
`src/decoy_engine`, `FullFrameNativeRun(` is called in `_pipeline_full_frame.py` only, and
`SeqNativeRun(` in `_sequential.py` only. Forwarding calls are not counted.
Mutation: build a `FullFrameNativeRun` in `_pipeline_multi_table.py` (the cell fails).

### 3.3 Acceptance tests

All through `run_pipeline`. The reference is the same input with `unified_slice_enabled=False`.
Text fixtures use NFC-stable strings.

- **P5 mixed on full frame.** 2,000 rows, one `shuffle` column and nine `hash` columns over
  string sources. A spy shows the hash kernel was called nine times and the Python hash function
  not at all. The tokens equal the reference. Red first: today all ten run in Python. The same
  holds at 120,000 rows.
- **P5b an all-native table still takes the slice (guard).** `native_handlers_for` is not reached.
- **P5c not offered (guards, each equals the base with `seq_native` `None` at the adapter).**
  (i) a two-table job; (ii) a one-table job whose decline is table-wide; (iii) a table with a
  `when:` on any column, using the two-column fixture from review round 4 (a Python `when:` beside
  an `int64` hash column with `StringDtype` metadata) and a `when:` that selects no row beside a
  running `shuffle`; (iv) a table with no `hash` column.
- **P6 the allowlist, one cell per row of the table in 3.1.** Each cell has a `shuffle` column so
  the slice declines for a column, and compares tokens with the reference.

  | Cell | Hash column | Expected |
  |---|---|---|
  | a | Arrow `string` source, `object` frame | native |
  | b | Arrow `string` source read as pandas `StringDtype` | native |
  | c | Arrow `int64` source with `StringDtype` metadata (the frame holds strings) | native, and the tokens are the lane-off tokens for those strings |
  | d | Arrow `string` source `"1","2","3"` with `int64[pyarrow]` metadata (the frame holds integers) | Python, reason `full_frame_hash_not_on_allowlist`; tokens equal the reference. This is the round 5 case: a forced cast would hash strings |
  | e | an `object` column that mixes `str` and `int` | Python |
  | f | an all-null `object` column | Python |
  | g | an `int64` column with nulls (the exact-integer path) | Python |
  | h | `state`, written by an earlier `joint_mask` on `city` before it is hashed (the round 4 case) | native on the written values; tokens equal the reference |
  | i | zero rows | no kernel call; every column reports `none` |

  Red first for a, b, c, h (today no kernel is called). Mutations: request the source type in
  the conversion (cell d fails: different tokens); drop the dtype condition (cell d fails); accept
  a list result (cell e fails); drop the row-count condition (cell i fails).
- **P7 the sequential route is untouched (guard).** `tests/unit/execution/when/test_gated_write_back.py`
  (the `group_key` that creates its target) and the sequential parity suites stay green with no
  edit. `git diff` shows no change under `_sequential_native*.py`.
- **P16 typed Python error (guard).** A Python handler stub raises `ExecutionError(code=X)` on a
  mixed table. The run fails with code `X`. Nothing is published.
- **P30 whole-result parity.** One helper, `assert_same_result(mixed, reference, kernel_calls=)`,
  in `tests/physical/test_full_frame_mixed.py`. It compares the table values; every field's
  type, nullability and field metadata; the schema metadata, with the pandas block; the
  `row_errors` records in order; the `warnings` in order; and every `quality_metrics` key and
  value except the route evidence keys (`full_frame_columns`, the slice decline block,
  `execution`, `execution_plan`, timings). For a failing run it compares the exception type, code
  and `records`. It checks the kernel-call count the cell states. A cell of its own shows the
  helper fails on an extra or a missing metrics key, and on a nonempty allowlisted table with zero
  kernel calls. Matrix, each cell with native `hash` columns beside the column named:

  | Cell | Other column | What it catches |
  |---|---|---|
  | a | `shuffle`; the hashed source field is non-nullable | field nullability |
  | b | `code_set` | `code_set_corpora` in the result |
  | c | a Python `date_shift` that preserves sentinel rows | `date_preserve` in the result |
  | d | `shuffle`, zero rows; zero kernel calls | empty-table types and metadata |
  | e | a Python column that warns | warnings unchanged and in order |
  | f | `shuffle`; the hashed column is a `StringDtype` column | the pandas dtype hint of a natively hashed column |
  | g | a Python node that returns a row error | the records on `RowErrorsFailedError`; no output is published; no input literal in the message |
  | h | a grouped Python `date_shift` (over `date64`) whose `group_by` is a native `hash` column, policy `error` | the Python node reads the source value; no projection error |

- **P17 the public backends and the label.** `_executed_backends` (`pipeline/_route_summary.py:286`)
  reads `full_frame_columns` and skips `none`. It is the function behind both
  `RouteSummary.executed_backends` (`:387`) and the backend mix (`:365`). P5 table: a native
  backend and `pandas_oracle`, mix mixed. P6 cell d: `pandas_oracle` alone and the kernel-ran flag
  false. P6 cell i: an empty tuple. Red first. The CLI half is S3.
- **P-bench.** 90,000 rows, nine `hash` columns and one `shuffle` column, three runs, wall time
  and peak RSS, against today's main. Target from the passed plan: at most 0.5 of today's time.
  The number goes in `docs/records/2026-12-xx-per-column-routing-bench.md`. If the target is
  missed, the builder reports the measured ratio and stops; the owner decides whether the slice
  ships or moves to 1.x.

Mutations on the final head: the ones in P6; the choke-point mutation in 3.2;
`native_handlers_for` ignores `table_wide` or the `when:` rule (P5c fails); the adapter drops the
keyword (P5 fails); the summary counts `none` (P17 cell i fails).

### 3.4 Placement and design notes

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `_full_frame_native.py` | `src/decoy_engine/execution/sequential/` (4 modules, 5 after, limit 25) | "Pipeline spine and routes": new route clusters go in `execution/sequential/` | `_computed_faker.py`, `_faker_admission.py` |
| `test_full_frame_mixed.py` | `tests/physical/` | execution tests | `test_unified_slice_parity.py` |

`native_handlers_for` goes in `_pipeline_full_frame.py`, beside the slice call whose decline it
reads.

Design notes. `FullFrameNativeRun` stands in for `SeqNativeRun` behind
`StrategyContext.seq_native` and keeps its contract with the handler ("a list, or `None` and I
run"); it only answers `None` more often (Liskov substitution). No handler and no sequential
file is edited. One place per fact: the allowlist is the three conditions in `hash_column`; the
offer rule is `native_handlers_for`; which backend ran each column is `full_frame_columns`. The
allowlist grows in 1.x by adding a strategy and its dtypes there, each with its own P6 cells.

### 3.5 Files, size and slices

| File | Change | Lines |
|---|---|---|
| `execution/sequential/_full_frame_native.py` | new: `FullFrameNativeRun` (hash candidates, `hash_column` with the allowlist, `metrics`) | about +70 |
| `execution/_pandas_adapter.py` | `run` gains the keyword and passes it to the `StrategyContext`: 2 lines. The file is 695 of 700 on `cb8036513` and 699 on train 1205d, so on the build base the builder first frees lines there with no logic change; if that is not possible, stop and report | +2 net of the lines freed |
| `execution/_adapter.py` | the keyword on `ExecutionAdapter.run` | +1 |
| `execution/_pipeline_generate_mask.py` | forward the keyword at `:312` and in the function signature | about +4 |
| `execution/_pipeline_full_frame.py` | `native_handlers_for`; build the run from the decline; add `run.metrics()` to the result metrics | about +35 |
| `execution/pipeline/_route_summary.py` | read `full_frame_columns` in `_executed_backends`, skip `none` | about +8 |
| `reasons/` | register `full_frame_hash_not_on_allowlist` | about +6 |
| `docs/execution-backends.md`, `docs/compatibility-contract.md` | "Mixed tables" on full frame: what is offered, the allowlist, the `full_frame_columns` block | about +40 |
| `docs/records/2026-12-xx-per-column-routing-bench.md` | the P-bench record | new |
| `changelog.d/per-column-routing-s2.md` | `### Changed`, `### Added` (the metrics block) | +8 |

About 125 source lines and 480 test lines. One slice, S2. If the build passes 160 source lines,
stop and report. No baseline, census row or ceiling grows; the new module is under the 600-line
registration line and `execution/` stays at 101 direct modules.

S2a stays withdrawn: the coordinator's `deferred_columns` keyword has no caller.

Gates: R2 with the owner's PCR-1 answer: a full suite on the merge head and the mutations above.
Overlap: none with text-redact S1c (no sequential file is edited) or BUCKET A5a. Check the open
RUN-STREAM E7 and E8 diffs for `_pipeline_generate_mask.py` and `_pipeline_full_frame.py` before
starting.

## 4. Enumerations (what the deltas add to the passed plans)

### Exit paths

- W7: two new `ImportError` paths at import time (`decoy_engine/__init__.py:89` and `:258` go).
  No runtime exit changes.
- T3b: no new exit. The year-10000 cell still raises the door error (T3b-6 in 17.7). A row error
  on a mixed chunk still raises `RowErrorsFailedError` before the chunk is yielded.
- S2: no new exit. Every exit is the oracle's own (P16, P30 cell h). The sequential route's
  input-drift abort (`_sequential_native.py:604-622`) cannot be reached on a full-frame run: the
  override never rebuilds a column at a pinned type (P6).

### Routes

- W7: N/A: no route code is touched, only root exports.
- T3b: the chunked native route and the mixed chunked route (`_chunked_entry.py:211-218`). The
  unified slice (T3a), sequential (T2) and out-of-core routes do not change.
- S2: the full-frame oracle run that follows a column-level slice decline
  (`_pipeline_full_frame.py:131-144`), for a table with no `when:`. The unified slice, chunked,
  sequential and out-of-core routes do not change.

### FK shapes

- W7 and T3b: N/A: neither touches key columns or relationships. A table in an FK relationship
  still goes to the chunked oracle (`fk_relationship_not_native_route`).
- S2: N/A: native handlers are offered only after the slice was on offer, which needs one table
  and no relationship; a job with an FK edge gets `None` (P5c covers the table-wide case).

### Fields

- W7: no config or result field. Two names leave the root `__all__`.
- T3b: no new field. `node_routes[].route` for a typed column reads `native_kernel`, and its
  decline record is gone.
- S2: one new `quality_metrics` block, `full_frame_columns` (table; per column: strategy,
  `executed_backend`, and a reason when a hash candidate fell back). One new registered reason,
  `full_frame_hash_not_on_allowlist`.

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
| 3 | state | no persisted state and no type pin; the kernel input is read from the frame at the node by the call the Python hash uses | P6 cells c, d, h | request the source type in the conversion: P6 cell d fails |
| 4 | route | native handlers reach a full-frame run through one function (3.2); the oracle loop is the only loop; the public backends and the mix read one block | the construction sentry cell; P5c; P17 | build a `FullFrameNativeRun` in `_pipeline_multi_table.py`: the cell fails |
| 5 | referential | N/A: no FK table reaches T3b's native path or S2's offer (FK shapes above) | | |
| 6 | untrusted input | N/A: no new config key or parser; T3b reads the first chunk's Arrow type, which `validate_chunk_schema` already pins for later chunks | | |
| 7 | toctou | S2: the array that passed the allowlist is the array the kernel gets; T3b is single-threaded per table | P6 cells d and h | check one array and pass another: P6 cell h fails |
| 8 | weak tests | S2 compares the whole result with the lane-off run and asserts a kernel ran; the flipped T3a guard gains the value comparison | P30; T3b-1, T3b-8 | remove the kernel-call assertion: the helper's control cell fails; key on the day number: T3b-4 fails |
| 9 | refactor | the `_guard` move in T3b has no logic change and is pinned by the existing chunk-schema tests; no test is edited for it | existing text_mask and bucket_perturb chunk-schema tests | the moved function skips the text_mask check: that test fails |
| 10 | frozen | W7 removes two root names with `Breaking:` lines; S2 and T3b change no public symbol | `test_public_signatures.py`; `test_root_surface.py` | delete one `Breaking:` line: the signature sentry fails |

## 6. Reuse inventory

| Need | Reused from main | New code |
|---|---|---|
| Decide per column whether a kernel may run | `SeqNativeRun` behind `StrategyContext.seq_native`; `pandas_column_to_kernel_input` | the hash allowlist, in a subclass |
| Run a kernel for one column inside a handler | the `seq_native` branch of each strategy handler | none |
| Report which backend ran each column | the chunked route's `executed_backend` values and the existing `none`; `_route_summary._executed_backends` | the `full_frame_columns` block |
| Which typed columns are native dates | `plan_native_date_shapes` (`declared_casting/_boundary.py`) | `table_native_date_shapes`, a per-table filter (plan row 12) |
| The typed-date resident rule | `date_shift_resident_decline` (`_operator_config_rejections.py`) | none |
| Root surface reasons and floors | `tests/sentry/release/_root_surface.py`, `sentry-limits.json` | none |

## 7. Frozen contracts and compatibility

- W7: the engine root is a frozen surface. Pre-GA, a removal is allowed with a `Breaking:` line
  (compatibility contract section 1). Two lines, one per name. `register_secret_provider` keeps its
  documented path.
- T3b: the output contract. Values and chunk types equal the oracle's, so no golden baseline
  moves. One line in `docs/compatibility-contract.md` (plan 17.7).
- S2: output and result equal today's, with the contract's existing NFC exception for compiled
  hash. One additive metrics block (`full_frame_columns`) and one additive reason code, both
  recorded in `docs/compatibility-contract.md`. `unified_slice_activation` does not change, so the
  passed plan's `Breaking:` line B3 is dropped.
- No vault, seed or plan hash changes in any of the three. T3b uses codes that are already
  registered; S2 adds one.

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
- S2: the hash handler's native branch assumes something only the sequential loop sets. Guard:
  P5 and P30 run it on the full-frame loop; before writing code the builder reads that branch
  (`_strategies/_hash.py:80-103`) for a context field the full-frame adapter does not fill, and
  reports any it finds.
- S2: an input shape off the allowlist reaches the kernel. Guard: P6, one cell per condition, and
  the rule that the kernel gets the Python hash's own input array.
- S2: the allowlist sends clean columns to Python and the gain is lost without notice. Guard: P6
  cells a and b, and P30's kernel-call count.
- S2: the change leaks into the sequential route. Guard: P7; no sequential file is edited.
- S2: `_pandas_adapter.py` has no room for 2 lines on the build base. Outcome: stop and report.
- S2: the speed gain is small, because only `hash` runs native and each column goes from the
  frame to Arrow and back. Guard: P-bench with a stop on a missed target.
- S2: users expect every native strategy on a mixed full-frame table. It is `hash` only in 1.0;
  the docs say so and the rest is logged for 1.x.
- S2: a later full-frame caller passes its own `seq_native`. Guard: the sentry cell in 3.2.

## 9. Order

1. 24zj W7: start now.
2. PER-COLUMN-ROUTING S2 (rev 6): after its plan review. S2a stays stopped.
3. DATE-SHIFT-TYPED T3b: start when BUCKET A5a merges.

Not built in 1.0 (V2-LOG): on a mixed full-frame table, native handlers for every strategy
other than `hash`, for a table with a `when:`, and for hash inputs off the allowlist
(`large_string`, exact integers, Arrow-backed dtypes); native handlers for a table the slice
declines table-wide.
