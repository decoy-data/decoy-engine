Status: plan

# ROUTE-OUTPUT-AGREE: the route we show is the route we planned and ran

Date: 2026-12-14. Revision 3 (Dennis rounds 1 and 2). Base: engine `origin/main` `10406d74f` (0.28.16). CLI `origin/main` `ec24921f` (pins `decoy-engine==0.28.16`).

Roadmap row: ROUTE-OUTPUT-AGREE in CLI `docs/roadmap/groups/run.md` (V1, engine and CLI). Source of truth: `docs/plans/2026-12-11-routing-end-state.md` on engine branch `plan/routing-end-state` (revision 3), sections 1.1 to 1.4, 2 (R4, R5), 3.2 (G9, G10), 4.2, 5.1 row V1-2 and 5.2 step 3. In this plan "the end-state doc" means that file.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: established solutions, design notes, choke point, placement), `testing.md` (Test depth, Merge trains), `api-and-compatibility.md`; engine `CODEMAP.md` ("Where things go"), `docs/compatibility-contract.md`; CLI `docs/release/frozen-surfaces.md`, `tests/e2e/run_boundary/budgets.toml`; the test runbook (`~/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`).

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo. `tests/` and `docs/` are repository paths in the repo the slice names. Line numbers are at the base commits above.

Risk: R2 for every behavior slice (public output, a public API and a CLI flag change). The standalone release and repin slice is R1. The Q2 A repin with C1 is R2. No slice is R3. No slice changes which route a job takes or any output data.

Owner questions Q1 (plan-only explain) and Q2 (native state vocabulary) are open on the owner board. Each slice that depends on them is written so both options build. The recommended option is the main text, and the alternative is a named delta in the same slice.

**Fix table. Dennis round 2**

| Item | Class | Edit |
|---|---|---|
| H3 | V1 | REL and C1 use a dry diff of the CLI records. C2 keeps the decline run and records a separate explain case under Q1 A. |
| H4 | V1 | E1 updates every R3 projection and eight explain blocks. E2 adds only legacy backend evidence. Both edit lists preserve the key-set assertions. |
| N3 | V1 | Only columns the whole-frame adapter masked get its backend stamp. E2 and C1 check the full single-table compiled label. |
| N4 | V1 | The Q1 B explain call gets no run progress sink. The test compares the run-result phases with the flag on and off. |
| N5 | V1 | REL renders the Reason line from `route_reason` and checks its value. |
| N6 | V1 | `PlannedRun` carries the open progress channel through route emission. |
| N7 | V1 | The stand-in declares bounded batch writes. Q1 A refuses `--result` before a result file can be written. |
| Self-review | V1 | Under Q2 A the CLI writer lands with the repin. A requested stream can run out of core. C1 reports the observed route and tests the case with no completed run. |
| Size follow-up | V2-LOG | `tests/unit/execution/test_auto_chunk_routing.py` already has 1,369 lines. Edit its existing assertions in place. Put new cases in the pipeline test package. |
| Self-review | DESIGN | New guards and tests use the mapped sub-packages. B11 uses the existing CLI flag registry. The run-result owner emits the plan JSON. |

## 0. The problem in one example

The CLI run boundary record `CLI:tests/e2e/run_boundary/records/chunked_explain_plan.json` shows it today. One run prints both lines:

```text
Route chunked stream (pandas)
Mode: pandas_fallback
```

The card line comes from a CLI copy of the route rules. The explain line is the chunk classifier's answer, not the route. Neither line comes from the decision the engine made before dispatch. The audit of 2026-12-11 found the same split on a sequential job: `--explain-plan` said `pandas_fallback`, and the job ran `sequential`.

## 1. Established solutions

The search: web lookups on 2026-12-14 for the plan-before and plan-after views of PostgreSQL, DuckDB, Spark (with AQE and RAPIDS) and Polars, plus the sources already cited in the end-state doc section 0.2. In the codebase: `route_summary`, `RouteDecision`, `decide_route` and the run-result route model, which this plan reuses.

Every engine below has two views of one plan. The first view is the plan before anything runs. The second view is the same plan after the run, with what changed and what each step did.

