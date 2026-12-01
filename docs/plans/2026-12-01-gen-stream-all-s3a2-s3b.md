Status: plan

# GEN-STREAM-ALL S3a-2 and S3b: the rest of `statistical`, and `inherit`, on the streamed lane, with one type rule (GSA-TYPE-FIX)

Row: GEN-STREAM-ALL (CLI `docs/roadmap/groups/generate.md` line 22, V1 fast path, owner 2026-11-22). Engine only.
Parent plans: `GEN-STREAM-ALL.md` rev 6e (devloop `plans/`, sections 2, 3.3, 3.7, 3A, A7, A8, A13, A17, owner answers Q1 to Q7) and `GEN-STREAM-ALL--S3.md` (S3a-1, with its "Orchestrator ruling after Codex final check D2"). This plan turns the "LATER" sections 9 (S3a-2) and 10 (S3b) of the S3 plan into buildable slices. It does not re-plan merged or planned work.

Read at engine `origin/main` 0c55a5b7c and at the S3a-1 head 99792ec17 plus its uncommitted review fixes (worktree `wt-gsa-s3a1`, 2026-12-01). Line numbers marked "S3a-1" are on that head and move when it merges; the builder re-reads them on the merged head. Planner ran no code. Rev 4 also read S3a-1 at 2afc4ee8a (`_admission.py`, `_streamed.py`) and main `synthesize.py`, `window.py`, `_pinned_execute.py`, `_statistical_column.py`, `CHANGELOG.md` (2026-10-18 entry).

