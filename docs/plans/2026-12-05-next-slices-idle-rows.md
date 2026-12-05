# Next slices for three idle 1.0 rows (engine)

Status: plan (re-anchor of three passed plans on engine main `cb8036513`, 2026-12-05; section 3
is revision 5)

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

## 3. PER-COLUMN-ROUTING S2 rev 5: native columns run inside the oracle loop

Passed plan: branch `plan/per-column-routing`, `docs/plans/2026-11-22-per-column-routing.md`
(`f4305d49a`), slice S2. S0 (#829) and S1 (#941) are merged.

History. Revisions 1 to 3 split a full-frame table into two halves and merged the results; each
review found a new way the merged result differs from the oracle's. Revision 4 dropped the split:
the oracle's own loop runs every node and a native column's handler calls the kernel. Review
agreed that this closes the parity class and found one new class: revision 4 decided the kernel
input type before the run and aborted on a mismatch. Revision 5 keeps the loop and replaces that
with one check at the node, with a fallback to the Python handler. `SliceSplit`,
`merge_slice_result`, `native_fields` and the coordinator's `deferred_columns` (S2a) stay
withdrawn.

Guarantee (unchanged): a full-frame table whose columns are part native and part Python runs the
native columns on the kernels and the rest on the Python handlers, and `run_pipeline` returns what
it returns today, with the one documented exception the contract already has for compiled hash
(Unicode NFC, `docs/compatibility-contract.md:830`). A job that runs today still runs. Non-goals:
tables the slice declines for a table-wide reason (several tables, relationships, a lazy source);
`group_key` on a mixed full-frame table (it reads a sibling column). Both keep today's route and
are 1.x.

### 3.1 The design

The engine already runs native kernels inside an oracle loop. On the sequential route,
`SeqNativeRun` (`_sequential_native.py:165`) holds a decision per column, and each strategy
handler asks it for the native result (`_strategies/_hash.py:80` and the same lines in the fpe,
categorical, bucket_perturb, faker, text_redact, text_mask and date_shift handlers). The handler
keeps the rest: it assigns the returned list to the frame exactly as it assigns its own result,
and the loop owns the row-error drain, the warnings, the metrics and the final table. A column
with no native answer gets `None` back and its Python code runs.

The full-frame oracle does not use this yet only because `PandasExecutionAdapter.run` builds its
`StrategyContext` without `seq_native` (`_pandas_adapter.py:229`). S2 passes one in.

The object passed in is `FullFrameNativeRun`, a subclass of `SeqNativeRun`, in a new module
`execution/sequential/_full_frame_native.py` (about 90 lines). It is built with the table's
resident Arrow source and its compiled work order. It differs from the base in three ways.

**1. The input rule (the one rule of rev 5).** A kernel may run for a node only on the source
column, and only when the frame column at that node is the source column. At the node, the run
rebuilds the frame column at the source column's Arrow type and compares it with the source
column (for a `when:` subset, with the source rows at the frame's index). If the rebuild fails,
or the two are not equal, the run returns `None` for that node and the Python handler runs. The
decision of that column is set to Python with the registered reason
`full_frame_input_not_source`. Nothing aborts. An earlier decision, the cheap gate and the
resident gate do not matter to this rule: it reads the frame as it is when the node runs. The
array that passed the check is the array the kernel gets, so there is one conversion.

This is the pandas round-trip check, moved to the node. It covers both review cases:

- a column whose pandas metadata made the frame hold strings where the source holds `int64`: the
  rebuild fails, the Python handler hashes the strings, and the tokens are the lane-off tokens;
- a column an earlier node wrote (a `joint_mask` that writes `state` before `state` is hashed):
  the frame no longer equals the source, so the Python handler runs on the written values.

A second fact backs the check, from the plan and not from data: a column that any other node of
the table writes (the compiled work order's `writes`, the one write authority) gets no native
decision at all. So the check at the node only ever has to prove the round trip. This closes the
case where a written value rebuilds to the same Arrow value as the source by accident.

**2. An allowlist of strategies.** The run makes native decisions only for strategies whose
kernel reads the target column and nothing else: hash, fpe, categorical, bucket_perturb, faker,
text_redact, text_mask, date_shift. `group_key` gets none.

**3. Its own evidence block.** `metrics()` returns one block, `full_frame_columns`: the table,
and for every masked column its strategy and `executed_backend` (the chunked route's values:
a native backend, or `pandas_oracle`). A column that fell back at the node says `pandas_oracle`
and carries the reason. It does not emit the `sequential_<strategy>` keys, which describe the
sequential route. The route summary reads this block for both the public tuple and the backend
mix (3.3, P17).

The base class needs one seam. `SeqNativeRun.admitted` takes the frame column in place of the
row count (each caller passes `df[column]` where it passes `len(df)` today, with no added lines)
and asks a hook whether this node may run native. The base hook says yes, so the sequential
route does not change: it still aborts on drift, as today. `FullFrameNativeRun` overrides the
hook with the input rule. `_sequential_native.py` is 690 of 700 lines and gains at most 8.

When native handlers are offered:

`native_handlers_for(declined, ...) -> FullFrameNativeRun | None`, a function in
`_pipeline_full_frame.py`. It returns a run when all of these hold, else `None`:

1. the unified slice was on offer and returned a decline record (`_pipeline_full_frame.py:131-144`),
   so the lane flag is on and the job has one resident mask table with no relationship;
2. the record names a column (`table_wide` is false);
3. the run has at least one native decision (`FullFrameNativeRun.has_native`).

With `None`, the run is today's run, line for line. `unified_slice_enabled=False` still gives the
pure Python oracle, and it is the reference for every parity test.

### 3.2 Choke point

Rule: a full-frame run gets native handlers only from `native_handlers_for`.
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
Text fixtures use NFC-stable strings, because compiled hash and the Python hash differ on other
text by contract.

- **P5 mixed on full frame.** 2,000 rows, one `shuffle` column and nine `hash` columns. A spy
  shows the hash kernel was called nine times and the Python hash function not at all. The
  `full_frame_columns` block names nine native columns and one `pandas_oracle` column. Red first:
  today all ten run in Python. The same holds at 120,000 rows.
- **P5b an all-native table still takes the slice (guard).** A table the slice admits today.
  `native_handlers_for` is not reached and the result equals the base.
- **P5c a table-wide decline gets no native handlers (guard).** A two-table job, and a one-table
  job whose pandas round trip fails at the cheap gate (that decline is table-wide). `seq_native`
  is `None` at the adapter and the result equals the base.
- **P5d a cheap column decline cannot skip the round-trip check.** Two columns. One has a Python
  `when:` that gives the column-level `WHEN_PREDICATE_NOT_NATIVE` decline at the cheap gate
  (fixture of `tests/unit/execution/pipeline/test_slice_declines.py:251`). Its `hash` neighbour
  holds `int64` values with pandas `StringDtype` metadata (fixture of
  `tests/physical/test_unified_slice_admission.py:883`). Behaviour: the run succeeds; the tokens
  equal the lane-off tokens; the hash column reports `pandas_oracle` with the reason
  `full_frame_input_not_source`; the kernel was not called for it. Failure modes: the job aborts
  with an input-drift error; or the kernel hashes integers and the tokens differ. Red first on the
  rev 4 design (a mutation here: the hook always says yes).
- **P5e a column an earlier node writes stays on Python.** `a_shuffle`; an ungated `joint_mask`
  on `city` that writes `city` and `state` from `us_zip5_city_state`; a `hash` on `state`, whose
  source is a non-null `int64` placeholder. Behaviour: the run succeeds; the `state` tokens equal
  the lane-off tokens; `state` has no native decision. Failure mode: `state` was pinned to
  `int64`, the rebuild of the written abbreviations fails and the job aborts. Mutations: drop the
  "another node writes it" rule (P5e still passes through the node check: the cell asserts no
  native decision, so it goes red); make the node check abort (P5d and P5e red).
- **P5f a clean column passes the check.** On the P5 table the nine hash columns pass the node
  check and run native. This is the control that the check does not send everything to Python.
- **P16 typed Python error (guard).** A Python handler stub raises `ExecutionError(code=X)` on a
  mixed table. The run fails with code `X`. Nothing is published.
- **P30 whole-result parity.** One helper, `assert_same_result(mixed, reference, kernel_calls=)`,
  in `tests/physical/test_full_frame_mixed.py`. It compares the table values; every field's
  type, nullability and field metadata; the schema metadata, with the pandas block; the
  `row_errors` records in order; the `warnings` in order; and every `quality_metrics` key and
  value except the route evidence keys (`full_frame_columns`, the slice decline block,
  `execution`, `execution_plan`, timings). For a failing run it compares the exception type, code
  and `records`. It checks the number of kernel calls the cell states: at least one on a nonempty
  cell, so a silent all-Python run cannot pass, and exactly zero on the zero-row cell (the base
  returns to Python on zero rows, `_sequential_native.py:508`). A cell of its own shows the helper
  fails on an extra or a missing metrics key, and on a nonempty table with zero kernel calls.
  Matrix, each cell with native `hash` columns beside the column named:

  | Cell | Other column | What it catches |
  |---|---|---|
  | a | `shuffle`; the hashed source field is non-nullable | field nullability |
  | b | `code_set` | `code_set_corpora` in the result |
  | c | a Python `date_shift` that preserves sentinel rows | `date_preserve` in the result |
  | d | `shuffle`; a native `date_shift` over an all-null `date32` column | the field stays `date32` |
  | e | `shuffle`, zero rows; zero kernel calls | empty-table types and metadata |
  | f | a Python column that warns, beside a native column that warns | warning order |
  | g | `shuffle`; the hashed source column is a pandas `StringDtype` column over a string source | the pandas dtype hint of a natively masked column |
  | h | a Python node that returns a row error, placed before a native `date_shift` that reports one | row-error order and the records on `RowErrorsFailedError`; no output is published; no input literal in the message |
  | i | a grouped Python `date_shift` (over `date64`) whose `group_by` is a native `hash` column, policy `error` | the Python node reads the source value; no projection error |

  Every nonempty cell is red first: today no kernel is called on these tables.
- **P17 the public backends and the label.** `pipeline/_route_summary.py` reads the
  `full_frame_columns` block in `_executed_backends` (`:286`), the function behind both
  `RouteSummary.executed_backends` (`:387`) and the backend mix (`:365`), so the two cannot
  disagree. For the P5 table the tuple holds a native backend and `pandas_oracle`, and the mix is
  mixed, not compiled-only. For P5d, where the only native candidate fell back, the tuple holds
  `pandas_oracle` alone. Red first. The CLI half is S3.
- **P-bench.** 90,000 rows, nine `hash` columns and one `shuffle` column, three runs, wall time
  and peak RSS, against today's main. Target from the passed plan: at most 0.5 of today's time.
  The number goes in `docs/records/2026-12-xx-per-column-routing-bench.md`. Each native column is
  rebuilt from the frame and compared with the source, so this is slower than the unified slice.
  If the target is missed, the builder reports the measured ratio and stops; the owner decides
  whether the slice ships or the row's full-frame half moves to 1.x.

Mutations on the final head: the ones named in P5d and P5e; the choke-point mutation in 3.2;
`native_handlers_for` ignores `table_wide` (P5c fails); the adapter drops the keyword (P5 fails);
the summary reads the block for the mix only (P17 tuple fails).

Existing proof this design leans on: the sequential route's native-on and native-off runs are
already compared handler by handler in `tests/parity/` (for example
`test_date_shift_typed_seq.py`). P30 adds the full-frame loop on top of the same handlers. The
sequential suites must stay green unedited, which shows the `admitted` seam changed nothing there.

### 3.4 Placement and design notes

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `_full_frame_native.py` | `src/decoy_engine/execution/sequential/` (4 modules, limit 25) | "Pipeline spine and routes": new route clusters go in `execution/sequential/` | `_computed_faker.py`, `_faker_admission.py` |
| `test_full_frame_mixed.py` | `tests/physical/` | execution tests | `test_unified_slice_parity.py` |

`native_handlers_for` goes in `_pipeline_full_frame.py` (300 lines), beside the slice call whose
decline it reads.

Design notes. Liskov substitution is the principle in play: `FullFrameNativeRun` stands in for
`SeqNativeRun` behind `StrategyContext.seq_native`, and every handler keeps the same contract
("a list, or `None` and I run"). The subclass only answers `None` more often. One place per
fact: the input rule is the hook override; the offer rule is `native_handlers_for`; which backend
ran each column is the `full_frame_columns` block. No handler is edited.

### 3.5 Files, size and slices

| File | Change | Lines |
|---|---|---|
| `execution/sequential/_full_frame_native.py` | new: `FullFrameNativeRun` (input rule, allowlist, written-column rule, `has_native`, `metrics`) | about +90 |
| `execution/_sequential_native.py` (690 of 700) | `admitted` takes the frame column and calls the hook; call sites pass `df[column]` | at most +8 |
| `execution/_pandas_adapter.py` (695 of 700) | `run` gains the keyword and passes it to the `StrategyContext`; 697, or 698 with a type-only import | +2 or +3 |
| `execution/_adapter.py` | the keyword on `ExecutionAdapter.run` | +1 |
| `execution/_pipeline_generate_mask.py` (419) | forward the keyword at `:312` and in the function signature | about +4 |
| `execution/_pipeline_full_frame.py` (300) | `native_handlers_for`; build the run from the decline; add `run.metrics()` to the result metrics | about +35 |
| `execution/pipeline/_route_summary.py` | read `full_frame_columns` in `_executed_backends` | about +8 |
| `reasons/` | register `full_frame_input_not_source` | about +6 |
| `docs/execution-backends.md`, `docs/compatibility-contract.md` | "Mixed tables" on full frame; the `full_frame_columns` block; the node input rule | about +45 |
| `docs/records/2026-12-xx-per-column-routing-bench.md` | the P-bench record | new |
| `changelog.d/per-column-routing-s2.md` | `### Changed`, `### Added` (the metrics block) | +8 |

About 155 source lines and 520 test lines. One slice, S2. If the build passes 200 source lines,
stop and report. No ceiling rises. If `_sequential_native.py` cannot take the seam within its
700 lines on the build base, stop and report.

S2a stays withdrawn: the coordinator's `deferred_columns` keyword has no caller.

Gates: R2 with the owner's PCR-1 answer: a full suite on the merge head and the mutations above.
Overlap: text-redact S1c (#978) edits `_sequential_native.py`; S2 starts after it merges and
measures that file again. Check the open RUN-STREAM E7 and E8 diffs for
`_pipeline_generate_mask.py` and `_pipeline_full_frame.py` before starting. None with BUCKET A5a.

## 4. Enumerations (what the deltas add to the passed plans)

### Exit paths

- W7: two new `ImportError` paths at import time (`decoy_engine/__init__.py:89` and `:258` go).
  No runtime exit changes.
- T3b: no new exit. The year-10000 cell still raises the door error (T3b-6 in 17.7). A row error
  on a mixed chunk still raises `RowErrorsFailedError` before the chunk is yielded.
- S2: no new exit. Every exit is the oracle's own (P16, P30 cell h). The sequential route's
  input-drift abort (`_sequential_native.py:604-622`) cannot be reached on a full-frame run: the
  node check returns to the Python handler in its place (P5d, P5e).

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
- S2: one new `quality_metrics` block, `full_frame_columns` (table; per column: strategy,
  `executed_backend`, and a reason when the node fell back). One new registered reason,
  `full_frame_input_not_source`.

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
| 3 | state | no persisted state; the kernel input is checked against the frame at the node, so no decision taken earlier can go stale | P5d; P5e | the hook always says yes: P5d fails |
| 4 | route | native handlers reach a full-frame run through one function (3.2); the oracle loop is the only loop; the public backends and the mix read one block | the construction sentry cell; P5c; P17 | build a `FullFrameNativeRun` in `_pipeline_multi_table.py`: the cell fails |
| 5 | referential | N/A: no FK table reaches T3b's native path or S2's offer (FK shapes above) | | |
| 6 | untrusted input | N/A: no new config key or parser; T3b reads the first chunk's Arrow type, which `validate_chunk_schema` already pins for later chunks | | |
| 7 | toctou | S2 checks the kernel input at use: the array that passed the node check is the array the kernel gets; T3b is single-threaded per table | P5d; P5e | check one array and pass another: P5e fails |
| 8 | weak tests | S2 compares the whole result with the lane-off run and asserts a kernel ran; the flipped T3a guard gains the value comparison | P30; T3b-1, T3b-8 | remove the kernel-call assertion: the helper's control cell fails; key on the day number: T3b-4 fails |
| 9 | refactor | the `_guard` move in T3b has no logic change and is pinned by the existing chunk-schema tests; no test is edited for it | existing text_mask and bucket_perturb chunk-schema tests | the moved function skips the text_mask check: that test fails |
| 10 | frozen | W7 removes two root names with `Breaking:` lines; S2 and T3b change no public symbol | `test_public_signatures.py`; `test_root_surface.py` | delete one `Breaking:` line: the signature sentry fails |

## 6. Reuse inventory

| Need | Reused from main | New code |
|---|---|---|
| Decide per column whether a kernel may run | `SeqNativeRun.prepare_table` and its `ColumnDecision` records | the node input rule, in a subclass |
| Run a kernel for one column inside a handler | the `seq_native` branch of each strategy handler | none |
| Report which backend ran each column | the chunked route's `executed_backend` values; `_route_summary._executed_backends` | the `full_frame_columns` block |
| Know which columns another node writes | the compiled work order's `writes` | none |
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
- S2: a handler's native branch assumes something only the sequential loop sets. Guard: P30 runs
  hash and date_shift natively on the full-frame loop; the builder also reads each handler's
  `seq_native` branch for a context field the full-frame adapter does not fill, before writing
  code, and reports any it finds.
- S2: the kernel input rebuild aborts a job that runs today. Guard: P5d and P5e; the node check
  returns to Python and never aborts.
- S2: the node check sends clean columns to Python and the gain is lost without notice. Guard:
  P5f, and P30's kernel-call count on every nonempty cell.
- S2: the `admitted` seam changes the sequential route. Guard: the base hook says yes, and the
  sequential parity suites stay green unedited.
- S2: the speed gain is small because of the frame-to-Arrow round trip per column. Guard: P-bench
  with a stop on a missed target.
- S2: a strategy the slice runs natively has no handler branch (for example `top_code`), so it
  stays in Python on a mixed table. That is a smaller gain, not a wrong result; it is logged for
  1.x.
- S2: a later full-frame caller passes its own `seq_native`. Guard: the sentry cell in 3.2.

## 9. Order

1. 24zj W7: start now.
2. PER-COLUMN-ROUTING S2 (rev 5): after its plan review and after text-redact S1c merges. S2a
   stays stopped.
3. DATE-SHIFT-TYPED T3b: start when BUCKET A5a merges.

Not built in 1.0 (V2-LOG): native handlers for a table the slice declines table-wide; a native
handler branch for the strategies that have none; `group_key` on a mixed full-frame table.
