Status: planned

# OPTION-VALUE-RULES: day bounds, joint_mask column lists and config containers

Date: 2026-12-25. Base: engine `origin/main` `15e3babf6`.

Roadmap row: OPTION-VALUE-RULES, for release 0.1.0 (engine only). The pre-GA rule applies: a new refusal needs no migration and replaced behavior is deleted.

Rules consulted: engine repository rules (validation never mutates, land the assertion test first, library code does not know its callers, module size, package fan-out, pre-GA hard delete, use established methodology), dev-rules `development-loop.md`, `risk-and-exceptions.md`, `proportionality.md`, `reuse-first.md`, `testing.md`, `api-and-compatibility.md`, `documentation.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit.

Risk: R2 (new refusals, refusal text, every reader of the options on the run path). No slice is R3.

Design in one paragraph: three rules, each with one owner that every reader asks. (A) A day bound is an exact integer of at most 36,500 days from zero; a `date_shift` or `text_mask` window is not (0, 0); a `windowed_date` column that is its own anchor does not use the window (0, 0). (B) A `joint_mask` column list holds the declaring column, each name once, and only declared columns of the table; `joint_mask` is not a nested child. (C) `tables`, `columns`, `generate_columns`, `transforms`, `relationships`, `children` and key `columns` are lists of mappings, checked before the first read of the config on every entry.

## 1. Goal and the rules

Goal: every public entry refuses, before a source is read, a config outside the rules below. A compile-stage refusal carries a registered reason code and a position that names the table, the column and the option, never a value. A reader-stage refusal (a reader called without compile) carries the same code and a position relative to the strategy config: `provider_config.<key>` for a day bound, `joint_masks.columns` for a `joint_mask` list.

### 1.1 Rule A: day bounds

| Strategy | Key | Accepted |
|---|---|---|
| `date_shift` | `min_days`, `max_days` | absent, or an integer in [-36500, 36500] |
| `date_shift` | `jitter_days` | absent or null, or an integer in [1, 36500]; not together with `min_days` or `max_days` |
| `date_shift` | the window | the two bounds in either order (the lower one is the low bound); not (0, 0) |
| `text_mask` | `min_days`, `max_days` | the `date_shift` bound rule and window rule, in either order |
| `windowed_date` | `min_days`, `max_days` | an integer in [-36500, 36500]; `min_days` above `max_days` is refused (`windowed_date_min_exceeds_max`, existing); (0, 0) is refused when `anchor` names the declaring column |

"Integer" is exact: the value's type is `int`. `true` and `false`, `1.0` and `0.4`, `"7"`, null, and an `int` subclass (a NumPy integer, an `IntEnum`) are refused. The engine's YAML loader gives `int` for `7` and `-30`, `float` for `1.0`, `bool` for `true` and `yes`, and `str` for `"7"`, so the file form of every accepted value is a plain integer. The rule is the same for a column and for a `nested` child.

Size rule: every day bound is at most 36,500 days from zero. One constant, `MAX_ABS_SHIFT_DAYS` in `transforms/date_shift.py`, is the limit for `min_days`, `max_days` and `jitter_days` of `date_shift`, the two bounds of `text_mask`, and the two bounds of `windowed_date` (mask columns and generate columns, which share one config parser).

Window rule: the shift of a value is `low + digest mod (high - low + 1)`. A `date_shift` or `text_mask` window is refused when it is `min_days: 0, max_days: 0`; `jitter_days: 0` is refused as a `jitter_days` below 1. A window with one bound at 0 and a constant window such as `min_days: 5, max_days: 5` are accepted.

One ordering rule for the two strategies that share the resolver: `date_shift` and `text_mask` order the pair, so `min_days: 30, max_days: -30` is the window [-30, 30] for both. `windowed_date` is the offset from an anchor and keeps its own order rule.

`windowed_date` own-anchor rule: a mask column whose `anchor`, read as text, is its own name, with `min_days` 0 or absent and `max_days: 0`, is refused. The anchor is read as text because the anchor-reference check (`plan/_checks_windowed_date.py:101`) reads it as text: `anchor: 2020` names the column `2020`. The same window with another column as anchor is accepted and writes the anchor date.

### 1.2 Rule B: joint_mask column lists

For a `joint_mask` column with `provider_config.columns`:

1. `columns` is a list (`list` or a subclass) of non-empty strings and names no column twice.
2. `columns` names the column that declares the strategy.
3. Every name in `columns` is a declared column of the same table.
4. `joint_mask` is not a `nested` child strategy.
5. On a foreign key child, every other listed column is masked by a strategy of its own with no `when`, by another group, or is a foreign key child too: the child takes its values from the parent, so its own strategy does not run.

A listed column may declare a strategy of its own; the work order runs the writers of a column in order. A missing or empty `columns` keeps `joint_mask_columns_missing`. A listed name that is not a column of the reference table keeps `joint_mask_column_not_in_reference`.

### 1.3 Rule C: config containers

For a config given as a mapping:

| Position | Accepted |
|---|---|
| `tables` | absent or null, or a list whose items are mappings |
| `tables[i].columns`, `tables[i].generate_columns` | absent or null, or a list whose items are mappings |
| `tables[i].transforms` | absent or null, or a list |
| `relationships` | absent or null, or a list whose items are mappings |
| `relationships[i].parent` | absent or null, or a mapping; its `columns` is absent or null, or a list |
| `relationships[i].children` | absent or null, or a list whose items are mappings; each `columns` is absent or null, or a list |

A list is a `list` or a subclass; a mapping is a `dict` or a subclass (`OrderedDict` included). These are the types a YAML or JSON load and `PipelineConfig.model_dump()` produce. A tuple, a set, an iterator, a string, a mapping in a list position and a list of pairs in a mapping position are refused. A table with `columns: []` is accepted. A missing relationship end or key list keeps the check that owns it.

### 1.4 What this row promises

1. Rule A is refused by `run_config_only_checks`, `compile_plan`, `run_pipeline` (every execution mode) and `run_mask_chunked`, with the codes of section 5.6.
2. Rule B is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`. `run_mask_chunked` and `run_mask_pipeline_chunked` do not run `joint_mask` (`strategy_not_chunk_safe`).
3. Rule C is refused by `run_config_only_checks`, `compile_plan`, `run_pipeline`, `run_mask_chunked`, `run_mask_pipeline_chunked` and `estimate_job_capacity` with `plan.config_container_invalid`. `estimate_job` does not raise by contract: for such a config it returns an estimate with route `unknown` that is not priceable, with a note that names the exception type.
4. A config the three rules accept gets the output bytes it gets at the base commit. The pins are the existing suites, which pass with the three slices apart from the rows of section 9: the `date_shift` known-answer vectors (`tests/vectors/date_shift_kat.json`, read by `tests/physical/test_shadow_date_shift.py`), `tests/parity/date_range/`, `tests/native/test_chunked_date_shift_parity.py`, `tests/unit/generation/test_windowed_date_offsets.py` and `tests/unit/transforms/test_joint_mask.py`. One exception: a `text_mask` pair written high first is read in order (compatibility contract change class C).
5. `shift_window` (the `date_shift` handler, the native operator parameters, `date_preserve`, native admission, the `text_mask` span reader) refuses a Rule A value when called without compile.
6. `WindowedDateConfig.from_dict` refuses a non-integer bound and a bound past the size limit when called without compile, and the own-anchor (0, 0) window when the caller passes `own`.
7. The `joint_mask` handler refuses a list that breaks clauses 1, 2 or 4 when called without compile.
8. A refusal text names the position and the expected type or rule. It holds no option value.
9. A day bound has one type test, `is_whole_days`, and one size limit, `MAX_ABS_SHIFT_DAYS`; the transform modules apply no `int()` to a bound.

