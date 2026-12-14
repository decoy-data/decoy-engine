Status: plan

# ROUTE-OUTPUT-AGREE: the route we show is the route we planned and ran

Date: 2026-12-14. Revision 1. Base: engine `origin/main` `10406d74f` (0.28.16). CLI `origin/main` `81307a2e` (pins `decoy-engine==0.28.16`).

Roadmap row: ROUTE-OUTPUT-AGREE in CLI `docs/roadmap/groups/run.md` (V1, engine and CLI). Source of truth: `docs/plans/2026-12-11-routing-end-state.md` on engine branch `plan/routing-end-state` (revision 3), sections 1.1 to 1.4, 2 (R4, R5), 3.2 (G9, G10), 4.2, 5.1 row V1-2 and 5.2 step 3. In this plan "the end-state doc" means that file.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN: established solutions, design notes, choke point, placement), `testing.md` (Test depth, Merge trains), `api-and-compatibility.md`; engine `CODEMAP.md` ("Where things go"), `docs/compatibility-contract.md`; CLI `docs/release/frozen-surfaces.md`, `tests/e2e/run_boundary/budgets.toml`; the test runbook (`~/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`).

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo. `tests/` and `docs/` are repository paths in the repo the slice names. Line numbers are at the base commits above.

Risk: R2 for every behavior slice (public output, a public API and a CLI flag change). The release and repin slice is R1. No slice is R3. No slice changes which route a job takes or any output data.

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
| `--explain-plan` today | The CLI flag runs the job, then renders the stamp ("After the run, show the EXECUTION ROUTE", `CLI:src/decoy/cli/run/__init__.py:345-355`). There is no plan-only path. | The doc's V1-2 needs a path that starts no executor. Slices E3 and C2. |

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
    from_route: str          # a layer-1 route value
    to_route: str            # a layer-1 route value
    code: str                # a registered route reason code

@dataclass(frozen=True)
class RoutePlan:
    job_type: str            # "mask" | "generate" | "both"
    route: str               # layer-1 route at decision time
    route_reason: str        # registered route reason code
    lane: str | None         # "chunked" when layer 2 chose the chunked lane, else None
    chunk_class: str | None  # ExecutionPlan.mode, a detail, never shown as the route
    chunk_class_reason: str | None   # ExecutionPlan.reason (existing text)
    rejections: Mapping[str, str]    # ExecutionPlan.rejections (existing text)
    transitions: tuple[RouteTransition, ...] = ()
