Status: proposal

# Routing end state: one router decides how a job runs

Date: 2026-12-11. Base: engine `origin/main` `cff935f5d`. This document changes no code.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: guarantee, choke point, established solutions), `architecture.md`, `cross-cutting-concerns.md`, `documentation.md`; engine `docs/execution-backends.md`; `docs/plans/2026-12-10-routing-1x.md`.

Anchors: a path with no prefix is under `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit.

Risk: this document is R1 (docs only). The work it orders is R2, slice by slice, each with its own plan.

## 0. Why this document exists

Since July 2026 the repository has taken 14 routing plans (section 4). Each one closed the next gap. None states the finished design, so each new finding starts the design debate again.

This document states the finished design. Every routing slice builds toward it. A slice that moves away from it needs a reviewed edit to this document first.

Direction (decided 2026-12-11):

1. The router determines how a job runs: the job type, the route and the backend of each column. No later stage decides the route again.
2. A column does not limit the route of its table or of the job. A column that cannot run on a kernel falls back alone.

Constraints this design must meet:

- Self-hosted, one organization, tables up to about 100M rows.
- The fastest engine for the most common jobs. No pandas path by default.
- Every strategy runs native on every route. The coverage table measures that goal (`docs/plans/2026-12-10-routing-1x.md` section 2).
- Logs and evidence are value-free: codes, counts, times and config names only.

Measured cost of the current design, from the 2026-12-11 run-path audit (`scripts/bench-standard-run/FINDINGS-2026-12-11.md` on branch `bench/standard-run-2026-12-11`): the standard job (three linked tables, 10M rows) runs on the sequential route in 180 s with 9.2 GB. The same data on the chunked route takes 65 s with 1.6 GB. Two column strategies, `from_parent` and `date_shift`, keep the whole job off the out-of-core route.

### 0.1 What this document promises, and what it does not

It promises one target: the router, the record, the route set, the column rule and the memory rule of section 1, with the invariants of section 2.

It does not promise a slice design, a size, a file placement or an acceptance test. Each row's own plan carries those. It adds no file. The module layout of the routing package is the one in the ROUTE-RULES design of record (4.2).

### 0.2 Established solutions

The search: the sources already recorded in `docs/plans/2026-12-10-routing-1x.md` section 3.3, plus two web lookups on 2026-12-11 for the two patterns below. The design follows them and invents no new pattern.

| Problem | Source | How the end state uses it |
|---|---|---|
| A unit that cannot be accelerated falls back alone, with a stated reason, and the plan can be shown without running it | Spark RAPIDS: `spark.rapids.sql.explain=NOT_ON_GPU` lists each operator that stays on the CPU with its reason, and `spark.rapids.sql.mode=explainOnly` prints it with no run ([FAQ](https://docs.nvidia.com/spark-rapids/user-guide/latest/faq.html), [workload qualification](https://docs.nvidia.com/spark-rapids/user-guide/latest/getting-started/workload-qualification.html)). Apache DataFusion Comet marks native and fallback operators in the plan ([understanding Comet plans](https://datafusion.apache.org/comet/user-guide/0.16/understanding-comet-plans.html)). | The column rule (1.5), the blockers and fallback codes in the record (1.3), and `--explain-plan` reading the same rules (R5) |
| A plan that must change at run time, because some facts arrive late | Spark adaptive query execution: one plan node holds the initial plan and the final plan, a flag says which one is shown, and nodes that already ran do not change ([Databricks AQE](https://docs.databricks.com/aws/optimizations/aqe)) | Typed transitions appended to the one record (1.1). The first decision stays readable beside what ran. |
| Proving that a refactor keeps behavior | Characterization tests and a reviewed allowlist of differences, as built for the boundary corpus (`docs/plans/2026-12-10-routing-1x.md` section 4) | The proof method of every slice (section 2) |

## 1. The end state in one page

### 1.1 The router

One package, `execution/pipeline/routing/`, holds every rule that picks a job type, a route or a column backend. It has three parts.

| Part | What it does |
|---|---|
| Facts | A frozen value built from the config, the plan, the source footers and the host. It holds no data values. |
| Rules | One ordered rule list. It reads facts and returns a decision or a typed refusal. |
| Decision | One frozen record. The executors, the outputs and the tests read it. |

```mermaid
flowchart LR
  C[config, plan, footers, host limits] --> F[facts]
  F --> R[rules]
  R -->|refusal with numbers| X[typed error]
  R --> D[decision record]
  D --> E[one dispatcher: execute_route]
  E --> T[typed transitions]
  T --> D
  D --> O[CLI label, --json, --explain-plan, evidence file, logs]