## 2. Non-goals

- A rule for what a listed `joint_mask` column may itself declare (more than one writer on a column is modeled: `tests/unit/execution/test_gated_secondary_output_exact_int.py`, `tests/unit/execution/work_order/test_composite_own_rows.py`).
- `joint_mask` `key_by` and `mode` checks at compile; both stay run-stage refusals.
- A closed key set for `date_shift`, `windowed_date` or `joint_mask` `provider_config`.
- `provider_config` given as something other than a mapping.
- Readers that accept tuples. The rule is one refusal.
- A minimum window width for `date_shift`.
- A `mask`-kind `windowed_date` as a `nested` child.
- Any CLI code change. The CLI templates and wizard write `min_days: -30, max_days: 30`.

## 3. Established solutions

Each source below was read on 2026-12-25.

- Exact types. Pydantic, "Strict Mode" (pydantic.dev/docs/validation/latest/concepts/strict_mode): "When strict mode is enabled, Pydantic will be much less lenient when coercing data"; with `strict=True`, `'123'` for an `int` field fails with "Input should be a valid integer"; `StrictInt` is "Equivalent to `Annotated[int, Strict()]`". Rule A is the strict reading for day counts.
- JSON Schema Validation 2020-12, section 6.1.1 `type`: "integer" matches "any number with a zero fractional part". Rule A is narrower (it refuses `1.0`), because the loader keeps `1` and `1.0` apart. Section 6.2.2 `maximum` and 6.2.4 `minimum` are the model for the size rule; section 6.4.3 `uniqueItems` and 6.4.2 `minItems` for clause 1 of Rule B.
- YAML 1.2.2, section 10.3.2 (core schema tag resolution): `true | True | TRUE | false | False | FALSE` resolve to bool, `[-+]? [0-9]+` to int, and a number with a fraction to float. The PyYAML documentation maps `!!bool`, `!!int`, `!!float`, `!!seq` and `!!map` to `bool`, `int`, `float`, `list` and `dict`. The file form therefore carries the type distinction Rules A and C read. (PyYAML also reads `yes` and `no` as bool; Rule A refuses a bool whichever spelling wrote it.)
- Kubernetes server-side apply, merge strategy `listType`: "`set` applies to lists that include only scalar elements. These elements must be unique." Clause 1 of Rule B is that list type.
- In-repo precedents: `plan/_checks_date_shift.py:274` (`check_date_shift_window` asks the resolver), `plan/_checks_top_code.py:169` (a strategy refused as a `nested` child), `_config_text.config_refusal` (refusal text without values), `config/_generate_options.py:157` (`_int_at_least`, exact integers), the sibling route codes `date_shift_min_days_not_int` and `group_key_length_not_int` (the suffix of the new `windowed_date_days_not_int`).

## 4. Where the work sits

### 4.1 Readers of a day bound

