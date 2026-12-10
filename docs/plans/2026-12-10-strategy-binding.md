Status: proposal

# Strategy binding: one definition per mask strategy, used by every route

Rules consulted: dev-rules `README.md`, `00-universal.md`, `development-loop.md` (PLAN: guarantee, size, design notes, choke point, placement, established solutions; Proportion), `risk-and-exceptions.md`, `cross-cutting-concerns.md`, `architecture.md`, `refactoring.md`, `reuse-first.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"); the routing 1.x plan (`origin/plan/routing-1x`, `docs/plans/2026-12-10-routing-1x.md`, sections 2, 3.2, 4, 5, 6, 10); `plan-lint`.

Owner: Cam. Author: Architect role. Date: 2026-12-10. Revision 2 (after review round 1 on `7e9d4697`, section 0). Base: engine `origin/main` `696a0b5c0` (0.28.14).

Anchors: a path with no prefix is under `src/decoy_engine/`. `tests/` and `scripts/` are repository paths. Line numbers are at `696a0b5c0`. "Routing plan" is the routing 1.x plan named above.

How this audit was made: by reading `origin/main` in a fresh worktree with `git grep`, and one `graphify query` on the cached graph (it confirmed the two `BoundFpeKernel` nodes). No test was run. Every "agree today" statement below comes from reading the code. Each one names the test that would prove it, or says that no test does.

Risk: every slice is R1 (a move with a byte-identical proof) except B5a to B5c and B6, which are R2: B5 changes which code derives the sequential route's kernel arguments, and B6 may change when CH and US load two kernels. This document is an audit and a proposal. It changes no source.

Guarantee: no slice changes a masked value, a schema, a warning, a row error, a metrics key, a reason text or a public name. Non-goals: making any new cell native; changing what a route admits; the Python handlers; generation.

## 0. Revision 2: what changed after review round 1

Review round 1 (Dennis, on `7e9d4697`) confirmed the audit facts and returned NO-GO on the design, with four blockers and two highs. Each is closed here by the simplest change found.

| Finding | Closed by |
|---|---|
| 1. `run_kernel_step` loads the hash and fpe kernels on every call; SEQ and OOC load once per run | the load contract in 3.2 item 1: the two leaves take an optional pre-bound kernel, `None` keeps today's load; slice B1 |
| 2. B0 did not see evidence or metrics, and recorded arguments at a boundary that B4 and B5 change | a third net for disposition entries and `quality_metrics`; arguments are recorded at the compiled-kernel object (4.2). The field list is corrected (section 10): six decision classes, and `spliced`, `preserved_rows`, `counts_preserved` and `select_calls` are kept |
| 3. Result-shape codes were not placed | the table in 3.2 item 6 names each of the five codes and where its check is after B4 and B5. SEQ hash keeps its present code. No code table for result checks |
| 4. `source_types` and `admit` could not state the CH hash rule or the table-level gates | `TypeRule` (3.2 item 3), rows keyed by route and variant, `RouteName` as a `Literal` in the registry; the group_key and date_shift gates stay with their routes |
| 5. Guard 2 missed direct kernel-object calls | guard 2 also matches `.derive_batch(` and `.run(` (3.3) |
| 6. OQ-2 was not an owner question | answered in 5.1: the owner strings are pinned and stay |
| Log items | the cycle fix is a plain move with no route enum (B2a); the descriptor is proved on `hash` alone first (B2b) with a stop rule; the choke-point claim is narrowed to SEQ and OOC columns; `_hash_native.py` is counted as 100 lines; `_sequential_native_text_mask.py` is named (5.1); moved decline sites keep `value_class` |

## 1. Summary

The concern is confirmed, with one correction. The compiled kernels are shared: each route ends in the same leaf function (`native_keyed_hash`, `native_fpe`, `native_categorical`, `native_bucket_perturb`, `native_date_shift`, `splice_text_redact`, `native_text_mask`, `sample_faker_array`). What is repeated is the layer between the route and the leaf, the binding: kernel holder, admission, parameter derivation, the apply call, result checks and the evidence record. There are three native bindings and one Python one.

| Family | Routes | Spec | Parameters | Apply |
|---|---|---|---|---|
| A, operator registry | CH, MIX, US (and FKCH after F1) | `OperatorSpec` (`execution/_operator_registry.py:61`) | `resolve_operator_params` (`execution/native/_operator_params.py:247`) | `run_kernel_step` (`execution/native/_operator_step.py:291`) |
| B, sequential seam | SEQ (and FF after P2) | `NativeOp` (`execution/_sequential_native_ops.py:145`), table `_OPS` (`execution/_sequential_native.py:150`) | eight `*Call` classes (`execution/_sequential_native_ops.py:164-219`), filled by each handler | `NativeOp.apply`, plus one method per strategy (`execution/_sequential_native.py:307-558`) |
| C, out-of-core | OOC | none; an `if` ladder (`execution/out_of_core/_mask.py:121-205`) | a config class per strategy | `native_<strategy>_array`, one module per strategy |
| D, Python handlers | FF, FKCH, and every decline | `SCALAR_HANDLERS` (`execution/_strategies/__init__.py:73-101`) | inside each handler | the handler |

Family A is already the design the owner asks for: one spec, one parameter resolver, one apply function over Arrow arrays, used by two routes, with a test that both routes hand the kernel equal arguments (`tests/native/test_r1b_cross_route_kwargs.py:173`, `:494`). Families B and C were built beside it. The proposal is to finish family A and move SEQ and OOC onto it. No new registry is added.

Findings:

1. No case was found where two routes give different bytes for the same admitted input.
2. Six places were found where routes differ in what they admit, how they name a decline, or how they type a batch (2.4). Each is by design or harmless today. None has a test that states the difference as a cross-route fact.
3. Eleven facts are copied in two to six places with no test that ties the copies (2.5).
4. The import cycle has one root: kernel holders and admission functions were put in a route package (`out_of_core`), and a second route (SEQ) imports them at 8 sites (2.6).
5. Cost of the pattern, measured: a new native strategy on OOC is a module of 247 to 344 lines (six exist, 1,697 lines, plus `_hash_native.py` at 100), and on SEQ a method, a call class, an admit function and an apply function (60 to 100 lines). The routing plan has 93 cells left.

Fourteen slices and one conditional slice (section 5). Estimated net effect: about 1,300 source lines removed, and a new strategy on a route becomes one row of data plus its parity cells.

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
| Result checks and codes | `fpe_fail_closed_error` | "one string per input row" is checked in four OOC functions and one SEQ function, with five codes (3.2 item 6); family A does not check at this layer |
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

- US against CH, every operator, kernel arguments and literals: `tests/native/test_r1b_cross_route_kwargs.py`. This is the model for B0.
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

R1b covers the US and CH copy of each parameter fact. Nothing covers SEQ or OOC.

### 2.6 The import cycle, at its root

`execution/out_of_core/_fpe_native.py:67-71` defines a second `BoundFpeKernel` and says why: the sequential module "imports this package, so importing it back would be circular". The holder is a symptom. The cause is that route-neutral pieces were put in a route package:

- SEQ imports OOC at 8 sites: `execution/_sequential_native.py:115`, `:116`; `execution/_sequential_native_group_key.py:45`; `execution/_sequential_native_ops.py:66`, `:69`, `:72`, `:75`; `execution/sequential/_faker_admission.py:30`. It takes two holders, three admission functions, one apply function and a reason constant.
- So OOC can never import SEQ, and anything SEQ owns that OOC needs must be copied.

import-linter treats `execution` as one layer (`tests/sentry/layout/test_execution_import_order.py:4-5`), so nothing reports this.

The layer that both routes already import, and that imports neither, is the companion bridge `execution/native/` (one exception: `execution/native/_pool_quality.py:41-42` imports two OOC utilities; it is listed in section 9 and not fixed here). The shared pieces belong there. The contract, stated once: `kernel/` and `execution/_operator_registry.py` are leaves; `execution/native/` may import them; a route (`_sequential*`, `sequential/`, `out_of_core/`, `native/chunked/`, `_unified_slice*`, `physical/`) may import `execution/native/` and the leaves; a route never imports another route to bind a strategy.

## 3. Proposed design

### 3.1 Established solutions

Search run: the engine first (family A, the R1b test, the route-neutral predicates), then the public docs of two engines that solve the same problem. Two pages were fetched on 2026-12-10 and say what is quoted here. The Spark RAPIDS detail is from the routing plan's own citation and from memory of its source; its docs page was not reachable in this session, so treat that row as unverified.

| Problem | Source followed | How it is used |
|---|---|---|
| One definition of a function, run by any physical operator | Apache DataFusion `ScalarUDFImpl`: the required methods are `name`, `signature`, `return_type` and `invoke_with_args`; a function is registered once and every operator that evaluates expressions calls it ([docs.rs](https://docs.rs/datafusion/latest/datafusion/logical_expr/trait.ScalarUDFImpl.html)). Arrow compute keeps functions in one registry, and "a function is implemented by one or several kernels, depending on the concrete input types" ([Arrow compute](https://arrow.apache.org/docs/cpp/compute.html)) | spec (signature and types), one apply function over Arrow arrays, called by every route |
| Per-backend admission with a recorded reason | Spark RAPIDS decides per operator and explains each fallback (routing plan 3.3). Its override rules carry a type signature per expression (unverified, see above) | one admission function per strategy, with the admitted types as data on the spec |
| Inside the engine | family A, and `tests/native/test_r1b_cross_route_kwargs.py` | extended to SEQ and OOC |

No new dependency. No custom mechanism beyond what family A already has.

### 3.2 The pieces

1. **Kernel holder and the load contract.** `KernelSet` in `execution/native/operators/_kernel_set.py` holds the crypto, index, raw-hex, fpe and text kernels and the thread budget. Each is loaded at most once per run and is `None` when the companion is absent. It replaces the holder classes and the SEQ and OOC lazy-load blocks. The routes differ today in when they load: family A loads the hash and fpe kernels inside the leaf on every call, self-test included (`execution/native/_kernels_keyed.py:62`, `execution/native/_fpe_ext.py:337`, `execution/native/_crypto_ext.py:490`), and SEQ and OOC load once per run. So the two leaves, `native_keyed_hash` and `native_fpe`, gain an optional `kernel` argument, and `None` keeps today's per-call load. `run_kernel_step` gains `kernels: KernelSet | None = None` and hands the kernels down. SEQ and OOC pass their `KernelSet`. CH and US pass `None` until B6. No route's load count or failure timing changes before B6. The R1b normalizer treats the new argument as it treats `raw_hex_kernel` (`tests/native/_r1b_support.py:79-83`), so the R1b literals stay as they are. `BoundFakerKernel` (`execution/native/draw/_kernels.py:29`) is already in the bridge and stays.
2. **The cycle fix is a move.** The holders, the `decline_reason` functions for `hash`, `categorical` and `bucket_perturb`, `native_hash_array` and the `REASON_UNAVAILABLE` constants move from `execution/out_of_core/` to `execution/native/operators/`. One `fpe_config_rejection` replaces the two copies of the fpe gate order. This step needs no route name and no descriptor (B2a).
3. **Type rows, as data.** `TypeRule` is a frozen dataclass in `execution/_operator_registry.py`, stdlib and pyarrow only: `exact: frozenset[pa.DataType]` and `timestamps: Literal["none", "tz_aware", "any"]`, with one method, `admits(arrow_type)`. The second field exists because the CH hash rule admits a timestamp of any unit in any zone, which is an open set. `RouteName` is a `Literal` in the same module, so the leaf sentry holds (`tests/sentry/test_operator_registry_sentry.py:84-94`). The spec gains `source_types: Mapping[tuple[RouteName, str], TypeRule]`; the second key is the variant (`default`, `key`, `positional`, `deterministic`). D1 and D2 become rows of one table. B2b proves this on `hash` alone. Stop rule: if a strategy needs a rule these two fields cannot state, the builder stops and reports. The descriptor never holds a callable.
4. **Admission, column level only.** `admit(strategy, column, input_type, seed, route, variant) -> str | None` in `execution/native/operators/_admission.py` runs the existing config predicate, then the type row. It returns the reason text each route returns today. Table-level gates are not part of it and stay with their route: the group_key sibling gate and the date_shift typed-date and `when:` gates (`execution/native/_real_type_admission.py:318-380`, `execution/_sequential_native_ops.py:391-412`, `execution/_sequential_native_group_key.py:94`). `group_key` and `date_shift` keep their route admission functions, which already call the shared config predicates.
5. **Parameters.** `resolve_operator_params` is the only reader of a provider config for a native column. SEQ calls it at table prep in place of the `*Call` classes. OOC calls it in `decide_table` in place of its config classes.
6. **Apply and result checks.** `run_kernel_step` is the only apply function for a SEQ or OOC column. `StepResult` already carries the values, the "ran" flag, format-error positions, fpe row errors, text notices and preserved rows (`execution/native/_operator_step.py:257-277`). Result-shape checks stay in the route, after the call. Each check is written with its registry symbol at the call site and shares one boolean predicate, `one_string_per_row(out, n)`. There is no code table for them, so `test_no_ad_hoc_reason_codes` needs no new row.

| Code | Declared | Check today | Check after |
|---|---|---|---|
| `OUT_OF_CORE_HASH_NATIVE_RESULT_INVALID` | `reasons/runtime/_part1.py:393` | `execution/out_of_core/_hash_native.py:84`, reached by OOC and by SEQ | `native_hash_array`, moved whole to `execution/native/operators/_checked_calls.py` (B2a). OOC and SEQ still call it, and SEQ keeps raising this code. Renaming it for SEQ is a behavior change that this plan does not make (section 9) |
| `OUT_OF_CORE_FPE_NATIVE_RESULT_INVALID` | `reasons/runtime/_part1.py:380` | `execution/out_of_core/_fpe_native.py:229` | the fpe call in `execution/out_of_core/_native_plan.py` (B4a) |
| `OUT_OF_CORE_TEXT_MASK_NATIVE_RESULT_INVALID` | `reasons/runtime/_part2.py:193` | `execution/out_of_core/_text_mask_native.py:279` | the text_mask call in `_native_plan.py` (B4b) |
| `OUT_OF_CORE_TEXT_REDACT_NATIVE_RESULT_INVALID` | `reasons/runtime/_part2.py:205` | `execution/out_of_core/_text_redact_native.py:246` | the text_redact call in `_native_plan.py` (B4b) |
| `SEQUENTIAL_FPE_NATIVE_RESULT_INVALID` | `reasons/runtime/_part2.py:241` | `execution/_sequential_native_ops.py:327` | the fpe branch of SEQ `native_column`, same module (B5a) |

Strategies with no check today get none. B0 records what each route does with a wrong-length result, per strategy.

After that a route owns only: how it batches, how it gets an Arrow array of the pinned type, how it writes the result back, its result check, its own frozen codes for a missing column or a type drift, and its metrics block. For SEQ that also means REMAP minting and key columns. For OOC, one generic `ColumnDecision`, `TableNativePlan` and `gate` replace five of the six triples (`fpe`, `categorical`, `text_mask`, `text_redact`, `bucket_perturb`). `faker` keeps `FakerColumnDecision`, because its pool, draw spec and `select_calls` have no counterpart. `HashColumnDecision` stays in `execution/out_of_core/_hash_run.py:106`. The generic `gate` raises a per-strategy code (`OUT_OF_CORE_FPE_SOURCE_TYPE_DRIFT` and its siblings) read from a table of registry symbols. That is a forwarding site, so B4a adds one row to `ADAPTERS` (`tests/sentry/test_reason_registry.py:50`) for `TableNativePlan.gate`, with the rationale "forwards the registered code of the column's strategy from a table of registry symbols".

Not unified here: the Python handlers (family D) and the OOC Python references (`fpe_array`, `categorical_array`, `text_redact_array`). They are the oracle. The `if` ladders inside `resolve_operator_params` and `run_kernel_step` also stay until B7.

### 3.3 Choke point, guard and mutation

- Choke point: for a SEQ or OOC column, `execution/native/` is the only place that loads a kernel, decides column-level native admission, or calls a compiled kernel. CH and US already bind through family A; their type gates join in B6.
- Guard 1 (import walk over the syntax tree): no module outside `execution/out_of_core/` imports `out_of_core._<strategy>_native`; no `execution/native/operators/` module imports a route. B2a adds it with an empty baseline. Mutation: add one such import; the guard fails.
- Guard 2 (call walk, ratchet): outside `execution/native/`, no module calls a leaf kernel function, and none calls `.derive_batch(` or `.run(` on a kernel holder. `draw/_computed_batch.py` is allowed by name. The baseline starts with today's SEQ and OOC call sites and is empty after B4c and B5c. Mutation: call `native_categorical`, or `bound.kernel.run`, from a route module.
- Guard 3 (totality): every strategy that `admit` serves has a `source_types` row for each route and variant that admits it, and `admit` refuses a route with no row.
- Each guard is shown red on a seeded bypass in the slice that adds it, and runs in `tests/sentry/`, which the merge gate executes.

### 3.4 Placement and design notes

| New file | Directory | CODEMAP line | Beside | First consumer |
|---|---|---|---|---|
| `_kernel_set.py`, `_admission.py`, `_checked_calls.py`, `__init__.py` | `execution/native/operators/` (new sub-package; `execution/native/` is at its cap of 55) | "Native companion bridge": `execution/native/`, new modules in a named sub-package | `execution/native/draw/`, `execution/native/chunked/` | B1 (SEQ and OOC loaders), B2a |
| `_native_plan.py` | `execution/out_of_core/` (41 modules after B2a; B4a adds this one and deletes `_fpe_native.py`) | the out-of-core cluster | `_hash_run.py` | B4a |
| the three nets and their data | `tests/native/` and `tests/parity/` | execution tests | `tests/native/test_r1b_cross_route_kwargs.py` | B0 |
| the three guards | `tests/sentry/` with baselines in `tests/sentry/baselines/` | sentries | `tests/sentry/test_operator_registry_sentry.py` | B2a, B2b, B4c |

The new sub-package is a map change: B1 adds one "Where Things Go" row to `CODEMAP.md` for it.

Design notes:

- Open/closed. The pain: adding a native strategy to a route means a new module on OOC or four new pieces on SEQ, and 93 cells are planned. The answer is one descriptor per strategy and one row per route.
- One place per fact. The pain is the list in 2.5. Each fact keeps the site family A already has.
- Dependency direction. The pain is the copied holder and the cycle (2.6). The shared pieces go to the layer both routes already depend on.
- Not applied: no abstract base class, no protocol and no plug-in loading. `KernelSet` is a typed context object in place of separate kernel arguments.
- Named refactorings, per slice: Introduce Parameter Object (`KernelSet`, B1); Move Function (B2a); Replace Conditional with a data lookup (`TypeRule`, B2b and B2c); Combine Functions and Inline Class (the OOC triples, B4); Replace Parameter with Query (SEQ handlers stop passing resolved values, B5); Replace Conditional with a table lookup (B7).
- Size: no public name is added or removed. Private names added: `KernelSet`, `admit`, `fpe_config_rejection`, `one_string_per_row`, `TypeRule`, `RouteName`, `OperatorSpec.source_types`, `TableNativePlan`. Files touched are listed per slice in section 5.

## 4. Proof that bytes stay identical

### 4.1 Reuse inventory

- The boundary corpus of routing slice C0 (`feat/routing-c0`, in progress): `run_pipeline` scenarios, `scripts/check_boundary_diff.py`, `assert_same_result`. Every B slice has the budget "none": every baseline stays byte-identical.
- The r3 baselines: 33 success scenarios and 21 failure traces (`tests/unit/execution/_r3_scenarios.py:537`, `:982`).
- The R1b recorder (`tests/native/_r1b_support.py`, `recording_kernels`): records what a route hands each kernel.
- The per-route parity suites under `tests/parity/` (177 files) and `tests/native/`.
- `scripts/check_pure_move.py` for the slices that only move code.
- `tests/sentry/layout/` (fan-out, import order) and the reason baseline sentries.

### 4.2 Hostile corpus and acceptance tests, written first

The corpus has about one scenario per route and lane. It does not cover each strategy on each route, and it does not see admission. B0 adds three nets, green on main, before any source moves:

- **Net 1, admission matrix.** For each route's admission entry, each of the 14 operators, about 20 Arrow types (the string types, the integer widths, bool, floats, date32, timestamps with and without a zone and in two units, null, dictionary) and each config variant that changes admission: the reason text or "native". Committed as one data file. D1 to D3 appear in it as recorded rows. A slice that touches admission must leave it unchanged.
- **Net 2, kernel calls for SEQ and OOC.** Recorded at the compiled-kernel object, the one boundary that B4 and B5 do not move: fake kernels are injected through the loaders (`load_compiled_crypto_kernel`, `load_compiled_fpe_kernel`, `load_compiled_index_kernel`, `load_compiled_raw_hex_kernel`, `load_text_redact_kernel`), and each records the method called (`derive_batch`, `run` and the index and span entries), its arguments, and how many times the loader ran. For each native strategy on SEQ (9) and OOC (8), over the admitted config corpus: defaults, every optional key, a `when:` subset on SEQ, a key column and a REMAP on SEQ, two batches on OOC. Committed as literals.
- **Net 3, evidence.** For each strategy on SEQ and on OOC, the column's disposition entry and the `quality_metrics` blocks of a `run_pipeline` job, for these cases: a normal column, an all-null column, an empty table, a declined column (each decline family), the companion absent, and an idle text column (rows present, nothing spliced). This pins `executed_backend`, `reason`, `preserved_rows`, the faker `select_calls` reading and the "ran" rules of 2.1, which differ by strategy on purpose.
- **Hostile cells:** a kernel that returns the wrong length or type, per strategy and per route, recording today's code or today's lack of a check (3.2 item 6); an all-null batch and an empty batch per strategy on OOC (D4); the companion absent, per route (D5); an integer fpe key widened to float on SEQ (`execution/_sequential_native_ops.py:301`); a type drift between batches on OOC; a `large_string` source on every string-only strategy.
- Each new test names its reach witness: the kernel call count, or the decision's backend.

A native cell must run. A skipped cell (`-rs`) means the slice is not verified. No test runs on the devbox; builders use `vm-run` by path per the test runbook.

## 5. Slices

Target: about 400 changed lines each, source and tests together; deleted lines are counted. Each slice: budget "none" on the corpus, the three B0 nets unchanged, `tests/sentry/test_module_size.py`, `tests/sentry/test_physical_seam_disconnection.py`, `tests/sentry/layout/`, the reason sentries, mypy on touched modules. Commit rules and test depth (T0 per edit, T1 by impact per commit, T2 at the gate on the exact head) go in every brief.

| Slice | What | Risk | Size | Proof beyond the corpus |
|---|---|---|---|---|
| B0 | Tests only, green on main: the three nets and the hostile cells of 4.2. If it passes 450 lines it splits by route (SEQ, OOC) | R1 | about 400 test, plus data files | the nets; the reviewer reruns them on main |
| B1 | The load contract (3.2 item 1): `execution/native/operators/` with `KernelSet`; the `kernel` argument on `native_keyed_hash` and `native_fpe`; `kernels` on `run_kernel_step`. The SEQ and OOC lazy-load blocks call `KernelSet`; the holder classes become aliases of its parts. CH and US pass `None`. The R1b normalizer learns the new argument. The CODEMAP row | R1 | about 200 source, 120 test | net 2: the same kernel calls and one load per run on SEQ and OOC; R1b literals unchanged |
| B2a | The cycle fix, by Move Function (3.2 item 2). `_hash_native.py` is emptied and deleted (`execution/out_of_core/` 42 to 41). The second `BoundFpeKernel` and its note go. Guard 1 with an empty baseline | R1 | about 250 source, 100 test | net 1 unchanged; `scripts/check_pure_move.py`; moved f29 rows keep `value_class` |
| B2b | `TypeRule`, `RouteName` and the `source_types` rows for `hash` on every route; `admit` for `hash`. Guard 3. The stop rule of 3.2 item 3 applies | R1 | about 200 source, 120 test | net 1 unchanged, timestamp rows included |
| B2c | Only if B2b held: rows and `admit` for `fpe`, `categorical`, `bucket_perturb`, `text_redact`, `text_mask`, `faker`. The three older type fields of the spec fold into `source_types` | R1 | about 300 source, 120 test | net 1 unchanged |
| B3 | OOC parameters: `decide_table` stores `resolve_operator_params` output; `TextMaskConfig`, `TextRedactConfig` and the inline reads in `_mask.py` and `_relation.py` go. The literals of 2.5 keep one site each | R1 | about 300 | net 2 unchanged on OOC |
| B4a | OOC apply, part 1: generic `ColumnDecision`, `TableNativePlan` and `gate` in `execution/out_of_core/_native_plan.py`, with the `ADAPTERS` row; `fpe` and `categorical` use it and call `run_kernel_step`; `_fpe_native.py` is deleted | R1 | about 400 | nets 2 and 3; `tests/parity/test_ooc_fpe_native_routing.py`, `tests/parity/test_phase_d_d1c_ooc.py` |
| B4b | Part 2: `text_mask`, `text_redact`, `bucket_perturb` | R1 | about 400 | nets 2 and 3; `tests/parity/test_ooc_text_mask_native.py`, `tests/parity/test_ooc_text_redact_native_routing.py` |
| B4c | Part 3: the `hash` and `faker` calls go through `run_kernel_step`; both keep their decision classes. The emptied `_<strategy>_native.py` modules are deleted; `execution/out_of_core/` ends at about 37 modules and its cap is lowered to match. Guard 2 | R1 | about 300 | nets 2 and 3; `tests/parity/test_out_of_core_route_seam_parity.py`, `tests/parity/test_ooc_faker_native.py` |
| B5a | SEQ, part 1: `prepare_table` resolves parameters once; `hash`, `fpe`, `categorical` run through one `native_column` that calls `run_kernel_step`; their `*Call` classes and `_apply` functions go; three handlers change one call | R2 | about 350 | nets 2 and 3; `tests/parity/test_phase_d_d2a_seq_native.py`, `tests/parity/test_phase_d_fpe_key_seq.py`, `tests/parity/test_phase_d_d2c_ii_cat_seq.py` |
| B5b | Part 2: `bucket_perturb`, `date_shift` (the two that carry a date partition and format errors); the `_date_shift_apply_unused` placeholder goes | R2 | about 350 | nets 2 and 3; `tests/parity/test_phase_d_d2c_iii_bucket_seq.py`, `tests/parity/test_phase_d_d2c_iv_date_shift_seq.py`, `tests/parity/test_date_shift_jitter_routes.py` |
| B5c | Part 3: `faker`, `text_redact`, `text_mask`, `group_key`; `NativeOp` and `_OPS` keep only route facts (disposition key, key admission, REMAP rule); the guard 2 baseline is empty | R2 | about 400 | nets 2 and 3; `tests/parity/test_phase_d_faker_seq.py`, `tests/parity/test_phase_d_text_redact_seq.py`, `tests/parity/test_c6b_ii_text_mask_seq.py`, `tests/parity/test_phase_d_group_key_seq.py` |
| B6 | CH and US column-level type gates read the rows through `admit`: the ladder in `execution/native/_real_type_admission.py:318-380` and `execution/_unified_slice_resident_types.py`. One named change: CH and US may pass their preflight kernels in place of `None`, which moves the hash and fpe self-test from every call to once per run. If any companion-absent cell or failure trace changes, B6 keeps `None` | R2 | about 300 | net 1 unchanged; R1b; `tests/physical/test_unified_slice_admission.py`; the CH and US companion-absent traces |
| B7 (conditional) | Only when the next operator is added: turn the two `if` ladders into a table of bindings keyed by strategy, split by kernel family, to keep `execution/native/_operator_step.py` (596 lines) under 600 | R1 | about 400, pure move | `scripts/check_pure_move.py`; R1b |
| B8 | `docs/execution-backends.md`; a test that builds the strategy-by-route table from the spec and compares it with the committed table | R1 | about 200 | docs build (`sphinx -W`) |

Order: B0, B1, B2a, B2b, B2c. Then two lanes that share no file: OOC (B3, B4a, B4b, B4c) and SEQ (B5a, B5b, B5c). Then B6 and B8. B7 waits for its trigger. One writer per worktree.

Estimated result: `execution/_sequential_native.py` 690 to about 450; `execution/_sequential_native_ops.py` 591 to about 250; the six OOC native modules and `_hash_native.py` 1,797 to about 700 (faker keeps most of its 344); net about 1,300 source lines removed. These are estimates from reading, not from a prototype.

### 5.1 Size, fan-out and sentries

- Fan-out, direct modules against cap: `execution/` 99 of 99, `execution/native/` 55 of 55, `execution/out_of_core/` 42 of 42, `execution/_strategies/` 28 of 28 (`tests/sentry/baselines/package-fanout.json`). No slice adds a module to any of the four without deleting one in the same slice. New code goes in `execution/native/operators/` (4 modules).
- `execution/_sequential_native_text_mask.py` (98 lines) is a root module that exists only to keep `_sequential_native_ops.py` under its size limit. B5c removes its admit and apply functions. If nothing but the route facts remain, they move into `_sequential_native_ops.py`, the module is deleted, and the `execution/` cap drops to 98.
- Module size: goal 600, ceiling 700 (`tests/sentry/test_module_size.py:72-73`). `_sequential_native.py` is at 690 and only shrinks. `_operator_step.py` is at 596: B1 adds about four lines; if it passes 600, B1 adds its census entry with a ceiling of at most 20 lines of headroom, as the engine rule allows.
- Physical-seam sentry: each new `execution/` module joins `GUARDED_MODULES` in its slice (`tests/sentry/test_physical_seam_disconnection.py:62`). `execution/native/operators/` never imports `execution.physical`. The unified slice reaches it through `physical/_shadow_operators.py`, which is the allowed direction.
- Reason inventory: `tests/sentry/baselines/f29-producer-inventory.json` records which function produces each code. A move changes the file and function of those rows; the code, the text and the `value_class` of each row stay.
- Reason owners: the catalog names an owner per code as a string (`reasons/route/_part1.py:183-220`), and the released registry pins it (`tests/fixtures/f29/reason-registry-release.json`, checked by `tests/unit/test_reason_release_pin.py`). The strings stay as they are after B2a and B4c delete the modules they name. A `git grep` over `reasons/`, `tests/sentry/` and that test found the owner used only as an exported label; nothing resolves it as a module. The builder confirms this by running the reason sentries in B2a, the first slice that deletes a named module.
- Tests that patch a loader by module name (`execution/_sequential_native.py:137`): B1 keeps the old names as thin wrappers.

## 6. What changes in the routing plan

| Routing slice | Rebase onto the binding? | Effect |
|---|---|---|
| C0 | no | B0 builds on it. B0 starts when C0 merges |
| F1 (FKCH dispatch) | no | F1 binds no strategy. It lets the mixed planner split an FK table, and the native half already runs `run_kernel_step`. No shrink. F1 touches `native/chunked/_mixed_route.py`, `_chunked_fk_runtime.py`, `chunked/_oracle_step.py`, `native/_chunked_entry.py`; no B slice touches them |
| P1, P2 (hash on FF) | no, and do not wait | P2 adds a 70-line subclass of `SeqNativeRun` and promises no diff under `_sequential_native*.py` (I-P5), so it does not conflict with B1 to B5. No shrink that justifies a delay. If P2 merges first, B5a moves its dtype conditions into the `full_frame` row of `source_types`. If B5a merges first, P2 overrides one method in place of `hash_column` |
| FF-NATIVE-SEAM N1 to N4 | yes: write that plan on the binding, after B5c | N2 and N3 today mean, per strategy, a dtype rule in code and its cells. On the binding each is a `full_frame` type row and the same cells: source from about 120 lines to about 30 per slice, tests unchanged. N4 gains more: `bucketize` and `top_code` have no SEQ seam, so today N4 would add two methods, two call classes and two ops (about 150 lines) |
| CODE-SET-OPERATOR, BUCKET-TOPCODE-UNIFIED, OOC-DATE-BUCKET, OOC-NATIVE-GAPS, ARROW-MOVE | yes | these add an operator to a route. On OOC that is a 250 to 340 line module today and a type row after B4c. OOC-DATE-BUCKET (three strategies) falls from about 800 source lines to about 100. BUCKET-TOPCODE-UNIFIED becomes two specs moved between tuples plus type rows. OOC-NATIVE-GAPS for timestamps (D1) becomes one row |
| U0 to U3c | no | no strategy binding. B6 touches `_unified_slice_resident_types.py` and must not touch `_unified_slice_admission.py` (599 of 600), which U2a to U3a edit. B6 runs after U3a or stops |

Edits to the routing plan text: section 2.2 (N1 to N4 are planned on the binding); section 2.3 (the five rows above depend on B4c or B5c); section 3.2 (add `_operator_step.py` 596 of 600, and the three other packages at their cap); section 9.2 (file overlap: none with F and P, `_unified_slice_resident_types.py` with U); section 11.2 (the native offer on full frame becomes a type row). After B8 the section 2 table is checked against the registry by a test.

## 7. Generation, noted and not planned

Generation shows the same pattern at an earlier stage. A column kind is dispatched by an `if` ladder in the whole-table generator (`generation/synthesize.py:316-370`). A second per-column form exists for the streamed route (`generation/_column_streams.py`, 596 lines, whose docstring says its draws are "the ones the whole-table generators in `synthesize.py` make"). `generation/stream/_provider.py` holds a third table (`DRAW_STREAMS`) for provider columns, and `generation/stream/_column_plan.py` decides per column which form runs. Computed Faker draws were unified the right way: `generation/pool/_computed_draw.py` is the one bits-to-values module for masking and generation, with route legs in `generation/stream/_computed_draw.py`, `execution/native/draw/_computed_batch.py` and `execution/sequential/_computed_faker.py`. The risk is the same as for masking: a kind added to one form and not the other. It needs its own audit before the native generation work starts.

## 8. Pre-mortem: risks and rollback

| Risk | Sign | Answer |
|---|---|---|
| A handler and `resolve_operator_params` resolve a config differently for an input no test has (B5) | net 2 or net 3 changes on SEQ | the nets are the gate. The slice stops and the difference is reported as a defect of main; it is not adjusted in the slice |
| A frozen reason text or error code changes in a move | reason baseline sentry, admission matrix | the route keeps its text. `admit` returns today's text per route |
| `source_types` becomes a second place for facts that `_requirements.py` also holds | two type sets for one route | B2b and B2c delete each old set in the slice that adds its row; guard 3 fails on a route with no row |
| The generic OOC plan hides a per-strategy difference (D4, the faker reference kernel) | OOC hostile cells | B0 pins those cells first; the generic record keeps a per-strategy hook only where a cell needs it |
| Slices collide with F, P or U work | merge conflicts | section 6 lists the files; the SEQ and OOC lanes are disjoint; B6 waits for U3a |
| The work grows into a framework | a slice past 450 lines, or a new abstract base class | stop and report. The design adds one field, one small data class, one holder, one function and one package; anything more needs a new decision |
| The gain does not justify fourteen slices | after B2a the owner sees no value | B0 to B2a stand alone: the nets, one holder, no cross-route import. The later slices can stop at any lane boundary |

Rollback: each slice is one revert. No slice changes output, a metrics key, a reason text or a public name.

## 9. Open questions

- OQ-1: start now or after the routing rows? Recommended: B0 to B2a now (they block nothing and stand alone), the descriptor and the OOC and SEQ lanes in spare builder capacity, and FF-NATIVE-SEAM planned only after B5c.
- OQ-2: D1. Should SEQ and OOC admit timezone-aware timestamps as CH does? Not decided here. After B2b it is a one-row change with its own parity cells (OOC-NATIVE-GAPS).
- Follow-up, not blocking: a SEQ hash result failure raises a code named for out-of-core (D3). Giving SEQ its own code is a behavior change with a new reason code; it needs its own row and is not part of this plan.
- Follow-up, not blocking: `execution/native/_pool_quality.py:41-42` imports two OOC utilities, against the contract of 2.6.

## 10. Enumerations

### Exit paths

- `run_kernel_step`: returns a `StepResult`, or re-raises after dropping the key (`execution/native/_operator_step.py:514-516`). Unchanged.
- SEQ `native_column`: returns `None` when the Python handler must run (`execution/_sequential_native.py:494-510`), raises the fail-closed error of the op (`:590-593`), raises `SEQUENTIAL_FPE_KEY_INTEGER_NOT_PRESERVED` (`:577-584`), or returns values. B5 keeps all four.
- OOC `gate`: returns `None` (Python), raises a missing-column or type-drift code, or returns a handle (`execution/out_of_core/_fpe_native.py:133-165`). B4 keeps the three, with the code from a table.
- OOC `native_<strategy>_array`: raises "unprepared", raises "result invalid", raises the fpe fail-closed error, or returns (`execution/out_of_core/_fpe_native.py:205-230`). Unchanged per strategy.
- Admission: returns a reason text or `None`. No admission function raises for a decline.

### Routes

- CH and MIX: `_mask_chunk_native` to `run_kernel_step` (`execution/native/_chunk_masking.py:218`, `:233`). Not changed until B6 (type gates, and the named kernel-load change).
- US: `run_operator` to `run_kernel_step` (`execution/physical/_shadow_operators.py:374`, `:393`). B6 only.
- SEQ: handler to `SeqNativeRun` (`execution/_strategies/_hash.py:80-82` and seven more handlers). B1, B2, B5.
- OOC: `mask_batch` to `mask_column` (`execution/out_of_core/_mask.py:71`). B1 to B4.
- FF and FKCH: the pandas adapter and handlers. Not changed. FKCH becomes a family A caller through routing slice F1.

### FK shapes

- Parent or child key on SEQ: uses `key_admit` and the exact-integer path (`execution/_sequential_native_ops.py:282`, `execution/_sequential_native.py:329-346`). B5a keeps key admission as a route fact (the `(sequential, key)` type row).
- Orphan REMAP on SEQ: `_remap_tokens` and `remap_input_reason` (`execution/_sequential_native.py:623`). Route-owned; not moved.
- Parent-key relation on OOC: the Python hash with its own truncate reader (`execution/out_of_core/_relation.py:577-580`). B3 points it at the one reader.
- Composite, self-reference and cycles: N/A, no slice changes which FK shapes a route admits.

### Fields

- `OperatorSpec`: one field added, `source_types` (B2b); three type fields folded into it (B2c).
- `StepResult`: no field added.
- `NativeOp`: loses `load_kernel`, `admit` and `apply` over B1, B2 and B5; keeps `disposition_key`, `key_admit`, `remap_input_reason`, `fail_closed`, `warn`.
- OOC decisions: there are six classes in the `_<strategy>_native.py` modules, and `HashColumnDecision` in `execution/out_of_core/_hash_run.py:106`. Five become one generic class with `table`, `column`, `backend`, `reason`, `pinned_type`, `params`, `rows`, `native_calls`, and the three fields that only some strategies set today: `spliced` (the two text strategies), `counts_preserved` and `preserved_rows` (`bucket_perturb`). `FakerColumnDecision` keeps `namespace`, `pool`, `spec` and `select_calls` and is not merged. `HashColumnDecision` is not changed.

### Output surfaces

- Masked values, schemas, warnings, row errors: unchanged, proved by the corpus and the three nets.
- `quality_metrics` blocks and the disposition keys (`sequential_<strategy>`, the OOC `mask_batch` entries): keys and content unchanged.
- Decline reason texts and error codes: unchanged; the reason baseline sentries and the admission matrix check them.
- Logs: N/A, no slice adds or changes a log line.

## 11. Class table

| # | Class | Applies to | Structure that closes it | Sentry or property test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | B0 (the nets hold kernel arguments and evidence) | the nets use synthetic fixtures only; decline records hold codes and column names | `tests/sentry/test_log_interpolation.py` | put a source value in a reason text (the admission matrix changes) |
| 2 | Cleanup on an exit path | N/A: no slice adds a file, sink or handle; `KernelSet` holds loaded extensions only | the existing key-drop on error in `run_kernel_step` | existing parity failure traces | N/A: nothing new to clean up |
| 3 | State machine and concurrency | B1 (`KernelSet` loads once per run) | one holder per run, created by the route, never module-global | a cell that asserts one load per kernel per run | load inside the batch loop (the load count cell fails) |
| 4 | Route parity and silent fallback | every slice | one admission function; every decline is a recorded reason | nets 1 and 3; kernel-count witnesses in B0 | make `admit` return `None` for a declined type (the matrix fails) |
| 5 | Referential integrity | B5a (SEQ key columns and REMAP) | key admission stays a route fact; REMAP is not moved | `tests/parity/test_phase_d_fpe_key_seq.py`, `tests/parity/test_phase_d_fpe_int_key_seq.py` | use the payload type row for a key column (the int-key tests fail) |
| 6 | Untrusted producer | N/A: no new extension entry or parser; result-shape checks stay per route with their codes | existing checks | the wrong-length cells, per strategy and route | drop a result check (the cell fails) |
| 7 | Check then use on a path (TOCTOU) | N/A for paths. The pinned type checked at admission is rechecked per batch | the generic OOC `gate` | the type-drift hostile cell | skip the per-batch type check (the cell fails) |
| 8 | Weak tests and overclaimed evidence | every slice | the nets are committed data; native cells assert kernel counts and must not be skipped | the reviewer reruns B0 on main with `-rs` | replace a kernel with the Python reference (the count witness fails) |
| 9 | Behavior-preserving refactor drift | every slice | corpus budget "none", the three nets, `check_pure_move.py` | `scripts/check_boundary_diff.py` | change one default in `resolve_operator_params` (R1b and net 2 fail) |
| 10 | Frozen contract drift | every slice | no reason text, metrics key or public name changes | `tests/sentry/test_reason_baseline_frozen.py`, `tests/unit/test_public_api.py` | rename one decline reason (the baseline sentry fails) |

## 12. Frozen contracts and compatibility

| Surface | Slice | Change |
|---|---|---|
| `run_pipeline` signature, engine root `__all__`, route names | none | none |
| Reason registry values and texts | none | none. Producer-inventory rows move with the code |
| `quality_metrics` blocks and disposition keys | none | none |
| Masked output for every admitted input | none | none |
| `OperatorSpec` (private) | B2b, B2c | one field added, three folded |
| The five result-shape codes | none | each keeps its code, text and raising route (3.2 item 6) |
| Reason owner strings in the released registry | none | unchanged (5.1) |
| Private names tests import (`BoundHashKernel`, `decline_reason`, `_fpe_admit`, loader names) | B1 to B5 | kept as aliases until the tests that import them are updated in the same slice |

The CLI and the platform read none of the names this plan moves. They read metrics blocks, which do not change. No changelog fragment: every slice is a `refactor` or tests only.
