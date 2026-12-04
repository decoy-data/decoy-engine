Status: plan (revision 2, 2026-12-04, after Dennis R1)

# LARGE-STRING-CAST S3: exact-string operators take `large_string` through one boundary cast

Owner: Cam. Roadmap row: LARGE-STRING-CAST and UF-DOMAIN (group mask, record item C4, firm V1). Engine only. The CLI gets the change through its next engine pin.

Planned from engine `origin/main` `45709a52f` (2026-12-04). Paths are under `src/decoy_engine/` unless they start with `tests/`, `docs/` or `changelog.d/`.

This plan replaces section 5 "S3" and guarantees 5 and 6 of `docs/plans/2026-11-22-uf-domain.md` (revision 3.1 plus amendments A1 and A2, on branch `origin/plan/uf-domain`). The rest of that plan stays in force: the frame, the established solutions, the reuse inventory, acceptance tests L1 to L4 (reworked in section 6 below), the mutation list and the pre-mortem. S1 (engine #770) and S2 (engine #864, after the revert #860) are merged. S3 is the only open slice of the row.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `feature-dev.md`, `testing.md` (Test depth), `cross-cutting-concerns.md`, `catalogs/recurring-defects.md`; engine `CODEMAP.md` ("Where things go"). The CLI half needs no plan: no CLI file changes.

Risk: R2 (route admission on the default masking route; same output as the `string` source). Plan review: Dennis, then Codex. Code gate: Codex and Dennis.

## 1. Why this is a re-plan

The old S3 cannot be built as written. Three facts on `45709a52f` break it.

1. `execution/_pipeline_auto_chunk.py` is 600 lines, exactly the module-size goal. The old plan adds 28 lines there. Any added line needs a `module-size.json` entry, and no ceiling may grow (recurring-defects class 11).
2. `execution/_unified_slice_admission.py` is 592 lines. The old plan adds 32. That is 624.
3. `execution/` holds 102 modules and is at its file cap. A new module cannot go there.

The old design also put the narrowing inside `cheap_admission`. After S2 that function builds the pandas frame from `source.select(in_frame)`, so the narrowed table has to exist before that line, and `_execute_admitted` checks `inputs.caller_sources.get(table) is candidate.source` (`_unified_slice.py:218`). The re-plan keeps the one-execution-source idea and moves the work into one new module, so both host files change by a few lines or lose lines.

## 2. Behavior (what the user sees)

A table with a `large_string` column (Polars, DuckDB and some Parquet writers write it) and a masking rule on that column runs on the same fast route as the same table with `string`.

- Under 100,000 rows: the unified slice admits it. Today `cheap_admission` declines with `slice_frame_round_trip_mismatch`, because pandas turns `large_string` into `string` on the round trip, so the table goes to the pandas oracle. A 99,999-row table is then slower than the 100,000-row table with the same schema.
- At 100,000 rows and above, resident table: the auto-chunk dispatcher masks natively. Today the native check declines with `source_type_not_string` for `categorical`, `bucket_perturb`, `date_shift`, `text_redact`, `fpe` and `text_mask`, and the whole table runs on the oracle.
- The masked column is `string`, as on the oracle route today. The output equals the output of the same job on a `string` source. Untouched `large_string` columns are written as S1 and O3 already decide. A job that now takes the fast route can differ in output from the run it had before only where the old oracle route and the fast route differed; AT-1, AT-2 and AT-7 prove they do not. The type round-trip matrix (below) may change cells for `large_string`, in the shrinking direction only.
- A column that cannot narrow (one array with more than 2 GiB of text) keeps the old route and records the new code `large_string_offsets_overflow`. The job does not fail.

Strategies covered: `redact`, `truncate`, `text_redact`, `text_mask`, `faker`, `categorical`, `bucket_perturb`, `date_shift`, `fpe`, `hash`. The set is read from the operator registry, not typed again (section 5.1).

## 3. Guarantee and non-goals

Guarantee:

1. One function, `narrow_targeted_text`, narrows every `large_string` column that a string-domain rule targets. It returns a new table. The caller's table and its schema are never changed.
2. Both routes call that one function before they look at column types. Admission, compilation, the resident-contract gate, the snapshot, `when:` predicates and operators then see one table: the narrowed one.
3. The original table is used only to write untouched columns.
4. Overflow gives a registered decline before any masking, never an exception and never a partial output. The decline text names no value, table cell or path.
5. The narrowed output equals the oracle output for the same job. Tests compare the two.

Non-goals (unchanged from the old plan): `string_view` sources; the sequential FK route and out-of-core (`string_source_type_rejection` keeps its exact-string meaning there); the public one-shot iterable chunk entry and the streamed lane (a one-shot stream cannot be pre-read without breaking bounded memory); widening a strategy's own type domain; columns read by `when:`, `group_key`, `joint_mask` or `derived` but not targeted (they keep the old decline).

## 4. Failure modes

| # | Failure | Result |
|---|---|---|
| F1 | One array holds more than 2 GiB of text, so `narrow_text` raises `pa.ArrowInvalid` | Decline `large_string_offsets_overflow`, old route. Unified: oracle. Dispatcher: chunked oracle lane (`_run_legacy`), chosen before any chunk is masked. The decline is returned after the `except` block closes, so no cause or context carries Arrow's message. |
| F2 | The overflow shows up only in the last slice of the resident table | The dispatcher narrows every slice before the first call to `_core.mask_chunked`. No chunk is masked before the decision. |
| F3 | The helper changes the caller's table | `pa.Table` is immutable. The helper builds a new table with `Table.set_column`, and callers write it into their own copy of the `caller_sources` mapping. AT-6 asserts the caller's mapping still holds the original table object, with its `large_string` schema. |
| F4 | A targeted column is not `large_string` (already `string`, or another type) | Returned as is. Other types keep their existing decline. |
| F5 | A column name repeats in a config | Admission already declines duplicates before this point (`slice_columns_malformed`). The helper assumes unique names and does not re-check. |
| F6 | An operator added later has a string-only domain and is not narrowed | The set comes from `OPERATORS`, so a new string-only operator is narrowed with no edit here. AT-11 asserts the derived set equals the ten names in section 5.1 today, so a registry change shows up in review. |
| F7 | `large_string` with nulls or empty strings | `narrow_text` copies offsets and keeps validity. AT-2 includes nulls and empty strings. |

## 5. Design

### 5.1 One module, three callers

New module `execution/pipeline/_text_boundary.py` (about 90 lines). `execution/pipeline/` holds 19 modules, and CODEMAP lists route helpers there.

```
@dataclass(frozen=True)
class NarrowedSource:
    table: pa.Table          # the execution table; the input object when nothing needed narrowing

def narrow_targeted_text(table, targeted: Collection[str]) -> NarrowedSource | RouteDeclineRecord
def targeted_text_columns(config, table_name, registry) -> frozenset[str]
```

- `targeted_text_columns` returns the names of columns whose strategy satisfies one rule: `pa.string()` is in `OPERATORS[strategy].unified_resident_types`, excluding `passthrough` (`_operator_registry.py:162`, domain `{string, int64, bool}`) and `group_key` (`None`, line 289). `hash` (line 220, `{string, int64}`) and `faker` (line 230, `{string}`) qualify by that rule; `faker` needs no special case. The expected set, by name: `redact`, `truncate`, `text_redact`, `text_mask`, `hash`, `faker`, `categorical`, `bucket_perturb`, `date_shift`, `fpe`. It reuses the config walk behind `frame_columns`; it adds no second walk of `columns`.
- `narrow_targeted_text` loops over the targeted names that are `large_string` in the table. For each, it calls `_arrow_types.narrow_text` on every chunk of the column, then `Table.set_column` with the narrowed chunked array. `pa.ArrowInvalid` becomes `table_decline(Decline.LARGE_STRING_OFFSETS_OVERFLOW, table)`. If nothing needs narrowing it returns the input table object unchanged.
- It calls `narrow_text` and never `.cast(...)`. `_arrow_types.narrow_text` stays the one owner of offset width.

Choke point (cross-cutting concerns): `narrow_targeted_text` is the one place a source table's text width changes before routing. The guard is AT-10, an AST walk of the four files in play. The mutation that must turn it red is M7.

### 5.2 Unified slice (S3a)

- `cheap_admission` (`_unified_slice_admission.py:221`) calls `targeted_text_columns` and `narrow_targeted_text` right after the `source.validate` check and before `designates_stored_index`. It carries `execution_source` on `CheapCandidate`. Frame, round trip and `columns_equal` use `execution_source`. Net change in `_unified_slice_admission.py`: at most +8 lines (592 to 600). If the builder cannot hold +8, it moves another helper out first, as its own commit with no behavior change. It adds no ceiling entry.
- `_execute_admitted` writes the narrowed table into a copy of the `caller_sources` mapping (the caller's mapping is not touched) with `candidate.execution_source`. The identity check, the `resident_contract_admission` source, `capture_shadow_snapshot` and `compute_when_masks` read it. `reconstruct_source_shaped_output` keeps `candidate.source` for untouched columns. Net +20 lines at most (561 to 581).
- The overflow decline returns from `cheap_admission` as a `RouteDeclineRecord`, the same shape as every other cheap decline.

### 5.3 Resident auto-chunk dispatcher (S3b)

- The narrowing happens in Python, per slice, in `_run_dispatcher` (`_pipeline_auto_chunk.py:290`): it narrows every resident slice and keeps them before it calls `_core.mask_chunked`. It does not happen inside Rust `mask_chunked`. The unified-slice helper and this loop both call `narrow_targeted_text` (on the slice table). On overflow in any slice nothing has been masked yet.
- Evidence for the decline: `_run_dispatcher` returns the decline to `run_auto_chunk`, which then takes the `else` branch (`_run_legacy`, the chunked oracle lane, line 554) and passes the decline code as the `lane_reason` that `_legacy_route_evidence` (line 185) already stamps as `reroute_reason`. So the code shows in `quality_metrics["chunked_route"]` and `auto_chunk.lane_reason`. The builder confirms the exact field in AT-8. The `_run_streamed` branch and any `LazySource` are not touched.
- `_pipeline_auto_chunk.py` is at 600. The first commit of S3b moves `_collector` (about 20 lines, `_pipeline_auto_chunk.py:420-436`) to `execution/pipeline/_resident_collector.py` with no behavior change. That frees room. The second commit adds the call (about 12 lines). The file ends at 600 or fewer.
- The fallback reuses `_run_legacy` (the chunked oracle lane, not the whole-table full-frame route). S3b adds no new oracle path.

### 5.4 Reason code

`LARGE_STRING_OFFSETS_OVERFLOW` goes in `reasons/route/_slice.py` (525 lines) with `since=UNRELEASED`, and as a member of `RouteDeclineCode` in `execution/native/_route_decline_codes.py` (325 lines). The `_slice.py` module docstring gets one clause. The text is fixed: "A text column is too large to narrow to 32-bit offsets." It names no table, column or value. Both callers pass the enum member to `table_decline(...)`, so no literal-code producer is added and `f29-producer-inventory.json` does not change.

### 5.5 Established solutions

Searched 2026-12-04 in the code and against the Arrow documentation.

- Arrow C++ registers `string` and `large_string` kernels apart, or casts at dispatch. A cast from `large_string` to `string` copies offsets, keeps value bytes and fails when the data passes 2 GiB. That is `narrow_text` as written.
- DuckDB and Polars cast at the operator boundary, not per row. This plan does the same: one cast per column before the route looks at types.
- Engine reuse: `narrow_text` (`_arrow_types.py:130`), `frame_columns`, `table_decline`, `OPERATORS`. `TextWidthState` and `split_narrow_text` serve the output side of the streamed lanes and are not used here.
- Considered and rejected: widening each strategy's domain to accept `large_string`. It forks every kernel and every admission table. One cast at the boundary is smaller and keeps the kernels exact-string.

### 5.6 Placement

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `_text_boundary.py` | `execution/pipeline/` | the `execution/pipeline/` rows; add one sentence | `_source_types.py` |
| `_resident_collector.py` | `execution/pipeline/` | same rows | `_resident_fit.py` |
| tests | `tests/unit/execution/pipeline/`, `tests/physical/`, `tests/sentry/defects/` | existing layout | `test_unified_slice_frame_columns.py` |

### 5.6a Enumerations

#### Exit paths

- Narrowed and admitted: `_unified_slice_admission.py:352` (frame build) reads the narrowed table.
- No targeted `large_string`: the input table object is returned.
- Overflow: registered decline, old route.
- Targeted column of another type: unchanged decline (`_real_type_admission.py:328`).

#### Routes

- Unified slice (S3a): `_unified_slice_admission.py:221` `cheap_admission`, `_unified_slice.py:190` `_execute_admitted`.
- Resident dispatcher (S3b): `_pipeline_auto_chunk.py:545` branch `lane == LANE_DISPATCHER`.
- Unchanged: streamed lane (`_run_streamed`), public iterable, sequential FK, out-of-core.

#### FK shapes

Tables with FK edges decline the unified slice before this point (`Decline.FK_RELATIONSHIP`). The dispatcher serves no-FK tables here. No FK shape changes.

#### Fields

Targeted columns of the ten strategies. Untouched and read-only columns are not narrowed. Code added: `large_string_offsets_overflow`.

#### Output surfaces

Masked column type `string` (as the oracle gives today); untouched columns as S1 and O3 write them; route evidence shows the native backend instead of `pandas_oracle`; the new decline appears in the run record.

### 5.6b Reuse inventory

`narrow_text` (`_arrow_types.py:130`) for the cast; `frame_columns` for the config walk; `table_decline` and `RouteDeclineCode` for the decline; `OPERATORS` for the strategy set; `_run_legacy` for the oracle fallback.

### 5.6c Frozen contracts

The output equals the `string` source's output; no `--json` shape change. Additive: one reason code (`since=UNRELEASED`). No compatibility-contract entry is needed; the changelog fragment says "Changed: no output change".

### 5.7 Class table

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that turns it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output (value leak) | the overflow decline text | fixed registry text, no table, column or cell | AT-4 | M8 |
| 2 | Cleanup missing on an exit path | overflow before any output | decline returns before masking; nothing is opened or written | AT-4, AT-8 | M4 |
| 3 | State and concurrency | original and narrowed tables | `source` stays immutable; `execution_source` is a new table shared by compile, admission, snapshot and predicates | AT-3, AT-6 | M2, M3 |
| 4 | Route parity and silent fallback | unified, dispatcher, oracle | one helper; output compared with the oracle; the decline is coded | AT-1, AT-7, AT-12 | M1 |
| 5 | Referential integrity (FK) | sequential FK route | not touched; AT-9 keeps its decline | AT-9 | none new |
| 6 | Untrusted producer | a file with more than 2 GiB of text in one array | `narrow_text` raises, the helper declines | AT-4, AT-8 | M4 |
| 7 | Check then use (toctou) | slices narrowed, then masked | all slices narrow before the first `mask_chunked` call | AT-8 | M6 |
| 8 | Weak tests | value-only comparisons miss types | AT-1 to AT-3 compare Arrow schema, nulls and order with the oracle | AT-1 to AT-3 | M5 |
| 9 | Refactor drift | `_collector` move in S3b | own commit, no behavior change, existing tests unchanged | existing suite | none |
| 10 | Frozen contract drift | reason registry, route evidence | additive code, `since=UNRELEASED`, no output byte change | AT-11, S3a trigger check | none |

## 6. Acceptance tests (red first)

Red-first evidence: each test is written and run on `origin/main` `45709a52f` plus the test file only. The builder records the failing assertion text in the slice report. A control passes on both sides and says so.

| ID | Test | Red on base because | Slice |
|---|---|---|---|
| AT-1 | Unified, 2,000 rows, a `large_string` target for each of the ten strategies (one cell each): route is `unified_slice`, the full output table (schema, schema metadata, values, nulls, order) equals the oracle's output for the same job on the original `large_string` source, run with the unified slice off. | Admission returns `slice_frame_round_trip_mismatch`; route is `pandas_oracle`. | S3a |
| AT-2 | Same cells with nulls, empty strings and a multi-chunk source column. The full table, with schema and metadata, equals the oracle run on the original `large_string` source (unified slice off). | Same decline. | S3a |
| AT-3 | The compiled binding input type, the resident-admission input type and the captured snapshot type are each `pa.string()` for a narrowed target. | Types are `large_string`, or the route declines before compile. | S3a |
| AT-4 | Overflow (a stub `_text_boundary.py` with the final signatures lands first, so the red is the assertion and not an ImportError): make `narrow_text` raise `pa.ArrowInvalid` only for the marked column (patch the imported name in `_text_boundary`). The unified route returns the registered decline, runs the oracle, calls no coordinator and writes nothing partial. The decline carries no cell value, and `__cause__` and `__context__` are `None`. A direct unit cell shows a real fitting array narrows to equal values. | The code does not exist; the cell cannot select it. | S3a |
| AT-5 | Control: a `large_string` column read by a `when:` predicate and not targeted keeps the decline and the oracle result. A `large_string` column no rule targets is written as S1 and O3 already write it. | Passes before and after. | S3a |
| AT-6 | The caller's `caller_sources` mapping still holds the original table object (identity and `large_string` schema) after a run on the unified route and on the dispatcher route. | Passes on base (control); a narrow-in-place mutation (M3) turns it red. | S3a, S3b |
| AT-7 | Dispatcher, 120,000 rows over at least three slices, resident table, `large_string` target for `categorical`, `bucket_perturb`, `date_shift`, `text_redact`, `fpe`, `text_mask` and `redact`: route evidence shows the native backend, `native_admitted` is true, and the full output table, with schema and metadata, equals the oracle run on the original `large_string` source (dispatcher off, whole-table oracle). | Evidence shows `source_type_not_string` and the oracle. | S3b |
| AT-8 | Dispatcher overflow (same stub rule) in the last of three slices: a spy on `_core.mask_chunked` records no call, the decline is recorded, the chunked oracle lane runs, the decline code is in the route evidence, and the output equals the oracle run. | No code; `mask_chunked` is called or the job declines per strategy. | S3b |
| AT-9 | Control: a public one-shot iterable with `large_string`, the streamed lane, the sequential FK route and out-of-core keep `source_type_not_string`. | Passes before and after. | S3b |
| AT-10 | Choke point: an AST test (it also covers `narrow_text_columns`, called at `_pipeline_auto_chunk.py:411`, which stays the output-side helper and may not be used for input narrowing) over `_unified_slice_admission.py`, `_unified_slice.py`, `_pipeline_auto_chunk.py` and `_text_boundary.py` only. None of the first three may call `narrow_text` or cast to a text type; `_text_boundary.py` calls `narrow_text` and never casts. Covered shapes: `x.cast(pa.string())`, `x.cast(pa.large_string())`, `x.cast("string")`, `pc.cast(x, ...)`, and `narrow_text` reached through `from ... import narrow_text as n` or a module alias. Seeded cases for each shape must fail. No allowlist and no baseline. | The new module does not exist. | S3a |
| AT-11 | The derived targeted set equals exactly the ten names in section 5.1, and excludes `passthrough` and `group_key`. | New function. | S3a |
| AT-12 | Size claim: a 99,999-row and a 100,000-row `large_string` job both report a native backend (unified and dispatcher). | The 99,999-row job reports `pandas_oracle`. | S3b |

Named mutations, run on the final head of each slice, with the head recorded (recurring-defects class 9):

- M1: remove the narrowing call in `cheap_admission` (AT-1 red).
- M2: compile from `candidate.source` while admission reads `execution_source` (AT-3 red).
- M3: narrow in place with table internals instead of `set_column` (AT-6 red).
- M4: catch and ignore `pa.ArrowInvalid` (AT-4 and AT-8 red).
- M5: narrow an untargeted column (AT-5 red).
- M6: narrow slices lazily, after the first `_core.mask_chunked` call (AT-8 red: the spy sees a call).
- M7: add a direct `narrow_text` call in `_unified_slice.py` (AT-10 red).
- M8: put the first cell value in the decline text (AT-4 red).

Test depth (testing.md): T0 the touched file's tests per edit; T1 impact-selected tests per commit; T2 the gate set (including the type round-trip matrix, section 6.1) plus M1 to M8 on the exact head. Builders run no full suite. T1 does not run the native-companion lane, and engine #856 went red on main for that reason, so the S3b gate also runs the companion lane for `tests/native` and `tests/parity` on the exact head before merge.

### 6.1 Type round-trip matrix (H2)

`tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` runs its full cells with the unified slice on, and `tests/sentry/baselines/type-roundtrip-drift.json` lists `c_large_string` cells for `bucket_perturb`, `date_shift` and `fpe`. S3a can move those cells. This matrix is in the S3a T1 and T2 set and in the S3b gate. Rule for the baseline: an entry may be removed (the drift shrinks), or its reason text may be updated with a stated cause. No entry is added and no count grows. If a cell turns from a drift into a new drift, the slice stops and reports. The builder records the before and after entries in the report.

## 7. Slices

| Slice | Content | Size | Risk | Full-suite trigger |
|---|---|---|---|---|
| S3a | `_text_boundary.py`, the reason code and enum member, `cheap_admission` and `_execute_admitted` wiring, CODEMAP sentence, changelog fragment, AT-1 to AT-6 (unified half), AT-10, AT-11. | about 130 source lines, about 330 test lines, under 500 total | R2 | Yes if the new reason code needs a change to a frozen fixture (`tests/fixtures/f29` or the reason manifest source). The builder checks `tests/unit/reasons` and `tests/fixtures/f29` and states in the report which file changed. If none changed, T1 plus the gate set is enough and the report says so. |
| S3b | Move `_collector` out of `_pipeline_auto_chunk.py` (no behavior change, own commit), dispatcher wiring, AT-6 (dispatcher half), AT-7 to AT-9, AT-12, `docs/execution-backends.md` text for each strategy, `docs/qa` note, changelog fragment. | about 60 source lines, about 300 test lines, under 450 total | R2 | No new trigger beyond S3a. The companion-lane run is a gate step, not a full suite. |

S3b depends on S3a (the module and the code). Each slice stays under 650 lines. If S3a passes 650, split AT-10 and the CODEMAP edit into a first slice S3a-0.

## 8. Files

Source: `execution/pipeline/_text_boundary.py` (new), `execution/pipeline/_resident_collector.py` (new, moved code), `execution/_unified_slice_admission.py` (at most +8), `execution/_unified_slice.py` (at most +20), `execution/_pipeline_auto_chunk.py` (net 0 or less), `reasons/route/_slice.py`, `execution/native/_route_decline_codes.py`.

Tests: `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` (run, and its drift baseline), `tests/unit/execution/pipeline/test_text_boundary.py` (new), `tests/physical/test_unified_slice_large_string.py` (new), `tests/unit/execution/test_auto_chunk_large_string.py` (new), `tests/sentry/defects/test_text_boundary_one_path.py` (new).

Docs: `CODEMAP.md`, `docs/execution-backends.md`, `docs/qa/` (the execution-routes page), `changelog.d/large-string-cast.md`.

The module-size, f29-producer, lossless-int and output-assembly baselines do not change. The one allowed baseline edit is `tests/sentry/baselines/type-roundtrip-drift.json`, shrink or reason-text update only (section 6.1); any other diff in `tests/sentry/baselines/`, or any growth, fails the slice. Moved pins are listed in the report (class 11).

## 9. Release and CLI

The engine change ships in the next engine release after 0.28.9. The CLI repin is the usual one and carries no code change. The row closes when S3b is merged, the release is cut and the CLI pin is bumped.

## 10. Pre-mortem

- The 2 GiB overflow cannot be hit in CI. AT-4 and AT-8 inject the error at the one imported name, as the old plan's L3 did. The real function is also exercised on a fitting array.
- A native kernel gives a different answer for `large_string` than for `string`. Not possible after the cast: the kernel sees `string`. AT-1, AT-2 and AT-7 compare with the oracle.
- The companion lane hides a failure that T1 does not run (this is what happened to #856). The S3b gate names that run.
- A later operator gets a `large_string` domain of its own. It then drops out of the derived set by registry data, and AT-11 shows it.

## 11. V2

Not in V1: `large_string` on the streamed lane and the public iterable (needs a bounded pre-read design); `large_string` for columns read by `when:`, `group_key` or `derived` but not targeted; `string_view` sources; a repo-wide rule that every cast to a text type goes through `_arrow_types` (it would need a seeded baseline).

## 12. Owner questions

None block the build.

- Q1 (recommended answer taken, no reply needed): the old plan's repo-wide "Rule B" sentry for text casts is not built, because it would seed a new baseline from today's cast sites. AT-10 covers the four files this row touches, with no allowlist. Keep it that way until the owner opens a ratchet row.