| Reader | Anchor | Reads through |
|---|---|---|
| the window resolver | `transforms/date_shift.py:75` `_resolve` | owner of the rule |
| plan check | `plan/_checks_date_shift.py:274` | `shift_window_problem` |
| `date_shift` handler | `execution/_strategies/_date_shift.py:179` | `shift_window` |
| native operator parameters, `date_shift` branch | `execution/native/_operator_params.py:360` | `shift_window` |
| native admission | `execution/native/_operator_config_rejections.py:281` | `shift_window_problem`, codes in `DATE_SHIFT_PROBLEM_CODES` |
| `date_preserve` | `transforms/date_preserve.py:504` | `shift_window` |
| `text_mask` span reader | `transforms/text_mask.py:517` | this plan: `shift_window(bounds_only(cfg))` |
| `text_mask` forwarders | `execution/_strategies/_text_mask.py:148`, `execution/out_of_core/_text_mask_native.py:55`, `execution/out_of_core/_mask_group_c.py:257` | hand the two keys to the span reader as written |
| `text_mask` native parameters | `execution/native/_operator_params.py:316` (`date_shift_bounds`) | hands the `min_days` and `max_days` the config presents, as written, to the span reader |
| `text_mask` plan check | `plan/checks/_text_mask_strategy.py` | this plan: `shift_window_problem(bounds_only(pc))` |
| `windowed_date` | `transforms/windowed_date.py:201` `from_dict`; `:242` `validate_window_config`; plan check `plan/_checks_windowed_date.py` | this plan: `refuse_window_days` in `transforms/date_shift.py` |

The span reader is the single place a `text_mask` bound becomes a number; every forwarder, the native branch included, hands the keys over as written.

### 4.2 Readers of a joint_mask list

- `transforms/joint_mask.py:151` `validate_joint_mask_config` and `JointMaskConfig.from_dict`, called by the handler (`execution/_strategies/_joint_mask.py`).
- `plan/column_access/_declarations.py:183`: a `joint_mask` entry declares that it writes every name in `columns`.
- This plan adds the plan check `plan/checks/_joint_mask.py`.

### 4.3 First reads of the containers

| Entry | First read of `tables` | Container check placed |
|---|---|---|
| `compile_plan`, `run_config_only_checks`, run admission | `config_bindings` (`plan/checks/_provider_bindings.py`) | first statement of `config_bindings` |
| `run_pipeline`, `run_mask_chunked`, `run_mask_pipeline_chunked` | `prepare_declared_execution_sources` (`execution/_guards.py:318`), the one pre-read boundary of every execution route | first statement of that function |
| `estimate_job_capacity` | `classify_table_kinds` (`execution/capacity.py`) | after the config copy, ahead of `classify_table_kinds` |
| `estimate_job` | `classify_table_kinds` (`execution/_job_estimate.py`) | after the config copy, ahead of `classify_table_kinds` |

### 4.4 Reused

- `shift_window`, `shift_window_problem`, `WINDOW_PROBLEMS`, `WINDOW_BOUND_KEYS` (`transforms/date_shift.py:38`), `MAX_ABS_SHIFT_DAYS`, `DateShiftWindowError` and `plan.date_shift_window_invalid` with its position form `tables.<t>.columns.<c>.provider_config.<key>`.
- The problem words `min_days_out_of_range`, `max_days_out_of_range` and `jitter_days_out_of_range` with their route codes, and `plan.windowed_date_window_out_of_range`: the size rule adds no identity.
- `strategy_sites` (`plan/checks/_strategy_sites.py`): every strategy a column runs, nested children included.
- `check_required_strategy_settings` (`plan/checks/_required_settings.py`): called by both compile entries; the `joint_mask` check is called from its end, so `plan/_compile.py` gains no line.
- `config_refusal`, `config_position`, `config_root_position`, `Name`, `Problem`, `Expected` (`_config_text`), `refusal_error` (`plan/_errors`).

### 4.5 Sentries that bound the design

- Module size: aim 600, max 700. `plan/_compile.py` is at its ceiling (673), so no call is added there. With the change `transforms/date_shift.py` is 260 lines, `transforms/text_mask.py` 666 (ceiling 670) and `transforms/windowed_date.py` 582.
- Package fan-out: `transforms/` is at the cap of 25 and gains no module; `plan/checks/` has 18 modules at base and 20 with the change.
- `tests/sentry/test_date_shift_window_reader.py`: the census of modules that name a day-bound key. The `windowed_date` rule lives in `transforms/date_shift.py`, the declared owner, so the census gains no key. `transforms/text_mask.py` leaves it (it calls `bounds_only`): the key `transforms/text_mask.py::None` is removed from the census and from `tests/sentry/baselines/date-shift-window-reader.json`.
- Config-refusal text: positions are `config_root_position(...)` or `config_position(...)` calls with literal field names; `Expected.<MEMBER>` is written at the call. Every refusal of this plan is built with `refusal_error`. The baseline `tests/sentry/baselines/config-refusal-text.json` gains no key and loses one (`transforms/windowed_date.py::WindowedDateConfig.from_dict::947a378f68`, the size refusal that moves to `refuse_window_days`). The legacy-call count goes down by one: `LEGACY_CALLS` in `tests/sentry/safe_output/test_legacy_refusal_messages.py` and its recorded bound in `tests/sentry/baselines/sentry-limits.json` go from 485 to 484.
- Baseline ratchet (`scripts/dev/ratchet_check.py --base origin/main --with-base`): a baseline may lose keys and may not gain one without an `approved_growth` row. The baseline edits above are two removals and one lowered bound; no `approved_growth` row is added.
- `tests/sentry/defects/test_config_rejection_codes.py`: `set(DATE_SHIFT_PROBLEM_CODES) == set(WINDOW_PROBLEMS)`, so the new problem word has a route member.
- Reason registry: a new identity is `since=UNRELEASED`, has a line in `docs/reasons.md` and is named by a `changelog.d/` fragment; `scripts/dev/registry_renumber.py --check` keeps the registry version of the base.
- Layer contracts: `execution/` and `plan/checks/` may import `transforms/`; `transforms/` imports neither.

