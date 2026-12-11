Status: proposal

# Routing end state: one router decides how a job runs

Date: 2026-12-11. Revision 3 (section 14 lists what changed). Base: engine `origin/main` `cff935f5d`. This document changes no code.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: guarantee, choke point, established solutions), `architecture.md`, `cross-cutting-concerns.md`, `documentation.md`; engine `docs/execution-backends.md`; `docs/plans/2026-12-10-routing-1x.md`.

Anchors: a path with no prefix is under `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit.

Risk: this document is R1 (docs only). The work it orders is R2, slice by slice, each with its own plan.

## 0. Why this document exists

Since July 2026 the repository has taken 14 routing plans (section 4). Each one closed the next gap. None states the finished design, so each new finding starts the design debate again.

This document states the finished design. Every routing slice builds toward it. A slice that moves away from it needs a reviewed edit to this document first.

Direction (decided 2026-12-11):

1. The router determines how a job runs: the job type, the route and the backend of each column. No later stage decides the route again.
2. A column does not limit the route of its table or of the job. A column that cannot run on a kernel falls back alone. Only a real data dependency can set a route (1.5).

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
| Facts | A frozen value built from the config, the plan, the source footers and the host. It holds no data values and no strategy names. One fact builder turns the strategy-dependency registry (1.5) into table facts. |
| Rules | One ordered rule list. It reads facts and returns a decision or a typed refusal. |
| Decision | One frozen record. The executors, the outputs and the tests read it. |

```mermaid
flowchart LR
  C[config, plan, footers, host limits] --> F[facts]
  F --> R[rules]
  R -->|capacity refusal| X[typed error]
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

1. **Job type.** Mask, generate, or both. It comes from the table kinds. It is a field of the job, not a route.
2. **Table groups.** Tables joined by relationships form one group. A table with no relationship is a group of one. Each group gets its own route. One group never sets the route of another.
3. **Route per group.** From group kind and table facts: links, `needs_join` (1.5), cycles, size against the memory budget, and the forced mode. The rules read no strategy name and no backend capability.
4. **Backend per column.** A kernel or Python (1.5).
5. **Memory verdict.** The available estimate, the budget, the host limit and the result (1.6).

### 1.3 The decision record

One record per run. It is value-free. Table and column names are config names.

| Block | Fields |
|---|---|
| `job` | type (mask, generate, both), requested mode, table counts |
| `tables` | per table: kind, group, route, reason code, `needs_join`, rows, whether the count is exact, blockers (the codes that kept the table off a faster route) |
| `columns` | per table and column: strategy, dependency class, planned backend, executed backend, fallback code |
| `memory` | per group: fixed bound, priced unbounded parts including live output bytes, estimate bytes, budget bytes, host limit bytes, limit source, verdict (`fit`, `insufficient`, `unknown`) |
| `input` | per table: format, bytes, number of parse passes |
| `resources` | threads and their source |
| `transitions` | ordered records of changes after the decision, each with a registered code |

The record holds no job-level route. The job-level label is a view that one function derives: the route when every group shares it, else one line per table. The card shows the job type with the route. It labels a table with both kernel and Python columns `split`.

Readers. Each one only reads the record and derives nothing:

- the CLI run card and its route label
- `--json`
- `--explain-plan`, which prints the record before the run. Executed backends and transitions are empty then.
- the evidence file
- log lines and run events (`run.route`, `run.column`, `run.refused`)

`route_summary` (`execution/pipeline/_route_summary.py:336`) becomes a view of the record. The per-route `quality_metrics` blocks (`execution`, `chunked_route`, `unified_slice_activation`, `out_of_core_declined` and the others) are derived from it during the move and removed after it (D-5, decided 2026-12-11).

### 1.4 The fixed route set

Three routes, one enum. The set is closed. A route belongs to a table group. Mask groups and generate tables use the same enum.

| Route | Its job | Memory | On main today |
|---|---|---|---|
| `chunked` | Work on a table in row batches. Mask: a table with no relationship, each table of a multi-table job with no relationship, and a linked mask group whose `needs_join` fact is false. Generate: the streamed core. | A fixed bound (the chunk size) plus priced parts (1.6) | Not a route name. For masking it is `full_frame` with a `route_chunked` flag set in a second layer (`execution/_pipeline_chunk_route.py:44`, `execution/_pipeline_context.py:148`), plus a separate stream decision (`execution/pipeline/_stream.py:313`). For generation it is the streamed core (`generation/_streamed.py:214`). |
| `out_of_core` | Join a linked mask-only group whose `needs_join` fact is true. DuckDB does the join and spills to disk. Kernels run per batch. | A fixed bound (the budget) plus priced parts (1.6) | A layer-1 route (`execution/_pipeline_routing.py:432`, `:463`, `:492`). One unsupported strategy declines the whole job (`execution/out_of_core/_compat.py:65`, `:81`, `:107`). |
| `full_frame` | A small group. Whole tables stay in memory as Arrow. It is also the route for a relationship cycle, for whole-table generation, for a connected generate-and-mask group that needs a join and fits, and for the forced override. | Not bounded. Admitted only when the memory verdict is `fit`, or when forced. | A layer-1 route with three sub-paths tried in order: the unified slice (`execution/_pipeline_full_frame.py:131`), the chunked lane, and the pandas adapter (the generate-and-mask step called at `execution/_pipeline_full_frame.py:152`). |

What changes against main, from the code:

1. **`chunked` becomes a named route.** Today the engine reports `full_frame` for a chunked run and the CLI builds its own label (`CLI:src/decoy/_native_gate.py:327`). That is why the two outputs disagree.
2. **`full_frame` becomes one path.** The unified slice is the route. The pandas adapter stops being a sub-path that takes the whole table. It becomes the Python backend for single columns (1.5).
3. **A linked mask group has two bounded routes.** One with no join need runs on `chunked`. The lane exists on main but only `execution_mode="stream"` reaches it (`execution/pipeline/_stream.py:189`, `fk_split`). The audit measured a join-free form of the standard job at 65 s and 1.6 GB against 180 s and 9.2 GB.
4. **`mixed` stops being a route.** Today it is a fourth layer-1 route (`execution/_pipeline_routing.py:403`). In the end state `job.type` is `both`, independent generate tables take `chunked` or `full_frame`, and independent mask groups keep their own routes. A connected generate-and-mask group that needs a join takes `full_frame` when the whole group fits. The existing FK bridge reads a materialized Arrow parent and resolves the child key across the whole column (`execution/_mixed_fk_bridge.py:4-10`, `:31-34`, `:82-96`). The group verdict prices both inputs. The out-of-core executor handles mask groups only. The route name `mixed` and its reason code get tombstones.
5. **`sequential` retires.**

Why `sequential` retires, from the code:

- It holds whole tables in pandas (`execution/_sequential.py:207`). `docs/execution-backends.md` calls it "O(cardinality), so still OOM-able at extreme scale". The audit measured about 0.9 GB per 1M rows. A 100M-row job would need about 90 GB.
- The router picks it with no memory check (`execution/_pipeline_routing.py:266`, `:465`, `:494`). Under an 8 GB limit the kernel killed the standard job with no message.
- It exists to catch what `out_of_core` declines: strategies outside the supported set, key types the joiner rejects (`execution/_pipeline_routing_fk_dtype.py`), self-referencing keys (`execution/out_of_core/_compat.py:528`), and lazy sources with table transforms (`execution/_pipeline_routing.py:405`). With the backend rule of 1.5, a strategy with no kernel no longer moves the job, so the first reason goes away. The others are gaps in section 3.

It retires in three steps: `auto` stops choosing it, the forced mode is removed, the code is deleted. Section 5 gives the order.

Forced modes stay. `execution_mode` can force a route or fail with a typed error. It never falls through to another route (`execution/_pipeline_routing.py:370-399`). `stream` means "a bounded route or a refusal".

### 1.5 Column facts: backend and data dependency

A column has two kinds of fact. They are kept apart, because only one of them may reach the route rules.

**(a) Backend capability. Column scope. It never moves a route.**

| Backend | When |
|---|---|
| Kernel (Rust, Arrow or DuckDB) | The strategy has an operator for this column type and config |
| Python | No operator for this config. Python runs that column only, on the same batches and with the same inputs the kernel would get. |

A backend decline has column scope. It changes the backend of that column and nothing else.

**(b) Data dependency. It becomes a table fact.**

One function in the strategy-dependency registry maps the strategy, column role and relevant config to exactly one class. It uses source facts when the class depends on type or nulls. A relationship key takes the key classification first. For payload `date_shift`, use the resolved column shape. A native date uses its typed value. A declared date uses its declared parse format. Undeclared text requires a usable `provider_config.date_format` at compile time (`execution/_strategies/_date_shift.py:103`). No case samples cells to infer a format. `bucketize` can produce different types across batches (`execution/_chunked.py:24-32`). The out-of-core gate defers both today (`execution/out_of_core/_compat.py:71-94`).

| Class | What the column reads | Examples | What the route must give it |
|---|---|---|---|
| `row_local` | its own row | payload `hash`, payload `date_shift` on a resolved `date32` or valid text with a known format, `bucketize` on a known null-free numeric column | nothing: any batch will do |
| `key_pure` | its own value, as a key | a key masked by a pure function of the value, such as `hash` with a namespace | nothing: parent and child agree with no join |
| `whole_column` | every row of the column, or of a group | payload `bucketize` unless the column is known to be null-free numeric, `shuffle`, `geo_generalize`, `derived_aggregate`, `grouped_series` | a pre-pass across batches to resolve the output type or other column state before applying it |
| `cross_table` | a row of another table | `from_parent`, a read of a parent or of a reference table (`joint_mask`), a key that is not `key_pure` | a join and any state the operation needs across batches (4.3) |

One fact builder reads the registry and the relationship edges and produces one table fact, `needs_join`. It is true when any column of the table is `cross_table`, or when an edge of the table needs a parent lookup (an orphan policy that checks the parent, for example). The same fact builder sets the group’s `needs_join` to true if any table in it has `needs_join` true. The route rules read the group fact. They never read a strategy name.

The result:

- Group `needs_join` true: a mask-only group uses `out_of_core` for a bounded join or `full_frame` when it fits. A generate-and-mask group uses `full_frame` when it fits (1.4). Neither group runs on `chunked` when it needs a join. The join of the route serves the `cross_table` columns, so `from_parent` needs no special tier.
- Group `needs_join` false: the bounded mask route is `chunked` for the whole group.
- A `whole_column` strategy does not set the route. It adds a pre-pass to the route the table already has, and its memory is priced (1.6).

This keeps the direction of section 0: the backend of a column never moves its table. Only a real data dependency can.

Job features are neither column facts nor route facts. The fidelity report, post-validation, quarantine and the vault must run on every route. Today each of them moves a linked job to `full_frame` or to a refusal (`execution/_pipeline_routing.py:147-161`).

Generation follows the same two rules. A column whose kind cannot stream is held and drawn alone, and the other columns of the plan stream. The held column is a priced part of the memory verdict.

### 1.6 Memory

1. Every decision carries a memory verdict per group. Use the shared byte estimator to price the peak live bytes in group order before dispatch. Add outputs still resident from earlier groups to the current group's peak. Include the current group's accumulating outputs and working memory at their peak overlap. Count shared buffers once. The dispatcher does not run a decision without one.
2. `chunked` and `out_of_core` have a fixed bound. They are not fully bounded. Each route reports its fixed bound and its unbounded parts through the one byte estimator (`execution/_pipeline_routing_signals.py:353`). The verdict prices the unbounded parts. It never defaults to `fit`.

