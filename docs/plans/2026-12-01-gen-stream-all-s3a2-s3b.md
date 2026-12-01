Status: plan

# GEN-STREAM-ALL S3a-2 and S3b: the rest of `statistical`, and `inherit`, on the streamed lane

Row: GEN-STREAM-ALL (CLI `docs/roadmap/groups/generate.md` line 22, V1 fast path, owner 2026-11-22). Engine only.
Parent plans: `GEN-STREAM-ALL.md` rev 6e (devloop `plans/`, sections 2, 3.3, 3.7, 3A, A7, A8, A13, A17, owner answers Q1 to Q7) and `GEN-STREAM-ALL--S3.md` (S3a-1, with its "Orchestrator ruling after Codex final check D2"). This plan turns the "LATER" sections 9 (S3a-2) and 10 (S3b) of the S3 plan into buildable slices. It does not re-plan merged or planned work.

Read at engine `origin/main` 0c55a5b7c and at the S3a-1 head 99792ec17 plus its uncommitted review fixes (worktree `wt-gsa-s3a1`, 2026-12-01). Line numbers marked "S3a-1" are on that head and move when it merges; the builder re-reads them on the merged head. Planner ran no code.

Rules consulted: `/home/cam/dev-rules/00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `feature-dev.md`, `testing.md` (Test depth), `proportionality.md`, `reuse-first.md`, `architecture.md`, `cross-cutting-concerns.md`, `performance.md`, `api-and-compatibility.md`, `scope-discipline.md`, `workspace-and-vcs.md`; vault `orchestrator-loop.md` "Planning" and "Review scope and round cap"; engine `CLAUDE.md`, `CODEMAP.md` "Where Things Go".

Risk: R2 for both slices. Both are byte identical to legacy (no output bytes move), but S3a-2 adds a run-level counter and a memory term, and S3b adds a run-level index under the byte budget on an FK shape. Plan review: Codex (review-low), at most 2 rounds. Code gate per slice: Codex; Dennis as well for S3b (budget and FK shape).

## Review history

- Rev 1, 2026-12-01: first draft.
- Rev 2, 2026-12-01: Codex R1 (NO-GO, 7 V1 findings) fixed in place: inherit type rule for value-inferred parents (3.4, I3), Python-string storage bound for the index (3.2, I5), costs carried into the public lifecycle estimate (2.6, 3.5), U4 counts corrected and a same-run case added, I3 and I4 witnesses replaced, U1, U2 and I1 assertions matched to the route contracts.
- Rev 3, 2026-12-01: Codex R2 (NO-GO, 5 V1 findings) fixed in place, round cap reached: inherit child type computed at run time by legacy's own inference over the tapped parent values (3.4a, replaces the static decline); public estimate scope stated (2.6, 3.5); index charges the cached UTF-8 copy (3.2, I5); I3, I4, U1 and U6 witnesses adjusted; a pre-existing schema question on value-inferred streamed columns raised as owner question 1.

## 0. What is left in the row, and what this plan covers

| Slice | State on 2026-12-01 | Where planned |
|---|---|---|
| S1a, S1b-A, S1b-B0, S1b-B, S2a | merged (#813, #865, #869, #878, #870) | parent plan |
| S2b provider | merging (#877) | parent plan |
| S3a-1 fixed-width statistical | built, in review (`feat/gsa-s3a-1`) | S3 plan |
| S1b-C pool rule | not built | parent plan sections 3.4 and 5; passed. Not re-planned |
| S4a coded declines | not built | parent plan sections 3.6 and 5; passed. Not re-planned (one re-anchor note in section 10) |
| **S3a-2** masked, categorical, conditioned and freetext `statistical` | not planned (S3 plan section 9 is a sketch) | **this plan** |
| **S3b** `inherit` | not planned (S3 plan section 10 is a sketch) | **this plan** |

The roadmap row text ("S1b, S2 and S4 left") is stale; the table above is the true state. The roadmap owner fixes the row at close-out.

Work queue for the next 3 days, one writer per worktree: S3a-2 and S3b build in parallel (two worktrees, both branched from the S3a-1 merged head) and merge one at a time; S1b-C builds in parallel any time; S4a starts after S3b merges.

## 1. Pinned guarantee and non-goals

After both slices:

1. A `statistical` column with a pinned spec and a `cell_format` streams for every spec kind the sampler has (`numeric`, `datetime`, `categorical`, `freetext`), with or without a column `null_probability`. A `categorical` spec with `condition_on` streams when its parent is declared earlier in the same table and is itself admitted.
2. An `inherit` column whose `via` and `column` resolve to a parent table in the plan (not its own table) streams. The join is the legacy join: a null foreign key gives null, a missing parent key raises `runtime.parent_lookup_key_missing`, a repeated parent key raises `runtime.parent_lookup_key_not_unique`.
3. Output bytes, Arrow schema, null positions, refusal codes and refusal text equal `synthesize._generate_tables_from_config` for the same plan and seed, at any batch size, resident and sink. This includes a snapshot file replaced or deleted after compile (section 2.1).
4. Warnings equal legacy in code, text and detail: the unseen-parent record (`generation_condition_parent_unseen`) over all rows, and the fidelity record over the first `min(rows, 100,000)` rows (owner Q2, as in S3a-1). Within one table the unseen-parent records come before the fidelity record, as in legacy.
5. Every structure added is priced before it is filled: the text fidelity sample in both preflight peaks and in `GeneratedTerms`; the inherit index in both preflight peaks and as a run-level ledger reservation taken before the parent's first row.
6. Under a byte budget: `statistical` still refuses `generation_column_unbounded` (unchanged). `inherit` is bounded by its parent column's bound (`_bounds.py:224-235`, already on main), so a fully bounded inherit plan streams under a budget, and an index over the budget refuses with `GenerationBudgetExceeded` before any row is written.

Non-goals (stay legacy with a coded decline, or out of scope):

- `statistical` with no `cell_format` (`statistical_type_inferred`), no pinned spec, or a spec-less caller (S3a-1 declines, unchanged).
- A `categorical` spec whose value table is empty, so `cell_format_arrow_type` gives `null` (`statistical_untyped`).
- `reference` to a column whose root is `statistical` (S3a-1 declines `reference_statistical_root`, unchanged).
- The generate-type `categorical` with `condition_on` (`categorical_condition_on`, unchanged; V2-LOG 4).
- `inherit` from its own table (`inherit_from_own_table`).
- Freezing the null-mask seed at compile time (V2-LOG 1). A user-visible bytes change is not in this row.
- Payload bounds for `statistical` (parent plan V2-LOG 8).
- Freeing the inherit index after its last child (parent plan V2-LOG 10).

## 2. Behavior: S3a-2 STATISTICAL-REST

### 2.1 Null mask (closes the S3 plan's "OWNER call: mask seed")

Legacy draws the values with the pinned digest (`statistical_content_digests`, `_statistical_column.py:38-42` on S3a-1) and then the column mask through `_apply_null_probability` (`synthesize.py:535-575`) with `null_seed_digests(col, table, pinned=False, ...)`. For a `statistical` column that returns `None` (the digest is passed only when `pinned`), so `GenDeriveContext.for_column` hashes `snapshot_file` from disk (`generators/derivation.py:196-204`).

Decision: the stream does exactly this. It builds the mask context with the same `null_seed_digests` call and the run's `inputs.pinned` (always false on this lane: `execute_pinned` never calls `run_generation`), and wraps the value stream in the existing `NullMaskedStream`. Bytes then equal legacy in every case:

- file unchanged: the disk digest equals the pinned digest, as today;
- file replaced after compile: values from the compiled spec, mask from the new file, as legacy;
- file deleted after compile, positive probability: the stream raises the same error as legacy, at stream open, before the table's first batch is written.

This is not an owner question. The other two options of the S3 plan change legacy bytes (option c) or add a new decline for a case that works today (option b). Matching legacy keeps guarantee 3. The defect class (the mask seed reads the file at run time) is legacy behavior and goes to V2-LOG 1.

The mask context is built only when `null_probability > 0`, so a column without a mask never opens the file (S3a-1 T2 still holds).

### 2.2 Admission

`classify_statistical` (S3a-1 `_admission.py:349-364`) changes to:

| Check, in order | Decline reason |
|---|---|
| specs `None` | `statistical_spec_unknown` (unchanged) |
| no spec or empty digest | `statistical_spec_unpinned` (unchanged) |
| `cell_format is None` | `statistical_type_inferred` (unchanged) |
| `cell_format_arrow_type(spec)` not in {int64, float64, date32, timestamp[us], string, bool} | `statistical_untyped` (replaces `statistical_not_fixed_width`) |
| `spec.condition_on` set and not the name of a column declared earlier in the same table | `statistical_condition_not_earlier` |
| `spec.condition_on` set and that column declines | `statistical_condition_ineligible` |
| else | admit with `cell_format_arrow_type(spec)` |

The `null_probability` check (`statistical_null_mask`) is deleted. The earlier-column check reads the parent name through `stream.sibling_input(col)` (the registry already marks statistical `condition_on` as `same_batch`, `config/_generate_options.py:338`), the same rule `classify_windowed_date` uses. A plan that declines with `statistical_condition_not_earlier` goes to legacy, which raises `STATISTICAL_CONDITION_COLUMN_UNAVAILABLE` as today.

Why string and bool are now safe: on the legacy route `arrow_table` types a `statistical` column that has a `cell_format` by `cell_format_arrow_type` (`_statistical_column.py` `arrow_table`), so both routes declare the same type, including for an all-null batch.

### 2.3 Stream

`StatisticalStream` (S3a-1 `statistical/_stream.py`) gains the conditioned path:

- `next_batch_from(offset, size, siblings)`: when `spec.condition_on` is set, `parent = siblings[spec.condition_on]` (the post-mask, pre-cast batch of the parent, which is what legacy `generated` holds) and `sample_column(spec, size, col_seed=..., parent_values=parent, start=offset)`. `sample_column` indexes `parent_values` by local position and seeds by absolute row (`_sample.py:405-420`, the two-index contract), so the batch equals the same rows of the whole column.
- It feeds the batch's parent values to its `FallbackTally` (section 2.4).
- Unconditioned specs keep the S3a-1 path.

`make_column_stream` statistical branch (S3a-1 `_column_streams.py:393-398`): after `open_statistical_stream`, when `null_probability > 0`, wrap in `NullMaskedStream(inner, mask_ctx, p)` with `mask_ctx` from section 2.1. The generic ctx is still never built for a statistical column.

### 2.4 Unseen-parent counter

`statistical/_sample.py` `fallback_counts` (`:354-371`) becomes a thin wrapper over one class:

```
class FallbackTally:
    def add(self, conditional, parent_values, n) -> None   # the same loop as today
    def counts(self) -> FallbackCounts