## 5. Design

### 5.1 Rule A in `transforms/date_shift.py`

- `is_whole_days(value) -> bool`: `type(value) is int`.
- `MAX_ABS_SHIFT_DAYS = 36_500`.
- `_resolve`: a bound that is not `is_whole_days` returns `min_days_invalid` or `max_days_invalid` (text "must be an integer number of days"). `jitter_days` that is not an integer of at least 1 returns `jitter_days_invalid`. A bound past `MAX_ABS_SHIFT_DAYS` returns the existing `*_out_of_range` word. An ordered window of (0, 0) returns the new word `window_zero`, reported at `max_days`.
- `bounds_only(cfg)`: the two `WINDOW_BOUND_KEYS` of a config that holds other keys (`text_mask` holds `token`, `detectors` and more, and has no `jitter_days`).
- `window_days_problem(cfg, *, own)` and `refuse_window_days(cfg, *, own, table=None)`: the `windowed_date` rule (5.3).

Design note: the zero window is a resolver problem word because the resolver is what every reader asks. `jitter_days: 0` is refused by the lower limit of `jitter_days`, so the position names the key the author wrote.

### 5.2 text_mask

- `transforms/text_mask.py:517`: `min_days, max_days = shift_window(bounds_only(cfg))`.
- `plan/checks/_text_mask_strategy.py` `_check_column`: `shift_window_problem(bounds_only(pc))`; a problem is refused with `plan.date_shift_window_invalid` at `...provider_config.<key>` (`strategy_config.<key>` for a nested child).
- `execution/native/_operator_params.py:316` is not edited: the branch hands the keys over as written and the span reader resolves them.

### 5.3 windowed_date

- `window_days_problem(cfg, *, own)` returns `"min_days"` or `"max_days"` (the bound is not an exact integer), `"min_days_size"` or `"max_days_size"` (the bound is past `MAX_ABS_SHIFT_DAYS`), `"self_anchor"` (the window is (0, 0) and `str(anchor) == own`), or None.
- `refuse_window_days(cfg, *, own, table=None)` raises `plan.windowed_date_days_not_int` (`Problem.WRONG_TYPE`, `Expected.INTEGER`), `plan.windowed_date_window_out_of_range` (`Problem.TOO_LARGE`) or `plan.windowed_date_self_anchor_window_zero` (`Problem.NOT_ALLOWED`). With `table` the position is `tables.<t>.columns.<c>.provider_config.min_days` or `.max_days`; without it the position is `provider_config.<key>`.
- `plan/_checks_windowed_date.py`: `refuse_window_days(pc, own=column, table=table)` for each mask column, ahead of `validate_window_config`.
- `WindowedDateConfig.from_dict(cfg, *, own=None)`: `refuse_window_days(cfg, own=own)` in place of its own size test. The handler (`execution/_strategies/_windowed_date.py`) passes `own=column`. The generate side calls `from_dict` without `own`, so it gets the integer rule and the size rule.

### 5.4 Rule B

- `transforms/joint_mask.py`: `joint_mask_columns_problem(cfg, *, own) -> str | None` for clauses 1 and 2. `validate_joint_mask_config(cfg, *, own=None)` and `JointMaskConfig.from_dict(cfg, *, own=None)` ask it and refuse with `plan.joint_mask_columns_invalid` at `joint_masks.columns`.
- `execution/_strategies/_joint_mask.py`: a nested child is refused with `plan.joint_mask_unsupported_in_nested`; a top-level column passes `own=column`. A listed column that the source lacks is created, as before.
- New `plan/checks/_joint_mask.py` `check_joint_mask_groups(config)`: walks `strategy_sites`; refuses a nested site (clause 4), asks `joint_mask_columns_problem` (clauses 1 and 2), then checks clause 3 against the table's `columns` and clause 5 against `relationships`. Called from the end of `check_required_strategy_settings`.

Design note: clauses 3 and 5 need the whole config, which the handler does not hold, so the plan check owns them.

### 5.5 Rule C

- New `plan/checks/_containers.py` `check_config_containers(config)`: the table of section 1.3, with `isinstance(value, list)` and `isinstance(value, dict)`. Refuses with `plan.config_container_invalid`, `Problem.WRONG_TYPE` and `Expected.LIST` or `Expected.MAPPING`, at positions such as `tables`, `tables[0].columns`, `relationships[0].children`.
- The four call sites of section 4.3. `profile/_declared_columns.py` `DeclarationRequest` gains a read-only `config` property so the execution boundary can hand the config to the check.
- `refuse_dropped_declared_tables` stays where it is; this plan adds no check that compares declarations with the compiled plan.

Design note: the check is a function of the config alone, so the same function serves compile and execution. The execution call site keeps the rule in force for a caller that reaches execution with compile replaced.

### 5.6 Reason codes

