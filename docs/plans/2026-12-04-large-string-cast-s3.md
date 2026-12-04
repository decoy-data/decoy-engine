Status: plan (revision 4, 2026-12-04, after Dennis R1 and Codex R1 and R3; unified slice only)

# LARGE-STRING-CAST S3: the unified slice takes `large_string` targets through one boundary cast

Owner: Cam. Roadmap row: LARGE-STRING-CAST and UF-DOMAIN (group mask, record item C4, firm V1). Engine only. The CLI gets the change through its next engine pin.

Planned from engine `origin/main` `45709a52f` (2026-12-04). Paths are under `src/decoy_engine/` unless they start with `tests/`, `docs/` or `changelog.d/`.

This plan replaces section 5 "S3" and guarantees 5 and 6 of `docs/plans/2026-11-22-uf-domain.md` (revision 3.1 plus amendments A1 and A2, on branch `origin/plan/uf-domain`). S1 (engine #770) and S2 (engine #864, after the revert #860) are merged. Revision 3 cuts the old S3 to its unified-slice half (S3a). The resident auto-chunk half (old S3b) moves to 1.x (section 11).

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `feature-dev.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `catalogs/recurring-defects.md`; engine `CODEMAP.md` ("Where things go"). The CLI half needs no plan: no CLI file changes.

Risk: R2 (route admission on the default masking route; same output as the `string` source). Plan review: Dennis, then Codex. Code gate: Codex and Dennis.

## 1. Why this is a re-plan

The old S3 cannot be built as written on `45709a52f`.

1. `execution/_pipeline_auto_chunk.py` is 600 lines, the module-size goal. The old plan added 28 lines there. No ceiling may grow (recurring-defects class 11). That half now leaves V1.
2. `execution/_unified_slice_admission.py` is 592 lines. The old plan added 32. The new plan adds at most 8.
3. `execution/` holds 102 modules and is at its file cap. The new module goes in `execution/pipeline/`.

After S2, `cheap_admission` builds the pandas frame from `source.select(in_frame)`, so the narrowed table has to exist before that line. `_execute_admitted` checks `inputs.caller_sources.get(table) is candidate.source` (`_unified_slice.py:218`). The plan keeps one execution source and moves the work into one new module.

## 2. Behavior (what the user sees)

A table with a `large_string` column (Polars, DuckDB and some Parquet writers write it) and a masking rule on that column, under 100,000 rows, runs on the unified slice like the same table with `string`.

- Today `cheap_admission` declines with `slice_frame_round_trip_mismatch`, because pandas turns `large_string` into `string` on the round trip. The table goes to the pandas oracle. A 99,999-row table is then slower than the 100,000-row table with the same schema, when the larger one is on a native route.
- After S3a the unified slice admits it. The masked column is `string`, as on the oracle route today. The output equals the output of the same job on the oracle with the original `large_string` source. Untouched `large_string` columns are written as S1 and O3 already decide.
- If narrowing fails (one array with more than 2 GiB of text), nothing changes: the table is not narrowed, the existing round-trip check declines with `slice_frame_round_trip_mismatch`, and the oracle runs, exactly as today.
- Tables of 100,000 rows or more that take the resident auto-chunk dispatcher are not changed. The dispatcher case for `categorical`, `bucket_perturb`, `date_shift`, `text_redact`, `fpe` and `text_mask` stays on the oracle until 1.x.

The type round-trip matrix (section 6.1) may change cells for `large_string`, in the shrinking direction only.

Strategies covered: the ten in section 5.1.

## 3. Guarantee and non-goals

Guarantee:

1. One function, `narrow_targeted_text`, narrows every `large_string` column that a string-domain rule targets and returns a new table. The caller's table and `caller_sources` mapping are never changed.
2. The unified slice calls it before it builds the frame. The frame, the round-trip check, compilation, the resident-contract gate and the snapshot see the narrowed table.
3. The original table is used only to write untouched columns.
4. If narrowing raises `pa.ArrowInvalid`, the helper returns the input table unchanged. The existing round-trip check then declines with the existing code. No new code, no exception, no partial output, and the decline payload carries the table name only.
5. The output equals the oracle output (unified slice off) for the same job on the original source.

Non-goals:

- The resident auto-chunk dispatcher (old S3b).
- A targeted `large_string` column that has its own `when:`. The `when:` gate (`_when_admission.py:106`) needs exact `string` and runs before narrowing. The gate is not reordered. That case keeps today's decline and runs on the oracle.
- `string_view` sources; the sequential FK route and out-of-core; the streamed lane and public iterable; widening a strategy's own type domain; columns read by `group_key`, `joint_mask` or `derived` but not targeted (they keep the old decline).

## 4. Failure modes

| # | Failure | Result |
|---|---|---|
| F1 | One array holds more than 2 GiB of text, so `narrow_text` raises `pa.ArrowInvalid` | The helper returns the input table. The round-trip check declines with `slice_frame_round_trip_mismatch`; the oracle runs; the payload holds the table name only. The error is handled in an `except` that returns after it closes, so no cause or context travels. |
| F2 | The helper changes the caller's table | `pa.Table` is immutable. The helper builds a new table with `Table.set_column`, and `_execute_admitted` writes it into a copy of the `caller_sources` mapping. AT-6 asserts the caller's mapping still holds the original object. |
| F3 | A targeted column is not `large_string` | Returned as is. Other types keep their existing decline. |
| F4 | A column name repeats in a config | Admission already declines duplicates first (`slice_columns_malformed`). |
| F5 | A string-domain operator is added later | The set comes from `OPERATORS`, so it is narrowed with no edit here. AT-11 shows the set. |
| F6 | `large_string` with nulls, empty strings, or all null | `narrow_text` copies offsets and keeps validity. AT-2 covers each, including an all-null target per strategy, with a schema equal to the oracle's. |

## 5. Design

### 5.1 One module, one caller

New module `execution/pipeline/_text_boundary.py` (about 60 lines). `execution/pipeline/` holds 19 modules, and CODEMAP lists route helpers there.

```
def narrow_targeted_text(table: pa.Table, targeted: Collection[str]) -> pa.Table
def targeted_text_columns(config, table_name, registry) -> frozenset[str]
```

- `targeted_text_columns` returns the names of columns whose strategy satisfies one rule: `pa.string()` is in `OPERATORS[strategy].unified_resident_types`, excluding `passthrough` (`_operator_registry.py:162`, domain `{string, int64, bool}`) and `group_key` (`None`, line 289). `hash` (line 220) and `faker` (line 230) qualify by that rule. The expected set, by name: `redact`, `truncate`, `text_redact`, `text_mask`, `hash`, `faker`, `categorical`, `bucket_perturb`, `date_shift`, `fpe`. It reuses the config walk behind `frame_columns`.
- `narrow_targeted_text` loops over the targeted names that are `large_string` in the table. For each, it calls `decoy_engine._arrow_types.narrow_text` on every chunk, then `Table.set_column` with the narrowed chunked array. On `pa.ArrowInvalid` it returns the input table. If nothing needs narrowing it returns the input table object.
- It calls `narrow_text` and never `.cast(...)`. `_arrow_types.narrow_text` stays the one owner of offset width.

Choke point (cross-cutting concerns): `narrow_targeted_text` is the one place the unified slice changes a source table's text width. The guard is AT-10, an AST walk of three files. The mutation that must turn it red is M7.

### 5.2 Unified slice

- `cheap_admission` (`_unified_slice_admission.py:221`) calls `targeted_text_columns` and `narrow_targeted_text` right after the `source.validate` check and before `designates_stored_index`. It carries `execution_source` on `CheapCandidate`. Frame, round trip and `columns_equal` use `execution_source`. Net change: at most +8 lines (592 to 600). If the builder cannot hold +8, it moves another helper out first, as its own commit with no behavior change. No ceiling entry is added.
- `_execute_admitted` writes the narrowed table into a copy of the `caller_sources` mapping. The identity check, the `resident_contract_admission` source and `capture_shadow_snapshot` read it. `reconstruct_source_shaped_output` keeps `candidate.source` for untouched columns. `compute_when_masks` is unchanged: a `when:` that reads a `large_string` column is not admitted (non-goal), so the narrowed table never reaches a predicate. Net +20 lines at most (561 to 581).

### 5.3 Established solutions

Searched 2026-12-04 in the code and against the Arrow documentation.

- Arrow C++ registers `string` and `large_string` kernels apart, or casts at dispatch. A cast from `large_string` to `string` copies offsets, keeps value bytes and fails when the data passes 2 GiB. That is `narrow_text`.
- DuckDB and Polars cast at the operator boundary, not per row. This plan does the same: one cast per targeted column before the route looks at types.
- Engine reuse: `narrow_text` (`_arrow_types.py:130`), `frame_columns`, `OPERATORS`.
- Considered and rejected: widening each strategy's domain to accept `large_string`. It forks every kernel and every admission table.

### 5.4 Enumerations

#### Exit paths

- Narrowed and admitted: `_unified_slice_admission.py:352` (frame build) reads the narrowed table.
- No targeted `large_string`: the input table object is returned.
- Narrowing raises: the input table is returned and the round-trip check declines as today.
- Targeted column of another type: unchanged decline (`_real_type_admission.py:328`).
- Targeted `large_string` with its own `when:`: unchanged decline (`_when_admission.py:106`).

#### Routes

- Unified slice: `_unified_slice_admission.py:221` `cheap_admission`, `_unified_slice.py:190` `_execute_admitted`.
- Unchanged: resident dispatcher, streamed lane, public iterable, sequential FK, out-of-core.

#### FK shapes

- Tables with FK edges decline the unified slice before this point (`Decline.FK_RELATIONSHIP`).
- No FK shape changes: N/A for a single-table lane.

#### Fields

- Targeted columns of the ten strategies are narrowed.
- Untouched and read-only columns are not narrowed.

#### Output surfaces

- Masked column type `string`, as the oracle gives today; untouched columns as S1 and O3 write them.
- Route evidence shows `unified_slice` instead of `pandas_oracle`. No new reason code.

### 5.5 Reuse inventory

`narrow_text` for the cast; `frame_columns` for the config walk; `OPERATORS` for the strategy set; the existing `slice_frame_round_trip_mismatch` decline for the failure path.

### 5.6 Frozen contracts

The output equals the `string` source's output. No new reason code, no `--json` shape change, no compatibility-contract entry. The changelog fragment says so.

### 5.7 Placement

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `_text_boundary.py` | `execution/pipeline/` | the `execution/pipeline/` rows; add one sentence | `_source_types.py` |
| tests | `tests/unit/execution/pipeline/`, `tests/physical/`, `tests/sentry/defects/` | existing layout | `test_unified_slice_frame_columns.py` |

### 5.8 Class table

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that turns it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output (value leak) | the failure-path decline payload | the existing decline carries the table name only; the helper takes a table but passes no table object to any decline | AT-4 | M4 |
| 2 | Cleanup missing on an exit path | narrowing failure | the helper returns before anything is opened or written | AT-4 | M4 |
| 3 | State and concurrency | original and narrowed tables | `source` stays immutable; `execution_source` is a new table shared by compile, admission and snapshot | AT-3, AT-6 | M2, M3 |
| 4 | Route parity and silent fallback | unified slice vs oracle | one helper; output compared with the oracle; the decline is the existing coded one | AT-1, AT-2 | M1 |
| 5 | Referential integrity (FK) | sequential FK route | not touched | AT-9 | none new |
| 6 | Untrusted producer | a file with more than 2 GiB of text in one array | `narrow_text` raises, the helper returns the input, the old route runs | AT-4 | M4 |
| 7 | Check then use (toctou) | narrow, then frame | the frame, round trip and compile all read the one `execution_source` | AT-3 | M2 |
| 8 | Weak tests | value-only comparisons miss types | AT-1 and AT-2 compare the full table, schema and metadata with the oracle | AT-1, AT-2 | M5 |
| 9 | Refactor drift | possible helper move in `_unified_slice_admission.py` | own commit, no behavior change | existing suite | none |
| 10 | Frozen contract drift | route evidence, round-trip matrix | no new code; matrix baseline shrinks only | AT-11, section 6.1 | none |

## 6. Acceptance tests (red first)

Red-first evidence: each test is written and run on `origin/main` `45709a52f` plus the test file only. A stub `_text_boundary.py` with the final signatures lands first, so a red comes from the assertion and not from an ImportError. The builder records the failing assertion text in the slice report. A control passes on both sides and says so.

The oracle switch for AT-1 and AT-2 is `run_pipeline(..., unified_slice_enabled=False)` (`_pipeline.py:151`) on the original `large_string` source, with the dispatcher not engaged (a table under 100,000 rows).

| ID | Test | Red on base because | 
|---|---|---|
| AT-1 | A 2,000-row `large_string` target for each of the ten strategies (one cell each): route is `unified_slice`, and the full output table (schema, schema metadata, values, nulls, order) equals the `unified_slice_enabled=False` output for the same job on the original source. | Admission returns `slice_frame_round_trip_mismatch`; route is `pandas_oracle`. |
| AT-2 | Same cells with nulls, a multi-chunk source column, and an all-null `large_string` target per strategy. For successful inputs the full table, with schema and metadata, equals the `unified_slice_enabled=False` run. Every all-null cell also asserts unified-route evidence (the round-trip comparison skips all-null columns, so output equality alone can pass through the fallback). An empty string in a `date_shift` or `bucket_perturb` target is a non-null, unparseable date: both routes give `format_error` and raise `RowErrorsFailedError`. For those two cells the test asserts the coordinator ran (unified evidence) and compares the row-error records with the oracle's, and expects no output table. | Same decline. |
| AT-3 | The compiled binding input type, the resident-admission input type and the captured snapshot type are each `pa.string()` for a narrowed target. | Types are `large_string`, or the route declines before compile. |
| AT-4 | Narrowing failure. The test injects a `narrow_text` that raises `pa.ArrowInvalid` for the marked column and first asserts it was called on the marked chunk (a recording spy). With the fix, the run returns normally (the record is a dataclass, so the test reads the returned decline, not exception attributes); the decline code is `slice_frame_round_trip_mismatch`; `to_payload()` equals the exact expected dict with the table name and passes `json.dumps`; the output equals the oracle. A direct unit cell shows a real fitting array narrows to equal values. | On base nothing calls `narrow_text`, so the spy assertion is red (the payload assertions alone pass on base). M4 turns it red again if `ArrowInvalid` escapes. |
| AT-5 | Controls, passing before and after: (a) a `large_string` column that no rule targets keeps today's behavior and is written as S1 and O3 decide; (b) a targeted `large_string` column that has its own `when:` keeps the `when:` decline (`_when_admission.py:106`) and runs on the oracle with the same output. | Passes before and after. |
| AT-6 | The caller's `caller_sources` mapping still holds the original table object (identity and `large_string` schema) after a unified run. | Passes on base (control); M3 turns it red. |
| AT-9 | Controls, passing before and after: a one-shot iterable with `large_string`, the streamed lane, the sequential FK route and out-of-core keep `source_type_not_string`; the resident dispatcher is unchanged. | Passes before and after. |
| AT-10 | Choke point: an AST test over `_unified_slice_admission.py`, `_unified_slice.py` and `_text_boundary.py` only. The first two may not call `narrow_text` or cast to a text type. `_text_boundary.py` calls `narrow_text` and never casts. Covered shapes: `x.cast(pa.string())`, `x.cast(pa.large_string())`, `x.cast("string")`, `pc.cast(x, ...)`, and `narrow_text` reached through `from ... import narrow_text as n` or a module alias. Seeded cases for each shape must fail. No allowlist and no baseline. | The new module does not exist. |
| AT-11 | The derived targeted set equals exactly the ten names in section 5.1, and excludes `passthrough` and `group_key`. | New function. |

Named mutations, run on the final head, with the head recorded (recurring-defects class 9):

- M1: remove the narrowing call in `cheap_admission` (AT-1 red).
- M2: compile from `candidate.source` while admission reads `execution_source` (AT-3 red).
- M3: narrow in place with table internals instead of `set_column` (AT-6 red).
- M4: let `pa.ArrowInvalid` propagate (AT-4 red: the run raises).
- M5: narrow an untargeted column (AT-5 red).
- M7: add a direct `narrow_text` call in `_unified_slice.py` (AT-10 red).

Test depth (testing.md): T0 the touched file's tests per edit; T1 impact-selected tests per commit; T2 the gate set (including the type round-trip matrix) plus M1 to M7 on the exact head. Builders run no full suite. No full-suite trigger applies: no new reason code, no schema or contract change. The gate also runs `tests/native` and `tests/parity` on the companion lane on the exact head, because T1 does not run that lane and engine #856 went red on main for that reason.

### 6.1 Type round-trip matrix

`tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` runs its full cells with the unified slice on, and `tests/sentry/baselines/type-roundtrip-drift.json` lists `c_large_string` cells for `bucket_perturb`, `date_shift` and `fpe`. S3a can move those cells. The matrix is in the S3a T1 and T2 set. For the baseline, an entry may be removed (the drift shrinks), or its reason text may be updated with a stated cause. No entry is added and no count grows. If a cell turns into a new drift, the slice stops and reports. The builder records the before and after entries.

## 7. Slices

| Slice | Content | Size | Risk | Full-suite trigger |
|---|---|---|---|---|
| S3a | `_text_boundary.py`, `cheap_admission` and `_execute_admitted` wiring, CODEMAP sentence, changelog fragment, `docs/execution-backends.md` line, AT-1 to AT-6, AT-9 to AT-11. | about 100 source lines, about 300 test lines, under 450 total | R2 | None. |

One slice, under 650 lines.

### 7.1 Existing tests that assert the old decline

These end-to-end cases expect today's `large_string` decline and would fail once S3a admits the column. S3a moves their `large_string` cases to admission and parity expectations in place (admitted on the unified slice, output equal to the oracle). It keeps the `int64` decline cases and the direct tests of unnormalized inputs. No baseline grows.

| File | Case |
|---|---|
| `tests/physical/test_c6b_i_text_mask_unified.py` | parametrization at line 364, id `large_string` (`text_mask`) |
| `tests/physical/test_c6c_i_text_redact_unified.py` | parametrization at line 246, id `large_string` (`text_redact`) |
| `tests/physical/test_unified_slice_faker.py` | case `large_string_source` (line 564) |
| `tests/physical/test_unified_slice_positional.py` | cases `faker_large_string_source` (line 518), `cat_large_string_source` (line 535) and the `large_string_source` lambda (line 848) |
| `tests/physical/test_shadow_fpe.py` | parametrization at line 521, id `large_string` (`fpe`) |

The builder runs `pytest tests/physical -k large_string` on the companion node and lists every other case that flips. A case outside this list that flips is reported, not edited silently. `tests/native/` cases that test the chunked route's `source_type_not_string` decline are unchanged (that route is not touched).

## 8. Files

Source: `execution/pipeline/_text_boundary.py` (new), `execution/_unified_slice_admission.py` (at most +8), `execution/_unified_slice.py` (at most +20).

Tests: the five existing files in section 7.1 (edited in place); `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` (run, and its drift baseline), `tests/unit/execution/pipeline/test_text_boundary.py` (new), `tests/physical/test_unified_slice_large_string.py` (new), `tests/sentry/defects/test_text_boundary_one_path.py` (new).

Docs: `CODEMAP.md`, `docs/execution-backends.md`, `changelog.d/large-string-cast.md`.

The module-size, f29-producer, lossless-int and output-assembly baselines do not change. The one allowed baseline edit is `tests/sentry/baselines/type-roundtrip-drift.json`, shrink or reason-text update only. Any other diff in `tests/sentry/baselines/`, or any growth, fails the slice. Moved pins are listed in the report (class 11).

## 9. Release, CLI and closing

The engine change ships in the next engine release after 0.28.9. The CLI repin is the usual one and carries no code change. The row closes when S3a is merged, the release is cut and the CLI pin is bumped. The row text promises more than S3a delivers for tables of 100,000 rows and above, so the owner is asked whether to narrow the row text (question LARGE-STRING-CAST--S3-scope, section 12).

## 10. Pre-mortem

- The 2 GiB failure cannot be hit in CI. AT-4 injects the error at the one imported name. The real function is exercised on a fitting array.
- A native kernel gives a different answer for `large_string` than for `string`. Not possible after the cast: the kernel sees `string`. AT-1 and AT-2 compare with the oracle.
- The companion lane hides a failure that T1 does not run (as with #856). The gate names that run.
- The all-null `date_shift` output type differs from the oracle's. AT-2 compares the schema for an all-null target per strategy.

## 11. V2 (1.x)

- Resident dispatcher narrowing (old S3b). Entry conditions, from Codex R1: (a) an overflow in one slice must not send a carrier-bearing job to `_run_legacy`, which raises on a pre-resolved carrier, so the plan needs a mixed-FK test with a resident child and an integer FK; (b) the all-null `date_shift` output pin must match the oracle's schema; (c) the dispatcher drops schema metadata, so its comparison with the whole-frame result cannot be metadata-inclusive and the oracle switch must select the right lane. It also needs a reason code for the overflow decline that carries no table object, and a `_pipeline_auto_chunk.py` that is below 600 lines first (move `_collector`).
- A targeted `large_string` column that has its own `when:` (reorder the `when:` gate behind narrowing).
- `large_string` on the streamed lane and the public iterable (needs a bounded pre-read design); `large_string` columns read by `group_key`, `joint_mask` or `derived` but not targeted; `string_view` sources; a repo-wide rule that every cast to a text type goes through `_arrow_types` (needs a seeded baseline).

## 12. Owner questions

None block the build.

- LARGE-STRING-CAST--S3-scope: after S3a the row's 100,000-row-and-above case stays on the oracle. Narrow the row text to the unified slice (recommended), or keep the row open for the dispatcher half in 1.x?
- Recommended answer taken, no reply needed: the old plan's repo-wide text-cast sentry is not built, because it would seed a new baseline. AT-10 covers the three files this row touches, with no allowlist.
