Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN, Proportion), `risk-and-exceptions.md`, `feature-dev.md`, `refactoring.md`, `api-and-compatibility.md`, `reuse-first.md`, `scope-discipline.md`, `proportionality.md`, `testing.md` (Test depth), `catalogs/recurring-defects.md`, `architecture.md`, `cross-cutting-concerns.md`, `profiles/local-operations.md` (extract refresh, 2026-11-25), `security.md` (value-free evidence), `observability-and-resilience.md`, `documentation.md`, `workspace-and-vcs.md`; round 2 reread `cross-cutting-concerns.md` (choke point, ratchet allowlist, seeded-bypass proof) and `catalogs/recurring-defects.md` (section 8 mapping); engine `CLAUDE.md` and `CODEMAP.md` ("Where Things Go"); CLI `CODEMAP.md`.

Status: plan (revision 6, 2026-12-02: Fable redesign after Codex NO-GO on revision 5, see "Revision 6" at the end, which wins over all earlier text; revision 5, 2026-12-02: Dennis round 1 fixes on revision 4, see "Revision 5" at the end, which wins over revision 4 and earlier text; revision 4, 2026-12-02: slice 2 (CLI) refreshed and split into 2-cli-a and 2-cli-b, see "Revision 4" at the end; revision 3.4, 2026-11-25: Senior round 2 repairs; revision 3.3, 2026-11-25: senior review round 1 fixes, see "Changes in round 2"; revision 3.2, 2026-11-23: amendment A1 closes compiler route and mixed-driver coverage; revision 3.1, 2026-11-23: compiler route inputs; revision 3, 2026-11-22: Codex R1 items closed)

# ROUTE-LABEL-TRUTH: the run card names the route that ran and the first column that declined (with a slim SEAM-REASONS)

Owner: Cam. Author: Opus (plan author). Date: 2026-11-22. Roadmap rows: ROUTE-LABEL-TRUTH (new, V1, rank 3 in the V1 fast-path audit) and the V1 part of SEAM-REASONS (run group candidate, moved from 1.1 into V1 by the owner on 2026-11-22, with PER-COLUMN-ROUTING). Two slices: engine first (four PRs, 1a, 1b-i, 1b-ii and 1c), then the CLI with the engine pin bump.

Anchors: a path with no prefix is in this repository (decoy-engine) under `src/decoy_engine/`, written with its full package path (`execution/native/...`, never `native/...`); `tests/` and `docs/` are repository paths; `CLI:` is the decoy CLI repo. Read at engine `origin/main` `393f0d47c` (0.28.4) and CLI `origin/main` `3df9c13a` (pins `decoy-engine==0.28.3`), refreshed 2026-11-25 from the first reading at engine `70881ad79` and CLI `77da171f`. Line numbers are at the 2026-11-25 heads. WHEN-READS-SOURCE S2 (engine PR 783) is not on main yet; when it merges, anchors in `execution/native/_route_decline_codes.py`, `execution/native/_when_admission.py`, `reasons/route/_part1.py`, `reasons/runtime/_part3.py` and `execution/_pipeline_routing_signals.py` move again, and the builder refreshes them at FRAME.

Prerequisite: **WHEN-READS-SOURCE** (`docs/plans/2026-11-22-when-reads-source.md`, branch `plan/when-reads-source`) merges first. Status 2026-11-25: S1 is merged (engine PR 769); S2 is engine PR 783, open, not on main (on main `RouteDeclineCode.WHEN_READS_MASKED_COLUMN` is still at `execution/native/_route_decline_codes.py:51`). Slice 1 of this plan does not start until PR 783 merges; its branch is cut from the main that holds S2. It removes the `when_reads_masked_column` decline (route code and runtime code tombstoned, `RouteDeclineCode.WHEN_READS_MASKED_COLUMN` and `READS_MASKED_CODE` deleted), because a `when:` reads original values on every route. This plan therefore never records, selects or tests that code as a decline. The `when:` declines it records are the two that remain after WHEN-READS-SOURCE: `when_predicate_not_native` and `when_predicate_outside_native_subset` (the `_WHEN_DECLINE_CODES` map in `execution/native/_when_admission.py`).