| Code | New | Stage | Raised when |
|---|---|---|---|
| `plan.date_shift_window_invalid` | no | compile; reader as `DateShiftWindowError` | a `date_shift` or `text_mask` bound, `jitter_days` or window breaks Rule A, the size rule included |
| `route.date_shift_window_zero` | yes | native admission | the route member for the `window_zero` word |
| `plan.windowed_date_days_not_int` | yes | compile and reader | a `windowed_date` bound is not an integer |
| `plan.windowed_date_window_out_of_range` | no | compile and reader | a `windowed_date` bound is past 36,500 days |
| `plan.windowed_date_self_anchor_window_zero` | yes | compile and reader | own-anchor (0, 0) window |
| `plan.joint_mask_columns_invalid` | yes | compile (all), reader (1, 2) | Rule B clauses 1, 2, 3, 5 |
| `plan.joint_mask_unsupported_in_nested` | yes | compile and reader | Rule B clause 4 |
| `plan.config_container_invalid` | yes | compile and the first read of each execution and estimate entry | Rule C |

Six new identities: three in slice A, two in slice B, one in slice C. Each: `since=UNRELEASED`, a line in `docs/reasons.md`, named by its slice's fragment (`changelog.d/option-day-bounds.md`, `option-joint-mask-groups.md`, `option-config-containers.md`).

Compatibility contract: each slice adds its own dated paragraph to `docs/compatibility-contract.md` ("Pre-GA refusal added (..., 2026-12-25)"), stating the rule, the code and the configs to re-check. The 2026-11-19 `DATE-SHIFT-JITTER` paragraph stays as written; the slice A paragraph states that it replaces that paragraph's sentences on bound conversion and on the bound limit, and the sentence at `docs/compatibility-contract.md:1054` on the `windowed_date` limit.

Shared files across the three slices: each slice appends one paragraph to `docs/compatibility-contract.md` (after the last "Pre-GA" paragraph) and one to `docs/reasons.md` (after the last pending-identity paragraph), and writes its own fragment file. The slices land in any order; where two paragraphs meet at the same place the later slice keeps both, in landing order. No slice edits a registry version or a numbered fixture: the identities stay `unreleased` and release prep stamps them, so `registry_renumber.py --check` passes after each slice.

### 5.7 Public names

| Name | Module | Kind |
|---|---|---|
| `is_whole_days`, `bounds_only`, `window_days_problem`, `refuse_window_days` | `transforms/date_shift.py` | new, package-internal (not re-exported) |
| `MAX_ABS_SHIFT_DAYS` | `transforms/date_shift.py` | existing constant, value 36,500 |
| `window_zero` | `WINDOW_PROBLEMS` | new problem word |
| `WindowedDateConfig.from_dict(cfg, *, own=None)` | `transforms/windowed_date.py` | new keyword, default keeps the call form |
| `joint_mask_columns_problem`; `validate_joint_mask_config(cfg, *, own=None)`; `JointMaskConfig.from_dict(cfg, *, own=None)` | `transforms/joint_mask.py` | new function; new keyword with default |
| `check_joint_mask_groups` | `plan/checks/_joint_mask.py` | internal |
| `check_config_containers` | `plan/checks/_containers.py` | internal |
| `DeclarationRequest.config` | `profile/_declared_columns.py` | read-only property |
| six reason identities | `reasons/plan/_part2.py`, `_part3.py`, `reasons/route/_slice.py` | public codes |

No frozen signature changes; each `Breaking:` fragment line names the entries whose accepted input narrows.

## 6. Placement

| Rule | Owner | Asked by | Why here |
|---|---|---|---|
| A bounds, size and window | `transforms/date_shift.py` | plan check, handler, native parameters and admission, `date_preserve`, `text_mask` reader and check | the resolver every route calls |
| A `windowed_date` | `transforms/date_shift.py` | `windowed_date` plan check, `from_dict` | the declared owner of day-bound reads; one size limit for the three strategies |
| B list | `transforms/joint_mask.py` | plan check, handler | beside the existing `columns` validation |
| B table | `plan/checks/_joint_mask.py` | `check_required_strategy_settings` | needs the table's declarations |
| C | `plan/checks/_containers.py` | `config_bindings`, `prepare_declared_execution_sources`, the two estimate entries | each is the first read of its entry |

`CODEMAP.md:300` ("Plan compile and checks") places new checks in `plan/checks/`; slice B and slice C each add their module to the `plan/` row of the module table (`CODEMAP.md:124`) and to `src/decoy_engine/_MAP.md`.

Guard tests, one per rule: a parametrized test that drives the entries of promise 1, 2 or 3 with one refused config and expects the same code from each.

## 7. Acceptance tests

Each test is landed red first. The mutation is the smallest source edit that must turn it red.