```

- `initial_route_plan(ctx, decision) -> RoutePlan` builds it from `RouteDecision` (`route`, `route_reason`, `route_chunked`, `execution_plan_decision`) and the table kinds. It has no rule of its own and decides nothing.
- `completed_route_plan(plan, quality_metrics) -> RoutePlan` adds transitions after the run. It compares the initial `route` with the final `quality_metrics["execution"]["execution_mode"]`. When they differ, it appends one `RouteTransition` with the final reason code. For the mixed fallback the code is the registered prefix `mixed_runtime_declined`, and the sub-code after `:` is a registered decline code. Executors do not change, because they already write this evidence.
- A lane chosen and then not taken is also a transition, when the evidence shows it (the `auto_chunk` block has no `lane` while `plan.lane == "chunked"`). The E2 builder lists each such case found on main in the PR, with one test each.
- Composite `route_reason` values are split into their registered parts. No free text enters `RoutePlan` beyond the two existing planner text fields. They are kept because the CLI already prints them, and they hold config names and counts only. ROUTE-RECORD R1 replaces them with codes.

### 4.2 Where it travels

- `quality_metrics["route_plan"]` is stamped on every run, after `execute_route`, by `run_pipeline` alone. It holds `job_type`, `route`, `route_reason`, `lane` and `transitions`. It is value-free (codes, enum values, config names). It is unstable, as V1-4 marks every per-route block.
- `quality_metrics["execution_plan"]` is stamped only when `explain_plan=True`, by the same function, from the same `RoutePlan`. Its keys become `route`, `route_reason`, `lane`, `chunk_class`, `chunk_class_reason` and `rejections`, plus the `declared_route_refusals` list that `declared_casting/_refusals.py:78` adds. The `mode` and `reason` keys are removed, so no reader can show the chunk class as the route by accident.
- `emit_route` sends `lane="chunked"` when `route_chunked` is true, else `None`. It never sends the chunk class.
- `RouteSummary` gains additive fields read from `route_plan`: `planned_route`, `planned_reason_code`, `lane`, `transitions`, `label`, `native_applicable`, `native_state`. Existing fields keep their meaning. `route_summary` stays the one reader. This follows the pre-GA additive `RouteSummary` fields of 1b-ii-b and E-EV in `docs/compatibility-contract.md`.

### 4.3 The label and the native view, defined once in the engine

One engine function builds `label` from the completed plan and the executed backends:

- Route part: `chunked` when `lane == "chunked"` after transitions, else the final layer-1 route (`full_frame`, `sequential`, `out_of_core`, `mixed`).
- Backend part, from `backend_mix`: `compiled` gives `native`, `arrow` gives `arrow`, `mixed` gives `mixed`, `python` gives `python`. With no backend evidence the part is left out.
- With a transition, the label names both routes, for example `full_frame (python), planned mixed: mixed_runtime_declined`.

Examples. Today's `chunked stream (pandas)` becomes `chunked (python)`. Today's `native (compiled kernel)` on the unified slice becomes `full_frame (native)`. A sequential job that ran kernels on some columns shows `sequential (mixed)`, where today it shows `sequential`. A generate-and-mask job shows `mixed (...)`, which equals the engine route. The card already shows the job type on its `Mode` line.

`native_applicable` is true when the run recorded a backend for at least one column (`executed_backends` or the disposition entries are not empty). `native_state` comes from `backend_mix`: `compiled` gives `native`, `arrow` gives `unified_slice`, `python` gives `pandas`, and `mixed` gives `mixed` (open question Q2). `applicable` stops meaning "unified-slice candidate".

`--native` keeps its meaning: it passes when a compiled kernel ran. `post_run_verify` reads `compiled_kernel_ran`, not `state`, so a mixed run still passes, as it does today on the unified slice.

### 4.4 Plan-only entry point

`explain_pipeline(config, sources=None, **kwargs) -> RoutePlan` is a new public engine function. Its parameters are exactly the parameters of `run_pipeline`, so a caller passes the same arguments to both. A test compares the two signatures.

`run_pipeline` is split, with no behavior change, into a private `_plan_run(...)` and the existing dispatch. `_plan_run` runs today's prelude in today's order (`refuse_vault_with_sink`, `resolve_subset`, `admit_stream_request`, `build_run_context`, `decide_route`) and then `initial_route_plan`. `explain_pipeline` calls `_plan_run` and returns the plan. It never calls `execute_route` or `emit_route`, opens no sink and writes no output. `decide_route` keeps its one production caller, so the choke-point sentries that name it (`tests/sentry/defects/test_resident_fit_decision_choke_points.py`, `tests/sentry/test_f06_declared_casting.py`) do not change.

What plan-only still does: it reads footers and profiles, as the router does today. On a CSV source that includes the row-count parse of G34 until CSV-READ-ONCE lands. A subset job runs its subset stage before planning (Q3).

### 4.5 The CLI

- The card `Route` line, `--json` `native_route` and the run-result `route.native` read `route_summary(result.quality_metrics)`: `label`, `native_applicable`, `native_state`, `planned_route`, `transitions`. `_chunked_route_label`, `_chunked_table_blocks` and the label branches of `classify_route` are deleted. `RouteClassification` shrinks to a holder of the engine view or goes. `CLI:src/decoy/api.py:681-689` reads the same view.
- `decoy run --explain-plan` becomes plan-only (EXPLAIN). It runs the CLI prepare phase, calls `explain_pipeline` with the arguments the run would pass, prints the plan, writes nothing and exits 0. It opens no run folder, no sink and no library record. The normal run card and `--json` carry the planned route and the transitions (EXPLAIN ANALYZE). Q1 gives the alternative.

### 4.6 Design notes

- Principles: one place per fact (the plan value is built once; label and native view are derived once in the engine); readers do not decide (end-state R2 and R4); single-purpose functions (`initial_route_plan`, `completed_route_plan`, `route_label`). No flag arguments: plan-only is a separate function, not `run_pipeline(plan_only=True)`.
- Pattern followed: the plan and actuals split of `EXPLAIN` and `EXPLAIN ANALYZE`, and the initial plan plus final plan of Spark AQE (section 1).
- Where each new fact lives: the planned route in `RoutePlan` (engine); transitions in `RoutePlan.transitions`; the label vocabulary in `route_label` and `docs/execution-backends.md`; the native view in `RouteSummary`. The CLI holds none of them.

### 4.7 Choke points

| Rule | Enforced at | Guard test | Mutation that must turn it red |
|---|---|---|---|
| Only the plan value writes `execution_plan` and `route_plan` into metrics | `execution/pipeline/_route_plan.py` | new `tests/sentry/defects/test_route_plan_choke_point.py` (AST: no other module assigns those keys) | put the sequential stamp back in `_pipeline_route_exec.py` |
| Explain and run use one planning path | `_plan_run` in `execution/_pipeline.py` | `tests/unit/execution/test_explain_pipeline.py` (executors patched to raise; same initial fields from both calls) | call `execute_route` inside `explain_pipeline` |
| The CLI holds no route or backend vocabulary | engine `route_summary` | new `CLI:tests/sentry/test_no_route_literals.py` | compute the label from `quality_metrics["execution"]` in the CLI |

### 4.8 Placement

| New file | Directory | CODEMAP line | Beside |
|---|---|---|---|
| `_route_plan.py` | `src/decoy_engine/execution/pipeline/` | "Pipeline spine and routes": new route clusters in `src/decoy_engine/execution/pipeline/` | `_route_summary.py`, `_route_decision.py` |
| `test_route_plan.py`, `test_route_plan_transitions.py`, `test_explain_pipeline.py` | `tests/unit/execution/` | "Pipeline spine and routes": execution tests | `test_route_decision_split.py` |
| `test_route_label.py` | `tests/unit/execution/pipeline/` | same | `test_route_summary_backend_mix.py` |
| `test_route_plan_choke_point.py` | `tests/sentry/defects/` | sentries beside their siblings | `test_split_decision_choke_point.py` |
| CLI `test_label_equals_engine.py`, `test_explain_plan_no_run.py` | `CLI:tests/e2e/route_output_agree/` (new folder) | CLI e2e tests, one folder per row | `CLI:tests/e2e/chunked_route/` |
| CLI `test_no_route_literals.py` | `CLI:tests/sentry/` | CLI sentries | existing CLI sentries |

`execution/_pipeline.py` is 371 lines today and its docstrings mention a LOC cap. If the `_plan_run` split takes it past the cap, `_plan_run` moves to `execution/pipeline/_plan_run.py` beside `_route_plan.py`. The E3 PR states which.

## 5. Slices

Order: E1, then E2 and E3 in either order, then REL, then C1 and C2. C1 and C2 touch different files and may run in parallel after REL, in separate worktrees.

### E1. Engine: one route plan value and one explain stamp (G10)

Goal: the explain block and the route progress event come from one value built before dispatch. The chunk class is a field, never the route.

Files:
- new `execution/pipeline/_route_plan.py` (`RoutePlan`, `RouteTransition`, `initial_route_plan`, `stamp_route_plan`)
- `execution/_pipeline.py` (build after `decide_route`, stamp after `execute_route`)
- remove the five stamps: `execution/_unified_slice.py:397-402`, `execution/_pipeline_full_frame.py:226-232`, `execution/_pipeline_route_exec.py:175-180` and `:444-449`, `execution/_pipeline_mixed_route.py:300-305`
- `execution/_pipeline_route_dispatch.py:284` (`emit_route` lane)
- `declared_casting/_refusals.py:78` keeps working. The stamp must land before `stamp` runs, or `stamp` moves to read the plan, so the refusal list still lands in `execution_plan`.

Shape changes (pre-release breaking):
- B1. `quality_metrics["execution_plan"]`: keys `mode` and `reason` removed; keys `route`, `route_reason`, `lane`, `chunk_class`, `chunk_class_reason` added; `rejections` kept. The mixed route no longer writes a fixed `mode: "chunked"` with free text.
- B2. New `quality_metrics["route_plan"]` on every run (unstable, value-free).
- B3. Progress `route` event: `lane` is `"chunked"` or `None`. It never carries `pandas_fallback`, `sequential_relationship` or `out_of_core_relationship`. The event's key set does not change (`tests/unit/progress/test_versioned_contract.py:61`).

Tests (red on main first, then green):
- new `tests/unit/execution/test_route_plan.py`: for a sequential FK job, an out-of-core job, a single-table chunked job, a multi-table full-frame job and a generate-and-mask job, `execution_plan["route"]` equals `quality_metrics["execution"]["execution_mode"]`, `chunk_class` holds the planner mode, and `mode` is absent. One case per forced `execution_mode` value. A stream run (`execution_mode="stream"`) reports `lane == "chunked"`.
- same file: the route progress event of a sequential job has `lane is None` (today `pandas_fallback`).
- same file: `route_plan` is present on a run with `explain_plan=False`.
- new `tests/sentry/defects/test_route_plan_choke_point.py` (4.7).
- readers of the old key: `tests/unit/execution/test_auto_chunk_routing.py:639`, the stamp assertions in `tests/unit/execution/test_execution_planner.py` (the planner's own `ExecutionPlan.mode` tests stay), and the `execution_plan` assertions in `tests/acceptance/test_f06_fallback_reasons.py`, `tests/unit/execution/test_engine_transforms_routes.py`, `tests/unit/execution/test_post_validation_wiring.py`, `tests/unit/execution/test_multi_table_when.py`, `tests/unit/execution/test_r3_route_executors.py` and `tests/unit/execution/_r3_scenarios.py`. The builder lists every test that read `["mode"]` of the block and shows each change is a rename, not a weaker check.

Acceptance:
- On a sequential FK job with `explain_plan=True` the block says `route: sequential` and `chunk_class: pandas_fallback`. On main it says `mode: pandas_fallback`.
- Mutation: copy `ExecutionPlan.mode` into `route` in `initial_route_plan`. The sequential case goes red.
- Mutation: put a stamp back in `_pipeline_route_exec.py`. The sentry goes red.
- Mutation: send `plan_decision.mode` as the lane in `emit_route`. The progress test goes red.
- No output table, warning or exception changes. `tests/unit/execution/r3_within_route_baseline.json` stays byte-identical, or the PR names each key it moves and why (owner sign-off, section 8).

Risk: R2. Size: about 150 source lines, mostly deletions and one new module. Public names added: none.

### E2. Engine: transitions, executed backends and one label (G9, engine half)

Goal: after the run, the plan carries its transitions. `route_summary` gives the label and the native view, so no caller builds them.

Files:
- `execution/pipeline/_route_plan.py` (`completed_route_plan`, `route_label`, the native view)
- `execution/_pipeline.py` (complete the plan before the stamp)
- `execution/pipeline/_route_summary.py` (additive fields: `planned_route`, `planned_reason_code`, `lane`, `transitions`, `label`, `native_applicable`, `native_state`)
- `run_result/_model.py` (`NativeState` gains `mixed`, only if Q2 is yes)
- `docs/compatibility-contract.md` (a "Pre-GA additive fields" paragraph, as for 1b-ii-b and E-EV)
- `docs/execution-backends.md` (the label vocabulary, one short section)

Shape changes:
- B4. `RouteSummary` gains seven fields with defaults. An existing `RouteSummary(...)` call keeps working.
- B5. `route_plan.transitions` is filled on a mixed fallback.
- B9 (engine part, only if Q2 is yes). The run-result schema v1 `NativeState` gains `mixed`.

Tests:
- new `tests/unit/execution/test_route_plan_transitions.py`: a generate-and-mask job that declines after generation (reuse the trigger of `tests/parity/test_phase_f_fr0_mixed_stitch.py`, or the generated-null case of G23) has `planned_route == "mixed"`, final route `full_frame` and exactly one transition with code `mixed_runtime_declined`. A job with no late change has no transition. Each lane-not-taken case E2 finds has one case.
- `tests/unit/execution/pipeline/test_route_summary_backend_mix.py`: `label`, `native_applicable` and `native_state` for each `backend_mix` value and for no evidence.
- new `tests/unit/execution/pipeline/test_route_label.py`: the label table of 4.3, one parametrized row per route and backend mix, plus one transition row.
- `tests/unit/run_result/test_build.py`: unchanged result for a `RouteSummary` built the old way.
- `tests/snapshots/test_frozen_schemas.py`: regenerated `run-result.schema.json`, only if Q2 is yes.

Acceptance:
- Mutation: build the label from `execution.execution_mode` alone (drop the lane). The chunked label case goes red.
- Mutation: rewrite `route` in place on a transition. A test that the initial `route` stays `mixed` goes red.
- Mutation: derive `native_applicable` from the unified-slice block only. A sequential run with kernel dispositions goes red.
- Mutation: put the raw `route_reason` with its `:` suffix into a transition code. A registry check on transition codes goes red.

Risk: R2. Size: about 120 source lines. Public names added: none (fields only).

### E3. Engine: the plan-only entry point (R5)

Goal: a caller gets the initial plan without starting an executor, through the same planning code a run uses.

Files:
- `execution/_pipeline.py` (extract `_plan_run`; add `explain_pipeline`), or `execution/pipeline/_plan_run.py` per 4.8
- `execution/__init__.py`, `decoy_engine/__init__.py` (`explain_pipeline` export, experimental tier)
- `docs/compatibility-contract.md` (new export, its tier and its parameters)

Shape changes:
- B6. New public function `explain_pipeline`. Experimental tier until ROUTE-RECORD R2 fixes the record shape.

Tests:
- new `tests/unit/execution/test_explain_pipeline.py`: with `execute_route`, every route executor (`run_sequential_route`, `run_out_of_core_route`, `run_mixed_route`, `run_full_frame_route`, `maybe_run_unified_slice`) and the sink `write` patched to raise, `explain_pipeline` returns the expected `route` and `route_reason` for the five shapes of E1. The same inputs through `run_pipeline` give `route_plan` with the same initial fields. This is the end-state section 9 row "With executor entry points set to fail on any call".
- same file: on a generate-and-mask job that declines after generation, `explain_pipeline` says `mixed`, and the run's `route_plan` says `mixed` with one transition (R5 with a late transition).
- same file: `inspect.signature(explain_pipeline).parameters == inspect.signature(run_pipeline).parameters`.
- `tests/unit/execution/test_r3_public_signature_freeze.py`: unchanged (`run_pipeline` keeps its signature).
- `tests/sentry/release/test_public_census.py`, `tests/sentry/release/test_public_signatures.py`, `tests/sentry/release/test_root_surface.py`: one new name (section 8).

Acceptance:
- Mutation: call `execute_route` inside `explain_pipeline`. The patched executor raises and the test goes red.
- Mutation: give `explain_pipeline` its own prelude that skips `admit_stream_request`. A stream case diverges and goes red.
- Mutation: move `admit_stream_request` after `build_run_context` in `_plan_run`. An existing stream refusal test goes red (refactor drift, class 9).

Risk: R2. Size: about 80 source lines. Public names added: `explain_pipeline`.

### REL. Engine release and CLI repin

Goal: the CLI can import E1 to E3.

Files: engine version and CHANGELOG (B1 to B6 as pre-release changes); CLI `pyproject.toml` pin and `uv.lock`, plus the repin checklist items (compat, fences, FROZEN, doc, `PIN_PREFIX`, Dockerfile ARG, catalog).

E1 removes `execution_plan.mode`, which `CLI:src/decoy/ui/summary.py:275` reads. A bare repin would print `Mode: ?`. So the two-line renderer edit (print `Route` from `route` and `Chunk class` from `chunk_class`) moves into REL. Add a `REL-ROA` table to `CLI:tests/e2e/run_boundary/budgets.toml` with `must_differ = ["chunked_explain_plan:stdout_text"]`.

Tests: CLI T1, plus a full suite (version pin and dependency lock are triggers).

Risk: R1 (release mechanics). The renderer edit is reviewed with it.

### C1. CLI: one route view on the card, in `--json` and in the run-result (G9)

Goal: every CLI route output reads the engine view. The CLI copy is gone.

Files:
- `CLI:src/decoy/_native_gate.py` (delete `_chunked_table_blocks`, `_chunked_route_label` and the label branches of `classify_route`; `post_run_verify` reads `compiled_kernel_ran`)
- `CLI:src/decoy/cli/run/_execute.py:414-422`, `CLI:src/decoy/api.py:681-689` (read `route_summary`)
- `CLI:src/decoy/cli/run/_render.py:190-195`, `:237-238` (card and `--json`)
- `CLI:src/decoy/cli/run/_result.py:219-226` (run-result `native`)
- `CLI:docs/cli-reference.md` and any guide text that quotes `chunked stream (...)`

Shape changes:
- B7. Card `Route` line vocabulary (4.3).
- B8. `--json` `native_route`: `label` uses the new vocabulary; `applicable` and `state` follow 4.3; added keys `planned_route` and `transitions`. `/native_route` is an optional key outside `json-shapes.json`, so the snapshot does not change.
- B9 (CLI part). Run-result `route.native.applicable` changes meaning, and `state` may be `mixed` (Q2).

Tests:
- `CLI:tests/unit/test_native_gate.py` (`classify_route` cases at `:126-290` become label-read cases or go with the code they test; the builder says which, case by case)
- `CLI:tests/unit/run_stream/test_lane_native_evidence.py` (`post_run_verify` from `compiled_kernel_ran`)
- `CLI:tests/e2e/chunked_route/test_chunked_route_labels.py` (new vocabulary)
- `CLI:tests/e2e/run_stream/test_sink_surface.py:358` (patch target moves)
- `CLI:tests/e2e/test_mask_api_native.py` (`--native` still passes when a kernel ran beside Python)
- new `CLI:tests/e2e/route_output_agree/test_label_equals_engine.py`: for a chunked job and a generate-and-mask job, the route part of the card label equals the engine's final route, and `--json` `native_route.label` equals the card. A sequential FK job shows a backend part when kernels ran.
- new `CLI:tests/sentry/test_no_route_literals.py` (4.7). No route or backend name literal (`full_frame`, `sequential`, `out_of_core`, `chunked`, `compiled`, `pandas`, `unified_slice`) in `CLI:src/decoy/_native_gate.py` or `CLI:src/decoy/cli/run/` outside a renderer allowlist (end-state R4, CLI side).
- run boundary: a `C1-ROA` table in `CLI:tests/e2e/run_boundary/budgets.toml` with `must_differ` on the `Route` line of `chunked_explain_plan`, `chunked_three_tables`, `chunked_fk_parent_child`, `plain_one_table` and `plain_three_tables`, and `json/native_route` of `route_decline_shown`. Nothing else may differ.

Acceptance:
- The end-state section 9 row "The run card label equals the engine route for a chunked job and a generate-and-mask job" passes.
- Mutation: compute the label from `quality_metrics["execution"]` in the CLI. The sentry goes red.
- Mutation: make `post_run_verify` read `state == "native"` again. A mixed run under `--native` goes red.

Risk: R2. Size: about 150 lines removed, 50 added. Public names added: none.

### C2. CLI: `--explain-plan` is plan-only (G10, CLI half; R5)

Goal: `decoy run --explain-plan` prints the initial plan without starting an executor. A normal run shows what was planned and what ran.

Files:
- `CLI:src/decoy/cli/run/_flow.py:201-280` (a plan-only branch after `prepare`, before `open_out_dir`, `open_run_layout` and `open_sink`)
- `CLI:src/decoy/cli/run/_execute.py` (one helper returns the `run_pipeline` keyword arguments, so the run and the explain call cannot drift)
- `CLI:src/decoy/ui/summary.py:275` (`render_execution_route` prints `Route`, `Reason`, `Lane`, `Chunk class` and the rejections table)
- `CLI:src/decoy/cli/run/__init__.py:345-355` (help text), `CLI:src/decoy/cli/run/_render.py:198`, `:273-274`
- `CLI:docs/cli-reference.md:128`, `CLI:src/decoy/cli/explain.py:325`, CHANGELOG

Shape changes:
- B10. `decoy run --explain-plan` no longer runs the job or writes output. It exits 0 after the plan, or with the usual code on a refusal raised while planning.
- B11. `--explain-plan` with `--fidelity`, `--check-output`, `--check-output-enforce`, `--evidence-out`, `--integrity-out`, `--notify` or `--vault` is a usage refusal, since those need a run. `--rows` previews already refuse it (`CLI:src/decoy/cli/run/_prepare.py:158`).
- B12. `--explain-plan --json` prints one object, `{"execution_plan": {...}}`, with the keys of B1. This is a new `run` JSON shape, so `CLI:tests/fixtures/release_freeze/json-shapes.json` gains one scenario (section 8). `report.execution_plan` leaves the run JSON.

Tests:
- new `CLI:tests/e2e/route_output_agree/test_explain_plan_no_run.py`: with the engine's `execute_route` and route executors patched to raise, `decoy run --explain-plan` prints the expected route and reason for a sequential FK job and a chunked job, exits 0, and leaves no run folder, no `out/` entry and no library record. The same config without the flag runs, and its card shows the same planned route.
- same file: a generate-and-mask job that declines after generation. Explain shows `mixed`. The run card shows `full_frame (...)`, planned `mixed`, with the transition code.
- same file: each refused flag pair of B11 exits with the usage code (one parametrized test).
- `CLI:tests/e2e/release_freeze/test_json_shapes.py` (new scenario)
- run boundary: `chunked_explain_plan.json` changes (`stdout_text`; `tree` becomes empty; `latest` changes). A `C2-ROA` budget table names those paths only.

Acceptance:
- The end-state section 9 row "With executor entry points set to fail on any call, `--explain-plan` prints the expected initial route and reason ... a real run starts from that decision. Its card reflects a late transition and the backend that ran" passes, with C1.
- Mutation: call `run_pipeline` in the plan-only branch. The patched executor raises and the test goes red.
- Mutation: build the explain kwargs apart from the run kwargs and drop `execution_mode`. The `--chunked --explain-plan` case goes red.

Risk: R2. Size: about 120 lines. Public names added: none.

## 6. Hostile corpus and acceptance tests, red first

From the end-state doc section 9: a job on each side of the auto-chunk threshold (lane chosen or not); a forced mode with each failing condition (explain must raise the same typed error the run raises, before any executor); a column that declines at run time after its table started (the plan keeps its initial route; the backends show what ran).

## 7. Test depth and selection

Per `/home/cam/dev-rules/testing.md`, section Test depth, and the test runbook.

| Slice | T0 | T1 selection | Full suite (T3) trigger |
|---|---|---|---|
| E1 | the named test files by path | `scripts/dev/impact_select` over the diff: every test that imports `_pipeline`, `_pipeline_route_dispatch`, `_pipeline_route_exec`, `_pipeline_full_frame`, `_unified_slice`, `_pipeline_mixed_route`, `declared_casting/_refusals`; plus `tests/sentry/` and `tests/unit/progress/` | Yes: a frozen contract surface changes (B1 is read by the CLI; B3 is a progress event value). Train it with E2. |
| E2 | named files | impact selection for `_route_summary`, `_route_plan`, `run_result`; plus `tests/sentry/release/` | Yes: serialization of a frozen surface (`RouteSummary`, and the run-result schema if Q2 is yes). Train with E1 or E3. |
| E3 | named files | impact selection for `_pipeline`, `execution/__init__`, the root `__init__`; plus `tests/sentry/release/` and `tests/unit/execution/test_r3_public_signature_freeze.py` | Yes: public API surface (census, signatures). |
| REL | none | CLI T1 | Yes: version pin and dependency lock (CLI). Diff against the stored CLI main baseline. |
| C1 | named files | impact selection for `_native_gate`, `cli/run/_execute`, `_render`, `_result`, `api`; plus `CLI:tests/sentry/` and `CLI:tests/e2e/run_boundary/` | No trigger: `/native_route` is outside the JSON snapshot, and the run-result schema does not change in this slice. Merges on T1 and the gate set. |
| C2 | named files | impact selection for `cli/run/_flow`, `_execute`, `_prepare`, `ui/summary`; plus `CLI:tests/e2e/release_freeze/` and `CLI:tests/e2e/run_boundary/` | Yes: a frozen contract surface (`json-shapes.json`) changes. |

Builders run only their T0 tests by path, in the foreground, and report "t1 not run". The orchestrator runs t1 on the exact head. No tests run on the planning host.

The boundary corpus (engine PR #1042): if it merges before E1, each engine slice adds its budget entry, and the R5 scenario "explain needs no executor" moves into the corpus in a tests-only follow-up. If it has not merged, the targeted tests above are the proof, and end-state step 3 repeats the gate on the full record later.

## 8. Growth that needs owner sign-off

Each item grows a baseline, ratchet, allowlist or frozen snapshot. None may land on a builder's word alone.

1. Engine public census and signatures: `explain_pipeline` adds one name (`tests/sentry/release/test_public_census.py`, floor `MIN_NAMES = 1186`, and the signature snapshot). E3.
2. Engine `RouteSummary` surface: seven additive fields, in the frozen surface map entry `route-summary` (`tests/sentry/release/_surface_scan.py:50`). E2.
3. Engine frozen schema `tests/snapshots/frozen_schemas/run-result.schema.json`: only if Q2 is yes (`NativeState` gains `mixed`). E2.
4. Engine R3 baseline `tests/unit/execution/r3_within_route_baseline.json`: only if it records `execution_plan`. E1 lists each moved key.
5. Engine reason registry and the f29 manifests (`tests/fixtures/f29/reason-manifest-v1.json`): no new code is planned. Transitions reuse `mixed_runtime_declined` and existing route codes. If E2 finds a lane-not-taken case with no registered code, adding one is registry growth.
6. CLI `tests/fixtures/release_freeze/json-shapes.json`: one new scenario for `--explain-plan --json`. C2.
7. CLI `tests/e2e/run_boundary/budgets.toml`: tables `REL-ROA`, `C1-ROA` and `C2-ROA`. Per that file's rule, each is added in a tests-only change after this plan passes its gate.
8. New allowlist: the CLI literal sentry of C1 starts with a renderer allowlist. It starts at the minimum the C1 diff needs and may only shrink.

## 9. Frozen contracts and breaking changes, all pre-release

B1 to B12 above. For the CHANGELOG of each repo:

- Engine: `execution_plan` loses `mode` and `reason` and gains `route`, `route_reason`, `lane`, `chunk_class` and `chunk_class_reason`. The route progress event's `lane` is `chunked` or empty. New `route_plan` metrics block. `RouteSummary` gains fields. New `explain_pipeline`. Possibly `mixed` in the run-result `NativeState`.
- CLI: new `Route` line words. `native_route.applicable` and run-result `native.applicable` mean "the run recorded backends". `--explain-plan` no longer runs the job and refuses run-only flags. `--explain-plan --json` has its own shape.

Rollback: each slice reverts alone. C2 reverts to the run-then-render flag. C1 reverts to the CLI label. E2 and E3 are additive. E1 is the only engine slice with a removal (the `mode` key), and REL must not ship without the renderer edit.

## 10. Class table for this row

| # | Class | Applies | Structure | Check | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | `route_plan`, transitions, label | codes, enum values and config names only; transition codes split from composite reasons | E2 registry check on transition codes | put the raw `route_reason` with its suffix into a transition |
| 2 | Cleanup on an exit path | N/A: no sink, file or publish step is opened or moved by the engine slices. C2's plan-only branch returns before `open_out_dir`, `open_run_layout` and `open_sink`, so it has nothing to clean. | the existing run teardown in `CLI:src/decoy/cli/run/_flow.py` | C2 test: no run folder, `out/` entry or library record after `--explain-plan` | open the layout before the plan-only branch returns |
| 3 | State machine and concurrency | the plan after the run | `RoutePlan` is frozen; `completed_route_plan` returns a new value; the initial fields never change | E2 initial-route test | rewrite `route` in place |
| 4 | Route parity and silent fallback | the mixed fallback, a lane not taken | each late route change is one transition with a code; the label reads the final route | E2 transition tests | drop the transition on the mixed fallback |
| 5 | Referential integrity | N/A: no key column, FK edge or join path changes. Routing outcomes are unchanged, and only the report of them moves. | the existing FK route tests | the existing FK route tests stay green on each slice | N/A: nothing in this row touches keys |
| 6 | Untrusted producer | N/A: no child process, parser or extension entry is added. `explain_pipeline` reads only what `run_pipeline` already reads. | the existing companion gates | the existing companion gate tests | N/A: no new producer |
| 7 | Check then use (TOCTOU) | facts read by plan-only and later by a run | N/A for carry-over: `explain_pipeline` and the run each build their own facts through `_plan_run`; no plan value is carried from an explain call into a run | E3 test: the run builds its own plan from the same inputs | pass an explain result into `run_pipeline` as the decision |
| 8 | Weak tests and overclaimed evidence | the label and the explain tests | the backend part comes from executed backends, never admission; explain tests patch executors to raise, so a test that never reaches the planner fails loudly | E2 and C1 label tests; E3 and C2 no-executor tests | label from planned backends |
| 9 | Behavior-preserving refactor drift | E3 `_plan_run` extraction | `run_pipeline` keeps every step and its order | the signature freeze test and the E1 and E2 tests through `run_pipeline` | move `admit_stream_request` after `build_run_context` |
| 10 | Frozen contract drift | B1 to B12 | each change is listed in section 9 and in the contract docs | section 8 sign-offs; the JSON and schema snapshots | rename a key with no CHANGELOG entry |

## 11. Enumerations

Filled from the code at the base commits.

### Exit paths

- A refusal raised while planning (a forced mode the job cannot take, `execution/_pipeline_routing.py:379`, or a stream request that cannot stream, `execution/pipeline/_stream.py:129`) raises from `explain_pipeline` exactly as from `run_pipeline`. The CLI maps it to the same exit code.
- A mixed job that declines after generation falls back in `execution/_pipeline_mixed_route.py:114`. In this row it becomes one transition. It cannot happen in plan-only, which stops before generation.
- An executor failure after dispatch: unchanged. No plan is stamped on a run that raises, since `run_pipeline` stamps after `execute_route` returns.
- `--explain-plan` with a run-only flag: a usage refusal before prepare (C2, B11).

### Routes

- Layer 1 reported unchanged: `full_frame`, `sequential`, `out_of_core`, `mixed` (`execution/_pipeline_routing.py:403`).
- The chunked lane is reported in `lane`, decided in `execution/_pipeline_chunk_route.py:45` and by the stream route at `execution/pipeline/_stream.py:259`.
- The chunk class values (`execution/_planner.py:91`) appear only in `chunk_class`.

### FK shapes

- N/A for routing changes: no FK shape changes route. The E1 tests include a sequential FK job and an out-of-core FK job so the plan is checked on both FK routes.
- A generate-and-mask job with an FK edge into a mask table is the mixed case of E2 and E3.

### Fields

- New: `RoutePlan` and `RouteTransition` (4.1); `quality_metrics["route_plan"]`.
- Changed: `quality_metrics["execution_plan"]` keys (B1), written today at `execution/_pipeline_route_exec.py:176` and four other sites.
- Added: seven `RouteSummary` fields (`execution/pipeline/_route_summary.py:72`).
- Meaning changed: `NativeRoute.applicable` and maybe `NativeState` (`run_result/_model.py:271`).

### Output surfaces

- Explain block and `--explain-plan` text and JSON (`CLI:src/decoy/ui/summary.py:275`).
- Card `Route` line and `--json` `native_route` (`CLI:src/decoy/cli/run/_render.py:190`, `:238`).
- Run-result `route.native` (`CLI:src/decoy/cli/run/_result.py:219`).
- Progress `route` event `lane` (`execution/_pipeline_route_dispatch.py:284`).
- Logs, output files and the evidence file: N/A, no slice changes them. The evidence file reads the record in ROUTE-RECORD R2.

## 12. Reuse inventory

- `decide_route` and `RouteDecision` (`execution/_pipeline_context.py:495`, `:147`): the one decision. The plan value is a view of it.
- `route_summary` and `RouteSummary` (`execution/pipeline/_route_summary.py:336`, `:72`): the one reader of executed backends, `backend_mix` and `compiled_kernel_ran`. The new fields extend it.
- `ExecutionPlan` (`execution/_planner.py:164`): kept as the chunk class detail.
- The run-result route model (`run_result/_build.py:91`): it already maps the chunked lane to `chunked`, which the label follows.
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
| The repin breaks `--explain-plan` text | `Mode: ?` printed | REL carries the renderer edit |

## 14. Open questions

- Q1 (product, blocks C2 only). Should `decoy run --explain-plan` become plan-only? Recommended: yes. It matches `EXPLAIN` in PostgreSQL, DuckDB and Spark, and the end-state doc says explain starts no executor. The alternative keeps running the job and prints the planned plan before the run and the ran plan after (like `EXPLAIN ANALYZE`). That keeps today's flag behavior, and the no-executor guarantee then lives only in the engine call and its test.
- Q2 (contract, blocks the schema part of E2). Add `mixed` to `NativeState` in the run-result schema v1? Recommended: yes, because today a run with kernels beside Python has no true value. The alternative maps `mixed` to `native` when a compiled kernel ran, as the unified-slice branch of `classify_route` does today.
- Q3 (tech, default given). A subset job runs its subset stage before planning. Default: plan-only runs the subset stage as the run would, because the route depends on the subset sizes. The alternative refuses `--explain-plan` with a subset.
- Q4 (sequence). ROUTE-RECORD R1 (end-state step 2) should extend `RoutePlan` in place. This plan assumes so and puts the value in `_route_plan.py`, so R1 can grow it into the record without a second reader.