| Unbounded part | Grows with | Where |
|---|---|---|
| Column pre-pass state | the rows of one or two columns | 1.5, `whole_column` |
| Vault writer | distinct values, in Python memory outside the spill budget | `execution/_pipeline_routing.py:426-430` |
| Out-of-core reorder map | distinct parent keys | `execution/out_of_core/_route_policy.py:95` |
| Held generation columns | the rows of the held columns | `generation/_streamed.py:342` |
| Resident result tables | all output buffers kept for `ExecutionResult.outputs`. With a streaming sink, charge live batch and sink buffers only for outputs streamed and released. | `execution/out_of_core/_stream_driver.py:494`, `execution/_adapter.py:54` |

3. `full_frame` needs a `fit` verdict or a forced mode. In 1.x an explicit `--max-memory` cap also applies to forced routes (D-4).
4. When no route fits, the router refuses before any read. R7 carries the byte counts, the row-threshold facts or the registered code for a refusal with neither measure.
5. A part that cannot be priced gives the verdict `unknown`. A V1 `auto` job already routed to `sequential` runs and prints the available numbers (D-7). The `full_frame` admission rule still applies.
6. One budget. The host or cgroup limit and `--max-memory` feed one number that every route respects. Today `--max-memory` sets the out-of-core budget only (`docs/execution-backends.md`, "The ceiling ignores `--max-memory`").

## 2. Invariants

Each invariant has one choke point, one sentry that walks the syntax tree or a generated artifact, and one mutation that must turn the sentry red. None relies on review. Each sentry runs in the suite the merge gate runs.

| # | Invariant | Choke point | Sentry | Mutation that must fail |
|---|---|---|---|---|
| R1 | One decider. A route, a reason or a column backend comes only from the routing package. | The `Decision` constructor and the rule list in `execution/pipeline/routing/` | AST ratchet, landed first as tests only (step 1b): it counts every site that builds a route decision or holds a route-name literal, by path, starting from today's copies (G1 to G6). A count may only go down. When ROUTE-RULES lands, the allowlist is the routing package alone. | Build a `Decision` in `_pipeline_mixed_route.py` |
| R2 | Executors do not decide. | `execute_route` (`execution/_pipeline_route_dispatch.py:113`) passes each executor the decision and a narrow input | AST ratchet, landed with R1 at step 1b: it counts the calls from executor modules to `classify_job`, `check_out_of_core_compatibility`, `cheap_admission` and the rule functions, by path. A count may only go down. At the end the only calls left are at registered transition points. | Call `classify_job` in `physical/_compiler.py` |
| R3 | A column backend never moves a route. Only `needs_join` carries a column's data dependency to the route rules. | The strategy-dependency registry and the one fact builder (1.5). The facts type has no strategy field and no backend field. | (1) A test walks the rule list and lists the fact fields each rule reads: the set must equal the declared route facts (group kind, links, group `needs_join`, cycle, size, mode), and the routing rules module holds no strategy-name literal. (2) The registry function is total over the strategy-by-role matrix and returns exactly one class. Exercise the relevant config and source facts for each role. (3) A generated contract test: baseline the count of declining cells on the 75-cell axis (4.3). It may only go down, to 0. | Class `from_parent` as `row_local`: the contract test must fail because a join-free linked table with a `cross_table` column was routed to `chunked`. Read a strategy name in a rule to fail the rule-list test. Exercise two inputs without a format. A resolved `date32` payload must compile and classify as `row_local`. Undeclared text must fail at compile time with `date_shift_requires_date_format`. Requiring a format for both or admitting both must fail the guard (`tests/native/test_date_shift_typed_declines.py:54`, `tests/physical/test_shadow_date_shift.py:917`). |
| R4 | One record, read only. | One builder for the record. `route_summary` reads it. | Engine: each boundary-corpus scenario asserts that the label, `--json`, the evidence file and the record agree. CLI: no route or backend name literal outside the one renderer. | Compute a label from a metrics block in the CLI |
| R5 | The plan shown is the plan run. | Explain and dispatch consume the same engine planning entry point | Corpus test: explain needs no executor. Its planned fields match the initial decision consumed by the run, including when a late transition changes the outcome | Let `--explain-plan` read `ExecutionPlan.mode` |
| R6 | The record is value-free. | The record type. Every string field is a registered code, an enum member or a `ConfigName`. A `ConfigName` can be built only by one constructor that checks the name is in the plan's declared table and column names. | Schema test over the type, and a canary test: a run over data that holds marker strings has no marker in the record, the logs or a refusal message | Add a free-text field that copies an exception message |
| R7 | No run without a memory verdict. | `execute_route` checks the verdict. One capacity-refusal factory takes a closed sum type. The priced case requires integer byte counts for the estimate, budget and host limit. The row-threshold case requires an integer row count, an integer threshold and an exact or estimated count kind. The factory selects the registered code from that kind. The unpriced case takes only a registered reason code. | An AST sentry checks that every capacity raise uses the factory. A factory test rejects free text in the unpriced case. Test the rendered count, threshold, count kind and code for both row-threshold refusals. Corpus tests: every route has a verdict; a job with a pre-pass column, and a job with a vault, on a bounded route carry a priced verdict, not a default `fit`. | Dispatch a `full_frame` decision whose verdict is `unknown` and not forced. Drop the pre-pass column or retained output bytes from the estimate. Use the exact code for an estimated count. Allow an unpriced refusal with free text in place of the registered code. Each mutation must fail its check. |
| R8 | The route set is closed. | One enum of routes | Frozen-set sentry in the style of `tests/sentry/test_reason_baseline_frozen.py`. A retired route leaves a tombstone. The coverage table uses the same enum as its axis. | Add a fourth route name |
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
| G6 | The chunk decision is a second layer. `chunked` is not a route, and `mixed` is one. | `execution/_pipeline_chunk_route.py:44`; `execution/_pipeline_routing.py:403` | ROUTE-RULES for the fold. The route enum of 1.4 has no row yet. |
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
| G14 | One strategy outside the out-of-core set sends the whole linked job to `sequential`. | `execution/out_of_core/_compat.py:65`, `:81`, `:107`; `execution/_pipeline_routing.py:462-465` | Per strategy: OOC-QUARANTINE, OOC-DATE-BUCKET, OOC-NATIVE-GAPS, OOC-WHOLE-COLUMN, TOKENIZE-ROUTES, EXPR-ENGINE. The general rule, Python for any `row_local` strategy on out-of-core batches, has no row yet (new row OOC-COLUMN-FALLBACK). |
| G15 | `from_parent` is not in the out-of-core set. This is the block on the standard job. It is a `cross_table` strategy, so out-of-core is the only bounded route that can serve it. | `execution/out_of_core/_compat.py:65` | No row yet |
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
| G27 | Under `auto`, a linked table with no join need never reaches the chunked lane. No `needs_join` fact exists: each gate reads strategy names itself. | `execution/pipeline/_stream.py:189`; `execution/_chunked_fk.py:67` | No row yet |
| G28 | A relationship cycle has no bounded route. | `execution/_pipeline_routing.py:77` | A decision, not a row: kept as it is (decided 2026-10-13). It uses `full_frame` when it fits. Otherwise the router issues the R7 refusal. |
| G29 | The route depends on row-count thresholds beside the byte estimate. | `execution/_planner.py:111`; `execution/_pipeline_routing.py:491-557` | No row yet. ROUTE-RULES keeps the thresholds on purpose. |
| G35 | A self-referencing key is not out-of-core compatible, so the job goes to `sequential`. | `execution/out_of_core/_compat.py:528` | No row yet (new row OOC-SELF-REF) |