| # | Test | Mutation that turns it red |
|---|---|---|
| A1 | `shift_window_problem` returns `min_days_invalid` / `max_days_invalid` for `False`, `True`, `0.4`, `1.0`, `"7"`, `""`, `None`, `[1]`, an `int` subclass and an `int` subclass whose `__eq__` is false for every value; no problem for every integer pair other than (0, 0) | `is_whole_days` uses `isinstance` |
| A2 | `{min_days: 0, max_days: 0}` returns `window_zero`; `{min_days: 0}`, `{max_days: 0}`, `{min_days: 5, max_days: 5}`, `{min_days: 1, max_days: 0}` return no problem | drop the (0, 0) test; or test `low == high` |
| A3 | `jitter_days` 0 and -1 return `jitter_days_invalid`; 1 returns no problem | lower limit back to 0 |
| A4 | the four entries of promise 1 refuse one config per A1-A3 word with `date_shift_window_invalid` at `tables.<t>.columns.<c>.provider_config.<key>`; column and nested child | remove `check_date_shift_window` from one entry |
| A5 | with the plan check replaced by a no-op: the handler on full-frame, default, chunked and FK-sequential routes, `resolve_operator_params` (`date_shift` branch), native admission (`DATE_SHIFT_PROBLEM_CODES`, `date_shift_window_zero` included) and `date_preserve` each refuse every A1-A3 config | `_resolve` skips the `is_whole_days` test |
| A6 | `text_mask` with a non-integer or (0, 0) bound is refused at compile; the span reader raises for the same config without compile; `resolve_operator_params` (`text_mask` branch) returns `date_shift_bounds` equal to the keys as written and the span reader refuses them; integer bounds beside `token` and `detectors` resolve; (30, -30) and (-30, 30) give equal spans | `bounds_only` removed at either site; `order_window` removed |
| A7 | `windowed_date` non-integer bound: refused at compile with `windowed_date_days_not_int` at the full position, by `from_dict` at `provider_config.<key>`; own-anchor `max_days: 0` and (0, 0): `windowed_date_self_anchor_window_zero` at compile, on full-frame, lane and chunked entry, and by `from_dict(cfg, own=column)`; own-anchor (1, 5) and (5, 5), and other-anchor (0, 0), are accepted | `from_dict` skips the rule; the handler drops `own=` |
| A8 | every window of a grid of accepted configs (38 `date_shift` windows, 10 `windowed_date` windows) compiles on the entries of promise 1, and for each `date_shift` window the shifts drawn for 12 distinct dates include a value other than 0 | accept (0, 0) |
| A9 | source scan: no `int(` applied to `min_days`, `max_days` or `jitter_days` in `transforms/date_shift.py`, `text_mask.py`, `windowed_date.py` | add one |
| A10 | refusal text (promise 8): for each code of 5.6, a config whose refused value is a marker string or marker number gives a message and a path that do not hold the marker | interpolate the value into one message |
| A11 | own anchor written as a number: a column named `2020` with `anchor: 2020` and (0, 0), or `max_days: 0` alone, is refused with `windowed_date_self_anchor_window_zero` by the plan check and by `from_dict(cfg, own="2020")`; the same column with `anchor: 2021` (a declared column) is accepted | compare `cfg.get("anchor") == own` without `str` |
| A12 | size rule: `min_days: -36501`, `max_days: 36501` and `jitter_days: 36501` are refused for `date_shift` (`date_shift_window_invalid`, words `*_out_of_range`) on the four entries and by the handler without compile; the same two bounds for `text_mask` at compile and at the span reader; for `windowed_date` with `windowed_date_window_out_of_range` at compile, by `from_dict` and on the generate side; 36,500 and -36,500 are accepted for each | set `MAX_ABS_SHIFT_DAYS` to 36,501; give `windowed_date` its own limit |
| B1 | `joint_mask_columns_problem` words for a string, a tuple, a non-string item, an empty-string item, a duplicate, the own column missing; a list subclass is judged as a list | drop a clause |
| B2 | the three entries of promise 2 refuse each clause 1-5 config with the code of 5.6; the documented example with `passthrough` siblings, the same list declared on each member, and a listed column with its own `hash` or `faker` entry compile and run on full-frame and default | drop the declared-column test; skip nested sites |
| B3 | with the plan check replaced by a no-op, the handler refuses clauses 1, 2 and 4 at `joint_masks.columns`; a listed column the source lacks is created by the group | drop `own=` at the handler call; refuse a column the frame lacks |
| C1 | each position of 1.3 given as a tuple, a dict (for a list), a list of pairs (for a mapping), an iterator and a string is refused with `config_container_invalid` at that position by the six raising entries of promise 3; `estimate_job` returns the estimate of promise 3; no entry raises an uncoded `TypeError` or `AttributeError` | remove one position from the check; remove one call site |
| C2 | the same config in list form, with `list` and `dict` subclasses, after `model_validate(...).model_dump()`, and a table with `columns: []`, compiles and runs | refuse `None` for an optional container; use `type(x) is list` |
| C3 | with the `config_bindings` call replaced by a no-op, `run_pipeline` (four modes), `run_mask_chunked` and `run_mask_pipeline_chunked` refuse a tuple `tables`, tuple `children` and tuple key `columns` with `config_container_invalid` | remove the call in `prepare_declared_execution_sources` |
| A13 | `MAX_ABS_SHIFT_DAYS` is below the shortest period of every accepted full-date form with a two-digit year, for start dates from 1969 to 2068 and both directions | raise `MAX_ABS_SHIFT_DAYS` to 36,519 |
| E1 | harvest: every `date_shift`, `windowed_date`, `text_mask` and `joint_mask` entry in the shipped disguises, the recommendation defaults, the documented examples and `testflight/jobs` satisfies the rules | change a shipped value to a refused one |

## 8. Valid documented configs

Every `date_shift`, `text_mask`, `windowed_date` and `joint_mask` entry of the YAML and JSON files of the engine and the CLI, and every `min_days`, `max_days` and `jitter_days` literal of the engine and the CLI, satisfies the rules. For every caller, the platform included, each bound must be an integer as written. Outside test files the largest day bound is 365.