```

Some facts do not exist before a read. Two examples from main: the unified slice needs the real column types of a resident table (`execution/_unified_slice.py:238-263`), and a generate-and-mask job can decline after generation (`execution/_pipeline_mixed_route.py:114`). The end state keeps these late checks. It changes who owns them:

- The check is a rule function in the routing package. The executor calls it at a fixed point and passes facts.
- The result is a typed transition that is appended to the decision record.
- An executor never holds a rule of its own and never builds a route name.

### 1.2 What the router decides

In this order:

1. **Job type.** Mask, generate, or both. It comes from the table kinds.
2. **Table groups.** Tables joined by relationships form one group. A table with no relationship is a group of one. Each group gets its own route. One group never sets the route of another.
3. **Route per group.** From table-level facts only: links, cycles, size against the memory budget, and the forced mode. No column strategy is an input.
4. **Backend per column.** Kernel, Python on the same batches, or a column pre-pass (1.5).
5. **Memory verdict.** An estimate, the budget, the host limit and the result (1.6).

### 1.3 The decision record

One record per run. It is value-free. Table and column names are config names.

| Block | Fields |
|---|---|
| `job` | type (mask, generate, both), requested mode, table counts |
| `route` | job-level route, reason code |
| `tables` | per table: kind, route, reason code, rows, whether the count is exact, blockers (the codes that kept the table off a faster route) |
| `columns` | per table and column: strategy, planned backend, executed backend, fallback code |
| `memory` | estimate bytes, budget bytes, host limit bytes, limit source, verdict (`fit`, `insufficient`, `unknown`), whether the route is bounded |
| `input` | per table: format, bytes, number of parse passes |
| `resources` | threads and their source |
| `transitions` | ordered records of changes after the decision, each with a registered code |

Readers. Each one only reads the record and derives nothing:

- the CLI run card and its route label
- `--json`
- `--explain-plan`, which prints the record before the run. Executed backends and transitions are empty then.
- the evidence file
- log lines and run events (`run.route`, `run.column`, `run.refused`)

`route_summary` (`execution/pipeline/_route_summary.py:336`) becomes a view of the record. The per-route `quality_metrics` blocks (`execution`, `chunked_route`, `unified_slice_activation`, `out_of_core_declined` and the others) are derived from it during the move and removed after it (section 6, D-5).

### 1.4 The fixed route set

Four routes. The set is closed.

| Route | Its job | Memory | On main today |
|---|---|---|---|
| `chunked` | Mask a table in row chunks. Used for a table with no relationship, for each table of a multi-table job with no relationship, and for a linked table whose key columns need no join (each key is masked by a pure function of its value). | Bounded by the chunk size | Not a route name. It is `full_frame` with a `route_chunked` flag set in a second layer (`execution/_pipeline_chunk_route.py:44`, `execution/_pipeline_context.py:148`), plus a separate stream decision (`execution/pipeline/_stream.py:313`). |
| `out_of_core` | Mask linked tables that need a join. DuckDB does the join and spills to disk. Kernels run per batch. | Bounded by the budget | A layer-1 route (`execution/_pipeline_routing.py:432`, `:463`, `:492`). One unsupported strategy declines the whole job (`execution/out_of_core/_compat.py:65`, `:81`, `:107`). |
| `mixed` | A job that generates and masks. Generation streams in batches. Each mask group takes the route it would take alone. | Bounded: each half is bounded | A layer-1 route (`execution/_pipeline_routing.py:402`). Generation stays resident, mask tables use the chunked lane, and generated nulls or zero-row tables decline the route (`execution/_mixed_admission.py:250`). |
| `full_frame` | A small job. Whole tables stay in memory as Arrow. Kernels run per column. It is also the route for a relationship cycle and the forced override. | Not bounded. Admitted only when the memory verdict is `fit`, or when forced. | A layer-1 route with three sub-paths tried in order: the unified slice, the chunked lane, the pandas adapter (`execution/_pipeline_full_frame.py:131`, `:166`). |

Corrections to the expected set, from the code:

1. **`chunked` becomes a named route.** Today the engine reports `full_frame` for a chunked run and the CLI builds its own label (`CLI:src/decoy/_native_gate.py:327`). That is why the two outputs disagree.
2. **`full_frame` becomes one path.** The unified slice is the route. The pandas adapter stops being a sub-path that takes the whole table. It becomes the Python backend for single columns (1.5).
3. **Linked tables have two bounded routes, not one.** A linked table with join-free keys runs on `chunked`. The lane exists on main but only `execution_mode="stream"` reaches it (`execution/pipeline/_stream.py:189`, `fk_split`). The audit measured this shape at 65 s and 1.6 GB against 180 s and 9.2 GB.
4. **`mixed` is a job type more than a route.** It stays as the job-level label for a generate-and-mask job. Its mask groups are routed like any other group.

**`sequential` retires.** Reasons, from the code:

- It holds whole tables in pandas (`execution/_sequential.py:207`). `docs/execution-backends.md` calls it "O(cardinality), so still OOM-able at extreme scale". The audit measured about 0.9 GB per 1M rows. A 100M-row job would need about 90 GB.
- The router picks it with no memory check (`execution/_pipeline_routing.py:465`, `:494`). Under an 8 GB limit the kernel killed the standard job with no message.
- It exists to catch what `out_of_core` declines: strategies outside the supported set, key types the joiner rejects (`execution/_pipeline_routing_fk_dtype.py`), and lazy sources with table transforms (`execution/_pipeline_routing.py:405`). With the column rule of 1.5, a declined strategy no longer moves the job, so the first reason goes away. The other two are gaps in section 3.

It retires in three steps: `auto` stops choosing it, the forced mode is removed, the code is deleted. Section 5 gives the order.

Forced modes stay. `execution_mode` can force a route or fail with a typed error. It never falls through to another route (`execution/_pipeline_routing.py:370-399`). `stream` means "a bounded route or a refusal".

### 1.5 The backend of a column

Each column gets the first backend in this list that can run it:

| Tier | Backend | When | Cost |
|---|---|---|---|
| 1 | Kernel (Rust, Arrow or DuckDB) | The strategy has an operator for this column type and config | none |
| 2 | Python on the same batches | The strategy is row-local and has no operator for this config | that column only |
| 3 | Column pre-pass | The strategy needs the whole column (`shuffle`, `geo_generalize`, `derived_aggregate`, `grouped_series`, `joint_mask`). A first pass keeps a small state. The second pass splices it in by row offset. | one or two columns in memory, not the table |

The rule: **a column decline has column scope.** It can change the backend of that column. It cannot change the route of the table or of the job.

Only these facts can change a route: links between tables, a relationship cycle, size against the budget, and a forced mode.

Job features are not column facts, and they are not route facts either. The fidelity report, post-validation, quarantine and the vault must run on every route. Today each of them moves a linked job to `full_frame` or to a refusal (`execution/_pipeline_routing.py:147-161`).

The same rule holds for generation. A column whose kind cannot stream is held and drawn alone. The other columns of the plan stream.

### 1.6 Memory

1. Every decision carries a memory verdict. The dispatcher does not run a decision without one.
2. `chunked`, `out_of_core` and `mixed` are bounded. The record names the bound and where it comes from.
3. `full_frame` needs a `fit` verdict or a forced mode.
4. When no bounded route can take the job and `full_frame` does not fit, the router refuses before any read. The refusal carries the numbers: estimate, budget, host limit and the blocker codes.
5. One budget. The host or cgroup limit and `--max-memory` feed one number that every route respects. Today `--max-memory` sets the out-of-core budget only (`docs/execution-backends.md`, "The ceiling ignores `--max-memory`").

## 2. Invariants

Each invariant has one choke point, one sentry that walks the syntax tree or a generated artifact, and one mutation that must turn the sentry red. None relies on review. Each sentry runs in the suite the merge gate runs.

| # | Invariant | Choke point | Sentry | Mutation that must fail |
|---|---|---|---|---|
| R1 | One decider. A route, a reason or a column backend comes only from the routing package. | The `Decision` constructor and the rule list in `execution/pipeline/routing/` | AST sentry: under `src/decoy_engine`, `Decision(` is built only in that package, and no other module defines a function that returns a route name. A ratchet lists today's copies (section 3, G1 to G6). It can only shrink. | Build a `Decision` in `_pipeline_mixed_route.py` |
| R2 | Executors do not decide. | `execute_route` (`execution/_pipeline_route_dispatch.py:113`) passes each executor the decision and a narrow input | AST sentry: no executor module calls `classify_job`, `check_out_of_core_compatibility`, `cheap_admission` or a rule function, except at a registered transition point | Call `classify_job` in `physical/_compiler.py` |
| R3 | A column decline has column scope. | The decline registry (`execution/native/_route_decline_codes.py`). Each code has a scope: column, table or job. The rule list takes only table and job facts. | Generated contract test: every strategy on every route resolves to tier 1, 2 or 3. The count of cells that decline the route starts at 55 (`docs/plans/2026-12-10-routing-1x.md` section 2) and can only go down. At the end it is 0. | Give a column-scope code to the route rule as an input |
| R4 | One record, read only. | One builder for the record. `route_summary` reads it. | Engine: each boundary-corpus scenario asserts that the label, `--json`, the evidence file and the record agree. CLI: no route or backend name literal outside the one renderer. | Compute a label from a metrics block in the CLI |
| R5 | The plan shown is the plan run. | `--explain-plan` calls the same rule list on the same facts | Corpus test: the record printed before the run equals the record after it, except executed backends and transitions | Let `--explain-plan` read `ExecutionPlan.mode` |
| R6 | The record is value-free. | The record type. Every string field is a registered code, an enum member or a config name. | Schema test over the type, and a canary test: a run over data that holds marker strings has no marker in the record, the logs or a refusal message | Add a free-text field that copies an exception message |
| R7 | No run without a memory verdict. A capacity refusal has numbers. | `execute_route` checks the verdict. One factory builds capacity refusals and requires the byte counts as integers. | AST sentry: a capacity reason code is raised only through the factory. Corpus test: every route has a verdict. | Dispatch a `full_frame` decision whose verdict is `unknown` and not forced |
| R8 | The route set is closed. | One enum of routes | Frozen-set sentry in the style of `tests/sentry/test_reason_baseline_frozen.py`. A retired route leaves a tombstone. | Add a fifth route name |
| R9 | The route contract cannot drift. | One table generated from the rule list: job shape, route, reason code, blockers | CI regenerates the table and compares it with the copy in `docs/execution-backends.md` | Change a rule and leave the doc |
| R10 | A source is parsed once before masking. | One source reader. The record holds `parse_passes` per table. | Corpus test with a loader spy: at most one full parse per table and format | Count CSV rows with a second full parse |
| R11 | A forced mode forces or fails. | The first rules of the list | The contract table has a row for each forced mode with each failing condition | Let a forced `out_of_core` fall through to `full_frame` |

Proof method for every slice that touches routing: the boundary corpus and its diff budget (`docs/plans/2026-12-10-routing-1x.md` section 4, built as engine PR #1042). A slice may change a recorded result only where its budget allows.

## 3. Today against the end state

"Closed by" names a roadmap row or a plan. "No row yet" means nothing on the roadmap covers the gap.

### 3.1 Who decides

| # | Gap | Where | Closed by |
|---|---|---|---|
| G1 | The route is derived in eight places. The list is in revision 2 of the routing 1.x plan (`14867b98`, section 3.3). The router itself takes 25 arguments. | `execution/_pipeline_routing.py:288`, `:183`; `execution/_transforms_admission.py:64`; `execution/pipeline/_route_decision.py:17` | ROUTE-RULES (plan needed) |
| G2 | Stream mode builds its own decision. | `execution/pipeline/_stream.py:189`, `:269` | ROUTE-RULES |
| G3 | The physical compiler selects the route and the chunk class again. | `execution/physical/_compiler.py:81`, `:116`, `:267` | ROUTE-RULES |
| G4 | The capacity and estimate callers call the router with other arguments. | `execution/capacity.py:371`, `:432`; `execution/_job_estimate.py:168` | ROUTE-RULES |
| G5 | The unified slice decides its own admission inside the full-frame executor. | `execution/_unified_slice_admission.py:226-281` | ROUTE-RULES; UNIFIED-MULTI-TABLE edits it first |
| G6 | The chunk decision is a second layer. `chunked` is not a route. | `execution/_pipeline_chunk_route.py:44` | ROUTE-RULES for the fold. The route name has no row yet. |
| G7 | Each table group cannot take its own route. A job has one layer-1 route. | `execution/_pipeline_routing.py:315` | No row yet |

### 3.2 What the outputs show

| # | Gap | Where | Closed by |
|---|---|---|---|
| G8 | No single record. Nine metrics blocks, with a shape that differs by route. | `quality_metrics` blocks listed in `docs/plans/2026-12-10-routing-1x.md` section 16 | No row yet (new row ROUTE-RECORD) |
| G9 | The CLI derives its route label from metrics blocks. It disagrees with the engine on chunked and mixed jobs. | `CLI:src/decoy/_native_gate.py:327`; `CLI:src/decoy/cli/run/_render.py:192` | ROUTE-LABEL-TRUTH is closed and ROUTE-LABEL-TRUTH-HARDEN is open. Neither removes the copy. V1 item V1-2. |
| G10 | `--explain-plan` prints the chunk classifier's answer (`pandas_fallback`) for a job that ran sequential. | `execution/_planner.py:294` | No row yet. V1 item V1-2. |
| G11 | The reason a job did not take a faster route is in internal metrics only. | `out_of_core_declined` block | No row yet (ROUTE-RECORD) |
| G12 | The backend of a column is not in any normal output. Nothing is recorded on `full_frame` or for generated columns. | `docs/plans/2026-10-05-unified-route-evidence.md` covers the unified slice only | No row yet (ROUTE-RECORD) |
| G13 | Run events and stage times: 78 s of the 180 s standard run has no name in any output. | the audit findings file named in section 0 | No row yet |

### 3.3 A column moves a table or a job

| # | Gap | Where | Closed by |
|---|---|---|---|
| G14 | One strategy outside the out-of-core set sends the whole linked job to `sequential`. | `execution/out_of_core/_compat.py:65`, `:81`, `:107`; `execution/_pipeline_routing.py:462-465` | Per strategy: OOC-QUARANTINE, OOC-DATE-BUCKET, OOC-NATIVE-GAPS, OOC-WHOLE-COLUMN, TOKENIZE-ROUTES, EXPR-ENGINE. The general tier-2 rule has no row yet (new row OOC-COLUMN-FALLBACK). |
| G15 | `from_parent` is not in the out-of-core set. This is the block on the standard job. | `execution/out_of_core/_compat.py:65` | No row yet |
| G16 | Only `hash`, `redact`, `truncate` and `passthrough` may mask a parent key on out-of-core. Some key types are rejected. | `execution/out_of_core/_compat.py:41`; `execution/_pipeline_routing_fk_dtype.py` | No row yet (old on-demand list only) |
| G17 | On the chunked lane, any relationship sends every column of the table to the pandas chunk oracle. | `execution/native/_dispatch.py:252-262` | FK-CHUNKED-NATIVE |
| G18 | A whole-column strategy takes its table off the chunked lane. | `execution/_chunked.py:363` | WHOLE-COLUMN-PREPASS, EXPR-ENGINE, NESTED-JSON-NATIVE, TOKENIZE-BATCH |
| G19 | The legacy chunked entry never mixes backends in a table. | `execution/native/_chunked_entry.py:453` | No row yet (delete the entry; STRUCTURE-REVIEW can take it) |
| G20 | The unified slice is all or nothing. One declined column sends every column to pandas. | `execution/_unified_slice_admission.py:495` | PER-COLUMN-ROUTING-S2 (`hash`), then FF-NATIVE-SEAM |
| G21 | The unified slice takes one table, and declines a fidelity report, post-validation and quarantine. | `execution/_unified_slice_admission.py:266-281` | UNIFIED-MULTI-TABLE |
| G22 | In generation, columns outside the admission list are held and the rest stream (engine #1008). The other admission rules still send a plan to the whole-table path. | `generation/_admission.py:10`, `:148`; `generation/_streamed.py:342` | GEN-PER-COLUMN-REST |
| G23 | A generated null or a zero-row table declines the mixed route for the whole job. | `execution/_mixed_admission.py:250` | MIXED-ARROW-ECHO |

### 3.4 A job feature or a shape moves a job

| # | Gap | Where | Closed by |
|---|---|---|---|
| G24 | A fidelity report or post-validation moves a linked job to `full_frame`. From 3M rows the job is refused. | `execution/_pipeline_routing.py:151-154` | No row yet. UNIFIED-MULTI-TABLE covers jobs with no relationship only. |
| G25 | A vault writer or a resident post-scan does the same. One vault case is lifted. | `execution/_pipeline_routing.py:155-159`, `:334-349` | Phase D slices D3a and D3b, state to confirm |
| G26 | A lazy source with table transforms on a linked job goes to `sequential`. Out-of-core declines transforms. | `execution/_pipeline_routing.py:405`; `execution/_transforms_admission.py:362-383` | No row yet |
| G27 | Under `auto`, a linked table with join-free keys never reaches the chunked lane. | `execution/pipeline/_stream.py:189` | No row yet |
| G28 | A relationship cycle has no bounded route. | `execution/_pipeline_routing.py:77` | Kept as it is (decided 2026-10-13). It ends as `full_frame` when it fits and a refusal with numbers when it does not. |
| G29 | The route depends on row-count thresholds beside the byte estimate. | `execution/_planner.py:111`; `execution/_pipeline_routing.py:491-557` | No row yet. ROUTE-RULES keeps the thresholds on purpose. |

### 3.5 Memory and input

| # | Gap | Where | Closed by |
|---|---|---|---|
| G30 | `sequential` is chosen with no memory check. The kernel kills the job with no message. | `execution/_pipeline_routing.py:465`, `:494` | No row yet. V1 item V1-1. |
| G31 | A capacity refusal on a linked job carries no byte counts. | `execution/_pipeline_routing.py:477-489`, `:526-556` | No row yet. V1 item V1-1. |
| G32 | `--max-memory` does not move the full-frame ceiling. | `docs/execution-backends.md`, "The ceiling ignores `--max-memory`" | No row yet (logged for 2.0) |
| G33 | The out-of-core reorder driver holds one entry per distinct parent key. | `execution/out_of_core/_route_policy.py:95` | Phase D slices D4a to D4c, state to confirm |
| G34 | CSV input is parsed twice before masking: once to count rows for the router, once to load. | the audit findings file, section 4 item 3; the count rule is described at `execution/_pipeline_routing_signals.py:129-141` | No row yet. V1 item V1-3 if approved (D-3). |

Count: 34 gaps. 17 have a row or a plan: G1 to G6, G9, G14, G17, G18, G20 to G23, G25, G28 and G33. For G6, G9 and G14 the row covers only part of the gap. 17 have no row yet: G7, G8, G10 to G13, G15, G16, G19, G24, G26, G27, G29 to G32 and G34.

## 4. Where every existing plan fits

### 4.1 The 14 routing plans

| Plan | Status on main | Verdict | Note |
|---|---|---|---|
| `2026-07-10-oom-avoidance-routing-redesign` | Draft. Its byte estimator shipped and is the default. | Fold in | Its estimator is the source of the memory verdict. Its row-count fallback and its two flags do not survive (G29). |
| `2026-09-03-p4-task7-route-seam` | Built (#126) | Keep | The join-driver choice inside `out_of_core`. It is not a route choice. ROUTE-RULES renames its `RouteDecision`. |
| `2026-09-04-native-route-production-seam` | Built | Superseded | The lane it built was deleted by the 2026-09-20 plan. |
| `2026-09-05-native-route-wider-types` | Built | Superseded | Same. |
| `2026-09-18-route-activation` | Superseded | Superseded | Replaced by `2026-09-20-unified-slice-activation`. |
| `2026-09-20-task-4.7-delete-native-route` | Built | Keep | The model for retiring a route: delete it and leave tombstones. |
| `2026-10-05-unified-route-evidence` | Built | Fold in | Its planned and executed backend keys become the `columns` block of the record, on every route. |
| `2026-10-10-phase-d-fk-routes-program` | Plan, partly built | Fold in, with a change | Its out-of-core work is the core of the end state. Its remaining sequential work (D2c) stops. |
| `2026-10-10-r3-run-context-route-executors` | Built (#235) | Keep | `execute_route` is the one dispatcher of R2. Its baselines are the start of the boundary corpus. |
| `2026-10-14-gap6-prefer-bounded-fk-routing` | Built (#258) | Fold in, with a change | Preferring a bounded route matches. Its sequential arm has no memory verdict (G30). |
| `2026-11-21-doc-drift-routes` | Built (#755) | Superseded | Replaced by the generated contract table (R9). |
| `2026-11-22-expect-off-route` | Plan, slices merged (#812, #855) | Keep | Validators run on every route. It is the model for G24. |
| `2026-12-10-routing-1x` | Plan | Keep, with changes | See 4.2. |
| `native-throughput-phase0-route-inventory` | Record | Keep as history | Replaced as a reference by the contract table. |

Related plans that are not in the 14: `2026-11-19-nonfk-oom` (built, #816) gives the memory verdict for jobs with no relationship and is kept. `2026-09-09-execution-consolidation-and-native-throughput` is background. Plan branches `plan/per-column-routing`, `plan/gen-per-column`, `plan/route-label-truth` and `plan/route-coverage-ph2` hold the row plans named below.

### 4.2 Open slices

| Slice | Matches the end state? | What must change |
|---|---|---|
| C0, the boundary corpus (PR #1042) | Yes | Nothing. It is the proof for every later step. A later tests-only slice adds scenarios that compare the record with the outputs (R4, R5). |
| FK-CHUNKED-NATIVE (F0 to F2) | Yes | It applies the column rule on linked tables. On its own it pays off only under `execution_mode="stream"`, because `auto` never reaches the lane (G27). Add a slice F3 that lets `auto` choose the lane. Its invariant "the legacy entry runs today's code" holds until the legacy entry is deleted (G19). |
| PER-COLUMN-ROUTING-S2 (P0 to P3) | Yes for the column backends. No for the carrier. | P2 keeps the pandas frame as the carrier and lets the `hash` handler call the kernel. The end state carries Arrow and uses Python for single columns. Accept P2 as planned: it has a ship rule (wall-time ratio 0.8 or less) and a rollback. Do not start FF-NATIVE-SEAM N2 to N6 on the pandas carrier. Decide the carrier in the FF-NATIVE-SEAM plan, after UNIFIED-MULTI-TABLE shows how many jobs still reach the adapter. |
| UNIFIED-MULTI-TABLE (U0 to U3c) | Yes | It makes the slice the main path of `full_frame` and routes per table. Its per-table rule goes in `cheap_admission`, which is on the executor side. That is a known interim copy. ROUTE-RULES moves it whole. |
| ROUTE-RULES (plan needed; design of record is revision 2 of the routing 1.x plan at `14867b98`, sections 3 to 5) | Yes, and it must grow | Its guarantee "no routing outcome changes" stays for its own slices. Its `Decision` needs these additions: `chunked` as a route name; a route per table group; a `columns` block; a `memory` block; blockers per table (its `disqualifiers` tuple already holds all of them at once). Its non-goal "removing row-count routing" moves to a later slice (G29). Its sentry becomes R1 and R2. |
| TNR-PLAN | Yes | Already folded into ROUTE-RULES (decided 2026-12-10). The record of 1.3 is the "one immutable plan" the audit asks for. |
| TNR-ROUTES | Yes | Wave 1 may run at any time. Wave 2 waits for ROUTE-RULES, as planned. |

### 4.3 Plans and rows that conflict

1. **The coverage target counts routes that go away.** The routing 1.x coverage table has 175 cells: 25 strategies on 7 routes. In the end state `sequential` retires, the pandas adapter and the unified slice are one route, and `mixed` equals `chunked`. The target becomes 25 strategies on 4 lanes: chunked, linked chunked, out-of-core and full-frame. That is 100 cells.
2. **Rows that add sequential cells.** ARROW-MOVE, CODE-SET-OPERATOR, TOKENIZE-ROUTES, EXPR-ENGINE, WHOLE-COLUMN-KERNELS and NESTED-JSON-NATIVE each list a cell on the sequential route. Those 13 cells should be dropped from their rows. The remaining D2c work of the Phase D program is in the same class.
3. **OOC-WHOLE-COLUMN is marked low priority** because "these jobs run bounded on SEQ today". They do not run bounded, and the row blocks the retirement of `sequential`. Its priority goes up.
4. **FF-NATIVE-SEAM N2 to N6** put kernels behind pandas handlers. See 4.2.
5. **OOC-DATE-BUCKET alone does not free the standard job.** The job also needs `from_parent` (G15), which no row covers.

## 5. Build order

### 5.1 In V1

The V1 bar is a function break, data loss or a leak. Three routing items meet it or are docs only. Each is one small PR. None changes which route a job takes.

| Item | What | Size | Why V1 |
|---|---|---|---|
| V1-1 | Before `auto` returns `sequential`, price the largest mask table held whole against the host limit, with the lower bound the check for jobs with no relationship already uses (`docs/execution-backends.md`, "Large jobs with no foreign keys"). Above the limit, refuse before the read with a capacity code and byte counts. Add the estimate and the budget to the two existing `fk_full_frame_oom_risk_rejected` messages. | Engine, one PR | A silent kill is a function break (G30, G31) |
| V1-2 | `--explain-plan` and the run card read `route_summary`. The chunk classifier's `pandas_fallback` is shown as the chunk class and never as the route. The CLI field `native.applicable` is derived from the executed backends or renamed. | CLI, one PR; engine only if a field is missing | A wrong statement about what ran (G9, G10) |
| V1-4 | Contract notes before the freeze, docs only: `execution_mode="sequential"` is deprecated; the per-route metrics blocks are not a stable contract; `--max-memory` may refuse more jobs in 1.x. | Docs, one PR | After the freeze each of these is a 2.0 break (D-1, D-4, D-5) |

V1-3, read CSV once, is a speed fix and does not meet the bar. It is in V1 only if D-3 is answered yes.

Two audit findings are V1 work but not routing: the `leakage` warning from `--post-validate`, and the `--json --post-validate` crash. They are tracked outside this document.

### 5.2 Step 5 of the master sequence

Smallest safe steps first. Each step names what it unlocks.

| Step | Work | Unlocks |
|---|---|---|
| 1 | C0: merge PR #1042 | The proof for every later step |
| 2 | ROUTE-RECORD R1: the record type and its one builder, filled from today's `RouteDecision` and evidence blocks. No behavior change. `route_summary` reads it. | R4, R6; G8 |
| 3 | ROUTE-RECORD R2: the CLI label, `--json`, `--explain-plan` and the evidence file read the record. The CLI copy is deleted. The contract table is generated and checked. | R5, R9; G9 to G12 |
| 4 | Run events from the record: `run.route`, `run.column`, `run.refused`, `run.input`, `run.resources`, then stage times | G13. Every later speed step can be measured. |
| 5 | Two tracks side by side. Track F: FK-CHUNKED-NATIVE F0 to F2, then F3 (`auto` may choose the linked chunked lane). Track P: PER-COLUMN-ROUTING-S2 P0 to P3. | G17, G27, part of G20 |
| 6 | The out-of-core track, in this order: OOC-QUARANTINE (the row-error channel), OOC-DATE-BUCKET, `from_parent` on out-of-core, then OOC-COLUMN-FALLBACK (tier 2 for any row-local strategy), then OOC-NATIVE-GAPS | G14, G15. The standard job leaves `sequential`: toward 65 s and 2 GB. |
| 7 | UNIFIED-MULTI-TABLE U0 to U3c | G21 |
| 8 | ROUTE-RULES, with the additions of 4.2. Write its plan after U3b, as decided. | R1, R2, R8, R11; G1 to G6 |
| 9 | Job features on bounded routes: the fidelity report and post-validation for linked jobs; table transforms on out-of-core; the parent-key surface | G16, G24, G26 |
| 10 | `auto` stops choosing `sequential`. A job that still needs it is refused with numbers and blocker codes. | R7 on every route |
| 11 | WHOLE-COLUMN-PREPASS, then OOC-WHOLE-COLUMN (tier 3) | G18; R3 count toward 0 |
| 12 | Each table group takes its own route. One byte rule replaces the row thresholds. One memory budget. | G7, G29, G32 |
| 13 | Delete `sequential`, the legacy chunked entry and the pandas adapter as a table path. Tombstone their reason codes. TNR-ROUTES wave 2. | The four-route set of 1.4 |

Steps 5 and 6 can swap if capacity is short. Step 6 gives the larger gain on the standard job. Step 5 is already planned and gated.

Rule for steps 5 to 7, which run before ROUTE-RULES: a slice that needs new decision logic puts it in a pure function that takes facts and returns a verdict. The slice adds no new decision site. The R1 ratchet enforces this from step 2 on.

## 6. Open decisions

Each has a recommended answer. None is decided here.

| # | Question | Recommended answer |
|---|---|---|
| D-1 | Does `sequential` retire as a public `execution_mode` value? | Yes. Mark it deprecated in the compatibility contract before the 1.0 freeze (V1-4). `auto` stops choosing it at step 10. Remove the value at step 13. |
| D-2 | `mixed` has two meanings today: a generate-and-mask job, and a table that ran kernel and Python columns ("chunked stream (mixed)"). Which words does the run card use? | Keep `mixed` for the job type only. Call a table with two backends `split`. When mask tables take different routes, the card shows one line per table. |
| D-3 | Does "read CSV once" go in V1? | Yes, if it fits one small slice (count rows during the load, or route from the byte estimate that already exists). It does not meet the V1 bar by itself, but CSV is a common input and the gain is about 60 s on the 10M job. If it is larger than one slice, it is the first item of step 5. |
| D-4 | Does `--max-memory` cap every route? | Yes, in 1.x (step 12). Say so in the contract before the freeze, because more jobs will be refused. |
| D-5 | What happens to the per-route metrics blocks? | Mark them unstable before the freeze. Derive them from the record through step 8. Remove them at step 13. |
| D-6 | Is the coverage goal measured on the end-state routes (100 cells) and not on today's seven (175 cells)? | Yes. It stops new kernel work on a route that retires and drops 13 sequential cells from six rows. |
| D-7 | In V1, does the engine refuse a `sequential` job only when the lower bound is above the host limit, or also when the fit is unknown? | Only when it is certain (lower bound above the limit). An unknown fit runs and prints one line with the numbers. This matches the rule for jobs with no relationship. |
| D-8 | A job killed by the kernel can print nothing. Does the product get a "killed" message? | In 1.x: write a run marker at start, and let the next CLI call report the last stage, the peak memory and the limit. V1 has the preflight refusal only. |
| D-9 | The fidelity report and post-validation on linked tables are refused from 3M rows. Is a better message enough for V1? | Yes. V1: the refusal message gets its numbers (V1-1). The route fix is step 9. |

## 7. Not decided here

- Whether `full_frame` later becomes `chunked` with one chunk. The end state works with either.
- The module layout inside `execution/pipeline/routing/` beyond the ROUTE-RULES design of record.
- Kernel work per strategy. The coverage table and its rows own that.

## 8. Reuse inventory

What exists on main and is kept. No part of the end state needs a new dependency.

- The one dispatcher, `execute_route` (`execution/_pipeline_route_dispatch.py:113`).
- The byte estimator and the fit verdict with its three outcomes (`execution/_pipeline_routing_signals.py:353-361`; `docs/execution-backends.md`, "Large jobs with no foreign keys").
- The typed decline record and its registered codes (`execution/native/_route_decline_codes.py`).
- `route_summary` and its executed-backend view (`execution/pipeline/_route_summary.py:72`, `:336`).
- The per-column split on the chunked lane (`execution/native/chunked/_mixed_route.py:217`) and the held-column plan in generation (`generation/_streamed.py:342`). Both already apply the column rule of 1.5.
- The planned and executed backend keys of the unified slice evidence (`docs/plans/2026-10-05-unified-route-evidence.md`).
- The boundary corpus, its comparator and its diff checker (engine PR #1042).
- The ROUTE-RULES design of record: facts, rules, lanes, transitions and the compiler handoff (revision 2 of the routing 1.x plan at `14867b98`, section 5).

## 9. Acceptance tests, red first

This document orders no build, so it adds no test. It fixes the tests each row's plan must write before its behavior slice. Each one fails on main today.

| Test | Fails on main because | Row that turns it green |
|---|---|---|
| The standard job under `auto` takes a bounded route | It takes `sequential` (G14, G15) | step 6 |
| A linked job with one Python-only column keeps its route, and only that column reports a Python backend | The job moves to `sequential` | OOC-COLUMN-FALLBACK |
| The record printed by `--explain-plan` equals the record of the run | `--explain-plan` reads the chunk class (G10) | V1-2, then ROUTE-RECORD R2 |
| The run card label equals the engine route for a chunked job and a mixed job | The CLI derives its own label (G9) | V1-2 |
| The standard job under a host limit below its lower bound is refused before the read, with byte counts | The job starts and is killed (G30) | V1-1 |
| A CSV job parses each source once before masking | It parses twice (G34) | V1-3 |
| A run over data with marker strings leaves no marker in the record, the logs or a refusal | The record does not exist | ROUTE-RECORD R1 |

Hostile inputs every row plan must include: a job at each side of every size threshold; a job whose transform changes the row count across a threshold; a forced mode with each failing condition; a column that declines at run time after its table started.

## 10. Enumerations

Filled from the code at the base commit.

### Exit paths

- A forced mode that the job cannot take raises a typed error (`execution/_pipeline_routing.py:379`, `:384`, `:389`, `:397`).
- A lazy job with transforms and no bounded route raises (`execution/_pipeline_routing.py:262-267`).
- A linked job that fits no route raises `fk_full_frame_oom_risk_rejected` (`execution/_pipeline_routing.py:478`, `:527`, `:543`).
- A job with no relationship that does not fit raises `nonfk_full_frame_capacity_exceeded` (`docs/execution-backends.md`, "Large jobs with no foreign keys").
- A stream request that cannot stream raises `streaming_unavailable` (`execution/pipeline/_stream.py:129`).
- A mixed job that declines after generation falls back to `full_frame` (`execution/_pipeline_mixed_route.py:114`). In the end state this is a transition.
- The unified slice declines and the pandas adapter runs the table (`execution/_pipeline_full_frame.py:131`, `:166`). In the end state this is a column fallback.

### Routes

- Layer 1 today: `full_frame`, `sequential`, `out_of_core`, `mixed` (`execution/_pipeline_routing.py:315`).
- Sub-paths of `full_frame` today: unified slice, chunked lane, pandas adapter (`execution/_pipeline_full_frame.py:131`, `:166`).
- Stream today: chunked lane, linked chunked split, forced out-of-core (`execution/pipeline/_stream.py:313`).
- Generation today: streamed core and whole-table path (`generation/_admission.py:10`).
- End state: `chunked`, `out_of_core`, `mixed`, `full_frame` (1.4).

### FK shapes

- Single-column edge with a join-free key: `chunked` in the end state; `sequential` or `out_of_core` under `auto` today.
- Single-column edge that needs a join, and a multi-parent child: `out_of_core` (`docs/execution-backends.md`, "The two routing layers").
- Composite key: refused by the chunked gate (`execution/_chunked.py:139`); the out-of-core state is for its row plan to confirm.
- Self-referencing key: not out-of-core compatible today, so it goes to `sequential`. It needs a row before step 10.
- Cross-table cycle: `full_frame` when it fits, else a refusal (`execution/_pipeline_routing.py:77`). Unchanged.
- Key type the joiner rejects: `sequential` today (`execution/_pipeline_routing_fk_dtype.py`); gap G16.

### Fields

- `RouteDecision` today (`execution/_pipeline_context.py:148`): replaced by the record of 1.3.
- `RouteSummary` (`execution/pipeline/_route_summary.py:72`): becomes a view of the record.
- `ExecutionResult`: no field is added or removed by this document.
- New in the record: `job`, `tables`, `columns`, `memory`, `input`, `resources`, `transitions` (1.3).

### Output surfaces

- `quality_metrics` blocks: derived from the record, then removed (D-5).
- The CLI run card, `--json`, `--explain-plan`, the evidence file: readers of the record (1.3).
- Refusal messages: one factory, with numbers (R7).
- Log lines and run events: codes, counts, times and config names only (R6).
- Progress events, stdout and output files: N/A, the route design adds and changes none of them.

## 11. Class table

The recurring defect classes, checked against the end state. Row plans repeat this table for their own slices.

| # | Class | Applies to | Structure that closes it | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the record, run events, refusal messages | the record type admits only registered codes, enum members, numbers and config names (R6) | the schema test and the canary test of R6 | add a free-text field that copies an exception message |
| 2 | Cleanup on an exit path | N/A: this document moves no sink, file or publish step. Each row plan that changes when a route fails owns this class. | the existing publish context, unchanged | the failure traces of the boundary corpus | N/A: nothing is opened or closed here |
| 3 | State machine and concurrency | transitions on the record | the record is frozen; a transition makes a new record through one function; executed columns do not change | a test that each run-time change appends exactly one transition | mutate the record in place in an executor |
| 4 | Route parity and silent fallback | every route and every column tier | every fallback is a registered code in the record, at column, table or job scope (R3); the contract table is generated (R9) | the contract test of R3 and the drift check of R9 | let a column fall back with no code |
| 5 | Referential integrity | linked tables on `chunked` and `out_of_core` | key columns keep their guarded path; only a join-free key reaches `chunked` (1.4) | the FK scenarios of the boundary corpus; each row plan adds its shapes (section 10) | send a key that needs a join to `chunked` |
| 6 | Untrusted producer | N/A: the design adds no child process, parser or extension entry. Kernels are the ones called today behind their existing checks. | the existing companion gates | the existing companion gate tests | N/A: no new producer |
| 7 | Check then use (TOCTOU) | facts gathered before a read and used after it | facts are built again at each stage and are never carried across a read (ROUTE-RULES design of record); a late fact is a transition | a test with a table whose transform moves its row count across a threshold | reuse stage-0 facts at stage 2 |
| 8 | Weak tests and overclaimed evidence | every row plan | a scenario shows on main that it reaches its route before the behavior slice (the reach witness of the boundary corpus) | the corpus witness test | assert a route without running the job |
| 9 | Behavior-preserving refactor drift | ROUTE-RECORD R1, ROUTE-RULES | the corpus, the budget and the checker; a slice that says "no change" leaves every baseline byte-identical | `scripts/dev/check_boundary_diff.py` (PR #1042) | change one recorded field in a no-change slice |
| 10 | Frozen contract drift | `execution_mode` values, reason codes, metrics keys | each change is named in section 12 and made before the freeze or behind a tombstone | `tests/sentry/test_reason_baseline_frozen.py`, the public API test | rename a registered route reason code |

## 12. Frozen contracts and compatibility

The compatibility contract becomes binding when the release phase flips to GA. These surfaces change on the way to the end state. Each needs a note before the freeze (V1-4) or it becomes a 2.0 break.

| Surface | Change | When |
|---|---|---|
| `execution_mode` value `sequential` | deprecated, then removed | note in V1; removal at step 13 (D-1) |
| The route value reported for a chunked run | `chunked`, where it is `full_frame` today | ROUTE-RECORD R2 |
| Per-route `quality_metrics` blocks | marked unstable, derived, then removed | note in V1; removal at step 13 (D-5) |
| `--max-memory` | caps every route | note in V1; step 12 (D-4) |
| Route reason codes of retired routes | tombstoned, as the 2026-09-20 route deletion did | step 13 |
| `run_pipeline` signature | no change in this document | none |

Output values do not change because of routing. A column that moves from a Python handler to a kernel follows the values rule of the routing 1.x plan (section 4.1).

## 13. Pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| The record becomes a ninth copy beside the eight | a reader still derives a label | R4 and the R1 ratchet; step 3 deletes the CLI copy in the same slice that adds the reader |
| Tier 2 on out-of-core is slower than `sequential` for some job | wall time goes up on a corpus bench | each step-6 slice ships with a wall-time and peak-memory bench on the standard job; `auto` keeps `sequential` until step 10 |
| `sequential` cannot retire because one shape has no bounded answer | the refusal count at step 10 is not zero on the QA corpus | step 10 waits for step 9; a shape with no answer is listed with its blocker code and kept as a refusal only by decision |
| The memory verdict refuses jobs that would have run | new refusals on jobs that pass today | V1 refuses only on a certain lower bound (D-7) |
| Slices before ROUTE-RULES add decision sites | the R1 ratchet count goes up | the ratchet blocks the merge |
| This document goes stale | a slice plan cites a route or a gap that no longer exists | each merged routing slice updates the gap table of section 3 in its docs step |

Rollback: every step of 5.2 is one or more slices with their own revert. Steps 2 to 4 change outputs only. Step 10 is one rule and can be reverted alone. Step 13 is a deletion and is last for that reason.