### 3.5 Memory and input

| # | Gap | Where | Closed by |
|---|---|---|---|
| G30 | `sequential` is chosen with no memory check. The kernel kills the job with no message. | `execution/_pipeline_routing.py:266`, `:465`, `:494` | No row yet. V1 item V1-1. |
| G31 | A capacity refusal on a linked job carries no byte counts. | `fk_full_frame_oom_risk_rejected` at `execution/_pipeline_routing.py:268`, `:478`, `:543`; the `_estimated` code at `:527` | No row yet. V1 item V1-1. |
| G32 | `--max-memory` does not move the full-frame ceiling. | `docs/execution-backends.md`, "The ceiling ignores `--max-memory`" | Step 12 in 1.x (D-4) |
| G33 | The out-of-core reorder driver holds one entry per distinct parent key. | `execution/out_of_core/_route_policy.py:95` | Phase D slices D4a to D4c, state to confirm |
| G36 | The bounded routes have parts that grow with the data and are not priced: the pre-pass state, the vault writer, held generation columns and resident results. | 1.6 | No row yet. G33 covers the reorder map. |
| G34 | CSV input is parsed twice before masking: once to count rows for the router, once to load. | the audit findings file, section 4 item 3; the count rule is described at `execution/_pipeline_routing_signals.py:129-141` | No row yet. V1 item V1-3 (decided 2026-12-11). |

Count: 36 gaps. 16 have a row or a plan: G1 to G6, G9, G14, G17, G18, G20 to G23, G25 and G33. For G6, G9 and G14 the row covers only part of the gap. 1 has a decision and needs no row: G28. 19 have no row yet: G7, G8, G10 to G13, G15, G16, G19, G24, G26, G27, G29 to G32 and G34 to G36.

Cleanup found on the way, not a gap: the comment at `execution/_pipeline_routing.py:414` says `use_byte_estimate_routing` "defaults False". The signature at `:306` defaults it to `True`. Any docs PR can fix it.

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
| FK-CHUNKED-NATIVE (F0 to F2) | Yes | It applies the column rule on linked tables. On its own it pays off only under `execution_mode="stream"`, because `auto` never reaches the lane (G27). Add a slice F3 that lets `auto` choose the lane. F3's predicate is the first form of the `needs_join` fact: one pure function defined beside the router. The stream gate imports it. The F0 to F2 invariant "the legacy entry runs today's code" holds until the legacy entry is deleted (G19). |
| PER-COLUMN-ROUTING-S2 (P0 to P3) | Yes for the column backends. No for the carrier. | P2 keeps the pandas frame as the carrier and lets the `hash` handler call the kernel. The end state carries Arrow and uses Python for single columns. Accept P2 as planned: it has a ship rule (wall-time ratio 0.8 or less) and a rollback. Do not start FF-NATIVE-SEAM N2 to N6 on the pandas carrier. Decide the carrier in the FF-NATIVE-SEAM plan, after UNIFIED-MULTI-TABLE shows how many jobs still reach the adapter. |
| UNIFIED-MULTI-TABLE (U0 to U3c) | Yes | It makes the slice the main path of `full_frame` and routes per table. Change: its per-table lane rule must be a pure function placed beside the router, which `cheap_admission` calls. It must not be new logic inside `cheap_admission` (`execution/_unified_slice_admission.py:226`), which is on the executor side. If its plan keeps the rule inside, that needs an explicit entry in the R2 ratchet that names ROUTE-RULES slice A11 as its removal step. |
| ROUTE-RULES (plan needed; design of record is revision 2 of the routing 1.x plan at `14867b98`, sections 3 to 5) | Yes, and it must grow | Its guarantee "no routing outcome changes" stays for its own slices. Its `Decision` needs these additions: the route enum of 1.4 (`chunked` added, `mixed` removed as a route); a route per table group; the `needs_join` fact and its builder; a `columns` block; a `memory` block with priced parts; blockers per table (its `disqualifiers` tuple already holds all of them at once). Its non-goal "removing row-count routing" moves to a later slice (G29). Its sentry is the end of the R1 and R2 ratchets that step 1b starts. |
| TNR-PLAN | Yes | Already folded into ROUTE-RULES (decided 2026-12-10). The record of 1.3 is the "one immutable plan" the audit asks for. |
| TNR-ROUTES | Yes | Wave 1 may run at any time. Wave 2 waits for ROUTE-RULES, as planned. |