| Source | Value | Under the rules |
|---|---|---|
| `disguises/*.yaml` (10 files) | `jitter_days: 30`, `14` | accepted |
| `profiling/recommendations.py:163`, `:178`, `:192` | `jitter_days: 15` | accepted |
| `CLI:src/decoy/templates/hipaa.yaml`, `pci.yaml`, `hipaa.decoy`, `pci.decoy`, `lang/_shapes.py` | `min_days: -30, max_days: 30` | accepted |
| `docs/strategies.md`, `docs/qa/07-mask-dates-and-numbers.md`, `docs/proof-manifest.json` | integer bounds; `min_days: 30, max_days: -30` | accepted |
| `testflight/jobs/b_retail_m2m/manifest.yaml` | `joint_mask` on `city` and on `state`, same list | accepted |
| `docs/strategies.md` `joint_mask` example | one entry, `columns: [zip, city, state]` | accepted; slice B extends the example to show `city` and `state` declared in the table |

Documentation edits: `docs/strategies.md:399-403` states the bounds as exact integers within 36,500 days and `jitter_days` as "an integer from 1 to 36,500"; the `text_mask` section states the bound rule; the `windowed_date` section states the integer, size and own-anchor rules; the `joint_mask` section states Rule B; the Python API page states Rule C.

## 9. Existing tests rewritten

The table is every existing test that the three slices change, among the test files outside `tests/sentry` that name a day-bound key, `joint_mask`, `windowed_date`, an estimate or chunked entry, or `relationships`, and `tests/unit/plan`.

| Test | Count | Slice | Rewritten to |
|---|---|---|---|
| `tests/unit/transforms/test_date_shift_window.py`: the two `test_non_jitter_coercion_*` tests | 12 | A | each non-integer value is `*_invalid` |
| same file: `::test_jitter_days_is_a_symmetric_window[0]`, `::test_native_admission_takes_a_valid_window` (both cases), `::test_valid_windows_compile[*-provider_config3]`, `::test_bad_window_is_a_fixed_problem_and_a_value_free_error[cfg12-max_days_out_of_range]` | 6 | A | `jitter_days: 0` and the string bound are refused (`jitter_days_invalid`, `max_days_invalid`); the accepted cases use bounds within 36,500 |
| `tests/unit/plan/checks/test_nested_children_checks.py` case `date_shift-cfg6` | 2 | A | the case uses an integer bound, so the missing `date_format` is what is refused |
| `tests/parity/date_range/test_date_range_review1.py::test_4_*` | 4 | A | a window that holds 0, with the test asserting that the drawn shift of the edge date is 0 and then asserting the output |
| `tests/parity/date_range/test_date_range_review1.py::test_3_*`; `tests/parity/date_range/test_date_range_formats.py::test_a_malformed_cell_is_quarantined_not_refused`, `::test_a_malformed_cell_stays_a_format_error_with_an_empty_compute_range` | 7 | A | the empty compute range is built with a window of 36,500 days and a date range narrower than the window |
| `tests/physical/test_shadow_date_shift.py::test_eligible_config_accepted_on_native_route`, `tests/unit/execution/test_date_shift_oracle_identity.py::test_large_integer_and_wide_range` | 2 | A | the wide window is 36,500 days; the bounds past it move to the refused cases |
| `tests/unit/generation/test_windowed_date_offsets.py::test_window_beyond_the_date_range_is_refused_at_parse`, `tests/unit/transforms/test_windowed_date.py::TestWindowedDateCompileVocab::test_mask_column_window_past_date_range_rejected_at_compile` | 6 | A | the refused bound is 36,501 and the expected position and text are those of `refuse_window_days` (the code stays `windowed_date_window_out_of_range`) |
| `tests/unit/transforms/test_windowed_date.py::TestWindowedDateCodedFailures::test_an_offset_that_crosses_either_end_is_offset_out_of_range` | 2 | A | the crossing is built with a bound within 36,500 and an anchor nearer the end of the date range |
| `tests/native/test_obs2_decline_records.py::test_serialized_code_values_are_pinned` | 1 | A | gains `date_shift_window_zero` |
| `tests/physical/test_shadow_date_shift.py::test_operator_matches_oracle_handler[0..0-*]` | 7 | A | the window is (0, 1); the refusal of (0, 0) has its own test |
| `tests/physical/test_shadow_date_shift.py::test_operator_parse_strictness_matches_oracle`, `::test_operator_refuses_far_dates_like_the_oracle` | 2 | A | the window is (0, 1), with the same assertions |
| `tests/physical/test_shadow_date_shift.py::test_kat_native_output` | 1 | A | the (0, 0) vector is refused on both routes; the formula tests assert its offsets |
| `tests/unit/transforms/test_joint_mask.py::TestConfigValidation::test_string_columns_already_rejected` | 1 | B | expects `joint_mask_columns_invalid` |
| `tests/unit/execution/test_nested_strategy_strict_json.py::TestNullFreeIntegerLeavesAreUnchanged::test_every_scalar_child_matches_its_flat_run` | 1 | B | `joint_mask` is outside the parity list; its flat and nested codes have their own test |

Total 54 tests: 52 in slice A, 2 in slice B. Slice C changes no existing test: `tests/native/test_native_dispatch.py` (a table with `columns: []`), `tests/unit/plan/checks/test_relationship_keys.py` and the relationship suites pass with it. In `tests/vectors/date_shift_kat.json`, the one vector written with a bound of 106,751 days is replaced by one at 36,500 days, with its expected value computed by the documented offset formula; the other vectors keep their values.

Sentries that move with the change: `tests/sentry/test_date_shift_window_reader.py` with its baseline and the config-refusal text baseline (slice A, one key removed from each), the legacy-call count (slice A, 485 to 484), `tests/sentry/test_secret_material_census.py` (line-keyed rows of `transforms/text_mask.py`, slice A, and `transforms/joint_mask.py`, slice B), and `docs/reasons.md` (six identities).

