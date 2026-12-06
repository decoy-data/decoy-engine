Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `testing.md` (test depth, full-suite triggers, merge trains), `proportionality.md`, `scope-discipline.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`, `refactoring.md`; engine `CLAUDE.md` (module size: aim 600, hard max 700, census entry above 600) and `CODEMAP.md` ("Where Things Go"). Related plans read: revision 4 of this plan (`origin/plan/gen-per-column` `9f80a5b3f`) and the GEN-STREAM-ALL master plan on the same branch.

Status: plan (revision 8, 2026-12-06; anchored on engine main `7d411754a`; advisor revision after Codex round 2 reached the review cap; C1, S0a and S0b are GO; next: one scoped Codex confirm of S0c, S1 and S2a)

# GEN-PER-COLUMN: each generate column takes its own route, and a simple declined column no longer sends the plan to the legacy loop

Owner: Cam. Author: plan author (Fable). Dates: 2026-11-22, revision 4 2026-11-25, revisions 5 to 8 2026-12-06. Roadmap row: GEN-PER-COLUMN (group generate, 1.0), from the V1 fast-path audit (vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`) and the owner direction of 2026-11-22: every kind runs its fastest path by default, each column runs its own path, output stays deterministic per seed.

Anchors: a path with no prefix is in this repository (decoy-engine), and paths that start with `generation/`, `config/`, `reasons/`, `execution/` or `transforms/` are under `src/decoy_engine/`. `CLI:` is the decoy CLI repo. Every `path:line` below was read at engine `origin/main` `7d411754a` (tag `v0.28.11` plus later merges) and CLI `origin/main` `7f7a4120` (pins `decoy-engine==0.28.11`). Line counts are `wc -l`, the count `tests/sentry/layout/_layout.py:93-96` uses. The builder of each slice rechecks the lines it edits on its own base and records that base in the PR.

Risk: R2 for the row. Each slice has its own level in section 6. No key material, no vault, no mask path. Plan review: Dennis round 1 and Codex round 2 are done; revision 7 is the advisor revision and gets one scoped Codex confirm. Code gate: Codex and Dennis for R2 slices, Codex for R1 slices.

## 0. What revision 5 changes, and why

Revision 4 was written against PR #813 and a GEN-STREAM-ALL (GSA) plan that had not been built. GSA and GEN-VECTOR-STREAMS are now closed (CLI #525). The code that landed differs from what revision 4 assumed in five ways, and each one changes the plan. Revision 4's guarantee about values, its tests V3 to V11 and its mutations are kept where the code still fits them. Test and mutation names keep their revision 4 numbers so earlier reviews can be mapped.

| # | What main has | What revision 4 assumed | Change in revision 5 |
|---|---|---|---|
| D1 | 50 `gen_legacy_*` route codes are registered (`reasons/route/_generation.py`, 315 lines, `since="1.39.0"`), shipped in tagged releases, and read by the engine reader (`generation/stream/_route_report.py:64-67`) and the CLI mirror (`CLI:src/decoy/cli/run/_render.py:102-127`) | GSA S4 registers a handful of codes and this row renames them to `gen_whole_column_*` before they ship | No rename and no tombstones. The codes keep their names. Their summary text is corrected once, in the last slice. Renaming 50 shipped codes is not a V1 blocker |
| D2 | Admission is already per column. GSA S2 landed as per-column declines (`lookup_empty_table`, `lookup_all_null_output`, `statistical_dependent` and the others, `generation/_admission.py:421-494`). The legacy loop types every admitted column from `admitted_types` (`generation/_admission.py:560-584`, read at `generation/synthesize.py:156-162`; engine #903) | GSA S2 keeps a whole-plan schema check that this row must split into `unproven_fields` | Section 4.1 of revision 4 (`unproven_fields`, the GSA S2 cell table, V15, M10, M16, M17) is removed. Nothing replaces it: a declined column is held, an admitted column streams, and the type rule is the one #903 shipped |
| D3 | A held column's Arrow type is inferred from its values (`admitted_types` leaves a declined column out, `generation/_admission.py:570-571`). A streamed reader needs its input's type before the first batch (`generation/_admission.py:394-397`, `:414-419`, `:461-465`, `:488-490`) | A reader of a held column can stream | Kept for V1: a column that reads a held column is held too. The four existing propagation codes stay (`reference_parent_ineligible`, `windowed_date_anchor_ineligible`, `inherit_parent_ineligible`, `statistical_condition_ineligible`). The cost is one more held column, never the plan. Lifting it needs a late-typing design and is logged as a 1.x follow-up (section 13) |
| D4 | Six files are at the 600-line goal: `generation/_streamed.py` 600, `generation/synthesize.py` 598, `generation/_column_streams.py` 596, `generation/_bounds.py` 595, `generation/_admission.py` 594 and `reasons/runtime/_part3.py` 595. None has a census entry. `generation/` holds 25 direct modules, the fan-out limit (`tests/sentry/layout/test_package_fanout.py:25`) | Budgets of 301 to 592 lines with room to grow | Two move-only slices (S0a, S0b) come first. Every later slice keeps each of the six files at or under 600. No census entry, no fan-out entry and no raised limit is planned. If a builder cannot hold that, the slice stops and the question goes to the owner (section 14, Q2) |
| D5 | The run record already exists: `quality_metrics["generation_route"]` holds `{route, declines}` (`generation/stream/_route_report.py:44-54`, written at `execution/_pipeline_generate_mask.py:375-376`), and the CLI shows it (CLI #522, `CLI:src/decoy/cli/run/_render.py:130-138`) | A new `columns` list replaces `declines` | The block keeps its two keys. `declines` now also lists the held columns of a run on the streamed core. One reader rule changes (section 4, Fields). No new evidence key |

The pass-1 design is also simpler than in revision 4. The legacy loop runs a table's columns in declared order (`generation/synthesize.py:180-217`), then one post-fill pass (`:220-222`). So pass 1 is that same loop over fewer columns. Revision 4's Kahn ordering, `generation_column_cycle` and `generation_duplicate_column` are dropped.

### Changes in revision 7 (advisor revision after Codex round 2 on `190ee200d`)

Codex round 2 was NO-GO on S0a, S1, S2a, S2b, S3, S4 and S5, and GO on C1 and S0b. The review cap is reached. Each round found a new case of the same class: a held column that another part of the run reads through a path the plan did not list. Revision 7 stops listing cases. It admits a plan to per-column routes only through an explicit list of simple held columns. Every other plan runs `_run_legacy` exactly as on main. Where an earlier part of this document (D3, D4, the reuse inventory) differs from sections 3 to 14, sections 3 to 14 apply.

What changes:

1. **Scope.** 1.0 ships per-column routes for the admission list in section 4. S2b, S3, S4 and S5 move to 1.x (section 13). The legacy route stays. Owner question GPC-SCOPE replaces GPC-S4-SCOPE (section 14).
2. **No resolver dependence.** A held function gets the same `generated` mapping the legacy loop gives it: every earlier column of its table, in declared order. `ReadGuard`, the read closure, the self-key rule and the code `generation_undeclared_read` are removed.
3. **The assembler is not resumed part-way.** The streamed columns of a table with held columns run through `table_batches` as they do today. The held columns are added to the finished batches. The `held` feed of revision 6 is removed.
4. **No new refusal.** If the held stage does not fit the ceiling, the plan runs `_run_legacy` as on main. The memory floor and the job estimate are not edited.
5. **Admission is not edited.** `classify_plan`, `ColumnAdmission` and `admitted_types` keep their code. `ColumnAdmission.route` is dropped.
6. **Byte equality is checked against main.** A new test-only slice S0c records IPC digests on `7d411754a` before any slice changes code.
7. **S0a is one move, not three.** `_admission.py` and `_bounds.py` are not edited by this row, so their moves are dropped.

How each Codex round 2 V1 is closed:

| # | Finding | Closed by |
|---|---|---|
| 1 | `StageContext` omits `enforce_widths`, `layout_bytes`, `tables`, `referenced`, `_pg`; two `READER_FILES` entries fail | The field list is the closures' free variables, computed from the code and listed in section 5 (25 names, the five included). One progress channel object is shared by both scopes. `READER_FILES` is not edited: `_streamed.py` is not in it, and the two other moves are dropped |
| 2 | The resolver misses `reference_table` and `reference_column`; a held `inherit.via` streams its reader | A held `reference` or `inherit` is not on the admission list, so its plan stays legacy. "Is a held column read elsewhere" uses the key walk (`key_column_set`) and the resolver together. No dependency plan is built from the resolver |
| 3 | Nested keys in `KeyPool`; fitted fan-outs dropped | A held column that is a reference key, and any held `reference`, keep the plan legacy. Moved to 1.x |
| 4 | The post-fill guard has no write path | A table with a `formula` with `references` keeps the plan legacy. The held functions write to a `dict` subclass |
| 5 | Held statistical columns skip the fidelity sample | No statistical decline is on the list, and a table with a `statistical` column is not admitted |
| 6 | The floor can refuse a fitting job; the index pricer omits held parent values; Arrow type loss | The floor is main's rule, unedited. Under a ceiling a plan that does not fit the held stage runs legacy. Held parent values (S2b) move to 1.x |
| 7 | V6 shares its oracle; a typed `derived` parent changes a child's schema | Digests from `7d411754a` (S0c), including a zero-row table. S3 moves to 1.x and admission is not edited, so no column's type rule changes |
| 8 | A child needs the deferred parent's values before the fold | S4 moves to 1.x. A plan with a per-parent aggregate stays legacy |

Revision 6 (Dennis round 1) folded six findings. Those that still apply are kept: V6 asserts, the sentry lists are named, V3a limits test edits to patch targets and import paths.

### Changes in revision 8 (Codex confirm of revision 7 at `8bcbd4ee8`)

S0a is GO. S0c, S1 and S2a were NO-GO with six V1 findings. Each hard case goes to the legacy route through the admission list. No slice is added or dropped. S0a, S0b and C1 are not changed.

| # | Finding | Closed by |
|---|---|---|
| 1 | A custom Faker with `unique: true` passes the list, because admission returns `gen_legacy_unique` before the built-in check | Rule B: a held `faker` column must pass `faker_is_built_in` with the run's provider snapshot. V1 covers a custom name and an override of a built-in name |
| 2 | On the base, a declined plan runs `_run_legacy` without the sink, so there is no sink file to read back | V6 hashes `result.tables` whenever the result carries tables, with or without a sink. It reads the sink back only when the result streamed |
| 3 | An all-held table gets zero-row batches | New rule F: a table with a held column has at least one admitted column. An all-held table keeps the plan legacy. The held slices also take their offsets from the layout sizes |
| 4 | Held Faker output skips the declared-width check | The held stage runs `check_width` on each typed held Faker column under the same condition as the streamed columns, before the table is emitted. Test V7c, mutation M25 |
| 5 | A `unique_together` pair is two `reference` columns, and the `statistical` fixture with a held sibling fails rule E | `gen_legacy_unique_pair` leaves `HELD_CODES` (seven codes). Both fixtures are legacy controls. V6 holds an expected route per fixture. V4 uses reachable cases |
| 6 | S0b's `table_column_values` passes the columns it iterates as `siblings` | S2a adds one keyword, `siblings`, to the helper, with the iterated columns as its default, so the legacy caller is unchanged. The builder rechecks the helper at S0b's merged SHA |

Also changed: a digest that differs between the Mac and the Dell is no longer dropped. The builder stops and reports.

### Merged-state check (2026-12-06)

- Engine: no GEN-PER-COLUMN slice is merged or open (`gh pr list --state all --search "gen-per-column"`, and the file lists of the open PRs). The prerequisites are all merged: GSA S1a #813, S1b #865 #869 #878 #971, S2 #870 #877, S3 #900 #917, the type fix #903, S4 #950 #960; GEN-VECTOR-STREAMS #848 #952 #959; GEN-PROVIDERS E2 #778; GEN-NONFAKER-DRAWS #775 #951 #965.
- CLI: the generation route is on the run card and in `--json` (CLI #522, 2026-12-05). No GEN-PER-COLUMN slice is merged or open.
- Open engine PRs that touch files named here: none in `generation/_streamed.py`, `_admission.py`, `_bounds.py`, `_column_streams.py`, `synthesize.py` or `generation/stream/`. PR #790 (stale) touches `generation/pool/__init__.py`. PRs #691 and #684 touch `reasons/runtime/_part3.py`, which this row does not edit.

## 1. Frame

Evidence, all at `7d411754a`:

- `run_generation` classifies the plan once (`generation/_streamed.py:310-315`). If any column declines, the whole plan goes to `_run_legacy` (`:323-335`, `:535-600`), which calls `_generate_tables_from_config` (`generation/synthesize.py:109-244`). Every column of every table then runs resident in the per-row loop, a sink run becomes a resident run, and the result reason is `legacy:<first decline code>` (`_streamed.py:594`).
- One `derived` column (row-local, no RNG: `generation/_synthesize_derived.py:35`) in a 10M-row plan therefore puts every pooled Faker column on the legacy loop. The same holds for `unique: true` (`_admission.py:506-508`), a `unique_together` member (`:509-510`), `formula`, `grouped_series`, `group_key`, `derived_aggregate` (`:511-512`, matrix rows `:103-117`), `categorical` with `condition_on` (`:515-517`), a `reference` with per-parent bounds or a fitted fan-out (`:373-376`), a tree over the table's own rows (`:390-391`), a `windowed_date` with `anchor_via` (`:403-404`) and each lookup, provider, inherit and statistical decline.
- The legacy loop is already the oracle for admitted columns. `tests/unit/generation/test_declared_types_routes.py` compares the streamed output with `_generate_tables_from_config`, and engine #971 moved the legacy Faker draw onto the same pool. So a column that moves from the legacy loop to its stream is expected to keep its bytes. Test V6 asserts this per kind.
- Legacy functions read three things: earlier columns of the same table (`data`, `synthesize.py:174`, passed as `generated` at `:190-209`), finished parent tables (`pools`, `:166`, `:242`), and per-table caches (`bundles` `:175`, the `unique_together` hand-off `pending` `:178-188`).
- The column input graph has one resolver, `iter_generate_input_refs` (`config/_generate_relational/__init__.py:543-580`). It does not list a self-reference tree's read of its own key (`reference_column` has no `ref_kind`, `config/_generate_options.py:311-325`; the read is in `self_reference`, `generation/relational/_self_reference.py:70`).
- The streamed assembler hands each stream the sibling batches drawn earlier in the same batch (`generation/stream/_batches.py:94`, `:108`, `:113`; `draw_batch` at `generation/_column_streams.py:383-390`). The set of columns kept as Python lists for a later reader is `sibling_read_names` (`_batches.py:52-54`), which knows the `same_batch` options only (`generation/stream/_siblings.py`).
- A per-parent `derived_aggregate` is filled after every table is finished (`with_aggregates`, `generation/relational/_aggregate.py:80-102`, called at `synthesize.py:244`). It reads the finished child table and the finished parent table (`_aggregate.py:105-155`). With a sink the streamed core keeps neither.
- Parent data that children read is already collected while the parent streams, in two forms: `KeyPool` for reference keys (`_column_streams.py:130-151`, sealed at `_streamed.py:510-511`) and `ParentRowsRegistry` taps for `inherit` (`generation/relational/_inherit_stream.py:167`, fed at `_batches.py:121-125`).

## 2. Established solutions

Search run for revision 4 (2026-11-22), unchanged: Spark Catalyst and Polars expression planning; SQL window and GROUP BY execution; Dask and Spark `persist`; SDV HMA1 parent-then-child generation; pandas `groupby().sum()` on `object` dtype.

- **Per-column operators in one plan.** Spark Catalyst and Polars lower each expression to its own physical operator. A non-streamable operator is a blocking node inside the plan. It is not a reason to run the whole query in a slower engine. This plan follows that: a held column is a blocking node whose output is then fed to the streaming assembler.
- **Materialize the blocking input once.** Dask `persist` and Spark `cache` hold a column that a blocking operator needs, so it is computed once and every consumer reads the same values. Here the columns a held column reads are drawn once in pass 1 and served from memory in pass 2. No stream is drawn twice, and the two passes cannot disagree.
- **Streaming GROUP BY.** SQL engines compute `sum`, `count`, `min`, `max` and `mean` per key as one fold over the input with state O(distinct keys). The per-parent aggregate follows it. The legacy reduction is `apply_derived_aggregate` (`transforms/derived_aggregate.py:157`) on each group's `object` Series (`generation/relational/_aggregate.py:138-155`): pandas nanops with `skipna=True`. The fold must reproduce those rules per group (section 5), and a Hypothesis test compares the two (V9).
- **Parent-first generation** (SDV HMA1, already the engine's table order, `generation_order`, `synthesize.py:247-262`).

Custom code still needed in 1.0: the admission list, the held table stage and the mapping it gives a held function. The held values come from the existing legacy functions, unchanged. The streaming GROUP BY note above is background for the 1.x aggregate fold.

### Reuse inventory

- `classify_plan`, `ColumnAdmission`, `decline_code` (`generation/_admission.py:305-557`, `:126-140`, `:62-74`): the one admission. A decline now means "this column is held".
- The legacy column loop body (`synthesize.py:168-222`): moved once (S0b) and called by both the legacy route and pass 1, so the two cannot drift.
- `_generate_column` (`synthesize.py:303`), `unique_pair` and `pair_hooks` (`generation/_unique.py:149`, `:132`), `fill_referenced_formula_columns` (`generation/_referenced_formula.py:26`), `grouped_windowed_values` (`generation/_grouped_windowed_generators.py:213`), `arrow_table` (`generation/_statistical_column.py:108`), `inherit_types`: the held values and their types.
- `table_batches`, `array_columns` (`generation/stream/_batches.py:74-132`, `:57-71`): the one assembler. It gains a `keep` keyword and keeps its loop.
- `KeyPool` and `key_pools`, `ParentRowsRegistry` taps: parent data for children, used by streamed columns only in 1.0. No third collector is added.
- `_preflight` and `_Plan` (`generation/stream/_preflight.py:116-154`, `:68-87`), `legacy_table_bytes`, `table_unique_peak` (`generation/_bounds.py:309`, `:284`), `GenerationBudgetLedger`: reservations and refusals.
- `GenerationRoute`, `route_of`, `GenerationRouteBlock` (`generation/stream/_route_report.py:44-95`): the run record.
- `OutputPublish` (`execution/_chunked_output_sink.py`, used at `_streamed.py:514-523`): commit once, abort on exit, unchanged.


## 3. Guarantee and non-goals

After this row (1.0):

1. A plan runs on the streamed core, resident or with a sink, when every declined column passes the admission list (section 4). In such a plan each admitted column is drawn by its stream and each declined column is computed once per table by its legacy function (a held column).
2. Every other plan runs `_run_legacy` as on main: the same route, bytes, reason, declines and refusals.
3. Every plan's output has the bytes it has on `7d411754a`. Test V6 compares IPC digests recorded there.
4. No job that main runs is refused. The row adds no refusal on a config or on memory.
5. A held function sees the `generated` mapping the legacy loop gives it: the same keys, in the same order, with the same values.
6. Output is a function of (plan, seed): the same at any batch size, resident or with a sink, and on every rerun.
7. The run record names the route that ran, and names each held column with its registered code.

Non-goals for 1.0, moved to 1.x (section 13): a held column that another table or a streamed column reads; a held `reference` or `inherit`; `formula` with `references` beside streamed columns; statistical, lookup, provider and `determinism: fresh` declines beside streamed columns; `derived` per batch; the per-parent aggregate fold; deleting `_run_legacy`; a per-column memory floor and job estimate; writing a table with held columns before the whole table is drawn. Also out, as before: renaming the `gen_legacy_*` codes (D1), the mask lane, the pinned path (`generation/_pinned_execute.py`) and the windowed read (`generation/window.py`).

## 4. Enumerations

### The admission list

One function, `plan_needs_legacy(config, admission, provider_snapshot)`, in `generation/stream/_column_plan.py`. It returns false only when every rule below holds. A new decline code, a new kind or a new reader is not on the list, so it keeps the plan legacy until someone adds it with a test.

| Rule | Text | Source of truth |
|---|---|---|
| A | Every declined column's code is in `HELD_CODES`: `gen_legacy_unique`, `gen_legacy_formula`, `gen_legacy_derived`, `gen_legacy_grouped_series`, `gen_legacy_group_key`, `gen_legacy_derived_aggregate`, `gen_legacy_categorical_condition_on` | `ColumnAdmission.decline_code` |
| B | Every declined column's `type` is in `HELD_KINDS`: `faker`, `categorical`, `constant`, `distribution`, `formula`, `derived`, `grouped_series`, `group_key`, `derived_aggregate`. A held `faker` column also passes `faker_is_built_in(faker_type, provider_snapshot)` | the column config, `generation/_admission.py:184` |
| C | No column of the plan is a per-parent aggregate | `is_per_parent_aggregate` (`config/_generate_relational/__init__.py:337`) |
| D | No declined column is read from outside its table's held set: it is not a reference key or an inherit key or value (`key_column_set(tables)`: `reference_keys`, `inherit_values`), not a sibling that an admitted column of its table reads (`sibling_input`), and not the source of any `iter_generate_input_refs` edge of an admitted column or of a column of another table | `generation/pool/_key_columns.py:24-40`, `generation/stream/_batches.py:52-54`, the resolver |
| E | A table with a declined column has no `statistical` column and no post-fill target (no resolver edge with `phase == "post_fill"`) | the column config, the resolver |
| F | A table with a declined column has at least one admitted column | `ColumnAdmission.eligible` |

Rule A excludes every structural decline, every propagation code (`reference_parent_ineligible`, `windowed_date_anchor_ineligible`, `inherit_parent_ineligible`, `statistical_condition_ineligible`), every reference, inherit, lookup, statistical and provider decline, and `determinism_fresh`. Rule A also excludes `gen_legacy_unique_pair`: a valid `unique_together` pair is two `reference` columns (`config/_generate_unique.py:213`), so no pair can be held in 1.0. Rule B excludes a custom or overridden Faker provider with `unique: true` (admission codes it `gen_legacy_unique` before the built-in check, `_admission.py:504-508`) and `unique: true` on a `reference`, `inherit`, `lookup`, `provider`, `statistical` or `windowed_date` column. Rule D uses the key walk as well as the resolver because the resolver does not list `reference_table` and `reference_column` (`config/_generate_options.py:311-325`).

### Which plans take the legacy route, per head

| Head | The plan runs `_run_legacy` when |
|---|---|
| main, S0a, S0b, S0c, S1 | any column is declined (today's rule; S1 adds the function and no caller) |
| S2a and after | `plan_needs_legacy` is true, or the plan has held columns and its held stages do not fit the ceiling (section 5, budget) |

### Exit paths

1. Every column streams: the GSA lane, unchanged.
2. A plan with held columns that passes the list: per table with held columns, the streamed columns are drawn and kept as batches, the held columns are computed and typed, and the full batches go to the consumer.
3. Any other plan with a declined column, or a listed plan that does not fit the ceiling: `_run_legacy`, unchanged.
4. Refusals before the first draw: `GenerationUnboundedError` and the memory floor, both unchanged and both evaluated as on main.
5. A legacy function raises while a held column is computed (a `unique` column cannot reach `n` distinct values, a declared cast fails): its existing coded error. If an earlier table wrote to staging, `OutputPublish` aborts and nothing is published.
6. A held column with no declared type whose values do not convert to one Arrow type: `generation_value_type_mismatch`, raised after the `except` block closes and before that table is written.
7. A sink failure mid-table: `OutputPublish` aborts staging, as today.

### FK shapes

- A table with held columns may be a parent or a child through its streamed columns. Its streamed key is collected by `KeyPool`, its streamed `reference` and `inherit` columns read sealed parent data, and its tapped columns feed `ParentRowsRegistry`, all on today's code path.
- A held column that is a reference key, an inherit key or an inherit value: legacy (rule D).
- A held `reference` (per-parent bounds, fitted fan-out, self-reference tree, a `unique_together` member, a held parent key): legacy (rules A and B).
- A held `inherit`, a `windowed_date` with `anchor_via`, a per-parent `derived_aggregate`: legacy (rules A and C).
- Cross-table FK cycle, or a parent that is not a generate table: refused before any draw today. Unchanged.

### Fields and the run record

| Type | Field | Change | Slice |
|---|---|---|---|
| `GenerationResult` | `declines`, `decline_records` | on a streamed or resident run they list the held columns; on a legacy run every decline, as today | S2a |
| `GenerationRoute` | `route`, `declines` | `route` is the executed route. `declines` may be non-empty with `streamed` or `resident` | S2a |
| `GenerationRouteBlock` | rule at `_route_report.py:88-92` | from "`legacy` if and only if declines" to "`legacy` needs at least one decline" | S2a |
| CLI mirror | rule at `CLI:_render.py:125-126`, wording at `:130-138` | same rule change; wording per section 14, decision 2 | C1 |

No key is added to or removed from the block, so the CLI `--json` shape is unchanged. `ColumnAdmission` and `PlanAdmission` are not edited.

### Runtime code (new, one)

`generation_value_type_mismatch`, in a new `reasons/runtime/_generation.py` (about 15 lines, one import line in `reasons/runtime/__init__.py`), because `_part3.py` is at 595 lines. The registry version and its release manifest fixture (`tests/fixtures/f29/`) move by the registry's own rules in S2a.

### Output surfaces

1. **Generated bytes.** Unchanged for every plan (V6). If a digest differs, the builder stops and reports. Nothing is re-pinned without the owner's yes, a `Breaking:` line and a `docs/compatibility-contract.md` entry.
2. **Run record.** A listed plan with held columns reports `streamed` or `resident` with the held columns in `declines`. On main it reports `legacy`.
3. **Error for a mixed-type held column with no declared type.** On the streamed core it is the coded, value-free `generation_value_type_mismatch`. On the legacy route it is unchanged.
4. **Memory floor, job estimate, refusal messages.** Unchanged.

## 5. Design notes

- **Principle and the pain it addresses.** One decline anywhere forces every column into one slow loop. Admission still decides per column. The new rule decides per plan whether the two kinds of column may run side by side, and it is an allowlist because the deny-list form failed review twice. Pattern: a blocking operator inside a streaming plan (section 2).
- **Table stage and its parameter object (S0a).** `_consume_table` and `generate` (`_streamed.py:384-512`) move to `generation/stream/_table_stage.py` as module functions that take one frozen dataclass, `StageContext`, built once in `_run_admitted`. Its fields are exactly the free variables of the two closures at `7d411754a`, read from the compiled code (`co_freevars`): `admission`, `bounds`, `config`, `derive_key`, `enforce_widths`, `inputs`, `instance_default_locale`, `key_pools`, `keys`, `ledger`, `on_warning`, `parent_rows`, `policies`, `provider_snapshot`, `scored_bytes`, `seed` (read by `_consume_table`), and `batch_of`, `counts`, `index_bytes`, `layout`, `layout_bytes`, `referenced`, `stream_it`, `tables` and the progress channel `_pg` (read by `generate`; the field is named `progress`). The builder reruns the `co_freevars` walk on the base and pastes the result in the PR. `key_pools` and `counts` stay the same mutable mappings, owned by `_run_admitted`, so the seal order (`:510-512`) is unchanged. `_run_admitted` keeps `_pg` for the sink lambda and `accumulate` (`:519`, `:525`) and passes that same object in the context. The `OutputPublish` scope stays in `_streamed.py`.
- **Column plan (S1).** `plan_table_columns(table, admission) -> TableColumnPlan` in `_column_plan.py`. A frozen dataclass with `held` (the declined columns, declared order) and `kept` (the admitted columns declared before the table's last held column, declared order). `HELD_CODES`, `HELD_KINDS` and `plan_needs_legacy` are in the same module. It reads the admission, the key walk, the resolver and `faker_is_built_in`. It builds no dependency graph.
- **Held table stage (S2a), in a new `generation/stream/_held_table.py`.** For a table with held columns:
  1. Run the moved `_consume_table` over the table's admitted columns only (the table dict with `generate_columns` filtered, and the schema of those columns), with a consumer that keeps the batches. Streams, widths, collectors, taps and casts run as they do for an all-streamed table. Two edits to `_consume_table`: it selects `generated` types by column name, and it passes a `keep` mapping to `table_batches`.
  2. `table_batches` gains one keyword, `keep: dict[str, list] | None`. After `emitted[name] = values` (`_batches.py:113`) a kept column's values are appended to `keep[name]`. `array_columns` treats a kept column like a sibling-read column, so it takes the list path. These are the values the assembler already calls "legacy `generated`" (`_batches.py:93`).
  3. Call `table_column_values` (S0b) with the held columns as the columns to run, a `PrefixData` mapping, `pools={}` and the table's full column list as `siblings`. The S0b helper passes the columns it iterates as `siblings`. S2a adds one keyword, `siblings`, whose default is the iterated columns, so `_generate_tables_from_config` is unchanged. The builder reads the helper at S0b's merged SHA first and records that SHA in the PR. The `bundles` cache is owned by that one call.
  4. Type the held columns with `arrow_table` over the held values only: `declared_types={}`, `parent_types={}`, the table's `text_columns`, the held column configs as `columns`. This is what the legacy loop does for a declined column (`synthesize.py:223-231`): inference, or the declared `output_type` cast. Then, when `enforce_widths` is set, run `check_width` (`_batches.py:41`) on each typed held `faker` column that has a bound, the same condition `_consume_table` uses for streamed columns and `_run_legacy` uses after its run (`_streamed.py:581-586`). An over-width value raises `VALUE_EXCEEDS_DECLARED_BOUND` before the table is emitted.
  5. Yield one full batch per kept batch: the streamed arrays and the held slice, in declared order. The slice offsets come from the layout sizes (`lay.sizes()`), and each kept batch must have the layout's row count (asserted; rule F gives every kept batch at least one array), under the table schema (admitted fields from the admission, held fields from step 4). A zero-row table yields no batch and its schema still holds the held fields.
- **`PrefixData`, the mapping a held function reads.** A `dict` subclass. It starts with the kept columns declared before the first held column. Each time the loop stores a held column's values, it adds the kept columns declared between that column and the next held column. So when a held column runs, the mapping has the keys the legacy `data` has at that turn (`synthesize.py:174-217`), in the same insertion order, and writes work as on a `dict`. This does not use the resolver, so an option the resolver does not list cannot change a value. Test V4.
- **Value-free conversion.** PyArrow puts the offending cell in `ArrowInvalid` text. The step 4 call is wrapped once: catch `pa.ArrowInvalid`, `pa.ArrowTypeError` and `OverflowError`, keep only a flag, and after the `except` block closes raise `ExecutionError(code=reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH, message=<registry summary>)`. The message holds no name and no value, so no `SafeName` mint caller is added. A declared `output_type` keeps today's path and error (`OUTPUT_TYPE_CAST_FAILED`, `generation/kinds/_output_type.py:237-246`).
- **Budget under a ceiling.** `held_stage_bytes(table, column_plan, bounds)` in `generation/stream/_preflight.py` prices one table's held stage: the kept batches (`accumulator_bytes` over the admitted columns), the kept and held lists (`legacy_table_bytes` over those columns), `table_unique_peak`, and the typed copy of the held columns (`accumulator_bytes`). `_preflight` adds it to that table's stage term, so the run takes the largest table's stage and not the sum (`_preflight.py:146`). The live stage reserves the same amount from the same helper and releases it when the table ends. Where the all-streamed lane raises `GenerationBudgetExceeded` because neither peak fits (`_streamed.py:358-366`), a plan with held columns calls `_run_legacy`, which reserves or refuses with main's rule and message. So a job that fits on main still runs.
- **Memory floor and job estimate.** Not edited. `_refuse_if_over_memory` still runs for a plan with declines and still uses main's rule (`_bounds.py:361-389`), so it refuses exactly the plans main refuses. That rule is higher than a listed plan needs. A per-column floor is a 1.x follow-up.
- **One place per fact.** Route and code per column: `ColumnAdmission`. Which plans may mix: `plan_needs_legacy` with its two lists. What is kept: `TableColumnPlan`. The column loop: `table_column_values`. The assembler: `table_batches`.
- **House style.** `TableColumnPlan` and `StageContext` are frozen dataclasses. No flag arguments: `keep` is a mapping, and `None` is the all-streamed table.

## 6. Slices

Sizes are source lines added or moved, without tests. "Full suite" names the `testing.md` escalation trigger, or says none. Every builder brief carries the commit rule, the test depth rule and `TEST-RUNBOOK.md`; builders do not run T1.

| Slice | Repo | Risk | Size | Scope | Full suite | Starts after | Review state |
|---|---|---|---|---|---|---|---|
| C1 CARD-READER | CLI | R1 | about 40 | Unchanged from revision 6. Test V14 | the CLI full suite (the change affects what reaches `--json`; Codex round 2) | now | GO, in build |
| S0b ONE-LOOP | engine | R1 | about 60 moved | Unchanged from revision 6: `table_column_values` in `generation/stream/_whole_column.py`. Evidence V3a | none | now | GO, in build |
| S0c MAIN-DIGESTS | engine | R1 | 0 source lines; tests only | V6 and its digest file, recorded on `7d411754a`. The test passes on that commit | none | now | new |
| S0a STAGE-MOVE | engine | R1 | about 125 moved, about 40 for `StageContext` | One Move Function step: `_consume_table` and `generate` to `generation/stream/_table_stage.py` (section 5). No test file moves. Tests that patch a moved name change only the patch target: `tests/unit/generation/relational/test_inherit_stream.py:193` (patches `_streamed.make_column_stream`) and `:285` (subclasses `_streamed.ParentRowsRegistry`). The builder greps for every other site and lists each in the PR. Evidence V3a, V3a-ctx, V6 | none | now | GO |
| S1 ADMISSION-LIST | engine | R1 | about 110 | `_column_plan.py`: the two lists, `TableColumnPlan`, `plan_table_columns`, `plan_needs_legacy`. No caller in `_streamed.py` yet, so no run changes. First consumer: S2a (the proportionality exception for a planned next slice). Tests V1, V2, V12 | none | now | revised |
| S2a HELD-COLUMNS | engine | R2 | about 220 | `_held_table.py`, `PrefixData`, `keep` in `table_batches`, `held_stage_bytes`, the budget fallback, the held width check, the `siblings` keyword on `table_column_values`, the predicate call in `_streamed.py`, the run-record rule, one runtime code. Tests V3, V4, V5, V6, V7, V7b, V7c, V8c, V10, V16, V-speed. Mutations M1, M3, M4, M11, M14, M20, M21, M23, M24, M25 | yes: the reason registry with its manifest fixture, and the `generation_route` read model (serialization and frozen contract surface) | S0a, S0b, S0c, S1 | revised |

Order: S0a, S0c and S1 can start today beside C1 and S0b. S0a and S0b both add a line to one sentry list, so their combined head is checked before S2a starts. C1 merges before the engine release that carries S2a. The row closes for 1.0 when S2a and C1 are merged and released.

### Module size and fan-out

| File (lines at `7d411754a`) | Rule |
|---|---|
| `generation/_streamed.py` (600) | S0a takes about 125 lines out. S2a adds about 15 |
| `generation/synthesize.py` (598) | S0b shrinks it. No later slice adds to it |
| `generation/_admission.py` (594), `generation/_bounds.py` (595), `generation/_column_streams.py` (596), `reasons/runtime/_part3.py` (595) | No edit in this row |
| `generation/stream/_batches.py` (132), `_preflight.py` (154), `_route_report.py` (96) | Room for S2a |
| `generation/` direct modules (25, at the limit) | No new direct module. New modules go in `generation/stream/` (7 today, 11 after S2a) |

A builder who finds that a slice needs a census entry, a raised ceiling, a fan-out entry or any other allowlist or baseline row stops and reports it (section 14, Q2).

### Sentry file lists

- `tests/sentry/test_table_kind_classifier.py:22-45` (`MUST_BE_ZERO`: files that must not re-derive the table kind) lists `generation/_streamed.py` and `generation/synthesize.py`. S0a adds `generation/stream/_table_stage.py`; S0b adds `generation/stream/_whole_column.py`; S2a adds `generation/stream/_held_table.py` and S1 adds `_column_plan.py`. These are files that are checked, not files that are excused.
- `tests/sentry/defects/test_generate_option_reads.py:33` (`READER_FILES`). `generation/_streamed.py` is not in this list, so S0a adds nothing. S1 and S2a read no column option directly (`type` and `name` are declared fields; post-fill and sibling reads come from the resolver), so they add nothing. S0b's entry is S0b's own, as reviewed.
- `tests/sentry/test_physical_seam_disconnection.py:139`: no entry. The moved and new code imports nothing from `execution/physical/`.

The builder greps `tests/sentry/` for `_streamed` and reports any other fixed list.

### Docs and changelog per slice

Each engine slice adds one fragment `changelog.d/gen-per-column-<slice>.md`. A `Breaking:` first line is used in S2a only (the run record's route for listed plans). CODEMAP rows edited at the slice head: S0a and S0b (the new `generation/stream/` modules and the rows for `_streamed.py` and `synthesize.py`, `CODEMAP.md:66-75`), S2a (`_column_plan.py`, `_held_table.py`). `docs/qa/12-generation.md` rows GEN-15 to GEN-22 say "the run keeps the whole-table route"; S2a corrects the rows for the seven listed codes and leaves the others. `docs/compatibility-contract.md` gets its generation entry in S2a. S2a ships in the next engine tag after it merges. C1 needs no engine release.

## 7. Placement

`CODEMAP.md:71` places generation batch assembly in `src/decoy_engine/generation/stream/`.

| New file | Directory | Sits beside | First consumer |
|---|---|---|---|
| `_table_stage.py` (S0a) | `generation/stream/` | `_preflight.py` | `_streamed.py`, same slice |
| `_whole_column.py` (S0b) | `generation/stream/` | `_batches.py` | `synthesize.py`, same slice |
| `_column_plan.py` (S1) | `generation/stream/` | `_siblings.py` | S2a |
| `_held_table.py` (S2a) | `generation/stream/` | `_table_stage.py` | `_table_stage.py`, same slice |
| `_generation.py` (runtime code, S2a) | `reasons/runtime/` | `_part3.py` | `_held_table.py`, same slice |
| `test_route_digests.py`, `_main_digests.py` (S0c) | `tests/unit/generation/stream/` | `_vector_golden.py`, `_support.py` | the merge gate |

The S0a move must pass `tests/sentry/layout/test_import_layers.py`. `generation/stream/__init__.py` loads `_batches` lazily (`:20-29`). The new modules are imported by their full module path and add no eager import there.

## 8. Class table

| # | Class | Where it can enter | Closing structure | Test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the new conversion call | the wrapper raises the registry summary only | V8c | M11 |
| 2 | Cleanup missing on an exit path | a raise in the held stage, a sink failure | the reservation is an `ExitStack` callback of the table stage; `OutputPublish` aborts | V7 | drop the release callback (V7 ledger assertion red) |
| 3 | State and concurrency | kept and held values | run-local, owned by the table stage; no module-level cache | V5 | keep held values on a module-level dict (V5 red across two runs) |
| 4 | Route parity and silent fallback | a plan that mixes when it should not, or reports the wrong route | one predicate with two lists; unknown codes default to legacy | V1, V2, V16 | M1, M20, M21, M23 |
| 5 | Referential integrity | parent keys, inherit rows | held columns are never keys or tapped values (rule D); streamed ones use today's path | V10 | M23 |
| 6 | Untrusted producer | config expressions | N/A: no new parsing | | |
| 7 | Check then use | what a held function may read | `PrefixData` gives the legacy mapping by construction | V4 | M4 |
| 8 | Weak tests | batch sizes where both routes coincide; a shared oracle | Hypothesis partitions; digests from main | V5, V6 | M3 |
| 9 | Refactor drift | closures turned into a parameter object; the moved loop | the field list is the computed free variables; one loop, two callers | V3a, V3a-ctx, V6 | none (moves) |
| 10 | Frozen contract drift | generated bytes, the run-record rule | V6 digests, `Breaking:` line, compatibility entry | V6, V14, V16 | M20 |
| 11 | No raised caps | the files at the goal, the fan-out limit | the S0a and S0b moves; `test_module_size` and `test_package_fanout` enforce | the two sentries | none |
| 12 | No exception context | the new refusal | raised after the `except` block closes | V8c | M11 |

## 9. Acceptance tests

Each test fails before its slice unless marked as a control.

C1:

- **V14 card and mirror (CLI).** Unchanged from revision 6: a block `{route: "streamed", declines: [one registered code]}` is accepted and shown in the agreed wording; `{route: "legacy", declines: []}`, a free-text route, a bool code and an unregistered code are dropped whole. Fail-before: the first block is dropped.

S0c:

- **V6 digests from main (control on `7d411754a`, then a gate on every later slice).** `tests/unit/generation/stream/test_route_digests.py` runs `run_generation` on a fixed set of fixtures, each twice: with no sink and with a bounded sink. It compares `sha256(ipc_bytes(table))` (`tests/unit/generation/stream/_support.py:49`) per table with `_main_digests.py`. The tables come from `result.tables` whenever the result carries them, also when a sink was supplied (on the base a declined plan runs `_run_legacy`, which does not write the sink, `_streamed.py:323-335`, `:592`). The sink is read back only when the result's route is `streamed`. Both runs of a fixture compare with the same digest. Each fixture row holds its plan, its digests and `expected_route`: `core` or `legacy`. On the S0c head the route is not asserted. The digest file records the engine commit it was made on. Core fixtures: (1) for every kind `ADMISSION_MATRIX` admits except `statistical`, taken from the matrix, the fixture of `tests/unit/generation/test_declared_types_routes.py` plus one held `formula` sibling; (2) for each of the seven `HELD_CODES`, a table where the held column is first, middle and last among `sequence`, `constant` and pooled Faker columns; (3) a held column with a declared `output_type`, one with a null probability, and a float column that holds `-0.0`; (4) a zero-row table with a held column and an admitted column, and a zero-row child of a table with a held column; (5) two tables where the child has a streamed `reference` declared before a held column, and the parent has a held column that is not its key. Legacy fixtures, at least one per rule: (A) a `unique_together` pair of two `reference` columns with their parent tables, and a fitted `reference`; (B) a custom Faker provider with `unique: true`, and an override of a built-in provider name with `unique: true`; (C) a per-parent aggregate; (D) a held parent key; (E) the `statistical` fixture with a held `formula` sibling, and a `formula` with `references`; (F) a table of positive row count whose only column is a `formula`, at batch 7. A guard test fails if an admitted kind has neither a core fixture nor a named legacy fixture. `determinism: fresh` is left out because it is not reproducible. The digests must agree on the Mac node and the Dell node on the base commit, against one digest file. If a fixture differs between nodes, the builder stops and reports; no fixture is dropped.

S0a, S0b:

- **V3a moves change nothing (control).** The existing generation suites and V6 pass with no assertion changed. In S0a the only test edits are the patch targets section 6 lists and the sentry file list. S0b is as reviewed.
- **V3a-ctx context is complete (S0a).** A test asserts that the `StageContext` field names equal the 25 names of section 5, with `_pg` named `progress`. The PR shows the `co_freevars` output from the slice base that the list was checked against. A second case runs a two-table plan with a spy progress channel and asserts that the stage's `phase_start` and `phase_finish` and the consumer's `count_rows` reach the same object. Fail-before: no `StageContext`.

S1:

- **V1 admission list, one case per rule.** A base plan (`id: sequence`, `first_name: faker`, `email: faker unique: true`) gives `plan_needs_legacy` false. One edit per rule turns it true: A a `determinism: fresh` column, and a propagation decline; B `unique: true` on a `reference`, a custom Faker provider with `unique: true`, and an override of a built-in provider name with `unique: true` (both through the provider snapshot); C a per-parent `derived_aggregate`; D the held column made a reference key, an inherit value, and a `windowed_date` anchor in turn; E a `statistical` column added, and a `formula` with `references` added; F a table whose only column is a held `formula`; and a `unique_together` pair (code not on the list). A plan with no decline gives false. Fail-before: no module.
- **V2 unknown codes default to legacy.** For every code registered under `("route", "gen_legacy_*")` that is not in `HELD_CODES`, a column admission with that code gives true. The test reads the registry, so a code added later is covered without an edit. `HELD_CODES` and `HELD_KINDS` are subsets of the registry and of the config `type` literal. Fail-before: no module.
- **V12 column plan (property, Hypothesis, fixed seed).** For generated tables, `held` and `kept` are in declared order, `held` is every declined column, `kept` is every admitted column declared before the last held column, and a table with no held column has both empty. Fail-before: no module.

S2a:

- **V3 held values (parity with the same-head legacy function, for diagnosis).** For each of the seven codes, values and Arrow type of every column equal `_generate_tables_from_config` on the same plan, resident and with a sink. One more cell: a pooled Faker column and a provider column declared first, then a held `formula`. Fail-before: the plan is legacy (the test asserts the executed route).
- **V4 the mapping a held function sees.** A spy on `_generate_column` records `list(generated)` and the `siblings` argument at each held column's turn, on the legacy route and on the streamed core, for a table with a held `unique` built-in Faker column first, a held `formula` in the middle and a held `derived` last, with streamed columns between them. The two records are equal, key for key and in order, the values under each key are equal, and `siblings` is the table's full column list on both routes. A streamed column declared after the last held column is in neither record. Fail-before: the plan is legacy.
- **V5 batch invariance (property, Hypothesis, fixed seed).** Plans mixing streamed and held columns: one digest per plan across batch sizes {1, 7, 4096, rows} and irregular partitions, resident and with a sink, and on a second run in the same process. Fail-before: the plan is legacy.
- **V6 with the route asserted.** The S0c test, digests unchanged, plus: a spy on `_run_legacy` matches each fixture's `expected_route`, in both runs. For a core fixture with a sink the digest now comes from the sink read back. Fail-before: the core fixtures are legacy.
- **V7 budget.** A listed plan under a ceiling that fits the legacy reservation and not the held stage runs `_run_legacy` and gives the V6 bytes. Under a ceiling that fits neither it refuses with main's message (`_streamed.py:566-571`), before the sink opens. Under a ceiling that fits the held stage it runs on the core, the ledger peak is at most the legacy reservation, and the ledger returns to zero. A plan whose second table's held stage does not fit makes the legacy choice before the first table is drawn (zero generator entries on the core). No exception context. Fail-before: the third case reports `legacy`.
- **V7b floor (control).** For the cases of `tests/unit/generation/test_generation_floor.py` and one listed plan, `_refuse_if_over_memory` refuses at the same stubbed memory as on main. No assertion in that file changes.
- **V7c held width.** Under a ceiling, a listed plan whose held `unique` Faker column draws a value wider than its declared bound raises `VALUE_EXCEEDS_DECLARED_BOUND`, as `_run_legacy` does on main for the same plan, and nothing of that table reaches the sink. Without a ceiling the same plan runs, as on main. Fail-before: the over-width value is emitted.
- **V8c undeclared held conversion.** A held column whose values are `[1, "review-sentinel"]` with no declared type raises `generation_value_type_mismatch`. `review-sentinel` is absent from `str(exc)` and the run log. No exception context. The same values under a declared `int` raise `OUTPUT_TYPE_CAST_FAILED` as on main. Fail-before: the plan is legacy.
- **V10 FK through streamed columns.** Parent 10,001 rows with a `sequence` key and a held `unique` column; child 30,000 rows with a streamed `reference` declared before a held `formula`, and an `inherit` of a streamed parent column. Every child key is a parent key, the inherited values equal the parent's, and both tables run on the core. Fail-before: legacy.
- **V16 route truth.** For one plan per row of the section 4 route table: the executed route (a spy on `_run_legacy`) matches; `GenerationResult.route.route` and `quality_metrics["generation_route"]["route"]` equal the executed route; a legacy result has every decline; a core result lists exactly its held columns. Fail-before: a listed plan reports `legacy`.
- **V-speed (performance record, vm-run on the Mac node).** 10M rows, five pooled Faker columns and one `derived` column, to Parquet: recorded against main. No threshold blocks the slice.

## 10. Named mutations (each must turn the named test red on the slice's final head)

- **M1** `plan_needs_legacy` returns true for any held column: V16 and V6 (route) red.
- **M3** the held slice is taken from 0, not from the running offset: V5 red at batch 7.
- **M4** `PrefixData` starts with every kept column: V4 red.
- **M11** the conversion wrapper re-raises with `from exc`: V8c red.
- **M14** `held_stage_bytes` is left out of `_preflight`: V7 red.
- **M20** the result reports `legacy` for a core run with held columns: V16 red.
- **M21** a legacy result drops its declines: V16 red.
- **M23** each of rules B (the built-in Faker check), D and F is removed from `plan_needs_legacy` in turn: V1 red, and the matching V6 legacy fixture red on the route.
- **M24** the budget fallback raises in place of calling `_run_legacy`: V7 red.
- **M25** the held width check is skipped: V7c red.

Revision 6's M2, M5 to M9, M13, M18, M19 and M22 are removed with the designs they tested.

## 11. Frozen contracts and compatibility

- Generated bytes: unchanged, asserted by V6 against `7d411754a`. `SEED_PROTOCOL_VERSION` does not move.
- Route codes: unchanged names and text (D1).
- `quality_metrics["generation_route"]`: same keys. The rule "declines only with `legacy`" is relaxed in the reader (S2a) and the CLI mirror (C1). C1 merges first, because it only accepts more.
- `GenerationResult`: `declines` and `decline_records` gain a meaning on core runs (S2a). No field is removed.
- Tests that assert a `legacy` route for a listed plan change in S2a. The builder lists each in the PR body with the reason "per-column route". Known groups: `tests/unit/generation/test_fr0_admission.py`, `test_fr0_streamed_entry.py`, `test_gen_stream_s4b_route_block.py`, `tests/unit/generation/unique/test_gu_e2_routes.py`, `tests/unit/execution/pipeline/test_lifecycle_generate.py`, `tests/parity/test_phase_f_audit_no_legacy.py`. An assertion changes only where the route it names changed by design. A value or type assertion is never loosened.

## 12. Related rows

- GEN-STREAM-ALL and GEN-VECTOR-STREAMS: closed. This row builds on their streams and their run record.
- GEN-VECTOR-DRAWS and GEN-EXPR-ENGINE (1.x, `CLI:docs/roadmap/groups/generate.md`): both list this row as a prerequisite. The 1.0 part is enough for them: a kind that gets a stream changes its admission row.
- NATIVE-THREADS-DEFAULT, PER-COLUMN-ROUTING (the mask-lane form): no shared file. `execution/_mixed_admission.py` is the mask lane's file and is not touched.
- F31-AUDIT: the new refusal message is a registry summary, so it adds no safe-text call site and no mint caller.

## 13. Pre-mortem and what moves to 1.x

- A held function reads a sibling the resolver does not list. It cannot matter: `PrefixData` gives every earlier column, as the legacy loop does. V4 shows it.
- A table with held columns is large. Its streamed columns are held as Arrow batches until the held columns are computed. That is less than the legacy lists for the same table. Under a ceiling the plan falls back to legacy if the stage does not fit.
- A digest differs after S2a for a listed plan. The builder stops and reports. The fix is in the code or the list, never in the digest file.
- The digests differ between the Mac and the Dell on main. The builder stops in S0c and reports, before any code changes. The fixture is not dropped.
- The list is too narrow for real plans. V-speed and the run record's `declines` show which codes keep plans legacy. Each one is a 1.x row item with its own test.
- The S0a move breaks the import layers or the lazy `stream` import. The layers sentry and V6 catch it in the move commit, which holds no other change.

Moved to 1.x, as one new roadmap row GEN-PER-COLUMN-REST (the tech lead adds it to `CLI:docs/ROADMAP.md`; this plan does not edit the roadmap). Each item is one entry added to the admission list with its own design and test:

1. Held parent keys and held `reference` columns: `KeyPool` with the legacy `value_key` equality, pinned fan-outs carried to the stage, per-parent bounds, the self-reference tree.
2. Held children that read parent columns (revision 6 S2b): `anchor_via`, held `inherit`, the index price for held parent values, the parent field type kept beside its cells.
3. `formula` with `references` beside streamed columns (a write-through post-fill).
4. `unique_together` pairs, tables with no streamed column, and statistical, lookup, provider, custom Faker and propagation declines beside streamed columns, including the fidelity sample for a held statistical column.
5. `derived` per batch (revision 6 S3), with the zero-row child schema case from Codex round 2.
6. The per-parent aggregate fold (revision 6 S4), with parent values supplied to children before the fold.
7. Deleting `_run_legacy`, the single-core sentry and the `gen_legacy_*` summary text (revision 6 S5).
8. A per-column memory floor and job estimate, and writing a table with held columns without holding its streamed batches.

Other logged follow-ups: the self-key edge and the `reference_table` edge in the resolver; one value-free Arrow-conversion helper for `execution/_transforms_table.py:105` and `execution/_chunked_carry.py:44`.

## 14. Owner decisions and questions

Decisions on record (2026-11-22), kept:

1. `categorical` with `condition_on` and `windowed_date` with `anchor_via` are held in V1. (Revision 7: the first is on the admission list; a plan with the second stays legacy in 1.0.)
2. Card wording for a run with held columns: `mixed: N whole-column (t.c: code, ...)` with up to three columns, then `+N more`. C1 is as reviewed.
3. Same-table `derived_aggregate` is held in V1.

Questions for the owner:

- **Q1 GPC-SCOPE (replaces GPC-S4-SCOPE).** After two review rounds the 1.0 plan is cut to the common shapes. In 1.0 a plan gets per-column routes only when every column that cannot stream is one of seven simple cases (`unique` on a built-in kind, `formula` without `references`, `derived`, `grouped_series`, `group_key`, same-table `derived_aggregate`, `categorical` with `condition_on`) and no other table and no streamed column reads it, in a table that has at least one streamed column. Every other plan runs exactly as it does today, with the same bytes. Moved to a new 1.x row, GEN-PER-COLUMN-REST: held parent keys and held FK columns, `unique_together` pairs, custom Faker providers, tables with no streamed column, fitted and bounded references, formulas with `references`, statistical, lookup and provider declines, `derived` per batch, the per-parent aggregate fold, and deleting the legacy route. Options: (a) accept the cut; (b) keep the wider scope in 1.0, which needs a new plan round for each moved shape. Recommendation: (a). It has no byte change and no new refusal, and it leaves four small engine slices. S0a, S0c and S1 do not wait for the answer. Under (b) only S2a's admission list grows.
- **Q2 GPC-SIZE-HEADROOM.** The plan adds no census, fan-out, allowlist or baseline entry. If a builder cannot fit a slice, the choice is another move or a census entry, and a census entry needs the owner's yes. S0c adds one new file of expected digests for its own new test. It is not an entry in an existing baseline. It is named here so the owner sees it. No answer is needed unless a builder reports, or the owner objects to the digest file.
- **Q3 GPC-CARD-GAP.** Between the engine release with S2a and a CLI with C1, the card shows no `Generation` fact for plans with held columns. C1 is planned first, so the gap should not occur. Confirm that an empty fact (never a wrong one) is acceptable if the order slips.