### 4.3 Plans and rows that conflict

1. **The coverage target counts routes that go away.** The routing 1.x coverage table has 175 cells: 25 strategies on 7 routes. Its axis becomes the route enum of 1.4: 25 strategies on 3 routes, 75 cells. `sequential` retires, the pandas adapter and the unified slice are one route, `mixed` is not a route, and a linked table on `chunked` is the same route as any other chunked table. Key columns of a linked table are a config case inside a cell, as today (decided 2026-12-11: measure on the end-state routes).
2. **Rows that add sequential cells.** ARROW-MOVE, CODE-SET-OPERATOR, TOKENIZE-ROUTES, EXPR-ENGINE, WHOLE-COLUMN-KERNELS and NESTED-JSON-NATIVE each list a cell on the sequential route. Those 13 cells should be dropped from their rows. The remaining D2c work of the Phase D program is in the same class.
3. **OOC-WHOLE-COLUMN is marked low priority** because "these jobs run bounded on SEQ today". They do not run bounded, and the row blocks the retirement of `sequential`. Its priority goes up. Handle `joint_mask` as a `cross_table` operation at step 10. For each configured mask group, one operation owns row selection for all batches and all coupled columns. It seeds the null-key stream once and draws once per null key in input order. Non-null keys keep their keyed lookup. All coupled columns read the same selected reference row (`transforms/joint_mask.py:392`). Enable bounded execution only after the parity gate in section 9 passes.
4. **FF-NATIVE-SEAM N2 to N6** put kernels behind pandas handlers. See 4.2.
5. **OOC-DATE-BUCKET alone does not free the standard job.** The job also needs `from_parent` (G15), which no row covers.

## 5. Build order

### 5.1 In V1

The V1 bar is a function break, data loss or a leak. Keep each item small. None changes which route a job takes.

| Item | What | Size | Why V1 |
|---|---|---|---|
| V1-1 | One check after the decision, in `resolve_execution_route` (`execution/_pipeline_routing_signals.py:517`): when the route is `sequential` under `auto`, price the largest mask table held whole against the host limit, with the lower bound the check for jobs with no relationship already uses. Above the limit, refuse before the read. This covers all three returns (`execution/_pipeline_routing.py:266`, `:465`, `:494`). The lazy-transform return at `:266` cannot be priced, so its verdict is `unknown`: it runs and prints the available numbers with the estimate marked unknown (D-7). Use the R7 factory for the new refusal and all four existing raises. The lazy-transform refusal at `:268` is unpriced with `fk_full_frame_oom_risk_rejected`. At `:478`, use the byte case when counts are available and the unpriced code otherwise. Use the row-threshold case at `:527` and `:543`, including for generate-and-mask jobs. Show the count, count kind and threshold. Preserve `fk_full_frame_oom_risk_rejected_estimated` for estimates and `fk_full_frame_oom_risk_rejected` for exact counts. | Engine, one PR | A silent kill is a function break (G30, G31) |
| V1-2 | The engine exposes the initial routing decision before dispatch. Explain renders it without starting an executor. A real run consumes that decision and appends late transitions and executed backends for the run card. The chunk classifier's `pandas_fallback` is shown as the chunk class and never as the route. The CLI field `native.applicable` is derived from the executed backends or renamed. | Engine and CLI, one slice | It meets the bar as wrong output: the product states a route and a backend that did not run (G9, G10) |
| V1-3 | Read CSV once: count rows during the load, or route from the byte estimate that already exists (decided 2026-12-11). | Engine, one PR. If it does not fit one small slice, it stops and reports. | Decided for V1. About 60 s on the 10M CSV job (G34). |
| V1-4 | Contract notes before the freeze, docs only: `execution_mode="sequential"` is deprecated; the per-route metrics blocks are not a stable contract; the card shows job type and route (D-2). The route set adds `chunked` and retires `mixed`. In 1.x `--max-memory` caps every route (D-4). | Docs, one PR | After the freeze each of these is a 2.0 break (D-1, D-4, D-5) |

Two audit findings are V1 work but not routing: the `leakage` warning from `--post-validate`, and the `--json --post-validate` crash. They are tracked outside this document.

### 5.2 Step 5 of the master sequence

Smallest safe steps first. Each step names what it unlocks.

