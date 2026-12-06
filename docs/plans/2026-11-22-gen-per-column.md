Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `testing.md` (test depth, full-suite triggers, merge trains), `proportionality.md`, `scope-discipline.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`, `refactoring.md`; engine `CLAUDE.md` (module size: aim 600, hard max 700, census entry above 600) and `CODEMAP.md` ("Where Things Go"). Related plans read: revision 4 of this plan (`origin/plan/gen-per-column` `9f80a5b3f`) and the GEN-STREAM-ALL master plan on the same branch.

Status: plan (revision 6, 2026-12-06; re-anchored on engine main `7d411754a` after GEN-STREAM-ALL and GEN-VECTOR-STREAMS closed; Dennis round 1 GO-WITH-FIXES folded; next: Codex)

# GEN-PER-COLUMN: each generate column takes its own route, and one declined column no longer sends the plan to the legacy loop

Owner: Cam. Author: plan author (Fable). Dates: 2026-11-22, revision 4 2026-11-25, revision 5 2026-12-06. Roadmap row: GEN-PER-COLUMN (group generate, 1.0), from the V1 fast-path audit (vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`) and the owner direction of 2026-11-22: every kind runs its fastest path by default, each column runs its own path, output stays deterministic per seed.

Anchors: a path with no prefix is in this repository (decoy-engine), and paths that start with `generation/`, `config/`, `reasons/`, `execution/` or `transforms/` are under `src/decoy_engine/`. `CLI:` is the decoy CLI repo. Every `path:line` below was read at engine `origin/main` `7d411754a` (tag `v0.28.11` plus later merges) and CLI `origin/main` `7f7a4120` (pins `decoy-engine==0.28.11`). Line counts are `wc -l`, the count `tests/sentry/layout/_layout.py:93-96` uses. The builder of each slice rechecks the lines it edits on its own base and records that base in the PR.

Risk: R2 for the row. Each slice has its own level in section 6. No key material, no vault, no mask path. Plan review: Dennis, then Codex. Code gate: Codex and Dennis for R2 slices, Codex for R1 slices.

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

### Changes in revision 6 (Dennis round 1 on `a83e0757a`, GO-WITH-FIXES)

Verdict per slice: C1, S1, S2b and S3 GO; S4 and S5 GO pending the owner answer to Q1. Six findings, all folded. No change to the guarantee or the non-goals.

1. H1: V6 asserts equality with the legacy loop under an explicit known-differences set that is empty by default. It no longer only records. It adds a whole-table cell and reruns at the S3 and S4 heads (section 9, section 4 Output surfaces item 1).
2. M1: the fixed-path sentry lists that must gain the new files are named (section 6, "Sentry file lists").
3. M2: the patch and call sites of the names S0a moves are listed, only patch-target and import-path edits are allowed there, and the moved stage takes a named parameter object (section 5, section 6, V3a).
4. M3: the post-fill read set is defined (section 5, `ReadGuard`), with a V4 case.
5. M4: V3 gains a held column with streamed Faker and provider siblings outside the closure, declared before it.
6. LOW: the lazy import between `_whole_column.py` and `synthesize.py` is noted for CODEMAP; the S1 wording is fixed.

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

Custom code still needed: the per-table column plan, the pass-1 driver, the held feed and the aggregate fold. The held values come from the existing legacy functions, unchanged.

### Reuse inventory

- `classify_plan`, `ColumnAdmission`, `decline_code` (`generation/_admission.py:305-557`, `:126-140`, `:62-74`): the one admission. A decline now means "this column is held".
- The legacy column loop body (`synthesize.py:168-222`): moved once (S0b) and called by both the legacy route and pass 1, so the two cannot drift.
- `_generate_column` (`synthesize.py:303`), `unique_pair` and `pair_hooks` (`generation/_unique.py:149`, `:132`), `fill_referenced_formula_columns` (`generation/_referenced_formula.py:26`), `grouped_windowed_values` (`generation/_grouped_windowed_generators.py:213`), `arrow_table` (`generation/_statistical_column.py:108`), `inherit_types`: the held values and their types.
- `table_batches`, `array_columns` (`generation/stream/_batches.py:74-132`, `:57-71`): the one assembler. It gains a held feed and keeps its loop.
- `KeyPool` and `key_pools`, `ParentRowsRegistry` taps: parent data for children. A held child reads through them. No third collector is added.
- `_preflight` and `_Plan` (`generation/stream/_preflight.py:116-154`, `:68-87`), `legacy_table_bytes`, `table_unique_peak` (`generation/_bounds.py:309`, `:284`), `GenerationBudgetLedger`: reservations and refusals.
- `GenerationRoute`, `route_of`, `GenerationRouteBlock` (`generation/stream/_route_report.py:44-95`): the run record.
- `OutputPublish` (`execution/_chunked_output_sink.py`, used at `_streamed.py:514-523`): commit once, abort on exit, unchanged.

## 3. Guarantee and non-goals

After this row:

1. A plan runs on the streamed core, resident or with a sink, whatever kinds it holds. `_run_legacy` and the plan-wide fallback are gone (S5).
2. Each column takes one route: `streamed`, `whole_column` (held) or `per_parent_aggregate`. A column streams unless admission declines it. A column that reads a held column is held (D3).
3. A held column has the values and the Arrow type the legacy loop gives it for the same inputs.
4. A held column reads only its declared inputs. An undeclared read is refused with a code.
5. Memory is bounded under a ceiling: the held values, the columns they read and the aggregate state are priced in preflight and reserved in the ledger before the table's first row is drawn. A plan that does not fit is refused with `GenerationBudgetExceeded` before any write.
6. Output is a function of (plan, seed): the same at any batch size, resident or with a sink, and on every rerun.
7. The run record names each held column with its registered code. The route it reports is the route that ran.

Non-goals: streaming `unique`; a native kernel for any held kind; changing a held kind's values for the same inputs; a streamed reader of a held column (D3); renaming the `gen_legacy_*` codes (D1); the mask lane; the pinned execution path (`generation/_pinned_execute.py`) and the windowed read (`generation/window.py`), which keep `_generate_tables_from_config` and are out of this row.

## 4. Enumerations

### Routes

| Route | Columns | How it runs |
|---|---|---|
| `streamed` | every column admission admits today, and from S3 a `derived` column with a declared `output_type` whose inputs all stream | a `ColumnStream`, per batch |
| `whole_column` | every declined column except the row below and the structural declines | computed once per table in pass 1 by the legacy function, held, served per batch in pass 2 |
| `per_parent_aggregate` | `derived_aggregate` with `from_table` and `via` (`is_per_parent_aggregate`, `config/_generate_relational/__init__.py:337`) | until S4 the plan keeps the legacy route; from S4 a fold over the child's batches, and the parent table is written after its children |

Structural declines describe a config no route should run: `duplicate_column_name` (`_admission.py:553-554`), `reference_cycle` (`:500-501`), `reference_parent_unresolved` (`:387-388`), `inherit_parent_unresolved` (`:453`), and `family_declined` for a kind with no generator (`gen_legacy_unknown_kind`). Until S5 a plan with one keeps the legacy route, as today. S5 turns each into a refusal before any draw, after the builder shows which earlier check refuses it today.

### Which plans still take the legacy route, per head

One predicate, `plan_needs_legacy(admission)`, in `generation/stream/_column_plan.py`, is the only caller-side test. It replaces `not admission.eligible` at `_streamed.py:316` and `:323`.

| Head | The plan keeps the legacy route when it has |
|---|---|
| main, S0a, S0b, S1 | any declined column (today's rule) |
| S2a | a structural decline, a per-parent aggregate, or a held column whose function reads another table through anything except a sealed reference key pool (`windowed_date` with `anchor_via`, a held `inherit`) |
| S2b, S3 | a structural decline or a per-parent aggregate |
| S4 | a structural decline |
| S5 | nothing; the predicate and `_run_legacy` are deleted |

### Exit paths

1. Every column streams: the GSA lane, unchanged.
2. A table with held columns: pass 1 (the closure, resident and reserved), then pass 2 (the assembler with the held feed).
3. A table with a per-parent aggregate (S4): its keys are sealed, its pass 2 waits until each child table has streamed, then the parent streams with the aggregate column.
4. Refusals before the run's first draw: `GenerationUnboundedError` (`_streamed.py:189-199`, unchanged), `GenerationBudgetExceeded` from preflight (`:358-366`, now including held stages), and from S5 the structural refusal `generation_route_unresolved`.
5. Refusals where they happen: `generation_undeclared_read` (pass 1) and `generation_value_type_mismatch` (typing of a held column). Both are raised after the `except` block closes and before pass 2 writes the table.
6. A legacy function raises in pass 1 (a `unique` column cannot reach `n` distinct values, a declared cast fails): its existing coded error, unchanged. If an earlier table has written to staging, `OutputPublish` aborts and nothing is published.
7. A sink failure mid-table: `OutputPublish` aborts staging, as today.

### FK shapes

- `reference` to a streamed parent key: unchanged.
- `reference` to a held parent key (for example `unique: true` on the key): the child column is held with `gen_legacy_reference_parent_ineligible` and reads the parent's sealed key pool. The parent serves its held key through the assembler in pass 2, so `KeyPool` collects it like any key (`_batches.py:128-129`). The child's other columns stream.
- `reference` with `min_per_parent`, `max_per_parent` or `distribution: fitted`: held, reading the parent's sealed key pool (and `reference_fanouts` from the run inputs, `generation/_plan_entry.py:150-157`).
- A member of `unique_together` that is a `reference`: held, drawn at its pair's first member (`pair_hooks`), reading the sealed key pool.
- Self-reference tree: held, reading its own table's key column from pass 1. The key is a declared input through the column plan's self-key rule (section 5).
- `inherit` from a parent: streamed when admitted. A held `inherit` reads parent rows through `ParentRowsRegistry` (S2b).
- `windowed_date` with `anchor_via`: held, reading the parent column through `ParentRowsRegistry` (S2b).
- Per-parent `derived_aggregate`: the child's `via` column is the FK, the fold groups by it, and the parent key is the join key (S4).
- Cross-table FK cycle, or a parent that is not a generate table: refused before any draw today (`generation_order`, `synthesize.py:247-262`). Unchanged.

### Fields and the run record

| Type | Field | Change | Slice |
|---|---|---|---|
| `ColumnAdmission` | `route` | new: `Literal["streamed", "whole_column", "per_parent_aggregate"]`, set where `eligible` is set | S1 |
| `ColumnAdmission` | `eligible`, `decline_code` | kept; `eligible` equals `route == "streamed"` | S1 |
| `PlanAdmission` | `eligible`, `declines`, `decline_code`, `reason()` | removed with their callers (`_streamed.py:316`, `:323`, `:588-594`; `_bounds.py:368`, `:389`, `:494`, `:549`, `:555`) | S5 |
| `GenerationResult` | `declines`, `decline_records` | on a streamed or resident run they list the held columns; on a legacy run every decline, as today | S2a |
| `GenerationResult` | `reason` | `legacy:<code>` no longer occurs | S5 |
| `GenerationRoute` | `route`, `declines` | `route` is the executed route. `declines` may be non-empty with `streamed` or `resident` | S2a |
| `GenerationRouteBlock` | rule at `_route_report.py:88-92` | from "`legacy` if and only if declines" to "`legacy` needs at least one decline". The `legacy` literal stays readable after S5 so blocks stored by older runs still load | S2a |
| CLI mirror | rule at `CLI:_render.py:125-126`, wording at `:130-138` | same rule change; wording per section 14, decision 2 | C1 |

No key is added to or removed from the block, so the CLI `--json` shape is unchanged.

### Runtime codes (new, three)

In a new `reasons/runtime/_generation.py` (about 30 lines, one import line in `reasons/runtime/__init__.py`), because `_part3.py` is at 595 lines:

- `generation_undeclared_read`: a held column's function read a column outside its declared inputs (S2a).
- `generation_value_type_mismatch`: a held column's values do not convert to one Arrow type (S2a).
- `generation_route_unresolved`: a column has no executable route at run time (S5).

The registry version and its release manifest fixture (`tests/fixtures/f29/`) move by the registry's own rules in the slice that adds a code.

### Output surfaces

1. **Columns that ran legacy only because of another column.** They now run their stream. Expected byte change: none (section 1, third bullet). V6 asserts it for each admitted kind against the legacy loop, with a known-differences set that is empty by default. If a kind differs, the builder stops and reports it. A kind enters the set only with the owner's yes, and then it goes on the S2a changelog `Breaking:` line and into `docs/compatibility-contract.md` as a pre-GA correction, the way #971 recorded its change. Nothing is re-pinned silently.
2. **Held columns.** Same values and types for the same inputs (V3).
3. **`derived` with a declared type (S3).** Same values. `row_index` in an expression error is the whole-table row, as today.
4. **Per-parent aggregate (S4).** Same values. With a sink, the parent table is written after its children. The commit is still once per run.
5. **Run record.** For a plan with held columns `route` is `streamed` or `resident`, with the held columns in `declines`. Before this row it was `legacy`.
6. **Capacity floor and job estimate.** A plan with held columns is priced per column (section 5, reservations). Estimates for such plans change. They are estimates and lower bounds, never outputs.

## 5. Design notes

- **Principles and the pain they address.** Single responsibility: admission decides a column's route, the column plan decides what is held with what, the table stage runs the two passes, the legacy functions keep computing values. The change pain removed: one decline anywhere forces every column into one slow loop. Open for new kinds: a kind that later gets a stream changes its admission row and nothing else. Pattern followed: blocking operator inside a streaming plan (section 2).
- **Column plan, one per table.** `plan_table_columns(table, admission) -> TableColumnPlan` in a new `generation/stream/_column_plan.py`. A frozen dataclass with: `held` (the `whole_column` columns, declared order); `closure` (held columns plus every same-table column a held column reads, transitively, declared order); `reads` (per held column, its declared inputs from `iter_generate_input_refs`, plus the table's own key for a self-reference tree); `parent_reads` (per parent table, the columns held children read); and `aggregates` (the per-parent aggregate columns). `plan_needs_legacy` is in the same module. This is the only place that decides what is held with what. `run_generation`, the table stage and preflight read it.
- **Self-key rule.** The resolver does not list a tree's read of `reference_column` (section 1). Revision 4 added an edge to the resolver, which has six callers (`plan/checks/_generate_columns.py:418`, `generation/_numeric_typing.py:201`, `generation/_reproducibility.py:121`, `generation/pool/_key_columns.py:52`, `generation/relational/_inherit.py:43`, `generation/relational/_aggregate.py:112`). Revision 5 leaves the resolver unchanged and adds the one key in `_column_plan.py`, using `is_self_reference` (`config/_generate_relational/__init__.py:180`). Folding it into the resolver is a logged follow-up.
- **One column loop (S0b, Extract Function then Move Function).** The per-table body of the legacy loop up to the `arrow_table` call (`synthesize.py:168-222`: the `pending` and `pair_hooks` dispatch, `_generate_column`, `warn_on_unseen_parents`, the post-fill call) becomes `table_column_values(...)` in a new `generation/stream/_whole_column.py`. It takes the columns to run and the `generated` mapping to fill. `_generate_tables_from_config` calls it with every column. Pass 1 calls it with the closure. Imports of `synthesize` names are lazy inside the function, as at `_streamed.py:554` and `synthesize.py:220`, to keep the module graph acyclic. No re-export is left behind. This leaves one lazy import pair: `_whole_column.py` imports `synthesize` names inside the function, and `synthesize.py` imports `_whole_column` inside `_generate_tables_from_config`. The S0b CODEMAP edit states this pair on the `synthesize.py` and `generation/stream/` rows, so a later reader does not hoist either import.
- **Table stage and its parameter object (S0a).** `_consume_table` and `generate` are closures over about twelve locals of `_run_admitted` (`_streamed.py:384-512`: `admission`, `seed`, `derive_key`, `instance_default_locale`, `provider_snapshot`, `key_pools`, `keys`, `ledger`, `bounds`, `policies`, `on_warning`, `inputs`, `parent_rows`, `scored_bytes`, `config`, `layout`, `batch_of`, `index_bytes`, `stream_it`, `counts`). The move (Introduce Parameter Object, then Move Function) gives them one frozen dataclass, `StageContext`, in `_table_stage.py`, built once in `_run_admitted`. The moved functions take it and the per-table arguments they take today. `key_pools` and `counts` stay the same mutable mappings, owned by `_run_admitted` and passed in the context, so the seal order (`:510-512`) is unchanged. No field is added that today's closures do not read.
- **Pass 1.** For a table with held columns the stage walks the closure in declared order. A streamed member is drawn through its own stream over the table's full layout, and its values are kept as the assembler would emit them (after the null mask and `restore_declared`, before any `output_type` cast: `_batches.py:112-113`). A held member is computed by `table_column_values` with a `ReadGuard` as `generated`. Then the post-fill pass runs, as in the legacy loop. Each stream is drawn once per row in the whole run: pass 2 serves closure members from the kept values. The `bundles` cache and the `unique_together` hand-off are owned by the one call, so provider groups and pairs behave as in the legacy loop.
- **Choke point: a held function reads only declared inputs.** `ReadGuard` is a `Mapping` over the kept values that raises `generation_undeclared_read` for a key outside the reading column's `reads`. Its iteration yields declared inputs only. It is the only mapping pass 1 hands to a held function. The post-fill pass is different in one way: `fill_referenced_formula_columns` builds its frame from every key of the mapping it is given (`generation/_referenced_formula.py:72`), not from named keys. So it gets a guard whose declared set is the post-fill read set: the union of the `references` of the table's post-fill targets, plus everything those columns read, transitively (the same closure rule as above, restricted to the targets). Iterating that guard yields exactly this set, so the frame holds the columns the legacy frame would use for those formulas and no other. A read of a key outside it refuses. Guard test V4, both cases. Mutation M4.
- **Typing held columns.** After pass 1 the held columns are typed by `arrow_table` over the held values only, with `declared_types={}` (a held column has no admitted type), the table's `parent_types` and `text_columns`, as the legacy loop does at `synthesize.py:223-231`. The one-column precedent is `generation/relational/_aggregate.py:206-214`. A declared `output_type` is cast there, the existing whole-table cast site. So the table's schema is known before pass 2 writes, and it is the legacy schema. `PlanAdmission.schema` (`_admission.py:166-169`) cannot build it, because a held column has no `arrow_type`. The stage builds the table schema from the admitted types and the typed held columns.
- **Value-free conversion.** PyArrow puts the offending cell in `ArrowInvalid` text. The typing call above is the one new place a held column converts. It is wrapped once: catch `pa.ArrowInvalid`, `pa.ArrowTypeError` and `OverflowError`, keep only a flag, and after the `except` block closes raise `ExecutionError(code=reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH, message=<registry summary>)`. The message holds no name and no value, so it needs no new `SafeName` mint caller (`_safe_text/_mint.py` is an allowlist, and this row does not grow it). The table and column go to the error's structured fields if `ExecutionError` has them; the builder checks, and if it does not, the code alone is the diagnostic. A declared `output_type` keeps today's path and today's error (`OUTPUT_TYPE_CAST_FAILED`, `generation/kinds/_output_type.py:237-246`).
- **Pass 2.** `table_batches` gains one argument, `held`: per column name, either the kept list (a streamed closure member) or the typed Arrow column (a held column). For a kept list the loop takes the slice at `offset` in place of the draw and continues at the `emitted[name] = values` line (`_batches.py:113`), so the sample, cast, width check and collector lines run as for a drawn batch. For a typed held column it takes the Arrow slice and continues at the taps line (`:121`). When that column has a collector, the slice's Python values are added (`:128-129`), so a child reads the same keys the legacy parent table gave it. `array_columns` excludes held and kept columns. The held feed has no stream object, so no row is added to `make_column_stream` and `_column_streams.py` stays at 596.
- **Parent data for held children.** Pass 1 hands the legacy functions a `pools` mapping, as the legacy loop does (`synthesize.py:166`). It is built from what the run already collects: a one-column Arrow table per sealed key pool (S2a), and from S2b the parent rows `ParentRowsRegistry` holds. The column plan's `parent_reads` decides which parent columns are tapped. A parent column that a held child reads and no streamed child reads is a new tap. It is priced like the inherit index (`_preflight.py:153`, `_streamed.py:473-478`).
- **Reservations.** One helper, `held_stage_bytes(table, column_plan, bounds)`, in `generation/stream/_preflight.py` (154 lines), prices a table's held stage: the closure as Python lists (`legacy_table_bytes` over those columns), `table_unique_peak` for unique columns, and the typed Arrow copy of the held columns. `_preflight` adds it to that table's stage peak (`_preflight.py:146`), for every table, before the run's first draw, so an over-budget stage in a later table refuses before any write. The live stage reserves the same amount from the same helper and releases it when the table's pass 2 ends. The resident-output floor stays (`_refuse_if_over_memory`, `_streamed.py:214-227`). Its pricing moves from "any decline prices every column as a list slot and takes the largest table" (`_bounds.py:361-389`) to per column: a held column is a list slot, a streamed column its Arrow floor, and tables add. The old rule is not a lower bound once the streamed columns of a plan with held columns are Arrow. The job estimate (`generated_lifecycle_terms`, `_bounds.py:476-558`) gets the same per-column rule.
- **Row-batch derived (S3).** `DerivedStream` in a new `generation/stream/_derived.py` evaluates the expression per row of the batch from the batch's sibling values, with `row_index = offset + i`. No RNG, so batch size cannot change a value. It is admitted only with a declared `output_type` (the assembler needs the type before the first batch) and only when every input is a streamed column (D3). Otherwise the column stays held with `gen_legacy_derived`. `sibling_read_names` (`_batches.py:52-54`) gains the derived inputs, read from the resolver's `expression` edges (`config/_generate_options.py:342`), so an array-capable sibling reaches `emitted` as a list. This costs one branch in `make_column_stream` (before the `else` at `_column_streams.py:489-490`). That file is at 596, so the branch must fit under 600, or S3 first moves `ChoiceStream` and `CategoricalStream` (`:219-244`) into `generation/kinds/_categorical.py` in a behavior-preserving commit (Move Class; both draw categorical choices, the reason that file exists).
- **Per-parent aggregate (S4).** Kept from revision 4. The deferred parent's keys are sealed at the end of its pass 1, before any child opens a reference stream, by the same helper ordinary parents use. Each child's pass 2 feeds `AggregateFold` (new `generation/relational/_aggregate_fold.py`) in child row order. The contract is pandas nanops equivalence: for every group, the fold's result equals `_cell(apply_derived_aggregate(config, pd.Series(group_values, dtype=object)))` (`_aggregate.py:158-162`, `:135-150`) as the same Arrow scalar: type, validity, value and zero sign. Rules to reproduce: `dropna=True` drops only rows whose `via` key is null; value nulls are what `pd.isna` sees; `sum` starts from the group's first value with a null replaced by `int` `0` (a `-0.0`-only group stays `-0.0`, an all-null group with child rows gives `int` `0`); `mean` divides that sum by `float(count)` and is None when the count is 0; `min` and `max` compare non-null values only; a parent with no children gets `0` for `sum` and `count` and None otherwise (`_aggregate.py:152-155`). The builder checks each rule against `apply_derived_aggregate` on the pinned pandas before writing the fold. Where a rule here differs, the V9 cells and the parity property are the spec and this text is corrected in the PR. The fold's type follows `_result_type` (`_aggregate.py:165-186`) and `_OP_TYPES` (`:61`). A direct read of a per-parent aggregate still raises `generate_aggregate_read_before_fill` (`config/_generate_relational/__init__.py:447-490`).
- **Choke point: no plan-wide fallback (S5).** A sentry in `tests/sentry/generation/` parses the tree and fails if `_generate_tables_from_config` is imported or called under `src/decoy_engine/generation/` outside `synthesize.py`, the pinned path and the windowed read, or if a function named `_run_legacy` exists there. It proves the walk on a seeded bypass. Its allowed sites are the three callers that exist today, as exact `(path, function)` pairs inside the test. It adds no row to an existing census or baseline. Mutation M1 (after S5: restore the legacy branch) turns it red.
- **One place per fact.** Column edges: `iter_generate_input_refs` plus the self-key rule. Route and code per column: `ColumnAdmission`. What is held with what: `TableColumnPlan`. The column loop: `table_column_values`. Which plans keep the legacy route on a head: `plan_needs_legacy`. Aggregate operators: `apply_derived_aggregate`'s op list, read by the fold (a test fails if the lists differ).
- **House style.** `TableColumnPlan` is a frozen dataclass. No flag arguments: the held feed is a mapping, and an empty mapping is the all-streamed table. `ReadGuard` has one job.

## 6. Slices

Sizes are source lines added or moved, without tests. "Full suite" names the `testing.md` escalation trigger, or says none. A slice with no trigger merges on T1 and its gate.

| Slice | Repo | Risk | Size | Scope | Full suite | Starts after |
|---|---|---|---|---|---|---|
| C1 CARD-READER | CLI | R1 | about 40 | The mirror accepts declines with `streamed` or `resident` (`CLI:src/decoy/cli/run/_render.py:125-126`); card wording for a run with held columns (section 14, decision 2). Test V14 | none, unless a file under `CLI:tests/fixtures/release_freeze/` changes (frozen contract surface) | now; no engine dependency |
| S0a MOVES | engine | R1 | about 350 moved, no new logic | Three Move Function steps, one commit each: (1) `_consume_table` and the table loop (`_streamed.py:384-512`) to a new `generation/stream/_table_stage.py`; the `OutputPublish` scope stays (`:514-523`). (2) The lookup and statistical type helpers (`_admission.py:219-302`) to a new `generation/stream/_admission_types.py`. (3) `GeneratedColumn`, `GeneratedTerms` and `generated_lifecycle_terms` (`_bounds.py:424-558`) to a new `generation/stream/_lifecycle.py`; the lazy import at `generation/__init__.py:51-52` follows. No test file moves. Tests that patch or call a moved name change only the patch target or the import path: `tests/unit/generation/relational/test_inherit_stream.py:193` (patches `_streamed.make_column_stream`, which the moved stage calls), `:285` (subclasses `_streamed.ParentRowsRegistry`) and `:473` (patches `_bounds.inherit_index_total`, which the moved `generated_lifecycle_terms` looks up), `tests/unit/generation/statistical/test_statistical_stream.py:301` and `:378`, and `tests/unit/generation/statistical/test_statistical_stream_rest.py:447` and `:452` (`_bounds.generated_lifecycle_terms`). The builder greps for every other site and lists each in the PR. Evidence V3a | none | now |
| S0b ONE-LOOP | engine | R1 | about 60 moved | `table_column_values` (section 5) in a new `generation/stream/_whole_column.py`; `_generate_tables_from_config` calls it. `synthesize.py` shrinks. Evidence V3a | none | now; parallel with S0a (different files) |
| S1 COLUMN-PLAN | engine | R1 | about 180 | `ColumnAdmission.route`; `_column_plan.py` (`TableColumnPlan`, `plan_table_columns`, `plan_needs_legacy` with today's truth value); `_streamed.py` calls the predicate. Every run takes the route and gives the bytes it does on main; no reason code is added. Tests V1, V2, V2b, V12 | none | S0a |
| S2a WHOLE-COLUMN | engine | R2 | about 350 | Pass 1, `ReadGuard`, held typing, the held feed in `table_batches`, `held_stage_bytes`, the per-column floor, the run-record rule, two runtime codes, the predicate row for S2a. Tests V3, V4, V5, V6, V7, V7b, V8c, V10, V16, V17. Mutations M1 to M5, M11, M14, M20, M21, M22 | yes: the reason registry with its manifest fixture, and the `generation_route` read model (serialization and frozen contract surface) | S0b, S1 |
| S2b PARENT-READS | engine | R2 | about 150 | `parent_reads` taps for held children (`anchor_via`, held `inherit`), their pricing, the predicate row for S2b. Tests V9b (a), V10b | none, unless a parity fixture is re-pinned (shared fixtures) | S2a |
| S3 ROW-BATCH-DERIVED | engine | R2 | about 120 | `DerivedStream`, its admission rule and matrix row, the widened read set. Tests V8, V8b. Mutations M7, M9 | none, unless a parity fixture is re-pinned | S2a; one after the other with S2b (both edit `_batches.py`) |
| S4 PER-PARENT-AGGREGATE | engine | R2 | about 250 | `AggregateFold`, the deferred parent pass in `_table_stage.py`, fold pricing, the predicate row for S4. Tests V9, V9b (b), V11, V18. Mutations M6, M8, M13, M18, M19 | yes: sink write order gets a compatibility-contract entry (frozen contract surface) | S2b |
| S5 DELETE-LEGACY | engine, then CLI | R2 | engine about 120 fewer lines; CLI pin only | Engine: delete `_run_legacy` and the predicate; remove the `PlanAdmission` plan-wide members and their callers; structural declines become `generation_route_unresolved`; correct the `gen_legacy_*` summaries; the single-core sentry; docs. CLI: the engine pin that carries it, by the repin checklist. Test V13 | yes, both repos: public fields removed, registry text, version pin | S3, S4 |

Order: C1, S0a and S0b can start today in parallel. Then S1, then S2a, then S2b and S3, then S4, then S5. The row's main effect (one held column no longer sends the plan to the legacy loop) lands with S2a.

The S0a moves follow reasons to change, not only size: the table stage changes when per-table execution changes (S2a, S4), the type helpers when a kind's value typing changes, and the lifecycle terms when the job estimate changes.

### Module size and fan-out, per slice

| File (lines at `7d411754a`) | Rule |
|---|---|
| `generation/_streamed.py` (600) | S0a takes about 125 lines out. S1 and S2a add fewer than that. S5 deletes about 70 more |
| `generation/_admission.py` (594) | S0a takes about 84 lines out. S1 adds about 15, S3 about 10 |
| `generation/_bounds.py` (595) | S0a takes about 135 lines out. S2a's floor change edits lines in place |
| `generation/synthesize.py` (598) | S0b shrinks it. No later slice adds to it |
| `generation/_column_streams.py` (596) | No edit before S3. S3 adds at most 3 lines or makes the move in section 5 first |
| `reasons/runtime/_part3.py` (595) | No edit. New codes go in `reasons/runtime/_generation.py` |
| `generation/stream/_batches.py` (132), `_preflight.py` (154), `_route_report.py` (96) | Room for S2a and S3 |
| `generation/` direct modules (25, at the limit) | No new direct module. New modules go in `generation/stream/` (7 today, 13 after S3) and `generation/relational/` (one, S4) |

A builder who finds that a slice needs a census entry, a raised ceiling, a fan-out entry or any other allowlist or baseline row stops and reports it. That is an owner question (section 14, Q2), not a builder decision.

### Sentry file lists (S0a, S0b)

Three sentries walk fixed file lists that name the files code moves out of. Each moved function keeps its rule only if its new file joins the list. Adding the new file is coverage of the same rule on the same code. It is not an exemption and not growth of an allowlist: these lists name files that are checked, not files that are excused.

- `tests/sentry/test_table_kind_classifier.py:22-45` (`MUST_BE_ZERO`: files that must not re-derive the table kind). It lists `generation/_admission.py`, `_bounds.py`, `_streamed.py` and `synthesize.py`. S0a adds `generation/stream/_table_stage.py`, `_admission_types.py` and `_lifecycle.py`; S0b adds `generation/stream/_whole_column.py`.
- `tests/sentry/defects/test_generate_option_reads.py:33` (`READER_FILES`: files whose column-option reads are checked against the registry). It lists `generation/synthesize.py`, `_bounds.py` and `_admission.py`. The same four files are added by the slice that creates each.
- `tests/sentry/test_physical_seam_disconnection.py:139` (the files allowed to import the physical seam). The moved code imports nothing from `execution/physical/`, so no entry is added. The builder confirms the sentry passes with the list unchanged; if a moved line would need an entry, the move is wrong and the builder stops.

The builder also greps `tests/sentry/` for the four source file names being split and reports any other fixed list. A list of excused files (a census, a baseline, an allowlist) is never extended; that is section 14, Q2.

### Docs and changelog per slice

Each engine slice adds one fragment `changelog.d/gen-per-column-<slice>.md` in the `changelog.d/README.md` grammar. A `Breaking:` first line is used only where a consumer must change something: S2a (the run record's route for plans with held columns, and any kind V6 lists), S4 (parent written after children), S5 (removed fields, `legacy:` reason gone). CODEMAP rows edited at the slice head: S0a and S0b (the new `generation/stream/` modules; the rows for `synthesize.py`, `_streamed.py`, `generation/stream/`, `_admission.py` and `_bounds.py`, `CODEMAP.md:66-75`), S2a (`_whole_column.py`, the legacy loop's remaining callers), S3 (`_derived.py`), S4 (`_aggregate_fold.py`), S5 (one core, no legacy branch). `docs/qa/12-generation.md` rows GEN-15 to GEN-22 say "the run keeps the whole-table route"; S2a, S2b and S4 each correct the rows whose kind that slice moves, and S5 corrects the rest. `docs/compatibility-contract.md` gets its generation entry in S2a and S4.

Release: S2a, S4 and S5 each ship in the next engine tag after they merge. C1 needs no engine release. The S5 CLI half is the repin that carries S5.

## 7. Placement

`CODEMAP.md:71` places generation batch assembly in `src/decoy_engine/generation/stream/`. `generation/` itself is at the fan-out limit, so every new module goes in a sub-package.

| New file | Directory | Sits beside | First consumer |
|---|---|---|---|
| `_table_stage.py` (S0a) | `generation/stream/` | `_preflight.py` | `_streamed.py`, same slice |
| `_admission_types.py` (S0a) | `generation/stream/` | `_provider.py`, which already holds an admission helper (`stream_decline`) | `_admission.py`, same slice |
| `_lifecycle.py` (S0a) | `generation/stream/` | `_preflight.py` | `generation/__init__.py`, same slice |
| `_whole_column.py` (S0b, S2a) | `generation/stream/` | `_batches.py` | `synthesize.py`, same slice |
| `_column_plan.py` (S1) | `generation/stream/` | `_siblings.py` | `plan_needs_legacy`: `_streamed.py`, same slice. `TableColumnPlan`'s `closure`, `reads` and `parent_reads`: S2a and S2b, before the row closes (the proportionality exception for a planned later slice) |
| `_derived.py` (S3) | `generation/stream/` | `_computed_draw.py` | `make_column_stream`, same slice |
| `_generation.py` (runtime codes, S2a) | `reasons/runtime/` | `_part3.py`; same name as `reasons/route/_generation.py` | pass 1, same slice |
| `_aggregate_fold.py` (S4) | `generation/relational/` | `_aggregate.py` | `_table_stage.py`, same slice |
| `test_single_core_choke_point.py` (S5) | `tests/sentry/generation/` | `test_declared_type_choke_point.py` | the merge gate |
| tests | `tests/unit/generation/stream/`, `tests/unit/generation/relational/` | `test_batch_invariance.py`, `test_aggregate.py` | |

The S0a move of the table stage must pass `tests/sentry/layout/test_import_layers.py`. `generation/stream/__init__.py` loads `_batches` lazily to avoid a cycle with `_column_streams` (`generation/stream/__init__.py:20-29`). The new modules are imported by their full module path and add no eager import there.

## 8. Class table

Classes 1 to 10 are the engine `DEFECT-CATALOG.md` classes. Rows 11 and 12 are from the recurring-defects catalog.

| # | Class | Where it can enter | Closing structure | Test | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | refusal messages, the run record | codes are registry members; the two new refusal messages hold the registry summary only | V8c, V4 | put a held value in the `generation_undeclared_read` message (V4 red) |
| 2 | Cleanup missing on an exit path | refusal after pass 1, sink failure in pass 2 | reservations are `ExitStack` callbacks of the table stage; preflight refuses before the first write; `OutputPublish` aborts | V7 | drop the held-stage release callback (V7 ledger assertion red) |
| 3 | State and concurrency | held columns, fold state | run-local, owned by the table stage; no module-level cache | V5 | keep held values on a module-level dict (V5 red across two runs) |
| 4 | Route parity and silent fallback | a plan still taking the legacy loop | one predicate with one table (section 4); the S5 sentry | V16, V13 | M1, M20, M21 |
| 5 | Referential integrity | parent keys from a held column; aggregate join | `KeyPool` collects held keys in pass 2; the fold is keyed by the child's FK value | V10, V9 | M6 |
| 6 | Untrusted producer | config expressions (`derived`, `formula`) | N/A: no new parsing; the expression grammar and its checks are unchanged | | |
| 7 | Check then use | read set computed at plan time, read in pass 1 | `ReadGuard` enforces the read set at the read | V4 | M4 |
| 8 | Weak tests | batch sizes where both routes coincide | Hypothesis partitions including 1, 7, 4096 and the whole table; a held column first, middle and last | V5 | M3 |
| 9 | Refactor drift | the column loop moved out of `synthesize.py`; closures turned into a parameter object | one function, two callers; `StageContext` holds only what the closures read | V3a, V3, V6 | M5 |
| 10 | Frozen contract drift | the run-record rule, generated bytes, removed fields | `Breaking:` lines, compatibility entry, V6 byte record | V6, V14, V16 | M20 |
| 11 | No raised caps | the six files at the goal, the fan-out limit | S0a and S0b moves; the section 6 table; `test_module_size` and `test_package_fanout` enforce | the two sentries | none |
| 12 | No exception context | the new refusals, `GenerationBudgetExceeded` | raised after the `except` block closes | V7, V8c | M11 |

## 9. Acceptance tests

Each test fails before its slice unless marked as a control. Tests that compare with the legacy loop call `_generate_tables_from_config` inside the test on the same head.

C1:

- **V14 card and mirror (CLI).** A block `{route: "streamed", declines: [one registered code]}` is accepted and shown in the agreed wording. `{route: "legacy", declines: []}` is dropped whole. A free-text route, a bool code and an unregistered code are dropped whole. An all-streamed block shows `streamed`. Fail-before: the first block is dropped.

S0a, S0b:

- **V3a moves change nothing (control, behavior-preservation evidence).** The existing generation suites pass with no assertion changed. The builder names in the PR the existing tests that run a `unique_together` pair, a provider group and a `formula` with `references` through `_generate_tables_from_config`. If one of the three has no such test, the builder adds a characterization test for it on the base commit first, in its own commit, then makes the move. In S0a the only test edits are patch targets and import paths at the sites section 6 lists, plus the sentry file lists; no assertion, fixture or expected value changes.

S1:

- **V1 route per column.** A plan with `id: sequence`, `first_name: faker`, `email: faker unique: true`, and a parent with a per-parent `derived_aggregate`: routes are `streamed`, `streamed`, `whole_column`, `per_parent_aggregate`. `eligible` and `decline_code` equal main's. Fail-before: no `route`.
- **V2 propagation is kept and coded.** A child `reference` to a parent key with `unique: true` is `whole_column` with `gen_legacy_reference_parent_ineligible`. A `windowed_date` anchored on a `formula` column is `whole_column` with `gen_legacy_windowed_date_anchor_ineligible`. The other columns of both tables are `streamed`. Fail-before: no `route`.
- **V2b column plan.** For a self-reference tree over an earlier `sequence` key (`config/_generate_relational/__init__.py:219-225`), `reads` of the tree column holds the key. For a `formula` with `references` naming a later streamed column, the closure holds that column. For a held child `reference`, `parent_reads` names the parent key. Fail-before: no column plan.
- **V12 closure (property, Hypothesis, fixed seed).** For generated plans the closure is in declared order, holds every held column, and is closed under `reads`. `plan_needs_legacy` equals `not admission.eligible` on this head. Fail-before: no column plan.

S2a:

- **V3 held values (parity).** For each held reason that S2a executes, a plan whose held column reads `sequence` and `constant` inputs: the column's values and Arrow type equal the legacy loop's, resident and with a sink. Covers `unique`, `unique_pair`, `formula` (with and without `references`), `grouped_series`, `group_key`, same-table `derived_aggregate`, `categorical` with `condition_on`, the categorical type declines, a custom Faker provider, a `reference` with per-parent bounds, a fitted `reference`, a self-reference tree, a provider group, each lookup decline, each statistical decline and `derived` with no declared type. `determinism: fresh` is asserted for route and type only, because it is not reproducible. One more cell: a table that declares a pooled Faker column and a provider column first, then a held `formula` that reads neither. The two streamed columns are outside the closure, so pass 1 does not draw them. The held column's values and type equal the legacy loop's, and so do the two streamed columns'. This shows that a held function's draws do not depend on siblings that the legacy loop ran before it and pass 1 skips. Fail-before: the plan is legacy (the test asserts the executed route).
- **V4 read guard.** A held function given a key outside its declared inputs (a test seam adds the read) refuses with `generation_undeclared_read`. Nothing is written. `__cause__` and `__context__` are None. Post-fill case: a table with a `formula` with `references: [a]`, where `a` reads `b`, and an unrelated column `z`. The frame the post-fill pass builds holds `a` and `b` and not `z` (a spy on the mapping's iteration), the formula's values equal the legacy loop's, and a seam that makes the post-fill pass read `z` refuses with `generation_undeclared_read`. Fail-before: no guard.
- **V5 batch invariance (property, Hypothesis, fixed seed).** Plans mixing streamed and held columns, the held column first, middle and last: one digest per plan across batch sizes {1, 7, 4096, rows} and irregular partitions, resident and with a sink, and on a second run in the same process. Fail-before: the plan is legacy.
- **V6 route equality (asserted).** Per kind: for every kind `ADMISSION_MATRIX` admits, taken from the matrix and not from a hand list, with the fixtures of `tests/unit/generation/test_declared_types_routes.py` (its guard at `:151`, `test_every_true_kind_has_a_fixture`, fails when an admitted kind has no fixture), the column in a plan with one held `formula` sibling equals the same column from `_generate_tables_from_config` on that same plan: values and Arrow type. The test holds a module-level `KNOWN_DIFFERENCES: frozenset[str]`, empty by default. A kind in it must differ (so a stale entry fails), and a kind outside it must be equal. Whole table: for one mixed plan (two tables; streamed, held and reference columns; a declared `output_type`; a null probability), the run on the streamed core equals `_generate_tables_from_config` in field order, field types and values, resident and with a sink (the sink output read back). The same test runs unchanged at the S2b, S3 and S4 heads; S3 adds a `derived` column with a declared type to the mixed plan and S4 a per-parent aggregate. Fail-before: the plan is legacy, so the executed-route assertion fails.
- **V7 budget.** A 1M-row table with a `unique` Faker column under a ceiling too small for the held stage refuses with `GenerationBudgetExceeded` before the sink opens. The ledger returns to zero. No exception context. Fail-before: the legacy reservation message (`_streamed.py:566-571`).
- **V7b floor and later-table refusal.** An all-streamed plan with no sink and host memory stubbed one byte below the Arrow output floor refuses as on main. A plan whose second table has a held stage that does not fit refuses in preflight with zero sink writes and zero generator entries for the first table. A resident plan with one held `bool` column beside streamed columns is not refused when memory is above the per-column floor and below the old all-slots figure. Fail-before: the first table writes, or the old floor refuses.
- **V8c undeclared held conversion.** A held column whose values are `[1, "review-sentinel"]` with no declared type raises `generation_value_type_mismatch`. `review-sentinel` is absent from `str(exc)` and the run log. No exception context. The same values under a declared `int` raise `OUTPUT_TYPE_CAST_FAILED` as on main. Fail-before: `ArrowInvalid` text with the cell.
- **V10 held parent key.** Parent 10,001 rows with a `unique` key, child 30,000 rows with a `reference` to it: every child value is a parent key, the child's other columns are streamed, and the ledger peak is below the legacy whole-plan reservation. Fail-before: legacy.
- **V16 route truth per head.** On this head and each later head, for one plan from every row of the section 4 legacy table: the executed route (a spy on `_run_legacy`) matches the table; `GenerationResult.route.route` and `quality_metrics["generation_route"]["route"]` equal the executed route; a legacy result has non-empty declines; a core result lists exactly its held columns. Fail-before: a plan with held columns reports `legacy`.
- **V17 categorical declines.** The existing admission fixtures (`tests/unit/generation/test_fr0_admission.py`, including `[1, 2.5]`) run held with values and types equal to the legacy loop, and the plan's other columns stream.
- **V-speed (performance record, vm-run on the Mac node).** 10M rows, five pooled Faker columns plus one `unique` Faker column of 1M rows in a second table, to Parquet: recorded against main. No threshold blocks the slice. The number goes in the slice record.

S2b:

- **V9b (a) dependency order.** One table: held `formula` `f1`, a `windowed_date` `d` anchored on `f1` (held by propagation), held `formula` `f2` reading `d`. Values equal the legacy loop's.
- **V10b held parent reads.** A `windowed_date` with `anchor_via` a parent column, and a held `inherit`: values and types equal the legacy loop's, resident and with a sink. The tapped parent column is reserved and released. Fail-before: legacy.

S3:

- **V8 derived per batch.** A `derived` column with a declared output type over two streamed siblings (one pooled Faker column, one `sequence`), at batch 7: values equal the legacy loop's; both siblings reach the stream as Python lists; an expression error names the whole-table row index. A `derived` column that reads a held sibling stays held. Fail-before: `gen_legacy_derived`, held.
- **V8b derived schema.** With no declared type over empty, all-null and leading-null data the column is held and has the legacy Arrow type (including `null`). With a declared `int` it streams and its type is `int64` from the first batch. A value that cannot be cast raises `OUTPUT_TYPE_CAST_FAILED`, with the value absent from the message and the log. Fail-before: held in both cases.

S4:

- **V9 aggregate fold.** `sum`, `mean`, `min`, `max`, `count` over float and int child values with nulls, parent 10,001 rows, child 30,000 rows, at batch 7: values equal `with_aggregates` on the same tables, floats included. A parent with no children gets `0` or None as today. Nested deferred tables give the legacy values. A direct aggregate-on-aggregate read still raises `generate_aggregate_read_before_fill`. The fold's op list equals `apply_derived_aggregate`'s. Nanops cells, each resident and with a sink, compared as the same Arrow scalar: (1) a `-0.0`-only group sums to `-0.0`; (2) NaN beside numbers, every op; (3) an `int` group whose sum passes 2^53, under `mean` and under `sum`; (4) a group whose values are all null; (5) `mean` of `[None, -0.0]`; (6) `sum` and `mean` of opposite infinities. Parity property (Hypothesis, fixed seed) over `int`, `float` (with `-0.0`, NaN, infinities), large `int` and `None`, every op. Fail-before: legacy.
- **V9b (b) deferred parent.** A deferred aggregate parent whose child has an FK `reference` to the parent key: every child value is a parent key; the child opens its reference stream after the parent's key pool is sealed (spy); the parent key is drawn once per row; the parent is written after the child. Fail-before: legacy.
- **V11 write order and bound.** With a sink the parent's table is written after the child's and the run commits once. The fold-state reservation for 1M parents under a small ceiling refuses before the child's first write. Fail-before: legacy.
- **V18 aggregate type.** Two parents and zero children: an undeclared `mean` is `[None, None]` with Arrow type `double` in the resident and sink schemas (`_aggregate.py:61`). Fail-before: legacy.

S5:

- **V13 sentry, codes and refusals.** The sentry passes on the tree and fails on each seeded spelling of a `_generate_tables_from_config` call and on a seeded `def _run_legacy`. Each structural decline refuses with `generation_route_unresolved` before any draw, or with the earlier check's error where one already refuses (the builder lists which). Every `gen_legacy_*` code is still registered under the same name. No summary says the run keeps the whole-table route. Fail-before: `_run_legacy` exists.

## 10. Named mutations (each must turn the named test red on the slice's final head)

- **M1** `plan_needs_legacy` returns true for any held column on the S2a head: V16 and V5 red. After S5: restore the legacy branch, V13 red.
- **M2** a streamed column in the closure is drawn again in pass 2, with one stream that is not prefix-stable seeded in the test: V5 red.
- **M3** the held feed slices from 0, not from `offset`: V5 red at batch 7.
- **M4** pass 1 hands the plain dict in place of `ReadGuard`: V4 red.
- **M5** pass 1 skips the post-fill pass: V3 red on a `formula` with `references`.
- **M6** the fold groups by the parent row index, not the child's FK value: V9 red.
- **M7** `DerivedStream` passes `row_index = i`: V8 red.
- **M8** the fold sums in reverse row order: V9 red on floats.
- **M9** the read set leaves out derived inputs: V8 red.
- **M11** the conversion wrapper re-raises with `from exc`: V8c red.
- **M13** a deferred parent's key pool is collected in its pass 2: V9b (b) red.
- **M14** `held_stage_bytes` is left out of `_preflight` (live reservation only): V7b red.
- **M18** the fold output is typed by inference: V18 red (`null`, not `double`).
- **M19** the fold starts each group's `sum` at `0`: V9 cell (1) and the parity property red.
- **M20** the result reports `legacy` for a core run with held columns: V16 red.
- **M21** a legacy result drops its declines: V16 red.

- **M22** a streamed column of a plan with held columns is drawn with a different seed context than on the all-streamed plan (seeded in the test through the stream factory): V6 red.

Revision 4's M10, M12, M15, M16 and M17 are removed with the designs they tested (D2, the Kahn order, `EXECUTABLE_ROUTES`).

## 11. Frozen contracts and compatibility

- Generated bytes: unchanged, asserted by V6. A kind the owner accepts into V6's known-differences set is on the S2a `Breaking:` line with a dated entry in `docs/compatibility-contract.md`. `SEED_PROTOCOL_VERSION` does not move.
- Route codes: unchanged names (D1). Summary text is corrected in S5, and the registry version moves by its own rule.
- `quality_metrics["generation_route"]`: same keys. The rule "declines only with `legacy`" is relaxed in the reader (S2a) and the CLI mirror (C1). C1 can merge first, because it only accepts more. Between the engine release that carries S2a and a CLI that has C1, the CLI drops the block for a plan with held columns and shows no `Generation` fact. It never shows a wrong one.
- `GenerationResult`: `declines` and `decline_records` gain a meaning on core runs (S2a). `reason` loses `legacy:` and `PlanAdmission` loses its plan-wide members (S5, pre-GA hard delete).
- Tests that assert `legacy:` reasons or a plan-wide decline change in S2a, S2b, S4 and S5. The builder lists each in the PR body with the reason "per-column route". Known groups: `tests/unit/generation/test_fr0_admission.py`, `test_fr0_budget.py`, `test_fr0_streamed_entry.py`, `test_gen_stream_s4b_route_block.py`, `test_generation_floor.py`, `tests/unit/generation/unique/test_gu_e2_routes.py`, `tests/unit/generation/relational/test_routes.py`, `tests/unit/execution/pipeline/test_lifecycle_generate.py`, `tests/parity/test_phase_f_audit_no_legacy.py`. An assertion changes only where the route it names changed by design. A value or type assertion is never loosened.

## 12. Related rows

- GEN-STREAM-ALL and GEN-VECTOR-STREAMS: closed. This row builds on their streams and their run record.
- GEN-VECTOR-DRAWS and GEN-EXPR-ENGINE (1.x, `CLI:docs/roadmap/groups/generate.md`): both list this row as a prerequisite. GEN-EXPR-ENGINE later gives `formula`, `derived` and `grouped_series` a compiled route. It changes their admission rows and nothing here.
- NATIVE-THREADS-DEFAULT (owner-held questions on generated values): no shared file.
- PER-COLUMN-ROUTING: the mask-lane form of the same idea. No shared file.
- F31-AUDIT: the new refusal messages hold registry summaries only, so they add no safe-text call site and no mint caller.

## 13. Pre-mortem

- A held function reads a sibling through a path the resolver does not list. `ReadGuard` refuses on the first run with a code. The fix is the registry entry or the column plan's rule, in one place. V3 runs every held kind, so this shows at the S2a gate and not in the field.
- A held column is large (a 100M-row `unique` email). Under a ceiling the run refuses before writing. Unbounded, it holds that column and its inputs, where the legacy loop held the plan.
- D3 holds more than revision 4 planned: a child FK column of a held parent key is a Python list of `rows` cells. Preflight prices it. If real plans hit this refusal, the late-typing follow-up moves up.
- V6 fails for a kind whose streamed bytes differ from the legacy loop. The builder stops and reports, and the owner sees the kind before it can enter the known-differences set or any golden moves.
- The S0a move of the table stage breaks the import layers or the lazy `stream` import. The layers sentry and T1 catch it in the move commit, which holds no other change.
- A pandas upgrade changes nanops on `object`. The V9 parity property fails on the upgrade PR.
- Logged follow-ups (not this row): a streamed reader of a held column (late typing, D3); the self-key edge in the resolver; one value-free Arrow-conversion helper for `execution/_transforms_table.py:105` and `execution/_chunked_carry.py:44`; renaming `gen_legacy_*` if the owner wants names that match the new meaning.

## 14. Owner decisions and questions

Decisions on record (2026-11-22), kept:

1. `categorical` with `condition_on` and `windowed_date` with `anchor_via` are held in V1.
2. Card wording for a run with held columns: `mixed: N whole-column (t.c: code, ...)` with up to three columns, then `+N more`. Revision 5 note: the card today prints `<route> (t.c: code, +N more)` (`CLI:_render.py:130-138`). C1 moves to the 2026-11-22 wording unless the owner prefers to keep today's.
3. Same-table `derived_aggregate` is held in V1.

Questions for the owner:

- **Q1 GPC-S4-SCOPE.** S4 (the per-parent aggregate fold and the deferred parent write) is the largest and riskiest slice, and only plans with a per-parent `derived_aggregate` need it. Options: (a) keep S4 and S5 in 1.0 as planned; (b) close the 1.0 row after S3, keep the legacy route for per-parent aggregate plans only, and move S4 and the full delete to 1.x, with a smaller S5 that removes the other legacy paths and adds the sentry with that one extra allowed caller. Recommendation: (b) if the 1.0 date is tight. Nothing before S4 depends on the answer.
- **Q2 GPC-SIZE-HEADROOM.** The plan holds the six files at the 600-line goal with move-only slices and adds no census, fan-out or baseline entry. If a builder still cannot fit a slice, the choice is another move or a dense-module census entry. A census entry needs the owner's yes. No answer is needed unless a builder reports it.
- **Q3 GPC-CARD-GAP.** Between the engine release with S2a and a CLI with C1, the card shows no `Generation` fact for plans with held columns. C1 is planned first, so the gap should not occur. Confirm that an empty fact (never a wrong one) is acceptable if the order slips.
