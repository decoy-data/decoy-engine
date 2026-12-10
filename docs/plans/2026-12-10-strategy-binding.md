Status: proposal

# Strategy binding: shared holders, facts and admission for mask strategies; a named allowlist for per-route apply

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN: guarantee, size, design notes, choke point, placement, established solutions; Proportion; the review cap), `risk-and-exceptions.md`, `cross-cutting-concerns.md`, `architecture.md`, `refactoring.md`, `reuse-first.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"); the routing 1.x plan (`origin/plan/routing-1x`, `docs/plans/2026-12-10-routing-1x.md`, sections 2, 3.2, 4, 5, 6, 10); `plan-lint`.

Owner: Cam. Author: Architect role. Date: 2026-12-10. Revision 3 (a redesign after the two-round review cap, section 0). Base: engine `origin/main` `696a0b5c0` (0.28.14).

Anchors: a path with no prefix is under `src/decoy_engine/`. `tests/` and `scripts/` are repository paths. Line numbers are at `696a0b5c0`. "Routing plan" is the routing 1.x plan named above.

How this audit was made: by reading `origin/main` in a fresh worktree with `git grep`, and one `graphify query` on the cached graph. No test was run. Every "agree today" statement below comes from reading the code. Each one names the test that would prove it, or says that no test does.

Risk: every slice is R1. No slice changes which code masks a column, how a route calls its kernel, or what a route checks and refuses. This document changes no source.

Guarantee: no slice changes a masked value, a schema, a warning, a row error, a refusal, a metrics key, a reason text, a loader call count or a public name. Non-goals: one apply function for every route; one parameter reader for every route; deleting the per-strategy modules of SEQ or OOC; making any new cell native; the Python handlers; generation.

## 0. Revision 3: what changed and why

**The class.** Review round 2 (Codex, on `69943d2f6`, with a Dennis cold read that agreed) found six defects, all of one class: revisions 1 and 2 forced SEQ and OOC through family A's one apply function and one parameter reader, and those cannot carry behavior that differs by route on purpose. Round 1 found the same class in other places (kernel load timing, result codes, table-level gates). Patching each case did not converge.

**The redesign.** The plan now shares only what is the same on every route: kernel holders, copied facts, and column-level type admission. Each route keeps its own apply, its result check and its refusal order. The differences that justify that are written down once, per strategy, as an allowlist with a guard (section 4). Unifying the apply of one strategy is left to a later plan per strategy.

| Round 2 finding | Closed by |
|---|---|
| B4b: OOC `bucket_perturb` must refuse an unparseable cell before publication | the slice is removed; OOC keeps `native_bucket_perturb_array` (`execution/out_of_core/_bucket_native.py:265`). Allowlist row A-4. B0 pins the refusal |
| B5b: SEQ typed `date_shift` works on the pandas partition and restores cells | the slice is removed; SEQ keeps `date_shift_column` (`execution/_sequential_native.py:532`). Allowlist row A-5. B0 adds the typed SEQ suite to its witnesses |
| B2c and B5c: faker positional REUSE comes from the seed-aware resolver; admission needs the live registry and per-variant kernels | the slices are removed; no route's faker admission or selection is touched. Allowlist row A-6 |
| B3: hash `truncate` is normalized before `hash_array` on the Python and relation paths | B3a makes the rule one function and keeps each of the four normalization points where it is. `HashParams.truncate` stays raw. B0 pins widths zero, negative and valid, parent and child keys, Python path included |
| B4 and B5a: five result contracts with different containers and different fpe check orders; REMAP bypasses `native_column` | the slices are removed; every result check stays in its route as written. Allowlist rows A-1, A-2, A-7. B0 pins a chunked string result and a result with both a row error and a bad shape |
| B2c and B6: the three resident-type fields still have live readers | no field is deleted in this plan. `source_types` is added beside them for `hash` only (B4); folding is a later slice, after the last reader moves |
| Log: load counts in a mixed run | no shared once-per-run loader is added. Routes keep their load blocks; one holder type replaces seven (B2). B0 records ordered loader attempts for mixed tables |
| Log: evidence, admission evidence, guard coverage, reason claims, fan-out, F29 keys | 5.2 (B0 scope), section 4 (guard methods), sections 12 and 6.1 |

## 1. Summary

The concern is confirmed, with one correction and one limit.

The correction: the compiled kernels are shared. Each route ends in the same leaf function. What is repeated is the layer between the route and the leaf, the binding. There are three native bindings and one Python one.

| Family | Routes | Spec | Parameters | Apply |
|---|---|---|---|---|
| A, operator registry | CH, MIX, US (and FKCH after F1) | `OperatorSpec` (`execution/_operator_registry.py:61`) | `resolve_operator_params` (`execution/native/_operator_params.py:247`) | `run_kernel_step` (`execution/native/_operator_step.py:291`) |
| B, sequential seam | SEQ (and FF after P2) | `NativeOp` (`execution/_sequential_native_ops.py:145`), table `_OPS` (`execution/_sequential_native.py:150`) | eight `*Call` classes (`execution/_sequential_native_ops.py:164-219`), filled by each handler | `NativeOp.apply`, plus one method per strategy (`execution/_sequential_native.py:307-558`) |
| C, out-of-core | OOC | none; an `if` ladder (`execution/out_of_core/_mask.py:121-205`) | a config class per strategy | `native_<strategy>_array`, one module per strategy |
| D, Python handlers | FF, FKCH, and every decline | `SCALAR_HANDLERS` (`execution/_strategies/__init__.py:73-101`) | inside each handler | the handler |

The limit, learned in two review rounds: part of that repetition is not duplication. SEQ works on pandas cells and restores them, OOC has no row-error channel and must refuse, each route accepts a different result container and fails in a different order. A single apply path cannot carry those (section 4 lists them). So the binding is repeated in two kinds of places: places where every route means the same thing, and places where it does not. This plan removes the first kind and names the second.

Findings:

1. No case was found where two routes give different bytes for the same admitted input.
2. Six places were found where routes differ in what they admit, how they name a decline, or how they type a batch (2.4). None has a test that states the difference as a cross-route fact.
3. Eleven facts are copied in two to six places with no test that ties the copies (2.5).
4. The import cycle has one root: kernel holders and admission functions were put in a route package (`out_of_core`), and a second route (SEQ) imports them at 8 sites (2.6).
5. Cost of the pattern, measured: a new native strategy on OOC is a module of 247 to 344 lines (six exist, 1,697 lines, plus `_hash_native.py` at 100), and on SEQ a method, a call class, an admit function and an apply function (60 to 100 lines). This plan does not remove that cost. It makes the cost a recorded decision per strategy.

Eight slices and one optional slice (section 6). Estimated net effect: about 100 to 150 source lines removed. The gain is not line count: it is three test nets over SEQ and OOC that do not exist today, no cross-route import, each copied fact in one place, the hash type rule as one table, and a guard that stops a new per-route apply from being added without a stated reason.

## 2. Audit

### 2.1 Where each concern is, per route

"Shared" means one function that every listed route calls. "Repeated" means each route has its own code.

| Concern | Shared today | Repeated today |
|---|---|---|
| Compiled kernel (leaf) | all native routes call the same leaf functions in `execution/native/` | none |
| Kernel load and holder | the loaders (`load_compiled_crypto_kernel` and three more) | the lazy-load blocks: `SeqNativeRun._kernel` (`execution/_sequential_native.py:184-191`), six methods in `execution/out_of_core/_hash_run.py:264-330`, the probes in `execution/native/_dispatch.py:514-553`. Family A also loads the hash and fpe kernels inside the leaf on every call, self-test included (`execution/native/_kernels_keyed.py:62`, `execution/native/_fpe_ext.py:337`). Seven two-field holder classes: `BoundHashKernel` (`execution/out_of_core/_hash_native.py:41`), `BoundIndexKernel` (`execution/out_of_core/_categorical_native.py:51`), `BoundFpeKernel` twice (`execution/_sequential_native_ops.py:232`, `execution/out_of_core/_fpe_native.py:67`), `BoundRawHexKernel` (`execution/_sequential_native_group_key.py:60`), `BoundTextMaskKernel` (`execution/out_of_core/_text_mask_native.py:103`), `BoundTextRedactKernel` (`execution/out_of_core/_text_redact_native.py:83`) |
| Admission, config half | the route-neutral predicates in `execution/native/_operator_config_rejections.py` (`categorical_config_rejection:64`, `bucket_perturb_config_rejection:85`, `date_shift_config_rejection:225`, `group_key_config_rejection:347`, `text_redact_config_rejection:390`, `fpe_checksum_config_rejection:448`, `text_mask_config_rejection:460`) | the ladders that call them: `execution/native/_requirements.py:503-537`, `execution/native/_plan.py:325-372`, the SEQ `_<strategy>_admit` functions (`execution/_sequential_native_ops.py:239-470`), the OOC `decline_reason` functions (one per `_<strategy>_native.py`) |
| Admission, type half | `string_source_type_rejection` (`execution/native/_real_type_admission.py:204`) for the string-only strategies | the type sets: `unified_resident_types` on the spec (US), `is_admitted_native_hash_type` (CH), `decline_reason` in `execution/out_of_core/_hash_native.py:50` (SEQ, OOC), the per-strategy ladder in `execution/native/_real_type_admission.py:318-380` (CH) |
| Parameter derivation | `resolve_operator_params` for CH, MIX, US | SEQ: each handler resolves its config and fills a `*Call`. OOC: `TextMaskConfig` (`execution/out_of_core/_text_mask_native.py:54-86`), `TextRedactConfig` (`execution/out_of_core/_text_redact_native.py:50`), `FpeConfig` held on the decision, and inline reads in `execution/out_of_core/_mask.py:182-195` |
| Apply call | `run_kernel_step` for CH, MIX, US (callers: `execution/native/_chunk_masking.py:218`, `:233`; `execution/physical/_shadow_operators.py:374`, `:393`) | SEQ: `_<strategy>_apply` (`execution/_sequential_native_ops.py:243-470`). OOC: seven `native_<strategy>_array` functions |
| Null and type handling | inside the leaf kernels | OOC answers an empty or all-null categorical slice itself (`execution/out_of_core/_categorical_native.py:214-216`); SEQ casts an integer fpe key to text (`execution/_sequential_native_ops.py:312-314`); SEQ pins the Arrow input type (`execution/_sequential_native.py:604`); OOC pins it per batch (the `gate` method of six plan classes) |
| Result checks and codes | `fpe_fail_closed_error` | "one string per input row" is checked in four OOC functions and one SEQ function, with five codes (section 4, rows A-1, A-2, A-7); family A does not check at this layer |
| Decline codes | the reason registry (`reasons/route/`) | raw f-string reasons written twice: `fpe_requires_namespace_stays_python`, `fpe_config_stays_python`, `fpe_source_type_not_string` (`execution/_sequential_native_ops.py:262-297`, `execution/out_of_core/_fpe_native.py:54-62`) |
| Metrics and evidence | none | `StepResult.ran` (A); `ColumnDecision.entry` (`execution/_sequential_native_decisions.py:71`) (B); six `<Strategy>ColumnDecision.entry` methods and `HashColumnDecision` (C). The metrics keys are frozen surfaces and stay; the record types behind them are copies |

The OOC copies are close to textual. After the strategy name is replaced, the decision class, plan class and `decide_table` of `_fpe_native.py` and `_categorical_native.py` differ in about 13 of 113 lines, and those of `_fpe_native.py` and `_text_redact_native.py` in about 10 of 113.

### 2.2 Per strategy

K kernel holder, A admission, P parameters, X apply call, N null and type handling, D decline or error codes, M metrics. "x3" means three copies.

| Strategy | Native routes | Bindings | Shared | Repeated | Live disagreement |
|---|---|---|---|---|---|
| `passthrough` | all (carried) | A, C, D | leaf | X x3 (`execution/native/_operator_step.py:323`, `execution/out_of_core/_mask.py:179`, handler) | type domain differs by route, by design |
| `redact` | all | A, C, D | `kernel.redact_array` | P: the default `"REDACTED"` is a literal at 5 sites (2.5) | none |
| `truncate` | all | A, C, D | `kernel.truncate_array` | P: two readers of `from_end` and `keep` (`execution/_strategies/_truncate.py:45`, `execution/native/_operator_params.py:231-277`) | none |
| `hash` | CH, MIX, SEQ, OOC, US | A, B, C, D | leaf; `is_admitted_native_hash_type` under SEQ and OOC | K x5, A: three type sets, P: truncate rule x4, X x2 (`native_keyed_hash`, `native_hash_array`), D: two texts | yes: D1, D2, D3 in 2.4 |
| `fpe` | CH, MIX, SEQ, OOC, US | A, B, C, D | leaf; checksum rule (pinned by `tests/sentry/defects/routing/test_fpe_checksum_one_rule.py`); `fpe_fail_closed_error` | K: two holders, A: gate order written twice, P: defaults read at 3 sites, X x3 (`execution/native/_operator_step.py:369`, `execution/_sequential_native_ops.py:315`, `execution/out_of_core/_fpe_native.py:213`), D: two result codes | by design only: SEQ admits an integer source for a key column (`execution/_sequential_native_ops.py:282`) |
| `categorical` | CH, MIX, SEQ, OOC, US | A, B, C, D | leaf; SEQ reuses the OOC admission (`execution/_sequential_native_ops.py:339`) | X x3, N: OOC short-circuit | yes: D4 |
| `bucket_perturb` | CH, MIX, SEQ, OOC, US | A, B, C, D | leaf; SEQ reuses the OOC admission (`execution/_sequential_native_ops.py:369`) | X x3, M: preserved-row count x3 | none |
| `date_shift` | CH, MIX, SEQ, US | A, B, D | leaf; `date_shift_config_rejection`; the window reader (pinned by `tests/sentry/test_date_shift_window_reader.py`); all routes agree on jitter (`tests/parity/test_date_shift_jitter_routes.py`) | X x2: SEQ calls the leaf itself because `NativeOp.apply` cannot carry its result (`execution/_sequential_native_ops.py:492`, `execution/_sequential_native.py:531`) | none. Named in 64 `execution/` modules, 30 of them three times or more |
| `faker` | all (pool select) | A, B, C, D | `sample_faker_array` and the positional form (`execution/native/_operator_step.py:81`, `:144`); the provider allowlist is one spec field, read through five aliases, pinned by `tests/sentry/defects/test_faker_native_allowlist_total.py` | A: four modules (`native/_faker_deterministic_admission.py`, `native/_faker_positional_admission.py`, `sequential/_faker_admission.py`, `out_of_core/_faker_native.py`), K x3 | yes: D5 |
| `text_redact` | CH, MIX, SEQ, OOC, US | A, B, C, D | `splice_text_redact`, `text_redact_config_rejection` | P x4 (handler, `execution/native/_operator_params.py:270`, `execution/out_of_core/_text_redact_native.py:50`, `execution/out_of_core/_mask_group_b.py:228`), X x3, M: "kernel ran" counted three ways | none |
| `text_mask` | CH, MIX, SEQ, OOC, US | A, B, C, D | `native_text_mask`, `text_mask_config_rejection` | P x4 (`execution/_strategies/_text_mask.py:127-150`, `execution/native/_operator_params.py:279-303`, `execution/out_of_core/_text_mask_native.py:70-86`, `execution/out_of_core/_mask_group_c.py:246-256`), X x3 | harmless: D6 |
| `group_key` | CH, MIX, SEQ, US | A, B, D | leaf | SEQ has its own module with two placeholder functions that only raise (`execution/_sequential_native_group_key.py:72-82`), a second sign that `NativeOp` is too narrow | none |
| `bucketize`, `top_code` | CH, MIX | A, D | one binding (`execution/native/_operator_step.py:324-329`), in `_CHUNKED_ONLY_SPECS` (`execution/_operator_registry.py:332`) | nothing yet; four routes have no binding | none |
| `code_set` | OOC (Arrow map) | C, D | none | a second implementation on OOC only (`execution/out_of_core/_mask_group_c.py:335`); no spec | not compared |
| the other ten | none | D | one handler each | none | none |

### 2.3 What a test pins today

- US against CH, kernel arguments and literals, for the operators its recorder lists (`tests/native/_r1b_support.py:49`; `fpe` and the two text operators are not on it): `tests/native/test_r1b_cross_route_kwargs.py`. This is the model for net 2.
- OOC against SEQ, output per admitted strategy: `tests/parity/test_out_of_core_route_seam_parity.py:431`, `:583`.
- Each route against the Python handler: the `tests/parity/test_phase_d_*` and `test_ooc_*` files, one family per route and strategy.
- SEQ or OOC against CH or US: nothing compares them directly. They meet only through "equals the Python handler".
- Admission across routes: nothing. Each route's reasons are pinned in that route's own test file (`tests/parity/test_phase_d_fpe_int_key_seq.py:565-568`, `tests/parity/test_ooc_fpe_native_routing.py:225-235`).

### 2.4 Places where routes can already disagree

| # | Strategy | Routes | Difference | Where | Pinned by a test? |
|---|---|---|---|---|---|
| D1 | `hash` | CH against SEQ and OOC | a timezone-aware timestamp source is admitted to the kernel by the CH type rule and declined on SEQ and OOC | `execution/native/_requirements.py:113-117`; `execution/out_of_core/_hash_native.py:50-56` | SEQ and OOC side only (`tests/parity/test_phase_d_d1a_hash_disposition.py:190`). No test states the two rules together. The routing plan lists it under OOC-NATIVE-GAPS |
| D2 | `hash` | US against CH against SEQ and OOC | three admitted type sets: US `{string, int64}`; CH the kernel set (`execution/native/_requirements.py:98`); SEQ and OOC the same set without timestamps | `execution/_operator_registry.py:219`; `execution/native/_requirements.py:98-117`; `execution/out_of_core/_hash_native.py:54` | each alone |
| D3 | `hash` | CH against SEQ and OOC | the same cause has two reason texts: `hash_input_type_not_native:<col>:<type>` and `hash_input_type_not_native_admitted:<col>:<type>`. Also a SEQ run can raise the code `OUT_OF_CORE_HASH_NATIVE_RESULT_INVALID`, because SEQ calls the OOC function | `execution/native/_requirements.py:423`; `execution/out_of_core/_hash_native.py:55`, `:83`; `execution/_sequential_native_ops.py:244` | the texts are frozen in the reason baseline; the wrong route name in the code is not tested |
| D4 | `categorical` | OOC against CH and US | an all-null batch is null-typed on OOC and `string` on CH and US. Each matches its own route's Python reference, and the sink casts | `execution/out_of_core/_categorical_native.py:214-216`; `execution/native/_operator_step.py:436-448` | per route |
| D5 | `faker` | OOC against SEQ | with no companion, OOC still selects with the Python reference index kernel; SEQ hands the column to the Python handler. Same values, different evidence | `execution/out_of_core/_hash_run.py:284-303`; `execution/_sequential_native.py:184-191` | per route |
| D6 | `text_mask` | OOC against CH and US | an empty `per_detector_strategy` reaches the kernel as `None` on OOC and `{}` on CH and US. The kernel treats both the same | `execution/out_of_core/_text_mask_native.py:80`; `execution/native/_operator_step.py:355`; `execution/native/_kernels_scalar.py:389` | no |

None of these is a wrong-output defect today. D1 to D3 are the kind that turn into one: a builder who widens the hash type set for one route has three places to edit and no test that says the other two exist.

### 2.5 Facts copied with no test that ties the copies

| Fact | Copies |
|---|---|
| hash `truncate` rule (a positive integer, else the full digest) | `execution/_strategies/_hash.py:39-42`, `execution/out_of_core/_mask.py:194-195`, `execution/out_of_core/_relation.py:577-580`, `execution/native/_kernels_keyed.py:61` |
| `redact_with` default `"REDACTED"` | `execution/_strategies/_redact.py:29`, `execution/native/_operator_params.py:268`, `execution/out_of_core/_mask.py:182`, `:245`, `execution/_chunked_group_key.py:183` |
| text token default `"[REDACTED]"` | `execution/_strategies/_text_redact.py:57`, `execution/_strategies/_text_mask.py:136`, `execution/out_of_core/_mask_group_c.py:254`, `execution/out_of_core/_text_mask_native.py:48`, `transforms/text_mask.py:128` |
| `text_mask` config reading | four sites (2.2) |
| `text_redact` detector list reading | four sites (2.2) |
| fpe config defaults | `execution/native/_crypto_ext.py:158-166`, `execution/native/_operator_params.py:307-317` (its comment says "the same defaults"), `execution/out_of_core/_mask_group_b.py:99` |
| fpe gate order (checksum, namespace, config, source type) | `execution/_sequential_native_ops.py:255-279`, `execution/out_of_core/_fpe_native.py:42-63`. Each docstring says it matches the other |
| truncate `from_end` to `keep` | two sites (2.2) |
| `BoundFpeKernel` | two sites (2.1) |
| the pinned-type batch gate | six `Table<Strategy>Plan.gate` methods |
| the "kernel unavailable" lazy load | three blocks (2.1) |

R1b covers the US and CH copy of a parameter fact for the operators it records. Nothing covers SEQ or OOC.

### 2.6 The import cycle, at its root

`execution/out_of_core/_fpe_native.py:67-71` defines a second `BoundFpeKernel` and says why: the sequential module "imports this package, so importing it back would be circular". The holder is a symptom. The cause is that route-neutral pieces were put in a route package:

- SEQ imports OOC at 8 sites: `execution/_sequential_native.py:115`, `:116`; `execution/_sequential_native_group_key.py:45`; `execution/_sequential_native_ops.py:66`, `:69`, `:72`, `:75`; `execution/sequential/_faker_admission.py:30`. It takes two holders, three admission functions, one apply function and a reason constant.
- So OOC can never import SEQ, and anything SEQ owns that OOC needs must be copied.

import-linter treats `execution` as one layer (`tests/sentry/layout/test_execution_import_order.py:4-5`), so nothing reports this.

The layer that both routes already import, and that imports neither, is the companion bridge `execution/native/` (one exception: `execution/native/_pool_quality.py:41-42` imports two OOC utilities; it is listed in section 10 and not fixed here). The shared pieces belong there. The contract, stated once: `kernel/` and `execution/_operator_registry.py` are leaves; `execution/native/` may import them; a route (`_sequential*`, `sequential/`, `out_of_core/`, `native/chunked/`, `_unified_slice*`, `physical/`) may import `execution/native/` and the leaves; a route never imports another route to bind a strategy.

## 3. Proposed design

### 3.1 Established solutions

Search run: the engine first (family A, the R1b test, the route-neutral predicates), then the public docs of two engines that solve the same problem. Two pages were fetched on 2026-12-10 and say what is quoted here. The Spark RAPIDS row is from the routing plan's own citation and from memory of its source; its docs page was not reachable, so treat it as unverified.

| Problem | Source followed | How it is used |
|---|---|---|
| One definition of a function, run by any physical operator | Apache DataFusion `ScalarUDFImpl`: the required methods are `name`, `signature`, `return_type` and `invoke_with_args` ([docs.rs](https://docs.rs/datafusion/latest/datafusion/logical_expr/trait.ScalarUDFImpl.html)). Arrow compute keeps functions in one registry, and "a function is implemented by one or several kernels, depending on the concrete input types" ([Arrow compute](https://arrow.apache.org/docs/cpp/compute.html)) | the signature half only: admitted types as data on the spec (`TypeRule`). The invoke half is already family A; this plan does not extend it to SEQ and OOC, because those routes do more than invoke (section 4) |
| Per-backend admission with a recorded reason | Spark RAPIDS decides per operator and explains each fallback (routing plan 3.3; unverified detail, see above) | one type rule per strategy and route, with the reason text each route already returns |
| Repetition that hides real differences | `refactoring.md`: "DON'T replace duplication with a boundary that lacks a shared invariant". `cross-cutting-concerns.md`: a site that differs by design carries a named exemption with its reason, in a ratchet allowlist | the allowlist of section 4 and guard 2 |

No new dependency.

### 3.2 What is shared

1. **Holders and the cycle fix, by moving (B1).** `BoundHashKernel`, `BoundIndexKernel`, one `BoundFpeKernel`, the `decline_reason` functions for `hash`, `categorical` and `bucket_perturb`, `native_hash_array` (already the one checked hash call of both SEQ and OOC) and the `REASON_UNAVAILABLE` constants move from `execution/out_of_core/` to `execution/native/operators/`. Each of the three `decline_reason` functions has a different signature and result (hash: two arguments, returns a reason; categorical: three, returns `(prepared, reason)`; bucket_perturb: four, returns a reason), and the `REASON_UNAVAILABLE` constants differ between the crypto and index loaders. So each family moves into its own module with its names unchanged: `_admission_hash.py`, `_admission_categorical.py`, `_admission_bucket.py`. No module holds two definitions of one name, and the F29 move proof still sees each name kept. Importers move with them and no re-export is left behind. SEQ then imports nothing from `out_of_core`. The second `BoundFpeKernel` and its note are deleted.
2. **One holder type (B2).** The seven two-field holder classes become one frozen `BoundKernel(kernel, native_threads)`. It is a record, not a loader. Each route keeps its own load blocks, with the same loader calls in the same order and the same number of attempts: SEQ caches per strategy (`execution/_sequential_native.py:184-191`), so `categorical`, `bucket_perturb` and `date_shift` each call the index loader, and OOC probes the text loader once for `text_redact` and once for `text_mask` (`execution/out_of_core/_hash_run.py:315-330`). A set with one slot per kernel family would change those counts, so none is added.
3. **The bound-kernel argument, on hash only (B2).** `native_keyed_hash` gains an optional `kernel` argument; `None` keeps today's per-call load, which CH and US keep. `native_hash_array` calls `native_keyed_hash(kernel=bound.kernel)` in place of calling `derive_batch` itself, and keeps its result check and its code. After that the compiled hash kernel has one caller. This is proved on `hash` first because its prepared input is the same on every route; `native_fpe` gets the same argument only in a later plan.
4. **Each copied fact, once (B3a, B3b).** A fact becomes one constant or one pure function in the lowest layer that owns it, and every reader calls it at the point where that reader normalizes today.

| Fact | One site | Readers that call it, each at its present point |
|---|---|---|
| hash `truncate` rule | `hash_truncate`, moved to `kernel/` | the handler (`execution/_strategies/_hash.py:39-42`), OOC before `hash_array` (`execution/out_of_core/_mask.py:194-195`), the parent relation (`execution/out_of_core/_relation.py:577-580`), the family A leaf (`execution/native/_kernels_keyed.py:61`). `HashParams.truncate` stays the raw value |
| `redact_with` default | the constant in `execution/_strategies/_redact.py:29` | `execution/native/_operator_params.py:268`, `execution/out_of_core/_mask.py:182`, `:245`, `execution/_chunked_group_key.py:183` |
| text token default | the constant in `transforms/text_mask.py:128` | `execution/_strategies/_text_redact.py:57`, `execution/_strategies/_text_mask.py:136`, `execution/out_of_core/_mask_group_c.py:254`, `execution/out_of_core/_text_mask_native.py:48` |
| fpe gate order | `fpe_config_rejection(column, seed, context)` in `execution/native/operators/` | SEQ (`execution/_sequential_native_ops.py:255-279`) and OOC (`execution/out_of_core/_fpe_native.py:42-63`). Each keeps its own source-type check after it |
| fpe config defaults | `FpeConfig.from_mapping` (`execution/native/_crypto_ext.py:158-166`) | the fpe branch of `resolve_operator_params` (`execution/native/_operator_params.py:307-317`) builds its fields from it |

   The Python oracle readers stay as readers: the handlers, and the OOC references in `_mask_group_b.py` and `_mask_group_c.py`. They import the constants; their code is not merged with the native readers. The four readers of the `text_mask` config and of the `text_redact` detector list are not unified here; B0 pins them and section 9 logs them.
5. **Column-level type admission as data, on hash first (B4).** `TypeRule` is a frozen dataclass in `execution/_operator_registry.py`, stdlib and pyarrow only: `exact: tuple[pa.DataType, ...]` and `timestamps: Literal["none", "tz_aware", "any"]`, with one method, `admits(arrow_type)`. Membership is by equality (`any(arrow_type == t for t in self.exact)`), as the hash predicate compares today, never by hashing the incoming type: a registered `pa.ExtensionType` with `__hash__ = None` must still decline with the route's own reason (`HASH_CONFIG_REJECTED` on CH, the existing OOC text), not raise `TypeError`. B0a adds one resident column of such a type and pins each route's exact decline. `RouteName` is a `Literal` in the same module, so the leaf sentry holds (`tests/sentry/test_operator_registry_sentry.py:84-94`). The spec gains `source_types: Mapping[tuple[RouteName, str], TypeRule]`, filled for `hash` only: the CH row (the kernel set plus zone-aware timestamps) and the SEQ and OOC row (the same set, no timestamps). `is_admitted_native_hash_type` and the type half of the hash `decline_reason` read their row. Each route keeps its reason text and its structured decline. D1 and D2 become two rows that a test prints side by side. The US field `unified_resident_types` and the two faker fields are not touched: they have live readers (`execution/native/_operator_config_rejections.py:334`, `execution/_operator_registry.py:369-373`, `execution/pipeline/_text_boundary.py:41`, `execution/_unified_slice_resident_types.py:37-51`). Stop rule: if `hash` needs anything these two fields cannot state, the builder stops and reports. The descriptor never holds a callable.

### 3.3 What is not shared

Every route keeps its apply call, its parameter reading, its result check, its refusal order, its decision classes and its metrics. `run_kernel_step` and `resolve_operator_params` stay family A's. No OOC or SEQ per-strategy module is deleted, except `_hash_native.py`, whose three contents are all shared today. Table-level gates (the group_key sibling, the typed-date and `when:` gates of date_shift) stay with their routes.

### 3.4 Choke point, guard and mutation

- Choke point: `execution/native/operators/` is the only place that defines a kernel holder or a route-neutral admission predicate for a mask strategy. The rule "a route calls a kernel only through a listed site" is enforced by guard 2.
- Guard 1 (import walk over the syntax tree): no module outside `execution/out_of_core/` imports an `out_of_core._<strategy>_native` module; no `execution/native/operators/` module imports a route. B1 adds it with an empty baseline. Mutation: add one such import.
- Guard 2 (call walk, allowlist): section 4.2.
- Guard 3: every `source_types` row names a route in `RouteName`, and `hash` has a row for each route whose admission reads one. Mutation: delete the SEQ row.
- Each guard is shown red on its seeded bypass in the slice that adds it, and runs in `tests/sentry/`, which the merge gate executes.

### 3.5 Placement and design notes

| New file | Directory | CODEMAP line | Beside | First consumer |
|---|---|---|---|---|
| `__init__.py`, `_holders.py`, `_admission_hash.py`, `_admission_categorical.py`, `_admission_bucket.py` | `execution/native/operators/` (new sub-package; `execution/native/` is at its cap of 55) | "Native companion bridge": `execution/native/`, new modules in a named sub-package | `execution/native/draw/`, `execution/native/chunked/` | B1 (SEQ and OOC) |
| the three nets and their data | `tests/native/` and `tests/parity/` | execution tests | `tests/native/test_r1b_cross_route_kwargs.py` | B0 |
| the guards and `per-route-apply.json` | `tests/sentry/` and `tests/sentry/baselines/` | sentries | `tests/sentry/test_operator_registry_sentry.py` | B1, B4, B5 |

No module is added to `execution/`, `execution/native/`, `execution/out_of_core/` or `execution/_strategies/`. The new sub-package is a map change: B1 adds one "Where Things Go" row to `CODEMAP.md`.

Design notes:

- One place per fact. The pain is the list in 2.5.
- Dependency direction. The pain is the copied holder and the cycle (2.6). The shared pieces go to the layer both routes already depend on.
- Open/closed, applied narrowly: admitted types become a row. It is not applied to the apply call, because the variants do not share an invariant there (section 4).
- Not applied: no abstract base class, no protocol, no shared loader, no generic decision class.
- Named refactorings: Move Function (B1); Inline Class, seven holders into one (B2); Add Parameter with a default (B2); Extract Function and Replace Magic Literal (B3a, B3b); Replace Conditional with a data lookup (B4).
- Size: no public name is added or removed. Private names added: `BoundKernel`, `fpe_config_rejection`, `TypeRule`, `RouteName`, `OperatorSpec.source_types`. `hash_truncate` moves. Files touched are listed per slice in section 5.

## 4. The allowlist: why each route keeps its own apply

### 4.1 Route-specific behavior, per strategy

Each row is behavior that exists on main, differs between routes on purpose, and would be lost or changed by one shared apply path. These rows are the reason a per-route apply exists. They are also the checklist for any later plan that unifies one strategy.

| # | Strategy | Route-specific behavior | Where |
|---|---|---|---|
| A-1 | `hash` | The result must be a `pa.Array` of strings; the check and its code are shared by SEQ and OOC through `native_hash_array`. SEQ adds orphan REMAP minting, which calls `op.apply` outside `native_column`, and exact integer arrays for widened key columns. The OOC parent relation hashes on the Python path with a normalized width | `execution/out_of_core/_hash_native.py:59-90`; `execution/_sequential_native.py:623-655`, `:329-346`; `execution/out_of_core/_relation.py:577-580` |
| A-2 | `fpe` | OOC checks row errors before the result shape; SEQ checks the shape before row errors. Each has its own result code. SEQ casts an integer key to text, admits integer sources for keys only, and REMAP calls `op.apply` directly. Family A returns the row errors on `StepResult` and its route raises | `execution/out_of_core/_fpe_native.py:224-232`; `execution/_sequential_native_ops.py:311-330`, `:282`; `execution/_sequential_native.py:651` |
| A-3 | `categorical` | OOC answers an empty or all-null slice with a null-typed array and no kernel call. The positional variant exists on CH only | `execution/out_of_core/_categorical_native.py:214-216`; `execution/native/_operator_step.py:436-448` |
| A-4 | `bucket_perturb` | OOC has no row-error channel: a batch with an unparseable non-null cell aborts before publication with `BUCKET_PERTURB_UNPARSEABLE_NO_ROW_CHANNEL`. OOC also returns a handle for a declined column when `preserve_values` is active, so the Python path can count preserved rows. SEQ partitions the pandas series, sends unparseable cells to the row-error channel and has its own out-of-range refusal. Family A returns error positions on `StepResult` | `execution/out_of_core/_bucket_native.py:265`, `:173-176`; `execution/_sequential_native.py:375-413`, `:134` |
| A-5 | `date_shift` | SEQ partitions the original pandas series, may hand the kernel no Arrow array, and restores untouched cells from that series. An object cell holding an integer must become a row error, not a date. Family A needs an Arrow source and builds the partition inside the step. OOC declines the strategy | `execution/_sequential_native.py:512-556`; `execution/native/_operator_step.py:500-511`; `tests/parity/test_date_shift_typed_seq.py:220` |
| A-6 | `faker` | Family A takes positional REUSE parameters from a separate seed-aware resolver. SEQ resolves the effective selection namespace, the row offset and the gate positions from the handler context, reads the live provider registry, needs a different kernel per variant, and declines after the pool is built if it holds non-strings. OOC falls back to the reference index kernel, counts selects and runs computed draws | `execution/native/_operator_params.py:405-407`; `execution/_sequential_native.py:415-445`; `execution/sequential/_faker_admission.py:100-112`; `execution/out_of_core/_hash_run.py:284-303` |
| A-7 | `text_redact`, `text_mask` | OOC accepts a string `ChunkedArray` as a result, which the text bridge returns when the output passes one array's offset limit; hash and fpe do not. Each has its own result code on OOC and none on SEQ. Sub-floor notices are summed per table on OOC and per column on SEQ. "The kernel ran" is counted differently on each route | `_arrow_types.py:271`; `execution/out_of_core/_text_redact_native.py:240-252`, `execution/out_of_core/_text_mask_native.py:268-285`; `execution/_sequential_native.py:447-492` |
| A-8 | `group_key` | SEQ reads a sibling column and has its own admission, module and raw-hex holder | `execution/_sequential_native_group_key.py:94-207` |
| A-9 | `code_set` | OOC only: an Arrow dictionary map over the Python corpus selector, with corpus evidence | `execution/out_of_core/_mask_group_c.py:335` |

`passthrough`, `redact` and `truncate` call the shared Arrow kernels in `kernel/` from every route and need no row.

### 4.2 Guard 2: no new per-route apply without a row

- The walk: every module under `execution/` and outside `execution/native/`. It finds calls to the leaf kernel functions (`native_keyed_hash`, `native_fpe`, `native_categorical`, `native_categorical_positional`, `native_bucket_perturb`, `native_date_shift`, `native_group_key`, `splice_text_redact`, `native_text_mask`, `sample_faker_array`, `sample_faker_array_positional`, `native_hash_array`) and calls to the kernel-holder methods `.derive_batch(`, `.run(`, `.derive_index_batch(`, `.derive_position_index_batch(` and `.derive_hex_raw_batch(` (`execution/native/_index_ext.py:109`, `:119`; `execution/native/_group_key_ext.py:93`).
- The allowlist: `tests/sentry/baselines/per-route-apply.json`. One entry per site found on main: file, function, callee, the strategy and the row of 4.1 that justifies it. The test fails when the walk finds a site with no entry, and when an entry names no row. The list may shrink freely; it grows only with a new row in 4.1 of the plan that adds the strategy, reviewed like any plan.
- Seeded mutations, each shown red in B5: a call to `native_categorical` from a new function in a route module; a call to `bound.kernel.derive_index_batch` from a route module; an entry with an empty row field.
- The realistic bypass this catches is the one in the routing plan's backlog: a new strategy bound on SEQ or OOC by copying a neighbor module. Catching every spelling of an indirect call is follow-up work.

## 5. Proof that bytes stay identical

### 5.1 Reuse inventory

- The boundary corpus of routing slice C0 (`feat/routing-c0`, in progress): `run_pipeline` scenarios, `scripts/check_boundary_diff.py`, `assert_same_result`. Every B slice has the budget "none".
- The r3 baselines: 33 success scenarios and 21 failure traces (`tests/unit/execution/_r3_scenarios.py:537`, `:982`).
- The R1b recorder (`tests/native/_r1b_support.py:49`), for the US and CH operators on its list. It does not record `fpe` or the two text operators.
- The per-route parity suites under `tests/parity/` (177 files) and `tests/native/`. The five files the round 2 review named as existing witnesses: `tests/parity/test_phase_d_d1b1_bucket_native.py`, `tests/parity/test_date_shift_typed_seq.py`, `tests/parity/test_phase_d_faker_seq.py`, `tests/parity/test_phase_d_fpe_int_key_seq.py`, `tests/unit/execution/strategies/test_faker_computed_variant.py`.
- `scripts/check_pure_move.py` and the move proof of the layout sentries (`tests/sentry/layout/_moves.py:8`) for B1.
- `tests/sentry/layout/` (fan-out, import order) and the reason sentries.

### 5.2 Hostile corpus and acceptance tests, written first

The corpus has about one scenario per route and lane. It does not cover each strategy on each route, and it does not see admission. B0 adds three nets, green on main, before any source moves. They are the lasting gain of this plan: every later row that touches SEQ or OOC binding can use them.

- **Net 1, admission.** For each route's admission entry, each of the 14 operators, about 20 Arrow types (the string types, the integer widths, bool, floats, date32, timestamps with and without a zone and in two units, null, dictionary) and each config variant that changes admission. Recorded at the route entry as the route returns it: the reason text on SEQ and OOC; the structured decline (code, text, table, column) on CH and MIX. Extra cells: two competing refusal causes on one column, a missing schema guarantee, and pandas metadata that is not the identity (`execution/native/_real_type_admission.py:259`, `:345`). D1 to D3 appear as recorded rows.
- **Net 2, kernel calls for SEQ and OOC.** Recorded at the compiled-kernel object: fake kernels are injected through every loader a route uses (`load_compiled_crypto_kernel`, `load_compiled_fpe_kernel`, `load_compiled_index_kernel`, `load_compiled_raw_hex_kernel`, `load_text_redact_kernel`, `load_text_span_splice`, `load_splice_kernel`). Each records the method called, its arguments and the returned output or the refusal raised. It also records the ordered list of loader attempts, failed ones included, for single-strategy tables and for mixed tables (`categorical` with `bucket_perturb` and `date_shift` on SEQ; `text_redact` with `text_mask` on OOC; `faker` with `categorical`). The OOC faker select count is recorded as a number, because the entry shows only whether it is above zero (`execution/out_of_core/_faker_native.py:127`).
- **Net 3, evidence.** For each strategy on SEQ and on OOC, the column's disposition entry and the `quality_metrics` blocks of a `run_pipeline` job, for these cases: a normal column, an all-null column, an empty table, a declined column (each decline family), the companion absent, and an idle text column.
- **Cells for the round 2 findings**, each pinning the output or the exact refusal on main:
  - OOC `bucket_perturb`: a batch with one valid date and one unparseable cell is refused and nothing is published; an empty and an all-null batch are null-typed; a declined column with `preserve_values` reports its preserved rows.
  - SEQ typed `date_shift`: an object cell holding `10957` becomes a row error; a sentinel datetime keeps its time of day.
  - `faker` on SEQ, pooled and computed: duplicate inputs, a sparse `when:`, a rebound provider, and each single-kernel outage.
  - `hash` width zero, negative and valid, on SEQ, on OOC native, on the OOC Python path and through the parent relation: published parent and child keys are compared.
  - A correctly sized chunked string result on the two OOC text strategies; a result with both a row error and a bad shape on OOC `fpe` and on SEQ `fpe`; a wrong-length result per strategy and route, REMAP included.
- Each new test names its reach witness: the kernel call count, or the decision's backend.

A native cell must run. A skipped cell (`-rs`) means the slice is not verified. No test runs on the devbox; builders use `vm-run` by path per the test runbook.

## 6. Slices

Target: about 400 changed lines each, source and tests together. Each slice: budget "none" on the corpus, the three B0 nets unchanged, `tests/sentry/test_module_size.py`, `tests/sentry/test_physical_seam_disconnection.py`, `tests/sentry/layout/`, the reason sentries, mypy on touched modules. Commit rules and test depth (T0 per edit, T1 by impact per commit, T2 at the gate on the exact head) go in every brief.

| Slice | What | Files | Size | Proof beyond the corpus |
|---|---|---|---|---|
| B0a | Tests only, green on main: net 1 and net 3 | `tests/native/`, `tests/parity/`, data files | about 400 test | the reviewer reruns them on main with `-rs` |
| B0b | Tests only, green on main: net 2 and the cells for the round 2 findings | `tests/native/`, `tests/parity/`, data files | about 450 test | the same |
| B1 | The cycle fix, by Move Function (3.2 item 1). `_hash_native.py` is deleted; `execution/out_of_core/` goes from 42 to 41 and its fan-out pin and baseline are lowered. Guard 1 with an empty baseline. The CODEMAP row | `execution/native/operators/` (new), `execution/out_of_core/_hash_native.py`, `_categorical_native.py`, `_bucket_native.py`, `_fpe_native.py`, `_mask.py`, `_hash_run.py`, `execution/_sequential_native.py`, `_sequential_native_ops.py`, `_sequential_native_group_key.py`, `execution/sequential/_faker_admission.py`, the tests that import the moved names | about 150 source, 150 test | the three nets; `scripts/check_pure_move.py`; guard 1 |
| B2 | One holder type; the `kernel` argument on `native_keyed_hash`; `native_hash_array` calls it (3.2 items 2 and 3). Load blocks are not touched | `execution/native/operators/_holders.py`, `execution/native/_kernels_keyed.py`, the six modules that define a holder | about 120 source, 100 test | net 2: the same hash kernel calls, and the same ordered loader attempts in every mixed table |
| B3a | The hash width rule in one function, called at the four present points | `kernel/_scalar.py`, `execution/_strategies/_hash.py`, `execution/out_of_core/_mask.py`, `_relation.py`, `execution/native/_kernels_keyed.py` | about 40 source, 80 test | the hash width cells of B0b, parent and child keys included |
| B3b | The two default literals, the fpe gate order and the fpe defaults, each once (3.2 item 4) | the readers listed in 3.2 item 4 | about 120 source, 100 test | nets 1 and 2; `tests/parity/test_phase_d_fpe_int_key_seq.py`, `tests/parity/test_ooc_fpe_native_routing.py`; a fresh-interpreter import of the engine |
| B4 | `TypeRule`, `RouteName`, the `source_types` rows for `hash`; the CH rule and the SEQ and OOC rule read them (3.2 item 5). Guard 3. No field is removed | `execution/_operator_registry.py`, `execution/native/_requirements.py`, `execution/native/operators/_admission.py` | about 120 source, 120 test | net 1 unchanged, timestamp rows included; `tests/sentry/test_operator_registry_sentry.py`; a fresh-interpreter import |
| B5 | Guard 2 and `per-route-apply.json`; the allowlist table of 4.1 copied into `docs/execution-backends.md` | `tests/sentry/`, `docs/execution-backends.md` | about 200 test, 60 docs | the three seeded mutations; docs build (`sphinx -W`) |
| B6 (optional) | Only if B4 held and a consumer needs it: `source_types` rows for the string-only strategies. No field is removed here either | `execution/_operator_registry.py`, `execution/native/_real_type_admission.py` | about 150 | net 1 unchanged |

Order: B0a and B0b (two writers, separate worktrees, no shared file except new data), then B1, B2, B3a, B3b, B4, B5. B3a and B3b do not depend on B2. B5 can run any time after B1.

Estimated result: about 100 to 150 source lines removed (six holder classes, the second fpe gate order, the copied literals), and about 1,100 test lines added. Module counts: `execution/out_of_core/` 42 to 41. These are estimates from reading, not from a prototype.

### 6.1 Size, fan-out and sentries

- Fan-out, direct modules against cap: `execution/` 99 of 99, `execution/native/` 55 of 55, `execution/out_of_core/` 42 of 42, `execution/_strategies/` 28 of 28 (`tests/sentry/baselines/package-fanout.json`, pinned in `tests/sentry/layout/test_package_fanout.py:30`). No slice adds a direct module to any of the four. New code goes in the named sub-package `execution/native/operators/` (3 modules). B1 lowers the `out_of_core` pin and its baseline to 41.
- Module size: goal 600, ceiling 700 (`tests/sentry/test_module_size.py:72-73`). No slice touches `execution/native/_operator_step.py` (596). `execution/_sequential_native.py` (690) loses its two `out_of_core` imports and nothing else. `execution/_sequential_native_text_mask.py` (98 lines, a root module) is not changed.
- Physical-seam sentry: each new `execution/` module joins `GUARDED_MODULES` in its slice (`tests/sentry/test_physical_seam_disconnection.py:62`). `execution/native/operators/` never imports `execution.physical`.
- Reason inventory (F29): its keys hold file, function, kind and expression (`tests/sentry/_baseline_sources.py:339`). B1 moves functions whole and keeps their names, so each changed key differs only in its file part and the move proof has a retained part. The builder lists the changed keys in the PR. No two definitions are merged into one in any slice, so no key needs a new function name. Each row's code, text and `value_class` stay.
- Secret-material census: the moved hash functions take `mask_key`, so their rows in `tests/sentry/baselines/secret-material-census.json` change file in B1. The builder lists them with the F29 keys.
- Reason owners: the catalog names an owner per code as a string (`reasons/route/_part1.py:183-220`), and the released registry pins its digest (`tests/unit/test_reason_release_pin.py:161`). The strings stay as they are after B1 deletes `_hash_native.py`. The builder confirms it by running the reason sentries in B1.
- Tests that patch a loader by module name (`execution/_sequential_native.py:137`): no loader moves, so those patches keep working.

## 7. What changes in the routing plan

Less than revisions 1 and 2 claimed. The routing plan's slice sizes stay as they are.

| Routing slice | Rebase? | Effect |
|---|---|---|
| C0 | no | B0a and B0b build on it and start when C0 merges |
| F1 (FKCH dispatch) | no | F1 binds no strategy. No file overlap |
| P1, P2 (hash on FF) | no | P2 subclasses `SeqNativeRun` and promises no diff under `_sequential_native*.py`. B1 changes only import lines there. Whichever merges second rebases two import lines |
| FF-NATIVE-SEAM N1 to N4 | no | planned as the routing plan says: the SEQ seam per strategy, with a dtype rule and cells for each. Gain from this plan: N1 states its `hash` dtype rule as a `(full_frame, default)` row after B4; the nets of B0 are its proof harness; no new allowlist row is needed, because full frame reuses the SEQ seam |
| OOC-DATE-BUCKET, OOC-NATIVE-GAPS, CODE-SET-OPERATOR, ARROW-MOVE | no | each still adds a per-strategy module or seam on its route, at today's cost (250 to 340 lines on OOC). New in this plan: each must add a row to 4.1 and an entry to `per-route-apply.json` that says what the route does differently, and it reuses the moved holders and facts. OOC-NATIVE-GAPS for hash timestamps (D1) is one `TypeRule` row after B4 |
| BUCKET-TOPCODE-UNIFIED | no | family A only; not affected |
| U0 to U3c | no | no file overlap: this plan does not touch `_unified_slice*.py` |

Edits to the routing plan text: section 3.2 (the three other packages at their cap); section 2.3 (new rows for SEQ or OOC add an allowlist row); section 11.2 (the hash dtype rule on full frame is a type row). Nothing else.

A later row, not planned here: APPLY-UNIFY, one plan per strategy, to move one strategy's SEQ or OOC apply onto family A. Each such plan starts from that strategy's row in 4.1 and from the B0 nets. `hash` is the nearest: after B2 its kernel call is already shared.

## 8. Generation, noted and not planned

Generation shows the same pattern at an earlier stage. A column kind is dispatched by an `if` ladder in the whole-table generator (`generation/synthesize.py:316-370`). A second per-column form exists for the streamed route (`generation/_column_streams.py`, 596 lines, whose docstring says its draws are "the ones the whole-table generators in `synthesize.py` make"). `generation/stream/_provider.py` holds a third table (`DRAW_STREAMS`) for provider columns, and `generation/stream/_column_plan.py` decides per column which form runs. Computed Faker draws were unified the right way: `generation/pool/_computed_draw.py` is the one bits-to-values module for masking and generation, with route legs in `generation/stream/_computed_draw.py`, `execution/native/draw/_computed_batch.py` and `execution/sequential/_computed_faker.py`. The risk is the same as for masking: a kind added to one form and not the other. It needs its own audit before the native generation work starts.

## 9. Pre-mortem: risks and rollback

| Risk | Sign | Answer |
|---|---|---|
| A moved function changes behavior because an import-time value changes | a net changes in B1 | B1 is a pure move checked by `scripts/check_pure_move.py`; a changed net stops the slice |
| A shared fact is read at a different point than before (the round 2 hash width defect) | the hash width cells, or net 2 | 3.2 item 4 lists each reader and its point; B3a and B3b change the body of each read, not its place |
| The holder change alters loader attempts in a mixed table | net 2's ordered loader list | B2 does not touch a load block; a changed list stops the slice |
| `source_types` becomes a second place for the hash type set | two hash sets for one route | B4 deletes each old hash set in the same slice that adds its row; guard 3 |
| The allowlist becomes a formality: entries are added with thin reasons | an entry whose row repeats another's | an entry must point at a row of 4.1, and a new row arrives only inside a reviewed plan |
| The nets are too large to land | B0a or B0b passes 500 lines | split by route (SEQ, OOC); the nets are independent |
| The work grows into a framework again | a slice adds an apply function, a loader or a generic decision class | stop and report. Those are non-goals of this plan |

Rollback: each slice is one revert. No slice changes output, a refusal, a metrics key, a reason text, a load count or a public name.

## 10. Open questions and follow-ups

- OQ-1: start now or after the routing rows? Recommended: B0a and B0b as soon as C0 merges, because the routing rows that touch SEQ and OOC can use the nets; the rest in spare builder capacity. Nothing in the routing plan waits for this plan.
- OQ-2: D1. Should SEQ and OOC admit timezone-aware timestamps for `hash` as CH does? Not decided here. After B4 it is a one-row change with its own parity cells (OOC-NATIVE-GAPS).
- Follow-up: APPLY-UNIFY per strategy (section 7).
- Follow-up: a shared once-per-run kernel loader. It changes load counts and failure timing on SEQ, OOC, CH and US, so it needs its own budget.
- Follow-up: fold `unified_resident_types` and the two faker type fields into `source_types`, after each reader named in 3.2 item 5 has moved.
- Follow-up: the four readers of the `text_mask` config and of the `text_redact` detector list (2.5).
- Follow-up: a SEQ hash result failure raises a code named for out-of-core (D3). A SEQ code is a behavior change with a new reason.
- Follow-up: `execution/native/_pool_quality.py:41-42` imports two OOC utilities, against the contract of 2.6.

## 11. Enumerations

### Exit paths

No slice adds, removes or reorders an exit path. The ones the nets must hold still:

- SEQ `native_column`: returns `None` when the Python handler must run (`execution/_sequential_native.py:494-510`), raises the fail-closed error of the op (`:590-593`), raises `SEQUENTIAL_FPE_KEY_INTEGER_NOT_PRESERVED` (`:577-584`), or returns values. REMAP has its own path (`:623-655`).
- OOC `gate`, per strategy: returns `None`, raises a missing-column or type-drift code, or returns a handle (`execution/out_of_core/_fpe_native.py:133-165`); for `bucket_perturb` it also returns a reporting handle for a declined column (`execution/out_of_core/_bucket_native.py:173-176`).
- OOC `native_<strategy>_array`: raises "unprepared", raises "result invalid", raises the fpe fail-closed error, raises the bucket unparseable refusal (`execution/out_of_core/_bucket_native.py:265`), or returns.
- `native_hash_array`: returns, or raises `OUT_OF_CORE_HASH_NATIVE_RESULT_INVALID` (`execution/out_of_core/_hash_native.py:83`). It moves in B1 with its code.
- Admission: returns a reason or `None`. No admission function raises for a decline.

### Routes

- CH and MIX: `_mask_chunk_native` to `run_kernel_step` (`execution/native/_chunk_masking.py:218`, `:233`). Touched only by B4 (the hash type rule reads a row) and B3 (shared constants).
- US: `run_operator` to `run_kernel_step` (`execution/physical/_shadow_operators.py:374`, `:393`). Not touched.
- SEQ: handler to `SeqNativeRun` (`execution/_strategies/_hash.py:80-82` and seven more handlers). B1 (imports), B2 (holder type), B3b (fpe gate order).
- OOC: `mask_batch` to `mask_column` (`execution/out_of_core/_mask.py:71`). B1, B2, B3a, B3b.
- FF and FKCH: the pandas adapter and handlers. B3a and B3b change where two handlers read a constant.

### FK shapes

- Parent or child key on SEQ: `key_admit` and the exact-integer path (`execution/_sequential_native_ops.py:282`, `execution/_sequential_native.py:329-346`). Not changed.
- Orphan REMAP on SEQ: `_remap_tokens` (`execution/_sequential_native.py:623`). Not changed; B0b pins its result check.
- Parent-key relation on OOC: the Python hash with a normalized width (`execution/out_of_core/_relation.py:577-580`). B3a calls the one rule at the same point; B0b compares parent and child keys.
- Composite, self-reference and cycles: N/A, no slice changes which FK shapes a route admits.

### Fields

- `OperatorSpec`: one field added, `source_types`, filled for `hash` (B4). No field removed.
- Holder classes: seven two-field classes become one `BoundKernel` with the same two fields (B2). `BoundFakerKernel` is not changed.
- `HashParams.truncate`: stays the raw config value.
- Decision classes, `NativeOp`, `StepResult`, the `*Call` classes: N/A, not changed by any slice.

### Output surfaces

- Masked values, schemas, warnings, row errors, refusals: unchanged, proved by the corpus and the three nets.
- `quality_metrics` blocks and the disposition keys: unchanged; net 3.
- Decline reason texts and structured declines: unchanged; net 1. The frozen-reason sentry hashes a fixture and does not see emitted text, so net 1 is the check for this.
- Logs: N/A, no slice adds or changes a log line.

## 12. Class table

| # | Class | Applies to | Structure that closes it | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | B0a, B0b (the nets hold kernel arguments and evidence) | the nets use synthetic fixtures only; decline records hold codes and column names | `tests/sentry/test_log_interpolation.py` | put a source value in a reason text (net 1 changes) |
| 2 | Cleanup on an exit path | N/A: no slice adds a file, sink, handle or exit path | the existing key-drop on error in each apply | existing parity failure traces | N/A: nothing new to clean up |
| 3 | State machine and concurrency | B2 (holders) | the holder is a frozen record; load blocks and their caches are not touched | net 2's ordered loader list for mixed tables | share one index load across SEQ strategies (the list changes) |
| 4 | Route parity and silent fallback | B3a, B3b, B4 | one rule per fact, read at each route's present point; the hash type rule as rows | nets 1 and 2; the hash width cells | return the raw width from `hash_truncate` (the zero-width cell fails) |
| 5 | Referential integrity | B3a (the parent relation) | the relation and the published column call the same width rule | the parent and child key cells of B0b | skip the rule in `_relation.py` (the negative-width cell fails) |
| 6 | Untrusted producer | N/A: no new extension entry or parser; every result check stays where it is | existing checks | the wrong-length, chunked-result and double-failure cells of B0b | drop a result check (its cell fails) |
| 7 | Check then use on a path (TOCTOU) | N/A: no slice opens a path or changes the per-batch pinned-type gates | existing `gate` methods | the type-drift cell | N/A: nothing changed to race |
| 8 | Weak tests and overclaimed evidence | every slice | the nets are committed data recorded at the route entry and the kernel object; native cells assert kernel counts and must not be skipped | the reviewer reruns B0a and B0b on main with `-rs` | replace a kernel with the Python reference (the count witness fails) |
| 9 | Behavior-preserving refactor drift | every slice | corpus budget "none", the three nets, `check_pure_move.py` | `scripts/check_boundary_diff.py` | change the `redact_with` constant (net 2 and the corpus fail) |
| 10 | Frozen contract drift | every slice | no reason text, metrics key, owner string or public name changes | net 1 for emitted text; `tests/unit/test_reason_release_pin.py` for owners; `tests/unit/test_public_api.py` | rename one decline reason (net 1 fails) |

## 13. Frozen contracts and compatibility

| Surface | Slice | Change |
|---|---|---|
| `run_pipeline` signature, engine root `__all__`, route names | none | none |
| Reason registry values, texts and owner strings | none | none. F29 and census rows change file only (6.1) |
| The five result-shape codes and the bucket unparseable refusal | none | each keeps its code, text, check order and raising route |
| `quality_metrics` blocks and disposition keys | none | none |
| Masked output and loader call counts for every admitted input | none | none |
| `OperatorSpec` (private) | B4 | one field added |
| Private names tests import (`BoundHashKernel`, `decline_reason`, holder names) | B1, B2 | the importing tests are updated in the same slice |

The CLI and the platform read none of the names this plan moves. No changelog fragment: every slice is a `refactor` or tests only.
