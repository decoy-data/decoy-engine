Status: plan

# MEMLIMIT-REFUSE and CSV-READ-ONCE: engine slice plan

Date: 2026-12-14. Base: engine `origin/main` `10406d74f`. This plan changes no code.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: guarantee, size, design notes, choke point, placement, established solutions), `testing.md` (test depth, full-suite triggers), `cross-cutting-concerns.md` (one factory and a guard for the capacity refusal), `catalogs/recurring-defects.md` (class table); engine `CLAUDE.md` and `CODEMAP.md` ("Where Things Go").

Roadmap rows: MEMLIMIT-REFUSE (V1-1, gaps G30 and G31) and CSV-READ-ONCE (V1-3, gap G34), both in the CLI repo `docs/roadmap/groups/run.md`.

Source of truth: `docs/plans/2026-12-11-routing-end-state.md` on branch `plan/routing-end-state` (called "the end-state doc" below). Sections read: 1.6, 2 (R7, R10), 3.5 (G30, G31, G34), 5.1 (V1-1, V1-3), 6.1 (D-7, D-10).

Anchors: a path with no prefix is under `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit above.

Risk: this plan is R1 (docs only). Each slice has its own tier in section 5.

## 1. What the rows ask for

MEMLIMIT-REFUSE. When `auto` picks `sequential`, price the largest mask table held whole against the host or cgroup limit. When the lower bound is over the limit, refuse before any data is read. The refusal names the estimate, the budget and the limit. When the fit is unknown (for example a lazy transform), the job runs and prints one line with the numbers. Every capacity refusal on a linked job uses one factory (R7) and carries numbers where they exist. Picking a bounded route instead is 1.x, not this row.

CSV-READ-ONCE. A CSV source is parsed once before masking. Today the 10M CSV standard job parses each file twice: 64 s to count rows, 61 s to load (audit 2026-12-11, `scripts/bench-standard-run/FINDINGS-2026-12-11.md` on branch `bench/standard-run-2026-12-11`). The end-state doc allows two fixes: count rows during the load, or route from the byte estimate.

### 1.1 Guarantee

- A linked job that `auto` routes to `sequential` is refused before it runs when a strict lower bound on its memory is over the host or cgroup limit. Before the whole read when the footers can prove it, else before the executor starts.
- A job whose fit cannot be proven runs exactly as today and reports its numbers.
- Every capacity refusal on a linked job is built by one factory and carries a registered code plus integers only.
- On the resident-fallback path, each CSV source is parsed once before masking.
- No job changes route. No existing reason code changes.

### 1.2 Non-goals

See section 7. In short: no bounded route instead of a refusal, no pricing of `chunked` or `out_of_core`, no `--max-memory` cap on the comparison, no change for forced modes, and no parse-free CSV facts on lazy paths (section 6).

## 2. Established solutions

The owner rule is to survey first. Searches run on 2026-12-14: DuckDB `memory_limit` and out-of-memory behavior; Spark `maxResultSize`, CSV `sizeInBytes` and `fileCompressionFactor`; Polars CSV row counting; DuckDB CSV sniffer sampling. Kubernetes and cgroup v2 are cited from their reference docs.

### 2.1 Deciding a memory refusal before reading

| Engine | What it does | Source |
|---|---|---|
| DuckDB | `memory_limit` caps the buffer manager (default 80% of RAM). Intermediates spill to `temp_directory`. It does not refuse a query before it reads. An out-of-memory error comes at allocation time ("failed to pin block"). Some operators work outside the buffer manager and can pass the limit. | [Memory management in DuckDB](https://duckdb.org/2024/07/09/memory-management.html), [OOM errors guide](https://duckdb.org/docs/1.4/guides/troubleshooting/oom_errors.html) |
| Spark | `spark.driver.maxResultSize` aborts a job when the measured total of serialized task results passes the limit. The check uses bytes measured during the run, not an estimate before it. | [Databricks KB: maxResultSize](https://kb.databricks.com/jobs/job-fails-maxresultsize-exception.html) |
| Kubernetes scheduler | Admission from a declared request. A pod is not placed on a node when the sum of its requests is over the node's allocatable capacity. The kernel enforces the limit later. | [Resource management for pods and containers](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) |
| Linux cgroup v2 | `memory.max` is the hard limit. When usage reaches it and cannot be reclaimed, the OOM killer runs. That is the silent kill the standard job hit under 8 GB. | [Control Group v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) |

We found no pre-read memory refusal in the Polars `scan_csv` reference. Polars bounds memory by streaming, not by admission.

What this plan takes from them:

1. Refuse only on a number that is certain to be too big. Kubernetes refuses on a declared request; the engine refuses on a strict lower bound. An estimate that can be wrong in both directions never refuses (D-7). This is the rule `resident_fit_verdict` already applies to jobs with no relationship (`execution/pipeline/_resident_fit.py:104-150`).
2. Compare against the limit the kernel enforces (cgroup `memory.max`, else host RAM). The engine already has one detector, `kill_ceiling()` in `execution/pipeline/_resident_fit.py`, which calls `out_of_core.detect_effective_memory_bytes`.
3. When nothing can be priced, run and say so. DuckDB and Spark run and fail late. The engine runs and reports `unknown` with the numbers it has.

Custom code: none beyond extending the engine's own lower-bound verdict to linked jobs on `sequential`. No new dependency.

### 2.2 Counting CSV rows without a second parse

| Engine | What it does | Source |
|---|---|---|
| Spark | Plain CSV has no statistics. A file relation's size is `compressionFactor * sum of file lengths`, from file metadata only. Spark plans from that byte size and does not count rows before the read. | [SPARK-40038](https://issues.apache.org/jira/browse/SPARK-40038) (cites the SPARK-27668 rule), [SPARK-30712](https://issues.apache.org/jira/browse/SPARK-30712) |
| Polars | `count_rows` counts records on memory-mapped bytes without parsing fields. It is still a full pass over the bytes. | [polars_io::csv::read::count_rows](https://docs.pola.rs/api/rust/dev/polars_io/csv/read/fn.count_rows.html) |
| DuckDB | The CSV sniffer reads a sample (default 20480 lines, from several offsets) to detect dialect and types. It does not parse the whole file before the scan. | [CSV auto detection](https://duckdb.org/docs/current/data/csv/auto_detection.html) |

What this plan takes from them:

1. Do not count when the count is not used. Route from metadata when a size is needed (Spark). The engine already has an O(1) byte-size row estimate for CSV, `estimate_csv_rows` (`profile/_readers_csv.py:106`), marked `exact=False`.
2. When the file is read whole anyway, take the count from that one read. The Arrow table's `num_rows` and per-column `null_count` are free metadata.
3. A field-free newline count (Polars) is cheaper than a pandas parse but is still a second pass over the bytes. Not used.

## 3. Line references against today's main

`execution/_pipeline_routing.py` and `execution/_pipeline_routing_signals.py` have not changed since the end-state doc's base `cff935f5d`. `execution/_planner.py` changed in #1059.

| End-state doc reference | Today | Verdict |
|---|---|---|
| `_pipeline_routing.py:266` sequential return in `lazy_transform_route` | `:266` | Confirmed |
| `_pipeline_routing.py:268` lazy-transform refusal | `raise` at `:267`, code at `:268`, ends `:278` | Confirmed |
| `_pipeline_routing.py:465` sequential return, byte-estimate branch | `:465` | Confirmed |
| `_pipeline_routing.py:478` byte-estimate refusal | `raise` at `:477`, code at `:478`, ends `:490` | Confirmed |
| `_pipeline_routing.py:494` sequential return, row-count branch | `:494` | Confirmed |
| `_pipeline_routing.py:527` the `_estimated` row-threshold refusal | `raise` at `:526`, code at `:527`, ends `:541` | Confirmed |
| `_pipeline_routing.py:543` the exact row-threshold refusal | `raise` at `:542`, code at `:543`, ends `:556` | Confirmed |
| `_pipeline_routing.py:306` and `:414` (flag default and stale comment) | `:306` defaults `True`; `:414-417` still says "defaults False" | Confirmed. M1 fixes the comment, since it edits that function. |
| `_pipeline_routing.py:426-430` vault in Python memory | `:426-431` | Confirmed |
| `_pipeline_routing_signals.py:353` "the one byte estimator" | `:353` is inside `resolve_full_frame_fits_estimate` (`:343-367`). The estimator call is `fits(...)` at `:340` in `byte_estimate_full_frame_fits` (`:298`). The estimator is `execution/_mem_estimate.py:442` (`estimate_peak_bytes`) and `:533` (`fits`). | Corrected |
| `_pipeline_routing_signals.py:517` `resolve_execution_route` | `:517` | Confirmed |
| `_pipeline_routing_signals.py:129-141` "the count rule" (G34) | `:124-148` is `largest_mask_table_rows_from_profile`. Its docstring is right: the profile's CSV count is an O(1) byte estimate. The 64 s is elsewhere (3.1). | Corrected |
| `_planner.py:111` row thresholds (G29) | `AUTO_CHUNK_THRESHOLD_ROWS_DEFAULT` at `:109`, `OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT` at `:147`, `FULL_FRAME_REJECT_ROWS_DEFAULT` at `:158` | Corrected (moved by #1059) |
| `_planner.py:294` `pandas_fallback` (G10) | `:295` | Corrected (moved by #1059). Not in scope. |

### 3.1 Where the second CSV parse really is

The audit profile `res-prof/prof_b_csv.tree.txt` (same bench branch) shows the 64 s path:

1. `build_run_context` calls `read_resident_fallback` (`execution/_pipeline_context.py:345`).
2. `resident_fallback_tables` calls `_relationship_job_is_bounded` (`execution/pipeline/_lazy_input.py:116`), which calls `bounded_admission` (`:149`).
3. `bounded_admission` calls `out_of_core_routing_signals` (`execution/_pipeline_routing.py:221`) and discards the rows it returns (`compatible, code, _rows, _exact = ...`).
4. `out_of_core_routing_signals` calls `_resolve_largest_mask_table_rows` (`execution/_pipeline_routing_signals.py:292`). The `CsvLazySource` sits in `caller_sources`, so the loop treats it as resident and reads `resident.num_rows` (`:211-213`).
5. `CsvLazySource.num_rows` (`profile/_lazy_csv.py:190-192`) calls `footer_facts()`, then `_count_pass()` (`profile/_lazy_identity.py:65-82`), then `_measure()` (`profile/_lazy_csv.py:171-188`): a full pandas parse plus `isna()` per chunk.

The second parse is the whole read: `materialize_source` (`execution/_pipeline_sources.py:56`) calls `CsvLazySource.to_table` (`profile/_lazy_csv.py:231-237`) from `_lazy_input.py:56`.

So on the measured job the count pass computes a value nobody reads.

A latent count pass: `check_pre_read` (`execution/pipeline/_resident_fit.py:234`) says "a CSV or fixed-width source has no footer, is not priced", but `_footer_or_none` (`:411-418`) calls `footer_facts()` on any `LazySource`, which runs the count pass on a CSV. It returns early for linked jobs (`:253`), so it does not fire on the standard job today. M4 would make it fire, so C1 fixes it first.

### 3.2 Where the V1-1 check must sit

The end-state doc puts the check in `resolve_execution_route`. Two corrections.

1. `resolve_execution_route` returns a bare `(route, reason)` tuple, and `_pipeline_routing_signals.py` is at its size ceiling. The verdict belongs on `RouteDecision.resident_fit`. `store_resident_fit` (`execution/pipeline/_resident_fit.py`, called at `execution/_pipeline_context.py:574`) is already the one place that gathers sizes, refuses and stamps that verdict. The sequential check extends its scope. It runs before `execute_route`, so no executor opens anything.
2. On the CLI path (`CLI:src/decoy/cli/run/_execute.py:382`, `resident_fallback=True`), a linked job that out-of-core does not admit is read whole in `read_resident_fallback` before routing. A check after the decision is after that read. To refuse before any read, the same verdict also runs in `check_pre_read`, from Parquet footers (M4).

## 4. Design notes

- Principles: one place per fact (the verdict function is the only comparison; gatherers never compare, as in `_resident_fit.py` today); typed context objects (a frozen facts value in, a frozen `ResidentFit` out); no flag arguments (the factory selects the code from the case type, not from a boolean).
- Pattern followed: the engine's no-relationship resident-fit check (`execution/pipeline/_resident_fit.py`, plan `2026-11-19-nonfk-oom`) and its refusal builder `nonfk_full_frame_capacity_error` (`execution/_errors.py:117`). External pattern: admission on a strict request or lower bound (Kubernetes), section 2.1.
- Where each new fact lives: the comparison rule in `sequential_fit_verdict`; the code for each refusal case in `fk_capacity_refusal`; the message text in `capacity_message` (`execution/_errors.py:102`); the list of capacity codes in `_capacity/codes.py`.
- New decision logic is a pure function beside the router, per the end-state doc 5.2 rule for steps 2 to 7. No new route decision site.

### 4.1 Choke point

| Rule | Choke point | Guard | Mutation that must turn the guard red |
|---|---|---|---|
| Every capacity refusal on a linked job is built by one factory with a closed sum type (R7) | `fk_capacity_refusal` in `execution/_errors.py` | New sentry `tests/sentry/test_fk_capacity_raise_uses_factory.py`: walks the syntax tree of `src/decoy_engine/` and fails on any `ExecutionError(...)` whose `code` names `FK_FULL_FRAME_OOM_RISK_REJECTED`, `FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED` or `FK_SEQUENTIAL_CAPACITY_EXCEEDED` outside `execution/_errors.py`. Seed check: a scratch copy with one direct raise must raise the count. | Build the `:542` refusal with `ExecutionError(code=...)` directly |
| A sequential job under `auto` is not dispatched without a verdict | `store_resident_fit`, the one caller before `execute_route` | `tests/unit/execution/test_resident_fit_decision.py`: a spy on `run_sequential` is never called when the verdict refuses | Skip the sequential scope in `store_resident_fit` |

### 4.2 Placement

| New file | Directory | CODEMAP row | Sits beside |
|---|---|---|---|
| `execution/pipeline/_capacity_figures.py` (M2) | `src/decoy_engine/execution/pipeline/` | "Pipeline spine and routes": new modules go in `execution/pipeline/`. `execution/` is frozen at 99 modules (`tests/sentry/layout/test_package_fanout.py`). `pipeline/` holds 21 of 25. | `_resident_fit.py`, `_resident_bytes.py` |
| `execution/pipeline/_sequential_fit.py` (M3) | `src/decoy_engine/execution/pipeline/` | Same row | `_resident_fit.py` |
| New tests | `tests/unit/execution/`, `tests/unit/execution/run_stream/`, `tests/unit/profile/`, `tests/sentry/` | "execution tests", "Source readers" rows | the files named per slice |

Two new modules bring `pipeline/` to 23 of 25.

### 4.3 Size

| Slice | Source files touched | New public names |
|---|---|---|
| M1 | `execution/_errors.py`, `execution/_pipeline_routing.py` | none (private factory and case types) |
| M2 | new `execution/pipeline/_capacity_figures.py`, `execution/_pipeline_routing.py`, `execution/_pipeline_routing_signals.py` (net zero lines) | none |
| M3 | new `execution/pipeline/_sequential_fit.py`, `execution/pipeline/_resident_fit.py`, `execution/_errors.py`, `execution/_pipeline_route_exec.py`, `reasons/runtime/`, `reasons/route/`, `_capacity/codes.py`, `docs/execution-backends.md` | two reason codes; one member of `CAPACITY_REASON_CODES` |
| M4 | `execution/pipeline/_lazy_input.py`, `execution/pipeline/_resident_fit.py` | none |
| C1 | `execution/_pipeline_routing.py`, `execution/pipeline/_resident_fit.py`, `profile/_lazy_csv.py` | none |

Each slice is about 100 to 250 lines of source and tests. A build well past that stops and explains.

## 5. Slices

Order: V1-1 first (M1, M2, M3, M4), then V1-3 (C1). C1 does not depend on M1 to M3 and can run in parallel, but M4 needs C1's `_footer_or_none` fix, so C1 merges before M4.

Rules for every slice:

- Refusal text is value-free: registered codes, integers (bytes, rows, thresholds) and fixed remedies. No table name, column name, path or cell value. Text comes only from `capacity_message` or the factory that wraps it.
- `_pipeline_routing_signals.py` is at its census ceiling (633, `tests/sentry/test_module_size.py:99`) and may not grow. `_pipeline_context.py` is at 600 and is not touched.
- Commit subjects are Conventional Commits; last line `cam`.

### M1. One capacity-refusal factory for linked jobs (V1-1, G31 part 1)

Goal: the four existing raises in `decide_execution_route` build their error through one factory that takes a closed sum type (R7). Codes do not change.

Files:

- `execution/_errors.py`: add the case types and the factory.
  - `PricedCapacity(estimate_bytes: int, budget_bytes: int, host_limit_bytes: int, route: Literal["full_frame", "sequential"])`
  - `RowThresholdCapacity(rows: int, threshold_rows: int, count_kind: Literal["exact", "estimated"])`
  - `UnpricedCapacity(code: ReasonCode)`; `code` must be in a closed set (today only `FK_FULL_FRAME_OOM_RISK_REJECTED`).
  - `fk_capacity_refusal(case, *, route_reason: ReasonCode, ooc_code: str | None) -> ExecutionError`. It selects the code from the case: `RowThresholdCapacity` with `exact` gives `fk_full_frame_oom_risk_rejected`, with `estimated` gives `fk_full_frame_oom_risk_rejected_estimated`; `PricedCapacity(route="full_frame")` gives `fk_full_frame_oom_risk_rejected`. `UnpricedCapacity` gives its own code. Integers must be `int`, not `bool`, not negative. An unknown code, or a string in place of a code, raises `TypeError` at build time.
- `execution/_pipeline_routing.py`: the raises at `:267`, `:477`, `:526` and `:542` call the factory. `:267` is `UnpricedCapacity`. `:477` is `UnpricedCapacity` in this slice (M2 adds the bytes). `:526` and `:542` are `RowThresholdCapacity` with their `count_kind`, generate-and-mask jobs included. Fix the stale comment at `:414-417`.

Messages (each starts with the code's registered summary):

| Case | Code | Text after the summary |
|---|---|---|
| Unpriced, lazy transform | `fk_full_frame_oom_risk_rejected` | "A table that declares transforms is not resident when routing runs, so its size cannot be priced. No bounded route applies ({route_reason}). Make the job sequential-eligible, or force execution_mode='full_frame' to override at your own memory risk." |
| Unpriced, byte estimate | `fk_full_frame_oom_risk_rejected` | "The memory estimate does not confirm a full-frame fit, and no bounded route applies (out-of-core: {ooc_code}; sequential: {route_reason}). Reduce the job size, make it out-of-core-eligible, or force execution_mode='full_frame' to override at your own memory risk." |
| Row threshold, exact | `fk_full_frame_oom_risk_rejected` | "The largest mask table has {rows} rows (exact count). The full-frame reject threshold is {threshold_rows} rows. No bounded route applies (out-of-core: {ooc_code}; sequential: {route_reason}). Reduce the job size, make it out-of-core-eligible, or force execution_mode='full_frame' to override at your own memory risk." |
| Row threshold, estimated | `fk_full_frame_oom_risk_rejected_estimated` | "The largest mask table has about {rows} rows (estimated count). The full-frame reject threshold is {threshold_rows} rows. No bounded route applies (out-of-core: {ooc_code}; sequential: {route_reason}). Convert the source to Parquet for an exact count, or pass an explicit execution_mode." |

`{route_reason}` and `{ooc_code}` are registered codes. `{ooc_code}` falls back to the fixed token `not_a_pure_mask_fk_recipe`.

Tests:

- New `tests/unit/execution/test_fk_capacity_refusal.py`: one parametrized test over the four cases (code, rendered count, threshold, count kind); the factory rejects free text in `UnpricedCapacity`, a `bool` or negative integer, and a code outside the closed set; a canary with marker strings in table and column names asserts no marker reaches any message; every refusal has `__cause__ is None and __context__ is None` (dev-rules catalog item 3).
- New sentry `tests/sentry/test_fk_capacity_raise_uses_factory.py` (4.1).
- Update the message assertions in `tests/unit/execution/test_out_of_core_routing.py`, `tests/unit/execution/test_capacity_estimate_job.py`, `tests/unit/execution/test_capacity_estimate_job_mutation_kills.py`, `tests/unit/limits/test_hard_limits_sweep.py`, and the two message fields of `tests/unit/execution/r3_failure_trace_baseline.json` (`f_lazy_not_materialized_on_reject`, `f_reject_before_read`). Assert the new numbers. Do not drop an assertion.

Acceptance:

- Every existing scenario raises the same code as before.
- Mutations that must turn a test red: the exact code for an estimated count; free text accepted in the unpriced case; `rows` dropped from the row-threshold text; one raise built without the factory.

Risk: R2 (error contract on a refusal path). Owner sign-off: the R3 trace baseline edit (section 7).

### M2. Byte counts on the byte-estimate refusal (V1-1, G31 part 2)

Goal: the refusal at `_pipeline_routing.py:477` carries the estimate, the budget and the host limit when they can be priced, and stays unpriced when they cannot.

Files:

- New `execution/pipeline/_capacity_figures.py`: pure `full_frame_capacity(specs, budget_bytes, host_limit_bytes) -> PricedCapacity | None`. `None` when `estimate_peak_bytes(specs, "full_frame")` is unpriceable or the host limit is unknown. The estimate figure is the one `fits` compares, without the error band.
- `execution/_pipeline_routing.py`: `decide_execution_route` takes one new keyword, `full_frame_capacity: PricedCapacity | None = None`. The `:477` raise uses it when set, else `UnpricedCapacity`.
- `execution/_pipeline_routing_signals.py`: `resolve_execution_route` computes the figures only when the byte-estimate branch is in scope and passes them on. Net line count may not grow: shorten docstrings in the same module to pay for the new lines.

Message (priced): summary, then "The estimate is {estimate_bytes} bytes, the budget is {budget_bytes} bytes and the host limit is {host_limit_bytes} bytes. No bounded route applies (out-of-core: {ooc_code}; sequential: {route_reason}). Reduce the job size, make it out-of-core-eligible, or force execution_mode='full_frame' to override at your own memory risk." Code: `fk_full_frame_oom_risk_rejected`.

Tests:

- Extend `tests/unit/execution/test_fk_capacity_refusal.py` with the priced case.
- Extend `tests/unit/execution/test_byte_estimate_routing.py`: a resident linked job with `fidelity_report=True` whose estimate is over the budget is refused with three integers in the message; the same job with an unpriceable string column is refused unpriced.

Acceptance: the audit's job c (`--fidelity`, 3M rows) is refused with byte counts. Mutation: pass `None` at the call site; the priced test must fail.

Risk: R2. No baseline growth. Module ceiling unchanged.

### M3. A memory verdict for `sequential` under `auto` (V1-1, G30)

Goal: after the decision and before dispatch, a job routed to `sequential` under `auto` gets a verdict. A strict lower bound over the host limit refuses. An unpriced or unproven fit runs and reports its numbers (D-7).

The lower bound: the input bytes of every source the run holds resident (shared buffers once, as `lower_bound_bytes` counts them), plus one pandas copy of the largest mask table. `run_sequential` is pandas-only and the caller's resident tables stay alive while it runs, so this is a strict floor. It is stronger than "the largest table alone" and still a lower bound. A lazy Parquet table is priced from its footer. A lazy table with no footer (CSV, fixed-width) is not priced, so the verdict is `UNKNOWN`. The lazy-transform route (`:266`) is always `UNKNOWN`: its transformed size cannot be priced.

Files:

- New `execution/pipeline/_sequential_fit.py`: pure `sequential_fit_verdict(SequentialFitFacts) -> ResidentFit`. Facts: `lower_bound_bytes`, `complete`, `lazy_transform`, `budget_bytes`, `kill_ceiling_bytes: int | None`. Rule, first match wins: no ceiling, or `lazy_transform`, gives `UNKNOWN`; `lower_bound_bytes > kill_ceiling_bytes` gives `INSUFFICIENT` (an incomplete set can still refuse, because its bound is a floor over the priced tables); anything else gives `UNKNOWN` (a lower bound never proves a fit). A gatherer in the same module reads the sizes and compares nothing.
- `execution/pipeline/_resident_fit.py`: `store_resident_fit` adds a second scope, `execution_mode == "auto"` and `decision.route == "sequential"`. It calls the gatherer and the verdict and raises through `fk_capacity_refusal(PricedCapacity(..., route="sequential"))`.
- `execution/_errors.py`: the factory maps `PricedCapacity(route="sequential")` to the new code.
- `reasons/runtime/`: new `fk_sequential_capacity_exceeded`, summary "A linked job would hold more memory than this machine can give it on the sequential route." Retry class `ENVIRONMENT_REPAIR`, as `nonfk_full_frame_capacity_exceeded`.
- `reasons/route/`: new `fk_sequential_fit_unverified`, summary "The sequential route's memory fit could not be proven; the job runs."
- `_capacity/codes.py`: add `fk_sequential_capacity_exceeded` to `CAPACITY_REASON_CODES`. The CLI then exits 5 with no CLI code change (`CLI:src/decoy/cli/gate/_run.py:43`).
- `execution/_pipeline_route_exec.py`: the sequential `quality_metrics["execution"]` block gains a `memory` entry from `resident_fit_metrics(fit)`: verdict, code, lower-bound bytes, budget bytes, host-limit bytes. This is the shape of the record's `memory` block (end-state doc 1.3); ROUTE-RECORD R1 moves it there.
- `docs/execution-backends.md`: one paragraph on the sequential check and the two codes.

Refusal message: summary, then "The lower bound is {lower_bound_bytes} bytes, the budget is {budget_bytes} bytes and the host limit is {host_limit_bytes} bytes. Run on a machine with more memory, or reduce the job size." The budget is `resolve_budget(out_of_core_budget_bytes).budget_bytes`, the same budget M2 reports. The comparison uses the host limit only (D-7); `--max-memory` does not move it until 1.x (D-4).

Unknown verdict: the job runs. One INFO log line, `"sequential fit unverified: %s lower_bound=%d budget=%d host_limit=%d"`, code and integers only. The `memory` entry carries the same numbers for the CLI line (M5).

Tests:

- New `tests/unit/execution/test_sequential_fit.py`: the verdict table (no ceiling, lazy transform, incomplete under and over, over the ceiling, under it) as one parametrized test, and a Hypothesis property that the verdict is never `INSUFFICIENT` when `lower_bound_bytes <= kill_ceiling_bytes` and never `FIT`.
- Extend `tests/unit/execution/test_resident_fit_decision.py`: a resident 3-table linked pure-mask job with `kill_ceiling` patched below its lower bound raises `fk_sequential_capacity_exceeded` and a spy shows `run_sequential` was never called; the same job with the ceiling above runs and carries `UNKNOWN` with the numbers; a forced `execution_mode="sequential"` job is not checked.
- `tests/unit/reasons/test_capacity_reason_codes.py`: the new code is in `CAPACITY_REASON_CODES`.
- Canary: marker strings in table and column names are absent from the refusal and the log line.

Acceptance:

- The end-state doc 9 test "the standard job under a host limit below its lower bound is refused before the read, with byte counts" passes for resident input. M4 closes it for lazy input.
- No route changes. Every routing test, and the boundary corpus if PR #1042 has merged, keeps its recorded route and reason.
- Mutations: compare with the admission ceiling instead of the host limit (a job between `A` and `H` must still run); drop the pandas copy from the bound; return `FIT` for a bound under the ceiling.

Risk: R2. Full-suite trigger: yes (section 8). Owner sign-off: new codes, the `CAPACITY_REASON_CODES` addition and the `memory` metrics entry (section 7).

### M4. The same verdict before the whole read (V1-1, G30, lazy input)

Goal: on the CLI path, a linked job that will be read whole and then routed to `sequential` is refused before the read when its footer lower bound is over the host limit.

Before routing, the route is already known for this case. `read_resident_fallback` reads every lazy table whole only when `bounded_admission(...).admitted` is false. When the same result says `eligible and not cyclic`, `auto` takes `sequential` (`decide_execution_route` `:462-465`, `:493-494`). That is the condition for this check.

Files:

- `execution/pipeline/_lazy_input.py`: `resident_fallback_tables` returns the `BoundedAdmission` it computed beside the table set (one small frozen result), so the caller does not ask the router twice.
- `execution/pipeline/_resident_fit.py`: `check_pre_read` keeps its no-relationship branch and adds a linked branch. When the job is sequential-bound by the rule above, it gathers `SequentialFitFacts` from the footers of the tables about to be read plus the resident ones, calls `sequential_fit_verdict`, and raises through the factory on `INSUFFICIENT`. A CSV or fixed-width table is unpriced (C1 makes `_footer_or_none` honor that), so the read goes ahead and M3 prices the resident tables after it.

Tests:

- Extend `tests/unit/execution/run_stream/test_lazy_input.py`: a 3-table linked job of lazy Parquet sources with the ceiling patched below the footer bound raises `fk_sequential_capacity_exceeded`, and a spy on `materialize_source` records zero calls; a CSV twin reads; a job that out-of-core admits is not checked.

Acceptance: the end-state doc 9 test for the standard job passes on the lazy Parquet path, with nothing read before the refusal. Mutation: check after `materialize_source`; the spy test must fail.

Risk: R2. No trigger beyond T1.

### M5. CLI line for an unknown fit (CLI repo, follow-on)

The row names the CLI. This is outside the engine build scope and is listed so it is not lost. In `CLI:src/decoy/cli/run/_render.py`, when `quality_metrics["execution"]["memory"]["verdict"]` is `UNKNOWN`, print one line: "Memory fit not proven: lower bound {n} bytes, budget {n} bytes, host limit {n} bytes." Add `fk_sequential_capacity_exceeded` to the code list in the `EXIT_CAPACITY` docstring (`CLI:src/decoy/cli/exit_codes.py`). Depends on M3 and an engine pin bump. R1.

### C1. Parse a CSV once on the resident-fallback path (V1-3, G34)

Goal: the measured job (CSV, linked, read whole by the resident fallback) parses each CSV once before masking.

Files:

- `execution/_pipeline_routing.py`: `bounded_admission` calls `out_of_core_admission` and `decline_out_of_core` directly (both already exported by `_pipeline_routing_signals.py`) in place of `out_of_core_routing_signals`, because it never reads the row count. `_pipeline_routing_signals.py` does not change.
- `execution/pipeline/_resident_fit.py`: `_footer_or_none` returns `None` for a source with no footer (`isinstance(source, LazyFileIdentity)`), so the code matches its docstring and pricing never runs a count pass.
- `profile/_lazy_csv.py`: `to_table` takes the file identity before and after the read (the `LazyFileIdentity` protocol) and stores facts from the built table (`num_rows`, per-column `null_count`, both Arrow metadata) in `_seen`. A later `footer_facts()` on the same object costs one `stat`. A file changed during the read raises `lazy_source_changed`, as the batch read already does. `_measure` stays for callers that need facts before any read (section 6).

Tests:

- New `tests/unit/execution/test_csv_parse_once.py`: a 3-table linked CSV job through `run_pipeline(resident_fallback=True)`. A spy wraps `read_csv_source` and counts calls with `chunksize` set (one full pass each) per table. Assert exactly one full pass per table before masking starts. This is the end-state doc 9 test "a CSV job parses each source once before masking" for this path, and the R10 stand-in until the record exists.
- Extend `tests/unit/profile/test_lazy_csv.py`: after `to_table()`, `footer_facts()` runs no pass and returns the table's row and null counts; a file touched during `to_table()` raises `lazy_source_changed`.
- Extend `tests/unit/execution/test_resident_fit.py`: `_footer_or_none` on a `CsvLazySource` returns `None` and reads nothing.
- `tests/sentry/test_lazy_identity_single_path.py` stays green (the identity check stays in `LazyFileIdentity`).

Acceptance:

- The spy test above.
- No route or verdict changes. `bounded_admission` returns the same `admitted` on every existing test; the existing parity test holds it equal to `resolve_execution_route`.
- Bench on the Dell after merge: audit shape b (`scripts/bench-standard-run/shape_b_csv.decoy`) drops by about 60 s. Record the number in the PR. The owner allowed standard-run benches on 2026-12-11.
- Mutation: restore the row read in `bounded_admission`; the spy test must fail.

Risk: R2 (input path, file identity check). No trigger beyond T1.

## 6. V1-3 stops here: the part that does not fit one slice

C1 fixes the measured case. A CSV that stays lazy is still parsed twice, once by the count pass and once by the batch read. Two paths do this.

1. A job with no relationship. `resident_fallback_tables` keeps mask tables lazy (`_lazy_input.py:96`, `:129`). The chunk router reads `source_facts(src)` (`execution/_chunked_input.py:121`) for the auto-chunk threshold (`execution/_planner.py:487`), which runs the count pass. The chunked lane then reads the batches.
2. A linked job that out-of-core admits. `_resolve_largest_mask_table_rows` reads `num_rows` for the out-of-core size threshold, then the route reads the batches.

A fix needs CSV facts that do not need a parse: rows from `estimate_csv_rows` with `exact=False`, null counts unknown. At least six readers take these facts as exact today: the auto-chunk threshold, the out-of-core size threshold (`decide_execution_route` `:367`), the chunked lane's null counts, `execution/_mem_estimate_arrow.py:248`, `execution/_pipeline_route_exec.py:540`, and the identity protocol. An estimate near a threshold can move a job across it, and the end-state doc 5.1 says V1 items change no route. That is a route-affecting change across six readers. It does not fit one small slice.

Per the brief, this part stops here and is reported. Recommended next step: a new row, CSV-FACTS-ESTIMATE, with its own plan. It decides per reader whether an estimate, a bounded prefix count (count up to the threshold plus one row, then stop) or the exact count taken during the batch read serves it. It needs an owner call on V1 or 1.x (section 15, Q1).

## 7. Out of scope, new codes and owner sign-off

Out of scope (1.x or V2):

- Choosing a bounded route instead of refusing (ROUTE-SET, SEQ-RETIRE; end-state steps 6 to 11).
- Pricing the unbounded parts of `chunked` and `out_of_core` (G36, step 10).
- `--max-memory` capping the host-limit comparison (G32, D-4, step 12).
- A "killed" message after a kernel kill (D-8).
- Forced `execution_mode="sequential"` jobs. They keep today's behavior.
- The CLI preflight (`decoy validate preflight`, `execution/capacity.py`) learning the sequential check.
- Parse-free CSV facts on lazy paths (section 6).
- The decision record and its `parse_passes` field (ROUTE-RECORD R1). C1's spy test stands in for R10 until then.

New reason codes (M3):

- `runtime.fk_sequential_capacity_exceeded`, a capacity verdict, added to `CAPACITY_REASON_CODES`.
- `route.fk_sequential_fit_unverified`.

Needs owner sign-off before merge:

- M1: two message fields in `tests/unit/execution/r3_failure_trace_baseline.json` change. Codes do not.
- M3: two new registered codes, and one new member of the public `CAPACITY_REASON_CODES` (`decoy_engine.errors`). CLI exit 5 then covers the new refusal.
- M3: a new `memory` entry inside the sequential `quality_metrics["execution"]` block. D-5 marks these blocks unstable, so this grows a block that will be removed.
- Any slice: growth of `tests/fixtures/f29/producer-inventory.json`. The factory should shrink it (four raise sites become one), so growth means a raise bypassed the factory.
- No allowlist or census growth is planned. `_pipeline_routing_signals.py` keeps its ceiling of 633 (M2 pays for its lines in the same file). `execution/` keeps its fan-out of 99.

## 8. Test scope

T1 for every slice: the impact selection on the slice head (`scripts/dev/_select_tests.py`, run by the orchestrator through `decoy-test t1`; builders run their named tests by path and report "t1 not run"), plus the named tests above, the guards `tests/sentry/test_module_size.py`, `tests/sentry/layout/test_package_fanout.py`, `tests/sentry/test_reason_registry.py`, `tests/sentry/test_reason_registry_when_rows.py`, `tests/sentry/test_reason_baseline_frozen.py` and `tests/sentry/test_lazy_identity_single_path.py`, and lint, format and type checks.

Impact rows to add to the selection:

| Slice | Extra test sets |
|---|---|
| M1, M2 | `tests/unit/execution/test_pipeline_routing*.py`, `test_byte_estimate_routing.py`, `test_out_of_core_routing.py`, `test_prefer_bounded_fk_routing.py`, `test_capacity_estimate_job*.py`, `test_r3_failure_publication_trace.py`, `tests/unit/limits/test_hard_limits_sweep.py` |
| M3, M4 | `tests/unit/execution/test_resident_fit*.py`, `tests/unit/execution/run_stream/test_lazy_input.py`, `tests/unit/reasons/test_capacity_reason_codes.py`, `tests/unit/execution/test_r3_public_signature_freeze.py` |
| C1 | `tests/unit/profile/test_lazy_csv*.py`, `tests/unit/execution/run_stream/test_lazy_input.py`, `tests/unit/execution/test_resident_fit.py`, `tests/parity/empty_source/test_type_parity.py` |

Full-suite triggers (`/home/cam/dev-rules/testing.md`, "Test depth"):

| Slice | Trigger | Full suite |
|---|---|---|
| M1 | None. Messages are not a frozen contract and no code changes. The R3 trace baseline is one test's fixture, not shared test configuration. | No. T1 and the gate set. |
| M2 | None | No |
| M3 | Frozen contract surface: `CAPACITY_REASON_CODES` is exported from `decoy_engine.errors` and read by the CLI. | Yes. One full suite on the slice head, diffed against the stored main baseline. It may ride a train. |
| M4 | None | No |
| C1 | None. No fixture, schema, lock or contract. | No |

Test strength: mutations are listed per slice. Grade the changed units: `fk_capacity_refusal`, `sequential_fit_verdict`, `bounded_admission`, `CsvLazySource.to_table`.

## 9. Reuse inventory

| Need | Existing code reused | New code |
|---|---|---|
| Host or cgroup limit | `kill_ceiling()` and `out_of_core.detect_effective_memory_bytes` | none |
| Lower bound of resident bytes | `lower_bound_bytes`, `resident_spec`, `lazy_spec` (`execution/pipeline/_resident_bytes.py`) | the pandas-copy term for the largest mask table |
| Verdict type | `ResidentFit` and its `FIT`, `INSUFFICIENT`, `UNKNOWN` values (`execution/pipeline/_resident_fit.py`) | `sequential_fit_verdict`, a pure function |
| Refusal text | `capacity_message` (`execution/_errors.py:102`) | `fk_capacity_refusal` wraps it |
| Metrics shape | `resident_fit_metrics` (`execution/pipeline/_resident_fit.py`, defined and unused today) | none |
| Budget | `resolve_budget` | none |
| Full-frame estimate | `estimate_peak_bytes` (`execution/_mem_estimate.py:442`) | none |
| CSV size without a parse | `estimate_csv_rows` (`profile/_readers_csv.py:106`); used only in section 6 | none |
| File identity check | `LazyFileIdentity` (`profile/_lazy_identity.py:65`) | `to_table` calls it |

## 10. Enumerations

### 10.1 Exit paths

- Refusal at routing, before dispatch: the four raises at `_pipeline_routing.py:267`, `:477`, `:526`, `:542`, all through the factory after M1.
- Refusal after routing, before `execute_route`: M3 in `store_resident_fit` (called at `_pipeline_context.py:574`). No executor and no output are open.
- Refusal before the whole read: M4 in `check_pre_read` (`_resident_fit.py:234`). Nothing is read yet.
- `lazy_source_changed` raised from `CsvLazySource.to_table` (`_lazy_csv.py:231`) when the file changes during the read (C1).
- Normal run with an `UNKNOWN` verdict: the job runs and the `memory` entry and log line carry the numbers.

### 10.2 Routes

- `sequential` under `auto`: gains the verdict (M3, M4). Decided at `_pipeline_routing.py:465` and `:494`, and the lazy-transform return at `:266`.
- `full_frame`: unchanged route; its refusals gain the factory and byte counts (M1, M2).
- `out_of_core` and `chunked`: not checked in this plan. C1 changes only how `bounded_admission` (`_pipeline_routing.py:183`) gets its answer, not the answer.
- Forced `execution_mode`: no new check.

### 10.3 FK shapes

- Linked pure-mask job, out-of-core not admitted: the M3 and M4 target.
- Linked job with a lazy transform: `UNKNOWN`, runs (`_pipeline_routing.py:266`).
- Generate-and-mask linked job: row-threshold refusals go through the factory with the same codes (`_pipeline_routing.py:526`, `:542`).
- Cyclic or not sequential-eligible: unchanged; routing refuses it as today.
- No relationship: unchanged; the existing check at `_resident_fit.py:253` still owns it.

### 10.4 Fields

- `PricedCapacity`: `estimate_bytes`, `budget_bytes`, `host_limit_bytes`, `route`.
- `RowThresholdCapacity`: `rows`, `threshold_rows`, `count_kind`.
- `UnpricedCapacity`: `code`.
- `SequentialFitFacts`: `lower_bound_bytes`, `complete`, `lazy_transform`, `budget_bytes`, `kill_ceiling_bytes`.
- `quality_metrics["execution"]["memory"]`: `verdict`, `code`, `lower_bound_bytes`, `budget_bytes`, `host_limit_bytes`.

### 10.5 Output surfaces

- `ExecutionError` message and code (`execution/_errors.py:102`).
- CLI exit code: exit 5 for codes in `CAPACITY_REASON_CODES`.
- `quality_metrics["execution"]` for `sequential` (`_pipeline_route_exec.py:168`).
- One INFO log line on `UNKNOWN`.
- No data output changes: no file, vault or report bytes change.

## 11. Acceptance tests (red first)

Each test is written first and shown red on main.

| ID | Slice | Test | Red on main because |
|---|---|---|---|
| AT-1 | M1 | `test_fk_capacity_refusal.py`: row-threshold message names rows and threshold | today's text has no threshold figure |
| AT-2 | M1 | `test_fk_capacity_raise_uses_factory.py` | four direct raises exist |
| AT-3 | M2 | `test_byte_estimate_routing.py`: refusal names three byte counts | today's text has none |
| AT-4 | M3 | `test_resident_fit_decision.py`: resident linked job over the ceiling raises `fk_sequential_capacity_exceeded`, `run_sequential` spy has zero calls | the job runs today |
| AT-5 | M3 | same file: under the ceiling the job runs with `memory.verdict == "UNKNOWN"` | no `memory` entry today |
| AT-6 | M4 | `test_lazy_input.py`: lazy Parquet linked job over the ceiling refuses and `materialize_source` spy has zero calls | the read happens today |
| AT-7 | C1 | `test_csv_parse_once.py`: one full pass per CSV table before masking | two passes today |
| AT-8 | C1 | `test_lazy_csv.py`: `footer_facts()` after `to_table()` runs no pass | it runs `_measure` today |

Controls (green on main and after): every existing routing test keeps its route and code; the canary tests in M1 and M3.

## 12. Frozen contracts

| Contract | Change | Rule |
|---|---|---|
| Reason registry and `reason-baseline.json` | two codes added in M3 | additive only; the baseline file is not edited; f29 fixtures regenerated in the same commit |
| `CAPACITY_REASON_CODES` (public, `decoy_engine.errors`) | one member added in M3 | additive; owner sign-off; CHANGELOG `Added` |
| Existing codes `fk_full_frame_oom_risk_rejected` and `_estimated` | no change | M1 tests hold each scenario to its code |
| Refusal message text | richer text in M1 and M2 | not a frozen contract; the R3 trace baseline is updated with owner sign-off |
| `quality_metrics["execution"]` | `memory` entry for `sequential` in M3 | D-5 marks it unstable; CHANGELOG `Added` |
| `LazySource` and `LazyFileIdentity` protocol | no signature change in C1 | `tests/sentry/test_lazy_identity_single_path.py` |

## 13. Class table

Classes from the plan contract that `plan-lint` checks. The dev-rules catalog `catalogs/recurring-defects.md` is a separate list; its item 3 (no exception context) and item 2 (strict types) apply to the factory and are in M1's tests.

| # | Class | Applies | Structure that closes it | Proof | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | refusal messages, `memory` entry, log line | the factory takes integers and registered codes only; no string field | canary tests in M1 and M3 | add a table-name field to `PricedCapacity` and render it (canary red) |
| 2 | Cleanup on an exit path | M3 and M4 refusals | both raise before any executor, staging or output is opened | AT-4 and AT-6 spies | move the M3 call after `execute_route` (AT-4 red) |
| 3 | State and concurrency | C1 caches facts on the `CsvLazySource` object | facts are stored with the file identity they were measured under; a changed file raises | AT-8 and the touched-file test | store facts without the identity (touched-file test red) |
| 4 | Route parity and silent fallback | `bounded_admission` in C1; no route change in M1 to M4 | `bounded_admission` keeps the same `admitted`; existing parity test with `resolve_execution_route` | existing parity test, routing tests | drop `decline_out_of_core` from `bounded_admission` (parity test red) |
| 5 | Referential integrity | linked jobs are refused or run unchanged | no masking or key path changes; a refusal stops the whole job | existing FK tests in the T1 selection | N/A: no key handling changes in this plan, so there is no mechanism to mutate |
| 6 | Untrusted producer | file sizes and footers read for pricing | a footer only ever raises the lower bound; a bad footer gives `UNKNOWN`, never a refusal by itself | `test_sequential_fit.py` property | treat an unreadable footer as zero bytes and complete (property red) |
| 7 | Check then use (toctou) | footer priced in M4, then the whole read; C1 facts reused later | `LazyFileIdentity` checks the file identity on every read and fact use | existing seam sentry, AT-8 touched-file case | skip the identity check in `to_table` (touched-file test red) |
| 8 | Weak tests, overclaimed evidence | spies and byte-count assertions | assert exact codes and exact integers; spies count calls, not just "called" | AT-1 to AT-8 | assert only the code, not the numbers (M1 mutation list catches the dropped `rows`) |
| 9 | Refactor drift | M1 moves four raises behind the factory | codes unchanged per scenario; message tests updated with numbers, none dropped | M1 tests, sentry AT-2 | swap the exact and estimated codes in the factory (AT-1 red) |
| 10 | Frozen contract drift | registry, `CAPACITY_REASON_CODES`, `quality_metrics` | additive changes only, owner sign-off, f29 fixtures regenerated in the same commit | reason sentries, `test_capacity_reason_codes.py` | drop the new code from `CAPACITY_REASON_CODES` (capacity code test red) |

## 14. Pre-mortem

Ways this plan fails, and the guard for each.

1. M3 refuses a job that would have finished. Cause: the bound counts memory that is not held at once. Guard: the bound counts only resident inputs and one pandas copy, both alive during `run_sequential`; the Hypothesis property holds `INSUFFICIENT` only above the ceiling; compare with `H`, not `A`.
2. A route moves. Cause: C1 changes what `bounded_admission` reads. Guard: the existing parity test and every routing test in T1.
3. A CSV job gets slower. Cause: `to_table` facts collection adds a pass. Guard: facts come from Arrow metadata only; the Dell bench number is recorded in the C1 PR.
4. The census or fan-out sentry fails. Cause: new lines in `_pipeline_routing_signals.py` or a module in `execution/`. Guard: new modules go in `execution/pipeline/`; M2 pays for its lines in the same file.
5. Reviewers ask for the lazy CSV fix in this row. Guard: section 6 states it does not fit and names the follow-on row.

## 15. Open questions

1. CSV that stays lazy (section 6). Is CSV-FACTS-ESTIMATE V1 or 1.x? It puts routing thresholds on an estimate, which the end-state doc forbids for V1 items. Recommendation: 1.x, unless the launch benchmark has a flat CSV job.
2. The "budget" a refusal names. This plan reports `resolve_budget(--max-memory)` as the budget and compares with the host limit only. Recommendation: keep it, and word the message so the budget is shown, not compared, until D-4.
3. M3's `memory` entry in `quality_metrics`. Accept a short-lived entry until ROUTE-RECORD R1, or have the CLI parse the log line? Recommendation: accept the entry.
4. Boundary corpus PR #1042 is still open. If it merges first, M3 and C1 each add a corpus scenario. If not, their named tests stand in.