## 10. What moves

| File | Slice | Change | Lines |
|---|---|---|---|
| `transforms/date_shift.py` | A | rule A, size limit, `windowed_date` rule | 159 to 260 |
| `transforms/text_mask.py` | A | reader asks the resolver | 667 to 666 (ceiling 670) |
| `transforms/windowed_date.py` | A | `from_dict` asks the rule | 592 to 582 |
| `plan/_checks_windowed_date.py` | A | one call | 133 to 135 |
| `plan/checks/_text_mask_strategy.py` | A | bounds check | +9 |
| `execution/_strategies/_windowed_date.py` | A | `own=column` | 1 |
| `reasons/route/_slice.py`, `execution/native/_route_decline_codes.py` | A | `window_zero` member | +8 |
| `reasons/plan/_part2.py` | A, B | four identities | +25 |
| `tests/sentry/test_date_shift_window_reader.py`, `tests/sentry/baselines/date-shift-window-reader.json`, `tests/sentry/baselines/config-refusal-text.json` | A | one key removed from each | -8 |
| `tests/sentry/safe_output/test_legacy_refusal_messages.py`, `tests/sentry/baselines/sentry-limits.json` | A | `LEGACY_CALLS` 485 to 484 | 2 |
| `transforms/joint_mask.py` | B | list rule | 449 to 483 |
| `execution/_strategies/_joint_mask.py` | B | nested refusal, `own=` | +10 |
| `plan/checks/_joint_mask.py` | B | new | 96 |
| `plan/checks/_required_settings.py` | B | one call | +2 |
| `plan/checks/_containers.py` | C | new | 99 |
| `plan/checks/_provider_bindings.py`, `execution/_guards.py`, `execution/capacity.py`, `execution/_job_estimate.py` | C | one call each | +10 |
| `profile/_declared_columns.py` | C | `config` property | +5 |
| `reasons/plan/_part3.py` | C | one identity | +7 |
| docs | all | `strategies.md`, `reasons.md`, `compatibility-contract.md` (three dated paragraphs), Python API container note, `CODEMAP.md`, `_MAP.md`, three changelog fragments | |

Baselines moved: the pending-identity list (six identities), the secret-material census (line-keyed rows), the two baseline removals and the lowered legacy-call bound of section 4.5, and the decline code list pinned by `tests/native/test_obs2_decline_records.py` (one member). No baseline gains a key other than the six identities; the module-size census gains no entry.

Size: source +418 / -44 over 22 files; tests are six new files of about 1,290 lines and changes to 18 existing files (+177 / -110), which are the rewrites of section 9, the tests added beside them, the vector file and the sentry baselines.

Ordering with the text-option work: if it defines its own list of the `text_mask` bound keys, whichever lands second deletes that list, uses `WINDOW_BOUND_KEYS` of `transforms/date_shift.py` and keeps `transforms/text_mask.py` out of the window reader census. That work and slice B each add one import and one call at the end of `plan/checks/_required_settings.py`; the second to land keeps both lines.

## 11. Slices

Each slice is its own commits. The source and test changes of a slice do not depend on another slice. Slices B and C each add text to shared documents beside slice A's, so applying one of them alone needs those document conflicts resolved.

| Slice | Content | Risk | Size | Stop |
|---|---|---|---|---|
| A | rule A: resolver, size limit, `text_mask`, `windowed_date`, route member, the baseline edits of section 4.5, tests A1-A12, the A rows of E1 and section 9, docs | R2 | M | stop if a shipped config becomes refused, an output digest of an accepted config moves (other than a `text_mask` pair written high first), or the ratchet needs an `approved_growth` row |
| B | rule B: list rule, plan check, handler, tests B1-B3, `joint_mask` docs and example | R2 | S | stop if `b_retail_m2m`, the documented example or a test that uses a second writer is refused |
| C | rule C: container check, four call sites, tests C1-C3, Python API note | R2 | S | stop if a config built by `model_dump()` or a table with `columns: []` is refused |

Order when all land: A, C, B. A and B both add identities to `reasons/plan/_part2.py` in separate places.

## 12. Gates

Per slice and on the three together: the full engine suite; the whole `tests/sentry` tree; `python scripts/dev/ratchet_check.py --base origin/main --with-base`; `python scripts/dev/registry_renumber.py --check`; `python scripts/dev/check_fragment.py --base origin/main`; import-linter 2.15 (`lint-imports`); ruff 0.15.22 (`check` and `format --check`); mypy 2.3.0 on the touched packages; the docs hygiene check; the CLI suite against the built engine wheel.

## 13. Decisions

1. A `text_mask` bound is refused with `plan.date_shift_window_invalid`; the position names the `text_mask` column and key.
2. `date_shift` and `text_mask` order a pair written high first; `windowed_date` refuses it.
3. A listed `joint_mask` column with a strategy of its own is accepted.
4. A constant non-zero `date_shift` window is accepted.
5. An `int` subclass bound from the Python API is refused; a `list` or `dict` subclass container is accepted.
6. One size limit, 36,500 days, for every day bound; it reuses the existing out-of-range codes.
7. A `windowed_date` anchor is compared as text, as the anchor-reference check reads it.
8. The `windowed_date` rule lives in `transforms/date_shift.py`, so the window reader census gains no key.