| Engine | Plan before the run | Plan after the run | What we take |
|---|---|---|---|
| PostgreSQL | `EXPLAIN` shows the plan the planner chose, with estimates only, and does not run the statement ([docs](https://www.postgresql.org/docs/current/sql-explain.html)) | `EXPLAIN ANALYZE` "causes the statement to be actually executed, not only planned" and adds actual rows and time to each node of the same plan | Two modes. The plan-only mode runs nothing. The run mode shows the plan and the actuals side by side, so "planned" and "ran" can be compared. |
| DuckDB | `EXPLAIN` prints the physical plan | `EXPLAIN ANALYZE` "both pretty-prints the query plan, and executes it", with actual row counts and time per operator ([docs](https://duckdb.org/docs/stable/guides/meta/explain_analyze)) | The same split. The run view adds facts that exist only at run time. |
| Spark with AQE | SQL `EXPLAIN` "doesn't run the query" and shows only the initial plan, "which may differ from what AQE actually runs" ([Databricks AQE](https://docs.databricks.com/aws/optimizations/aqe); [Spark EXPLAIN](https://spark.apache.org/docs/latest/sql-ref-syntax-qry-explain.html)) | Each `AdaptiveSparkPlan` node holds the initial plan and the current plan, and an `isFinalPlan` flag says which one is final. Nodes that already ran keep their metrics. | One record with the initial decision and the changes made after it. The initial decision is never rewritten. This is the end-state doc's "typed transitions" (1.1). |
| Spark RAPIDS | `spark.rapids.sql.mode=explainOnly` prints which operators would stay on the CPU and why, with no GPU run ([FAQ](https://docs.nvidia.com/spark-rapids/user-guide/latest/faq.html)) | `spark.rapids.sql.explain=NOT_ON_GPU` logs each operator that ran on the CPU and its reason | The backend of each unit is stated with a reason code. The plan-only mode uses the same rules as the run. |
| Polars | `LazyFrame.explain()` returns the query plan as a string ([docs](https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.explain.html)). Its `engine` argument names the engine, and Polars falls back to in-memory when the chosen engine cannot run the query. | `LazyFrame.profile()` runs the query and returns the result and a second frame of per-node timings ([docs](https://docs.pola.rs/api/python/dev/reference/lazyframe/api/polars.LazyFrame.profile.html)) | A separate plan call and a separate run call share one planner. The fallback engine is a run-time fact. |

What the survey settles for this plan:

1. One planning entry point serves both views. The engine does not plan twice (end-state R5).
2. The plan-only view starts no executor and writes nothing.
3. The run view keeps the initial decision unchanged and appends what changed (transitions) and what ran (executed backends). It does not rewrite the plan.
4. A lower-level class (the chunk classifier here) is a detail of the plan with its own name. It is never shown as the route. Spark shows a join strategy inside a plan node in the same way.

Why custom code remains: the engine has no plan value today that a caller can read before dispatch. The new code is one frozen value, two builders and one plan-only function. The rules stay where they are.

## 2. Today on main, checked against the end-state doc

The end-state doc cites lines at engine `cff935f5d`. This table checks each reference this row depends on against today's main.

| Doc reference | Today | Verdict |
|---|---|---|
| `CLI:src/decoy/_native_gate.py:327` (G9) | `_chunked_route_label` starts at line 327. It reads `chunked_route` blocks through `_chunked_table_blocks` (`:308`) and builds `chunked stream (native|mixed|pandas)`. `classify_route` (`:355`) builds every other label from `quality_metrics["execution"]["execution_mode"]`, `unified_slice_activation` and `route_summary`. | Confirmed. The copy is two functions: `_chunked_route_label` and the label branches of `classify_route`. |
| `CLI:src/decoy/cli/run/_render.py:192` (G9) | Line 192 is `"applicable": ctx._native_route.applicable` inside the `--json` `native_route` object (`:190-195`). The card line is at `:237-238`. `--explain-plan` renders after the run at `:273-274` from `quality_metrics["execution_plan"]` through `CLI:src/decoy/ui/summary.py:275` (`render_execution_route`), which prints `Mode:` from the `mode` key. | Confirmed, with two more read sites: `:238` and `:274`. |
| `execution/_planner.py:294` (G10) | The `pandas_fallback` return is at line 295 (`return ExecutionPlan(mode="pandas_fallback", ...)`). `ExecutionPlan.mode` is one of `EXECUTION_MODES` (`:91-96`): `chunked`, `sequential_relationship`, `out_of_core_relationship`, `pandas_fallback`. None of them is a layer-1 route. | Confirmed, one line lower. |
| Where the stamp is written (not in the doc) | Five executor-side writes of `quality_metrics["execution_plan"]`, each copying `ExecutionPlan.mode`: `execution/_unified_slice.py:398`, `execution/_pipeline_full_frame.py:228`, `execution/_pipeline_route_exec.py:176` (sequential), `execution/_pipeline_route_exec.py:445` (out-of-core), and `execution/_pipeline_mixed_route.py:301`, which writes a fixed `mode: "chunked"` and a free-text reason. `declared_casting/_refusals.py:78` adds its list into the same block. | The doc names only the planner. The fix must remove all five writes. |
| Decision before dispatch | `run_pipeline` (`execution/_pipeline.py:118`) calls `_ctx.decide_route(ctx)` at `:367`, then `_dispatch.emit_route` at `:368`, then `_dispatch.execute_route` at `:370`. `decide_route` is at `execution/_pipeline_context.py:495`. It returns `RouteDecision` (`execution/_pipeline_context.py:147`; the doc says `:148`). A stream run decides in `execution/pipeline/_stream.py` (`RouteDecision(` at `:259`). | The seam exists. Nothing outside the engine can read the decision before dispatch. |
| Progress route event (not in the doc) | `emit_route` (`execution/_pipeline_route_dispatch.py:284`) sends `lane = execution_plan_decision.mode`, so the `route` progress event can carry `lane="pandas_fallback"`. | Same defect class as G10, on a third output. In scope. |
| Late change of route | The mixed executor falls back in `_fall_back` (`execution/_pipeline_mixed_route.py:114`). It builds a new decision with `dataclasses.replace` at `:125` and `route_reason = "mixed_runtime_declined:<code>"`. | Confirmed (doc 1.1 cites `:114`). This is the one V1 route transition found so far. |
| Executed backends | `route_summary` (`execution/pipeline/_route_summary.py:336`, `RouteSummary` at `:72`) already reads `executed_backends`, `compiled_kernel_ran` and `backend_mix` from the unified-slice nodes, the chunked columns and the out-of-core and sequential disposition entries. | Confirmed. Reuse it. Do not add a second reader. |
| `native.applicable` | Two places carry it. CLI `--json` `native_route` (`applicable`, `state`, `label`) and the run-result document `route.native` (`run_result/_model.py:271`, `NativeRoute(applicable, state)`, `state` in `pandas`, `native`, `unified_slice`), built by the CLI at `CLI:src/decoy/cli/run/_result.py:219-226`. `applicable` means "was a unified-slice candidate", not "what ran". It is `False` for every chunked, sequential, out-of-core and generate run, even when kernels ran. | Confirmed. The roadmap's "`native.applicable: false` reads as ran in Python" is this field. |
| `--native` check (not in the doc) | `post_run_verify` (`CLI:src/decoy/_native_gate.py:415`) passes only when `state == "native"`. The Python API calls the same pair at `CLI:src/decoy/api.py:681-689`. | Any change to `state` changes `--native`. See slice C1. |
| `--explain-plan` today | The CLI flag runs the job, then renders the stamp ("After the run, show the EXECUTION ROUTE", help text at `CLI:src/decoy/cli/run/__init__.py:101` and `:350`). There is no plan-only path. | The doc's V1-2 needs a path that starts no executor. Slices E3 and C2. |

The boundary corpus that the end-state doc uses as the proof for every routing slice (engine PR #1042, branch `feat/routing-c0`) is still open today. This plan does not wait for it. Section 7 says how the tests work with and without it.

## 3. Scope

### 3.1 The guarantee (V1, end-state V1-2)

1. The engine builds one value, the initial route plan, from the `RouteDecision` before dispatch. Explain and dispatch both read it.
2. A plan-only engine entry point returns that value without starting an executor.
3. A real run keeps the initial plan, appends route transitions, and reports the backends that ran.
4. The chunk class is a named field (`chunk_class`) of the plan. It is never the route, in the explain block, the progress event or the card.
5. The CLI label, `--json` and the run-result `native` object are read from one engine view. The CLI copies of the label rules are deleted.
6. `native.applicable` and `native.state` are derived from the executed backends.

No route choice, output table, warning text or exception changes.

### 3.2 Non-goals (stay 1.x)

- ROUTE-RECORD R1 and R2 (end-state 5.2 steps 2 and 3): the full record with `job`, `tables`, `columns`, `memory`, `input` and `resources` blocks, the `ConfigName` type, the evidence file as a reader, removal of the per-route `quality_metrics` blocks, and the generated contract table (R9). The V1 value of this plan is the seed of that record. Step 2 extends it and does not replace it.
- Any change to which route a job takes, including `chunked` as a layer-1 route name and the removal of `mixed` (ROUTE-SET). In V1 the plan reports today's layer-1 values (`full_frame`, `sequential`, `out_of_core`, `mixed`) and names the chunked lane in a separate `lane` field.
- Per-table routes and per-group labels (G7). The V1 label is one line per run.
- Run events `run.route` and `run.column` (RUN-EVENTS). This plan only stops the existing route event from carrying the chunk class.
- Column fallback codes per column (G12) and the first decline per table (G11) beyond what `route_summary.declines` gives today.
- The R1 and R2 AST ratchets (end-state step 1b). This plan adds one narrow sentry for its own choke point (E1).
- The contract notes of V1-4 (a separate docs row).

A review finding outside 3.1 is a follow-up item, not a blocker.

## 4. Design

### 4.1 The engine value

One new private module, `execution/pipeline/_route_plan.py`, holds the value and its builders. It is the only place that turns a `RouteDecision` into anything a reader sees.

```python
@dataclass(frozen=True)
class RouteTransition:
    from_route: str          # a route name (see ROUTE_NAMES below)
    to_route: str            # a route name
    code: str                # a registered route reason code

@dataclass(frozen=True)
class RoutePlan:
    job_type: str            # "mask" | "generate" | "both"
    route: str               # layer-1 route at decision time
    route_reason: str        # registered route reason code
    lane: str | None         # planned_lane(decision): "chunked" or None
    chunk_class: str | None  # ExecutionPlan.mode, a detail, never shown as the route
    chunk_class_reason: str | None   # ExecutionPlan.reason (existing text)
    rejections: Mapping[str, str]    # ExecutionPlan.rejections (existing text)
    transitions: tuple[RouteTransition, ...] = ()
```

- `planned_lane(decision) -> str | None` is the one place that reads the planned lane. It reads the whole `RouteDecision`. It returns `"chunked"` when any of these holds: `decision.route_chunked` (single-table lane, `execution/_pipeline_chunk_route.py:45`); `decision.stream is not None` (the stream route, `execution/pipeline/_stream.py:259`); `decision.split is not None and decision.split.dispatched` (the multi-table split dispatches at least one table, `execution/_pipeline_multi_table.py:81-88`). Otherwise it returns `None`. No other code reads these three fields to name a lane.
- `final_lane(quality_metrics) -> str | None` is the one place that reads the lane that ran. It returns `"chunked"` when `quality_metrics["auto_chunk"]["lane"]` is set, else `None`. Every lane writer on main already sets it (the split at `execution/_pipeline_multi_table.py:469-470`).
- `initial_route_plan(ctx, decision) -> RoutePlan` builds the plan from `RouteDecision` (`route`, `route_reason`, `execution_plan_decision`), `planned_lane(decision)` and the table kinds. It has no rule of its own and decides nothing.
- `completed_route_plan(plan, quality_metrics) -> RoutePlan` adds transitions after the run. It compares `route_name(plan.route, plan.lane)` with `route_name(final route, final_lane(quality_metrics))`, where the final route is `quality_metrics["execution"]["execution_mode"]`. When they differ, it appends one `RouteTransition` with the final reason code. For the mixed fallback the code is the registered prefix `mixed_runtime_declined`, and the sub-code after `:` is a registered decline code. A lane planned and not taken is the same comparison, so it needs no special case.
- Composite `route_reason` values are split into their registered parts. No free text enters `RoutePlan` beyond the two existing planner text fields. They are kept because the CLI already prints them, and they hold config names and counts only. ROUTE-RECORD R1 replaces them with codes.

One route-name map. `ROUTE_NAMES` and `route_name(route, lane)` go in a new leaf module `run_result/_route_names.py`. It sits in `run_result` because `.importlinter` puts `run_result` below `execution`, so `execution` may import it and `run_result` may not import `execution`. `route_name` returns `"chunked"` when `lane == "chunked"` or the summary route is `auto_chunk`, else the layer-1 route. `run_result/_build.py:47` (`_ROUTE_MODE`) is deleted. `run_result/_build.py:94` reads `route_name` and then applies one rule of its own: a name outside the frozen `ExecutionMode` enum (today only `mixed`) becomes `other`. Export the shared names through `run_result/__init__.py` for execution callers. Preserve `unknown` as an absent run-result mode. Point the exhaustiveness guard in `tests/unit/run_result/test_build.py:410` at `ROUTE_NAMES`. `route_label` (4.3) reads the same `route_name`. So the label route and the run-result `execution_mode` cannot disagree, except `mixed` against `other`, which a test pins.

### 4.2 Where it travels

- `quality_metrics["route_plan"]` is stamped on every run, after `execute_route`, by `run_pipeline` alone. It holds `job_type`, `route`, `route_reason`, `lane` and `transitions`. It is value-free (codes, enum values, config names). It is unstable, as V1-4 marks every per-route block.
- `quality_metrics["execution_plan"]` is stamped only when `explain_plan=True`, by the same function, from the same `RoutePlan`. Its keys become `route`, `route_reason`, `lane`, `chunk_class`, `chunk_class_reason` and `rejections`, plus the `declared_route_refusals` list that `declared_casting/_refusals.py:78` adds. The `mode` and `reason` keys are removed, so no reader can show the chunk class as the route by accident.
- `emit_route` sends `lane=planned_lane(decision)`. It never sends the chunk class.
- `RouteSummary` gains additive fields read from `route_plan`: `planned_route`, `planned_reason_code`, `lane`, `transitions`, `label`, `native_applicable`, `native_state`. Existing fields keep their meaning. `route_summary` stays the one reader. This follows the pre-GA additive `RouteSummary` fields of 1b-ii-b and E-EV in `docs/compatibility-contract.md`.

### 4.3 The label and the native view, defined once in the engine

One engine function, `route_label`, builds `label` from the completed plan and the executed backends:

- Route part: `route_name(final route, final lane)` (4.1).
- Backend part, from `backend_mix`: `compiled` gives `native`, `arrow` gives `arrow`, `mixed` gives `mixed`, `python` gives `python`. With no backend evidence the part is left out.
- With a transition, the label names both routes, for example `full_frame (python), planned mixed: mixed_runtime_declined`.

Examples. Today's `chunked stream (pandas)` becomes `chunked (python)`. A 3-table `--chunked` run and an auto split run both show `chunked (...)`, which equals the run-result `execution_mode` `chunked`. Today's `native (compiled kernel)` on the unified slice becomes `full_frame (native)`. A sequential job that ran kernels on some columns shows `sequential (mixed)`, where today it shows `sequential`. A generate-and-mask job shows `mixed (...)`. The card already shows the job type on its `Mode` line.

Backend evidence on the legacy full-frame path (H2). Today a full-frame run that does not take the unified slice records no `executed_backend`, so `backend_mix` is `None` (records `plain_one_table`, `plain_three_tables`, `route_decline_shown`). E2 makes that path write evidence in the shape the other routes use: `_pipeline_full_frame.py` stamps `quality_metrics["full_frame_backends"] = {"columns": [{"table", "column", "executed_backend": PANDAS_ORACLE}]}` only for mask tables and columns that the whole-frame adapter actually masked. The unified slice returns early. Exclude the single-table `decision.route_chunked` lane, `decision.stream`, and tables in `decision.split.dispatched`. Omit generated tables, empty work and columns carried without an adapter call. Use the adapter execution site as the witness (`execution/_pipeline_full_frame.py:149-212`, `execution/_pipeline_generate_mask.py:315`). For a partial split use the whole-frame group that actually ran at `execution/_pipeline_multi_table.py:431-450`. Omit the block when it has no entries. Retain `_split_ran_pandas` for old split records. When `route_plan` is present, use the actual column evidence for the group. `_executed_backends` (`execution/pipeline/_route_summary.py:286`) reads that block beside the unified-slice nodes and the chunked columns. The result: those runs get `backend_mix == "python"` and the label `full_frame (python)`. The label never infers a backend from a missing block.

`native_applicable` is true exactly when `backend_mix is not None`. The existing mix calculation filters declarations and the `none` and `inherited` tokens. Test a declaration-only run. `applicable` stops meaning "unified-slice candidate".

`native_state` is one function, `native_state(backend_mix, compiled_kernel_ran, unified_slice_ran)`, in `_route_plan.py`. Its rule depends on Q2. Both options are buildable, and the schema work for option A is listed in E2.

- Q2 option A, recommended (backend vocabulary). `NativeState` in the run-result schema becomes `native | arrow | python | mixed`, read straight from `backend_mix` (`compiled` gives `native`). `pandas` and `unified_slice` leave the enum. `unified_slice` was a route name, and the route already has its own field. This is a frozen schema change (section 8, item 3).
- Q2 option B (keep today's enum). `compiled` gives `native`. `unified_slice` is given only when `quality_metrics["unified_slice_activation"]` is present and `backend_mix` is `arrow`. Every other `arrow` and every `python` gives `pandas`. `mixed` gives `native` when `compiled_kernel_ran`, else `pandas`. No schema change.

Today's bug that both options fix: `_backend_mix` returns `arrow` for chunked and sequential runs too (`execution/pipeline/_route_summary.py:322-333`), and a mapping of `arrow` to `unified_slice` would name a route that did not run.

`--native` keeps its meaning: it passes when a compiled kernel ran. `post_run_verify` reads `compiled_kernel_ran`, not `state`, so a mixed run still passes, as it does today on the unified slice.

### 4.4 Plan-only entry point

`explain_pipeline(config, sources=None, **kwargs) -> RoutePlan` is a new public engine function. Its parameters are exactly the parameters of `run_pipeline`, so a caller passes the same arguments to both. A test compares the two signatures.

`run_pipeline` is split, with no behavior change, into a private context manager `_plan_run(...)` and the existing dispatch. `_plan_run` is a `contextlib.contextmanager`. It runs today's prelude in today's order (`refuse_vault_with_sink`, `resolve_subset`, `admit_stream_request`), then enters the same `with` block as today (`AdmissionScope`, `use_progress`, `run_scope`, the subset stage scope, `execution/_pipeline.py:314-318`), then `build_run_context`, `with_stream_tables`, `with_post_scan_detectors`, `collect_refusals` and `decide_route` (`:362-367`), then `initial_route_plan`. It yields one frozen `PlannedRun(ctx, decision, plan, refusals, stage, progress)` and keeps every scope open until the caller's `with` body ends. `progress` is the live channel returned by `use_progress`. `refusals` and `stage` are in the value because dispatch and the final `stage.stamp` (`:371`) need them. So the secret scope, the progress run scope and the subset stage (`execution/pipeline/_subset_stage.py:73-78`) stay open through `emit_route` and `execute_route`, exactly as today.

```python
def run_pipeline(...):
    with _plan_run(...) as planned:
        _dispatch.emit_route(planned.progress, planned.decision)
        with run_native_threads(planned.ctx.native_threads):
            result = _dispatch.execute_route(planned.ctx, planned.decision, planned.refusals)
        return planned.stage.stamp(...)   # stamp the completed plan and preserve with_native_notice

def explain_pipeline(...):
    with _plan_run(...) as planned:
        return planned.plan
```

`explain_pipeline` never calls `execute_route` or `emit_route` and writes no output. `decide_route` keeps its one production caller, so the choke-point sentries that name it (`tests/sentry/defects/test_resident_fit_decision_choke_points.py`, `tests/sentry/test_f06_declared_casting.py`) do not change.

The sink in plan-only (B2). Routing reads the sink in three places: the stream admission (`execution/pipeline/_stream.py:160-163`, "no sink" and "not a TransactionalSink"), the multi-table output mode (`execution/pipeline/_stream.py:245`, `decide_output_mode(sink=...)`), and the post-scan resident check (`execution/_pipeline_routing.py:216`, through `post_scan_resident_for` at `execution/_transforms_gate.py:116-123`, which reads `resident_route_reason(config, sink)`). A plan-only call with no sink would plan a different route than the run, and `--chunked --explain-plan` would exit 1. Two buildable fixes:

- Option A, recommended: the caller passes a stand-in sink of the same kind the run would pass. The engine adds nothing. `explain_pipeline` takes `sink` like `run_pipeline` and never calls `write`, `write_batches` or `commit` on it (E3 test). The CLI builds the stand-in (4.5). This keeps one planning signature and one set of routing reads.
- Option B: `_plan_run` takes an explicit `sink_kind` input (`None`, `transactional`, `callable`) and the three routing reads take the kind, not the sink. This changes three routing call sites and the signature test, so it is the fallback if option A fails review.

What plan-only still does: it reads footers and profiles, as the router does today. On a CSV source that includes the row-count parse of G34 until CSV-READ-ONCE lands. A subset job runs its subset stage before planning (Q3), inside the same scope a run uses.

### 4.5 The CLI

- The card `Route` line, `--json` `native_route` and the run-result `route.native` read `route_summary(result.quality_metrics)`: `label`, `native_applicable`, `native_state`, `planned_route`, `transitions`. `_chunked_route_label`, `_chunked_table_blocks` and the label branches of `classify_route` are deleted. `RouteClassification` shrinks to a holder of the engine view or goes. `CLI:src/decoy/api.py:681-689` reads the same view.
- `decoy run --explain-plan` becomes plan-only (EXPLAIN) under Q1 option A. It runs the CLI prepare phase, calls `explain_pipeline` with the arguments the run would pass, prints the plan, writes nothing and exits 0. It opens no run folder, no sink and no library record. The normal run card and `--json` carry the planned route and the transitions (EXPLAIN ANALYZE). Q1 option B is in C2.
- The stand-in sink (B2 option A). New `CLI:src/decoy/cli/run/_plan_only.py` holds `PlanOnlySink`, a `TransactionalSink` with `bounded_write_batches = True`, as on `CLI:src/decoy/cli/io/delivery/_engine_sink.py:41`. Generation reads the marker at `generation/_streamed.py:120`. Its `write`, `write_batches` and `commit` raise and `abort` does nothing. The plan-only branch calls `sink_unused_reason(ctx)` (`CLI:src/decoy/cli/run/_sink_policy.py:43`), the same predicate `open_target_sink` uses at `:94`. When it returns `None` the run would pass a `TargetSink`, so plan-only passes `PlanOnlySink()`. Otherwise both pass no sink. `sink_unused_reason` reads only the config, the sources and flags, not the layout, so no folder is opened.
- Flags under plan-only (V2-2):
  - `--out-dir`: not opened, created or checked. The plan-only branch returns before `open_out_dir` (`CLI:src/decoy/cli/run/_flow.py:257`). The sink choice above does not need it.
  - `--sample`: a usage refusal with `--explain-plan` in V1, because `prepare_sample` (`CLI:src/decoy/cli/run/_flow.py:253`) builds a sample folder. Planning on the sampled input is a Later item.
  - `--all`: already forwards `--explain-plan` to each child (`FORWARD_SWITCHES`, `CLI:src/decoy/cli/run/_flow.py:77-87`). Each child plans its own pipeline and prints one plan JSON object. No child writes output. The parent's `_note_leftover_scratch` stays, since it only reports.

### 4.6 Design notes

- Principles: one place per fact (the plan value is built once; label and native view are derived once in the engine); readers do not decide (end-state R2 and R4); single-purpose functions (`initial_route_plan`, `completed_route_plan`, `route_label`). No flag arguments: plan-only is a separate function, not `run_pipeline(plan_only=True)`.
- Pattern followed: the plan and actuals split of `EXPLAIN` and `EXPLAIN ANALYZE`, and the initial plan plus final plan of Spark AQE (section 1).
- Where each new fact lives: the planned route in `RoutePlan` (engine); transitions in `RoutePlan.transitions`; the label vocabulary in `route_label` and `docs/execution-backends.md`; the native view in `RouteSummary`. The CLI holds none of them.

### 4.7 Choke points

| Rule | Enforced at | Guard test | Mutation that must turn it red |
|---|---|---|---|
| Only the plan value writes `execution_plan` and `route_plan` into metrics | `execution/pipeline/_route_plan.py` | new `tests/sentry/defects/routing/test_route_plan_choke_point.py` (AST: no other module assigns those keys) | put the sequential stamp back in `_pipeline_route_exec.py` |
| One lane rule from the whole decision | `planned_lane` and `final_lane` in `_route_plan.py` | the same sentry: no other module reads `route_chunked`, `decision.stream` or `decision.split` to name a lane, and no other module reads `auto_chunk["lane"]` for a label | read only `route_chunked` in `emit_route` |
| One route-name map for the label and the run-result | `run_result/_route_names.py` | `tests/unit/run_result/test_route_names.py` and the sentry: no dict literal mapping `auto_chunk` outside that module | restore `_ROUTE_MODE` in `_build.py` |
| Explain and run use one planning path | `_plan_run` in `execution/_pipeline.py` | `tests/unit/execution/pipeline/test_explain_pipeline.py` (executors patched to raise; same initial fields from both calls) | call `execute_route` inside `explain_pipeline` |
| The CLI holds no route or backend vocabulary | engine `route_summary` | new `CLI:tests/sentry/run/test_no_route_literals.py` | compute the label from `quality_metrics["execution"]` in the CLI |

### 4.8 Placement

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `_route_plan.py` | `src/decoy_engine/execution/pipeline/` | "Pipeline spine and routes": new route clusters in `src/decoy_engine/execution/pipeline/` | `_route_summary.py`, `_route_decision.py` |
| `_plan_run.py` (if needed in E3) | `src/decoy_engine/execution/pipeline/` | Engine CODEMAP line 293 | `_lifecycle.py` |
| `test_route_plan.py`, `test_route_plan_transitions.py`, `test_explain_pipeline.py` | `tests/unit/execution/pipeline/` | Engine CODEMAP line 293 | `test_route_summary_backend_mix.py` |
| `test_route_label.py` | `tests/unit/execution/pipeline/` | same | `test_route_summary_backend_mix.py` |
| `_route_names.py` | `src/decoy_engine/run_result/` | run-result model and builder | `_build.py`, `_model.py` |
| `test_route_names.py` | `tests/unit/run_result/` | run-result tests | `test_build.py` |
| CLI `_plan_only.py` | `CLI:src/decoy/cli/run/` | the `run` command modules | `_sink_policy.py`, `_execute.py` |
| `test_route_plan_choke_point.py` | `tests/sentry/defects/routing/` | Engine CODEMAP line 293, route guard | `test_fpe_checksum_one_rule.py` |
| CLI `test_label_equals_engine.py`, `test_explain_plan_no_run.py` | `CLI:tests/e2e/route_output_agree/` (new folder) | CLI e2e tests, one folder per row | `CLI:tests/e2e/chunked_route/` |
| CLI `test_no_route_literals.py` | `CLI:tests/sentry/run/` | CLI CODEMAP line 75 | `test_one_result_builder.py` |

`execution/_pipeline.py` is 371 lines today and its docstrings mention a LOC cap. If the `_plan_run` split takes it past the cap, `_plan_run` moves to `execution/pipeline/_plan_run.py` beside `_route_plan.py`. The E3 PR states which.

## 5. Slices

Order: E1, then E2 and E3 in either order. Under Q2 A land REL with C1. Under Q2 B land REL before C1. Land C1 before the C2 tests-only record change. The budgets compare successive records.

### E1. Engine: one route plan value, one lane rule and one explain stamp (G10)

Goal: the explain block and the route progress event come from one value built before dispatch. The lane comes from the whole decision. The chunk class is a field, never the route.

Files:
- new `execution/pipeline/_route_plan.py` (`RoutePlan`, `RouteTransition`, `planned_lane`, `final_lane`, `initial_route_plan`, `stamp_route_plan`)
- new `run_result/_route_names.py` (`ROUTE_NAMES`, `route_name`); `run_result/_build.py:47` (`_ROUTE_MODE` deleted) and `:94` (reads `route_name`)
- `execution/_pipeline.py` (build after `decide_route`, stamp after `execute_route`)
- remove the five stamps: `execution/_unified_slice.py:397-402`, `execution/_pipeline_full_frame.py:226-232`, `execution/_pipeline_route_exec.py:175-180` and `:444-449`, `execution/_pipeline_mixed_route.py:300-305`
- `execution/_pipeline_route_dispatch.py:284` (`emit_route` lane from `planned_lane`)
- `declared_casting/_refusals.py:78-81`: `stamp` keeps writing `execution["declared_route_refusals"]` and drops its copy into `execution_plan` (`:79-81`). It runs inside `execute_route` (`execution/_pipeline_route_dispatch.py:171`), before the new post-dispatch stamp. The route-plan stamp copies `execution["declared_route_refusals"]` into `execution_plan` when present, so there is one writer of the block and the list still lands in it. Plan-only shows no declared route refusals: they are noted while columns run, and `RoutePlan` has no refusal field. The C2 help text says refusals show after a run.

Shape changes (pre-release breaking):
- B1. `quality_metrics["execution_plan"]`: keys `mode` and `reason` removed; keys `route`, `route_reason`, `lane`, `chunk_class`, `chunk_class_reason` added; `rejections` kept. The mixed route no longer writes a fixed `mode: "chunked"` with free text.
- B2. New `quality_metrics["route_plan"]` on every run (unstable, value-free).
- B3. Progress `route` event: `lane` is `"chunked"` or `None`. It is `"chunked"` for the split and the stream too. It never carries `pandas_fallback`, `sequential_relationship` or `out_of_core_relationship`. The event's key set does not change (`tests/unit/progress/test_versioned_contract.py:61`).

Tests (red on main first, then green):
- new `tests/unit/execution/pipeline/test_route_plan.py`: for a sequential FK job, an out-of-core job, a single-table chunked job, a multi-table full-frame job and a generate-and-mask job, `execution_plan["route"]` equals `quality_metrics["execution"]["execution_mode"]`, `chunk_class` holds the planner mode, and `mode` is absent. One case per forced `execution_mode` value. An admitted stream lane (`execution_mode="stream"`) reports `lane == "chunked"`.
- same file, the lane cases (B1 of Dennis R1): a 3-table job with `execution_mode="stream"` and an auto split job (three tables over `auto_chunk_threshold_rows`, `route_chunked` False, `split.dispatched` not empty). For each: `route_plan.lane == "chunked"`, the progress `lane == "chunked"`, and `route_name(plan.route, plan.lane) == build_run_result(...).route.execution_mode == "chunked"`.
- new `tests/unit/run_result/test_route_names.py`: one row per `ROUTE_NAMES` entry. `route_name` gives the run-result `execution_mode` for every name in the frozen enum, and `mixed` gives `other` in the run-result only.
- same file `test_route_plan.py`: the route progress event of a sequential job has `lane is None` (today `pandas_fallback`), and `route_plan` is present on a run with `explain_plan=False`.
- new `tests/sentry/defects/routing/test_route_plan_choke_point.py` (4.7).
- readers of the old key, each changed by rename only. The builder lists every test that read `["mode"]` of the block and shows each change is a rename, not a weaker check:
  - `tests/unit/execution/test_auto_chunk_routing.py:639`
  - `tests/unit/execution/test_auto_chunk_dispatcher.py:87` (on and off compare the whole block, which still holds) and `:960` (`rejections`, unchanged)
  - `tests/unit/execution/_r3_project.py:133` (scrubs the block into the R3 baseline)
  - `tests/unit/execution/test_r3_hypothesis_parity.py:430` and `tests/unit/execution/test_r3_within_route_baseline.py:88` (name the block)
  - the stamp assertions in `tests/unit/execution/test_execution_planner.py` (the planner's own `ExecutionPlan.mode` tests stay)
  - the `execution_plan` assertions in `tests/acceptance/test_f06_fallback_reasons.py`, `tests/unit/execution/test_engine_transforms_routes.py`, `tests/unit/execution/test_post_validation_wiring.py`, `tests/unit/execution/test_multi_table_when.py`, `tests/unit/execution/test_r3_route_executors.py` and `tests/unit/execution/_r3_scenarios.py`
- E1 key-set edits add only `route_plan`. Keep the exact sets in `tests/parity/test_phase_d_d2c_ii_cat_seq.py:415`, `tests/parity/test_phase_d_d2c_iii_bucket_seq.py:658`, `tests/parity/test_phase_d_d2c_iv_date_shift_seq.py:602` and `tests/unit/execution/test_auto_chunk_routing.py:625`. In `tests/unit/execution/derived_visibility/test_duplicate_field_names_matrix.py:338`, add the presence check and keep the conditional `out_of_core_hash` assertion.
- Update every R3 baseline entry as specified in section 8 item 4. Check the file-access golden under 4b.

Acceptance:
- On a sequential FK job with `explain_plan=True` the block says `route: sequential` and `chunk_class: pandas_fallback`. On main it says `mode: pandas_fallback`.
- Mutation: copy `ExecutionPlan.mode` into `route` in `initial_route_plan`. The sequential case goes red.
- Mutation: read only `decision.route_chunked` in `planned_lane`. The 3-table and auto split cases go red.
- Mutation: put a stamp back in `_pipeline_route_exec.py`. The sentry goes red.
- Mutation: send `plan_decision.mode` as the lane in `emit_route`. The progress test goes red.
- Mutation: restore a local `_ROUTE_MODE` in `run_result/_build.py` that maps `auto_chunk` to `full_frame`. The route-names table goes red.
- No output table, warning or exception changes.

Risk: R2. Size: about 170 source lines, mostly deletions and two new modules. Public names added: none.

### E2. Engine: transitions, executed backends and one label (G9, engine half)

Goal: after the run, the plan carries its transitions. Every route that masks a column records the backend that ran. `route_summary` gives the label and the native view, so no caller builds them.

Files:
- `execution/pipeline/_route_plan.py` (`completed_route_plan`, `route_label`, `native_state`). `_route_summary.py` imports `route_label` and `native_state` from it, so `_route_plan.py` imports `RouteDecision` and `PipelineRunContext` only under `TYPE_CHECKING`, which keeps the two modules free of an import cycle. Both are in `execution`, so this is not an outward import.
- `execution/_pipeline.py` (complete the plan before the stamp)
- `execution/pipeline/_route_summary.py` (additive fields: `planned_route`, `planned_reason_code`, `lane`, `transitions`, `label`, `native_applicable`, `native_state`; `_executed_backends` at `:286` also reads `full_frame_backends`)
- `execution/_pipeline_full_frame.py` (the H2 evidence block, 4.3; the legacy evidence writer)
- `run_result/_model.py:176` (`NativeState`: Q2 option A gives `native | arrow | python | mixed`; option B leaves it)
- `docs/compatibility-contract.md` (a "Pre-GA additive fields" paragraph, as for 1b-ii-b and E-EV)
- `docs/execution-backends.md` (the label vocabulary and the native state table, one short section)

Shape changes:
- B4. `RouteSummary` gains seven fields with defaults. An existing `RouteSummary(...)` call keeps working.
- B5. `route_plan.transitions` is filled on a mixed fallback and on a lane planned and not taken.
- B6a. New `quality_metrics["full_frame_backends"]` block on a legacy full-frame run (unstable, value-free: table and column config names and backend codes).
- B9 (engine part). Q2 option A: the run-result writer uses the new vocabulary. Verify that the derived v1 reader still reads stored `pandas` and `unified_slice` documents. The writer's `NativeState` becomes `native | arrow | python | mixed`. Option B: no schema change.

Tests:
- new `tests/unit/execution/pipeline/test_route_plan_transitions.py`: a generate-and-mask job that declines after generation (reuse the trigger of `tests/parity/test_phase_f_fr0_mixed_stitch.py`, or the generated-null case of G23) has `planned_route == "mixed"`, final route `full_frame` and exactly one transition with code `mixed_runtime_declined`. A job with no late change has no transition. Each lane-not-taken case E2 finds on main has one case.
- new `tests/unit/execution/pipeline/test_route_label.py`: the route x backend table below, one parametrized row per cell, plus one transition row. Build the mixed-backend rows with explicit compiled evidence if their option B state is native. Each row asserts `label`, `native_applicable` and `native_state` under the chosen Q2 option. The other option's column stays in the file as data, so switching options changes one constant.

  | Route (how the case is built) | `backend_mix` | Label | State, Q2 option A | State, Q2 option B |
  |---|---|---|---|---|
  | `full_frame`, unified slice ran | `compiled` | `full_frame (native)` | `native` | `native` |
  | `full_frame`, unified slice ran | `arrow` | `full_frame (arrow)` | `arrow` | `unified_slice` |
  | `full_frame`, legacy adapter (H2) | `python` | `full_frame (python)` | `python` | `pandas` |
  | `chunked`, one route-chunked table with compiled column evidence only | `compiled` | `chunked (native)` | `native` | `native` |
  | `chunked`, 3 tables `--chunked` | `arrow` | `chunked (arrow)` | `arrow` | `pandas` |
  | `chunked`, auto split | `mixed` | `chunked (mixed)` | `mixed` | `native` |
  | `sequential` | `compiled` | `sequential (native)` | `native` | `native` |
  | `sequential` | `arrow` | `sequential (arrow)` | `arrow` | `pandas` |
  | `out_of_core` | `python` | `out_of_core (python)` | `python` | `pandas` |
  | `mixed` | `mixed` | `mixed (mixed)` | `mixed` | `native` |
  | any route, no column masked | `None` | route only | `None` | `None` |

- `tests/unit/execution/pipeline/test_route_summary_backend_mix.py`: the legacy full-frame run now reports `backend_mix == "python"`. The existing rows keep their values. With native support present, assert compiled evidence on the single-table lane and the absence of `full_frame_backends`. Repeat the exclusion check for stream, dispatched split tables and the unified slice.
- E2 key-set edits add only `full_frame_backends` where the adapter ran. For `tests/unit/execution/test_auto_chunk_routing.py:625`, expect it on the legacy branch only. In `tests/unit/execution/derived_visibility/test_duplicate_field_names_matrix.py:338`, check the applicable legacy controls and keep the existing route assertions. The three sequential parity sets in E1 retain their exact E1 keys. Update the legacy R3 entries in section 8 item 4.
- `tests/unit/run_result/test_build.py`: unchanged result for a `RouteSummary` built the old way.
- `tests/snapshots/test_frozen_schemas.py`: regenerated `run-result.schema.json` under Q2 option A only.

Acceptance:
- Mutation: build the label from `execution.execution_mode` alone (drop the lane). The chunked rows go red.
- Mutation: map `arrow` to `unified_slice` with no `unified_slice_activation` check (today's bug, option B). The chunked and sequential `arrow` rows go red.
- Mutation: drop the `full_frame_backends` read from `_executed_backends`. The legacy row goes red.
- Mutation: rewrite `route` in place on a transition. A test that the initial `route` stays `mixed` goes red.
- Mutation: derive `native_applicable` from the unified-slice block only. A sequential run with kernel dispositions goes red.
- Mutation: put the raw `route_reason` with its `:` suffix into a transition code. A registry check on transition codes goes red.

Risk: R2. Size: about 150 source lines. Public names added: none (fields only).

### E3. Engine: the plan-only entry point (R5)

Goal: a caller gets the initial plan without starting an executor, through the same planning code and the same open scopes a run uses.

Files:
- `execution/_pipeline.py` (extract the `_plan_run` context manager and `PlannedRun`; add `explain_pipeline`), or `execution/pipeline/_plan_run.py` per 4.8
- `execution/__init__.py`, `decoy_engine/__init__.py` (`explain_pipeline` export, experimental tier)
- `docs/compatibility-contract.md` (new export, its tier, its parameters, and the sink rule of 4.4)

Shape changes:
- B6. New public function `explain_pipeline`. Experimental tier until ROUTE-RECORD R2 fixes the record shape.

Tests:
- new `tests/unit/execution/pipeline/test_explain_pipeline.py`: with `execute_route` and every route executor (`run_sequential_route`, `run_out_of_core_route`, `run_mixed_route`, `run_full_frame_route`, `maybe_run_unified_slice`) patched to raise, `explain_pipeline` returns the expected `route`, `route_reason` and `lane` for the five shapes of E1 and the two lane cases of E1. Remove the executor patches before the control run. The same inputs through `run_pipeline` give `route_plan` with the same initial fields. This is the end-state section 9 row "With executor entry points set to fail on any call".
- same file, the sink (B2): `explain_pipeline(sink=stand_in)` where `stand_in` is a test `TransactionalSink` whose `write`, `write_batches` and `commit` raise. It plans the same route as `run_pipeline(sink=real_sink)` for a sink-using single-table run, a multi-table `execution_mode="stream"` run and a stream run, and it never calls `write`, `write_batches` or `commit`.
- same file, the scopes (H1): a subset job through `run_pipeline` after the split gives byte-identical output tables and the same `quality_metrics["subset"]` as on main (fixture compared against a stored main output). A second case asserts the `AdmissionScope` and the subset stage scope are still open when `execute_route` is called (patched to record `scope.closed` flags) and closed after `run_pipeline` returns.
- same file: on a generate-and-mask job that declines after generation, `explain_pipeline` says `mixed`, and the run's `route_plan` says `mixed` with one transition (R5 with a late transition).
- same file: `inspect.signature(explain_pipeline).parameters == inspect.signature(run_pipeline).parameters`.
- `tests/unit/execution/test_r3_public_signature_freeze.py`: unchanged (`run_pipeline` keeps its signature).
- `tests/sentry/release/test_public_census.py`, `tests/sentry/release/test_public_signatures.py`, `tests/sentry/release/test_root_surface.py`: one new name (section 8).

B2 option B delta, if chosen at review: `_plan_run` gains `sink_kind`, the three routing reads of 4.4 take the kind, and the sink test above passes `sink_kind` instead of a stand-in. The signature test then compares all parameters except `sink_kind`.

Acceptance:
- Mutation: call `execute_route` inside `explain_pipeline`. The patched executor raises and the test goes red.
- Mutation: call `stand_in.write` from the stream admission. The sink test goes red.
- Mutation: make `_plan_run` a plain function that returns after the `with` block. The scope-open case goes red, and the subset output test goes red if the stage is closed before dispatch.
- Mutation: give `explain_pipeline` its own prelude that skips `admit_stream_request`. A stream case diverges and goes red.
- Mutation: move `admit_stream_request` after `build_run_context` in `_plan_run`. An existing stream refusal test goes red (refactor drift, class 9).

Risk: R2. Size: about 100 source lines. Public names added: `explain_pipeline`.

### REL. Engine release and CLI repin

Goal: the CLI can import E1 to E3, and the CLI still reads the explain block.

Files:
- engine version and CHANGELOG (B1 to B6a as pre-release changes)
- CLI `pyproject.toml` pin and `uv.lock`, plus the repin checklist items (compat, fences, FROZEN, doc, `PIN_PREFIX`, Dockerfile ARG, catalog)
- `CLI:src/decoy/ui/summary.py:275` (`render_execution_route`): print `Route` from `route`, `Reason` from `route_reason` at `:294`, `Lane` from `lane` (only when set), and `Chunk class` from `chunk_class`. E1 removes `mode`, so a bare repin would print `Mode: ?`.
- `CLI:tests/e2e/test_run_flags.py:157-180`: the human test at `:143` asserts `Route:` and the actual reason instead of `Mode:`. The two JSON tests read `plan["mode"]` and `plan["reason"]`. They are renamed to `plan["route"]` and `plan["route_reason"]`, and the first also asserts `"chunk_class" in plan`. No assertion is dropped.
- `CLI:tests/e2e/run_boundary/budgets.toml`: a `REL-ROA` table, added in a tests-only change per that file's rule:

  ```toml
  ["REL-ROA"]
  must_differ = [
    "chunked_explain_plan:stdout_text",
    "route_decline_shown:json/report/execution_plan",
    "route_decline_shown:stdout_text",
  ]
  ```

Q2 A release order: the old CLI passes `pandas` to `NativeRoute` at `_result.py:219-226`. The new writer refuses it. Land the CLI repin and C1 consumer together under A. In the preceding tests-only change generate the train budget from the union of REL-ROA and the selected C1-ROA paths, deduplicated. Check it against the pre-repin records. Under B, REL and C1 can land separately.

Tests: CLI T1, plus a full suite (version pin and dependency lock are triggers).

Risk: R1 (release mechanics). The renderer edit is reviewed with it.

### C1. CLI: one route view on the card, in `--json` and in the run-result (G9)

Goal: every CLI route output reads the engine view. The CLI copy is gone.

Files:
- `CLI:src/decoy/_native_gate.py` (delete `_chunked_table_blocks`, `_chunked_route_label` and the label branches of `classify_route`; `post_run_verify` reads `compiled_kernel_ran`)
- `CLI:src/decoy/cli/run/_execute.py:414-422`, `CLI:src/decoy/api.py:681-689` (read `route_summary`)
- `CLI:src/decoy/cli/run/_render.py:190-195`, `:237-238` (card and `--json`)
- `CLI:src/decoy/cli/run/_result.py:219-226` (forward the engine native view without the old state filter). At `:294` stop passing the requested flag as execution evidence. Let the run-result builder read the route view. Without a completed execution, leave the mode absent and the chunked indicator false. Keep the public builder hint for callers that supply an observed lane. A completed strict stream request can take the out-of-core FK route (`execution/pipeline/_stream.py`). Test that its run-result and card both say `out_of_core`.
- `CLI:docs/cli-reference.md` and any guide text that quotes `chunked stream (...)`

Shape changes:
- B7. Card `Route` line vocabulary (4.3).
- B8. `--json` `native_route`: `label` uses the new vocabulary; `applicable` and `state` follow 4.3; added keys `planned_route` and `transitions`. `/native_route` is an optional key outside `json-shapes.json`, so the snapshot does not change.
- B9 (CLI part). Run-result `route.native.applicable` changes meaning. `state` follows the Q2 option.

Tests:
- `CLI:tests/unit/test_native_gate.py` (`classify_route` cases at `:126-290` become label-read cases or go with the code they test; the builder says which, case by case)
- `CLI:tests/unit/run_stream/test_lane_native_evidence.py` (`post_run_verify` from `compiled_kernel_ran`)
- `CLI:tests/e2e/chunked_route/test_chunked_route_labels.py` (new vocabulary)
- `CLI:tests/e2e/run_stream/test_sink_surface.py:358` (patch target moves)
- `CLI:tests/e2e/test_mask_api_native.py` (`--native` still passes when a kernel ran beside Python)
- new `CLI:tests/e2e/route_output_agree/test_label_equals_engine.py`: for a single-table chunked job, a 3-table `--chunked` job, an auto split job and a generate-and-mask job, the route part of the card label equals the run-result `route.execution_mode` (with `mixed` against `other`), and `--json` `native_route.label` equals the card. The single-table case uses compiled-only evidence and asserts the whole label `chunked (native)` on both surfaces. It fails if a legacy Python stamp changes the mix. A sequential FK job shows a backend part when kernels ran. A plain one-table job shows `full_frame (python)`.
- new `CLI:tests/sentry/run/test_no_route_literals.py` (4.7). No route or backend name literal used to construct a route label or native state (`full_frame`, `sequential`, `out_of_core`, `chunked`, `compiled`, `pandas`, `unified_slice`) in `CLI:src/decoy/_native_gate.py` or `CLI:src/decoy/cli/run/` outside a renderer allowlist (end-state R4, CLI side).
- run boundary: a `C1-ROA` table in `CLI:tests/e2e/run_boundary/budgets.toml`. Each entry names a path the record has (a record without `stdout_text` gets no `stdout_text` entry). Nothing else may differ.

  ```toml
  ["C1-ROA"]
  must_differ = [
    "chunked_explain_plan:stdout_text",
    "chunked_fk_parent_child:json/native_route",
    "chunked_fk_parent_child:json/result/route/native",
    "chunked_one_table_fails:json/result/route/chunked",
    "chunked_one_table_fails:json/result/route/execution_mode",
    "chunked_progress_events:json/native_route",
    "chunked_progress_events:json/result/route/native",
    "chunked_three_tables:json/native_route",
    "chunked_three_tables:json/result/route/native",
    "evidence_decoy:json/native_route",
    "evidence_yaml:json/native_route",
    "fixed_out_dir:json/native_route",
    "plain_one_table:json/native_route",
    "plain_three_tables:json/native_route",
    "route_decline_shown:json/native_route",
    "route_decline_shown:stdout_text",
  ]
  may_differ = [
    "evidence_decoy:json/result/route/native",
    "evidence_yaml:json/result/route/native",
    "fixed_out_dir:json/result/route/native",
    "plain_one_table:json/result/route/native",
    "plain_three_tables:json/result/route/native",
    "route_decline_shown:json/result/route/native",
  ]
  ```

  The failed chunked record has no completed execution. Its flag-only `true` and `"chunked"` become `false` and null. Update the success witnesses `_plain` and `_chunked` in `_scenarios.py:63-76` to assert the new route vocabulary. Keep their delivery, FK and progress checks. The three successful chunked JSON records change applicability from false to true. All six legacy records already have `applicable: true`. Their result state changes from `pandas` to `python` under Q2 A and stays `pandas` under B. With Q2 A fixed, move all six optional paths into `must_differ`. With B fixed, omit those paths.

Acceptance:
- The end-state section 9 row "The run card label equals the engine route for a chunked job and a generate-and-mask job" passes.
- Mutation: compute the label from `quality_metrics["execution"]` in the CLI. The sentry goes red.
- Mutation: make `post_run_verify` read `state == "native"` again. A mixed run under `--native` goes red.

Risk: R2. Size: about 150 lines removed, 50 added. Public names added: none.

### C2. CLI: `--explain-plan` is plan-only (G10, CLI half; R5)

Goal: `decoy run --explain-plan` prints the initial plan without starting an executor, and plans the same route the run would. A normal run shows what was planned and what ran.

This is Q1 option A (recommended). Option B is the delta at the end of this slice.

Files:
- `CLI:src/decoy/cli/run/_flow.py:190-266` (`_phases`: a plan-only branch after `_bind_pipeline` and the B11 refusals, before `prepare_sample` at `:253` and `open_out_dir` at `:257`; it calls `_prepare.prepare` and then the plan-only helper. Return before the delivery tail. Keep the exit stack and DuckDB scratch cleanup active on success, refusal and interruption. Mark successful planning complete before returning so tracing records success)
- `CLI:src/decoy/cli/run/_result.py` owns emission of the plan-only JSON object. Reuse its output boundary without building, storing or writing a run document. Keep the existing 600-line CLI run-module cap. Move plan formatting into the proposed plan helper and keep emission in the result owner. Use the existing typed error and exit-code paths for planning refusals. Verify that refused plans also leave the library and output tree untouched.
- new `CLI:src/decoy/cli/run/_plan_only.py` (`PlanOnlySink`; `explain(ctx)` chooses the sink by `sink_unused_reason`, calls `explain_pipeline`, renders)
- `CLI:src/decoy/cli/run/_execute.py` (one helper returns the shared planning arguments. Supply progress, sink and the reserved quarantine output path at the call site. Only a run calls `sink.place_quarantine`. The plan call leaves that output path unset)
- `CLI:src/decoy/ui/summary.py:275` (reuse the REL renderer, including `Reason` and the existing rejections table)
- `CLI:src/decoy/cli/run/__init__.py:101` and `:350` (help text), `CLI:src/decoy/cli/run/_render.py:198`, `:273-274`
- `CLI:docs/cli-reference.md:128`, `CLI:src/decoy/cli/explain.py:325`, CHANGELOG

Shape changes:
- B10. `decoy run --explain-plan` no longer runs the job or writes output. It exits 0 after the plan, or with the usual code on a refusal raised while planning.
- B11. `--explain-plan` with `--fidelity`, `--check-output`, `--check-output-enforce`, `--evidence-out`, `--integrity-out`, `--notify`, `--vault`, `--result` or `--sample` is a usage refusal, since those need a run or a sample folder. Add the missing pairs to the existing `CLI:src/decoy/cli/usage/_flag_rules.py` registry. It already covers `--rows`. Refuse `--result PATH` at argument parsing, before a refusal envelope can write PATH. Test exit 2 and an absent file. `--out-dir` is accepted and not opened. `--all` forwards the flag to each child (4.5).
- B12. `--explain-plan --json` prints one object, `{"execution_plan": {...}}`, with the keys of B1. This is a new `run` JSON shape, so `CLI:tests/fixtures/release_freeze/json-shapes.json` gains one scenario (section 8). `report.execution_plan` leaves the run JSON.

Tests:
- new `CLI:tests/e2e/route_output_agree/test_explain_plan_no_run.py`: with the engine's `execute_route` and route executors patched to raise, `decoy run --explain-plan` prints the expected route and reason, exits 0, and leaves no run folder, no `out/` entry and no library record. After removing the patches, the same config without the flag runs, and its card shows the same planned route. One parametrized case per shape:
  - a sequential FK job
  - a sink-using plain one-table run (the run passes a `TargetSink`)
  - a multi-table `--chunked` run (the case that exits 1 without the stand-in)
  - an auto split run
- same file: `PlanOnlySink` and the run's `TargetSink` both satisfy `isinstance(x, TransactionalSink)` and expose `bounded_write_batches is True`, and `sink_unused_reason` picks the stand-in exactly when the run opens a `TargetSink` (one row per reason code in `CLI:src/decoy/cli/run/_sink_policy.py`).
- same file: a generate-and-mask job that declines after generation. Explain shows `mixed`. The run card shows `full_frame (...)`, planned `mixed`, with the transition code.
- same file: `--out-dir <new path> --explain-plan` creates nothing at that path. `--all --explain-plan` on a two-pipeline project shows both child plans and writes nothing. The JSON parent keeps the `pipelines` array. In human mode `CLI:src/decoy/cli/project/_run_all.py` must render each returned plan with the existing plan renderer. The current parent prints only a run-folder table.
- same file: each refused flag pair of B11 exits with the usage code (one parametrized test).
- `CLI:tests/e2e/release_freeze/test_json_shapes.py` (new scenario)
- `CLI:tests/e2e/test_run_flags.py:157-180`: the two tests read `payload["execution_plan"]` instead of `payload["report"]["execution_plan"]`.
- After C1, re-record `route_decline_shown` in a tests-only change. Use `args=("--json",)` and `card_args=()`. In `_scenarios.py:138-141`, check the ordinary card line starting with `Route ` instead of the explain heading. Keep the successful run, `json.native_route` and registered decline checks. Budget this fixture change against the post-C1 base with `route_decline_shown:json/report` and `route_decline_shown:stdout_text`. The new scenario and its record can land together because the change touches no source. The C2 source budget gives this record no allowance.
- In that tests-only change under Q1 A, add `shuffle_explain_plan` on the same shuffle shape with `args=("--explain-plan",)`, `fields=frozenset({"stdout_text"})` and `card_args=None`. Seed it with the real pre-C2 record and the existing explain-heading witness. In C2 strengthen its witness and `chunked_explain_plan` to check the initial route and reason, an empty tree and `latest == "absent"`. The fixtures start without a prior run. The tests-only change lands before the C2 source change.

  ```toml
  ["C2-ROA"]
  must_differ = [
    "chunked_explain_plan:latest",
    "chunked_explain_plan:stdout_text",
    "chunked_explain_plan:tree",
    "shuffle_explain_plan:latest",
    "shuffle_explain_plan:stdout_text",
    "shuffle_explain_plan:tree",
  ]
  ```

Acceptance:
- The end-state section 9 row "With executor entry points set to fail on any call, `--explain-plan` prints the expected initial route and reason ... a real run starts from that decision. Its card reflects a late transition and the backend that ran" passes, with C1.
- Mutation: call `run_pipeline` in the plan-only branch. The patched executor raises and the test goes red.
- Mutation: pass `sink=None` in plan-only. The multi-table `--chunked` case exits 1 and goes red.
- Mutation: build the explain kwargs apart from the run kwargs and drop `execution_mode`. The `--chunked --explain-plan` case goes red.

Q1 option B delta (run-and-show), if the owner picks it: no plan-only branch and no B10, B11 or B12. The flag keeps running the job. Under B keep the existing `payload["report"]["execution_plan"]` tests, run-only flags and JSON shape. The CLI calls `explain_pipeline` with the stand-in and no progress sink. Keep this call outside any binding to the CLI fan-out. `_result.py:106-111` attaches `RunResultCollector` to that fan-out. Sharing the sink would add an explain resolve phase and terminal event to the real run stream. Only the real run gets `ctx.progress`. Human output shows the initial block and then the completed route. JSON stays one run document. Test the same job with and without the flag under a deterministic clock. Assert equal run-result phases, including mask, and exactly one terminal event at the collector. The no-executor guarantee lives in the engine call and its E3 test. The C2 tests keep the sink, the lane and the transition cases, drop the "writes nothing" cases, and `C2-ROA` names `chunked_explain_plan:stdout_text` only. Keep the decline scenario as an ordinary run. Under B the separate plan-only witness calls the public engine API in E3. There is no plan-only CLI scenario or frozen JSON shape to add.

Risk: R2. Size: about 150 lines. Public names added: none.

## 6. Hostile corpus and acceptance tests, red first

From the end-state doc section 9: a job on each side of the auto-chunk threshold (lane chosen or not); a forced mode with each failing condition (explain must raise the same typed error the run raises, before any executor); a column that declines at run time after its table started (the plan keeps its initial route; the backends show what ran).

## 7. Test depth and selection

Per `/home/cam/dev-rules/testing.md`, section Test depth, and the test runbook.

| Slice | T0 | T1 selection | Full suite (T3) trigger |
|---|---|---|---|
| E1 | the named test files by path | `scripts/dev/impact_select` over the diff: every test that imports `_pipeline`, `_pipeline_route_dispatch`, `_pipeline_route_exec`, `_pipeline_full_frame`, `_unified_slice`, `_pipeline_mixed_route`, `declared_casting/_refusals`, `run_result/_build`; plus `tests/sentry/`, `tests/unit/progress/`, `tests/unit/run_result/` and `tests/fileaccess/` | Yes: a frozen contract surface changes (B1 is read by the CLI; B3 is a progress event value). Train it with E2. |
| E2 | named files | impact selection for `_route_summary`, `_route_plan`, `_pipeline_full_frame`, `run_result`; plus `tests/sentry/release/`, `tests/snapshots/` and `tests/fileaccess/` | Yes: serialization of a frozen surface (`RouteSummary`, and the run-result schema under Q2 option A). Train with E1 or E3. |
| E3 | named files | impact selection for `_pipeline`, `execution/__init__`, the root `__init__`; plus `tests/sentry/release/` and `tests/unit/execution/test_r3_public_signature_freeze.py` | Yes: public API surface (census, signatures). |
| REL | none | CLI T1 | Yes: version pin and dependency lock (CLI). Diff against the stored CLI main baseline. |
| C1 | named files | impact selection for `_native_gate`, `cli/run/_execute`, `_render`, `_result`, `api`; plus `CLI:tests/sentry/` and `CLI:tests/e2e/run_boundary/` | No trigger: `/native_route` is outside the JSON snapshot, and the run-result schema change (Q2 option A) lands in E2 and REL. Merges on T1 and the gate set. |
| C2 | named files | impact selection for `cli/run/_flow`, `_plan_only`, `_execute`, `_prepare`, `_sink_policy`, `ui/summary`; plus `CLI:tests/e2e/release_freeze/`, `CLI:tests/e2e/run_boundary/`, `CLI:tests/e2e/test_run_flags.py` and `CLI:tests/e2e/project_layout/test_run_all.py` | Yes: a frozen contract surface (`json-shapes.json`) changes. |

Builders run only their T0 tests by path, in the foreground, and report "t1 not run". The orchestrator runs t1 on the exact head. No tests run on the planning host.

The boundary corpus (engine PR #1042): if it merges before E1, each engine slice adds its budget entry, and the R5 scenario "explain needs no executor" moves into the corpus in a tests-only follow-up. If it has not merged, the targeted tests above are the proof, and end-state step 3 repeats the gate on the full record later.

## 8. Growth that needs owner sign-off

Each item grows a baseline, ratchet, allowlist or frozen snapshot. None may land on a builder's word alone.

1. Engine public census and signatures: `explain_pipeline` adds one name (`tests/sentry/release/test_public_census.py`, floor `MIN_NAMES = 1186`, and the signature snapshot). E3.
2. Engine `RouteSummary` surface: seven additive fields, in the frozen surface map entry `route-summary` (`tests/sentry/release/_surface_scan.py:50`). E2.
3. Engine frozen schema `tests/snapshots/frozen_schemas/run-result.schema.json`: under Q2 option A only (`NativeState` becomes `native | arrow | python | mixed`). E2.
4. Engine R3 baseline `tests/unit/execution/r3_within_route_baseline.json`: E1 adds `quality_metrics.route_plan` to every entry. `_r3_project.py:133-134` projects the explain block and the full metrics map. Update all eight non-null `execution_plan` blocks at lines 186, 259, 438, 456, 4527, 4545, 6757 and 6775. Preserve null explain projections. E2 adds `quality_metrics.full_frame_backends` only to entries with legacy mask evidence under 4.3. Review the regenerated diff in each slice. Preserve all output, warning and error assertions.
4b. Engine route corpus golden `tests/fileaccess/route_corpus_golden.json`: expected unchanged, because `route_corpus.py` keeps only the `execution`, `auto_chunk` and `chunked_route` blocks (`tests/fileaccess/route_corpus.py:77-91`) and no slice changes them. Any byte that moves in E1 or E2 needs sign-off, with the key named.
5. Engine reason registry and the f29 manifests (`tests/fixtures/f29/reason-manifest-v1.json`): no new code is planned. Transitions reuse `mixed_runtime_declined` and existing route codes. If E2 finds a lane-not-taken case with no registered code, adding one is registry growth.
6. Under Q1 A only, CLI `tests/fixtures/release_freeze/json-shapes.json`: one new scenario for `--explain-plan --json`. C2.
7. Dry-diff basis: compare each of the 16 `CLI:tests/e2e/run_boundary/records/*.json` on CLI `ec24921f` with the projected slice output. Compare both Q2 vocabularies. Group changed leaves under the listed record paths. For the new shuffle scenario, repeat the dry diff on its tests-only base. On a test node re-record with `RECORD_RUN_BOUNDARY=1 pytest -qs tests/e2e/run_boundary/test_run_boundary.py > records.log`, then `python scripts/dev/record_run_boundary.py records.log`. Require both commands to succeed. Run `python scripts/dev/check_run_boundary.py --slice ID --base BASE` for the chosen slice or train. Expect exit 0 with every required diff present and no uncovered leaf.

   CLI `tests/e2e/run_boundary/budgets.toml`: tables `REL-ROA`, `C1-ROA` and `C2-ROA` as written in those slices. Per that file's rule, each is added in a tests-only change after this plan passes its gate.
8. New allowlist: the CLI literal sentry of C1 starts with a renderer allowlist. Scope the guard to construction of user-visible route labels and native states. Existing literals used for command options, configuration and unrelated generation evidence are outside its scope. Seed both a direct and an aliased metrics read that rebuilds a label.

## 9. Frozen contracts and breaking changes, all pre-release

B1 to B12 above. For the CHANGELOG of each repo:

- Engine: `execution_plan` loses `mode` and `reason` and gains `route`, `route_reason`, `lane`, `chunk_class` and `chunk_class_reason`. The route progress event's `lane` is `chunked` or empty, and is `chunked` for the split and the stream too. New `route_plan` and `full_frame_backends` metrics blocks. `RouteSummary` gains fields. New `explain_pipeline`. Under Q2 option A the run-result `NativeState` becomes `native | arrow | python | mixed`.
- CLI: new `Route` line words. `native_route.applicable` and run-result `native.applicable` mean "the run recorded backends". `--explain-plan` no longer runs the job and refuses run-only flags and `--sample` (Q1 option A). `--explain-plan --json` has its own shape.

Rollback follows the dependency order. C2 reverts to the run-then-render flag. C1 reverts to the CLI label. E3 adds a public function. E2 also changes the writer enum under Q2 A. Revert dependent CLI consumers before reverting their engine pin. Under Q2 A revert REL and C1 as one unit. REL includes the renderer edit under both options.

## 10. Class table for this row

| # | Class | Applies | Structure | Check | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | `route_plan`, transitions, label | codes, enum values and config names only; transition codes split from composite reasons | E2 registry check on transition codes | put the raw `route_reason` with its suffix into a transition |
| 2 | Cleanup on an exit path | N/A: no sink, file or publish step is opened or moved by the engine slices. C2's plan-only branch returns before `open_out_dir`, `open_run_layout` and `open_sink`, so it has nothing to clean. | the existing run teardown in `CLI:src/decoy/cli/run/_flow.py` | C2 test: no run folder, `out/` entry or library record after `--explain-plan` | open the layout before the plan-only branch returns |
| 3 | State machine and concurrency | the plan after the run | `RoutePlan` is frozen; `completed_route_plan` returns a new value; the initial fields never change | E2 initial-route test | rewrite `route` in place |
| 4 | Route parity and silent fallback | the mixed fallback, a lane not taken, the split and stream lanes, plan-only with no sink | each late route change is one transition with a code; the label reads the final route; the lane comes from the whole decision; plan-only passes a stand-in sink of the run's kind | E1 lane cases, E2 transition tests, E3 and C2 sink cases | read only `route_chunked`; pass `sink=None` in plan-only |
| 5 | Referential integrity | N/A: no key column, FK edge or join path changes. Routing outcomes are unchanged, and only the report of them moves. | the existing FK route tests | the existing FK route tests stay green on each slice | N/A: nothing in this row touches keys |
| 6 | Untrusted producer | N/A: no child process, parser or extension entry is added. `explain_pipeline` reads only what `run_pipeline` already reads. | the existing companion gates | the existing companion gate tests | N/A: no new producer |
| 7 | Check then use (TOCTOU) | facts read by plan-only and later by a run | N/A for carry-over: `explain_pipeline` and the run each build their own facts through `_plan_run`; no plan value is carried from an explain call into a run | E3 test: the run builds its own plan from the same inputs | pass an explain result into `run_pipeline` as the decision |
| 8 | Weak tests and overclaimed evidence | the label, the native state and the explain tests | the backend part comes from executed backends, never admission or a missing block; the legacy path records its own evidence; explain tests patch executors to raise | E2 route x backend table; C1 label tests; E3 and C2 no-executor tests | label from planned backends; infer `python` from a missing block |
| 9 | Behavior-preserving refactor drift | E3 `_plan_run` extraction | `_plan_run` is a context manager, so every scope stays open through dispatch; `run_pipeline` keeps every step and its order | the signature freeze test, the subset byte-identical test and the scope-open test | close the scopes before `execute_route` |
| 10 | Frozen contract drift | B1 to B12 | each change is listed in section 9 and in the contract docs | section 8 sign-offs; the JSON and schema snapshots | rename a key with no CHANGELOG entry |

## 11. Enumerations

Filled from the code at the base commits.

### Exit paths

- A refusal raised while planning (a forced mode the job cannot take, `execution/_pipeline_routing.py:379`, or a stream request that cannot stream, `execution/pipeline/_stream.py:129`) raises from `explain_pipeline` exactly as from `run_pipeline`. The CLI maps it to the same exit code.
- A mixed job that declines after generation falls back in `execution/_pipeline_mixed_route.py:114`. In this row it becomes one transition. It cannot happen in plan-only, which stops before generation.
- An executor failure after dispatch: unchanged. No plan is stamped on a run that raises, since `run_pipeline` stamps after `execute_route` returns.
- `--explain-plan` with a run-only flag: a usage refusal before prepare (C2, B11).

### Routes

- Layer 1 reported unchanged: `full_frame`, `sequential`, `out_of_core`, `mixed` (the returns of the route choice at `execution/_pipeline_routing.py:373`, `:395`, `:399` and `:403`).
- The chunked lane is reported in `lane`. It is chosen in three places: `decide_chunk_route` (`execution/_pipeline_chunk_route.py:45`, sets `route_chunked`), the stream route (`RouteDecision(` at `execution/pipeline/_stream.py:259`, sets `stream`), and the multi-table split (`MultiTableSplit` at `execution/_pipeline_multi_table.py:81`, sets `split`). The split writes `auto_chunk.lane` at `execution/_pipeline_multi_table.py:469-470` while `route_chunked` stays False.
- The chunk class values (`execution/_planner.py:91`) appear only in `chunk_class`.

### FK shapes

- N/A for routing changes: no FK shape changes route. The E1 tests include a sequential FK job and an out-of-core FK job so the plan is checked on both FK routes.
- A generate-and-mask job with an FK edge into a mask table is the mixed case of E2 and E3.

### Fields

- New: `RoutePlan` and `RouteTransition` (4.1); `quality_metrics["route_plan"]`.
- Changed: `quality_metrics["execution_plan"]` keys (B1), written today at `execution/_pipeline_route_exec.py:176` and four other sites.
- Added: seven `RouteSummary` fields (`execution/pipeline/_route_summary.py:72`).
- Meaning changed: `NativeRoute.applicable` (`run_result/_model.py:271`), and `NativeState` under Q2 option A (`run_result/_model.py:176`).
- New: `quality_metrics["full_frame_backends"]` (E2, H2).

### Output surfaces

- Explain block and `--explain-plan` text and JSON (`CLI:src/decoy/ui/summary.py:275`), including the `Lane` line.
- Card `Route` line and `--json` `native_route` (`CLI:src/decoy/cli/run/_render.py:190`, `:238`).
- Run-result `route.native` (`CLI:src/decoy/cli/run/_result.py:219`).
- Progress `route` event `lane` (`execution/_pipeline_route_dispatch.py:284`).
- Logs, output files and the evidence file: N/A, no slice changes them. The evidence file reads the record in ROUTE-RECORD R2.

## 12. Reuse inventory

- `decide_route` and `RouteDecision` (`execution/_pipeline_context.py:495`, `:147`): the one decision. The plan value is a view of it.
- `route_summary` and `RouteSummary` (`execution/pipeline/_route_summary.py:336`, `:72`): the one reader of executed backends, `backend_mix` and `compiled_kernel_ran`. The new fields extend it.
- `ExecutionPlan` (`execution/_planner.py:164`): kept as the chunk class detail.
- The run-result route model (`run_result/_build.py:91`): its route-name map moves to `run_result/_route_names.py` and the label reads it.
- `sink_unused_reason` (`CLI:src/decoy/cli/run/_sink_policy.py:43`): the one sink decision, reused by plan-only.
- `TransactionalSink` (`execution/_transactional_sink.py:76`): the stand-in implements it.
- The CLI run boundary corpus and budgets (`CLI:tests/e2e/run_boundary/`): the proof of what each CLI slice may change.
- The engine boundary corpus (PR #1042), when merged.

## 13. Pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| The plan value becomes a ninth copy beside the metrics blocks | a reader still derives a route from `execution` or `auto_chunk` | the E1 sentry and the C1 CLI literal sentry; ROUTE-RECORD R1 grows this value, not a new one (Q4) |
| Explain and run drift apart | explain says one route, the run's initial route is another, with no transition | E3 runs both on the same inputs; C2 builds both calls from one kwargs helper |
| A transition case is missed | a run changes route and the card shows only the final route | E2 lists each late change found on main; the label always shows the final route, so a missed transition hides history but never shows a route that did not run |
| `--native` changes behavior | a mixed run under `--native` now refuses | `post_run_verify` reads `compiled_kernel_ran`; C1 mutation test |
| Plan-only costs as much as a run on CSV | `--explain-plan` on a large CSV takes a minute | known until CSV-READ-ONCE lands (G34); stated in the help text |
| The repin breaks `--explain-plan` text | `Mode: ?` printed | REL carries the renderer edit and the `test_run_flags.py` rename |
| Plan-only plans a different route than the run | `--chunked --explain-plan` exits 1, or a stream job plans full-frame | the stand-in sink of the run's kind; C2 and E3 sink cases |
| The split hides the scopes from dispatch | a subset job writes different output, or a secret lookup fails after the plan | `_plan_run` is a context manager; E3 subset and scope tests |

## 14. Open questions

- Q1 (product, blocks the choice inside C2 only). Should `decoy run --explain-plan` become plan-only? Recommended: yes (option A). It matches `EXPLAIN` in PostgreSQL, DuckDB and Spark, and the end-state doc says explain starts no executor. The alternative keeps running the job and prints the planned plan before the run and the ran plan after (like `EXPLAIN ANALYZE`). That keeps today's flag behavior, and the no-executor guarantee then lives only in the engine call and its test.
- Q2 (contract, blocks only the `native_state` rule and the schema part of E2). Recommended, option A: `NativeState` becomes a backend vocabulary, `native | arrow | python | mixed`, under the schema sign-off of section 8 item 3. Today `unified_slice` is a route name in a backend field, and a run with kernels beside Python has no true value. Option B keeps today's enum: `unified_slice` only when `unified_slice_activation` is present, `mixed` maps to `native` when a compiled kernel ran, else `pandas`. Both are in the E2 test table.
- Q3 (tech, default given). A subset job runs its subset stage before planning. Default: plan-only runs the subset stage as the run would, because the route depends on the subset sizes. The alternative refuses `--explain-plan` with a subset.
- Q4 (sequence). ROUTE-RECORD R1 (end-state step 2) should extend `RoutePlan` in place. This plan assumes so and puts the value in `_route_plan.py`, so R1 can grow it into the record without a second reader.

## 15. Later (1.x, not in any slice)

One line each. None of these blocks V1.

- Plan-only on a sampled input: `--sample --explain-plan` refuses in V1 (V2-2); 1.x may plan on the sample without writing the sample folder.
- `--out-dir` under plan-only is ignored in V1 (V2-2); 1.x may check the folder for layout faults without opening it.
- `explain_pipeline` with B2 option B (`sink_kind`), if a caller without a sink object appears.
- Per-table lanes in the label for a split run (G7): V1 shows one `chunked` for the run.
- `full_frame_backends` folds into the ROUTE-RECORD `columns` block (R1) and leaves `quality_metrics`.
- The citations of the first revision were checked again at the base commits (V2-3); section 2, 11 and the slices carry the corrected lines.
- V2-1: settled in E1 (the route-plan stamp copies `execution["declared_route_refusals"]`; plan-only shows no declared refusals).
- V2-4: `--native` now passes on any route where a compiled kernel ran, including sequential and out-of-core runs, where today it needs the unified slice. C1 states this widening in the CLI CHANGELOG.
- V2-5: settled in E2 (`_route_plan.py` imports `RouteDecision` and the context type only under `TYPE_CHECKING`).
- V2-6: `explain_pipeline(explain_plan=False)` leaves `chunk_class` `None` when `auto_chunk` is off, as `run_pipeline` does. E3 documents this in the docstring and the compatibility contract; forcing classification is a 1.x choice.
- V2-7: `route_label` is not a third vocabulary. It reads `route_name` from the one map of the B1 fix (`run_result/_route_names.py`), which replaces `_ROUTE_MODE` and which `RouteSummary.route` maps through.