Rules consulted: `/home/cam/dev-rules/00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `feature-dev.md`, `testing.md` (Test depth), `proportionality.md`, `reuse-first.md`, `architecture.md`, `cross-cutting-concerns.md`, `performance.md`, `api-and-compatibility.md`, `scope-discipline.md`, `workspace-and-vcs.md`; vault `orchestrator-loop.md` "Planning" and "Review scope and round cap"; engine `CLAUDE.md`, `CODEMAP.md` "Where Things Go".

Risk: R2 for all three slices. S3a-2 and S3b are byte identical to legacy; S3a-2 adds a run-level counter and a memory term, and S3b adds a run-level index under the byte budget on an FK shape. GSA-TYPE-FIX changes the Arrow type the whole-table routes give a column in three named cases (section 1A), which is a pre-GA `Breaking:` line and needs the owner's yes (section 13). Plan review: Codex (review-low) reached its 2-round cap on Rev 3. Rev 4 is the redesign the cap calls for; it gets one confirm pass limited to sections 1A, 3.4, 8 (GSA-TYPE-FIX and I3) and 13. Code gate per slice: Codex; Dennis as well for S3b (budget and FK shape) and GSA-TYPE-FIX (output contract).

## Review history

- Rev 1, 2026-12-01: first draft.
- Rev 2, 2026-12-01: Codex R1 (NO-GO, 7 V1 findings) fixed in place: inherit type rule for value-inferred parents (3.4, I3), Python-string storage bound for the index (3.2, I5), costs carried into the public lifecycle estimate (2.6, 3.5), U4 counts corrected and a same-run case added, I3 and I4 witnesses replaced, U1, U2 and I1 assertions matched to the route contracts.
- Rev 3, 2026-12-01: Codex R2 (NO-GO, 5 V1 findings) fixed in place, round cap reached: inherit child type computed at run time by legacy's own inference over the tapped parent values (3.4a, replaces the static decline); public estimate scope stated (2.6, 3.5); index charges the cached UTF-8 copy (3.2, I5); I3, I4, U1 and U6 witnesses adjusted; a pre-existing schema question on value-inferred streamed columns raised as owner question 1.
- Rev 4, 2026-12-01: advisor redesign after the round cap. R1 and R2 kept finding new inputs for one class: the stream declares a column's Arrow type before any value exists, and the whole-table route infers it from the values. Rev 4 stops listing inputs and gives both routes one type rule (section 1A), built as a small slice on the merged lanes, GSA-TYPE-FIX. Section 3.4a (run-time inference over the tapped parent values, `legacy_type_is_fixed`, `InheritStream.arrow_type`) is deleted: the inherited child takes its parent's admitted type, as the parent plan's A8 says. I3 becomes a whole-schema oracle check. Owner question 1 is replaced by the yes or no that GSA-TYPE-FIX needs. Sections 2, 3.1 to 3.3 and 3.5 are unchanged from Rev 3.
- Rev 5, 2026-12-01: Codex scoped check of Rev 4 (all six earlier V1 findings addressed; NO-GO on four new points in the changed text), fixed in place and limited to those points: the fourth `arrow_table` caller, the aggregate post-pass (1A, 3D, section 6, T5, T6, F15); the pinned route takes numeric typing from the saved plan (1A, T5, F16, section 12); the owner-no fallback also declines a reference chain to a declared decimal (section 13); T1 and T3 sharpened so their named mutations cannot survive.

## 0. What is left in the row, and what this plan covers

| Slice | State on 2026-12-01 | Where planned |
|---|---|---|
| S1a, S1b-A, S1b-B0, S1b-B, S2a | merged (#813, #865, #869, #878, #870) | parent plan |
| S2b provider | merging (#877) | parent plan |
| S3a-1 fixed-width statistical | built, in review (`feat/gsa-s3a-1`) | S3 plan |
| S1b-C pool rule | not built | parent plan sections 3.4 and 5; passed. Not re-planned |
| S4a coded declines | not built | parent plan sections 3.6 and 5; passed. Not re-planned (one re-anchor note in section 10) |
| **GSA-TYPE-FIX** one type rule for the stream and the whole-table routes | not planned (found in plan review R2) | **this plan**, section 1A |
| **S3a-2** masked, categorical, conditioned and freetext `statistical` | not planned (S3 plan section 9 is a sketch) | **this plan** |
| **S3b** `inherit` | not planned (S3 plan section 10 is a sketch) | **this plan** |

The roadmap row text ("S1b, S2 and S4 left") is stale; the table above is the true state. The roadmap owner fixes the row at close-out.

Work queue for the next 3 days, one writer per worktree: GSA-TYPE-FIX builds now from `origin/main` (it does not wait for S3a-1). S3a-2 and S3b build in parallel (two worktrees, both branched from the S3a-1 merged head). Merge order: GSA-TYPE-FIX, then S3a-2 and S3b one at a time. S1b-C builds in parallel any time; S4a starts after S3b merges.

## 1. Pinned guarantee and non-goals

After the three slices (item 3 needs GSA-TYPE-FIX for plans that also hold older kinds, section 1A):

1. A `statistical` column with a pinned spec and a `cell_format` streams for every spec kind the sampler has (`numeric`, `datetime`, `categorical`, `freetext`), with or without a column `null_probability`. A `categorical` spec with `condition_on` streams when its parent is declared earlier in the same table and is itself admitted.
2. An `inherit` column whose `via` and `column` resolve to a parent table in the plan (not its own table) streams. The join is the legacy join: a null foreign key gives null, a missing parent key raises `runtime.parent_lookup_key_missing`, a repeated parent key raises `runtime.parent_lookup_key_not_unique`.
3. Output bytes, Arrow schema, null positions, refusal codes and refusal text equal `synthesize._generate_tables_from_config` for the same plan and seed, at any batch size, resident and sink. This includes a snapshot file replaced or deleted after compile (section 2.1).
4. Warnings equal legacy in code, text and detail: the unseen-parent record (`generation_condition_parent_unseen`) over all rows, and the fidelity record over the first `min(rows, 100,000)` rows (owner Q2, as in S3a-1). Within one table the unseen-parent records come before the fidelity record, as in legacy.
5. Every structure added is priced before it is filled: the text fidelity sample in both preflight peaks and in `GeneratedTerms`; the inherit index in both preflight peaks and as a run-level ledger reservation taken before the parent's first row.
6. Under a byte budget: `statistical` still refuses `generation_column_unbounded` (unchanged). `inherit` is bounded by its parent column's bound (`_bounds.py:224-235`, already on main), so a fully bounded inherit plan streams under a budget, and an index over the budget refuses with `GenerationBudgetExceeded` before any row is written.

Non-goals (stay legacy with a coded decline, or out of scope):

- `statistical` with no `cell_format` (`statistical_type_inferred`), no pinned spec, or a spec-less caller (S3a-1 declines, unchanged).
- A `categorical` spec whose value table is empty, so `cell_format_arrow_type` gives `null` (`statistical_untyped`).
- `reference` to a column whose root is `statistical` (S3a-1 declines `statistical_dependent` at 2afc4ee8a, unchanged).
- The generate-type `categorical` with `condition_on` (`categorical_condition_on`, unchanged; V2-LOG 4).
- `inherit` from its own table (`inherit_from_own_table`).
- Freezing the null-mask seed at compile time (V2-LOG 1). A user-visible bytes change is not in this row.
- Payload bounds for `statistical` (parent plan V2-LOG 8).
- Freeing the inherit index after its last child (parent plan V2-LOG 10).

## 1A. One type rule for both routes (GSA-TYPE-FIX)

### The class

`classify_plan` fixes each admitted column's Arrow type from the config before any value is drawn (`_admission.py` module docstring; `admit`, S3a-1 `:286-296`). The whole-table builder `arrow_table` (`_statistical_column.py:102-141` on main) types a column by a fixed rule in four cases only (a declared `output_type`, an `inherit` copy, a provider-rooted text column, a `statistical` column with a `cell_format`). Every other column goes to `pa.table` as Python values, and Arrow infers the type. Inference gives `null` for a zero-row table and for a column whose values are all None (a mask of 1.0, a partial mask on a small table, null anchors, an empty parent pool). It gives a `Decimal` column the precision of its values (`decimal128(3,2)` for `1.50`) where the stream declares `decimal128(38,2)`.

The two rules disagree only on those inputs, and every slice that admits a new kind moves whole plans from one rule to the other. Each review round found another input. The S3 plan's D2 finding 1, this plan's R1 finding 1 and R2 findings 3 and 4, the S2a lookup checks `lookup_empty_table` and `lookup_all_null_output`, and S3a-1's `statistical_dependent` are all this class. Three of the four fixed branches in `arrow_table` were added one at a time for it.

The declared type is already the product contract for a plan that runs the unified core. The 2026-10-18 CHANGELOG entry says "an all-null column and a zero-row table generated through the unified core now declare an Arrow `string` type instead of the previously inferred `null` type". The parent plan's A8 says an all-null and a decimal parent keep the parent's type, and its mutation "infer the type from values" must be red. So the stream is right, and the inference that is left on the whole-table routes is the defect.

### The rule

A generate column's Arrow type is a function of the config and the run's pinned inputs, never of the drawn values, on every route. One place computes it: `classify_plan`, as `ColumnAdmission.arrow_type` of a column that is itself admitted. Every route reads that value.

- Stream: unchanged. `admit` is the only place an eligible `ColumnAdmission` is built, so an admitted column always has a type fixed by config or by kind.
- Whole-table builders: `arrow_table` gets one required keyword, `declared_types: Mapping[str, pa.DataType]`, the admitted types of that table's columns. Branch order: a declared `output_type` (the cast, unchanged), then `declared_types`, then the existing `parent_types`, `text_columns` and spec branches, then inference. A column in `declared_types` is built with `pa.array(values, type=declared_types[name])`.
- Every production caller of `arrow_table` passes the keyword. On main 0c55a5b7c there are four, found by a search of `src/decoy_engine/` for `arrow_table(`: `synthesize.py:223`, `window.py:340`, `_pinned_execute.py:257` and the per-parent aggregate post-pass, `relational/_aggregate.py:206`. The builder repeats the search on its base and covers every caller it finds; T6 enforces it. The keyword is required, so a new caller cannot forget it.
- The first three get the mapping from one helper in `_admission.py`: `admitted_types(config, *, provider_snapshot, lookup_lists, statistical_specs, numeric=None) -> dict[str, dict[str, pa.DataType]]`. It calls `classify_plan` and keeps the columns with `eligible` true. `_run_admitted` classifies with the same arguments, so both routes read one answer.
- The aggregate post-pass rebuilds one `derived_aggregate` column. That kind is declined, so it has no admitted type. Its two branches stay as they are: the operation-derived `dtype` builds the column directly, and a declared `output_type` goes through `arrow_table`, which applies the cast. That call passes `declared_types={}`. It is the one named exemption in T6's allowlist (size 1, a ratchet), with this reason.
- Pinned route: the saved plan is the source of truth, not a second run of `numeric_plan`. `execute_pinned` rebuilds its tables without the relationships that made compile keep a column as text, so `numeric_plan` on the rebuilt config can call a text sequence `int64`. `classify_plan` and `admitted_types` therefore take `numeric: Mapping[tuple[str, str], pa.DataType] | None`. `None` (every other caller) computes `numeric_plan` as today. The pinned route passes the mapping it already builds from `plan.numeric_types` (`_pinned_execute.py:229`), and `classify_plan` then uses it in place of `numeric_plan`. An empty mapping is authoritative: a plan saved before the field existed has no numeric column, so every `sequence` and `faker` column is text. A `reference` takes its parent's admitted type, so the saved decision carries through reference chains with no extra code.

Inference stays only for a column the admission does not type (`formula`, `derived`, a custom faker, a mixed-type categorical, and the like). Such a column keeps every plan it is in on the whole-table route, so no second route exists that could disagree with it.

Why not a decline. The first design target for Rev 4 was to decline every column whose whole-table type is value-inferred. Read against the code, that costs too much:

- `output_type` has no text form, and `reference` takes no `output_type` (`config/_generate_type_checks.py:243-257`). A nullable text or foreign-key column could never be admitted.
- Eligibility is whole-plan. One such column in a 20-row table moves a 100M-row plan off the bounded lane.
- It reverses the 2026-10-18 line for zero-row and all-null plans, so it needs the owner's yes as well.

The decline is kept as the fallback if the owner says no (section 13).

### What changes

For a plan that already runs the unified core: nothing. For a plan on the whole-table route (a plan with a declined column), an admitted column changes type in exactly these cases. No value changes.

1. A zero-row table: `null` becomes the declared type.
2. A column whose values are all None: `null` becomes the declared type.
3. A `reference` (through any chain) to a column with `output_type: decimal(n)`: the inferred precision becomes the parent's declared `decimal128(38, n)`, so a foreign key has the type of the key it copies.

A golden or test cell that moves for any other reason is a stop. The builder reports it and does not re-freeze it.

Consumers of the changed type: the output sinks, and the mixed generate-then-mask route with its pandas echo (`tests/parity/test_phase_f_fr0_mixed_stitch.py`). Both already receive the declared type from plans on the unified core.

### What it removes

- Section 3.4a of Rev 3 and its names.
- Rev 3's owner question 1 and its three proposed declines.
- After it merges, `lookup_empty_table`, `lookup_all_null_output` (S2a) and `statistical_dependent` (S3a-1) guard nothing. GSA-TYPE-FIX leaves them in place: they are safe, and removing them admits new shapes. V2-LOG 9 records the removal.

### Guarantee

After GSA-TYPE-FIX, for every kind whose `ADMISSION_MATRIX` row is true, the streamed schema, the `_generate_tables_from_config` schema, the windowed-read schema and the pinned schema of the same plan are equal, zero rows and all-null columns included. S3a-2 and S3b need this for guarantee 3 on plans that also hold older kinds. Without it, a newly admitted kind would still change `null` to the declared type on an all-null column of an older kind in the same plan.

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
| else | admit with the parent value column's admitted `arrow_type` (memoized `classify` for the parent, cycle guard as `classify_reference`) |

The child's type is known at admission, like every other streamed column, so the writer schema of the child table is built the usual way. It equals legacy by section 1A: after GSA-TYPE-FIX the parent's field in the whole-table route has the parent's admitted type, and `inherit_types` (`_inherit.py:99-110`) copies that field's type to the child. A zero-row parent, a parent masked at 1.0, a partial mask that nulls every row, a `windowed_date` parent with null anchors, and a decimal reference all give the same type on both routes with no decline and no run-time inference. The same holds for the `via` column's own field.

S3b adds no type logic of its own. It does not merge before GSA-TYPE-FIX (section 10).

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
| 4 | Route parity and silent fallback | streamed against legacy for the newly admitted shapes; the Arrow type of every admitted column on every route | `ADMISSION_MATRIX` and the decline tables in 2.2 and 3.4 are the one gate; one type per column from `classify_plan`, read by the stream and by `arrow_table` (section 1A) | U1, U3, I1, I3, I6, T1 to T4 | delete `inherit_via_not_earlier`, I6 red; drop the `declared_types` branch of `arrow_table`, T1 red |
| 5 | Referential integrity | inherit values, refusals | the shared build and probe; parent collected from the emitted Arrow values | I1, I2, I3 | tap the pre-cast list, I3 red |
| 6 | Untrusted producer | pinned specs, snapshot files | N/A: compile already validates specs; the mask reads the file through the existing `for_column` rule, as legacy | U2 | |
| 7 | Check then use | snapshot file between compile and run | values seed from the pinned digest; the mask follows legacy (section 2.1, V2-LOG 1) | U2 | seed the mask from the pinned digest, U2 (i) red |
| 8 | Weak tests | tiny batches where per-batch and whole-column agree by chance | batches `{1, 7, 500, 4096}`, unseen keys repeated across batches, 1,200 keys past the cap, child declared first | U1, U4, I1 | reset the tally per batch, U4 red at batch 7 |
| 9 | Refactor drift | `fallback_counts` and `lookup_parent_values` split; table-end move | legacy callers keep their signatures; legacy tests unchanged; oracle is the legacy route | U4, I2, existing `test_inherit.py` | change the legacy probe loop, existing tests red |
| 10 | Frozen contract drift | output bytes, refusal codes, Arrow types | S3a-2 and S3b move no bytes, codes or seed protocol. GSA-TYPE-FIX moves the Arrow type in the three cases of section 1A, on a `Breaking:` line, with the owner's yes (section 11) | U1, I1, T3, T7 | type a column the admission declines, T3 red |

## 3D. Enumerations

### Exit paths

- Normal end of a table: `StatisticalTableEnd.finish` emits warnings, then the stage reservations release (`_streamed.py`, S3a-1 lines 391-417).
- Refusal at child stream open (`key_not_unique`, mask file deleted): raised before the first batch; sink `OutputPublish` aborts, run reservations release on teardown.
- Refusal mid-table (`key_missing`, `relational/_parent_lookup.py:100-114`): raised from the batch; same abort path.
- Budget refusal at the `inherit_index:` reservation or at preflight: `GenerationBudgetExceeded`, no row written.

### Routes

- Streamed: `run_generation` in `_streamed.py`, when `classify_plan` admits every column.
- Legacy: `synthesize._generate_tables_from_config` (`synthesize.py:150-240`), the oracle and the route for every decline.
- Pinned: `execute_pinned` (`_pinned_execute.py`), never reaches `run_generation`. S3a-2 and S3b do not touch it. GSA-TYPE-FIX passes it `declared_types`, computed with the plan's saved numeric decisions (section 1A).
- Aggregate post-pass: `relational/_aggregate.py:206`, a fourth `arrow_table` caller, for a `derived_aggregate` column with an `output_type`. GSA-TYPE-FIX passes it `declared_types={}` (section 1A).
- Windowed read: `generate_rows` (`window.py`). S3a-2 and S3b do not touch it. GSA-TYPE-FIX passes it `declared_types`.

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
| A column's Arrow type on the whole-table routes | `classify_plan`, `ColumnAdmission.arrow_type` | `_admission.py` (already the stream's source) |

## 4. Design notes

- Principles: one place per fact (the join rule in `_parent_lookup.py`; the mask seed rule in `null_seed_digests`; the unseen-parent count in `FallbackTally` and its text in `emit_unseen_parents`; the fidelity cell price in `fidelity_cell_bytes`; the index price in `inherit_index_bytes`). Single responsibility: the statistical table-end work moves out of `_streamed.py` into `StatisticalTableEnd`, so a later scored kind does not edit the run loop.
- GSA-TYPE-FIX adds no structure. It removes a second source for one fact: a column's Arrow type had two owners (the admission for the stream, Arrow's inference for the whole-table routes), and now has one (`ColumnAdmission.arrow_type`). The pattern is the one `arrow_table` already follows for `output_type`, `inherit`, provider text and `statistical` columns, made general.
- Pattern followed: S3a-1 `StatisticalStream` and `FidelitySample`; `WindowedDateStream` for a sibling-reading stream; `KeyPool` with its `parent_key_pool:` reservation for a run-level collector.
- House style: `table_end` and the registry are typed objects, not flags. No flag argument switches behavior.
- No new user-facing refusal code. New decline reasons are internal strings until S4a registers them.

## 5. Established solutions

Search run 2026-12-01: web search for streaming hash-join build-side memory (found DuckDB, "Saving Private Hash Join", Kuiper, Gross, Boncz, Muehleisen, VLDB 2025, https://duckdb.org/library/saving-private-hash-join-vldb/) and for SDV HMA parent-to-child propagation (https://docs.sdv.dev/sdv/multi-table-data/modeling/hmasynthesizer, no streaming mode documented); in-codebase search of `generation/` for `value_key`, `sibling_input`, `fallback_counts`, `null_seed_digests`.

- `inherit` is a build and probe hash join with the parent as the build side (Graefe 1993; Garcia-Molina, Ullman, Widom sec. 15.5, already cited in `_parent_lookup.py`). DuckDB reserves the build side's hash table from a memory manager before probing; this plan does the same with the existing ledger (`inherit_index:` reservation). Spilling the build side (DuckDB's external join) is not needed at V1 sizes: the legacy route already holds the whole parent table, and the index holds less (the key and the inherited columns only).
- Counter-based seeding per absolute row (`col_seed + start + i`) is the seekable-RNG pattern the sampler already uses; the prefix-stable `numpy` `Generator.random` mask is proven by the existing `NullMaskedStream` parity tests.
- Bounded distinct counting: the existing `DISTINCT_PARENT_CAP` set, carried across batches. No sketch (HyperLogLog), because the output must equal the legacy exact-then-capped count.
- Prefix sample for fidelity: owner Q2 (first 100,000 rows), not a reservoir sample, because the score must equal legacy on the same rows.
- One declared schema instead of per-batch inference (GSA-TYPE-FIX). In-codebase search 2026-12-01 of `generation/` for `pa.table(`, `pa.array(`, `infer_type`, `text_columns`, `parent_types`: `arrow_table` is the only builder that infers, and four fixed branches were added to it one case at a time. pyarrow's streamed writers follow the same rule: `RecordBatchStreamWriter` and `ParquetWriter` take one schema at open and every batch must match it (https://arrow.apache.org/docs/python/ipc.html, https://arrow.apache.org/docs/python/parquet.html; cited from the API, no web search was run for Rev 4). The whole-table route is brought to that rule. No new pattern is invented.

Custom code that remains: the stream classes and the registry. No library covers them.

## 6. Choke points

| Rule | Enforced at | Guard | Mutation that turns it red |
|---|---|---|---|
| One parent join | `build_parent_index` and `probe_parent_index`, called by `lookup_parent_values` and `InheritStream` | new `tests/sentry/generation/test_parent_join_choke_point.py`: an AST walk of `src/decoy_engine/` finds `PARENT_LOOKUP_KEY_MISSING` and `PARENT_LOOKUP_KEY_NOT_UNIQUE` only in `relational/_parent_lookup.py` (seeded-bypass check per `cross-cutting-concerns.md`); plus I2 | a dict join in `InheritStream` that raises the missing code (sentry red); one that gives null for a missing key (I2 red) |
| One null-mask seed rule | `null_seed_digests`, called by `_generate_column` and the statistical stream branch | U2 replaced-file case | build the stream mask ctx with `statistical_content_digests(spec)` |
| One unseen-parent count | `FallbackTally`, under `fallback_counts` and the stream | U4 | the stream calls `fallback_counts` per batch and adds the results |
| Parent rows are the emitted Arrow values | the tap in `table_batches` reads `arr.to_pylist()` | I3 decimal and cast cases | tap the pre-cast `values` list |
| Every new structure is priced before use | `_Plan` terms and the run reservations | U6, I4 | drop the term from `resident_peak`; skip the `inherit_index:` reservation |
| One Arrow type per admitted column, on every route (section 1A) | `admit` in `classify_plan` is the only builder of an eligible `ColumnAdmission`; `arrow_table` takes `declared_types` as a required keyword, filled by `admitted_types` | T1 walks `ADMISSION_MATRIX` (every kind whose row is true must have a fixture, or the test fails) and compares the schema of all four routes with a literal type; T6, in `tests/sentry/generation/test_declared_type_choke_point.py`, is an AST walk of all of `src/decoy_engine/` (with imports and aliases of `arrow_table` resolved) that finds `ColumnAdmission(` with a true `eligible` only inside `admit`, and requires every `arrow_table(` call to pass `declared_types`. The value must come from `admitted_types`, except at the sites in the sentry's allowlist, which holds one entry (`relational/_aggregate.py`, reason in section 1A) and may only shrink. Seeded-bypass check per `cross-cutting-concerns.md` | drop the `declared_types` branch (T1 red on the zero-row and all-null cells); build an eligible `ColumnAdmission` in a `classify_*` branch (T6 red); pass `declared_types={}` at a caller that is not in the allowlist (the T1 cells of that route and T6 red); add a fifth `arrow_table(` call without the keyword (T6 red) |

## 7. Placement

| New file | Directory | CODEMAP "Where Things Go" line | Sits beside |
|---|---|---|---|
| `_inherit_stream.py` | `src/decoy_engine/generation/relational/` | Generation: "parent/child shapes (... the one parent-row lookup, the `inherit` copy ...) in `generation/relational/`" | `_inherit.py`, `_parent_lookup.py` (package goes from 6 entries to 7) |
| `test_parent_join_choke_point.py` | `tests/sentry/generation/` | CODEMAP line 186, sentries for generation choke points | `test_pooled_read_choke_point.py` |
| `test_statistical_stream_rest.py` | `tests/unit/generation/statistical/` | unit tests mirror `src/` | S3a-1 `test_statistical_stream.py` |
| `test_inherit_stream.py` | `tests/unit/generation/relational/` | unit tests mirror `src/` | `test_inherit.py` |
| `test_declared_types_routes.py` | `tests/unit/generation/` | unit tests mirror `src/` | `test_fr0_admission.py`, `test_cell_format_routes.py` |
| `test_declared_type_choke_point.py` | `tests/sentry/generation/` | CODEMAP line 186, sentries for generation choke points | `test_pooled_read_choke_point.py` |

No module is added to `generation/` top level or to `generation/statistical/` (S3a-2 extends S3a-1's `_stream.py`; GSA-TYPE-FIX adds no source file). CODEMAP: GSA-TYPE-FIX adds the type rule to the generation line and its sentry to line 186; S3b adds `_inherit_stream.py` to the generation and `relational` lines and the sentry to line 186; S3a-2 adds `FallbackTally` and `StatisticalTableEnd` to the `statistical/` line.

File sizes (cap 600, no cap raised): `_bounds.py` 597 (S3a-1), no net growth in either slice. `_streamed.py` about 545 on S3a-1: S3a-2 about -10, S3b about +15. `_column_streams.py` about 519: S3a-2 +8, S3b +10. `_admission.py` about 440: S3a-2 +15, S3b +35. `statistical/_sample.py` 540: +15. GSA-TYPE-FIX on main: `synthesize.py` is at 599, so its 2 added lines are paid by moving one helper out (named in the slice report); `_admission.py` 372: +20; `_statistical_column.py` 261: +5; `window.py` 385: +3; `_pinned_execute.py` 264: +5; `relational/_aggregate.py`: +1. A slice that would pass 590 in any file moves a helper out first and says so in its report.

## 8. Acceptance tests (written first)

Baseline rule for every streamed test (S3a-1 rule): first assert `result.mode == "streamed"`, `result.reason == "eligible"`, `result.declines == ()`; read the committed sink output; the oracle is `synthesize._generate_tables_from_config(config, **kwargs)` called directly, never `generate_tables`. "Equal" means schema plus `to_pylist()`. Batch sizes `{1, 7, 500, 4096}` unless stated. Mutations run on the slice's final head; the report records the head.

### GSA-TYPE-FIX

The tests go in first and are shown red on the slice base (`origin/main`) for the cells marked "red on base". "All routes" means: the committed streamed output, `_generate_tables_from_config` called directly, `generate_rows` over the whole table where the table is Class A, and the pinned run (helpers in `tests/unit/generation/_cf_routes_support.py`).

| Id | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| T1 type matrix | One fixture column per kind whose `ADMISSION_MATRIX` row is true on the head under test, taken from a table keyed by kind. The test fails when a true kind has no fixture. Each fixture states its literal Arrow type. Cells per kind: (a) a zero-row table; (b) `null_probability: 1.0` over 50 rows; (c) plain, 50 rows. Named cells: a `windowed_date` whose anchor is masked at 1.0; a zero-row child with a `reference` to a zero-row parent; a `reference` masked at 1.0 to a populated parent; a one-row `lookup` over a pinned typed Parquet list (integer values) at `null_probability: 0.5`, with a seed that nulls the row and one that does not | the plan streams (the baseline rule below); on all routes the field has the fixture's literal type and the values are equal. The pinned comparison runs only for a kind pinned compile supports: `_pinned_compile.py:62` refuses `lookup` and `faker` (and `inherit`, when S3b adds its fixture), and for those the cell asserts that refusal instead. A kind that declines a cell today (`lookup` declines (a) and (b)) asserts its decline reason and oracle equality instead. The one-row lookup cell is `int64` on the streamed and whole-table routes for both seeds. Red on base: (a), (b), the named cells and the nulling seed of the lookup cell, where the oracle gives `null` | drop the `declared_types` branch of `arrow_table`; call `admitted_types` without `lookup_lists` (the one-row lookup cell red for the nulling seed: the admission declines the column, the mapping loses it, and Arrow infers `null`) |
| T2 decimal reference | Table A: a column with `output_type: decimal(2)` that emits `1.50`. Table B: a `reference` to it | B's field is `decimal128(38, 2)` on all routes, and the values are equal. Red on base: the oracle gives `decimal128(3, 2)` | type B by `pa.infer_type` |
| T3 whole-table plan | T1 cells (a) and (b) with one `formula` column added, so the plan declines `family_declined:formula` | the route is legacy; `admitted_types` for the table does not contain the `formula` column's name (asserted on the mapping itself, because a declined column has `arrow_type=None` and `pa.array(values, type=None)` would still infer); each admitted column has its literal declared type; the `formula` column has the same type as on the base head (asserted as a literal); every value equals the base head. For the `lookup` cells (a) and (b), also assert the column's own declines, `lookup_empty_table` and `lookup_all_null_output`, on its `ColumnAdmission`, and that its name is absent from the mapping too | put a declined column in the mapping `admitted_types` returns (the absence assertion red) |
| T4 chance all-null | A one-row table with a string `categorical` at `null_probability: 0.5`, two seeds: one nulls the row, one does not | `string` on all routes for both seeds. Red on base for the nulling seed | infer when every value is None |
| T5 existing contracts | `tests/parity/test_phase_f_fr0_mixed_stitch.py`, `tests/unit/generation/test_cell_format_routes.py`, the `NOTHING` and `AMOUNT` cases of `tests/unit/generation/relational/test_inherit.py`, `tests/unit/generation/stream/test_lookup_stream.py`; the aggregate witness `test_aggregate.py::test_at12_an_output_type_on_the_aggregate_is_applied_to_the_filled_values` (`tests/unit/generation/relational/test_aggregate.py:162`); the pinned witnesses in `tests/unit/generation/test_pinned_numeric_parity.py`: `test_four_routes_agree_on_dtype_and_values` (`:67`, a plain sequence paired with a categorical text key, kept as text) and `test_old_v1_plan_dict_without_the_field_still_loads_and_runs_as_text` (`:109`) | all green. An assertion in them changes only where it pins `null` or an inferred decimal precision for an admitted column of a whole-table plan (case 1, 2 or 3); each such edit is listed under T7. No assertion about a plan on the unified core changes, and no assertion in the aggregate or pinned witnesses changes | leave the keyword out of the aggregate call (the aggregate witness red with `TypeError`); let the pinned route call `admitted_types` with `numeric=None` (the relationship witness red: the sequence is drawn as text and typed `int64`); treat an empty saved mapping as "not given" (the old-plan witness red) |
| T6 sentry | `tests/sentry/generation/test_declared_type_choke_point.py` (section 6) | green on all four callers; the allowlist holds exactly one site; the seeded bypass is shown red in the slice report | build an eligible `ColumnAdmission` outside `admit`; call `arrow_table` without `declared_types`; pass a literal mapping at a site that is not in the allowlist |
| T7 moved cells | The full suite on the slice head | the slice report lists every golden or test cell whose expected Arrow type moved, each tagged with case 1, 2 or 3 of section 1A. A cell that fits no case is a stop | none |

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
| I3 types | Reuse the `test_inherit.py:230-250` fixtures: `JOINED` (categorical ISO text with `output_type: date`), `AMOUNT` (`decimal(2)`), `NOTHING` (all-null with `output_type: int`). Add, each compared to the oracle on the WHOLE schema of every table: (d) a categorical string parent without `output_type` at `null_probability: 1.0`; (e) a one-row parent with `null_probability: 0.5`, seeds chosen so one run nulls the row and one does not; (f) a zero-row parent with a zero-row child; (g) a parent `windowed_date` whose anchor is all null; (h) three tables: A `decimal(2)` emitting `1.50`, B a `reference` to it, C inheriting B's reference through B's key; (i) a populated parent and a child whose `via` reference is masked at 1.0 | (a-c) child schema equals the parent's, output equals the oracle, and the collected `ParentRows` cell for `JOINED` is a `datetime.date`, not a `str`; (d-i) the plan streams, every field of every table equals the oracle's, and the inherited field has this literal type: `string` for d, e (both seeds), f and g; `decimal128(38, 2)` for h (A, B and C); the parent value's type for i, whose `via` field has the parent key's type | tap the pre-cast list (the `date` cell assertion red); type the child by `pa.infer_type` over the tapped values (d, f, g and h red; this is the parent plan's A8 mutation e) |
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
| F11 | An admitted column, or an inherited child, has one type when streamed and another on a whole-table route (zero rows, all null, an inferred decimal) | wrong schema | one type per column from `classify_plan`, read by every route (section 1A) | T1, T2, T4, I3 (d-i) |
| F12 | Index of astral text, or its cached UTF-8 copies, over its reservation | out of memory | `(4 + 1) * payload` per text cell | I5 |
| F13 | Lifecycle estimate misses the index or the text sample on a plan it can price | out of memory under an estimate-sized host | shared totals read by both estimators | U6, I4 (d) |
| F14 | A whole-table column's values do not convert to its declared type, or a type moves outside the three cases of section 1A | function break, wrong schema | the full suite on the GSA-TYPE-FIX head; the stop rule of section 1A | T5, T7 |
| F15 | A whole-table caller classifies with other inputs than the stream (no lookup lists, no specs), or a caller of `arrow_table` is missed, so the routes read different types or the call fails | wrong schema, function break | one helper, `admitted_types`; `declared_types` is a required keyword; T6 walks every caller | T1, T5 (aggregate witness), T6 |
| F16 | The pinned route recomputes numeric typing on tables rebuilt without their relationships and types a text column `int64` | function break | the saved `plan.numeric_types` is passed as `numeric`; an empty mapping is authoritative | T5 (both pinned witnesses) |

## 10. Slices

| Slice | Files | Size | Depends on |
|---|---|---|---|
| **GSA-TYPE-FIX** (one type rule; the Arrow type moves in the three cases of section 1A, no value moves) | `_admission.py` (`admitted_types`, the `numeric` keyword, +20); `_statistical_column.py` (`arrow_table` keyword and branch, +5); `synthesize.py` (+2, paid by one helper moved out); `window.py` (+3); `_pinned_execute.py` (+5); `relational/_aggregate.py` (+1); `CODEMAP.md`; `changelog.d/gsa-type-fix.md` (a `Breaking:` line); tests T1 to T4 and T6 (+185); edits under T5 and T7 (about +20, the count is not known before the full suite) | about 240 | `origin/main` only. Does not wait for S3a-1; whichever of the two merges second rebases (`_admission.py`, `_statistical_column.py`). Merge needs the owner's yes (section 13) |
| **S3a-2 STATISTICAL-REST** (byte identical) | `_admission.py` (+15); `statistical/_stream.py` (conditioned path, `StatisticalTableEnd`, +70); `statistical/_sample.py` (`FallbackTally`, +15); `_statistical_column.py` (`emit_unseen_parents`, +10 / -6); `_column_streams.py` (mask wrap, `table_end`, +8); `_streamed.py` (table end moved, -10); `_fidelity_gate.py` (`fidelity_cell_bytes`, +12); `stream/_preflight.py` (+4); `_bounds.py` (net 0); `CODEMAP.md`; `changelog.d/gsa-s3a2-statistical-rest.md`; tests U1 to U7 (+260); audit and fr0 edits (+20) | about 480 | S3a-1 merged. Builds without GSA-TYPE-FIX (a `statistical` column with a `cell_format` already has one type on both routes) but merges after it, so guarantee 3 holds for the older kinds in the same plan; it adds its `statistical` fixtures to T1 |
| **S3b INHERIT-STREAM** (byte identical, refusals included) | `relational/_parent_lookup.py` (split, +20); `relational/_inherit_stream.py` (new, +110); `relational/__init__.py` (+3); `_admission.py` (+35); `_column_streams.py` (+10); `stream/_batches.py` (tap, +8); `_streamed.py` (registry, reservations, +12); `stream/_preflight.py` (+12); `config/_generate_options.py` (+1); `CODEMAP.md`; `changelog.d/gsa-s3b-inherit-stream.md`; tests I1 to I7 and the sentry (+270); audit, fr0 and `test_inherit.py` edits (+25) | about 590 | S3a-1 merged, and GSA-TYPE-FIX merged (hard: I3 d to i are red without it; the builder rebases onto it before the gate). Builds in parallel with S3a-2; the second to merge rebases (shared files `_admission.py`, `_column_streams.py`, `_streamed.py`, `stream/_preflight.py`). It adds an `inherit` fixture to T1 |

Public names added: GSA-TYPE-FIX `admitted_types`, the `declared_types` keyword of `arrow_table` and the `numeric` keyword of `classify_plan`; S3a-2 `FallbackTally`, `emit_unseen_parents`, `StatisticalTableEnd`, `fidelity_cell_bytes`, `ColumnAdmission.scored_cell_bytes`; S3b `inherit_index_total`, `build_parent_index`, `probe_parent_index`, `ParentRows`, `ParentRowsRegistry`, `InheritStream`, `inherit_index_bytes`. Rev 4 removes `legacy_type_is_fixed` and `InheritStream.arrow_type`. A build well past these sizes stops and explains before review.

The same exposure exists on the slices in flight that this plan does not re-plan: S2b (#877) and S3a-1 each move plans to the unified core, and an all-null or zero-row column of an older kind in such a plan changes from `null` to its declared type. GSA-TYPE-FIX closes it for them as well; neither needs a change.

Re-anchor note for S4a (planned in the parent plan, not re-planned here): its code registry must cover every decline string on its base, including the S3a-1 reasons (`statistical_*`, `statistical_dependent`), the S2b provider reasons, and the S3a-2 and S3b reasons above. Its A9 enumerates the `decline(...)` call sites of `_admission.py` on that base rather than a hand list.

Test depth: T0 per edit; T1 impact selection per commit (generation, statistical, relational, parity audit, sentries); T2 on the exact head with this plan's mutations. Full-suite trigger hit in all three slices: shared test tooling (`tests/parity/_f0_witness.py`, `_f_audit_matrix.py`, `_f_audit_cells.py`) for S3a-2 and S3b; serialization and a frozen contract (the emitted Arrow type) for GSA-TYPE-FIX. One full suite per slice head, or one on the stack top if they ride one merge train. Tests run only through `~/bin/vm-run`, per `TEST-RUNBOOK.md`.

## 11. Frozen contracts and compatibility

S3a-2 and S3b: no output bytes change. No refusal code is added or changed. Visible changes, each on a CHANGELOG line: `statistical` text, bool, masked and conditioned columns and cross-table `inherit` take the streamed lane; the streamed fidelity record scores the first 100,000 rows (already stated by S3a-1); within one table, warnings from different columns may come in a different order than legacy, except that unseen-parent records still come before the fidelity record. `SEED_PROTOCOL_VERSION` does not move. No pin, cap, ratchet or allowlist is raised.

GSA-TYPE-FIX: one pre-GA `Breaking:` line. On a plan that does not run the unified core, a column of a streamable kind now has its declared Arrow type where it used to have an inferred one: a zero-row table and an all-null column give the declared type instead of `null`, and a `reference` to a `decimal(n)` column gives `decimal128(38, n)` instead of the precision of its values. This extends the 2026-10-18 rule from the unified core to every route. No value, null position, refusal or seed moves, and `SEED_PROTOCOL_VERSION` does not move. Goldens that pin one of the three cases are re-frozen and listed (T7).

## 12. Pre-mortem

- S3a-1 changes shape again before it merges (it is being fixed now). S3a-2 and S3b branch from its merged head and re-read the cited lines; the design depends on S3a-1 only for `StatisticalStream`, `FidelitySample` and the fidelity reservation.
- `_bounds.py` at 597 lines: S3a-2 and S3b keep it at net 0 (section 7).
- The `same_batch` flag on `inherit.via` changes which columns stay on the Arrow path. A `via` column that was a pooled faker on the Arrow path now takes the list path: same bytes, a small speed cost, measured in the S3b report.
- A plan with many inherit children of a large parent holds the parent rows to the end of the run (V2-LOG 5). Priced, so a budgeted run refuses rather than running out of memory.
- GSA-TYPE-FIX, pinned route: the saved plan is the source of truth for numeric typing (section 1A, F16). The same could hold for any other compile-time decision that pinned execution does not rebuild. If `admitted_types` with the saved `numeric` mapping still gives a type that differs from the resident run for any T1 cell pinned compile supports, the builder stops and reports; it does not add a second type table for the pinned route.
- GSA-TYPE-FIX, import order: `synthesize.py` imports `_admission.py`, which imports `synthesize` inside `faker_is_built_in` at call time. The builder keeps that import lazy.
- GSA-TYPE-FIX, a legacy-only shape of a streamable kind draws values its declared type cannot hold: the full suite shows it as a conversion error (F14). The builder reports the shape; the fix is that the admission stops typing it, not a cast.
- The owner says no to GSA-TYPE-FIX: section 13 gives the fallback. S3a-2 and S3b do not change, because both read the type from `admit` either way.

## 13. Owner questions

1. GSA-TYPE-FIX changes an output contract, so it needs a yes: may the whole-table routes type a column of a streamable kind by its declared type, as the unified core has since 2026-10-18? The change is the three cases of section 1A, on one `Breaking:` line, pre-GA. Recommended answer: yes. It makes a column's type independent of the route, it keeps every plan on the bounded lane, and it removes the class that failed two review rounds here and one on the S3 plan. The build can start on the recommended answer; the merge waits for the yes.

   If the answer is no, the same slice name carries the fallback instead: `admit` declines `type_value_inferred` for a column that has no `output_type`, is not typed by one of `arrow_table`'s fixed branches, and either is not certain to hold a value (its table has zero rows, or its `null_probability` or an input's is above 0) or is a `reference` whose chain ends at a column with a declared decimal type. The decimal rule is needed because a populated, unmasked reference to `1.50` is certain to hold a value and still infers `decimal128(3, 2)` where the stream declares `decimal128(38, 2)`; `reference` takes no `output_type`, so every such chain declines. T1 to T4 then assert the decline and oracle equality. T2 and I3 (h) stay as the witnesses of the decimal rule: both assert the decline and that the legacy output equals the oracle. Cost: every plan with a nullable text or foreign-key column, a zero-row table, or a reference to a decimal column leaves the bounded lane, and zero-row and all-null plans go back to `null` (the 2026-10-18 line is reversed for them). S3b's I1 (a foreign key at `null_probability: 0.1`) would then run on legacy.

Closed: The S3 plan's "OWNER call: mask seed" is closed by section 2.1: the stream matches legacy (option a), which changes no bytes, so it is a technical choice taken on the recommended answer. Options b and c are recorded in V2-LOG 1.

## V2-LOG

1. Freeze the null-mask seed of a `statistical` column at compile time (S3 plan option c), so a snapshot file replaced or deleted after compile no longer changes the mask or fails the run. Changes legacy bytes; owner call when picked up.
2. Stream `statistical` columns with no `cell_format` (old snapshots) by declaring the type from the spec kind.
3. Stream a `reference` whose root is `statistical` (S3a-1 decline `statistical_dependent`).
4. Stream the generate-type `categorical` with `condition_on`, reusing `FallbackTally` and the sibling path.
5. Free the inherit index after the last child that reads it (parent plan V2-LOG 10).
6. Price unbounded text columns on unbudgeted runs by a declared or fitted width instead of payload 0 (applies to `lookup`, `provider`, `statistical` and `inherit` copies of them).
7. Error order when a child table has both an earlier failing column and a bad inherit key: legacy raises in column order, the stream may raise the inherit refusal at stream open first.
8. Carry fitted statistical specs and column widths into the public lifecycle estimate (`_lifecycle_generate.py:68`), so a plan with `statistical`, prefixed `sequence` or `reference` text gets a number instead of none. Unpriced today on main.
9. After GSA-TYPE-FIX, remove the declines that only guarded the inferred type: `lookup_empty_table` and `lookup_all_null_output` (S2a), and `statistical_dependent` (S3a-1; this is item 3). Each removal admits new shapes, so each needs its own parity cells.
10. Fold `parent_types`, `text_columns` and the spec branch of `arrow_table` into `declared_types` once every kind they cover is admitted, so the builder has one typed branch and one inferred branch.