| Step | Work | Unlocks |
|---|---|---|
| 1 | C0: merge PR #1042 | The proof for every later step |
| 1b | Tests only: the R1 and R2 ratchet sentries. They count today's route-literal and decision-building sites (G1 to G6) and the executor calls to `classify_job` and the like, by path and count. | No new decision site can land in steps 2 to 7 |
| 2 | ROUTE-RECORD R1: the record type and its one builder, built from today's `RouteDecision` before dispatch. Extend the V1-2 pre-dispatch entry point to return the full initial record to explain and dispatch. During execution the same builder adds transitions and executed backends from evidence. `route_summary` reads it. The `ConfigName` type lands here. | R4, R6; G8 |
| 3 | ROUTE-RECORD R2: `--explain-plan` renders the initial record from step 2. The run card, `--json` and the evidence file read the completed record. The CLI copy is deleted. The contract table is generated and checked. | R5, R9; G9 to G12 |
| 4 | Run events from the record: `run.route`, `run.column`, `run.refused`, `run.input`, `run.resources`, then stage times | G13. Every later speed step can be measured. |
| 5 | Two tracks side by side. Track F: FK-CHUNKED-NATIVE F0 to F2, then F3 (the `needs_join` predicate; `auto` may choose `chunked` for a join-free linked mask group). Track P: PER-COLUMN-ROUTING-S2 P0 to P3. | G17, G27, part of G20; the first half of R3 |
| 6 | The out-of-core track, in this order: OOC-QUARANTINE (the row-error channel), OOC-DATE-BUCKET, `from_parent` on out-of-core, then OOC-COLUMN-FALLBACK (Python for any `row_local` strategy), then OOC-NATIVE-GAPS | G14, G15. The standard job leaves `sequential`: toward 65 s and 2 GB. |
| 7 | UNIFIED-MULTI-TABLE U0 to U3c | G21 |
| 8 | ROUTE-RULES, with the additions of 4.2: the dependency registry, the fact builder and the route enum. Write its plan after U3b, as decided. | R1, R2, R3, R8, R11; G1 to G6 |
| 9 | Job features on bounded routes: the fidelity report and post-validation for linked jobs; table transforms on out-of-core; the parent-key surface; OOC-SELF-REF (self-referencing keys). Add bounded support for a composite child reused as a parent (section 10). | G16, G24, G26, G35 |
| 10 | WHOLE-COLUMN-PREPASS, then OOC-WHOLE-COLUMN. Implement the stateful `joint_mask` operation of 4.3. Price every unbounded part of 1.6 in the verdict. | G18, G36; R3 count toward 0; R7 on bounded routes |
| 11 | `auto` stops choosing `sequential`. Check both the boundary corpus and the QA corpus. Every previously running shape must still run unless a dated decision lists it with its blocker code. Steps 6, 9 and 10 are prerequisites. Require bounded output parity on the matching-key composite chain in section 9 before changing `auto`. | R7 on every route |
| 12 | Each table group takes its own route. One byte rule replaces the row thresholds. `--max-memory` caps every route. | G7, G29, G32 |
| 13 | Once bounded routes cover the jobs served by `sequential`, remove its public value and code. Delete the `mixed` route, the legacy chunked entry and the pandas adapter as a table path. Tombstone their reason codes. TNR-ROUTES wave 2. | The three-route set of 1.4 |

Steps 5 and 6 can swap if capacity is short. Step 6 gives the larger gain on the standard job. Step 5 is already planned and gated.

Rule for steps 2 to 7, which run before ROUTE-RULES: a slice that needs new decision logic puts it in a pure function beside the router that takes facts and returns a verdict. The slice adds no new decision site and no new executor-side rule. The step 1b ratchets enforce this: a count that goes up blocks the merge.

## 6. Decisions

### 6.1 Decided on 2026-12-11

| # | Decision |
|---|---|
| D-1 | Deprecate `sequential` before the 1.0 freeze. In 1.x `auto` stops choosing it. Remove the value once bounded routes cover its jobs. (decided 2026-12-11) |
| D-2 | Remove `mixed` from the vocabulary. The card shows job type and route. Show one line per table when routes differ. A table with kernel and Python columns is `split`. (decided 2026-12-11) |
| D-3 | Read CSV once is in V1 (V1-3). |
| D-4 | In 1.x `--max-memory` caps every route. Publish the contract note before the freeze. (decided 2026-12-11) |
| D-5 | The per-route metrics blocks are marked unstable before the freeze, derived from the record, and removed at step 13. |
| D-6 | Count coverage on the three routes in 1.4. With 25 strategies that gives 75 cells. (decided 2026-12-11) |
| D-7 | V1 refuses `auto` on `sequential` only when the lower bound exceeds the limit. An unknown fit runs and prints the available numbers. (decided 2026-12-11) |
| D-8 | A "killed" message is 1.x: a run marker at start, and the next CLI call reports the last stage, the peak memory and the limit. V1 has the preflight refusal only. |
| D-9 | For a linked job blocked by fidelity reporting or post-validation, V1 gives a clear refusal with the available numbers. The route fix ships in 1.x at step 9. (decided 2026-12-11) |
| D-10 | No job shape becomes a refusal unless a dated decision lists the shape and its blocker code. (decided 2026-12-11) |

### 6.2 Open

No open questions.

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
| A mask group with join-free keys and a `from_parent` column on just one table keeps every table off `chunked` | No `needs_join` fact exists | F3 |
| A job with a pre-pass column or a vault on a bounded route carries a priced verdict | The verdict does not exist | step 10 |
| Run the same two independent groups under one cap. Each fits alone. With a streaming sink the job fits and streams both outputs. With resident results the first output plus the second group's peak exceeds the cap. Refuse before reading either group and report the combined estimate. | The verdict omits live result tables. | step 10, retained at step 12 |
| For `joint_mask`, put null keys immediately before and after a batch boundary. Include non-null keys and use a fixed seed. At two batch sizes, compare every coupled output column in input order with the whole-frame result. Use reference rows that expose a restarted stream. | Per-call initialization restarts the null-key draws. | step 10 |
| Run a matching-key composite chain `A.(k,j) → B.(k,j) → C.(k,j)` with a cap that rules out `full_frame` and admits the bounded route. Compare every bounded output table, including both child key components, with the sequential result on the same input and seed. At step 11 require `auto` to take the bounded route. | The out-of-core gate declines the intermediate parent. | step 9, required before step 11 |
| With executor entry points set to fail on any call, `--explain-plan` prints the expected initial route and reason. Executed backends and transitions are empty. On the same inputs, a real run starts from that decision. Its card reflects a late transition and the backend that ran. | Explain reads the chunk class. The current summary needs execution metrics. | V1-2 ships the engine producer and CLI reader together. Repeat the gate on the full record in steps 2 and 3. |
| The run card label equals the engine route for a chunked job and a generate-and-mask job | The CLI derives its own label (G9) | V1-2 |
| The standard job under a host limit below its lower bound is refused before the read, with byte counts | The job starts and is killed (G30) | V1-1 |
| A CSV job parses each source once before masking | It parses twice (G34) | V1-3 |
| A run over data with marker strings leaves no marker in the record, the logs or a refusal | The record does not exist | ROUTE-RECORD R1 |