Sources: vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md` ("Other routing facts", "What cannot reach a fast path in V1"); CLI `docs/roadmap/groups/run.md` (SEAM-REASONS candidate text); CLI `docs/handoffs/2026-11-19-engine-physical-seam.md` step 1 only; CLI `docs/records/2026-11-15-proportionality-audit/REMEDIATION.md` items A5, A6, J3; `docs/records/2026-11-19-engine-speed-and-route-completeness.md` section 10 class 4.

Risk: R2. It adds members to a public result type (`RouteSummary`), adds one public function, adds evidence keys to `quality_metrics`, changes run-card and `decoy run --json` text, and turns one silent reroute into a coded failure (A5). Output data bytes do not change. Plan review: Dennis, then Codex. Code gate: Codex and Dennis (`/code-review high`: masking lane).

Owner direction applied (2026-11-22): V1 must be fast and reproducible, and pre-V1 byte changes are allowed. This plan changes no output data. Its evidence and text changes are marked in section 10 and in the changelog `Breaking:` lines.

## Changes in round 2

Senior review round 1 (Dennis, GO-WITH-FIXES: 3 HIGH, 5 MEDIUM, 5 LOW). Tech lead triage: every HIGH and MEDIUM is in scope. Anchors rechecked on 2026-11-25 at engine `origin/main` `393f0d47c` and CLI `origin/main` `3df9c13a` (both unchanged since the extract). The pinned guarantee (the run card names the route that ran and the first column that declined) and the non-goals are unchanged.

| Finding | Fix | Where in this plan |
|---|---|---|
| H1 A5 turns designed reroutes into run failures | Six designed reroute dependencies listed (R1 to R6). Each becomes a coded decline at one named source: the source raises the private `SliceOracleReroute(code)`, one handler in `_execute_admitted` records the decline and the oracle still runs and raises its own error. The five source sites form a ratchet allowlist `DESIGNED_SLICE_REROUTES`, guarded by an AST sentry over `_execute_admitted` and every `SliceOracleReroute` construction. Guarantee 8 now states that the try also covers compile and resident admission. The zero-count gate is defined, with an explicit fault-injection exclusion list. Inverted and amended tests are named. | Guarantee 8, section 4 "Exit paths", slice 1b and 1c tables, E6, E12, E13, section 11 |
| H2 config rejections have no registered codes | Each config rejection carries its original reason and a canonical member. Matching causes share the same member across lanes. `NodeRequirements.rejection` is set from the kernel, pool and config reasons. The code count is corrected. | Guarantees 3 and 4, slice 1b table, E2, E14, section 7, section 10 |
| H3 E11 parity is not "unchanged" | Declined-run parity helpers are named. The D9 contract is amended to strip exactly `unified_slice_decline` and to assert its presence and code. Admitted-run helpers are unchanged, and the plan says why. | Slice 1b test table, E11 |
| M1 label rule does not say which branches it replaces | Precedence pinned: `CLI:src/decoy/_native_gate.py:475-480` stays first; the table applies only to `full_frame` and `auto_chunk`. The false "mixed cannot occur" claim is removed. C8 added: out-of-core label, multi-table split, and a six-row parametrized unit test with one mutation per row. | Section 5 label rule, C8 |
| M2 outlook contradicts guarantee 2 and C4 | New explicit check order (runtime prefix, config block, source block). `when:` stays in the source block. The outlook's `decline` includes the first per-node rejection, and `needs_companion` is true only when nothing declines. C4 gains hash plus shuffle and `when:` cases; `test_when_gate_not_eligible` is a listed, deliberate flip. | Guarantees 2 and 7, E1, E9, C4, slice 2 table |
| M3 smoke test reaches a private engine module | The rewrite asserts `native_config_outlook(smoke).decline is None and needs_companion`; the smoke strategies must equal the public outlook strategy set. | Slice 2 table, C4 |
| M4 overlap with CLI-SPLIT | CLI PR 412 added to the overlaps. Slice 2 starts after it merges; touched oversize files may not grow. | "Overlap with other rows", slice 2 |
| M5 slice 1 too large | Slice 1 is split: 1a (A1 and A6), 1b-i (codes and callers), 1b-ii (admission, summary, outlook and designed reroutes), 1c (A5 alone, with its T3 and prod-sim count). One row, four engine PRs. | Section 5 |
| L1 anchor prefix | Every engine path carries its `execution/` prefix. | Whole plan |
| L2 stale `:262` | Now `:284`. | Slice 1c table |
| L3 release not named | Slice 2 pins the first engine tag after 1c. The CLI crosses 0.28.4 on the way (CLI PR 408). | Slice 2 heading |
| L4 E10 sentry gaps | `OPERATORS` and `KERNEL_LESS_FAMILY` must be disjoint; the sentry is registered in `scripts/dev/sentry_registry.toml`; E7's "no `try`" check uses the AST. | E7, E10 |
| L5 class table taxonomy | Section 8 maps the change to the 11 catalog classes by name; the plan-specific rows stay below it. | Section 8 |

Every LOW was cheap enough to take, so this round adds no V2-LOG entry.

## Changes in this extract

Extract of engine branch `plan/route-label-truth` (`a3ce37517`, revision 3.2), refreshed 2026-11-25. Wording, guarantees, slices and tests were unchanged in the extract; only the anchors, the line counts and the status notes below changed. Round 2 changes are listed in the section above.

### Merged-state check (2026-11-25)

- Engine: no ROUTE-LABEL-TRUTH or SEAM-REASONS slice is merged or open (`gh pr list --state all`, `git log origin/main`). Main is `393f0d47c`, version 0.28.4.
- CLI: no slice is merged or open. CLI PR 398 (roadmap order note) is the only hit. Main is `3df9c13a` and still pins `decoy-engine==0.28.3`. The roadmap row (`docs/roadmap/groups/run.md:27`) says IN REVIEW.
- A1 defect still present on main: `layer1_route` (`execution/physical/_compiler.py:79-112`) calls `decide_execution_route` without `mixed_admitted`, `vault_ooc_safe` or `validators_ooc_safe` (`execution/_pipeline_routing.py:299-301`).
- Prerequisite WHEN-READS-SOURCE: S1 merged (engine PR 769). S2 is engine PR 783, open (merge state BLOCKED). The dependency stays as written: slice 1 waits for PR 783 and cuts its branch from a main that holds it. Until then E1's `when:` cases cannot be written as stated, because main still records `when_reads_masked_column`. Nothing in this plan is rewritten around S2.

### Overlap with other rows (do not run these at the same time on the same files)

- **EXPECT-OFF-ROUTE S2 (engine PR 812, open, held).** It edits nearly every slice-1 file: `execution/_unified_slice.py`, `execution/_unified_slice_admission.py` (drops `validators` from the `cheap_admission` decline), `execution/physical/_compiler.py`, `_plan.py`, `_inputs.py`, `execution/_mixed_static.py`, `execution/_pipeline_context.py`, `execution/_pipeline_full_frame.py`, `reasons/runtime/_part3.py`, and `tests/physical/test_unified_slice_admission.py` and `test_unified_slice_exception_boundary.py`. The roadmap lists ROUTE-LABEL-TRUTH as its dependency, so slices 1a and 1b merge first and PR 812 rebases after 1b. If the owner releases PR 812 first instead, slice 1 rebases on it: the E1 `validators` case and the `validators` check in `config_decline` go away, and CLI C4 drops `test_validators_not_eligible` from the rewritten set.
- **PER-COLUMN-ROUTING (`plan/per-column-routing`, revision 6).** It names ROUTE-LABEL-TRUTH slice 1 as a prerequisite and shares `execution/_unified_slice_admission.py`, `execution/_unified_slice.py`, `execution/native/_dispatch.py` and `execution/native/_route_decline_codes.py`. It moves the `_static_route_decision` node loop (`execution/native/_dispatch.py:285-391`) into a new `execution/native/chunked/_route_scan.py`. Run it strictly after slice 1 merges; if it went first, slice 1's two `_dispatch.py` decline sites would move into `_route_scan.py`.
- **NATIVE-THREADS-DEFAULT (`plan/native-threads-default`, revision 2).** Its slices edit `execution/native/_chunked_entry.py`, `execution/_pipeline_route_exec.py`, `execution/_sequential.py`, `execution/native/chunked/_core.py`, `execution/physical/drivers/_chunked.py`, `execution/out_of_core/_runner.py`, `execution/pipeline/_host.py`, `generation/pool/_sampler.py`, `execution/native/_index_ext.py`, `execution/_strategies/_fpe.py` and new `determinism/` modules. No file is shared with either slice of this plan, so it can run in parallel. (Engine PR 729, `run_pipeline` threads default, merged 2026-11-21 and is a different change.)
- **WHEN-READS-SOURCE S2 (PR 783).** Shares `execution/native/_route_decline_codes.py`, `reasons/route/_part1.py`, `reasons/runtime/_part3.py` and `execution/_pipeline_routing_signals.py`. It goes first by construction (prerequisite).
- **CLI-SPLIT (CLI PR 412, open).** It splits `CLI:src/decoy/cli/preflight.py` (839 lines) into a package under the one-writer-per-file rule. Slice 2 edits the `native.eligibility` line (`preflight.py:561` today). Slice 2 starts only after PR 412 merges and edits the line in whichever package module then holds it. A touched file that is over its size cap (today `preflight.py`, 839; `explain.py`, 784) may not grow: slice 2 removes at least as many lines from it as it adds, and the CLI size census pin may only move down.
- **CLI since the first reading.** CLI PRs 384, 399 and 406 added `fallback_notice`, `_chunked_route_label`, `CHUNKED_NATIVE_REFUSAL` and `_code_token` to `CLI:src/decoy/_native_gate.py`. Slice 2 keeps them as they are. Only the `--chunked` route line in section 4 was restated to match.

### Anchors that moved (old at `70881ad79` / `77da171f`, new at `393f0d47c` / `3df9c13a`)

Engine:

- `execution/_unified_slice.py` (463 to 473 lines): A5 `except Exception` `:361` to `:370`, range `:358-360` to `:370-372`; `_REROUTE_LOG` `:74` to `:75`; class `code` `:93` to `:95`; identity check `:214` to `:224`; non-string pool reroute `:247-256` to `:258-265`; `declared_route_guard` `:391` to `:408`. Slice-1 size target about 490 to about 500.
- `execution/physical/_compiler.py` (446 to 450): `_post_scan_resident` `:438-446` to `:442-450`; `layer1_route` `:78-111` to `:79-112`; `select_driver` `:251-286` to `:252-287`; `_build_nodes` `:305-360` to `:306-361`; `compile_physical_plan` `:386-435` to `:387-439`. A6 target about 442 to about 446.
- `execution/physical/_plan.py`: `PhysicalNode` `:176-192` to `:177-193`; plan types `:217-238` to `:218-239`.
- `execution/native/_requirements.py` (now 655, ceiling 677): `native_pool_rejection` `:230` to `:229`; `NodeRequirements` `:250-263` to `:249-262`.
- `execution/native/_dispatch.py` (679 to 683, ceiling 688): `compile_native_plan` call `:264-271` to `:269-275`.
- `execution/native/_chunked_evidence.py`: `executed_backend` `:116` to `:120`.
- `reasons/runtime/_part3.py`: `UNIFIED_SLICE_INVARIANT_VIOLATION` `:262` to `:284`.
- `reasons/route/_part1.py`: 303 to 323 lines.
- `execution/pipeline/__init__.py`: 39 to 51 lines; `pipeline/` holds 18 modules (was 16).
- `execution/_pipeline_context.py`: `:514-539` to `:513-538`; `:510-539` to `:509-538`; `:510-554` to `:509-553`.
- `execution/physical/_inputs.py`: `:172-225` to `:173-226`.
- `execution/_pipeline_mixed_route.py`: `:215-239` to `:220-245`.
- `docs/compatibility-contract.md`: `native_executed` paragraph `:103` to `:105`.
- `tests/unit/execution/`: 275 to 280 entries.
- Unchanged and rechecked: `_unified_slice_admission.py` (559), `_route_summary.py` (220), `_route_decline_codes.py` (124), `_pipeline_full_frame.py` (333, `:171-177`), `_transforms_gate.py`, `config/_post_scan.py`, `_capabilities.py`, `_chunked_fk_vocab.py`, `_pipeline_routing.py`, `_pipeline_routing_signals.py`, `_mixed_static.py`, `execution/physical/_types.py`, `execution/physical/_shadow_bindings.py` (`:256-290`).

CLI:

- `src/decoy/_native_gate.py` (492 to 551): `classify_route` auto-chunk label `:425-436` to `:482-497`; `static_native_eligibility` `:200-291` to `:210-301`; `_NATIVE_STRATEGIES` `:71` to `:74`. Size after slice 2 about 380 to about 440.
- `src/decoy/cli/explain.py` (784): `explain native` topic `:305-341` to `:322-370`.
- `tests/unit/test_native_gate.py`: eligibility cases `:76-343` to `:82-346`; random categorical `:234-244` to `:236-246`; `_NATIVE_STRATEGIES` mutation test `:121-135` to `:122-138`.
- `tests/e2e/test_source_format_dispatch.py`: `:416-431` to `:423-438`.
- `tests/e2e/test_run_native.py`: docstring reference `:322` to `:306` and `:321`.
- Unchanged: `src/decoy/cli/preflight.py` (839, `:561`), `src/decoy/cli/run/_render.py` (239, `:177`), `tests/unit/test_release_smoke_workflow.py` (`:259-261`).


## 1. Frame

Three user-visible problems, all from one cause: the lanes do not say why they declined, so the CLI guesses.

1. **Wrong label.** At 120k rows a table of `passthrough`, `redact`, `truncate` or `text_redact` columns runs every column as `arrow_python` on the chunked lane, but the run card says `pandas (streamed lane)`. `CLI:src/decoy/_native_gate.py:482-497` (`classify_route`) labels any auto-chunk run with no compiled call as pandas. `route_summary` exposes only `native_executed` (`execution/pipeline/_route_summary.py:60`), not the per-column executed backend that both lanes already record.
2. **Silent decline.** `cheap_admission` (`execution/_unified_slice_admission.py:196`) and `resident_contract_admission` (`:410`) return `None` at about 40 sites. The table then runs on the pandas oracle and nothing records why (docstring at `:212-216`: "the coded reason is a nice-to-have"). The chunked lane already records coded per-column declines (`execution/native/_route_decline_codes.py`, OBS-2b, `quality_metrics["chunked_route"]["decline_records"]`), but `route_summary` never reads them.
3. **A copy of the rules in the CLI.** `CLI:src/decoy/_native_gate.py:210-301` (`static_native_eligibility`, audit J3) and `_NATIVE_STRATEGIES` (`:74`) mirror the engine's admission. They are already stale: `faker`, `date_shift` and `fpe` are native operators in `execution/_operator_registry.py`, but not in the CLI set.

Two audit defects sit in the same code:

- **A5.** `execution/_unified_slice.py:370`: `except Exception` logs a class name and reruns the table on pandas. A real defect in the default-on lane becomes a slower run with no evidence.
- **A6.** `execution/physical/_compiler.py:442-450`: `except Exception: return None` around `post_scan_resident_for`. That function (`execution/_transforms_gate.py:80-83`) only calls `post_scan_resident_reason` (`config/_post_scan.py:225-234`), which returns a code or `None` and raises nothing of its own, so the catch hides only defects.

Kernel-less families (owner, 2026-11-22: named exceptions in V1): `shuffle`, `geo_generalize`, `formula` and the derived kinds, `nested`, `joint_mask`, `tokenize`, and non-poolable Faker providers. Today they decline under generic codes (`fallback_policy_not_native`, `no_native_kernel_or_pool`) or under no code at all.

## 2. Established solutions

Search run: how query engines report why a fast path was not taken (Spark, Gluten/Velox, Polars, DataFusion, DuckDB); how error registries carry a stable code with a fixed message (RFC 9457, gRPC status). In-codebase: OBS-2b decline records, the F29 reason registry, F06 `declared_casting/_refusals.py`.

- **Fallback reasons per operator: Apache Gluten.** Gluten's validation marks each Spark plan node that cannot offload with a fallback reason and reports them (`spark.gluten.sql.fallbackReport`, the `GlutenPlanFallbackEvent` with `fallbackNodeToReason`). The reason is attached at the node that declined, and the summary shows the node and the reason. This plan follows that: the decline is attached to the column (node) that caused it and carries a registered code.
- **Polars** marks nodes its streaming engine cannot run and falls back for them; **DuckDB** and **DataFusion** report the physical operator chosen per node in `EXPLAIN`. All of them show the executed operator, not the requested one. The label in this plan reads the executed backend per column.
- **Stable code plus fixed summary: RFC 9457** (problem type separate from occurrence detail). The engine's F29 registry (`reasons/`) already does this; codes go there, not into a second taxonomy.
- **In-codebase reuse:** `execution/native/_route_decline_codes.RouteDeclineRecord` (code, table, column, table_wide) is the record shape; `reasons.route` already holds most of the needed codes (`FK_RELATIONSHIP`, `VALIDATORS_PRESENT`, `VAULT_WRITER_REQUESTED`, `WHEN_*`, `FAKER_PROVIDER_NOT_NATIVE`, `FPE_CHECKSUM_NOT_NATIVE`, `*_EXT_UNAVAILABLE`, `UNCOVERED_OR_MISSING_COLUMNS`, `NON_SCALAR_NODE`, `GROUP_KEY_SIBLING_*`); `execution/native/_provider_class.classify_provider` already says whether a Faker provider is poolable.

No custom mechanism is needed: the plan threads an existing record type out of two functions that return `None` today, and adds codes to the existing registry.

### Reuse inventory

- `execution/native/_route_decline_codes.py:25` `RouteDeclineCode`, `:66` `RouteDeclineRecord`, `column_decline`, `table_decline`: the record and the closed vocabulary.
- `execution/native/_route_decline_codes.py:89` pairs legacy text with an attributed record in `CodedDecline`. Its factory `coded()` at `:104` remains the single conversion to a located decline. Config gates also serve table-free validators and string-only callers. Their frozen `ConfigRejection(reason: str, code: RouteDeclineCode)` carries the unlocated decision. When a table and column are known, pass those two fields to `coded()`. This avoids inventing a table or allocating a public record during validation.
- `execution/native/_plan.py:220` owns the unwired table query `native_route_eligibility`. Guarantee 7 builds the outlook on its typed per-table verdict. Keep the existing compatibility projection for callers that request all legacy strings.
- `reasons/route/`: the catalog package (`_part1.py` 323 lines, `_added.py`, `_f06.py`, `_sink.py`).
- `execution/native/_chunked_evidence.py:120` `executed_backend`: the one executed-backend rule, already shared by both lanes; `_unified_slice_evidence.assemble_node_evidence` already writes `executed_backend` per node.
- `execution/pipeline/_route_summary.py`: the one reader of route evidence, public through `decoy_engine.route_summary`.
- `execution/native/_provider_class.classify_provider`: poolable or not.

## 3. Guarantee and non-goals

After this plan:

1. Every decline of the unified slice, in either stage, returns a `RouteDeclineRecord` with a code registered in `reasons.route`. No stage returns `None`. Two cases are "not offered", not declines, and record nothing: the flag is off (`unified_slice_enabled=False`), and the routed lane is not full-frame (the chunked or FK route ran and records its own evidence).
2. A column-attributable decline names the column. The recorded decline is the first check that fails, in one fixed order. Moving the config checks into one function (guarantee 7) changes today's interleaving, so this plan states the new order and pins it in E1. The admit or decline outcome of every job is unchanged; only the recorded first code changes, and only for a job that has causes in two blocks.
   - **Runtime prefix (unchanged, stays in `cheap_admission`):** route is `full_frame` and not chunked; substrate is `pandas`; no `source_loader`; no `fidelity_report`, `post_validation` or vault writer.
   - **Config block (`_native_outlook.config_decline(config)`, called by `cheap_admission` and by `native_config_outlook`):** `validators`, `quarantine`, a post-scan model; relationships; exactly one mask table and no other table (read from the config's table list); a `type: file` source in an admitted format; no table `transforms`; columns well-formed with unique names; no `vault: true` column.
   - **Source block (stays in `cheap_admission`):** resident sources are exactly `{table}`; the source is a resident `pa.Table`, not a `LazySource`; no repeated resident field name; config names equal resident names; `when_columns_admitted` (the `when:` verdict needs the resident schema, so `when:` is never decided in the config block); `source.validate(full=True)`.
   - Moved relative to today: `transforms`, the column well-formedness checks and the `vault: true` check now run before the three source checks that preceded them today (extra resident tables, `LazySource`, repeated resident names), and the `vault: true` check also moves ahead of the config-names-equal-resident-names check (`execution/_unified_slice_admission.py:261-323` today). The `when:` check records the code `when_native_rejection` returns, which after WHEN-READS-SOURCE is `when_predicate_not_native` or `when_predicate_outside_native_subset`, never `when_reads_masked_column`.
   - `resident_contract_admission` keeps its order: table checks (`execution/_unified_slice_admission.py:460-465`, empty or duplicate nodes), then the per-node loop (`:467`). This plan only makes the per-node loop visit nodes in canonical work order (`_runner.in_work_order`), so the column chosen is deterministic.
3. **Why a node has no binding (one source).** Today `binding is None` (`_unified_slice_admission.py:470`) carries no reason, and `PhysicalNode` (`execution/physical/_plan.py:177-193`) has no field for one. The reason already exists where `fallback_policy` is decided: `requirements_for` (`execution/native/_requirements.py`) calls `native_kernel_rejection` (`:180`) and `native_pool_rejection` (`:229`). It also turns a node non-native from `config_reason` (`_config_gate_rejection`, `execution/native/_requirements.py:496`, combined in `_fallback_policy` at `:569-587` and `requirements_for` at `:622-635`). This plan adds `rejection: RouteDeclineCode | None` to `NodeRequirements` (`execution/native/_requirements.py:249-262`). `requirements_for` sets it from all three sources, in this order: the kernel or pool reason (through `column_decline_code`, guarantee 4), then the config reason (through `ConfigRejection.code`, guarantee 4), then a capability-only refusal (`is_global` and the other `_fallback_policy` flags, also through `column_decline_code`). `rejection is None` exactly when `fallback_policy == "native"`; E14 asserts that equivalence over every strategy. The plan also adds `decline_code: str | None` to `PhysicalNode`, and `compile_native_plan` copies `rejection` onto the chunked lane's node so `execution/native/_dispatch.py:335-336` records `node.rejection` in place of the generic `FALLBACK_POLICY_NOT_NATIVE`. `_build_nodes` (`execution/physical/_compiler.py:306-361`) copies it. When `execution_binding_for_slice_node` (`execution/physical/_shadow_bindings.py:256-290`) returns `None` for its own reasons (strategy outside `SLICE_STRATEGIES`, `output_arrow_schema is None`), `_build_nodes` sets `slice_strategy_not_bound` or `slice_output_type_indeterminate`. Admission reads `node.decline_code`; it never recomputes a reason. Plain random `categorical` (`categorical_not_deterministic`) and `hash` with a rejected config are covered in E2.
4. The decline code for a column whose strategy has no native operator comes from one function, `column_decline_code`, used by `requirements_for` (so by the unified slice and the chunked lane). Kernel-less families get these new registered codes:
   - `kernel_less_whole_column`: `shuffle`, `geo_generalize`.
   - `kernel_less_expression`: `formula`, `derived`, `derived_aggregate`, `grouped_series`.
   - `kernel_less_multi_column`: `nested`, `joint_mask`.
   - `kernel_less_vault`: `tokenize`.
   - `kernel_less_per_row_faker`: a Faker provider that `classify_provider` marks not poolable, and composite bundles.
   - `no_native_operator`: any other strategy with no native operator (for example `bucketize`, `top_code`, `code_set`, `windowed_date`). These are candidates for later rows, not named exceptions.
   A poolable Faker provider outside the allowlist keeps `faker_provider_not_native`; `fpe` with `checksum` keeps `fpe_checksum_not_native`.
   **Config-rejection codes (one source).** The config-rejection functions (`categorical_config_rejection`, `bucket_perturb_config_rejection`, `date_shift_config_rejection`, `group_key_config_rejection`, `text_redact_config_rejection` and `text_mask_config_rejection` in `execution/native/_operator_config_rejections.py`; `hash_config_rejection`, `truncate_config_rejection` and `redact_config_rejection` in `execution/native/_requirements.py:412-495`) stop returning free strings. Each returns `ConfigRejection | None`. Preserve the entire legacy string at its decision source, including punctuation and Arrow type spelling. Only the enum member enters the record. Keep existing members: both hash prefixes (`hash_input_type_not_native`, `mixed_object_not_native`) select `HASH_CONFIG_REJECTED`; `group_key_group_by_type_not_native` selects `GROUP_KEY_SIBLING_TYPE_NOT_NATIVE`; date_shift and bucket_perturb non-string source prefixes select `SOURCE_TYPE_NOT_STRING`. Reuse those members for matching resident-type decisions. For other causes reuse a registered reason when present and add only missing members/catalog entries. Different legacy strings may therefore share a member.
   - Categorical: `prepare_categorical` returns `(artifact, None)` or `(None, RouteDeclineCode.<member>)`. The config, positional and out-of-core adapters use the same formatter for the categorical member and column when they need the legacy reason.
   - Truncate: in the route decline registry look up the caught `PlanCompileError.code` in the registry by the registered plan code (`TRUNCATE_LENGTH_INVALID`, `TRUNCATE_KEEP_INVALID`, `TRUNCATE_MASK_CHAR_INVALID`). The result is a route member. Preserve the original plan code in the legacy text. E14 compares the lookup keys against the registered codes actually raised by check_truncate_config. An unknown key fails closed.
   - Date shift: use closed key-to-member tables for `WINDOW_BOUND_KEYS` and the keys of `WINDOW_PROBLEMS` in `transforms/date_shift.py:28-31`. The bound helper and `shift_window_problem` branches select members by key. E14 checks exact key equality and exercises every entry.
   The family map is not a third free list. `KERNEL_LESS_FAMILY` maps strategy to a `RouteDeclineCode` member (not a string), and a sentry checks it against the two lists that already describe these strategies: every strategy whose capability row in `execution/native/_capabilities.py` has `is_global=True` (`:104`, `:131`) must map to `KERNEL_LESS_WHOLE_COLUMN` or `KERNEL_LESS_EXPRESSION`, and no strategy in `CHUNK_SAFE_STRATEGIES` (`execution/_chunked_fk_vocab.py:44`) may map to `KERNEL_LESS_WHOLE_COLUMN`. A disagreement fails the sentry.
5. `quality_metrics["unified_slice_decline"]` holds `{code, table, column, table_wide, strategy}` when the slice was offered and declined. `strategy` is the configured strategy name of `column`, or `null` for a table-wide decline. No value, expression, provider argument, type text or exception text.
6. `RouteSummary` gains two members:
   - `declines: tuple[RouteDecline, ...]`: per routed table, its first decline, from the unified-slice block or from the first `chunked_route.decline_records` entry. `RouteDecline` holds `table`, `column`, `strategy`, `code` and `summary` (the registry's fixed summary).
   - `executed_backends: tuple[str, ...]`: the sorted distinct `executed_backend` values over every lane column (unified-slice nodes and chunked columns), empty when no lane evidence exists.
7. A new public function `native_config_outlook(config) -> NativeConfigOutlook` answers, from config alone:
   - `decline`: a registered code or `None`. It is the first of: the config block of guarantee 2 (`config_decline`, the one function `cheap_admission` also calls), then the first per-node `requirements_for` rejection in canonical work order. After the config block passes, call `native_route_eligibility` for its typed per-table result. On validated configs it walks compiled mask nodes in canonical work order and reads `NodeRequirements.rejection` and the required kernels once. Use the same resolved decisions for the legacy string projection; preserve the existing capability-first diagnostic precedence where it differs from the typed verdict. Supply config-only source facts and an empty profile for the outlook; preserve a caller-supplied profile for the compatibility query. Keep malformed-column, missing-table, generation and composite-FK diagnostics and the legacy reason tuple/order at the compatibility boundary. Config-only callers must still receive a reason for a rejected config even when full compilation would refuse it. Both APIs consume the same node verdict for classifiable columns; E9 covers their overlap. It does not run the runtime prefix or the source block, so `when:` never causes an outlook decline (the `when:` verdict needs the resident schema; `when_native_rejection` returns `when_predicate_not_native` for `schema=None`, `execution/native/_when_admission.py:155`).
   - `native_strategies: frozenset[str]`: all keys of the engine operator registry (`execution/_operator_registry.py:305-306`), independent of the input config, including on decline. The CLI smoke fixture compares its actual column strategies with this public set.
   - `needs_companion`: true only when `decline is None` and some mask node's operator has a `required_kernel` in `OPERATORS`. A hash plus shuffle table therefore has `decline == kernel_less_whole_column` and `needs_companion is False`: the whole table runs on pandas on both lanes today (no per-column routing until PER-COLUMN-ROUTING), so a broken companion does not refuse it. This is today's CLI behavior for that job (`shuffle` is not in `_NATIVE_STRATEGIES`). A plain random `categorical` table gives `decline == categorical_not_deterministic` and `needs_companion is False`, which keeps what `CLI:tests/unit/test_native_gate.py:236-246` pins.
   - A multi-table config declines in the config block, so `needs_companion` is false for it, as the CLI's `static_native_eligibility` returns `False` for it today (`CLI:src/decoy/_native_gate.py:236-238`).
   - One deliberate verdict change: a single-table job with a native-candidate column and a `when:` column. Today the CLI calls it never eligible (`_has_when_gate`, `CLI:tests/unit/test_native_gate.py:264-267`). The engine admits `when:` columns on the unified slice since C8, so the old rule is stale. After this plan `needs_companion` is true for that job and a broken companion fails closed for it. C4 pins this and slice 2 lists the flipped test.
8. A5 (`execution/_unified_slice.py:370-372`, the `except Exception` that logs `_REROUTE_LOG` at `:75` and returns `None`).
   - **Scope of the try.** It opens at `:192` and covers every step of `_execute_admitted`: `build_live_physical_plan_inputs`, `compile_physical_plan`, the identity check, `resident_contract_admission`, activation, context, snapshot, `compute_when_masks`, the coordinator run, assembly, finalize and result construction. So it covers tables that are not admitted yet (compile and resident admission run inside it), not only admitted ones; `tests/physical/test_unified_slice_exception_boundary.py:195-209` pins all 13 stages. This plan keeps that scope and makes every way out of it named.
   - **Designed reroutes (today they depend on the catch-all).** Each becomes a coded decline at one named source. The source raises `SliceOracleReroute(code, column)`, a private `Exception` subclass (not a `DecoyError`) beside `RouteDeclineRecord` in `execution/native/_route_decline_codes.py`. It carries a `RouteDeclineCode` and an optional column, and no exception text. One `except SliceOracleReroute` handler in `_execute_admitted` builds the record, returns `SliceDeclined`, and the oracle runs the table and raises its own error, exactly as today. Each source raises after leaving the handling scope. In R1 the batch runner leaves the entire generator context manager before raising, so the original exception cannot become its context. Every source constructs `SliceOracleReroute`; the three construction sites inside `_execute_admitted` (R2 and R3 share one handler, R4, R6) capture the code in their narrow handler and raise it after that handler closes, and the outer handler catches it. The five sites form the ratchet allowlist `DESIGNED_SLICE_REROUTES` (a frozen tuple of `(code, module, function)` in `execution/_unified_slice.py`); it may shrink, and it grows only with a reviewed plan change plus an oracle-parity test:

     | # | Source today | What reaches the catch-all today | Source after this plan | Code (new, `reasons/route/_slice.py`) | Oracle-parity test (stays green, unchanged unless noted) |
     |---|---|---|---|---|---|
     | R1 | `operator_invariants_fail_loud`, `execution/physical/_shadow_operators.py:92-105` | oracle-equivalent `OverflowError`, pandas `OutOfBoundsDatetime`, or `GenerationError` with the registered `FLOAT_CANONICALIZATION_UNSUPPORTED` code | keep invariant handling first. For the listed generation code only, or either listed overflow class after explicitly excluding `DecoyError` and `pa.ArrowException`, suppress the original and set a flag on the state yielded by the context manager. Every other exception keeps its original path. In `run_shadow_batches` (`execution/physical/_shadow_batch_runner.py:204`), inspect the flag immediately after the with block, before consuming its outputs, and construct the reroute there | `slice_input_domain_error` | `tests/physical/test_shadow_date_shift.py:635-645` (`test_timedelta_overflow_fails_identically_on_both_arms`), amended to compare the message and any registered code |
     | R2 | fpe fail-closed, `execution/physical/_shadow_operators.py:413-418` (`fpe_fail_closed_error`) | `StrategyError` (strategy `fpe`, a per-row fpe code) | narrow `except StrategyError` around `ShadowCoordinator.run` in `_execute_admitted` (`:252-256`): strategy `fpe` or `text_mask` and code in `STRATEGY_FAIL_CLOSED_CODES` (defined beside `_ROW_ERROR_MESSAGES` in `execution/native/_crypto_reference.py:240` as its frozen key set, already including `fpe_unencryptable_domain`); any other `StrategyError` passes through | `slice_strategy_fail_closed` | `tests/physical/test_shadow_fpe.py:241-266` (`test_fail_closed_parity`), amended to compare `str(on) == str(off)` |
     | R3 | text_mask fail-closed, `execution/native/_kernels_scalar.py:368` (`text_mask_fail_closed_error`) | `StrategyError` (strategy `text_mask`, `fpe_unencryptable_domain`) | same handler as R2 | `slice_strategy_fail_closed` | new E12(c), a two-column text_mask table where both columns fail: lane-on and lane-off raise the same first column's error |
     | R4 | routed `format_error` row errors, `execution/_unified_slice_admission.py:141-145`; raised by `finalize_validators_and_quarantine` (`execution/_unified_slice.py:325-331`) | `RowErrorsFailedError` | narrow `except RowErrorsFailedError` around that one finalize call | `slice_routed_row_errors` | `tests/physical/test_shadow_date_shift.py:549-579`, `tests/physical/test_c8_iii_a_when_unified.py:136-165`, `tests/physical/test_unified_route_evidence.py:454-466` |
     | R5 | `compute_when_masks`, `execution/_unified_slice_when.py:73-98` | the `StrategyError` that `_eval_predicate` raises (`execution/_when_gate.py:350`, codes `when_outside_closed_grammar`, `numexpr_required`, `when_expression_error`, `when_expression_not_boolean`) | narrow `except StrategyError` around the `_eval_predicate` call only, those four codes; the row-count `UnifiedSliceInvariantError` stays outside the handler | `slice_when_mask_failed` | new E12(d): a predicate that raises `when_expression_error` on the resident frame; both arms raise the same class, code and message |
     | R6 | non-string Faker pool, `execution/_unified_slice.py:258-265` (`FAKER_POOL_NON_STRING_OUTPUT`) | already coded, not the catch-all | capture the code in the ShadowDifference handler and construct the R6 `SliceOracleReroute` after that handler closes; the outer handler records it | `faker_provider_output_not_string` (existing) | `tests/physical/test_unified_slice_faker.py:726-741` |

     `PoolBuildFailed` (`:364-369`) is not a reroute: it already raises the original after the handler, and stays as it is.
   - **What A5 changes (slice 1c only).** After the named handlers (`ShadowDifference` on the inner try, `UnifiedSliceInvariantError`, `PoolBuildFailed`, `SliceOracleReroute`), the last handler no longer returns `None`:
     - A `DecoyError` subclass that is not a designed reroute, and `MemoryError`, pass through unchanged: same object, class and code. The oracle does not run. Message parity with the oracle is not promised for these, because the lane and the oracle can visit columns in a different order. This is a documented known issue in `docs/execution-backends.md`, and the zero-count gate below proves no T3 or prod-sim job takes this path today.
     - Any other exception is wrapped. It raises `UnifiedSliceInvariantError` with code `unified_slice_unexpected_error`, raised after the `except` block closes (recurring defect 3: no `__context__`). The message holds the exception class name, the table name and the hint `rerun with --no-native to bypass the native lane`. Never the exception text. `--no-native` sets `unified_slice_enabled=False` (`CLI:src/decoy/_native_gate.py:529-535`), so the hint does bypass the lane. Because the try covers compile and resident admission, a foreign exception in those steps also fails the run; compile is pure and the config was validated before it, so such an exception is a defect.
     - The code is registered in `reasons/runtime/_part3.py` next to `UNIFIED_SLICE_INVARIANT_VIOLATION` (`:284`), under the same `_catalog.runtime("UnifiedSliceInvariantError")` declarer. The class keeps its class-level `code = reasons.runtime.UNIFIED_SLICE_INVARIANT_VIOLATION` (`execution/_unified_slice.py:95`); the A5 raise passes `code=reasons.runtime.UNIFIED_SLICE_UNEXPECTED_ERROR` to the `DecoyError` constructor, which sets the instance `.code` (the same way the coded `ShadowDifference` path sets its code today).
     - `_REROUTE_LOG` is deleted with the catch-all.
   - **Zero-count gate (merge condition for slice 1c).** Run on the slice-1b-ii merge head, where R1 to R6 already raise `SliceOracleReroute` and so no longer reach the catch-all:
     - T3 full suite with `--ignore` of every module in `FAULT_INJECTION_MODULES`, `--log-file=<run dir>/reroute.log` and `--log-file-level=WARNING`. Count the lines holding `unified_slice_unexpected_exception_reroute`. Then run the excluded modules on their own; they must pass, and their log lines are not counted.
     - `FAULT_INJECTION_MODULES` has one entry today: `tests/physical/test_unified_slice_exception_boundary.py`, which patches 13 stages to raise `RuntimeError` on purpose. Adding a module needs the Tech lead's sign-off and proof that it patches a lane function to raise. The list is written in the PR body, not in code.
     - The prod-sim corpus run on the same head, same count.
     - Both counts must be zero. A hit outside the list is either a designed reroute missing from the allowlist (add a source, a code and a parity test, in slice 1b) or a lane defect (fix it first). The PR body records both counts, the head SHA and the exclusion list.
   - **Choke point and guard.** The choke point is the handler list of `_execute_admitted` plus `DESIGNED_SLICE_REROUTES`. The guard is E13, an AST sentry (`tests/sentry/defects/test_slice_reroute_boundary.py`): every `except` in `_execute_admitted` names one of the allowed types, the generic handler holds no `return`, and the set of `SliceOracleReroute(...)` constructions across `src/` (resolved through imports, not text) equals `DESIGNED_SLICE_REROUTES`. Mutations: add `return None` to the generic handler (red); add `except ValueError: return None` (red); add a sixth construction site without an allowlist entry (red).
9. A6: the `try`/`except Exception` in `_post_scan_resident` (`execution/physical/_compiler.py:442-450`) is removed; the function returns `post_scan_resident_for(thaw_config(inputs.config))` directly. No exception is retained: `post_scan_resident_reason` (`config/_post_scan.py:225-234`) returns `None` for a config without a post-scan model and does not raise, and the config was validated before compile. Any exception now propagates with its own type.
10. CLI: the route label reads `executed_backends`; the run card and `--json` show the first decline; `static_native_eligibility`, `_NATIVE_STRATEGIES`, `_COMPANION_DEPENDENT_STRATEGIES` and `_has_when_gate` are deleted and `native_config_outlook` replaces them. `decoy explain native` (`CLI:src/decoy/cli/explain.py:322-370`) is rewritten to the new label words.
11. Output data is unchanged byte for byte on every route.

Non-goals: SEAM-EXPLAIN (a physical plan for every job); the audit's C4, C5 and E3 items; per-column routing (separate plan, `2026-11-22-per-column-routing.md`, which builds on this one); a decline list with every column (only the first per table; the full list is SEAM-EXPLAIN); changing any admit or decline outcome, except A5; reason codes for the FK, sequential and out-of-core routes (they already record `route_reason`); the companion install message (NATIVE-MISSING-WARN).

## 4. Enumerations

### Exit paths

- Designed reroutes R1 to R6 (guarantee 8): a coded decline is recorded and the oracle runs, then fails or succeeds as today. The user-visible error class, code and message are the oracle's, as today (E12).
- A5, foreign exception (slice 1c): `UnifiedSliceInvariantError(code=unified_slice_unexpected_error)`, a runtime failure (exit 3 on the CLI, as for the other invariant errors). Today this case reruns on pandas.
- A5, a `DecoyError` subclass that is not a designed reroute, or `MemoryError` (slice 1c): raised unchanged, with its own class, code and exit. Today it is swallowed and the oracle reruns. The zero-count gate shows no T3 or prod-sim job reaches this path.
- Every other exit is unchanged. A decline still runs the table on the pandas oracle, which fails or succeeds as today.

### Routes

- Unified slice offered and admitted: no decline; node evidence as today.
- Unified slice offered and declined in `cheap_admission`: decline recorded; oracle runs.
- Declined in `resident_contract_admission` or by the `inputs.caller_sources` identity check (`_unified_slice.py:224`): decline recorded; oracle runs. The identity miss gets code `slice_source_identity_changed`.
- Declined because `declared_route_guard` refused (`_unified_slice.py:408`): today noted under `execution.declared_route_refusals`; this plan also records the same registered code as the slice decline, so `route_summary` reads one source.
- Chunked lane (auto-chunk, single table and multi-table split, and the mixed route's mask tables): `declines` reads `decline_records`; `_route_summary._units` already walks all three shapes.
- `--chunked` CLI runs (no `ExecutionResult`): label unchanged. Since CLI PR 399 it reads the engine's `NativeRouteEvidence` (`CLI:src/decoy/_native_gate.py:427-443`, `_chunked_route_label`) and prints `chunked stream (native)`, `chunked stream (mixed)` or `chunked stream (pandas)`; this plan does not touch that branch.

### FK shapes

N/A: an FK job never reaches either lane; `fk_relationship` is already the chunked lane's table-wide code, and the unified slice records it the same way when `profile.relationships` is set.

### Fields

- `quality_metrics["unified_slice_decline"]` (new key).
- `RouteSummary.declines`, `RouteSummary.executed_backends` (new members), `RouteDecline` (new type, exported beside `RouteSummary`).
- `NativeConfigOutlook` (new type) and `native_config_outlook` (new function).
- CLI `decoy run --json` `native_route.decline` (new optional member) and the label strings.

### Output surfaces

- `quality_metrics["unified_slice_decline"]`, written by `execution/_pipeline_full_frame.py:171-177`.
- `RouteSummary`, built in `execution/pipeline/_route_summary.py:60`.
- The CLI run card fact `Route` at `CLI:src/decoy/cli/run/_render.py:177`, and `decoy run --json` `native_route`.
- `decoy validate` preflight line `native.eligibility` at `CLI:src/decoy/cli/preflight.py:561`.
- Output data: none (unchanged).

## 5. Slices and size

### Slice 1: engine (four PRs on one row)

Slice 1 is split so the behavior change (A5) lands alone, after the evidence that makes it safe. Each PR is cut from the main that holds the one before it. PR 812 (EXPECT-OFF-ROUTE S2) rebases after 1b-ii, because it shares `_unified_slice_admission.py` and the exception-boundary test file.

#### Slice 1a: A1 and A6 (routing truth in the compiler)

| File | Lines now | Change | Expected after |
|---|---|---|---|
| `execution/_mixed_static.py`, `execution/_pipeline_context.py`, `execution/_pipeline_routing_signals.py` | n/a | A1: the existing mixed admission and a single special-route-flags producer supply `mixed_admitted`, `vault_ooc_safe` and `validators_ooc_safe` to production routing and physical capture; no second derivation | about +35 total |
| `execution/physical/_inputs.py`, `execution/physical/_snapshot.py`, `execution/physical/_live_inputs.py`, `execution/physical/_compiler.py` | n/a, 450 | A1: freeze the three producer results; pass them to `decide_execution_route`; represent a mixed physical plan as its synthesis stage plus `DriverId.CHUNKED` mask tables. A6: remove the broad catch in `_post_scan_resident` | about +35 total; `_compiler.py` about 450 after A6's -4 |

Tests: AT-A1.1 to AT-A1.3, E7. Size: about 75 source lines, about 90 test lines. No public name, no evidence key. Release note: none (doc truth only).

#### Slice 1b-i: codes, ConfigRejection and all callers

| File | Lines now | Change | Expected after |
|---|---|---|---|
| `reasons/route/_slice.py` (new) | 0 | about 60 codes: the 5 family codes and `no_native_operator`; config codes for distinct causes without a registered member (guarantee 4); the cheap-stage codes with no existing equal; `slice_resident_type_not_admitted`, `slice_namespace_not_utf8`, `slice_operator_obligation_not_routed`, `slice_source_identity_changed`, `slice_strategy_not_bound`, `slice_output_type_indeterminate`; the four new designed-reroute codes `slice_input_domain_error`, `slice_strategy_fail_closed`, `slice_routed_row_errors` and `slice_when_mask_failed` (R6 reuses the existing `faker_provider_output_not_string`) | about 260 (a catalog file; under the 600 aim) |
| `reasons/route/__init__.py` | 9 | one star import | 10 |
| `execution/native/_route_decline_codes.py` | 124 | new enum members and the unlocated `ConfigRejection`; `column_decline_code(strategy, *, provider_class)`; `KERNEL_LESS_FAMILY: Mapping[str, RouteDeclineCode]` beside the enum it uses, so the operator registry stays a stdlib-and-pyarrow leaf | about 240 |
| `execution/native/_operator_config_rejections.py` | 324 | six gates return a typed rejection or None; adapt the categorical member, and select bound/problem date_shift members from the closed tables | about 330 |
| `execution/native/_requirements.py` | 655 (ceiling 677) | `NodeRequirements.rejection` from kernel, pool and config reasons; `hash`, `truncate` and `redact` gates return an optional ConfigRejection. The nine branches of _config_gate_rejection forward that type to requirements_for, which reads .code and .reason | at most 677 (net about +10; the builder trims docstrings if needed, the ceiling is not raised) |
| `execution/native/_plan.py:321-368` | existing | All eight calls in the eligibility config dispatcher (hash, truncate, redact, text_redact, categorical, bucket_perturb, date_shift, group_key): forward the typed result and select .reason once at the legacy string boundary. Attach requirements.rejection to the native plan node. | within current ceiling |
| `execution/native/_categorical_prepared.py:34`, `execution/out_of_core/_categorical_native.py:68` | existing | Prepare the member at the failed check. Positional and out-of-core string adapters render its legacy reason with the same categorical formatter. In prepare_chunked_categoricals and the physical binding (execution/physical/_shadow_bindings.py:358) discard the unused reason without storing a member/string union. | small adapter edits |
| `execution/native/_chunked_schema_rule.py` | existing | text_redact (109), text_mask (134), date_shift (187), group_key (234): keep all four presence-only gates as explicit None checks on the typed verdict. | near current |
| `execution/_chunked_bucket_perturb.py:256` | existing | bucket_perturb: test for None; no text leaves this predicate. | near current |
| `execution/_sequential_native_ops.py:399`, `execution/_sequential_native_ops.py:465`, `execution/_sequential_native_text_mask.py:60` | existing | date_shift returns .reason or None. For text_redact and text_mask return .reason on a config refusal, otherwise call the source-type string helper. | small adapter edits |
| `execution/native/_real_type_admission.py:160` | existing | hash calls coded(rejection.reason, rejection.code, table, column). Group-key and string-source gates retain their matching canonical members. | near current |
| `execution/out_of_core/_bucket_native.py:63` | existing | Delete rejection.split(":", 1). Branch on rejection.code: SOURCE_TYPE_NOT_STRING returns .reason unchanged; other bucket members use .code.value as the existing config-declined suffix. | near current |
| `execution/out_of_core/_text_mask_native.py:92`, `execution/out_of_core/_text_redact_native.py:62` | existing | On config refusal return (None, rejection.reason) immediately; only on admission call string_source_type_rejection. Never combine the two return types with `or`. | small adapter edits |

Direct test callers in 1b-i follow the same boundary. Preserve every legacy string assertion on .reason, assert the enum separately and retain existing None assertions. Exercise the categorical member directly in artifact tests:

| Test callers | Coverage |
|---|---|
| `tests/native/test_bucket_perturb_format_gate.py`, `tests/native/test_c6c_i_text_redact_kernel.py`, `tests/native/test_unconfigured_passthrough.py` | Bucket format, text_redact and hash legacy reasons |
| `tests/physical/test_c6b_i_text_mask_unified.py`, `tests/physical/test_c8_iii_a_when_unified.py`, `tests/physical/test_unified_slice_input_formats.py` | Mask, bucket and resident-versus-profile decisions |
| `tests/native/test_chunked_nondet_categorical_admission.py`, `tests/unit/execution/test_c1b_i_route_regression.py`, `tests/unit/execution/test_categorical_weight_admission_routes.py`, `tests/unit/transforms/test_date_shift_window.py` | Categorical preparation and date-window gates |

1b-i includes E10, the producer and consumer checks in E14, the registry and QA checklist updates for its codes. Estimate 300 source and 240 test lines. The requirements dispatcher (execution/native/_requirements.py:524-558) forwards all nine typed results to requirements_for. Pass .reason or None to the existing fallback-policy interface and .code to NodeRequirements.rejection.

#### Slice 1b-ii: admission records, outlook, route summary and designed reroutes

| File | Lines now | Change | Expected after |
|---|---|---|---|
| `execution/native/_plan.py` | existing | Build native_config_outlook on native_route_eligibility: extend its internal NativeEligibility result with the first typed node rejection and whether a node requires a kernel. Project those fields into the public outlook after config_decline passes. Keep the existing accepted/rejections contract for legacy callers. | within current ceiling |
| `execution/native/_route_decline_codes.py`, `execution/native/_crypto_reference.py` | existing | Add SliceOracleReroute and expose STRATEGY_FAIL_CLOSED_CODES from the crypto message registry. | small additions |
| `execution/native/_dispatch.py` | 683 (ceiling 688) | `:335-336` and `:345-346` record `node.rejection` (through `column_decline_code` for a strategy with no operator) | at most 688 |
| `execution/physical/_plan.py`, `execution/physical/_compiler.py` | 239, about 450 | `PhysicalNode.decline_code`; `_build_nodes` copies it | +4, +8 |
| `execution/physical/_shadow_operators.py` | n/a | R1: yield the suppression flag for the closed domain cases in guarantee 8 | +8 |
| `execution/physical/_shadow_batch_runner.py` | existing | Raise R1 after leaving the with block. | +3 |
| `execution/_unified_slice_admission.py` | 559 | each `return None` becomes a coded record; the config block moves out (guarantee 2 order); column loop in work order | about 540 |
| `execution/pipeline/_native_outlook.py` (new) | 0 | `config_decline`, `NativeConfigOutlook`, `native_config_outlook` | about 140 |
| `execution/_unified_slice.py` | 473 | returns `ExecutionResult \| SliceDeclined \| None`; one `except SliceOracleReroute` handler; R2 and R3 handler around the coordinator run; R4 handler around finalize; R6 records its code; `DESIGNED_SLICE_REROUTES`; D9 docstring (`:66-71`) amended. The catch-all is unchanged in 1b (it still logs and returns no record) | about 505 |
| `execution/_unified_slice_when.py` | 98 | `when_columns_admitted` returns the first record or `None`; R5 handler around `_eval_predicate` | about 112 |
| `execution/_pipeline_full_frame.py` | 333 | stamps `unified_slice_decline` on the oracle result | about 345 |
| `execution/pipeline/_route_summary.py` | 220 | `RouteDecline`, `declines`, `executed_backends` | about 290 |
| `execution/pipeline/__init__.py`, root `__init__.py` | 51, n/a | export `RouteDecline`, `NativeConfigOutlook`, `native_config_outlook` | +6 |

Tests changed in 1b-ii (each listed so the gate can tell a planned change from a weakened test):

| Test | Change | Why |
|---|---|---|
| `tests/physical/test_c8_ii_unified_when.py:111-119` `declined()` | strip exactly `unified_slice_decline` from `on.quality_metrics` before the equality, and assert that key is present on `on` with a registered code; it stays absent on `off` | lane-on declined runs now carry the key; lane-off runs are "not offered" and never do |
| `tests/physical/test_unified_slice_parity.py:104-114`, `tests/physical/test_unified_slice_input_formats.py:195-212`, `tests/physical/test_unified_slice_isolated_worker.py:168-173` | unchanged; each also asserts `unified_slice_decline` is absent on both arms | admitted runs record no decline, so the existing equality after stripping `unified_slice_activation` still holds |
| `tests/physical/test_shadow_date_shift.py:1093-1108` `test_input_domain_errors_pass_through_unconverted` | exercise the actual batch-runner boundary: overflow, OutOfBoundsDatetime and the listed GenerationError produce the coded reroute with __context__ and __cause__ both None. Plain ValueError, KeyError and unlisted GenerationError pass through R1 as the same object. Keep the invariant-code cases | R1 moves the reroute to its source |
| `tests/physical/test_shadow_date_shift.py:635-645`, `tests/physical/test_shadow_fpe.py:241-266` | amended: also assert `getattr(on, "code", None) == getattr(off, "code", None)` and `str(on) == str(off)` | turns "same type" into full oracle parity for R1 and R2 |
| `tests/physical/test_unified_slice_exception_boundary.py:212-245` | unchanged in 1b | the catch-all still reroutes in 1b and records nothing |
| any other lane-on versus lane-off exact `quality_metrics` comparison on a declined run that turns red in 1b | the same strip-and-assert edit as `declined()`, listed by node id in the PR body | the only allowed difference is the new key, with a registered code |

Tests in 1b-ii: E1 to E5, E8, E9, E11, E12, cross-lane E14 and the allowlist half of E13. Estimate 390 source and 570 test lines. New public names: `RouteDecline`, `NativeConfigOutlook`, `native_config_outlook`. New evidence key: `unified_slice_decline`. Also: a changelog fragment, a `docs/compatibility-contract.md` entry, a `docs/execution-backends.md` section "Why a table did not take the native lane" listing the family and config codes, the `docs/qa/` checklist rows for the new codes (the QA sentry reads reason codes), the public census and signature snapshots (`tests/sentry/release/`), and the module-size census if a pin moves (it may only move down).

#### Slice 1c: A5 alone

| File | Lines now | Change | Expected after |
|---|---|---|---|
| `reasons/runtime/_part3.py` | n/a | `UNIFIED_SLICE_UNEXPECTED_ERROR` beside `UNIFIED_SLICE_INVARIANT_VIOLATION` (`:284`) | +3 |
| `execution/_unified_slice.py` | about 505 | remove None from _execute_admitted’s return type when the catch-all return disappears; the generic handler passes `DecoyError` and `MemoryError` through and wraps anything else (guarantee 8); `_REROUTE_LOG` deleted | about 510 |
| `docs/execution-backends.md` | n/a | the known issue for undesigned `DecoyError` message parity | +6 |

Tests changed in 1c:

| Test | Change | Why |
|---|---|---|
| `tests/physical/test_unified_slice_exception_boundary.py:212-245` `test_unexpected_exception_reroutes_to_legacy` (13 stages) | inverted, renamed `test_unexpected_exception_fails_closed`: each stage raises `UnifiedSliceInvariantError` with code `unified_slice_unexpected_error`, the oracle is not called (spy), `__cause__` and `__context__` are `None`, the message holds `RuntimeError`, the table name and `--no-native` but not `injected fault` | A5 is the intended behavior change |
| `tests/physical/test_unified_slice_faker.py:741` | the assertion on `unified_slice_unexpected_exception_reroute` is replaced by an assertion that `unified_slice_decline.code == faker_provider_output_not_string` | the log line no longer exists |

Tests added in 1c: E6 and the handler half of E13; E12 reruns on the 1c head. Size: about 30 source lines, about 140 test lines. Merge condition: the zero-count gate in guarantee 8, recorded in the PR body. Changelog: the A5 `Breaking:` line (section 10).

Totals over 1a to 1c: about 795 source lines, about 1,040 test lines.

### Slice 2: CLI (one PR, pins the first engine tag after 1c, after CLI PR 412 merges)

**Superseded by Revision 4 (2026-12-02) at the end of this plan.** Read that section first. It splits this slice into 2-cli-a (label and decline, buildable after the next engine release) and 2-cli-b (the outlook and the J3 removal, waits on an engine slice that is not built). Where this section and Revision 4 differ, Revision 4 wins.

Pin the first engine tag after 1c that contains its merge head. Record the exact tag in the CLI PR and lock. The CLI pins 0.28.3 today; CLI PR 408 moves it to 0.28.4, and slice 2 moves it from whichever of the two is on main.

| File | Lines now | Change |
|---|---|---|
| `CLI:src/decoy/_native_gate.py` | 551 | delete `static_native_eligibility` (92 lines), `_NATIVE_STRATEGIES`, `_COMPANION_DEPENDENT_STRATEGIES`, `_NATIVE_SOURCE_FORMATS`, `_has_when_gate`; `pre_execution_gate` scopes on `native_config_outlook`; `classify_route` reads `executed_backends`; `RouteClassification` gains `decline` (about 440 after) |
| `CLI:src/decoy/cli/preflight.py` (after PR 412, the package module that holds `native.eligibility`) | 839 today | the `native.eligibility` line reads the outlook and names its code; the file does not grow |
| `CLI:src/decoy/cli/run/_render.py` | 239 | one card fact `Declined`; `native_route.decline` in JSON (about 255 after) |
| `CLI:src/decoy/cli/explain.py` | 784 (over cap) | `explain native` topic (`:322-370`): the route list uses the new label words, adds the mixed row and the `Declined:` line; net zero or fewer lines |
| `CLI:tests/unit/test_native_gate.py` | n/a | the `static_native_eligibility` cases (`:82-346`) are rewritten against `native_config_outlook` (same configs, same expected verdicts; `:236-246` random categorical keeps `needs_companion is False`), with one listed flip: `test_when_gate_not_eligible` (`:264-267`) becomes `test_when_gate_needs_companion` (`needs_companion is True`, guarantee 7); the `_NATIVE_STRATEGIES` mutation test (`:122-138`) is deleted (the set is gone; the engine sentry E10 replaces it) |
| `CLI:tests/e2e/test_source_format_dispatch.py` | n/a | `:423-438` rewritten to `native_config_outlook(...).decline` (format accepted gives `None`; `xlsx` and a missing format give the engine code) |
| `CLI:tests/unit/test_release_smoke_workflow.py` | n/a | `:258-261` asserts `native_config_outlook(smoke).decline is None and needs_companion` through the public `decoy_engine` import. Keep the independent equality: the set of strategies in the actual smoke YAML equals outlook.native_strategies |
| `CLI:packaging_tools/smoke/native.yaml`, `CLI:packaging_tools/smoke_install.py` | existing | Add admitted columns and matching synthetic CSV fields for all five missing registry entries: faker (allowlisted string pool), date_shift (explicit format), fpe (valid domain), text_mask and text_redact. Run the installed native smoke with the existing route and output assertions. | fixture and row/header edits |
| `CLI:tests/e2e/test_preflight_native.py`, `CLI:tests/e2e/test_run_native.py:306`, `:321` | n/a | docstring references updated; assertions unchanged |
| `CLI:pyproject.toml`, lock, engine repin checklist files | | pin to the engine release |

Label rule (one function, `classify_route`). Precedence, top to bottom:

1. `--chunked` runs: `_chunked_route_label` (`CLI:src/decoy/_native_gate.py:463-468`), unchanged.
2. A job with a generate table: `execution_mode` or `n/a (not a unified-slice candidate)` (`:475-477`), unchanged.
3. `execution_mode` set and not `full_frame` (out-of-core, sequential, FK and the other non-full-frame modes): the mode name (`:479-480`), unchanged.
4. Only `full_frame` and `auto_chunk` runs reach the table below, which replaces `:482-497` and the unified-slice node branch after it. It reads `RouteSummary.executed_backends`.

So an out-of-core run that ran native fpe keeps its `out_of_core` label, and `python_scalar` and `inherited` (emitted only by the sequential and out-of-core paths) cannot reach the table through rows 2 and 3. The last row keeps a rule for them anyway, so a backend added later never crashes the label.


| Executed backends | Label | `state` |
|---|---|---|
| contains `rust_companion` or `rust_pool_select`, and no Python backend | `native (compiled kernel)` | `native` |
| only `arrow_python` | `native lane (Arrow, no compiled kernel)` | `unified_slice` |
| only `pandas_oracle` | `pandas (streamed lane)` on auto-chunk, `pandas (legacy adapter)` otherwise | `pandas` |
| a compiled or Arrow backend and a Python one (`pandas_oracle` or `python_pandas`) | `mixed (native and Python columns)` | `native` when a compiled backend ran, else `unified_slice` |
| no lane evidence | `pandas (legacy adapter)` | `pandas` |
| any other value (`python_scalar`, `inherited`, or a backend added later) | `mixed (native and Python columns)` when a native backend is also present, else `pandas (legacy adapter)`; unknown names are treated as Python | as the matching row |

The mixed row occurs today: a multi-table auto-chunk split with one native table and one oracle table gives `("pandas_oracle", "rust_companion")` (`execution/pipeline/_route_summary.py:99-117` walks every dispatched table). PER-COLUMN-ROUTING adds a second way to reach it (Python columns inside one lane table). `post_run_verify` is unchanged: `--native` still needs `state == "native"`.

Card line, when `declines` is non-empty: `Declined: <table>.<column> (<strategy>): <summary> [<code>]`, or `Declined: <table>: <summary> [<code>]` for a table-wide decline, plus `(+N more tables)` when several tables declined. JSON: `native_route.decline = {table, column, strategy, code, summary}` for the first one.

Size target: about 130 source lines removed net, about 250 test lines.

## 6. Placement

| New file | Directory | CODEMAP row | Sits beside |
|---|---|---|---|
| `_slice.py` | `src/decoy_engine/reasons/route/` | "Reason codes": one catalog package per namespace | `_f06.py`, `_sink.py` |
| `_native_outlook.py` | `src/decoy_engine/execution/pipeline/` | "Pipeline spine and routes": new route modules go in `execution/pipeline/` (`execution/` is frozen at 103 direct modules; `pipeline/` has 18) | `_route_summary.py`, `_native_notice.py` |
| `test_slice_declines.py` | `tests/unit/execution/pipeline/` | engine execution tests, existing subpackage (flat `tests/unit/execution/` already has 280 entries) | `test_native_fallback_notice.py` |
| `test_route_summary_declines.py` | `tests/unit/execution/pipeline/` | same | same |
| `test_kernel_less_families.py` | `tests/sentry/defects/` | "Sentry test": recurring-defect class rules | existing choke-point sentries |
| `test_slice_reroute_boundary.py` | `tests/sentry/defects/` | same | same |
| `test_config_rejection_codes.py` | `tests/sentry/defects/` | same | same |
| `test_designed_reroute_parity.py` (E12) | `tests/physical/` | unified-slice parity tests | `test_unified_slice_exception_boundary.py` |
| `test_route_label_truth.py` | `CLI:tests/unit/` | CLI unit tests | `test_native_gate.py` |

`_native_outlook.py` must be added to `GUARDED_MODULES` in `tests/sentry/test_physical_seam_disconnection.py` (routing code, no `execution.physical` import), as `_route_summary.py` is. No package passes its fan-out cap: `reasons/route/` and `execution/pipeline/` both have room.

## 7. Design notes

- Principles: one place per fact. The family map lives once beside `RouteDeclineCode`, cross-checked against the capability table; the code choice for a column lives once in `column_decline_code`; the config-only admission rules live once in `_native_outlook.config_decline`, called by `cheap_admission` and by `native_config_outlook` (and so by the CLI); each config-rejection reason has one enum member, returned by the function that decides it. Each removes a real copy: J3 is a copy today, and the chunked lane and the slice would otherwise grow two family tables.
- Pattern: Gluten fallback reasons per plan node (section 2).
- Typed results over `None`: each admission stage returns `T | RouteDeclineRecord`. No flag argument.
- Choke point: `RouteDeclineRecord.code` is a `RouteDeclineCode` member, and every member's value is a registered `reasons.route` code. The guard is the existing reason-registry sentry plus a new test that every `RouteDeclineCode` value is registered. Mutation: add a member with an unregistered string (guard red).
- E14 in `tests/sentry/defects/test_config_rejection_codes.py` walks all nine producers plus `prepare_categorical` and `_date_shift_bound_rejection`. Resolve imports, aliases, assignments, tuple elements and forwarded helper results by qualified identity. Verify every refusal originates at a member, a checked registry/table lookup or a checked producer, and every legacy string projection uses .reason. Its guard `test_no_rejection_prefix_split_in_src` walks all of `src/` for colon splits on a rejection or its projected reason, including aliases, positional/keyword separators and optional maxsplit. Ordinary strings outside that flow do not trigger the guard. Seed the old `rejection.reason.split(":", 1)[0]` in the bucket adapter and a raw f-string in the bound helper: each must make E14 red; a correct delegated member or unrelated split stays green.
- Choke point for designed reroutes (H1): `DESIGNED_SLICE_REROUTES` plus the handler list of `_execute_admitted`. Guard: E13 (guarantee 8). Before trusting the walk, the builder seeds one bypass in a scratch copy and shows the count rises (cross-cutting-concerns: "prove the walk sees a bypass").
- Sameness questions. Does this do what another module already does differently? The chunked lane already codes its declines (OBS-2b); this plan feeds both lanes from `NodeRequirements.rejection` instead of adding a second decline table. Could it live in one place? Yes, and it does: one enum, one registry, one rejection field, one config block, one reroute allowlist.
- Coverage guard for families: `tests/sentry/defects/test_kernel_less_families.py` asserts every mask strategy in `execution._strategies.SCALAR_HANDLERS` (and the composite strategies) is a key of `OPERATORS`, a key of `KERNEL_LESS_FAMILY`, or in the test's explicit `NO_NATIVE_OPERATOR` set, and checks `KERNEL_LESS_FAMILY` against `is_global` and `CHUNK_SAFE_STRATEGIES` (guarantee 4). A new strategy cannot ship without a decline name. Mutation: drop `shuffle` from `KERNEL_LESS_FAMILY` (guard red).

## 8. Class table

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | decline block, `RouteDecline`, card line, JSON, A5 message | record holds code and schema identifiers only; `summary` comes from the registry; `ConfigRejection.reason` never enters a record; no exception text (A5 message has class name and table only) | E8 | put the exception message in the A5 error (E8 red) |
| 2 | Cleanup missing on an exit path | A5 raise; designed reroutes | the lane writes nothing before the coordinator returns; publication is owned by the caller; a `SliceOracleReroute` leaves no partial output because the oracle rebuilds the table | E6, E12 | n/a |
| 3 | State and concurrency | none | N/A: pure functions, no shared state, no context var | n/a | n/a |
| 4 | Route parity and silent fallback | both lanes, A5, A6, designed reroutes | every decline returns a registered record; designed reroutes are coded at their source and keep the oracle's error; A5 no longer reruns | E1, E2, E6, E12, E13 | restore `except Exception: return None` in `_post_scan_resident` (E7 red); wrap `DecoyError` too (E6(b) red); return a decline without a code (E1 red); `return None` in the generic handler (E13 red) |
| 5 | Referential integrity | none | N/A: no keys touched | n/a | n/a |
| 6 | Untrusted producer | `quality_metrics` read by `route_summary` | `route_summary` skips malformed entries (existing `_block`, `_text_or_none`) | E4(d) | read `code` without a type check (E4 red) |
| 7 | Check then use | slice identity check | unchanged identity check, now coded | E2 | n/a |
| 8 | Weak tests | label tests that only check `state`; parity helpers | assert the label string and the executed backends; the declined-run helpers assert the decline key and code instead of dropping it silently | C1, C8, E11 | label from `native_executed` again (C1 red); strip `unified_slice_decline` without asserting its code (E11 red) |
| 9 | Refactor drift | config block moved to `config_decline`; reasons moved to `NodeRequirements`; config rejections moved to `ConfigRejection` | `cheap_admission` calls `config_decline`; admission reads `node.decline_code`; rejection functions return typed decisions carrying enum members | E9, E2 spy, E14 | inline a changed copy in `cheap_admission` (E9 red); recompute the reason in admission (E2 spy red); return a bare string (E14 red) |
| 10 | Frozen contract drift | `RouteSummary`, `--json` `native_route`, card | additive members; compatibility contract and frozen-shape snapshot updated | E10, C6 | rename `declines` (census sentry red) |

Catalog mapping (L5). The same change, mapped by name to the 11 classes of `/home/cam/dev-rules/catalogs/recurring-defects.md` (ids K1 to K11 so they do not clash with the plan classes above):

| # | Catalog class | Applies here | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| K1 | Anchored validation | no | no regex validation is added | n/a | n/a |
| K2 | Strict wire and stored types | `RouteDecline`, `NativeConfigOutlook`, `ConfigRejection`, the `unified_slice_decline` block | frozen dataclasses; `code` is a `RouteDeclineCode` member; the block's keys are exactly five | E8, E14 | return a `str` from a config-rejection function (E14 red) |
| K3 | No exception context | A5 raise; every `SliceOracleReroute` source | raise after leaving the handler, including the entire with block for R1; the reroute never escapes `_execute_admitted` | E6(a), E12 | raise inside the handler (E6(a) red: `__context__` set) |
| K4 | Versioned read models | `route_summary` reading `quality_metrics` from older engines | missing keys give empty tuples; malformed entries are skipped | E4(d) | read `code` without a type check (E4(d) red) |
| K5 | Normalized guard scanners | E7, E13, E14 | AST walks with import resolution, never text matching | E7, E13, E14 seeded-bypass check | rename the handler variable or alias the import (walk still finds it) |
| K6 | No reaching into private modules | CLI tests and code | the CLI imports only `decoy_engine` public names (`native_config_outlook`, `route_summary`); the smoke test no longer reads `_operator_registry` | C4, the CLI private-import sentry | import `decoy_engine.execution._operator_registry` in a CLI test (sentry red) |
| K7 | No hidden CI failures | A5 merge gate; the new sentries | the zero-count gate has a defined command, exclusion list and recorded counts; every new sentry is registered in `scripts/dev/sentry_registry.toml` | guarantee 8, E10, E13, E14 | drop a sentry from the registry (registry check red) |
| K8 | One trust class per entry point | no | no new entry point takes mixed-trust input | n/a | n/a |
| K9 | Mutations on the final head | every mutation in this plan | rerun on each slice's final head, recorded in the PR body | PR bodies | n/a |
| K10 | Allowlisted helpers are still checked | `_native_outlook.py` in `GUARDED_MODULES`; `FAULT_INJECTION_MODULES`; `DESIGNED_SLICE_REROUTES` | each allowlisted item still runs its own checks: the outlook stays under the seam-disconnection sentry, the excluded test module still runs and passes, each allowlisted reroute has a parity test | E12, E13, `tests/sentry/test_physical_seam_disconnection.py` | add a reroute to the allowlist without a parity test (E13 red: every entry maps to a named test) |
| K11 | No raised caps | `_requirements.py` (ceiling 677), `_dispatch.py` (ceiling 688), CLI `preflight.py` and `explain.py` | ceilings are held; the census may only move down | `tests/sentry/test_module_size.py`, CLI size census | raise a ceiling (census red) |

## 9. Acceptance tests

Each fails before the change unless marked control.

Engine (slices 1a to 1c; a test names its slice where it is outside 1b-ii):

- **E1 cheap-stage codes.** Parametrized over one-table configs, each with one decline cause: validators, quarantine, a post-scan model, fidelity report, post-validation, a vault writer, a `vault: true` column, table `transforms`, a non-file source, an extra resident table, an undeclared source column, a duplicate field name, a `LazySource`, a `when:` the chunked verdict refuses (two cases: a strategy outside `ADMITTED_WHEN_STRATEGIES`, giving `when_predicate_not_native`, and a predicate outside the native subset, giving `when_predicate_outside_native_subset`), a malformed Arrow table. A control case: a `when:` that reads a column another node masks is admitted (no decline record), and no record in the whole E1 to E5 suite carries `when_reads_masked_column`. Each returns a record with the expected registered code and `table_wide=True`, except the `vault: true` column and the `when:` column, which name their column. Fail-before: `None`. Order cases (guarantee 2): a job with a `vault: true` column and a repeated resident field name records the `vault: true` code (config block first; today it would record the repeated-name decline); a job with table `transforms` and an extra resident table records the `transforms` code. Slice 1b-ii.
- **E2 resident-stage codes.** 2,000-row tables, one declining column each, the rest `hash in ns`: `faker(person_email)` gives `faker_provider_not_native`; `faker(address_full)` gives `kernel_less_per_row_faker`; `shuffle` gives `kernel_less_whole_column`; `formula` gives `kernel_less_expression`; `fpe(..., checksum: npi)` gives `fpe_checksum_not_native`; `bucketize` gives `no_native_operator`; a float64 hash input refused by hash_config_rejection gives `hash_config_rejected`; a float64 passthrough column outside its admitted resident domain still gives `slice_resident_type_not_admitted`; a plain random `categorical` (no `deterministic`) gives `categorical_not_deterministic`; a bound hash column whose namespace fails UTF-8 encoding in resident admission gives `slice_namespace_not_utf8`; a `date_shift` column with no namespace gives `date_shift_requires_namespace` and a `bucket_perturb` column with an unsupported bucket gives `bucket_perturb_unsupported_bucket` (config-rejection codes, guarantee 4), on both the unified slice and, at 120,000 rows, in `chunked_route.decline_records` with the legacy `reroute_reason` string unchanged. A spy proves admission does not call `native_kernel_rejection` itself. Each names the column and strategy in `quality_metrics["unified_slice_decline"]`. Fail-before: no key.
- **E3 first column.** Columns `b: shuffle` and `a: faker(address_full)` (both decline): the record names the first in work order. Run twice with the column list reversed in config: same record.
- **E4 route summary.** (a) The E2 runs give `declines == (RouteDecline(table, column, strategy, code, summary),)` with `summary` equal to the registry summary for `code`. (b) A 120,000-row CSV with `faker(person_email)` on the chunked lane gives the decline from `decline_records`, with the strategy read from `chunked_route.columns`. (c) A multi-table split with two declining tables gives two entries, in table order. (d) Malformed `decline_records` entries (missing `code`, non-string `column`) are skipped, not raised.
- **E5 executed backends.** 120,000 rows: passthrough, `redact`, `truncate` gives `("arrow_python",)`; plus a `hash in ns` column gives `("arrow_python", "rust_companion")`; a `faker(person_email)` column alone (chunked oracle) gives `("pandas_oracle",)`; a `faker(person_email)` plus `shuffle` table runs full frame (shuffle does not chunk), the slice declines, and no lane evidence exists, so the result is `()`. 2,000 rows admitted: from the node evidence. Fail-before: no member.
- **E6 A5 (slice 1c).** (a) A coordinator stub raising `KeyError` on an admitted table: the run raises `UnifiedSliceInvariantError` with code `unified_slice_unexpected_error`; the message names `KeyError`, the table and `--no-native`; the oracle is not called (spy); `__cause__ is None and __context__ is None`. Fail-before: the run succeeds on pandas. The same holds for a `RuntimeError` in `compile_physical_plan` and in `resident_contract_admission` (the try covers not-yet-admitted tables). (b) Stubs raising `ExecutionError(code=X)`, `ConfigError`, a `StrategyError` with a code outside `STRATEGY_FAIL_CLOSED_CODES`, and `MemoryError`: each propagates as the same object with its own code; the oracle is not called. Fail-before: swallowed and rerun. (c) Every designed reroute R1 to R6 still reroutes after A5 (E12 runs on the 1c head). (d) The inverted 13-stage test in the slice 1c table.
- **E7 A6.** A config with no post-scan model gives `None` and one with a model gives `post_scan_models_resident` (controls); a stub raising `RuntimeError` inside `post_scan_resident_for` propagates from compile. Fail-before: `None`. An AST check (not a text search) asserts the `_post_scan_resident` function body holds no `ast.Try` node. Slice 1a.
- **E8 value-free.** For every E1 and E2 case, the decline block's keys are exactly `{code, table, column, table_wide, strategy}`, and no seeded sentinel cell value appears in `json.dumps(quality_metrics)`. The A5 error message holds no source value.
- **E9 one config block.** For the E1 corpus plus a two-table config and a generate-plus-mask config, `native_config_outlook(cfg).decline` equals the code `cheap_admission` records when a config-block check is the cause; `cheap_admission` calls `config_decline` (spy). On validated single-table configs that pass the config block, compare the typed native_route_eligibility result (first node rejection or None) to both native_config_outlook.decline and the first non-None compiled NodeRequirements.rejection in work order (None if all are admitted); cover acceptance, mixed strategies and a config rejection. Assert the legacy query still returns its expected string tuple. Bypassing a rejected node in either query must fail. For the E2 corpus, `native_config_outlook(cfg).decline` equals the first per-node rejection in work order. `needs_companion` is true only when `decline is None` and some node's operator has a `required_kernel` in `OPERATORS`: true for `hash in ns` alone, false for hash plus shuffle, false for plain random `categorical`, false for passthrough only, true for `hash in ns` plus a `when:` column. Slice 1b-ii.
- **E10 kernel-less sentry (1b-i).** `tests/sentry/defects/test_kernel_less_families.py` passes: every strategy is in `OPERATORS`, `KERNEL_LESS_FAMILY` or the explicit `NO_NATIVE_OPERATOR` set; every `is_global` capability maps to a whole-column or expression family; no `CHUNK_SAFE_STRATEGIES` member maps to `KERNEL_LESS_WHOLE_COLUMN`. It also asserts `set(OPERATORS) & set(KERNEL_LESS_FAMILY)` is empty, so a family entry turns red the day its strategy gains an operator. The sentry is registered in `scripts/dev/sentry_registry.toml`. Mutations: drop `shuffle` from the map (red); map `hash` to `KERNEL_LESS_WHOLE_COLUMN` (red); add `shuffle` to `OPERATORS` in a scratch copy (red). Slice 1b-ii.
- **E11 control: output unchanged.** Output bytes, warnings, row errors and table kinds are unchanged on every route, before and after, through the existing unified-slice parity suite (`tests/physical/`, flag-on and flag-off) and the auto-chunk output-contract tests. `quality_metrics` parity is not "unchanged": the D9 contract is amended. On an admitted run, every key except `unified_slice_activation` is equal, as today, and `unified_slice_decline` is absent on both arms. On a declined run, every key except `unified_slice_decline` is equal, and that key is present on the lane-on arm with a registered code and absent on the lane-off arm. The helper edits are the ones listed in the slice 1b test table; no other parity assertion is loosened.
- **E12 designed-reroute parity (slice 1b-ii, rerun on 1c).** One parametrized case per `DESIGNED_SLICE_REROUTES` entry, using the fixtures of the tests named in the guarantee 8 table: (a) R1 date_shift overflow, (b) R2 fpe `fpe_unencryptable_value`, (c) R3 a two-column text_mask table where both columns fail, (d) R5 a `when:` predicate that raises `when_expression_error`, (e) R4 all-unparseable date_shift, (f) R6 non-string Faker pool. For each: lane-on and lane-off raise the same class, `code` and `str()` (R6 succeeds on both arms with equal outputs instead); a spy on `_execute_admitted` sees `SliceDeclined` with the entry's code; no `unified_slice_unexpected_exception_reroute` line is logged (1b) and no `UnifiedSliceInvariantError` is raised (1c). For R1, test each permitted exception/code with oracle-parity evidence (compare code where the exception has one), and inspect the batch-runner reroute before the outer handler: no cause or context. Inject `pa.ArrowInvalid` and `Ff1Error` inside the bound operator: neither produces an R1 decline. On 1c the former reaches A5 with a context-free invariant error, the latter propagates as the original object. Assert zero oracle calls for both on 1c. In 1b-ii exercise those two injections at the batch-runner boundary only and assert object identity. Run them through the full lane starting in 1c so deliberate faults do not enter the zero-count run. Fail-before on designed cases: the spy sees `None`.
- **E13 reroute-boundary sentry (allowlist walk in slice 1b-ii; handler checks added in slice 1c).** `tests/sentry/defects/test_slice_reroute_boundary.py`, registered in `scripts/dev/sentry_registry.toml`. An AST walk of `_execute_admitted`: every `except` names `ShadowDifference`, `UnifiedSliceInvariantError`, `PoolBuildFailed`, `SliceOracleReroute`, `StrategyError` (only around the coordinator run), `RowErrorsFailedError` (only around finalize) or `Exception`; the `Exception` handler holds no `return`. A walk of `src/decoy_engine/` resolves every construction of `SliceOracleReroute` (through imports and aliases) and checks the set of `(code, module, function)` equals `DESIGNED_SLICE_REROUTES`, and that each entry has a named case in E12 and the R1 construction is in run_shadow_batches after the with block. Mutations: `return None` in the generic handler; an extra `except ValueError: return None`; a sixth construction site; an allowlist entry with no E12 case. Each turns it red.
- **E14 config-rejection codes (1b-i, with lane evidence in 1b-ii).** `tests/sentry/defects/test_config_rejection_codes.py`, registered in `scripts/dev/sentry_registry.toml`: the producer, helper, registry and src-wide split checks of section 7; every `RouteDeclineCode` value is registered in `reasons.route`; for every strategy in `capabilities_for`'s table, a node with `fallback_policy == "native"` has `rejection is None` and a non-native node has a member. A behavior case per family asserts `ConfigRejection.reason` equals today's string for one sample config (legacy `reroute_reason` unchanged). Exercise every dynamic categorical, truncate, date_shift bound and problem key, and compare exact legacy strings through the sequential, out-of-core and compatibility adapters, including a colon in a column name. In 1b-ii, `test_same_decline_code_across_lanes` in `tests/unit/execution/pipeline/test_slice_declines.py` uses the same real schema and config for each of three isolated causes: unsupported hash input, unsupported group_key sibling type, and a non-string date_shift source. Assert `real_type_decline(...).record.code`, the chunked decline record and the slice decline record agree with the expected HASH_CONFIG_REJECTED, GROUP_KEY_SIBLING_TYPE_NOT_NATIVE or SOURCE_TYPE_NOT_STRING respectively. Keep per-lane legacy reasons byte-identical. Mutate one lane to the generic resident code (parity fails); restore the bucket split or return raw text from a producer (E14 sentry fails).

CLI (slice 2, against the engine release with slice 1):

- **C1 label.** `decoy run` on a 120,000-row CSV with `id` passthrough, `name: redact`, `note: truncate`: the card says `Route: native lane (Arrow, no compiled kernel)`, `--json` `native_route.state == "unified_slice"`. Fail-before: `pandas (streamed lane)`.
- **C2 decline shown.** 2,000 rows with `email: faker(person_email)` and `id: hash in ns`: the card has `Declined: people.email (faker): <registered summary> [faker_provider_not_native]`; `--json` has `native_route.decline` with those five members.
- **C3 named exception.** Same with `email: shuffle`: code `kernel_less_whole_column` and its summary.
- **C4 J3 gone.** `static_native_eligibility` and the three strategy sets no longer exist (import test). The existing `test_native_gate.py` and `tests/e2e/test_preflight_native.py` cases keep their outcomes: a broken companion still fails closed for a native-candidate config and does not block an FK, transform, quarantine, passthrough-only or plain random `categorical` job (`CLI:tests/unit/test_native_gate.py:236-246`, now through `needs_companion`); `--native --vault` still refuses. Every rewritten or deleted CLI test is listed in the slice 2 table. Added cases: a broken companion does not refuse a hash plus shuffle job (`needs_companion is False`, as today); it does refuse a `hash in ns` plus `when:` job (the listed flip of `test_when_gate_not_eligible`). The smoke-workflow test asserts `native_config_outlook(smoke).decline is None and needs_companion`, imported from `decoy_engine`. Compare the YAML strategy set with the public `outlook.native_strategies` by equality. Removing any one strategy from the fixture must fail this test even if the remaining job still needs the companion.
- **C7 explain.** `decoy explain native` prints the five label rows of the label rule and no longer prints `unified slice (no compiled kernel)`. Fail-before: old words.
- **C5 control: `--native` evidence.** `--native` on the C1 table refuses with `native_require_no_evidence` (no compiled kernel ran); on a `hash` table it passes. Passes before and after.
- **C6 frozen shape.** The `run` frozen-shape snapshot gains the optional `native_route.decline`; regenerated with `python -m tests.e2e.release_freeze.write_shapes`, diff reviewed.
- **C8 label precedence (M1).** (a) A parametrized unit test over the six rows of the label table, with a `quality_metrics` fixture per row; one mutation per row (swap the row's label, or drop the row) turns exactly that case red. (b) An out-of-core run that ran native fpe keeps the label `out_of_core` (row 3 of the precedence). (c) A multi-table auto-chunk split with one `hash in ns` table and one `faker(person_email)` table gives `mixed (native and Python columns)` and `state == "native"`. (d) A generate-plus-mask run keeps its `execution_mode` label. Fail-before: (c) prints `native (compiled kernel)`.

Test scope: T0 per edit; T1 impact selection plus the named tests and guard tests; T3 full suite at each PR's merge head (1a touches routing; 1b and slice 2 touch frozen contract surfaces, `RouteSummary` and `--json`; 1c changes an exit path), with the failing-id diff against the saved main baseline (`decoy-vm-t3` default mode). Slice 1c also runs the zero-count gate of guarantee 8 on the 1b-ii merge head. Mutations: the class-table mutations, the E10, E13 and E14 sentry mutations, and the C8 per-row mutations, rerun on each PR's final head.

## 10. Frozen contracts and compatibility

- `RouteSummary` (public, `decoy_engine.route_summary`): two new members at the end, `declines` and `executed_backends`. Additive, pre-GA; `docs/compatibility-contract.md` gets an entry beside the `native_executed` paragraph (`:105`). `RouteDecline`, `NativeConfigOutlook` and `native_config_outlook` are new public names (census and signature snapshots).
- `quality_metrics["unified_slice_decline"]`: new key, present only when the slice was offered and declined.
- `chunked_route.decline_records`: the code for a kernel-less column changes from `fallback_policy_not_native` or `no_native_kernel_or_pool` to its family code. This changes evidence content, not data. Changelog: `Breaking: chunked_route decline_records name the kernel-less family code for shuffle, geo_generalize, formula and derived kinds, nested, joint_mask, tokenize and per-row faker columns.` The legacy `reroute_reason` string is unchanged.
- `chunked_route.decline_records`: a column that a config rejection made non-native changes from `fallback_policy_not_native` to its config-rejection code (guarantee 4). Changelog: `Breaking: chunked_route decline_records name the config rule that kept a column off the native kernel (for example date_shift_requires_namespace) instead of fallback_policy_not_native.` The legacy `reroute_reason` string is unchanged.
- First recorded decline: for a job with causes in both the config block and the source block, the recorded first code follows the new order of guarantee 2. Admit and decline outcomes are unchanged. Evidence only; no changelog line beyond the `unified_slice_decline` entry, which is new in the same release.
- A5: a run that today silently reruns on pandas after a foreign lane exception now fails with `unified_slice_unexpected_error`; a typed engine error that is not a designed reroute now surfaces with its own code instead of being rerun. The six designed reroutes keep today's behavior (the oracle raises its own error). Changelog: `Breaking: an unexpected error in the unified-slice lane fails the run instead of rerunning on pandas; rerun with --no-native to bypass the lane.`
- `NodeRequirements.rejection`, `PhysicalNode.decline_code`, `ConfigRejection` and `SliceOracleReroute`: internal types and fields, with defaults where they extend an existing type.
- CLI `decoy validate` and `decoy run` companion gate: a single-table job with a native-candidate column and a `when:` column now fails closed on a broken companion (guarantee 7). CLI changelog: `Breaking: a broken native companion now blocks a job with when: columns that could run native, as it already does for other native-candidate jobs.`
- `decoy explain native` text changes. Not a frozen shape.
- CLI `decoy run` card and `--json`: label strings change (`pandas (streamed lane)` becomes `native lane (Arrow, no compiled kernel)` for Arrow-only lane runs); `native_route.decline` is a new optional member; `native_route.state` keeps its three values. CLI changelog: `Breaking: the run card route label reads the backend each column ran on.`
- `decoy validate` preflight `native.eligibility` message text changes (it names the code). Not a frozen shape.
- Output data bytes: unchanged on every route (E11).

## 11. Pre-mortem

- A decline code is chosen at a site that is not the real cause (for example the identity check reports a type problem). Each site gets its own code, and E1 and E2 cover one case per site.
- A5 turns a latent lane bug into failed runs for users. Accepted and intended (fail closed); the error names the table, the exception class and `--no-native`. The six designed reroutes are coded at their source and keep today's oracle error (E12). Undesigned typed engine errors keep their own class and code, but their message may differ from the oracle's (documented known issue). The zero-count gate on the 1b-ii head proves T3 and prod-sim reach neither path; a hit blocks 1c.
- A new designed reroute is added later without a source entry. It fails closed under A5 and shows up in T3 as an `unified_slice_unexpected_error`; E13 makes the allowlist the only way to add one, with a parity test.
- The config-rejection refactor changes a legacy `reroute_reason` string. E14's per-family behavior cases compare `ConfigRejection.reason` against today's string.
- `needs_companion` is wrong for a node the compiler rejects. It reads `requirements_for` per node, the same call the lane uses, and C4 keeps the random-categorical case.
- `native_config_outlook` drifts from `cheap_admission` if someone adds a config check inline. E9 spies that `config_decline` is called; the refactor-drift mutation proves the test notices an inline copy.
- A multi-table run with many declining tables makes a long card. Only the first is printed, with a count.
- The label table gets a wrong case when PER-COLUMN-ROUTING adds Python columns to a lane. The mixed row is in the rule now, and that plan's acceptance tests check the label.

## 12. Open questions for the owner

Both answered at plan gate R1 (2026-11-22):

1. **A5 behavior.** Agreed: fail closed on foreign exceptions only, with the `DecoyError` and `MemoryError` carve-out (guarantee 8).
2. **Label words.** Agreed: `native lane (Arrow, no compiled kernel)` and `mixed (native and Python columns)`, with `decoy explain native` updated to match.

No open questions remain. Round 2 adds none: the designed-reroute allowlist keeps answer 1 (only undesigned exceptions change exit), and the `when:` companion-gate flip in guarantee 7 follows from the engine admitting `when:` columns since C8, so it is a truth fix inside this row's scope (Tech lead triage, 2026-11-25).

## Amendment A1 (2026-11-23): the compiler's layer-1 inputs

Owner decision 2026-11-23 (go with recommended): the ROUTE-RULES refactor (`plan claude/route-rules-plan` `8ccaea6`, `docs/plans/route-rules.md`) is 1.x, but its slice 1 check belongs here, because this row promises that the route named on the run card is the route that ran.

**Confirmed defect.** `layer1_route` calls `decide_execution_route` without `mixed_admitted`, `vault_ooc_safe` and `validators_ooc_safe`, so all three take their `False` defaults (`execution/physical/_compiler.py:79-112`, `execution/_pipeline_routing.py:274-304`). Production supplies `mixed_admitted` from `_pipeline_context.decide_route`; `vault_ooc_safe` and `validators_ooc_safe` are derived and forwarded inside `_pipeline_routing_signals.resolve_execution_route`, not by `_pipeline_context` (`execution/_pipeline_context.py:513-538`, `execution/_pipeline_routing_signals.py:545-600`). Each flag has a real route-changing case. A compiler that stops at layer 1 can therefore disagree with the run.

**Root fix and representation.** Keep each fact at its existing choke point. The mixed boolean comes only from the existing static mixed admission, with its offer precondition moved beside `admit_mixed_static` so production `decide_route` and physical snapshot capture call the same producer (`execution/_pipeline_context.py:576-600`, `execution/_mixed_static.py:96-130`). A single typed special-route-flags producer in `_pipeline_routing_signals.py` computes the vault and validator booleans with the existing safety predicates and carries the mixed boolean; both `resolve_execution_route` and the physical input builders call it, and `PhysicalPlanInputs` freezes its three results (`execution/_pipeline_routing_signals.py:547-599`, `execution/physical/_inputs.py:173-226`). `layer1_route` forwards all three frozen values. No caller reimplements any admission or safety predicate.

`mixed` is not a sixth `DriverId`. The physical plan already separates resident generation in `PhysicalPlan.synthesis` from mask-table driver assignments in `PhysicalPlan.tables` (`execution/physical/_plan.py:218-239`). For a layer-1 `mixed` result, `select_driver` returns `DriverId.CHUNKED` for the mask tables without calling layer 2, because the production mixed executor runs generation resident and every admitted mask table through `run_auto_chunk` (`execution/_pipeline_mixed_route.py:1-7`, `execution/_pipeline_mixed_route.py:220-245`). `compile_physical_plan` therefore emits a non-empty synthesis stage for the generate tables and `DriverId.CHUNKED` for every mask table. It must never fall through to the full-frame branch (`execution/physical/_compiler.py:252-287`, `execution/physical/_compiler.py:387-439`; `execution/physical/_types.py:15-23`).

**AT-A1 (red-first check, slice 1).** Build the smallest production-shaped job for each flag and compare against the normally returned non-stream production decision. The generate-plus-mask job is admitted by the mixed lane; the vault job has an out-of-core-safe vault; the validator job has out-of-core-safe validators. Before the fix, the compiler reports `full_frame` for each job; for the mixed job that wrong route also falls through `select_driver` and compiles `FULL_FRAME`. Production stream mode is excluded because it returns through `_stream.decide_stream_route`, and a layer-1 exception is asserted separately as the existing exception-parity tests require rather than compared as a returned route (`execution/_pipeline_context.py:509-538`, `execution/_pipeline_routing.py:382-410`, `execution/physical/_compiler.py:252-287`).

- **AT-A1.1 layer-1 parity.** For all three jobs, assert `layer1_route(inputs)` equals production's normally returned non-stream `(route, route_reason)`. Pin `mixed` for the first job and `out_of_core` for each fitting safe vault or validator job. These cases exercise the route-changing branches, not only the stored booleans (`execution/_pipeline_routing.py:319-355`, `execution/_pipeline_routing.py:408-410`, `execution/_pipeline_routing.py:425-446`).
- **AT-A1.2 driver parity.** Run `select_driver` for all three. The mixed job selects `DriverId.CHUNKED`; the safe vault and validator jobs select `DriverId.OUT_OF_CORE`. Assert the reason as well as the enum so a fall-through cannot pass under the right label (`execution/physical/_compiler.py:252-287`, `execution/physical/_types.py:15-23`, `execution/_pipeline_routing.py:425-446`).
- **AT-A1.3 compiled-plan parity.** Run `compile_physical_plan` for all three. The mixed plan has its generate table in `synthesis.tables`, every mask table has `driver == DriverId.CHUNKED`, and no mask table is `FULL_FRAME`. The safe vault and validator plans assign `OUT_OF_CORE` to every mask table. Assert `driver_reason` in every case (`execution/physical/_compiler.py:387-439`, `execution/physical/_plan.py:218-239`, `execution/_pipeline_mixed_route.py:220-245`).

Mutation A1-M1: drop each frozen flag from the `decide_execution_route` call one at a time; its AT-A1.1 and AT-A1.2 case turns red. Mutation A1-M2: delete the explicit `mixed` branch in `select_driver`, or change its driver to `FULL_FRAME`; AT-A1.2 and AT-A1.3 turn red. Record the fail-before results and both mutation results in the PR body.

**Also folded in (doc truth, no behavior change).** Correct the `_pipeline_routing.py` comment that says `use_byte_estimate_routing` defaults to `False`; its signature defaults to `True` (`execution/_pipeline_routing.py:291-301`, `execution/_pipeline_routing.py:419-426`). Correct `docs/execution-backends.md` to say that, after the stream-mode early return, `decide_route` computes layer 2 for every normally returned non-stream layer-1 route, including sequential. Layer-1 exceptions return no route and never reach that classifier (`execution/_pipeline_context.py:509-553`). A1 adds about 70 source lines and about 60 test lines across the existing slice-1 files, all in slice 1a; it adds no file, public name or Placement row.

Nothing else from ROUTE-RULES enters this row.

## Revision 4 (2026-12-02): slice 2 (CLI) build-ready refresh

Rules consulted for this revision: dev-rules `00-universal.md`, `development-loop.md` (PLAN, Proportion), `testing.md` (Test depth), `api-and-compatibility.md`, `scope-discipline.md`, `proportionality.md`; CLI `CLAUDE.md`, `.importlinter`, `tests/e2e/release_freeze/write_shapes.py`. Read at engine `origin/main` `8db3ab01e` (version 0.28.6) and CLI `origin/main` `7b56e5f7` (pins `decoy-engine==0.28.6`).

This revision changes slice 2 only. Slices 1a, 1b and 1c, the guarantees in section 3 for the engine, and amendment A1 are unchanged. V1 bar applies: only a function break, data loss or a non-admin leak blocks.

### R4.1 State check (2026-12-02)

Engine:

- Merged: 1b-i (engine #884, `12bd7dde8`, 2026-12-01), 1b-ii-a (#895, `2704644ba`, 2026-12-01), 1b-ii-b (#897, `2e6318379`, 2026-12-02). Together they give `quality_metrics["unified_slice_decline"]`, the typed codes in both lanes, and `RouteSummary.declines` and `RouteSummary.executed_backends`.
- Not built and no open PR: slice 1a (A1 only: `layer1_route` passes no `mixed_admitted`, `vault_ooc_safe` or `post_validation`, `execution/physical/_compiler.py:81-112`; A6 is already done, see Revision 5); slice 1c (A5: `_REROUTE_LOG` at `execution/_unified_slice.py:85`, catch-all at `:408-410`); and the 1b-ii parts that neither #895 nor #897 carried: `execution/pipeline/_native_outlook.py` (`config_decline`, `NativeConfigOutlook`, `native_config_outlook`, E9), and `SliceOracleReroute` with `DESIGNED_SLICE_REROUTES` (E12, E13). Revision 5 calls the outlook work **slice 1b-ii-c** (1.x if the owner agrees) and the reroute work **slice 1b-ii-d** (V1, 1c waits on it).
- Tags: the newest is `v0.28.6` (`a17827133`, 2026-11-30). It holds none of #884, #895 or #897. **No engine release carries the 1b slices yet.**
- `RouteDecline` is exported from `decoy_engine.execution.pipeline`, not from the root package. `route_summary` is a root name. The CLI needs only `route_summary`.
- WHEN-READS-SOURCE S2 is merged (engine #783, `a380fecfb`, 2026-11-29). The row's dependency note is satisfied.
- EXPECT-OFF-ROUTE S2 is merged (engine #812). Per the overlap note, `test_validators_not_eligible` leaves the C4 rewrite set (slice 2-cli-b).
- Engine #776 made `faker` `person_email` (and name, phone, address providers) native. The engine tests now use a deterministic `person_dob` pool for `faker_provider_not_native` (`tests/unit/execution/pipeline/test_route_summary_declines.py:31`).

CLI:

- Pins `decoy-engine==0.28.6` (CLI #462). CLI PR 408 closed unmerged. CLI-SPLIT PR 412 is still open.
- Sizes: `src/decoy/_native_gate.py` 551; `src/decoy/cli/run/_render.py` 250 (run package cap 600, `tests/sentry/layout/test_run_package_shape.py:32`); `src/decoy/cli/explain.py` 790 (cap 800; revision 3 called it over the cap, it is not); `src/decoy/cli/preflight.py` 839 (allowlisted at 839, may only shrink).
- `classify_route` label branches: `_native_gate.py:482-506`. `--json` `native_route` is built in `run/_render.py:139-144`; the card `Route` fact at `:184-185`. The SDK (`src/decoy/api.py:655-663`) calls `classify_route` only for `post_run_verify`.
- `run` lists `/native_route` as OPTIONAL in `tests/e2e/release_freeze/write_shapes.py:73`, so the shape snapshot never records its members.
- Card facts go through `ui.theme.code()` (a Rich `Text`), so brackets in a fact are not parsed as markup.

### R4.2 Gaps a builder would hit in revision 3 slice 2

1. Slice 2 deletes `static_native_eligibility` and calls `native_config_outlook`. That engine API does not exist. Fix: split slice 2 (R4.6).
2. Pin rule "first engine tag after 1c" ties the label fix to an exit-path change it does not need. The run card reads `quality_metrics` only. 1a fixes the compiler view, 1c the A5 exit path. Fix: 2-cli-a pins the first tag that contains `2e6318379`.
3. C2 uses `faker(person_email)`, which is native since engine #776. It would show no decline. Fix: deterministic `person_dob` pool, as the engine tests do.
4. C2 pairs the faker column with `hash in ns`. Without the companion the hash column declines too, and the first decline in work order may be the hash's not-installed code. Fix: pair with `redact`.
5. C6 cannot fail: `native_route` is OPTIONAL in the shape snapshot. Fix: C6 asserts the exact `native_route` key set in an e2e test.
6. JSON `native_route.decline` (one entry) does not match the row text "the first decline reason shows per table". Fix: `native_route.declines`, a list with one entry per routed table. The card still prints the first one and a count.
7. The label table does not say what an auto-chunk run with no lane evidence prints. Today it prints `pandas (streamed lane)`. Fix: row L4 keeps that.
8. The CLI hard-codes the compiled backend names `rust_companion` and `rust_pool_select` with no guard. Fix: C9 checks them against the engine's public `route_summary` behavior; an unknown backend reads as Python, so `--native` fails closed.
9. Engine repin sequencing: an engine repin touches many unrelated CLI tests (CLI #462 changed 45 files). Fix: a separate repin PR goes first (R4.6).
10. `tests/unit/test_native_gate.py:481-533` build `unified_slice_activation` fixtures without `executed_backend`. Under the new rule they read as "no lane evidence". These three tests are listed for rewrite.
11. Revision 3 did not say whether `--chunked` runs, the `run_result/v1` document or the SDK get a decline. They do not in V1 (R4.3 non-goals).

### R4.3 Guarantee and non-goals (2-cli-a)

Guarantee:

1. For a non-chunked, mask-only run whose route is `full_frame` or `auto_chunk`, the `Route` label and `native_route.state` come only from `route_summary(quality_metrics).executed_backends`, by the table in R4.4. No other field decides them (not `compiled_kernel_executed`, not `native_executed`).
2. When `route_summary(quality_metrics).declines` is not empty for such a run, the card shows the first decline and a count of the rest, and `--json` carries every decline, one per routed table, in the engine's order.
3. A decline shows only the table name, the column name, the strategy name, the registered code and the registry summary. No cell value, expression, provider argument or exception text.
4. `native_route.state` keeps its three values. `post_run_verify` is unchanged: `--native` passes only when `state == "native"`.
5. Precedence rows 1 to 3 (chunked, generate table, non-full-frame mode) are unchanged and show no `Declined` fact.

Non-goals (1.x unless named): slice 2-cli-b items (R4.6); a decline for `--chunked` runs (their label is already truthful since CLI #399; the per-table `reroute_reason` has no column); a decline in the `run_result/v1` document (`decoy_engine.run_result.NativeRoute` has no member for it); a decline returned by `decoy.mask()`; naming the decline in the `--native` refusal message; more than one decline per table (SEAM-EXPLAIN); the preflight `native.eligibility` text; companion install messages (NATIVE-MISSING-WARN).

### R4.4 Behavior

Label rule. `classify_route` keeps precedence rows 1 to 3 of revision 3 as they are. Row 4 replaces `_native_gate.py:482-506` (the `auto_chunk` branch and the `unified_slice_activation` branch). It reads `summary = route_summary(qm)` once. Let `B = set(summary.executed_backends)`, `C = B & {"rust_companion", "rust_pool_select"}`, `A = B & {"arrow_python"}`, and `P = B - C - A` (every other name, known or unknown, is Python).

| Row | Condition | Label | `state` |
|---|---|---|---|
| L1 | `C` not empty and `P` empty | `native (compiled kernel)` | `native` |
| L2 | `C` empty, `A` not empty, `P` empty | `native lane (Arrow, no compiled kernel)` | `unified_slice` |
| L3 | `C` or `A` not empty, and `P` not empty | `mixed (native and Python columns)` | `native` if `C` is not empty, else `unified_slice` |
| L4 | `C` and `A` empty, and `summary.route == "auto_chunk"` | `pandas (streamed lane)` | `pandas` |
| L5 | `C` and `A` empty, any other route | `pandas (legacy adapter)` | `pandas` |

`applicable` stays `True` for rows L1 to L5, as today. What changes for users: an Arrow-only auto-chunk run moves from `pandas (streamed lane)` / `pandas` to L2 / `unified_slice`; a unified-slice run with no compiled call moves from `unified slice (no compiled kernel)` to the L2 words (same state); a multi-table split with one native and one pandas table moves from `native (compiled kernel)` to L3 (same state).

`RouteClassification` gains `declines: tuple[Any, ...] = ()`, set only for rows L1 to L5. It holds the engine's `RouteDecline` objects as returned, read by attribute. The CLI does not import `RouteDecline` (it is not a root name).

Card. After the `Route` fact, when `declines` is not empty, one fact `Declined`:

- column decline: `<table>.<column> (<strategy>): <summary> [<code>]`; without a strategy: `<table>.<column>: <summary> [<code>]`
- table-wide decline: `<table>: <summary> [<code>]`
- more than one: the first, then ` (+N more tables)`

`--json`. `native_route` gains `declines`, always present when `native_route` is present: a list of `{"table", "column", "strategy", "code", "summary"}` objects (`column` and `strategy` may be `null`), empty when nothing declined or the run is not on rows L1 to L5.

`decoy explain native` (`explain.py:322-370`): the route list shows the five labels of the table and one line on `Declined:`. The topic drops `unified slice (no compiled kernel)`. The file stays at or under 790 lines.

Flags: `--no-native` turns the slice off, so the engine records no slice decline; an auto-chunk decline still shows. `--native` behavior is unchanged.

### R4.5 Failure modes

| # | Failure | Handling | Test |
|---|---|---|---|
| F1 | Engine evidence has no `executed_backend` (malformed or older block) | `route_summary` skips it; `B` empty gives L4 or L5; never a crash | C8 row L4, L5 |
| F2 | A backend name the CLI does not know (added later) | Counted as Python: L3 or L4/L5. `--native` then refuses (fail closed) | C9 |
| F3 | Engine renames a compiled backend | The compiled run reads as Python and `--native` refuses; C9 turns red on the repin | C9 |
| F4 | A decline code not in the registry | `route_summary` drops it; no `Declined` fact | engine E4(d); C2 asserts the summary equals `reasons.find("route", code).summary` |
| F5 | Column or table name with `[`, `]` or Rich markup | Printed as plain `Text`; no markup parsed | C10 |
| F6 | Many declining tables | One fact line and `(+N more tables)`; JSON holds all | C8(e) |
| F7 | A table-wide slice decline on a split job | Engine `_declines` already drops it when the table has its own record or ran native | engine #897 tests |
| F8 | Label changes `state` from `pandas` to `unified_slice` for a JSON consumer | Documented as Breaking in the CLI changelog | C1 |
| F9 | A value leaks through a decline | Only names, code and registry summary are read; a seeded sentinel cell never appears in stdout or JSON | C11 |
| F10 | `--native` passes where it refused before, or the reverse | State mapping keeps "a compiled backend ran" as the only way to `native` | C5, C9 |

### R4.6 Slices

| Slice | Repo | What | Waits on | Size |
|---|---|---|---|---|
| R-rel | engine | Cut the engine release that contains `2e6318379` (#897). Version per the engine release rules (the 1b changelog fragments carry two `Breaking:` lines) | nothing | release PR only |
| R-pin | CLI | `chore(deps): pin decoy-engine <tag>`: every pin location that CLI #462 moved (`pyproject.toml`, `requirements-certified.txt`, `requirements-dev.lock`, `.github/workflows/ci.yml`, `.github/workflows/release-smoke.yml`, `packaging_tools/candidate.py`, `scripts/cert_smoke.py`, `scripts/dev/bootstrap.sh`, `scripts/dev/lock_version.sh`, `src/decoy/ci/rule_codes.py`, `README.md`, `LICENSING.md`, release docs) plus the test fallout of the new engine. May be shared with other rows waiting on the same tag | R-rel | as the release needs |
| 2-cli-a | CLI | Label and decline (R4.3 to R4.5) | R-pin | below |
| 1b-ii-c | engine | `execution/pipeline/_native_outlook.py` and E9, as written in the slice 1b-ii table, then a release | 1b-ii-b (merged) | as revision 3 |
| 2-cli-b | CLI | The rest of revision 3 slice 2: delete `static_native_eligibility`, `_NATIVE_STRATEGIES`, `_COMPANION_DEPENDENT_STRATEGIES`, `_NATIVE_SOURCE_FORMATS`, `_has_when_gate`; `pre_execution_gate` on `native_config_outlook`; preflight `native.eligibility`; smoke fixture; C4 | 1b-ii-c release, CLI PR 412 | as revision 3, minus the 2-cli-a files |

2-cli-a files:

| File | Now | Change | After |
|---|---|---|---|
| `src/decoy/_native_gate.py` | 551 | `RouteClassification.declines`; row 4 rewritten as one helper (`_label_from_summary`) holding the R4.4 table; the activation branch and the `native_executed` branch go | about 565 |
| `src/decoy/cli/run/_render.py` | 250 | `Declined` fact; `native_route.declines` in JSON; one formatter for the card line | about 270 |
| `src/decoy/cli/explain.py` | 790 | `explain native` route list (R4.4) | at most 790 |
| `tests/unit/test_route_label_truth.py` (new) | 0 | C8, C9, C10, C2/C3 formatter cases | about 220 |
| `tests/unit/test_native_gate.py` | n/a | `:481-533`: the three label tests are rewritten to real `route_summary`-shaped fixtures (with `executed_backend`), with new words; other tests unchanged | about the same |
| `tests/e2e/test_run_native.py` | n/a | C1, C2, C3, C5, C6, C11 | about +120 |
| `CHANGELOG.md` | n/a | two Breaking lines (R4.8) | +4 |

No new public CLI name. No engine private import. No preflight edit, so CLI-SPLIT PR 412 does not block 2-cli-a. `_native_gate.py` lint-debt entries (`C901`, `PLR0912`) may not grow: the helper keeps `classify_route` smaller than today.

### R4.7 Acceptance tests (2-cli-a)

Each fails before the change unless marked control. Fixture strings: `FAKER_DOB = faker, provider person_dob, deterministic: true, namespace ns_f, pool_size 30`, the shape the engine tests use.

- **C1 Arrow-only label.** `decoy run` on a 120,000-row CSV with `id: passthrough`, `name: redact`, `note: truncate (length 3, keep head)`: the card says `Route: native lane (Arrow, no compiled kernel)`; `--json` `native_route.state == "unified_slice"` and `native_route.declines == []`. Fail-before: `pandas (streamed lane)`, state `pandas`.
- **C2 decline shown.** 2,000 rows, `email: FAKER_DOB` and `c: redact`: the card has `Declined: people.email (faker): <summary> [faker_provider_not_native]`, where `<summary>` equals `decoy_engine.reasons.find("route", "faker_provider_not_native").summary`; `--json` `native_route.declines` is one object with exactly the five keys and those values. Fail-before: no `Declined` fact, no `declines` key.
- **C3 kernel-less family.** As C2 with `email: shuffle`: code `kernel_less_whole_column`, its summary, strategy `shuffle`.
- **C5 control: `--native`.** `--native` on the C1 table refuses with `native_require_no_evidence`; on a `hash in ns` table with a healthy companion it passes (companion-gated, existing marker in `test_run_native.py`). Passes before and after.
- **C6 JSON key set.** On C1 and C2, `set(payload["native_route"]) == {"applicable", "state", "label", "declines"}`. Replaces revision 3 C6, which could not fail. Fail-before: `declines` missing.
- **C7 explain.** `decoy explain native` prints the five R4.4 labels and not `unified slice (no compiled kernel)`. Fail-before: old words.
- **C8 label table (unit, `tests/unit/test_route_label_truth.py`).** Fixtures are real `quality_metrics` shapes (copied from engine `test_route_summary_declines.py` runs, or produced in-test by `run_pipeline` where cheap). (a) One parametrized case per row L1 to L5, plus L3 with and without a compiled backend (the two states). One mutation per row (swap its label, or drop the row) turns exactly that case red. (b) An `out_of_core` run with native evidence keeps the label `out_of_core` and has no declines. (c) A multi-table split with one `hash in ns` table and one `FAKER_DOB` table gives L3 and `state == "native"` (companion-gated; the engine has the same fixture). Fail-before: `native (compiled kernel)`. (d) A generate-plus-mask run keeps its `execution_mode` label and no declines. (e) Two declining tables give `Declined: ... (+1 more tables)` and two JSON entries in engine order.
- **C9 compiled set guard.** For each name in `{"rust_companion", "rust_pool_select", "arrow_python", "pandas_oracle", "python_pandas", "python_scalar", "inherited", "made_up_backend"}`, build one admitted chunked unit whose column has `planned_backend == executed_backend == name`. Assert `route_summary(qm).native_executed is True` exactly when the CLI counts the name as compiled. Uses only the public `route_summary`. Mutation: drop `rust_pool_select` from the CLI set (red).
- **C10 plain text.** A table named `t[bold]` and a column named `[x]` print literally in the `Declined` fact.
- **C11 value-free.** C2 with a sentinel cell value: the sentinel appears in neither stdout nor `--json` except inside the written output file.
- **Rewritten (listed, not loosened):** `tests/unit/test_native_gate.py` `test_classify_route_full_frame_without_activation_is_pandas_legacy` (unchanged outcome, L5), `test_classify_route_activation_with_no_compiled_kernel_is_unified_slice_state` (L2 words, fixture gains `executed_backend`), `test_classify_route_activation_with_compiled_kernel_is_native` (L1, fixture gains `executed_backend`).

Test scope for 2-cli-a: T0 per edit; T1 impact selection plus the named tests, `tests/sentry/` and `tests/e2e/release_freeze/`; T3 at the merge head because the slice changes a frozen `--json` surface (`native_route`), failing ids diffed against the saved main baseline. Mutations: C8 per row, C9, rerun on the final head and recorded in the PR body.

### R4.8 Compatibility (2-cli-a)

- CLI changelog: `Breaking: the run card route label reads the backend each column ran on. An Arrow-only run now says "native lane (Arrow, no compiled kernel)" with state unified_slice, and a run that mixed native and pandas tables says "mixed (native and Python columns)".`
- CLI changelog: `Added: decoy run shows the first reason each table did not take the native lane (Declined on the card, native_route.declines in --json).`
- `native_route` is not in the frozen shape snapshot (OPTIONAL). C6 pins its keys.
- Output data bytes: unchanged.

### R4.9 What stays 1.x, and the open product call

Stays 1.x: the R4.3 non-goals; ROUTE-RULES; per-column declines (SEAM-EXPLAIN).

One product call for the owner: **2-cli-b (and engine 1b-ii-c) under the V1 bar.** The CLI copy of the admission rules is stale (`faker`, `date_shift` and `fpe` are missing from `_NATIVE_STRATEGIES`). The effect: with a present but broken companion, a job made only of those columns is not refused before the run. It runs on pandas and gives correct output. That is not a function break, data loss or a leak. Recommendation: move 1b-ii-c and 2-cli-b to 1.x and close the row after 1a, 1c and 2-cli-a. If the owner keeps them in V1, they run as written in revision 3 after 1b-ii-c is released and CLI PR 412 merges.

Row closure under that recommendation: 1a, 1c, R-rel, R-pin, 2-cli-a. 1a and 1c are not needed by 2-cli-a and can run in parallel with it.

## Revision 5 (2026-12-02): Dennis round 1 fixes on revision 4

Senior review round 1 on revision 4 (`a0bd5cd8b`): GO-WITH-FIXES on 2-cli-a; revision 4 as a whole was not build-ready. Anchors: engine `origin/main` `8db3ab01e`, CLI `origin/main` `7b56e5f7`. This section wins over revision 4 and all earlier text where they differ. The guarantee of 2-cli-a (R4.3) is unchanged.

The devloop state file `~/.local/state/devloop/decoy/plans/ROUTE-LABEL-TRUTH--2-cli.md` holds a longer 2-cli plan (two commits, section 5a, repin file list). The repin file list in R5.3 follows its section 5.

| # | Finding | Fix | Where |
|---|---|---|---|
| H1 | Slice 1a stale: A6 done, `validators_ooc_safe` gone | A6 and E7's fail-before dropped; A1 re-anchored to `mixed_admitted`, `vault_ooc_safe`, `post_validation` | R5.1, R4.1 bullet |
| H2 | 1c needs the designed-reroute work that revision 4 sent toward 1.x | New V1 slice 1b-ii-d; 1c waits on it; only `_native_outlook.py`, E9 and 2-cli-b may go to 1.x | R5.2 |
| H3 | ABI-4 companion step missing | Owner step R-abi before R-pin; `release_inputs.toml` in R-pin; pairing proved by release smoke | R5.3 |
| M4 | CLI hard-codes the compiled backend set | Engine slice E-CB exports it; R-rel carries it; C9 iterates the engine set | R5.4 |
| M5 | R-pin changes the lock | T3 at R-pin's merge head | R5.3 |
| L6 | `explain.py` 790 of 800 | Cap stated as 800; lines to cut named | R5.5 |
| L7 | Companion-gated tests skip in CI | Local companion-present run recorded in the PR body | R5.5 |

### R5.1 Slice 1a re-anchored (A1 only)

- **A6 is done.** Engine #825 removed the broad catch. `_post_scan_resident` (`execution/physical/_compiler.py:445-450`) holds no `try`. Slice 1a drops A6. E7 stays only as a sentry: the AST check that `_post_scan_resident` holds no `ast.Try` node, plus the two controls (no model gives `None`, a model gives `post_scan_models_resident`). It has no fail-before. Its mutation: add a `try` around the body (red).
- **A1 inputs.** `validators_ooc_safe` no longer exists (engine #855). `decide_execution_route` (`execution/_pipeline_routing.py:281-302`) takes `post_validation` (`:286`), `vault_ooc_safe` (`:301`) and `mixed_admitted` (`:302`). Production passes all three (`execution/_pipeline_routing_signals.py:579`, `:598`, `:599`). `layer1_route` (`execution/physical/_compiler.py:81-112`) passes none of them. The special-route-flags producer of amendment A1 carries `mixed_admitted`, `vault_ooc_safe` and `post_validation`. `PhysicalPlanInputs` freezes those three.
- **AT-A1 jobs.** (1) Generate plus mask, admitted by the mixed lane: production gives `mixed`. (2) An FK mask job with a vault writer whose vault is out-of-core-safe and fits: production gives `out_of_core`. (3) An FK mask job with `post_validation` on: production declines sequential with `post_validation_requested` (`_pipeline_routing.py:152-153`) and gives `full_frame`; the compiler without the flag gives `sequential`. AT-A1.1 to A1.3 and the mutations A1-M1 and A1-M2 apply to these three jobs. For job 3, AT-A1.2 and A1.3 assert `FULL_FRAME` with its reason. The validator job of the earlier text is replaced by job 3.

### R5.2 Slice 1b-ii-d: designed reroutes (V1, before 1c)

Today the catch-all at `execution/_unified_slice.py:408-410` (file is 527 lines; `_REROUTE_LOG` at `:85`) logs and returns `table_decline(SLICE_RUNTIME_REROUTE)`. R1 to R6 depend on it. If 1c removed it alone, R1 to R6 would fail with `unified_slice_unexpected_error`. R6 (a non-string Faker pool) succeeds today, so that would be a function break.

Slice 1b-ii-d builds, as written in guarantee 8 and the slice 1b-ii table: `SliceOracleReroute` in `execution/native/_route_decline_codes.py`; `DESIGNED_SLICE_REROUTES` and the `except SliceOracleReroute` handler in `execution/_unified_slice.py`; the R1 source in `execution/physical/_shadow_operators.py` and `_shadow_batch_runner.py`; the R5 handler in `execution/_unified_slice_when.py`; E12 (`tests/physical/test_designed_reroute_parity.py`) and the allowlist half of E13 (`tests/sentry/defects/test_slice_reroute_boundary.py`, registered in `scripts/dev/sentry_registry.toml`). The catch-all stays in 1b-ii-d.

The zero-count gate of guarantee 8 runs on the 1b-ii-d merge head (not the 1b-ii head). Slice 1c waits on 1b-ii-d and keeps its revision 3 scope: A5, the handler half of E13, E6, and the E12 rerun.

Only `execution/pipeline/_native_outlook.py` with E9 (slice 1b-ii-c) and 2-cli-b may move to 1.x. The owner question on the board (ROUTE-LABEL-TRUTH--2-cli-b) covers exactly those two. 1b-ii-d and 1c stay V1 either way.

### R5.3 Release, companion and repin

Order: E-CB (R5.4), then R-rel, then R-abi, then R-pin, then 2-cli-a.

- **R-rel.** Every engine tag cut from main now expects `decoy-native-abi-4` (`execution/native/_crypto_ext.py:387`, engine #867).
- **R-abi (owner step).** Push the companion release tag `native-v0.2.0` (ABI 4), built from the same engine revision as the R-rel tag. The owner agreed on 2026-12-01 (devloop plan section 5a). Nothing in the CLI pins until this tag exists.
- **R-pin files.** Revision 4's list plus `packaging_tools/release_inputs.toml:11-12` (`native_tag = "native-v0.2.0"`, `native_version = "0.2.0"`). Every other location follows section 5 of the devloop plan file named above. That includes the regenerated `requirements-dev.lock` and `requirements-certified.txt`, and `src/decoy/ci/rule_codes.py:211-214`.
- **R-pin pairing proof.** CLI CI installs no companion (`.github/workflows/ci.yml:327` installs the engine with `--no-deps`). So CI cannot show that the pair loads. Proof is the release smoke: `packaging_tools/smoke_install.py` step `smoke_native_route` (`:479-481`) passes on the bundle built with the new engine tag and `native-v0.2.0`. The R-pin PR body records that run (head, companion ABI string, result).
- **R-pin behavior change.** An install that keeps an ABI-3 companion now gets `abi-mismatch`. A hash job fails closed (`native_companion_abi_mismatch`, or `native_require_abi_mismatch` with `--native`). CLI changelog line in the repin commit.
- **R-pin tests.** It changes a dependency lock and a version pin, so it escalates: T3 at its exact merge head, failing ids diffed against the saved main baseline (`decoy-vm-t3` default mode). 2-cli-a keeps its own T3 (frozen `--json` surface).

### R5.4 Slice E-CB: engine exports the compiled backend set

The CLI must not copy `_COMPILED_BACKENDS` (`execution/pipeline/_route_summary.py:34`). `native_executed` reads only chunked units, so it cannot replace the set for slice nodes.

- Engine change (one small PR, merged before R-rel): rename the private set to `COMPILED_BACKENDS: frozenset[str]` in `_route_summary.py`, derived from `OPERATORS` as today. Export it from `decoy_engine.execution.pipeline` and the root `decoy_engine`. Add it to the root census and signature snapshots and to `docs/compatibility-contract.md` beside the `route_summary` entry. About +8 source lines.
- Engine test: `COMPILED_BACKENDS == {spec.planned_backend for spec in OPERATORS.values() if spec.required_kernel is not None}`, and it contains `rust_companion` and `rust_pool_select`.
- CLI 2-cli-a: `classify_route` reads `decoy_engine.COMPILED_BACKENDS`. In R4.4, `C = B & COMPILED_BACKENDS`. The CLI holds only `{"arrow_python"}` as its own fact (the Arrow row). Any other name is Python.
- **C9 (replaces R4.7 C9).** Iterate `sorted(COMPILED_BACKENDS | {"arrow_python", "pandas_oracle", "python_pandas", "python_scalar", "inherited", "made_up_backend"})`. For each name, build one admitted chunked unit with `planned_backend == executed_backend == name`. Assert that `route_summary(qm).native_executed is True` exactly when `classify_route` gives state `native` for the same fixture. Mutations: replace the engine import with a literal set that omits `rust_pool_select` (red); count `arrow_python` as compiled (red).
- F2 and F3 in R4.5 now read: an unknown or renamed backend is outside `COMPILED_BACKENDS`, so it counts as Python and `--native` fails closed. C9 runs on every repin.

### R5.5 Low items

- **`explain.py`.** Cap is 800 (file is 790). The rewrite may grow it to 800, no further. The builder cuts first, in this order: the "No install path exists yet" paragraph (`explain.py:365-371`, 7 lines) becomes two lines that point at `decoy info`; then the three-line `--chunked` broken-companion sentence (`:362-364`) becomes two. The PR body states the final count.
- **Companion-gated cases.** C5 (second half: `--native` passes on a `hash in ns` table) and C8(c) (split with one native table) skip in CI with no companion. The 2-cli-a PR body records one local run with an ABI-4 companion present (`decoy info` output line for the companion, the two test ids, pass). The Mac node is the default host for it. A gate without that record is not GO.

### R5.6 Slices after revision 5

| Slice | Repo | V1 | Waits on |
|---|---|---|---|
| 1a (A1 only, E7 as sentry) | engine | yes | nothing |
| 1b-ii-d (designed reroutes, E12, E13 allowlist, zero-count gate) | engine | yes | nothing |
| 1c (A5) | engine | yes | 1b-ii-d |
| E-CB (`COMPILED_BACKENDS` export) | engine | yes | nothing |
| R-rel (engine release) | engine | yes | E-CB (1a, 1b-ii-d, 1c may ride a later release) |
| R-abi (`native-v0.2.0`, ABI 4) | engine, owner | yes | R-rel revision |
| R-pin (CLI repin, T3) | CLI | yes | R-rel, R-abi |
| 2-cli-a (label and decline) | CLI | yes | R-pin |
| 1b-ii-c (`_native_outlook.py`, E9) | engine | owner call, recommended 1.x | 1b-ii-b |
| 2-cli-b (J3 removal) | CLI | owner call, recommended 1.x | 1b-ii-c release, CLI PR 412 |

Row closes after 1a, 1c and 2-cli-a are merged and released, if the owner moves 1b-ii-c and 2-cli-b to 1.x.

## Revision 6 (2026-12-02): redesign after Codex NO-GO on revision 5

Codex reviewed revision 5 (`f7b874cbb`) and gave NO-GO. The 2-round cap was reached, so a Fable advisor gave this redesign. **This section wins over all earlier text, including Revisions 4 and 5.** Anchors: engine `origin/main` `8db3ab01e`, CLI `origin/main` `7b56e5f7`.

### R6.1 Design

1. **One truth: the per-column `executed_backend`.** `route_summary` reads all four writers: unified-slice nodes, chunked columns, and the out-of-core and sequential disposition entries (out-of-core: `execution/out_of_core/_hash_run.py:93-99`, `:501-540`, metric map through `:545`; sequential: keys declared at `execution/_sequential_native_ops.py:116-123`, written at `execution/_sequential_native.py:654-670`). Today it reads only the first two (`execution/pipeline/_route_summary.py:262-272`).
2. **Fix the false writer.** On the slice and the chunked lane, `text_redact` and `text_mask` report `arrow_python` after they call the Rust detector. Use the out-of-core `text_redact` rule (`execution/out_of_core/_text_redact_native.py:112-120`): an admitted column that made a compiled call reports `rust_companion`.
3. **The engine classifies; the CLI prints.** `RouteSummary` gains two defaulted primitive fields:
   - `compiled_kernel_ran: bool`
   - `backend_mix: "compiled" | "arrow" | "mixed" | "python" | None`

   The CLI maps `backend_mix` to the R4.4 label words. `state` is `native` only when `compiled_kernel_ran` is true. `post_run_verify` reads `compiled_kernel_ran`, not the label. The CLI holds no backend names.
4. **Delete the CLI eligibility copy, with no replacement.** Delete:
   - `static_native_eligibility`, `_NATIVE_STRATEGIES`, `_COMPANION_DEPENDENT_STRATEGIES`, `_NATIVE_SOURCE_FORMATS` and `_has_when_gate`
   - the default-intent pre-run refusal (`src/decoy/_native_gate.py:379-402`)
   - the preflight `native.eligibility` line (`src/decoy/cli/preflight.py:561-581`)

   The `--native` pre-gate keeps only the companion probe. There is no `_native_outlook.py`.

### R6.2 Slices in build order

| Slice | Repo | Files | Size | Gate or proof |
|---|---|---|---|---|
| E-EV | engine | `execution/native/_kernels_scalar.py`; `execution/native/_operator_step.py:343-372`; `execution/native/_chunked_evidence.py:120-138` (a compiled call wins in the merge); `execution/native/_chunk_masking.py:268-273`; `execution/_unified_slice_evidence.py:138-155`; `execution/pipeline/_route_summary.py`; `docs/compatibility-contract.md`; changelog fragment | about 90 source, 220 test | Tests below |
| N-ver | engine | `decoy-engine-native/pyproject.toml:7` and `Cargo.toml:3` to 0.2.0, plus `Cargo.lock` | tiny | `bash scripts/release/native_release_checks.sh check-version --expected 0.2.0 --native-dir decoy-engine-native` exits 0 |
| R-rel + R-abi | engine, owner | Engine tag, and the owner's `native-v0.2.0`, on the same commit | release only | After E-EV and N-ver; wait for the signed wheels |
| R-pin | CLI | As R5.3 | as R5.3 | T3 at its merge head; bundle `smoke_native_route` run recorded in the PR body |
| 2-cli | CLI | See below. One PR, net negative | net negative | R4.7 tests listed below |

**E-EV tests.**
- A `text_redact`-only job, once with the kernel active and once with it bypassed.
- A mask-only FK `fpe` job on the out-of-core route.
- One case per `backend_mix` value. This replaces CLI C9.

**E-EV builder checks before coding.** Record the results in the PR body:
- the `quality_metrics` key path of the out-of-core and sequential disposition entries;
- whether `native_text_mask` makes a compiled call on main;
- which existing tests or signed-evidence baselines pin `arrow_python` for `text_redact` (list each rewrite).

**2-cli files.**
- `src/decoy/_native_gate.py`: R6.1 points 3 and 4. In `_chunked_route_label`, an admitted table with no compiled call is not labeled "pandas".
- `src/decoy/cli/run/_render.py`: the `Declined` fact and `native_route.declines`.
- `src/decoy/cli/run/_execute.py:507-515` and `src/decoy/api.py:655-663`: verify on `compiled_kernel_ran`.
- `src/decoy/cli/explain.py`.
- `src/decoy/cli/preflight.py`: rebase against open CLI PR 412.
- Tests: `tests/unit/test_native_gate.py:78-261`, `tests/e2e/test_source_format_dispatch.py:423-438`, `tests/e2e/test_preflight_native.py`, `tests/unit/test_chunked_route_labels.py:58-62`.

**2-cli tests.** R4.7 C1 to C3, C5 to C8, C10 and C11 stay. C9 moves to the engine (E-EV). R5 items 6 and 7 stay: the `explain.py` cap of 800, and the local companion-present run recorded in the PR body.

### R6.3 Dropped and moved

- **Dropped:** E-CB (no root export), 1b-ii-c, 2-cli-b. The R6.1 deletion replaces them.
- **Moved to 1.x, pending the owner:**
  - 1b-ii-d and 1c. The catch-all already records `slice_runtime_reroute`, so the card stays true.
  - 1a. The only production caller of `compile_physical_plan` runs after the route is chosen, and the card reads `execution_mode`.
  - Codex findings 5 and 6 move with 1a and 1c.

### R6.4 Codex findings on revision 5

| Finding | Disposition |
|---|---|
| 1 | Closed by E-EV |
| 2 | Closed by N-ver |
| 3 | Closed by the R6.1 deletion |
| 4 | Closed by `compiled_kernel_ran` plus the 2-cli label fix |
| 5, 6 | Move to 1.x with 1a and 1c |
| 7 | Gone with E-CB |
| 8 | V2-LOG |

### R6.5 Open owner calls (the builder follows the recommendation until answered)

- **A. A present but broken companion on a default run.**
  - Recommended: run on Python with the fallback warning and the `Declined` fact. `--native` still refuses.
  - Alternative: one engine field (the first decline is a not-installed code), and refuse after the run, before the write. About 20 lines.
- **B. Move 1a to 1.x.** The owner put A1 in this row on 2026-11-23 (amendment A1). Recommended: 1.x, for the reason in R6.3.

### R6.6 Build requirements (Codex post-cap)

Codex checked revision 6 (`a7f6cfd5d`) after the review cap: findings 1 to 4 addressed, three new V1 items. The plan takes no more review rounds. The items below are binding on the named slices, and the gate checks each one. Anchor corrections from the same check are fixed in R6.1 above: the default refusal is at `_native_gate.py:379-402`, the out-of-core metric map runs through `_hash_run.py:545`, and the sequential keys are declared at `_sequential_native_ops.py:116-123` and written at `_sequential_native.py:654-670`.

**B1 (2-cli). `--chunked --native` must not publish without a compiled call.** R6 removes the chunked refusal (`_native_gate.py:334-337`). After that, an Arrow-only run reaches `cli/run/_execute.py:436-458` and delivery, and the verifier at `:515` runs only on the plain branch.
- Requirement: on the chunked branch, verify `compiled_kernel_ran` from the exhausted stream evidence before publication. A run with no compiled call is refused, as `--native` refuses on the plain branch.
- Test: with a healthy probe, an Arrow-only `--chunked --native` job is refused, and no output file exists afterwards.

**B2 (E-EV). An empty out-of-core batch must not create evidence.** `out_of_core/_text_redact_native.py:224` and `out_of_core/_text_mask_native.py:250` increment `native_calls` before the Python wrapper runs. A zero-row batch makes no Rust call.
- Requirement: count only actual calls. Feed the real call result back to both writers.
- Test: an empty out-of-core batch gives no positive evidence.

**B3 (E-EV). Sequential evidence reads the writer's registered keys.**
- Requirement: read the disposition keys that `_sequential_native.py:654-670` registers, not a hand list. That set includes `sequential_group_key` (`_sequential_native_group_key.py:57`). Treat the `mixed` REMAP disposition (`_sequential_native_decisions.py:97-108`) as positive evidence.
- Test: a sequential job with only `group_key` columns reports `compiled_kernel_ran`.

**E-EV acceptance (added to R6.2).**
- In the same run, assert the observed call counts, the per-column backends, `compiled_kernel_ran` and `backend_mix`.
- Cover:
  - `text_redact` and `text_mask`, each with the kernel active and bypassed, on both the slice and the chunked lane;
  - active and idle chunks in both orders;
  - an empty out-of-core batch;
  - a sequential `group_key`-only positive.
- Mutations, run on the final head. Each must turn a test red:
  - suppress a real call's evidence;
  - count an empty wrapper call;
  - let the last idle chunk win the merge;
  - omit the group-key disposition.
