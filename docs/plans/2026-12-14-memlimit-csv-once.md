Status: record

# MEMLIMIT-REFUSE and CSV-READ-ONCE: engine slice plan

Date: 2026-12-14. Base: engine `origin/main` `10406d74f`. This plan changes no code. Revision 3 answers rounds 1 and 2 (section 16).

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: guarantee, size, design notes, choke point, placement, established solutions), `testing.md` (test depth, full-suite triggers), `cross-cutting-concerns.md` (one factory and a guard for the capacity refusal), `catalogs/recurring-defects.md` (class table); engine contributor rules and `CODEMAP.md` ("Where Things Go").

Roadmap rows: MEMLIMIT-REFUSE (V1-1, gaps G30 and G31) and CSV-READ-ONCE (V1-3, gap G34), both in the CLI repo `docs/roadmap/groups/run.md`.

Source of truth: `docs/plans/2026-12-11-routing-end-state.md` on branch `plan/routing-end-state` (called "the end-state doc" below). Sections read: 1.6, 2 (R7, R10), 3.5 (G30, G31, G34), 5.1 (V1-1, V1-3), 6.1 (D-7, D-10).

Anchors: a path with no prefix is under `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit above.

Risk: this plan is R1 (docs only). Each slice has its own tier in section 5.

## 1. What the rows ask for

MEMLIMIT-REFUSE. When `auto` picks `sequential`, price the largest mask table held whole against the host or cgroup limit. When the lower bound is over the limit, refuse before any data is read. The refusal names the estimate, the budget and the limit. When the host limit is known but fit is unknown (for example a lazy transform), the job runs and prints one line with the numbers. Every capacity refusal on a linked job uses one factory (R7) and carries numbers where they exist. Picking a bounded route instead is 1.x, not this row.

CSV-READ-ONCE. A CSV source is parsed once before masking. Today the 10M CSV standard job parses each file twice: 64 s to count rows, 61 s to load (audit 2026-12-11, `scripts/bench-standard-run/FINDINGS-2026-12-11.md` on branch `bench/standard-run-2026-12-11`). The end-state doc allows two fixes: count rows during the load, or route from the byte estimate.

### 1.1 Guarantee

- A linked job that `auto` routes to `sequential` is refused before it runs when a strict lower bound on its memory is over the host or cgroup limit. Before the whole read when the footers can prove it, else before the executor starts.
- A linked auto sequential job with `UNKNOWN` runs. If the host limit is known, it sends one value-free notice before dispatch (code and integers) on the progress channel, and the CLI prints it at once on stderr.
- Every capacity refusal on a linked job is built by one factory and carries a registered code plus integers only.
- On the measured linked resident-fallback path (shape b), each CSV source is parsed once before masking.
- A CSV whose facts are already counted stays priced before the read. No-relationship pre-read pricing still counts an uncounted source.
- No job changes route. No existing reason code changes.

### 1.2 Non-goals

See section 7. In short: no bounded route instead of a refusal, no pricing of `chunked` or `out_of_core`, no `--max-memory` cap on the comparison, no change for forced modes, and no parse-free CSV facts on lazy paths (section 6).

### 1.3 What this does for the canonical kill (audit d1)

d1 is the standard 10M job under an 8 GB cap. It was killed at 8.4 GB with no CLI message. After this plan, d1 is not refused: its strict floor is about 2.52 GB (M3 acceptance has the numbers). It gets the notice on stderr before masking starts, so the kill is no longer silent. A refusal for d1 needs a tighter floor or a measured estimate. That is in "Later" (section 15).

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
3. When nothing can be priced, run and say so where the user sees it. DuckDB and Spark run and fail late. The engine runs and sends `unknown` with the numbers it has before the work starts.

Custom code: none beyond extending the engine's own lower-bound verdict to linked jobs on `sequential`. No new dependency and no new module.

### 2.2 Counting CSV rows without a second parse

| Engine | What it does | Source |
|---|---|---|
| Spark | Plain CSV has no statistics. A file relation's size is `compressionFactor * sum of file lengths`, from file metadata only. Spark plans from that byte size and does not count rows before the read. | [SPARK-40038](https://issues.apache.org/jira/browse/SPARK-40038) (cites the SPARK-27668 rule), [SPARK-30712](https://issues.apache.org/jira/browse/SPARK-30712) |
| Polars | `count_rows` counts records on memory-mapped bytes without parsing fields. It is still a full pass over the bytes. | [polars_io::csv::read::count_rows](https://docs.pola.rs/api/rust/dev/polars_io/csv/read/fn.count_rows.html) |
| DuckDB | The CSV sniffer reads a sample (default 20480 lines, from several offsets) to detect dialect and types. It does not parse the whole file before the scan. | [CSV auto detection](https://duckdb.org/docs/current/data/csv/auto_detection.html) |

What this plan takes from them:

1. Do not count when the count is not used (C1). Route from metadata when a size is needed (Spark). The engine already has an O(1) byte-size row estimate for CSV, `estimate_csv_rows` (`profile/_readers_csv.py:106`), marked `exact=False`.
2. Reuse an existing CSV count for linked pricing. Keep the count that protects a no-relationship whole read.
3. A field-free newline count (Polars) is cheaper than a pandas parse but is still a second pass over the bytes. Not used. A prefix count that stops early is in section 6.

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
| `_pipeline_routing_signals.py:353` "the one byte estimator" | `:353` is inside `resolve_full_frame_fits_estimate` (`:343-367`). The estimator call is `fits(...)` at `:340` in `byte_estimate_full_frame_fits` (`:298`), with `error_band=0.30` (`:303`). The estimator is `execution/_mem_estimate.py:442` (`estimate_peak_bytes`) and `:533` (`fits`, which tests `estimate * (1 + error_band) < budget`). | Corrected |
| `_pipeline_routing_signals.py:517` `resolve_execution_route` | `:517` | Confirmed |
| `_pipeline_routing_signals.py:129-141` "the count rule" (G34) | `:124-148` is `largest_mask_table_rows_from_profile`. Its docstring is right: the profile's CSV count is an O(1) byte estimate. The 64 s is elsewhere (3.1). | Corrected |
| `_planner.py:111` row thresholds (G29) | `AUTO_CHUNK_THRESHOLD_ROWS_DEFAULT` at `:109`, `OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT` at `:147`, `FULL_FRAME_REJECT_ROWS_DEFAULT` at `:158` | Corrected (moved by #1059) |
| `_planner.py:294` `pandas_fallback` (G10) | `:295` | Corrected (moved by #1059). Not in scope. |

Other anchors this plan uses: `CLI:src/decoy/cli/run/_execute.py:374` passes `resident_fallback=True`. `decline_out_of_core` is defined in `execution/_transforms_admission.py:112`. `out_of_core_admission` is `_pipeline_routing_signals.py:57` and `_source_arrow_types` is `:233`.

### 3.1 Where the second CSV parse really is

The audit profile `res-prof/prof_b_csv.tree.txt` (same bench branch) shows the 64 s path:

1. `build_run_context` calls `read_resident_fallback` (`execution/_pipeline_context.py:345`).
2. `resident_fallback_tables` calls `_relationship_job_is_bounded` (`execution/pipeline/_lazy_input.py:116`), which calls `bounded_admission` (`:149`).
3. `bounded_admission` calls `out_of_core_routing_signals` (`execution/_pipeline_routing.py:221`) and discards the rows it returns (`compatible, code, _rows, _exact = ...`).
4. `out_of_core_routing_signals` calls `_resolve_largest_mask_table_rows` (`execution/_pipeline_routing_signals.py:292`). The `CsvLazySource` sits in `caller_sources`, so the loop treats it as resident and reads `resident.num_rows` (`:211-213`).
5. `CsvLazySource.num_rows` (`profile/_lazy_csv.py:190-192`) calls `footer_facts()`, then `_count_pass()` (`profile/_lazy_identity.py:65-82`), then `_measure()` (`profile/_lazy_csv.py:171-188`): a full pandas parse plus `isna()` per chunk.

The second parse is the whole read: `materialize_source` (`execution/_pipeline_sources.py:56`) calls `CsvLazySource.to_table` (`profile/_lazy_csv.py:231-237`) from `_lazy_input.py:56`.

So on the measured job the count pass computes a value nobody reads.

Today the no-relationship branch of `check_pre_read` calls `_footer_or_none`, which uses `footer_facts()` and counts an uncounted CSV. Keep this call. Vault runs, declared casting and post-scan with transforms can all force a whole read (`execution/pipeline/_lazy_input.py:90-102`). The check at `:55` precedes materialization at `:56` and the chunk router. Only the new linked pricing paths may skip the count.

### 3.2 Where the V1-1 check must sit

The end-state doc puts the check in `resolve_execution_route`. Two corrections.

1. `resolve_execution_route` returns a bare `(route, reason)` tuple, and `_pipeline_routing_signals.py` is at its size ceiling. The verdict belongs on `RouteDecision.resident_fit`. `store_resident_fit` (`execution/pipeline/_resident_fit.py:190`, called at `execution/_pipeline_context.py:574`) is already the one place that gathers sizes, refuses and stamps that verdict. The sequential check extends its scope. It runs before `emit_route` and `execute_route` (`execution/_pipeline.py:367-370`), so no executor opens anything.
2. On the CLI path (`CLI:src/decoy/cli/run/_execute.py:374`, `resident_fallback=True`), a linked job that out-of-core does not admit is read whole in `read_resident_fallback` before routing. A check after the decision is after that read. To refuse before any read, the same verdict also runs in `check_pre_read`, from Parquet footers (M4).

### 3.3 How `sequential` holds its tables

`run_sequential_route` loads one table at a time through `resolve_sequential_loader` (`execution/_pipeline_sources.py:127-164`). A lazy table is read only when the runner asks for it. A table already resident in `caller_sources` stays alive for the whole run. So the floor counts every resident table once, but only one lazy table at a time (M3).

## 4. Design notes

- Principles: one place per fact (`resident_fit_verdict` stays the only comparison; gatherers never compare); typed context objects (a frozen facts value in, a frozen `ResidentFit` out); no flag arguments (the factory selects the code from the case type, and the verdict takes its codes as a value, not a boolean).
- Pattern followed: the engine's no-relationship resident-fit check (`execution/pipeline/_resident_fit.py`, plan `2026-11-19-nonfk-oom`) and its refusal builder `nonfk_full_frame_capacity_error` (`execution/_errors.py:117`). External pattern: admission on a strict request or lower bound (Kubernetes), section 2.1. The notice follows the progress module's own pattern, dbt's structured event stream (`progress.py` docstring).
- Where each new fact lives: the comparison rule in `resident_fit_verdict`; the codes each caller uses in one frozen `FitCodes` value per caller; the code for each refusal case in `fk_capacity_refusal`; the message text in `capacity_message` (`execution/_errors.py:102`); the list of capacity codes in `_capacity/codes.py`; the "facts already counted" rule in `LazyFileIdentity.cached_facts`.
- New decision logic is a pure function beside the router, per the end-state doc 5.2 rule for steps 2 to 7. No new route decision site.

### 4.1 Choke point

| Rule | Choke point | Guard | Mutation that must turn the guard red |
|---|---|---|---|
| Every capacity refusal on a linked job is built by one factory with a closed sum type (R7) | `fk_capacity_refusal` in `execution/_errors.py` | New sentry `tests/sentry/test_fk_capacity_raise_uses_factory.py`: walks the syntax tree of `src/decoy_engine/` and fails on any `ExecutionError(...)` whose `code` names `FK_FULL_FRAME_OOM_RISK_REJECTED`, `FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED` or `FK_SEQUENTIAL_CAPACITY_EXCEEDED` outside `execution/_errors.py`. Seed check: a scratch copy with one direct raise must raise the count. | Build the `:542` refusal with `ExecutionError(code=...)` directly |
| A sequential job under `auto` is not dispatched without a verdict | `store_resident_fit`, the one caller before `execute_route` | `tests/unit/execution/test_resident_fit_decision.py`: a spy on `run_sequential` is never called when the verdict refuses | Skip the sequential scope in `store_resident_fit` |
| Linked pre-read pricing never starts a CSV count | M4 uses `LazyFileIdentity.cached_facts` for counted-file sources | AT-9 exercises the linked `check_pre_read` branch with an uncounted CSV and spies on `decoy_engine.profile._lazy_csv.read_csv_source` | Use `footer_facts()` for that CSV in the linked branch |

### 4.2 Placement

No new source module. Revision 1 planned `execution/pipeline/_capacity_figures.py` and `execution/pipeline/_sequential_fit.py`; both are dropped (H2). New code goes in existing modules:

| New code | File | Line budget |
|---|---|---|
| `fk_capacity_refusal`, case types | `execution/_errors.py` (201) | stays under 300 |
| `FitCodes`, `gather_sequential_fit`, the notice, the B1 residency rule in `_priced_tables` | `execution/pipeline/_resident_fit.py` (492) | stays at or under 580 |
| `cached_facts` | `profile/_lazy_identity.py` | about 8 lines |
| `out_of_core_compatibility` (C1) | `execution/_pipeline_routing_signals.py` (633, at ceiling) | net zero: paid by trimming the B1b docstring of `byte_estimate_full_frame_fits` (`:306-333`) |
| `memory` entry | `execution/_pipeline_route_exec.py` (597) | at most 3 lines; the file stays at or under 600 |

New test files go in `tests/unit/execution/` and `tests/sentry/`, per the CODEMAP "execution tests" row. Fan-out of `execution/` (99) and `execution/pipeline/` (21) is unchanged.

### 4.3 Size

| Slice | Source files touched | New public names |
|---|---|---|
| M1 | `execution/_errors.py`, `execution/_pipeline_routing.py` | none (private factory and case types) |
| M2 | `execution/pipeline/_resident_fit.py`, `execution/_pipeline_routing.py`, `execution/_pipeline_routing_signals.py` (net zero lines) | none |
| M3 | `execution/pipeline/_resident_fit.py`, `execution/_errors.py`, `execution/_pipeline_route_exec.py`, `progress.py`, `reasons/_record.py`, `reasons/runtime/`, `reasons/route/`, `_capacity/codes.py`, `docs/execution-backends.md` | two reason codes; one member of `CAPACITY_REASON_CODES`; three `COUNT_KEYS` |
| M4 | `execution/pipeline/_lazy_input.py`, `execution/pipeline/_resident_fit.py` | none |
| M5 | CLI: `src/decoy/cli/run/_flow.py`, `src/decoy/ui/progress.py`, `src/decoy/cli/exit_codes.py` | none |
| C1 | `execution/_pipeline_routing.py`, `execution/_pipeline_routing_signals.py` (net zero), `execution/pipeline/_resident_fit.py`, `profile/_readers.py`, `profile/_lazy_identity.py` | `LazySource.cached_facts`, `LazyFileIdentity.cached_facts` |

Each slice is about 100 to 250 lines of source and tests. A build well past that stops and explains.

## 5. Slices

Merge C1 before M3 and M4. Both use its `cached_facts` accessor. M1 and M2 can proceed alongside C1. M5 needs M3 and an engine pin bump.

Rules for every slice:

- Refusal and notice text is value-free: registered codes, integers (bytes, rows, thresholds) and fixed remedies. No table name, column name, path or cell value. Text comes only from `capacity_message` or the factory that wraps it.
- `_pipeline_routing_signals.py` is at its census ceiling (633, `tests/sentry/test_module_size.py:99`) and may not grow. `_pipeline_context.py` is at 600 and is not touched.
- Commit subjects are Conventional Commits; last line `cam`.

### M1. One capacity-refusal factory for linked jobs (V1-1, G31 part 1)

Goal: the four existing raises in `decide_execution_route` build their error through one factory that takes a closed sum type (R7). Codes do not change.

Files:

- `execution/_errors.py`: add the case types and the factory.
  - `PricedCapacity(estimate_bytes: int, banded_bytes: int, budget_bytes: int, host_limit_bytes: int, route: Literal["full_frame", "sequential"])`. `banded_bytes` is the figure the comparison used (the estimate with its band for full-frame; equal to the estimate for the sequential floor).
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

`{route_reason}` and `{ooc_code}` are registered codes. `{ooc_code}` falls back to the fixed token `not_a_pure_mask_fk_recipe`. Today's byte-estimate text names an internal plan path (`docs/plans/2026-07-10-...`); the new text does not.

Producer inventory (`tests/fixtures/f29/producer-inventory.json`): M1 removes the four `kw` rows for `execution/_pipeline_routing.py` (lines 159 to 162 of the fixture: one in `lazy_transform_route`, three in `decide_execution_route`) and adds the factory's rows in `execution/_errors.py`, one per code it can return (two). Net: four rows out, two in.

Tests:

- New `tests/unit/execution/test_fk_capacity_refusal.py`: one parametrized test over the four cases (code, rendered count, threshold, count kind); the factory rejects free text in `UnpricedCapacity`, a `bool` or negative integer, and a code outside the closed set; a canary with marker strings in table and column names asserts no marker reaches any message; every refusal has `__cause__ is None and __context__ is None` (dev-rules catalog item 3).
- New sentry `tests/sentry/test_fk_capacity_raise_uses_factory.py` (4.1).
- Update the message assertions in `tests/unit/execution/test_out_of_core_routing.py`, `tests/unit/execution/test_capacity_estimate_job.py`, `tests/unit/execution/test_capacity_estimate_job_mutation_kills.py`, `tests/unit/limits/test_hard_limits_sweep.py`, and the two message fields of `tests/unit/execution/r3_failure_trace_baseline.json` (`f_lazy_not_materialized_on_reject`, `f_reject_before_read`). Assert the new numbers. Do not drop an assertion.

Acceptance:

- Every existing scenario raises the same code as before.
- Mutations that must turn a test red: the exact code for an estimated count; free text accepted in the unpriced case; `rows` dropped from the row-threshold text; one raise built without the factory.

Risk: R2 (error contract on a refusal path). Owner sign-off: the R3 trace baseline edit (section 7).

### M2. Byte counts on the byte-estimate refusal (V1-1, G31 part 2)

Goal: the refusal at `_pipeline_routing.py:477` carries the estimate, the figure that was compared, the budget and the host limit when they can be priced, and stays unpriced when they cannot.

Files:

- `execution/pipeline/_resident_fit.py`: split the body of `_static_estimate` (`:428-433`) into `full_frame_estimate_bytes(profile_tables, caller_sources) -> int | None`, the one expression `estimate_peak_bytes(_mask_specs(...), "full_frame").estimated_bytes`. `_static_estimate` calls it. No second copy of the formula.
- `execution/_pipeline_routing_signals.py`: `resolve_execution_route` calls `full_frame_estimate_bytes` only when the byte-estimate branch is in scope and the estimate is priced, and builds `PricedCapacity(estimate, banded=int(estimate * 1.30), budget, host_limit, route="full_frame")`. `1.30` is `1 + error_band`, the `error_band` value at `:303`, passed as a name, not retyped. Net line count may not grow: the new lines are paid by trimming the long B1b docstring of `byte_estimate_full_frame_fits` (`:306-333`).
- `execution/_pipeline_routing.py`: `decide_execution_route` takes one new keyword, `full_frame_capacity: PricedCapacity | None = None`. The `:477` raise uses it when set, else `UnpricedCapacity`.

Message (priced): summary, then "The estimate is {estimate_bytes} bytes. With its 30% error band that is {banded_bytes} bytes, which is not under the budget of {budget_bytes} bytes. The host limit is {host_limit_bytes} bytes. No bounded route applies (out-of-core: {ooc_code}; sequential: {route_reason}). Reduce the job size, make it out-of-core-eligible, or force execution_mode='full_frame' to override at your own memory risk." Code: `fk_full_frame_oom_risk_rejected`. This names the compared figure exactly: `fits` tests `estimate * (1 + 0.30) < budget`.

Tests:

- Extend `tests/unit/execution/test_fk_capacity_refusal.py` with the priced case.
- Extend `tests/unit/execution/test_byte_estimate_routing.py`: a resident linked job with `fidelity_report=True` whose estimate is over the budget is refused with the four integers in the message, and `banded_bytes > budget_bytes`; the same job with an unpriceable string column is refused unpriced.

Acceptance: the audit's job c (`--fidelity`, 3M rows) is refused with byte counts. Mutations: pass `None` at the call site (priced test red); report the estimate without the band as the compared figure (the `banded_bytes > budget_bytes` assertion red).

Risk: R2. No baseline growth. Module ceiling unchanged.

### M3. A memory verdict and a live notice for `sequential` under `auto` (V1-1, G30)

Goal: after the decision and before dispatch, a job routed to `sequential` under `auto` gets a verdict. A strict lower bound over the host limit refuses. An unproven fit runs. With a known host limit, every such job sends one notice, even a tiny job. V1 accepts this noise. Suppressing notices for low floors would silence d1.

The lower bound (B1). Let R be the tables resident in `caller_sources` for the whole run, and M the mask tables. Then:

`floor = input_bytes(R, charge_pandas=False) + max over t in M of (pandas_bytes(t) + (footer_input_bytes(t) if t is lazy else 0))`

Shared buffers in R count once (`input_bytes` takes the union of buffer ranges). A lazy table counts only while it is loaded, one at a time (3.3). A lazy table with no facts (`cached_facts` is `None`) is left out of the max, which keeps the result a floor. Use zero for an empty max. For lazy numeric columns with ArrowDtype metadata, omit any pandas charge that the footer cannot prove. Section 15 tracks the existing `lazy_spec` overcharge. The lazy-transform route (`:266`) is not priced and gives `UNKNOWN`: a transform can shrink a table.

Files:

- `execution/pipeline/_resident_fit.py`:
  - `FitCodes(refused, unknown)`, a frozen pair. `resident_fit_verdict` reads its codes from `ResidentFitFacts.codes` (default: today's no-relationship codes) in place of the refused and unverified literals at `:135`, `:140` and `:150` (the `FIT` codes at `:133` and `:149` stay no-relationship only, since a floor alone never gives `FIT`). `_lower_bound_verdict` (`:332`) takes `codes: FitCodes` as an input. No second verdict function (H2).
  - `_priced_tables` (`:391`) gains the B1 residency rule: it returns the resident specs and the per-mask-table lazy terms separately, so the caller can take the max.
  - `gather_sequential_fit(ctx, decision)` reads the sizes and calls `_lower_bound_verdict(floor, kill, n, codes=SEQUENTIAL_CODES)`. It compares nothing.
  - `store_resident_fit` (`:190`) adds a second scope, `execution_mode == "auto"` and `decision.route == "sequential"`. On `INSUFFICIENT` it raises `fk_capacity_refusal(PricedCapacity(floor, floor, budget, kill, route="sequential"))`. On `UNKNOWN` it sends the notice only with a known host limit. If `kill_ceiling()` returns `None`, keep the `UNKNOWN` verdict and skip the notice. The zero fields used at `:361-366` do not describe a measured limit. It stamps the verdict on `decision.resident_fit`.
- The notice (B2): `get_active_channel().warning("fk_sequential_fit_unverified", reason=...)`. `ProgressChannel.warning` (`progress.py:296`) gains a `reason: ReasonRecord | None = None` keyword that it passes to `WarningEvent`, which already accepts a `reason` group (`_progress_events.py:243`). The reason's context carries `counts` `lower_bound_bytes`, `budget_bytes` and `host_limit_bytes`. Code and integers only. It goes out before `emit_route` and `execute_route` (`execution/_pipeline.py:367-370`), so the CLI prints it before masking starts. The INFO log line stays as a second record, but it is not the user channel: the CLI has no console handler for engine INFO records (`CLI:src/decoy/ui/output.py:346-348`).
- `reasons/_record.py`: add `lower_bound_bytes`, `budget_bytes` and `host_limit_bytes` to `COUNT_KEYS` (`:34`). The closed key set is a serialized contract (sign-off).
- `execution/_errors.py`: the factory maps `PricedCapacity(route="sequential")` to the new code.
- `reasons/runtime/`: new `fk_sequential_capacity_exceeded`, summary "A linked job would hold more memory than this machine can give it on the sequential route." Retry class `ENVIRONMENT_REPAIR`, as `nonfk_full_frame_capacity_exceeded`.
- `reasons/route/`: new `fk_sequential_fit_unverified`, summary "The sequential route's memory fit could not be proven; the job runs."
- `_capacity/codes.py`: add `fk_sequential_capacity_exceeded` to `CAPACITY_REASON_CODES`. The CLI then exits 5 with no CLI code change (`CLI:src/decoy/cli/gate/_run.py:43`).
- `execution/_pipeline_route_exec.py`: the sequential `quality_metrics["execution"]` block (`:168`) gains a `memory` entry from `resident_fit_metrics(decision.resident_fit)`. Budget: at most 3 lines; the file stays at or under 600 (V2-3). This record exists only after success; the notice is what the user sees on a kill.
- `docs/execution-backends.md`: one paragraph on the sequential check, the notice and the two codes.

Refusal message: summary, then "The lower bound is {lower_bound_bytes} bytes, the budget is {budget_bytes} bytes and the host limit is {host_limit_bytes} bytes. Run on a machine with more memory, or reduce the job size." The budget is `resolve_budget(out_of_core_budget_bytes).budget_bytes`, the same budget M2 reports. It is shown, not compared. The comparison uses the host limit only (D-7); `--max-memory` does not move it until 1.x (D-4).

Producer inventory: M3 adds rows for `fk_sequential_capacity_exceeded` (the factory in `execution/_errors.py`, and the `module_const` in `_capacity/codes.py`) and for `fk_sequential_fit_unverified` (`FitCodes` in `execution/pipeline/_resident_fit.py`). Three rows in. That is growth (sign-off).

Tests:

- Extend `tests/unit/execution/test_resident_fit.py`: one parametrized table for `_lower_bound_verdict` with `SEQUENTIAL_CODES` (no ceiling, under, equal, over), and a Hypothesis property that the verdict is never `INSUFFICIENT` when the floor is at or under the ceiling and never `FIT`. The existing no-relationship cases keep their codes (default `FitCodes`).
- B1 test, same file: a 3-table linked job of lazy Parquet sources (`resident_fallback=False`) where each table's input plus pandas term is under the ceiling but the sum of all three is over it gets `UNKNOWN`, not a refusal. Mutation that must turn it red: sum every lazy footer in place of the max.
- Extend `tests/unit/execution/test_resident_fit_decision.py`: use the resident AT-4 fixture on an auto sequential route. Assert the refusal code, the exact floor and zero executor calls. With the ceiling above the floor, the same job runs, carries `UNKNOWN` with the numbers, and a `CallbackSink` receives one `WarningEvent` with code `fk_sequential_fit_unverified` and the three counts before the first `PhaseEvent` of the `mask` phase; a forced `execution_mode="sequential"` job is not checked and sends no notice. With `kill_ceiling()` set to `None`, the auto job runs with `UNKNOWN` and emits no memory notice.
- `tests/unit/reasons/test_capacity_reason_codes.py`: the new code is in `CAPACITY_REASON_CODES`.
- Canary: marker strings in table and column names are absent from the refusal, the notice and the log line.

Acceptance:

- The end-state doc 9 test "the standard job under a host limit below its lower bound is refused before the read, with byte counts" passes for resident input. M4 closes it for lazy input.
- Audit d1 (standard job, 10M rows, 8 GB cap). The floor, computed with the engine's own `_resident_bytes.py` on the standard schema (`gen_input.py` and `standard_run.decoy` on `bench/standard-run-2026-12-11`; generated at 1% scale with the same seed and scaled by 100):

  | Table | Rows | Arrow input bytes | pandas term |
  |---|---|---|---|
  | customers | 1,000,000 | 253,187,800 | 96,000,000 |
  | orders | 3,000,000 | 547,471,100 | 288,000,000 |
  | order_items | 6,000,000 | 1,166,034,900 | 552,000,000 |

  On the CLI path all three are resident after the fallback read. Floor = 1,966,693,800 + 552,000,000 = 2,518,693,800 bytes, under the 8 GB cap. So d1 is not refused. It gets the notice before masking starts and then runs as today; the kernel kill still happens, but it is no longer silent. The figure assumes no Arrow-backed pandas columns; if the build marks string columns Arrow-backed, the pandas term falls and the floor is lower still. The floor is far below the 8.4 GB peak because the pandas term counts one 8-byte pointer per string cell, not the string objects (pyarrow deduplicates them, so they are not a strict floor).
- No route changes. Every routing test, and the boundary corpus if PR #1042 has merged, keeps its recorded route and reason.
- Mutations: compare with the admission ceiling instead of the host limit (a job between `A` and `H` must still run); drop the pandas term from the floor; sum the lazy terms (B1 test); return `FIT` for a floor under the ceiling; send the notice after `execute_route` (the event-order test).

Risk: R2. Full-suite trigger: yes (section 8). Owner sign-off: section 7.

### M4. The same verdict before the whole read (V1-1, G30, lazy input)

Goal: on the CLI path, a linked job that will be read whole and then routed to `sequential` is refused before the read when its footer input bytes are over the host limit.

Use the admission result when the linked fallback has one. Check the tables selected for a whole read when `auto` has `eligible and not cyclic` and `admitted` is false. Earlier returns, such as the vault path, have no admission result. They keep their existing behavior. The final route can still change after materialization.

Pricing (H1): input bytes only, `charge_pandas=False`, exactly as `check_pre_read` already prices no-relationship tables (`_resident_fit.py:263`). After the read every one of these tables is held, so their summed input is a floor. The pandas term is not added here: the job can still move to `out_of_core` after the read (`execution/_null_int_guard.py:100-124`), and that route never makes the pandas copy. M3 adds the pandas term after the route is decided.

Files:

- `execution/pipeline/_lazy_input.py`: `resident_fallback_tables` returns the `BoundedAdmission` it computed beside the table set (one small frozen result), so the caller does not ask the router twice.
- `execution/pipeline/_resident_fit.py`: `check_pre_read` (`:234`) keeps its no-relationship branch and adds a linked branch for the sequential-bound case. The existing branch keeps `_footer_or_none` and its `footer_facts()` call. Both branches call `_lower_bound_verdict` over `lazy_spec(..., charge_pandas=False)` specs, with their own `FitCodes`. In the linked branch a CSV or fixed-width table is priced only when `cached_facts` returns facts (C1); otherwise it is left out, the read goes ahead, and M3 prices it after the read.

Tests:

- Extend `tests/unit/execution/run_stream/test_lazy_input.py`: a 3-table linked job of lazy Parquet sources with the ceiling patched below the summed footer input raises `fk_sequential_capacity_exceeded`, and a spy on `materialize_source` records zero calls; a job whose input is under the ceiling but whose input plus pandas term is over it is not refused here (H1); a CSV twin with no counted facts reads; a job that out-of-core admits is not checked.

Acceptance: the end-state doc 9 test for the standard job passes on the lazy Parquet path, with nothing read before the refusal. For d1 the pre-read input sum is 844,000,000 bytes (footer widths), so d1 is not refused here either. Mutations: check after `materialize_source` (spy test red); add the pandas term (the H1 case red).

Risk: R2. No trigger beyond T1.

### M5. CLI prints the notice live (CLI repo, V1 scope)

Moved into V1 scope (B2). The kill gives no later chance to print, so the line must appear when the notice arrives.

Files:

- `CLI:src/decoy/cli/run/_flow.py` (`:232-252`): add one consumer to the run's progress fan-out (`ctx.progress.add(...)`).
- `CLI:src/decoy/ui/progress.py`: the consumer prints one line on the stderr console when it receives a `WarningEvent` with code `fk_sequential_fit_unverified`: "Memory fit not proven: lower bound {n} bytes, budget {n} bytes, host limit {n} bytes. The run continues." It reads the three counts from the event's reason context. It prints in non-TTY runs too (the spinner is off there, the line is not). `--quiet` suppresses it, as it suppresses other notices.
- `CLI:src/decoy/cli/exit_codes.py`: add `fk_sequential_capacity_exceeded` to the code list in the `EXIT_CAPACITY` docstring.

Tests: a CLI unit test feeds the consumer the event and asserts one stderr line with the three integers and no table name; a second event with another code prints nothing. Exercise the run wiring and assert the same line on non-TTY stderr end to end. Check `--quiet` suppresses it.

Depends on M3 and an engine pin bump. Risk: R1.

### C1. Parse a CSV once on the linked resident-fallback path (V1-3, G34)

Goal: the measured linked job (shape b) still parses each CSV once before masking. Linked pricing adds no count pass.

Files:

- `execution/_pipeline_routing_signals.py`: split the first half of `out_of_core_routing_signals` (`:282-291`) into `out_of_core_compatibility(plan, *, registry, graph, caller_sources, config, forced=False) -> tuple[bool, str | None]`. It passes `sources=caller_sources`, `source_types=_source_arrow_types(caller_sources)` and `forced=forced` to `out_of_core_admission` for the `code_set` null check (`:90`), then `decline_out_of_core` (from `_transforms_admission.py`) when `config` is set. `out_of_core_routing_signals` calls it and then reads the rows. `_source_arrow_types` reads schemas only; a `CsvLazySource.schema` is the header (`_lazy_csv.py:153-169`), not a count. Net line count zero (paid in the same file).
- `execution/_pipeline_routing.py`: `bounded_admission` (`:221`) calls `out_of_core_compatibility` in place of `out_of_core_routing_signals`. `forced` stays `False`, as today (`bounded_admission` never passed it).
- `profile/_lazy_identity.py`: add `LazyFileIdentity.cached_facts() -> FooterFacts | None`. It returns the stored facts when one stat shows the same file identity, else `None`. Make `footer_facts()` reuse this cache check before its existing count pass.
- `execution/pipeline/_resident_fit.py`: keep `_footer_or_none` for existing callers. Give the M4 linked pre-read branch and the M3 sequential gather in `_priced_tables` one shared facts lookup. For `LazyFileIdentity` it reads `cached_facts()`. The no-relationship gather keeps its current lookup. Use the public source interface for the linked lookup. Expose `cached_facts()` on the Parquet `LazySource` as a footer read. The CSV and fixed-width mixin supplies its cached-only override.

Revision 1 also cached facts in `CsvLazySource.to_table`. That is removed (B3): `to_table(columns=...)` builds a projected table (for example the one-column read at `execution/_pipeline_mixed_route.py:147`), so its facts would describe a subset schema, and a later batch read would apply that schema and drop columns (`_lazy_csv.py:87`).

Tests:

- New `tests/unit/execution/test_csv_parse_once.py`: a 3-table linked CSV job through `run_pipeline(resident_fallback=True)`. A spy wraps `decoy_engine.profile._lazy_csv.read_csv_source` (the name `_lazy_csv` looks up) and counts full passes (calls with `chunksize` set) per table. A `CallbackSink` marks the moment the `mask` phase starts. Assert exactly one full pass per table before that marker. This is the end-state doc 9 test "a CSV job parses each source once before masking" for this path, and the R10 stand-in until the record exists.
- In M4, exercise linked `check_pre_read` with a known ceiling. A counted CSV over the ceiling refuses. An uncounted CSV reaches linked pricing and starts zero `read_csv_source` passes. In C1, touching a counted file makes `cached_facts()` return `None`.
- `tests/sentry/test_lazy_identity_single_path.py` stays green (the identity check stays in `LazyFileIdentity`).

Acceptance:

- The spy test above.
- No route or verdict changes. `bounded_admission` returns the same `admitted` on every existing test; the existing parity test holds it equal to `resolve_execution_route`.
- Bench on the Linux test machine after merge: audit shape b (`scripts/bench-standard-run/shape_b_csv.decoy`) drops by about 60 s. Record the number in the PR. The owner allowed standard-run benches on 2026-12-11.
- Mutations: restore the row read in `bounded_admission` (spy test red); use `footer_facts()` for a CSV in linked pre-read pricing (AT-9 red after M4); return stored facts without the stat (touched-file case red).

Control in `tests/unit/execution/run_stream/test_lazy_input.py`: run a no-relationship declared-casting job with an uncounted lazy CSV and a known ceiling below its input floor. Expect `nonfk_full_frame_capacity_exceeded` and zero `materialize_source` calls. The count pass still runs before the whole read.

Risk: R2 (input path, file identity). No trigger beyond T1.

## 6. V1-3 stops here: the part that does not fit one slice

C1 fixes the measured case. A CSV that stays lazy is still parsed twice, once by the count pass and once by the batch read. Two paths do this.

1. A job with no relationship. `resident_fallback_tables` keeps mask tables lazy (`_lazy_input.py:96`, `:129`). The chunk router reads `source_facts(src)` (`execution/_chunked_input.py:121`) for the auto-chunk threshold (`execution/_planner.py:487`), which runs the count pass. The chunked lane then reads the batches.
2. A linked job that out-of-core admits. `_resolve_largest_mask_table_rows` reads `num_rows` for the out-of-core size threshold, then the route reads the batches.

A fix needs CSV facts that do not need a full parse. At least six readers take these facts as exact today: the auto-chunk threshold, the out-of-core size threshold (`decide_execution_route` `:367`), the chunked lane's null counts, `execution/_mem_estimate_arrow.py:248`, `execution/_pipeline_route_exec.py:540`, and the identity protocol. An estimate near a threshold can move a job across it, and the end-state doc 5.1 says V1 items change no route. That is a route-affecting change across six readers. It does not fit one small slice.

One reader has a cheap exact answer. The auto-chunk threshold only asks "are there at least `threshold` rows". A prefix count that stops at `threshold + 1` rows answers that exactly, with no estimate, so it cannot move a route. On a 10M-row file with the default threshold it reads a small prefix, not the file.

Per the brief, this part stops here and is reported. Recommended next step: a new row, CSV-FACTS-ESTIMATE, leaning V1. Its first slice is the prefix count for the auto-chunk threshold. Later slices decide per reader whether an estimate or the exact count taken during the batch read serves it. It needs a maintainer call (section 15, Q1).

## 7. Out of scope, new codes and owner sign-off

Out of scope (1.x or V2):

- Choosing a bounded route instead of refusing (ROUTE-SET, SEQ-RETIRE; end-state steps 6 to 11).
- Pricing the unbounded parts of `chunked` and `out_of_core` (G36, step 10).
- `--max-memory` capping the host-limit comparison (G32, D-4, step 12).
- A "killed" message after a kernel kill (D-8). The M3 notice comes before the kill and does not replace it.
- Forced `execution_mode="sequential"` jobs. They keep today's behavior.
- The CLI preflight (`decoy validate preflight`, `execution/capacity.py`) learning the sequential check.
- Parse-free CSV facts on lazy paths (section 6).
- The decision record and its `parse_passes` field (ROUTE-RECORD R1). C1's spy test stands in for R10 until then.

New reason codes (M3):

- `runtime.fk_sequential_capacity_exceeded`, a capacity verdict, added to `CAPACITY_REASON_CODES`.
- `route.fk_sequential_fit_unverified`, also the notice's code.

Needs owner sign-off before merge (maintainer question MEMLIMIT-SIGNOFF on the board):

1. M1: two message fields in `tests/unit/execution/r3_failure_trace_baseline.json` change. Codes do not.
2. M3: two new registered codes, and one new member of the public `CAPACITY_REASON_CODES` (`decoy_engine.errors`). CLI exit 5 then covers the new refusal.
3. M3: a new `memory` entry inside the sequential `quality_metrics["execution"]` block. D-5 marks these blocks unstable, so this grows a block that will be removed.
4. M3: three new `COUNT_KEYS` in the reason context (`lower_bound_bytes`, `budget_bytes`, `host_limit_bytes`). The key set is closed and serialized.
5. M3: `ProgressChannel.warning` gains a `reason` keyword, and the progress stream carries a `WarningEvent` with a reason group for this code. This is the version-1 event shape the module already allows, used by a warning for the first time.
6. M5: the CLI slice moves into V1 scope and prints the notice live on stderr.
7. Producer inventory (`tests/fixtures/f29/producer-inventory.json`): M1 is four rows out and two in; M3 is three rows in. M3's rows are growth.

No allowlist, census or fan-out growth is planned. `_pipeline_routing_signals.py` keeps its ceiling of 633 (M2 and C1 pay for their lines in the same file). `_pipeline_route_exec.py` stays at or under 600. `execution/` keeps its fan-out of 99.

## 8. Test scope

T1 for every slice: the impact selection on the slice head (`scripts/dev/_select_tests.py`, run by the orchestrator through `decoy-test t1`; builders run their named tests by path and report "t1 not run"), plus the named tests above, the guards `tests/sentry/test_module_size.py`, `tests/sentry/layout/test_package_fanout.py`, `tests/sentry/test_reason_registry.py`, `tests/sentry/test_reason_registry_when_rows.py`, `tests/sentry/test_reason_baseline_frozen.py` and `tests/sentry/test_lazy_identity_single_path.py`, and lint, format and type checks.

Impact rows to add to the selection:

| Slice | Extra test sets |
|---|---|
| M1, M2 | `tests/unit/execution/test_pipeline_routing*.py`, `test_byte_estimate_routing.py`, `test_out_of_core_routing.py`, `test_prefer_bounded_fk_routing.py`, `test_capacity_estimate_job*.py`, `test_r3_failure_publication_trace.py`, `tests/unit/limits/test_hard_limits_sweep.py` |
| M3, M4 | `tests/unit/execution/test_resident_fit*.py`, `tests/unit/execution/run_stream/test_lazy_input.py`, `tests/unit/reasons/test_capacity_reason_codes.py`, `tests/unit/execution/test_r3_public_signature_freeze.py`, the progress event tests (`tests/unit/progress/`) |
| C1 | `tests/unit/profile/test_lazy_csv*.py`, `tests/unit/execution/run_stream/test_lazy_input.py`, `tests/unit/execution/test_resident_fit.py`, `tests/parity/empty_source/test_type_parity.py` |
| M5 | CLI `tests/unit/run/`, `tests/unit/run_progress/` and `tests/e2e/run_progress/test_run_progress_events.py`. Cover one live stderr line in a non-TTY run and silence under `--quiet`. |

Run the round-2 checks on a test node after implementation. From the engine root, run `pytest -q tests/unit/execution/test_csv_parse_once.py tests/unit/execution/test_resident_fit.py tests/unit/execution/test_resident_fit_decision.py tests/unit/execution/run_stream/test_lazy_input.py`. From the CLI root, run `pytest -q tests/unit/run tests/unit/run_progress tests/e2e/run_progress/test_run_progress_events.py`. Expect both commands to pass with the controls and stderr assertions above.

Full-suite triggers (`dev-rules/testing.md`, "Test depth"):

| Slice | Trigger | Full suite |
|---|---|---|
| M1 | None. Messages are not a frozen contract and no code changes. The R3 trace baseline is one test's fixture, not shared test configuration. | No. T1 and the gate set. |
| M2 | None | No |
| M3 | Frozen contract surface and serialization: `CAPACITY_REASON_CODES` (public, read by the CLI), the closed `COUNT_KEYS` set, and the progress event stream. | Yes. One full suite on the slice head, diffed against the stored main baseline. It may ride a train. |
| M4 | None | No |
| M5 | None (CLI run and e2e stderr tests) | No |
| C1 | None. No fixture, schema, lock or contract; `cached_facts` is additive. | No |

Test strength: mutations are listed per slice. Grade the changed units: `fk_capacity_refusal`, `resident_fit_verdict` with `FitCodes`, `gather_sequential_fit`, `_priced_tables`, `bounded_admission`, `LazyFileIdentity.cached_facts`.

## 9. Reuse inventory

| Need | Existing code reused | New code |
|---|---|---|
| Host or cgroup limit | `kill_ceiling()` and `out_of_core.detect_effective_memory_bytes` | none |
| Lower bound of resident bytes | `lower_bound_bytes`, `input_bytes`, `pandas_bytes`, `resident_spec`, `lazy_spec` (`execution/pipeline/_resident_bytes.py`) | the max over lazy mask tables (B1) |
| Verdict | `resident_fit_verdict` and `_lower_bound_verdict` (`execution/pipeline/_resident_fit.py:104`, `:332`) | `FitCodes` input |
| Refusal text | `capacity_message` (`execution/_errors.py:102`) | `fk_capacity_refusal` wraps it |
| Live notice | `get_active_channel()` (`progress.py:508`), `WarningEvent` with its `reason` group, `ReasonContext.counts` | a `reason` keyword on `warning` |
| Metrics shape | `resident_fit_metrics` (`execution/pipeline/_resident_fit.py:163`, defined and unused today) | none |
| Budget | `resolve_budget` | none |
| Full-frame estimate | `_static_estimate` (`_resident_fit.py:428`), `estimate_peak_bytes` (`execution/_mem_estimate.py:442`) | split into `full_frame_estimate_bytes` |
| Facts already counted | `LazyFileIdentity._seen` and `_identity` (`profile/_lazy_identity.py:58-73`) | `cached_facts` |
| CLI live output | the run's progress fan-out (`CLI:src/decoy/cli/run/_flow.py:242`) | one consumer |

## 10. Enumerations

### 10.1 Exit paths

- Refusal at routing, before dispatch: the four raises at `_pipeline_routing.py:267`, `:477`, `:526`, `:542`, all through the factory after M1.
- Refusal after routing, before `execute_route`: M3 in `store_resident_fit` (called at `_pipeline_context.py:574`). No executor and no output are open.
- Refusal before the whole read: M4 in `check_pre_read` (`_resident_fit.py:234`). Nothing is read yet.
- Notice and run on: With a known limit, M3 sends the `UNKNOWN` notice before `execute_route` (`_pipeline.py:367-370`); the job runs.
- Kernel kill after the notice: unchanged process death; the notice is already on stderr.

### 10.2 Routes

- `sequential` under `auto`: gains the verdict and the notice (M3, M4). Decided at `_pipeline_routing.py:465` and `:494`, and the lazy-transform return at `:266`.
- `full_frame`: unchanged route; its refusals gain the factory and byte counts (M1, M2).
- `out_of_core` and `chunked`: not checked in this plan. C1 changes only how `bounded_admission` (`_pipeline_routing.py:183`) gets its answer, not the answer.
- Forced `execution_mode`: no new check and no notice.

### 10.3 FK shapes

- Linked pure-mask job, out-of-core not admitted: the M3 and M4 target.
- Linked job with a lazy transform: `UNKNOWN`, notice if the limit is known, runs (`_pipeline_routing.py:266`).
- Generate-and-mask linked job: row-threshold refusals go through the factory with the same codes (`_pipeline_routing.py:526`, `:542`).
- Cyclic or not sequential-eligible: unchanged; routing refuses it as today.
- No relationship: `check_pre_read` still calls `footer_facts()` before a whole read. Declared casting has an explicit refusal control.

### 10.4 Fields

- `PricedCapacity`: `estimate_bytes`, `banded_bytes`, `budget_bytes`, `host_limit_bytes`, `route`.
- `RowThresholdCapacity`: `rows`, `threshold_rows`, `count_kind`.
- `UnpricedCapacity`: `code`.
- `FitCodes`: `refused`, `unknown`.
- Notice reason counts and `quality_metrics["execution"]["memory"]`: `lower_bound_bytes`, `budget_bytes`, `host_limit_bytes` (the metrics entry also has `verdict` and `code`).

### 10.5 Output surfaces

- `ExecutionError` message and code (`execution/_errors.py:102`).
- CLI exit code: exit 5 for codes in `CAPACITY_REASON_CODES`.
- Progress stream: one `WarningEvent` per linked auto sequential run on `UNKNOWN` with a known limit (`progress.py:296`); the CLI prints it on stderr (M5).
- `quality_metrics["execution"]` for `sequential` (`_pipeline_route_exec.py:168`).
- One INFO log line on `UNKNOWN`. No data output changes: no file, vault or report bytes change.

## 11. Acceptance tests (red first)

Each test is written first and shown red on main.

| ID | Slice | Test | Red on main because |
|---|---|---|---|
| AT-1 | M1 | `test_fk_capacity_refusal.py`: each of the four refusals starts with its code's registered summary, names its count kind ("exact count" or "estimated count") where it has one, and names no file path | today's texts start "FK job rejected before read", have no count-kind token, and the byte-estimate text names `docs/plans/2026-07-10-...` |
| AT-2 | M1 | `test_fk_capacity_raise_uses_factory.py` | four direct raises exist |
| AT-3 | M2 | `test_byte_estimate_routing.py`: refusal names the estimate, the banded figure, the budget and the host limit, with banded over budget | today's text has no figure |
| AT-4 | M3 | `test_resident_fit_decision.py`: use three linked resident mask tables with 2, 3 and 4 rows. Each has one non-null int64 column, its own exact-size buffer and no pandas metadata. Input is 16 + 24 + 32 bytes. The largest pandas term is 32 bytes. Set H to 100 bytes. Assert the refusal reports a 104-byte floor, code `fk_sequential_capacity_exceeded` and zero `run_sequential` calls. | main dispatches the job. Omitting the resident pandas term would give 72 bytes and dispatch it too. |
| AT-5 | M3 | same file: under the ceiling, one `WarningEvent` with the three counts arrives before the `mask` phase starts | no notice today |
| AT-6 | M3 | `test_resident_fit.py`: lazy 3-table job, each table fits, sum over the ceiling, gets `UNKNOWN` (B1) | no sequential verdict today; the test pins the max rule |
| AT-7 | M4 | `test_lazy_input.py`: lazy Parquet linked job with input over the ceiling refuses and `materialize_source` spy has zero calls | the read happens today |
| AT-8 | C1 | `test_csv_parse_once.py`: one full pass per CSV table before the `mask` phase marker | two passes today |
| AT-9 | M4 | `test_resident_fit.py`: exercise linked `check_pre_read` with one uncounted CSV and one priced Parquet table. Spy on `read_csv_source`. Assert zero CSV parses and a refusal when the Parquet input alone exceeds H. | main skips linked pricing. An unconditional count in the new branch trips the spy. |
| AT-10 | M5 | CLI unit test: the notice prints one stderr line with three integers | no consumer today |

Controls (green on main and after): existing routing scenarios keep their routes and codes. The no-relationship declared-casting control in C1 still refuses before materialization. M4 also checks that a counted linked CSV over H refuses before the read.

## 12. Frozen contracts

| Contract | Change | Rule |
|---|---|---|
| Reason registry and `reason-baseline.json` | two codes added in M3 | additive only; the baseline file is not edited; f29 fixtures regenerated in the same commit |
| `CAPACITY_REASON_CODES` (public, `decoy_engine.errors`) | one member added in M3 | additive; owner sign-off; CHANGELOG `Added` |
| `COUNT_KEYS` (reason context, serialized) | three keys added in M3 | additive; owner sign-off; CHANGELOG `Added` |
| Progress event stream (schema version 1) | a `WarningEvent` with a `reason` group | uses existing fields only; no schema version change |
| Existing codes `fk_full_frame_oom_risk_rejected` and `_estimated` | no change | M1 tests hold each scenario to its code |
| Refusal message text | richer text in M1 and M2 | not a frozen contract; the R3 trace baseline is updated with owner sign-off |
| `quality_metrics["execution"]` | `memory` entry for `sequential` in M3 | D-5 marks it unstable; CHANGELOG `Added` |
| `LazySource` and `LazyFileIdentity` protocol | one additive method in C1 | `tests/sentry/test_lazy_identity_single_path.py` |

## 13. Class table

Classes from the plan contract that `plan-lint` checks. The dev-rules catalog `catalogs/recurring-defects.md` is a separate list; its item 3 (no exception context) and item 2 (strict types) apply to the factory and are in M1's tests.

| # | Class | Applies | Structure that closes it | Proof | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | refusal messages, the notice, `memory` entry, log line | the factory and the notice take integers and registered codes only; no string field | canary tests in M1 and M3; `ReasonContext` refuses unknown keys | add a table-name field to `PricedCapacity` and render it (canary red) |
| 2 | Cleanup on an exit path | M3 and M4 refusals | both raise before any executor, staging or output is opened | AT-4 and AT-7 spies | move the M3 call after `execute_route` (AT-4 red) |
| 3 | State and concurrency | none | N/A: revision 2 adds no cached state; `cached_facts` only reads the cache the count pass already writes, and the verdict is pure | n/a | n/a |
| 4 | Route parity and silent fallback | `bounded_admission` in C1; no route change in M1 to M4 | `out_of_core_compatibility` is the one admission-plus-decline pair for both callers; existing parity test with `resolve_execution_route` | existing parity test, routing tests | drop `decline_out_of_core` from `out_of_core_compatibility` (parity test red) |
| 5 | Referential integrity | linked jobs are refused or run unchanged | no masking or key path changes; a refusal stops the whole job | existing FK tests in the T1 selection | N/A: no key handling changes in this plan, so there is no mechanism to mutate |
| 6 | Untrusted producer | file sizes and footers read for pricing | a footer only raises the floor; an unreadable footer leaves the table out, which can only lower the floor | Hypothesis property in M3 | treat an unreadable footer as a large table (property red) |
| 7 | Check then use (toctou) | facts reused by `cached_facts` for pricing | one stat compares the file identity with the one stored by the count pass; a changed file gives `None` | C1 touched-file case | return stored facts without the stat (touched-file case red) |
| 8 | Weak tests, overclaimed evidence | spies, event order and byte-count assertions | assert exact codes and exact integers; spies count calls; the notice test checks order against the `mask` phase | AT-1 to AT-10 | assert only the code, not the numbers (M1 mutation list catches the dropped `rows`) |
| 9 | Refactor drift | M1 moves four raises behind the factory; M2 splits `_static_estimate`; C1 splits `out_of_core_routing_signals` | codes and routes unchanged per scenario; message tests updated with numbers, none dropped | M1 tests, sentry AT-2, routing tests | swap the exact and estimated codes in the factory (AT-1 red) |
| 10 | Frozen contract drift | registry, `CAPACITY_REASON_CODES`, `COUNT_KEYS`, progress events, `quality_metrics` | additive changes only, owner sign-off, f29 fixtures regenerated in the same commit | reason sentries, `test_capacity_reason_codes.py`, progress event tests | drop the new code from `CAPACITY_REASON_CODES` (capacity code test red) |

## 14. Pre-mortem

Ways this plan fails, and the guard for each.

1. M3 refuses a job that would have finished. Cause: the floor counts memory that is not held at once. Guard: resident tables count once and lazy tables by the max, not the sum (B1, AT-6); compare with `H`, not `A`.
2. The user still sees nothing before a kill. Cause: the notice goes to a channel the CLI does not print. Guard: the notice is a progress event sent before `execute_route`, M5 prints it in V1, and AT-5 checks the order.
3. A route moves. Cause: C1 changes what `bounded_admission` reads. Guard: the existing parity test and every routing test in T1.
4. The census or fan-out sentry fails. Cause: new lines in `_pipeline_routing_signals.py` or `_pipeline_route_exec.py`. Guard: line budgets in 4.2; no new module.

## 15. Open questions and later items

Open questions:

1. CSV that stays lazy (section 6). Is CSV-FACTS-ESTIMATE V1 or 1.x? Recommendation: V1-leaning, starting with the exact prefix count for the auto-chunk threshold, which moves no route. The readers that need an estimate wait for a maintainer call.
2. The "budget" a refusal names. This plan reports `resolve_budget(--max-memory)` as the budget and compares with the host limit only. Recommendation: keep it, and word the message so the budget is shown, not compared, until D-4.
3. M3's `memory` entry in `quality_metrics`. Accept a short-lived entry until ROUTE-RECORD R1? Recommendation: accept it. The notice covers the kill case.
4. Boundary corpus PR #1042 is still open. If it merges first, M3 and C1 each add a corpus scenario. If not, their named tests stand in.

Later (not in these slices):

- 1.x: count bytes during the `CsvLazySource.to_table` chunk loop and refuse when the running count crosses H.
- `lazy_spec` can overcharge the pandas term for ArrowDtype numeric Parquet columns. Track this existing behavior for 1.x.

- A tighter sequential floor that counts string objects, or a measured probe for linked jobs, so d1 can be refused, not only noticed.
- The end-state "killed" message (D-8), after the kernel kill.
- A notice line in the CLI JSON output, beside the stderr line.
- The no-relationship `UNKNOWN` verdict could use the same notice; today it only logs at INFO.

## 16. Fixes by round

Revision 2, round 1.

| Item | Fix |
|---|---|
| B1 | M3 floor = resident input once plus the max over mask tables of (pandas term plus lazy footer input); AT-6 and the "sum every lazy footer" mutation. |
| B2 | Value-free `WarningEvent` notice before `execute_route`; M5 in V1 prints it live; d1 floor computed (2,518,693,800 bytes): d1 gets the notice, not a refusal. |
| B3 | `to_table` fact cache and identity check removed; old AT-8 and the touched-file `to_table` test dropped; class rows 3 and 7 rewritten for revision 2. |
| B4 | Add `LazyFileIdentity.cached_facts()`. Round 2 narrows its use to linked pricing. |
| H1 | M4 prices input bytes only (`charge_pandas=False`); M3 adds the pandas term after the route is decided. |
| H2 | No new modules; `_lower_bound_verdict` takes `FitCodes`; M2 reuses `_static_estimate`'s expression; `_priced_tables` carries the B1 rule. |
| V2-1 | Anchors fixed: `_execute.py:374`, `decline_out_of_core` in `_transforms_admission.py:112`, C1 reaches `_source_arrow_types` and `forced` through `out_of_core_compatibility`. |
| V2-2 | AT-1 asserts the summary first, the count-kind token and no file path, all new. |
| V2-3 | `_pipeline_route_exec.py` budget of 3 lines, stays at or under 600. |
| V2-4 | M1: four inventory rows out, two in; M3: three rows in. |
| V2-5 | Spy on `decoy_engine.profile._lazy_csv.read_csv_source`; `mask` phase start is the marker. |
| V2-6 | M2 message names the banded figure `fits` compared (30% band). |
| V2-7 | Q1 is V1-leaning; prefix count to `threshold + 1` for the auto-chunk threshold. |

Revision 3, round 2.

| Item | Fix |
|---|---|
| V1, no-relationship whole read | Keep the pre-read count and add the declared-casting refusal control. Limit guard 4.1 and AT-9 to linked pricing. Shape b still parses once. Track a chunk-loop byte limit for 1.x. |
| V1, M3 floor | Include the pandas term for resident mask tables. AT-4 pins 104 bytes with H at 100 bytes. |
| V2-LOG, d1 arithmetic | Correct the Arrow sum to 1,966,693,800 bytes and the floor to 2,518,693,800 bytes. d1 gets the notice. |
| V2-LOG, notice frequency | Accept the notice on tiny runs to keep d1 visible. Section 8 includes CLI run and e2e stderr tests. |
| V1, unknown host limit | Skip the notice when the detector returns `None`. Test that the job runs without reporting a zero-byte limit. |
| DESIGN, admission inputs | Forward `sources=caller_sources` to the existing admission check. |
| DESIGN, existing Parquet pricing | Record the ArrowDtype numeric overcharge under Later. |