Hostile inputs every row plan must include: a job at each side of every size threshold; a job whose transform changes the row count across a threshold; a forced mode with each failing condition; a column that declines at run time after its table started.

## 10. Enumerations

Filled from the code at the base commit.

### Exit paths

- A forced mode that the job cannot take raises a typed error (`execution/_pipeline_routing.py:379`, `:384`, `:389`, `:397`).
- A linked job that fits no route raises `fk_full_frame_oom_risk_rejected` (`execution/_pipeline_routing.py:268`, `:478`, `:543`) or its `_estimated` form (`:527`).
- A job with no relationship that does not fit raises `nonfk_full_frame_capacity_exceeded` (`docs/execution-backends.md`, "Large jobs with no foreign keys").
- A stream request that cannot stream raises `streaming_unavailable` (`execution/pipeline/_stream.py:129`).
- A generate-and-mask job that declines after generation falls back to `full_frame` (`execution/_pipeline_mixed_route.py:114`). In the end state this is a transition.
- The unified slice declines and the pandas adapter runs the table (`execution/_pipeline_full_frame.py:131`, `:152`). In the end state this is a column fallback.

### Routes

- Layer 1 today: `full_frame`, `sequential`, `out_of_core`, `mixed` (`execution/_pipeline_routing.py:315`, `:403`).
- Sub-paths of `full_frame` today: unified slice, chunked lane, pandas adapter (`execution/_pipeline_full_frame.py:131`, `:152`).
- Stream today: chunked lane, linked chunked split, forced out-of-core (`execution/pipeline/_stream.py:313`).
- Generation today: streamed core and whole-table path (`generation/_admission.py:10`).
- End state: `chunked`, `out_of_core`, `full_frame`, for mask groups and generate tables alike (1.4).

### FK shapes

- Single-column edge in a mask group with `needs_join` false (key-pure keys, no `cross_table` column): `chunked` in the end state; `sequential` or `out_of_core` under `auto` today.
- A group with a `cross_table` column such as `from_parent` needs a join. Its routes are the ones in 1.4 and 1.5.
- For a mask-only group with a single-column join or a multi-parent child, the bounded route is `out_of_core` (`docs/execution-backends.md`, "The two routing layers").
- The chunked gate refuses composite keys (`execution/_chunked.py:139`). The out-of-core gate refuses a composite child reused as a parent and routes it to `sequential` (`tests/parity/test_phase_d_dcomp_composite_ooc.py:576`). Matching keys run there today (`execution/_sequential_composite_chain.py:7`). Step 9 must carry the intermediate masked key tuple into the next bounded join. Step 11 depends on parity for this chain.
- Self-referencing key: not out-of-core compatible today, so it goes to `sequential`. New row OOC-SELF-REF, a prerequisite of step 11 (G35).
- Cross-table cycle: `full_frame` when it fits, else a refusal (`execution/_pipeline_routing.py:77`). Unchanged.
- Key type the joiner rejects: `sequential` today (`execution/_pipeline_routing_fk_dtype.py`); gap G16.

### Fields

- `RouteDecision` today (`execution/_pipeline_context.py:148`): replaced by the record of 1.3.
- `RouteSummary` (`execution/pipeline/_route_summary.py:72`): becomes a view of the record.
- `ExecutionResult`: no field is added or removed by this document.
- New in the record: `job`, `tables`, `columns`, `memory`, `input`, `resources`, `transitions` (1.3).
- New facts: `needs_join` per table and group, from the strategy-dependency registry (1.5).

### Output surfaces

- `quality_metrics` blocks: derived from the record, then removed (D-5).
- The CLI run card, `--json`, `--explain-plan`, the evidence file: readers of the record (1.3).
- All capacity refusals use the shared R7 factory.
- Log lines and run events: codes, counts, times and config names only (R6).
- Progress events, stdout and output files: N/A, the route design adds and changes none of them.

## 11. Class table

The recurring defect classes, checked against the end state. Row plans repeat this table for their own slices.