```

`fallback_counts(conditional, parents, n)` builds a `FallbackTally`, calls `add` once and returns `counts()`, so the legacy call is unchanged. The stream keeps one tally per conditioned column across batches. Because the distinct-key set persists and batches arrive in row order, the counts, including `parent_values_capped`, equal one whole-column call.

`warn_on_unseen_parents` (`_statistical_column.py`) splits into the count step (legacy, unchanged) and `emit_unseen_parents(provider, table, column, condition_on, counts, n, on_warning)`, which builds the record and line. Legacy and the stream both call `emit_unseen_parents`, so the text and detail have one owner.

### 2.5 Table end

S3a-1 builds a `FidelitySample` in `_streamed._consume_table` and calls `warn_on_table_fidelity` there (S3a-1 `_streamed.py:391-417`). S3a-2 moves that block into one per-table object in `statistical/_stream.py`:

```
class StatisticalTableEnd:
    sample: FidelitySample
    tallies: dict[str, FallbackTally]   # conditioned columns, in declared order
    def finish(self, config, table, inputs, rows, on_warning) -> None
```

`finish` emits each unseen-parent record (declared column order, only when `counts.rows > 0`, as legacy) and then calls `warn_on_table_fidelity` with the sample. `_consume_table` creates it when the table has a statistical column, passes it to `make_column_stream` (one new keyword, `table_end`, read only by the statistical branch) and calls `finish` after `consume`. `_streamed.py` shrinks by the moved lines.

### 2.6 Fidelity sample pricing for text

S3a-1 prices every scored cell at `FIDELITY_CELL_BYTES = 128` (`_fidelity_gate.py:62-77`). A `string` cell holds a Python `str`, so S3a-2 prices a scored cell as `FIDELITY_CELL_BYTES + width`, where `width` is:

- 0 for a fixed-width or bool column;
- for a `categorical` spec, 4 times the character length of the longest label it can draw, taken over the marginal value table AND, for a conditioned spec, every child label in the joint table (`statistical/_sample.py:478`) (Python stores a non-ASCII string with up to 4 bytes per character);
- for a `freetext` spec, `int(length_bin_edges[-1])`, the sampler's longest draw (every freetext draw is ASCII: `_lorem_text`, `_digit_text`).

One helper, `fidelity_cell_bytes(spec)`, in `_fidelity_gate.py`. `fidelity_peak_bytes` takes the specs and sums per column. Sites:

- the run-time preflight and the `fidelity_sample:<table>` reservation (S3a-1) pass `inputs.statistical_specs`;
- `classify_statistical`, which holds the spec, stores `fidelity_cell_bytes(spec)` on the admitted `ColumnAdmission` (one new optional field, `scored_cell_bytes`); `fidelity_peak_bytes` and `generated_lifecycle_terms` (`_bounds.py:465`) both read that field, so the cell price is computed once, at admission. `spec_widths` is not used for it: the production width provider returns `None` for `statistical` (`execution/_mem_estimate_schema.py:236-246`);
- the public estimate entry (`execution/pipeline/_lifecycle_generate.py:68`) classifies without specs (`generation/__init__.py:55`), so a plan with a `statistical` column declines `statistical_spec_unknown` there and is estimated as the legacy route, which builds no fidelity sample. That is the S3a-1 D2 rule (floor when specs are unknown) and does not change here; a freetext column stays unpriced on that entry, as on main today. Carrying fitted specs into the public estimate is V2-LOG 8;
- `resident_floor_shortfall` stays the unpriced floor (width 0), as its docstring says today.

`_bounds.py` is at 597 lines on S3a-1. S3a-2 adds no net line there: the lifecycle term calls `fidelity_peak_bytes` in `_fidelity_gate.py`, and any line added in `_bounds.py` is paid for by a line moved out.

## 3. Behavior: S3b INHERIT-STREAM

### 3.1 One join, split

`relational/_parent_lookup.py` `lookup_parent_values` (`:60-114`) splits into:

- `build_parent_index(key_cells, *, where) -> dict[Any, int]`: the `row_of` loop; raises `PARENT_LOOKUP_KEY_NOT_UNIQUE` after the loop, outside any `except`.
- `probe_parent_index(row_of, value_cells, foreign_keys, *, where) -> tuple[list[Any], list[bool]]`: the probe loop; raises `PARENT_LOOKUP_KEY_MISSING` after the loop.

`lookup_parent_values` calls both and keeps its signature and messages. The stream calls the same two functions. A sentry (section 6) keeps the two codes inside this module.

### 3.2 Parent rows, collected from the Arrow column

Legacy reads the parent's finished Arrow table: `parent.column(key).to_pylist()` and `parent.column(value).to_pylist()` (`_parent_lookup.py:81-84`). The stream collects the same thing: in `table_batches`, after the Arrow array of a tapped column is built (after the null mask and the `output_type` cast), it appends `arr.to_pylist()` to that column's aligned list. Empty batches add nothing. This closes parent plan V2-LOG 16 as part of the design: collecting the pre-cast Python list would differ from legacy for a cast or decimal parent.

`relational/_inherit_stream.py` (new) holds:

- `ParentRows`: for one `(parent table, source_key)`, the aligned key list and one aligned list per inherited value column. `index()` builds `row_of` with `build_parent_index` once, at the first child that asks, and keeps it to the end of the run (V2-LOG 5).
- `ParentRowsRegistry`: the run's `ParentRows` by `(parent table, source_key)`, built from `key_column_set(tables).inherit_values` (`pool/_key_columns.py:43-57`, merged in S1b-B0), so `via` and `column` are not parsed a second time. It tells `table_batches` which columns of the current table to tap.
- `InheritStream(rows, value_column, via, where)`: `next_batch_from(offset, size, siblings)` probes `siblings[via]` against `rows.index()` and returns the values. `next_batch` raises (it needs its sibling), like `WindowedDateStream`.
- `inherit_index_bytes(parent_rows, key_payload, value_payloads)`: per parent row, one key cell and one cell per value column, each priced as a retained Python object (`8` for the list slot plus `STR_OBJECT_OVERHEAD_BYTES + _STR_WIDE_EXTRA_BYTES + 4 * payload` for a text cell, since a value of `payload` UTF-8 bytes holds at most `payload` characters and one astral character widens every character to 4 bytes; the same rule as `pool/_resident.py:44-50`, whose constants it imports rather than restates; a fixed-width cell prices its Python object size), and one `row_of` entry (`_ROW_OF_ENTRY_BYTES`, a constant the measuring test I5 checks). The child's Arrow conversion of a joined value can attach a cached UTF-8 copy to the very string the index keeps (`_parent_lookup.py:107` returns the retained cell; `stream/_batches.py:114` converts it), so a text cell is charged `_STR_STORAGE_PER_UTF8_BYTE * payload` (storage plus the cache), the full `pool/_resident.py:44-50` rule; I5 proves the bound after the child has emitted every value. It lives here, beside the structure it prices, not in `_bounds.py` (597 lines). Payloads come from `compute_payload_bounds`; an unbounded column prices payload 0 on an unbudgeted run, the existing rule for every unbounded column (`stream/_preflight.py` `_payloads`).

A column that is both a reference target and an inherit key keeps its `KeyPool` (deduplicated, for `reference`) and its aligned list (for `inherit`). Both are priced.

### 3.3 Order and lifetime

Tables stream in `generation_order` (`synthesize.py:246-262`), which puts a parent before any table with a `reference` to it. `via` is such a reference, so the parent is complete before its child's streams open. The child's `InheritStream` is created in `make_column_stream`; `rows.index()` runs then, so `key_not_unique` raises at the child table's start, before its first batch. `key_missing` raises in the batch that holds the bad key. With a sink, either refusal aborts `OutputPublish` and commits nothing (existing exit path; tested in I2). The registry and its lists live to the end of the run.

### 3.4 Admission

`ADMISSION_MATRIX["inherit"]` becomes `True`. New `classify_inherit(table, col)`:

| Check, in order | Decline reason |
|---|---|
| `via` does not resolve to a local column, or `column` does not resolve through `iter_generate_input_refs` to a parent column with a `source_key` (the `via` edge is local and carries an empty `source_key`, `relational/_inherit.py:43`) | `inherit_parent_unresolved` |
| `source_table == table` | `inherit_from_own_table` |
| `via` column not declared before this column in the table | `inherit_via_not_earlier` |
| the parent value column or the parent key column declines | `inherit_parent_ineligible` |
| else | admit; the child's Arrow type is fixed when its table opens, by section 3.4a (memoized `classify` for the parent, cycle guard as `classify_reference`) |

The parent's admitted `arrow_type` is the emitted type, which is what legacy reads from the parent's schema (`inherit_types`, `_inherit.py:99-110`), and 3.4a gives the child exactly that type. A declared `output_type` on the inherit column still wins in `admit`, as it does in `arrow_table`.

#### 3.4a The child's type is the parent's legacy type

Legacy `arrow_table` (`_statistical_column.py:131-141`) types a column by a fixed rule only when it has a declared `output_type`, a parent type (inherit), is a text column (provider or a reference to one), or is a `statistical` column with a `cell_format`. Every other column takes `pa.array(values)`, so Arrow infers the type from the whole column: an all-null or zero-row column becomes `null`, and a `Decimal` column gets the precision of its values (`decimal128(3,2)` for `1.50`, not the declared `decimal128(38,2)` of the column it was copied from). Legacy then gives the inherited child that same type (`_inherit.py:106`).

So the stream does what legacy does, at the point where it has the same data. When the child table opens, the parent table is complete and its values are in `ParentRows` (post-cast, as legacy reads them). For each inherited value column:

- if `legacy_type_is_fixed(parent_col, spec, text_columns)`: the child type is the parent's admitted type (the fixed rule, which equals legacy);
- else: the child type is `pa.infer_type(parent_rows.values[col])`, the inference `pa.array` runs, over the same list legacy converts. It allocates no array.

`legacy_type_is_fixed` lives in `_statistical_column.py` beside `arrow_table`, which calls it too, so the four fixed branches have one owner. `InheritStream` exposes the type and the table's writer schema reads it at table open (the child's schema is built when the child table starts, after its parents finish). This covers a zero-row parent, a mask of 1.0, a partial mask that happens to null every row, a `windowed_date` with null anchors, and an inferred decimal precision, with no decline.

This fixes the child only. A value-inferred column's OWN schema on the streamed lane (a `reference` or `categorical` without `output_type` that emits only nulls, zero rows, or an inferred decimal precision) is declared up front by the merged S1b and S2a admission, before its values exist, and may differ from legacy whether or not an `inherit` reads it, including the `via` column itself. That is a pre-existing question on the merged lanes, not a new shape from this plan: owner question 1. S3b's I3 includes the oracle cases so the answer is visible on the S3b head.

`config/_generate_options.py:389` marks `inherit.via` `same_batch=True`. Effects: the assembler keeps the `via` batch as a list for the child to read, and `stream.sibling_input` returns it. Window admission does not read `sibling_input` for `inherit` (it is `family_class_b`, `_window_admission.py:463`), so windowed reads are unchanged.

### 3.5 Budget

- One total: `inherit_index_total(config, admission)` in `_inherit_stream.py` sums `inherit_index_bytes` over the distinct `(parent, source_key)` pairs of admitted inherit columns, with row counts from the config and payloads from `compute_payload_bounds`.
- Preflight: `_Plan` gets an `inherit_indexes` term from that total, added to `streaming_peak` and `resident_peak` (`stream/_preflight.py`).
- Public estimate: `generated_lifecycle_terms` (`_bounds.py:465`) adds the same total to its eligible resident and streaming peaks (`_bounds.py:523` area), so `execution/pipeline/_lifecycle_generate.py:68` reports it whenever that entry can price the plan's columns at all (an unpriced column still returns no number, as on main; V2-LOG 8). `_bounds.py` stays net 0: the two added lines are paid by moving one helper out of `_bounds.py`, stated in the slice report.
- Run: before the parent table's first batch, `_streamed` takes `ledger.reserve(f"inherit_index:{parent}.{source_key}", inherit_index_bytes(...))` on the run stack, once per distinct pair, released at teardown. Over budget raises `GenerationBudgetExceeded` before any row of that table is written; the preflight catches it before the first table in the normal case.

## 3C. Class table

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the two inherit refusals, the budget refusal, decline reasons, warning records | registered codes plus table and column names; unseen-parent detail holds counts only (legacy text) | I2, U4 | put the foreign key in the missing-key message, I2 red |
| 2 | Cleanup on an exit path | a refusal mid-child table with a sink; the fidelity and inherit reservations | `OutputPublish` aborts; reservations sit on the run or stage `ExitStack` | I2, I4 | skip the `inherit_index:` release, I4 (c) red |
| 3 | State and concurrency | `FallbackTally`, `FidelitySample`, `ParentRows` | one object per run, table or column; no module-level cache | U4, I1 | share one tally across columns, U4 red |
| 4 | Route parity and silent fallback | streamed against legacy for the newly admitted shapes | `ADMISSION_MATRIX` and the decline tables in 2.2 and 3.4 are the one gate | U1, U3, I1, I6 | delete `inherit_via_not_earlier`, I6 red |
| 5 | Referential integrity | inherit values, refusals | the shared build and probe; parent collected from the emitted Arrow values | I1, I2, I3 | tap the pre-cast list, I3 red |
| 6 | Untrusted producer | pinned specs, snapshot files | N/A: compile already validates specs; the mask reads the file through the existing `for_column` rule, as legacy | U2 | |
| 7 | Check then use | snapshot file between compile and run | values seed from the pinned digest; the mask follows legacy (section 2.1, V2-LOG 1) | U2 | seed the mask from the pinned digest, U2 (i) red |
| 8 | Weak tests | tiny batches where per-batch and whole-column agree by chance | batches `{1, 7, 500, 4096}`, unseen keys repeated across batches, 1,200 keys past the cap, child declared first | U1, U4, I1 | reset the tally per batch, U4 red at batch 7 |
| 9 | Refactor drift | `fallback_counts` and `lookup_parent_values` split; table-end move | legacy callers keep their signatures; legacy tests unchanged; oracle is the legacy route | U4, I2, existing `test_inherit.py` | change the legacy probe loop, existing tests red |
| 10 | Frozen contract drift | output bytes, refusal codes | no bytes, codes or seed protocol move (section 11) | U1, I1 | none new |

## 3D. Enumerations

### Exit paths

- Normal end of a table: `StatisticalTableEnd.finish` emits warnings, then the stage reservations release (`_streamed.py`, S3a-1 lines 391-417).
- Refusal at child stream open (`key_not_unique`, mask file deleted): raised before the first batch; sink `OutputPublish` aborts, run reservations release on teardown.
- Refusal mid-table (`key_missing`, `relational/_parent_lookup.py:100-114`): raised from the batch; same abort path.
- Budget refusal at the `inherit_index:` reservation or at preflight: `GenerationBudgetExceeded`, no row written.

### Routes

- Streamed: `run_generation` in `_streamed.py`, when `classify_plan` admits every column.
- Legacy: `synthesize._generate_tables_from_config` (`synthesize.py:150-240`), the oracle and the route for every decline.
- Pinned: `execute_pinned`, unchanged, never reaches `run_generation`.

### FK shapes

- `inherit` via a `reference` to a sequence key (I1 `member_id`), with null FKs.
- `inherit` via a `reference` to a second key of the same parent (I1 `member_code`): a separate index.
- Child declared before parent: ordered by `generation_order` (`synthesize.py:246`).
- Self-table inherit: declined, legacy.
- `reference` to a statistical root: declined (S3a-1), unchanged.

### Fields

- Statistical spec fields read: `kind`, `cell_format`, `condition_on`, `length_bin_edges`, the categorical value table (`statistical/_sample.py:354-371` for the conditional counts).
- Column options read: `null_probability`, `output_type`, `inherit.via`, `inherit.column` (`config/_generate_options.py:387-392`).

### Output surfaces

- Output tables (resident result and sink files): byte identical to legacy.
- Warning records and lines: `generation_condition_parent_unseen` and the fidelity record.
- Refusals: `GenerationError` codes and messages, `GenerationBudgetExceeded`.
- `result.declines` reasons (internal strings until S4a).

## 3E. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| Null mask on a stream | `NullMaskedStream` | `_column_streams.py` |
| Mask seed rule | `null_seed_digests` | `_statistical_column.py` |
| Per-row seeded draws with local parents | `sample_column(..., start=)` | `statistical/_sample.py:405-420` |
| Unseen-parent counting | `fallback_counts` loop, as `FallbackTally` | `statistical/_sample.py:354-371` |
| Parent join and its refusals | `lookup_parent_values`, split in place | `relational/_parent_lookup.py:60-114` |
| Inherit edges | `key_column_set().inherit_values` | `pool/_key_columns.py:43-57` |
| Sibling reads | `same_batch` registry, `sibling_input` | `config/_generate_options.py:338` |
| Inherit bounds | `compute_payload_bounds` | `_bounds.py:224-235` |
| Memory reservations | the run ledger, as `parent_key_pool:` | `_streamed.py` |
| Fidelity scoring | `warn_on_table_fidelity`, `FidelitySample` | `_fidelity_gate.py`, S3a-1 |

## 4. Design notes

- Principles: one place per fact (the join rule in `_parent_lookup.py`; the mask seed rule in `null_seed_digests`; the unseen-parent count in `FallbackTally` and its text in `emit_unseen_parents`; the fidelity cell price in `fidelity_cell_bytes`; the index price in `inherit_index_bytes`). Single responsibility: the statistical table-end work moves out of `_streamed.py` into `StatisticalTableEnd`, so a later scored kind does not edit the run loop.
- Pattern followed: S3a-1 `StatisticalStream` and `FidelitySample`; `WindowedDateStream` for a sibling-reading stream; `KeyPool` with its `parent_key_pool:` reservation for a run-level collector.
- House style: `table_end` and the registry are typed objects, not flags. No flag argument switches behavior.
- No new user-facing refusal code. New decline reasons are internal strings until S4a registers them.

## 5. Established solutions

Search run 2026-12-01: web search for streaming hash-join build-side memory (found DuckDB, "Saving Private Hash Join", Kuiper, Gross, Boncz, Muehleisen, VLDB 2025, https://duckdb.org/library/saving-private-hash-join-vldb/) and for SDV HMA parent-to-child propagation (https://docs.sdv.dev/sdv/multi-table-data/modeling/hmasynthesizer, no streaming mode documented); in-codebase search of `generation/` for `value_key`, `sibling_input`, `fallback_counts`, `null_seed_digests`.

- `inherit` is a build and probe hash join with the parent as the build side (Graefe 1993; Garcia-Molina, Ullman, Widom sec. 15.5, already cited in `_parent_lookup.py`). DuckDB reserves the build side's hash table from a memory manager before probing; this plan does the same with the existing ledger (`inherit_index:` reservation). Spilling the build side (DuckDB's external join) is not needed at V1 sizes: the legacy route already holds the whole parent table, and the index holds less (the key and the inherited columns only).
- Counter-based seeding per absolute row (`col_seed + start + i`) is the seekable-RNG pattern the sampler already uses; the prefix-stable `numpy` `Generator.random` mask is proven by the existing `NullMaskedStream` parity tests.
- Bounded distinct counting: the existing `DISTINCT_PARENT_CAP` set, carried across batches. No sketch (HyperLogLog), because the output must equal the legacy exact-then-capped count.
- Prefix sample for fidelity: owner Q2 (first 100,000 rows), not a reservoir sample, because the score must equal legacy on the same rows.

Custom code that remains: the stream classes and the registry. No library covers them.

## 6. Choke points

| Rule | Enforced at | Guard | Mutation that turns it red |
|---|---|---|---|
| One parent join | `build_parent_index` and `probe_parent_index`, called by `lookup_parent_values` and `InheritStream` | new `tests/sentry/generation/test_parent_join_choke_point.py`: an AST walk of `src/decoy_engine/` finds `PARENT_LOOKUP_KEY_MISSING` and `PARENT_LOOKUP_KEY_NOT_UNIQUE` only in `relational/_parent_lookup.py` (seeded-bypass check per `cross-cutting-concerns.md`); plus I2 | a dict join in `InheritStream` that raises the missing code (sentry red); one that gives null for a missing key (I2 red) |
| One null-mask seed rule | `null_seed_digests`, called by `_generate_column` and the statistical stream branch | U2 replaced-file case | build the stream mask ctx with `statistical_content_digests(spec)` |
| One unseen-parent count | `FallbackTally`, under `fallback_counts` and the stream | U4 | the stream calls `fallback_counts` per batch and adds the results |
| Parent rows are the emitted Arrow values | the tap in `table_batches` reads `arr.to_pylist()` | I3 decimal and cast cases | tap the pre-cast `values` list |
| Every new structure is priced before use | `_Plan` terms and the run reservations | U6, I4 | drop the term from `resident_peak`; skip the `inherit_index:` reservation |

## 7. Placement

| New file | Directory | CODEMAP "Where Things Go" line | Sits beside |
|---|---|---|---|
| `_inherit_stream.py` | `src/decoy_engine/generation/relational/` | Generation: "parent/child shapes (... the one parent-row lookup, the `inherit` copy ...) in `generation/relational/`" | `_inherit.py`, `_parent_lookup.py` (package goes from 6 entries to 7) |
| `test_parent_join_choke_point.py` | `tests/sentry/generation/` | CODEMAP line 186, sentries for generation choke points | `test_pooled_read_choke_point.py` |
| `test_statistical_stream_rest.py` | `tests/unit/generation/statistical/` | unit tests mirror `src/` | S3a-1 `test_statistical_stream.py` |
| `test_inherit_stream.py` | `tests/unit/generation/relational/` | unit tests mirror `src/` | `test_inherit.py` |

No module is added to `generation/` top level or to `generation/statistical/` (S3a-2 extends S3a-1's `_stream.py`). CODEMAP: S3b adds `_inherit_stream.py` to the generation and `relational` lines and the sentry to line 186; S3a-2 adds `FallbackTally` and `StatisticalTableEnd` to the `statistical/` line.

File sizes (cap 600, no cap raised): `_bounds.py` 597 (S3a-1), no net growth in either slice. `_streamed.py` about 545 on S3a-1: S3a-2 about -10, S3b about +15. `_column_streams.py` about 519: S3a-2 +8, S3b +10. `_admission.py` about 440: S3a-2 +15, S3b +35. `statistical/_sample.py` 540: +15. A slice that would pass 590 in any file moves a helper out first and says so in its report.

## 8. Acceptance tests (written first)

Baseline rule for every streamed test (S3a-1 rule): first assert `result.mode == "streamed"`, `result.reason == "eligible"`, `result.declines == ()`; read the committed sink output; the oracle is `synthesize._generate_tables_from_config(config, **kwargs)` called directly, never `generate_tables`. "Equal" means schema plus `to_pylist()`. Batch sizes `{1, 7, 500, 4096}` unless stated. Mutations run on the slice's final head; the report records the head.

### S3a-2

| Id | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| U1 parity | Table of 2,503 rows: a numeric column with `null_probability: 0.3`; a categorical string spec; a categorical flag spec (bool); two freetext specs (lorem and `char_class: digits`); a categorical spec with `condition_on` a generate `categorical` column declared earlier; a second conditioned on an earlier statistical categorical column with `null_probability: 0.2` | baseline holds; output equals the oracle at every batch size; each conditioned row whose parent is non-null and seen in the joint table, and whose own value is non-null, has a value in that parent's child values (rows with a null or unseen parent draw from the marginal, `_sample.py:325`, and a seen parent's draw can still be nulled by the fitted null share, `_sample.py:478`; those rows are checked only by oracle equality) | `StatisticalStream` passes the parent list by absolute offset instead of the batch |
| U2 mask seed | U1's masked numeric column. Compile on snapshot A. (i) replace the file with B (different bytes) before the run; (ii) delete it; (iii) delete it with `null_probability` 0 on every column | (i) equals the oracle computed after the replace (values from A, mask from B), and differs from a run with the file unchanged; (ii) the streamed route and the oracle raise the same exception class (`RuntimeError` from `generators/derivation.py:157`, which carries no `.code`) with the same message, raised before the table's first batch, and nothing is committed; (iii) succeeds and equals the oracle | build the mask ctx from `statistical_content_digests` (i red); build it for every column (iii red) |
| U3 admission | One case per row of the section 2.2 table, plus one admitted case per type (int64, float64, date32, timestamp[us], string, bool) | each decline reason as listed; admitted `arrow_type == cell_format_arrow_type(spec)`. `statistical_condition_not_earlier` through `run_generation` raises legacy's `STATISTICAL_CONDITION_COLUMN_UNAVAILABLE` | delete the earlier-column check (the stream raises `KeyError` instead) |
| U4 unseen parents | (1) Conditioned categorical, 3,000 rows: the parent cycles over the pinned labels `u1, u2, u3` (unseen), `s1, s2` (seen) and `None`; batch 7. (2) 1,200 distinct unseen labels, batch 500. (3) One run, one table: two conditioned columns on different parents with different fallback counts (one as case 1, one with 1 unseen label and no `None`) | records equal the oracle's in code, line text and detail; case 1 `rows == 2000`, `rows_null_parent == 500`, `parent_values == 4` (legacy counts `str(None)` as a distinct value, `_sample.py:363`, as `test_condition_fallback.py:211` pins); case 2 `parent_values == 1000` and `parent_values_capped is True`; case 3 each column's record carries its own counts | reset the tally per batch (case 1 red); sum per-batch `fallback_counts` (case 2 red); share one tally across columns (case 3 red) |
| U5 fidelity | U1 table, threshold 1.0 | first assert the oracle emits a fidelity record; the streamed records equal it; the unseen-parent records come before it, as in the oracle | call `finish` before the last batch (scored rows short) |
| U6 pricing | `_preflight` and `generated_lifecycle_terms` with an admission classified WITH specs (a fitted 200-character freetext spec), on U1's plan; the production entry `_lifecycle_generate.py:68` on the same plan; a conditioned categorical whose longest label exists only in the joint table; then `tracemalloc` over 100,000 freetext rows with `length_bin_edges[-1] = 200` held in `FidelitySample` | the term per column equals `min(rows, 100_000) * fidelity_cell_bytes(spec)`, in both preflight peaks and in `GeneratedTerms.peak_bytes`; the production entry returns the same result as on the base head (the plan declines `statistical_spec_unknown` there); the joint-only label sets the width; model bytes >= traced bytes of the sample | drop `width` from `fidelity_cell_bytes`; drop the term from `resident_peak`; read widths from the marginal table only |
| U7 audit and fr0 | Phase F audit: a statistical categorical cell joins CORE with the statistical compute; `test_fr0_admission.py` decline cases lose `statistical_null_mask` and `statistical_not_fixed_width` | the audit no-legacy test passes with a boundary witness event | revert the admission of string types |

### S3b

| Id | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| I1 parity | Parent `members` 10,001 rows: `id` (sequence), `code` (sequence with prefix), `state` (categorical), `joined` (statistical datetime). Child `claims` 30,000 rows declared BEFORE `members`: `member_id` reference to `id` with `null_probability: 0.1`, `member_code` reference to `code`, `state_a` inherit via `member_id`, `state_b` inherit via `member_code`, `joined_a` inherit via `member_id`. Batch 7 and 4096, resident and sink | sink case: the streamed baseline holds and the committed output equals the oracle; resident case: `result.mode == "resident"`, `result.reason == "no_sink"`, `result.declines == ()`, and `result.tables` equal the oracle (`_streamed.py:460`); in both, independently, each child value equals the parent row its key names and a null key gives null; one index per `(members, id)` and `(members, code)` | build the index from the first parent batch only |
| I2 refusals | (a) monkeypatch the `member_id` stream to emit a key with no parent in batch 3; (b) monkeypatch the parent `id` stream to repeat a key. Resident and sink; with sink, an earlier table already written | (a) `GenerationError` with `runtime.parent_lookup_key_missing`; (b) `runtime.parent_lookup_key_not_unique`, raised before the child's first batch. Message names the child table and `via` column and holds no value; `__cause__` and `__context__` are None; with sink: abort ran exactly once, staging cleared, commit never ran | a dict join that gives null for a missing key (a red); one that keeps the last row of a repeated key (b red) |
| I3 types | Reuse the `test_inherit.py:230-250` fixtures: `JOINED` (categorical ISO text with `output_type: date`), `AMOUNT` (`decimal(2)`), `NOTHING` (all-null with `output_type: int`). Add, each compared to the oracle on the WHOLE child schema: (d) a categorical string parent without `output_type` at `null_probability: 1.0`; (e) a one-row parent with `null_probability: 0.5`, seeds chosen so one run nulls the row and one does not; (f) a zero-row parent; (g) a parent `windowed_date` whose anchor is all null; (h) three tables: A `decimal(2)` emitting `1.50`, B a `reference` to it without `output_type`, C inheriting B's reference through B's key | (a-c) child schema equals the parent's, output equals the oracle, and the collected `ParentRows` cell for `JOINED` is a `datetime.date`, not a `str`; (d-h) the inherited child field equals the oracle's (`null` for d, f, g and the nulled e; `decimal128(3,2)` for h). Any OTHER field that differs (the parent's own column, or the `via` column) is recorded in the slice report under owner question 1, not fixed in S3b | tap the pre-cast list (the `date` cell assertion red); use the admitted type for every child (d, f, g, h red); type a fixed-rule parent by inference (`NOTHING` red) |
| I4 budget | A fully bounded variant of I1: the parent value columns are `state` and the `JOINED` categorical date (no statistical column, which a bounded run refuses first, `_streamed.py:297`). Sink with a byte budget: (a) enough; (b) a budget B set from independently computed numbers so that the peak without the index term passes `_fits` (`_streamed.py:188`, `need * (1 + band) < remaining`) and the peak with it does not; (c) observe the live ledger; (d) `_preflight`, and `generated_lifecycle_terms` with `spec_widths` given by the test from the known bounds of the prefixed sequence, its reference and the inherited text (the production width provider covers only categorical and faker, `_mem_estimate_schema.py:231`, so the production entry leaves this fixture unpriced, as on main) | (a) streams; (b) `GenerationBudgetExceeded` before any row is written, context None; (d) both preflight peaks and the one `GeneratedTerms.peak_bytes` field rise by exactly the hand-computed `inherit_index_bytes` sum over the two pairs; (c) exactly one `inherit_index:members.id` and one `inherit_index:members.code` reservation, sized by `inherit_index_bytes`, taken before `members`' first batch, held through the child, released at teardown | skip the reservation (c red); drop the preflight term (b and d red); drop the lifecycle term (d red) |
| I5 memory model | `tracemalloc` over a `ParentRows` of 200,000 parent rows, one key and two value columns, with `index()` built; a second run where every value is 4,095 ASCII characters plus one astral character (the bounded worst case). Both runs measure after a child has probed and emitted every parent value through `table_batches`, with the registry still live | `inherit_index_bytes` >= measured in both runs, and <= 2x measured in the first; figures in the slice report | halve `_ROW_OF_ENTRY_BYTES`; price text by UTF-8 payload instead of `4 * payload` (astral run red); drop the UTF-8 cache charge (astral run red) |
| I6 admission | One case per row of the section 3.4 table | each decline reason; self-inherit stays legacy and equals the oracle | admit `inherit_from_own_table` |
| I7 audit and existing tests | `test_inherit.py:425` expects cross-table admission (streamed) and its oracle becomes `_generate_tables_from_config`; audit inherit cell to CORE (compute `NO_SELECTION`), `"inherit"` in the no-event kinds of `_f0_witness.py`; fr0 admitted set gains `inherit`; the new sentry passes | all green | revert the matrix row |

## 9. Failure modes

| Id | Failure | Class | Guard | Test |
|---|---|---|---|---|
| F1 | Conditioned stream reads parent rows by absolute index, so batch 2 onward uses wrong parents | wrong values | local `parent_values` | U1 |
| F2 | Mask seed taken from the pinned digest while legacy reads the file | wrong values | `null_seed_digests` | U2 |
| F3 | Unseen-parent counts differ (reset or double count across batches) | wrong warning | one `FallbackTally` per column | U4 |
| F4 | A long freetext column's fidelity sample is not priced | out of memory | `fidelity_cell_bytes` | U6 |
| F5 | Missing or repeated parent key gives null or a value instead of the refusal | wrong values, lost refusal | shared build and probe; sentry | I2 |
| F6 | Child value from a cast or decimal parent differs from legacy | wrong values | tap reads the Arrow array | I3 |
| F7 | Index memory over budget is found after rows are written | function break | preflight term and reservation | I4 |
| F8 | Child declared before parent reads an empty index | wrong values | `generation_order` puts the parent first | I1 |
| F9 | `via` declared after the inherit column streams with no sibling | function break | `inherit_via_not_earlier` | I6 |
| F10 | A refusal leaks a key or value | leak | codes plus table and column names only | I2 |
| F11 | Inherited child typed from admission where legacy infers `null` or a narrower decimal | wrong schema | child type from `legacy_type_is_fixed` or `pa.infer_type` over the tapped values | I3 (d-h) |
| F12 | Index of astral text, or its cached UTF-8 copies, over its reservation | out of memory | `(4 + 1) * payload` per text cell | I5 |
| F13 | Lifecycle estimate misses the index or the text sample on a plan it can price | out of memory under an estimate-sized host | shared totals read by both estimators | U6, I4 (d) |

## 10. Slices

| Slice | Files | Size | Depends on |
|---|---|---|---|
| **S3a-2 STATISTICAL-REST** (byte identical) | `_admission.py` (+15); `statistical/_stream.py` (conditioned path, `StatisticalTableEnd`, +70); `statistical/_sample.py` (`FallbackTally`, +15); `_statistical_column.py` (`emit_unseen_parents`, +10 / -6); `_column_streams.py` (mask wrap, `table_end`, +8); `_streamed.py` (table end moved, -10); `_fidelity_gate.py` (`fidelity_cell_bytes`, +12); `stream/_preflight.py` (+4); `_bounds.py` (net 0); `CODEMAP.md`; `changelog.d/gsa-s3a2-statistical-rest.md`; tests U1 to U7 (+260); audit and fr0 edits (+20) | about 480 | S3a-1 merged |
| **S3b INHERIT-STREAM** (byte identical, refusals included) | `relational/_parent_lookup.py` (split, +20); `relational/_inherit_stream.py` (new, +120); `relational/__init__.py` (+3); `_admission.py` (+35); `_column_streams.py` (+10); `stream/_batches.py` (tap, +8); `_streamed.py` (registry, reservations, +15); `stream/_preflight.py` (+12); `config/_generate_options.py` (+1); `CODEMAP.md`; `changelog.d/gsa-s3b-inherit-stream.md`; tests I1 to I7 and the sentry (+280); audit, fr0 and `test_inherit.py` edits (+25) | about 610 | S3a-1 merged. Builds in parallel with S3a-2; the second to merge rebases (shared files `_admission.py`, `_column_streams.py`, `_streamed.py`, `stream/_preflight.py`) |

Public names added: `FallbackTally`, `emit_unseen_parents`, `StatisticalTableEnd`, `fidelity_cell_bytes`, `ColumnAdmission.scored_cell_bytes`, `legacy_type_is_fixed`, `inherit_index_total`, `InheritStream.arrow_type`, `build_parent_index`, `probe_parent_index`, `ParentRows`, `ParentRowsRegistry`, `InheritStream`, `inherit_index_bytes`. A build well past these sizes stops and explains before review.

Re-anchor note for S4a (planned in the parent plan, not re-planned here): its code registry must cover every decline string on its base, including the S3a-1 reasons (`statistical_*`, `reference_statistical_root`), the S2b provider reasons, and the S3a-2 and S3b reasons above. Its A9 enumerates the `decline(...)` call sites of `_admission.py` on that base rather than a hand list.

Test depth: T0 per edit; T1 impact selection per commit (generation, statistical, relational, parity audit, sentries); T2 on the exact head with this plan's mutations. Full-suite trigger hit in both slices: shared test tooling (`tests/parity/_f0_witness.py`, `_f_audit_matrix.py`, `_f_audit_cells.py`). One full suite per slice head, or one on the stack top if they ride one merge train. Tests run only through `~/bin/vm-run`, per `TEST-RUNBOOK.md`.

## 11. Frozen contracts and compatibility

No output bytes change. No refusal code is added or changed. Visible changes, each on a CHANGELOG line: `statistical` text, bool, masked and conditioned columns and cross-table `inherit` take the streamed lane; the streamed fidelity record scores the first 100,000 rows (already stated by S3a-1); within one table, warnings from different columns may come in a different order than legacy, except that unseen-parent records still come before the fidelity record. `SEED_PROTOCOL_VERSION` does not move. No pin, cap, ratchet or allowlist is raised.

## 12. Pre-mortem

- S3a-1 changes shape again before it merges (it is being fixed now). Both slices branch from its merged head and re-read the cited lines; the design depends on S3a-1 only for `StatisticalStream`, `FidelitySample` and the fidelity reservation.
- `_bounds.py` at 597 lines: both slices keep it at net 0 (section 7).
- The `same_batch` flag on `inherit.via` changes which columns stay on the Arrow path. A `via` column that was a pooled faker on the Arrow path now takes the list path: same bytes, a small speed cost, measured in the S3b report.
- A plan with many inherit children of a large parent holds the parent rows to the end of the run (V2-LOG 5). Priced, so a budgeted run refuses rather than running out of memory.

## 13. Owner questions

1. Pre-existing, found in plan review R2: a streamed column whose legacy type is inferred from its values (a `reference` or `categorical` without `output_type`) declares its type before any value exists, so when it emits only nulls, zero rows, or a `Decimal` whose inferred precision is narrower than the declared one, its own schema field can differ from legacy (`null` or `decimal128(3,2)` against the declared type). This is on the merged S1b and S2a lanes, with or without `inherit`. Recommended answer: treat it as a V1 parity fix in its own small slice on the merged lanes (declare `null` for a zero-row table; decline `reference` to a declared decimal without its own `output_type`; decline an inferred-type column at `null_probability >= 1.0`), sized by the oracle cases in S3b's I3. Partial masks that null every row of a tiny table go to V2-LOG 9. S3b does not wait for it.

Closed: The S3 plan's "OWNER call: mask seed" is closed by section 2.1: the stream matches legacy (option a), which changes no bytes, so it is a technical choice taken on the recommended answer. Options b and c are recorded in V2-LOG 1.

## V2-LOG

1. Freeze the null-mask seed of a `statistical` column at compile time (S3 plan option c), so a snapshot file replaced or deleted after compile no longer changes the mask or fails the run. Changes legacy bytes; owner call when picked up.
2. Stream `statistical` columns with no `cell_format` (old snapshots) by declaring the type from the spec kind.
3. Stream a `reference` whose root is `statistical` (S3a-1 decline `reference_statistical_root`).
4. Stream the generate-type `categorical` with `condition_on`, reusing `FallbackTally` and the sibling path.
5. Free the inherit index after the last child that reads it (parent plan V2-LOG 10).
6. Price unbounded text columns on unbudgeted runs by a declared or fitted width instead of payload 0 (applies to `lookup`, `provider`, `statistical` and `inherit` copies of them).
7. Error order when a child table has both an earlier failing column and a bad inherit key: legacy raises in column order, the stream may raise the inherit refusal at stream open first.
8. Carry fitted statistical specs and column widths into the public lifecycle estimate (`_lifecycle_generate.py:68`), so a plan with `statistical`, prefixed `sequence` or `reference` text gets a number instead of none. Unpriced today on main.
9. A tiny table whose partial mask happens to null every row of a value-inferred column: legacy types it `null`, the streamed lane declares its admitted type (owner question 1).