| # | Class | Applies to | Structure that closes it | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the record, run events, refusal messages | the record type admits only registered codes, enum members, numbers and config names (R6) | the schema test and the canary test of R6 | add a free-text field that copies an exception message |
| 2 | Cleanup on an exit path | N/A: this document moves no sink, file or publish step. Each row plan that changes when a route fails owns this class. | the existing publish context, unchanged | the failure traces of the boundary corpus | N/A: nothing is opened or closed here |
| 3 | State machine and concurrency | transitions on the record | the record is frozen; a transition makes a new record through one function; executed columns do not change | a test that each run-time change appends exactly one transition | mutate the record in place in an executor |
| 4 | Route parity and silent fallback | every route and every column backend | every backend fallback is a registered code at column scope; only `needs_join` reaches the route rules (R3); the contract table is generated (R9) | the three tests of R3 and the drift check of R9 | class `from_parent` as `row_local` |
| 5 | Referential integrity | linked tables on `chunked` and `out_of_core` | key columns keep their guarded path; a table reaches `chunked` only when its group has `needs_join` false (1.5) | the FK scenarios of the boundary corpus; each row plan adds its shapes (section 10) | send a key that needs a join to `chunked` |
| 6 | Untrusted producer | N/A: the design adds no child process, parser or extension entry. Kernels are the ones called today behind their existing checks. | the existing companion gates | the existing companion gate tests | N/A: no new producer |
| 7 | Check then use (TOCTOU) | facts gathered before a read and used after it | facts are built again at each stage and are never carried across a read (ROUTE-RULES design of record); a late fact is a transition | a test with a table whose transform moves its row count across a threshold | reuse stage-0 facts at stage 2 |
| 8 | Weak tests and overclaimed evidence | every row plan | a scenario shows on main that it reaches its route before the behavior slice (the reach witness of the boundary corpus) | the corpus witness test | assert a route without running the job |
| 9 | Behavior-preserving refactor drift | ROUTE-RECORD R1, ROUTE-RULES | the corpus, the budget and the checker; a slice that says "no change" leaves every baseline byte-identical | `scripts/dev/check_boundary_diff.py` (PR #1042) | change one recorded field in a no-change slice |
| 10 | Frozen contract drift | `execution_mode` values, reason codes, metrics keys | each change is named in section 12 and made before the freeze or behind a tombstone | `tests/sentry/test_reason_baseline_frozen.py`, the public API test | rename a registered route reason code |

## 12. Frozen contracts and compatibility

The compatibility contract becomes binding when the release phase flips to GA. These surfaces change on the way to the end state. Each needs a note before the freeze (V1-4) or it becomes a 2.0 break.

| Surface | Change | When |
|---|---|---|
| `execution_mode` value `sequential` | deprecated, then removed | note before the 1.0 freeze. In 1.x `auto` stops choosing it at step 11. Remove the value at step 13 once bounded routes cover its jobs (D-1) |
| The route values reported | `chunked` is added, where a chunked run reports `full_frame` today; `mixed` is removed and the job type carries that fact | note in V1; ROUTE-RECORD R2 |
| Per-route `quality_metrics` blocks | marked unstable, derived, then removed | note in V1; removal at step 13 (D-5) |
| `--max-memory` | caps every route | contract note before the freeze. The cap applies at step 12 in 1.x (D-4) |
| Route reason codes of `sequential` and `mixed` | tombstoned, as the 2026-09-20 route deletion did | step 13 |
| `run_pipeline` signature | no change in this document | none |

Output values do not change because of routing. A column that moves from a Python handler to a kernel follows the values rule of the routing 1.x plan (section 4.1).

## 13. Pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| The record becomes a ninth copy beside the eight | a reader still derives a label | R4 and the R1 ratchet; step 3 deletes the CLI copy in the same slice that adds the reader |
| A Python column on out-of-core is slower than `sequential` for some job | wall time goes up on a corpus bench | each step-6 slice ships with a wall-time and peak-memory bench on the standard job; `auto` keeps `sequential` until step 11 |
| `sequential` cannot retire because one shape has no bounded answer | the refusal count at step 11 is not zero on the corpora | step 11 checks both corpora against any exceptions recorded under D-10 |
| A strategy gets the wrong dependency class | a linked job gives wrong keys on `chunked` | the registry test and the first mutation of R3; class 5 of section 11 |
| A bounded route is killed by a part nobody priced | a kill on `chunked` or `out_of_core` | the priced parts of 1.6 and the second corpus test of R7 |
| The memory verdict refuses jobs that would have run | new refusals on jobs that pass today | V1 refuses only on a certain lower bound (D-7) |
| Slices before ROUTE-RULES add decision sites | a step 1b ratchet count goes up | the ratchet blocks the merge |
| This document goes stale | a slice plan cites a route or a gap that no longer exists | each merged routing slice updates the gap table of section 3 in its docs step |

Rollback: every step of 5.2 is one or more slices with their own revert. Steps 2 to 4 change outputs only. Step 11 is one rule and can be reverted alone. Step 13 is a deletion and is last for that reason.

## 14. Changes in revision 3

- D-1. Deprecate `sequential` before the 1.0 freeze. In 1.x `auto` stops choosing it. Remove the value once bounded routes cover its jobs.
- D-2. Remove `mixed` from the vocabulary. The card shows job type and route. Show one line per table when routes differ. A table with kernel and Python columns is `split`.
- D-4. In 1.x `--max-memory` caps every route. Publish the contract note before the freeze.
- D-6. Count coverage on the three routes in 1.4. With 25 strategies that gives 75 cells.
- D-7. V1 refuses `auto` on `sequential` only when the lower bound exceeds the limit. An unknown fit runs and prints the available numbers.
- D-9. For a linked job blocked by fidelity reporting or post-validation, V1 gives a clear refusal with the available numbers. The route fix ships in 1.x at step 9.
- D-10. No job shape becomes a refusal unless a dated decision lists the shape and its blocker code.
- The registry classifies each strategy by column role, config and relevant source facts. R3 tests the matrix.
- The capacity factory checks the fields of each refusal case. R7 tests that the unpriced case rejects free text.
- A generate-and-mask group that needs a join uses `full_frame` when both inputs fit together.
- The fact builder derives group `needs_join` from all tables in the group.
- F3 defines the predicate beside the router. The stream gate imports it.
- The run-card acceptance test names the generate-and-mask job type.
- V1. R3 admits resolved `date32` without a format and preserves the compile-time refusal for undeclared text without one.
- V1. One `joint_mask` operation carries the null-key stream across batches and selects one reference row for all coupled columns.
- V1. The row-threshold refusal preserves the count, threshold, count kind and distinct exact and estimated codes.
- V1. Explain renders the engine decision before dispatch. The run card includes later transitions and executed backends.
- V1. The shared estimator prices live results together with the current group's peak and checks both output modes.
- V1. Bounded output parity for matching-key composite chains gates retirement of the sequential route.
