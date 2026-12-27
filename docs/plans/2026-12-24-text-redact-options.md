Status: built

# TEXT-REDACT-OPTIONS: text_redact and text_mask options are validated at compile

Date: 2026-12-24. Base: engine `origin/main` `592fdd057`. CLI `origin/main` pins `decoy-engine==0.28.19`.

Roadmap row: TEXT-REDACT-OPTIONS, for release 0.1.0 (engine first, then one CLI test). The pre-GA rule applies: a new refusal needs no migration and replaced behavior is deleted, not kept behind a switch.

Rules consulted: the engine repository rules (validation never mutates, land the assertion test first, module size, package fan-out, pre-GA hard delete, use established methodology), dev-rules `reuse-first.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `CLI:` is the CLI repo. Line numbers are at the base commit.

Risk: R2 (new refusals, refusal text, every reader of the options on the run path). The CLI slice is R1. No slice is R3.

Design in one paragraph: `text_redact` reads four option keys and `text_mask` eight. One pure module says which keys and values the strategies run. A plan check asks it for every `text_redact` and `text_mask` column and nested child and refuses the first key or value it does not accept, with a registered reason code and a path that names the table, the column and the option, never a value. The nested column's own key set is closed in the same row, so an option cannot be written at a level no reader reads. Every place that reads the options on the run path is replaced by one resolver that asks the same module and raises, so a config the check admits is the only kind any route runs.

## 1. Goal and the pinned guarantees

Goal: for `text_redact`, an option key the strategy does not read, a value of the wrong type, and a detector or entity id the engine does not have are refused by `decoy validate` and `decoy run` before any source is read. For `text_mask`, a key the strategy does not read and an `ner` option outside the same rule are refused. For `nested`, a key its reader does not read is refused.

The row is wider than a type check on `token` and `detectors`: it also closes the key set, takes ids from the engine's fixed sets, requires a string `token`, reads `label_token` as an exact boolean and requires a non-empty `ner` mapping. They are in one row because one closed rule is simpler to state, test and keep than a list of individual checks.

### 1.1 The text_redact rule

For a `text_redact` column (`provider_config`) and for a `text_redact` child of a `nested` column (`strategy_config`):

| Key | Accepted | Meaning |
|---|---|---|
| (the mapping itself) | absent, or a mapping holding only the four keys below | a key outside the four is refused |
| `token` | a string, the empty string included | the replacement text |
| `label_token` | `true` or `false` | replace with `[REDACTED:<detector id>]` instead of `token` |
| `detectors` | null, or a list whose items are ids from the built-in span detector set (`detection.detectors.SPAN_DETECTOR_IDS`: `email`, `iban`, `icd10`, `ipv4`, `npi`, `pan`, `ssn`, `street_address`, `url`, `us_phone`, `us_zip`) | null and the empty list both mean every detector, as documented |
| `ner` | null, `true`, `false`, or a non-empty mapping with only `model` (a string or null) and `entities` (null, or a list of `person_name` and `location`) | null and `false` mean off; an empty or null `entities` means every mapped entity |

Types are exact: `true` is not a string, `"false"` is not a boolean, `1` is not `true`, a string is not a one-item list.

### 1.2 The text_mask rule

For a `text_mask` column and nested child: the mapping holds only `token`, `detectors`, `per_detector_strategy`, `unmatched_span_policy`, `sub_floor_span`, `min_days`, `max_days` and `ner`, and `ner` follows the row of 1.1. The values of the other seven keys stay with the checks that own them (`plan/checks/_text_mask_strategy.py` for `detectors` and `per_detector_strategy`); this row adds no type rule for them.

### 1.3 The nested key rule

A `nested` column's `provider_config` is one of two closed forms: the single form holds only `target`, `strategy`, `strategy_config`, `namespace` and `pool_size`; the rules form holds only `rules` and `pool_size` (the column's pool size, which every `faker` child uses). Any other key is refused, including `strategy_config` or `namespace` beside `rules`. Each rule's key set is already closed (`plan.nested_rule_key_unknown`).

### 1.4 What this row promises

1. `compile_plan` and `run_config_only_checks` refuse a config that breaks 1.1 with `config.mask.text_redact_option_invalid`, one that breaks 1.2 with `config.mask.text_mask_option_invalid`, and one that breaks 1.3 with `plan.nested_key_unknown`, each as `PlanCompileError`. Both entry points run the same checks, so `decoy validate` and `decoy run` refuse the same configs.
2. The option check walks every strategy site (`plan/checks/_strategy_sites.py`), so a child of a `nested` column, in the single form and in each rule, is held to the same rule as a top-level column.
3. The refusal `path` is the config position of the refused key or list item (`tables.<table>.columns.<column>.provider_config.token`, `...detectors[2]`, `...ner.entities[0]`, `...provider_config.rules[1].strategy_config.token`). A key outside the set is refused at the mapping that holds it and is not named: a key is text the config wrote. The text is the code's registered summary, which lists the keys the strategy reads. No option value, list item or written key appears in `str(exc)`, `exc.path`, `exc.args`, the finding object or any rendered surface. Table and column names appear as they do in every other plan refusal.
4. For a config the check admits, every option is applied as written on every route: `token` (or the label) is what replaces each matched span, the listed detectors are the ones that run, and NER runs with the given model and entities when `ner` is on. A `token` that equals the matched text is applied like any other token.
5. Defense in depth: every reader of `text_redact` options on the run path goes through one resolver, and every `text_mask` entry point runs the `text_mask` rule. Reached with a config that breaks the rule (a plan not built by `compile_plan`), each raises `StrategyError` with `runtime.text_option_invalid` before a cell is read.
6. The checks and the resolvers ask the same module (`transforms/text_options/`), so they cannot disagree: for every config, the check refuses exactly when the resolver raises.
7. For an admitted config the output of every route is the one the existing parity suites pin, byte for byte.
8. Validation never mutates: the checks read the config and return nothing; an admitted config reaches the plan unchanged.

## 2. Non-goals

- No change to which text a detector matches, to the span overlap rule, to NER inference or to the native kernels.
- No new option and no renamed option.
- No type rule for the seven `text_mask` keys other than `ner`, and no option rule for any other strategy.
- The two route reasons `route.text_redact_token_not_string` and `route.text_redact_detectors_malformed` stay registered and are not produced: the admission predicate raises for those configs. Retiring the two identities is a registry change with its own decision (section 12).
- No pydantic model for `provider_config`. Section 3 says why.
- No CLI change to how a refusal position is printed (section 12).

## 3. Established solutions

Search run on 2026-12-24: the JSON Schema object reference and the Pydantic configuration and strict-mode pages, and the codebase (`rg` for `provider_config`, `StrategyRequirement`, `strategy_sites`, `config_refusal`, `check_.*_config`, and the plan checks of `truncate`, `fpe`, `text_mask`, `formula` and `nested`).

| Source | What it says or does | Use here |
|---|---|---|
| JSON Schema (`type`, `enum`, `additionalProperties: false`) | A closed object: each property has a type, an enumerated value comes from a fixed list, and a property outside the schema fails validation. | The shape of the rule: a fixed key set, one type per key, ids from a fixed set. |
| Pydantic (`extra="forbid"`, strict mode) | Unknown keys are ignored unless `extra="forbid"`; values are coerced unless strict mode is on. | The two lenient defaults this rule turns off for these keys: no ignored key, no coercion. |
| Pydantic and `jsonschema` error reports (`errors(include_input=False)`); OWASP ASVS 7.4.1, CWE-209 (cited by `_config_text/_refusal.py`) | A validation failure is a location, a closed error type and what was expected, with the input left out. | The refusal: position, fixed text, never the value. |
| `plan/_checks_truncate.py`, `plan/_checks_fpe.py`, `plan/_checks_bucketize.py`, `plan/_checks_categorical.py` | The same two-part change made earlier for four strategies: a compile check refuses the option, and the handler raises `StrategyError`. | Promises 1 and 5. |
| `plan/checks/_text_mask_strategy.py`, `plan/checks/_nested_rules.py` | The `text_mask` detector check over `strategy_sites`; the closed key set of a nested rule. | The walk; the key rule of 1.3 extends the existing rule check to the column level. |
| `plan/checks/_formula_types.py` `check_mask_formulas`, called from `check_required_strategy_settings` | An option-value check for one mask strategy, run by both compile entry points, with a `config.mask.*` code. | The call site and the code namespace. |
| `_config_text/_refusal.py` `config_refusal`, `plan/_errors.py` `refusal_error` | The one builder of config refusal text and the one mapping to `PlanCompileError`. Closed arguments only; a sentry enforces the call shape. | The option refusal is built here, so promise 3 holds by construction and no baseline entry is added. |
| `transforms/dates/` | A named sub-package under `transforms/`, which is at its fan-out cap of 25 modules. | The home of the rule: `transforms/text_options/`. |

Options compared for where the rule lives:

| Option | For | Against | Verdict |
|---|---|---|---|
| A pydantic model per strategy at config load | declarative | `provider_config` is a free mapping for every strategy; a nested child's `strategy_config` is not a model field; pydantic's default text holds the input; one strategy would get a second validation mechanism | no |
| A `StrategyRequirement` descriptor (`contracts/strategy_requirements.py`) | one table read by the catalog and the plan check | a descriptor says "this setting is missing" and holds no predicate; a type or id rule does not fit it | no |
| A plan check over `strategy_sites`, built with `config_refusal` | the mechanism four strategies already use; covers nested children; value-free by construction; runs in validate and run | one more check module | chosen |

Custom code left: the rule module (133 lines), the check module (123 lines) and two resolver functions (about 25 lines).

## 4. Where the work sits

### 4.1 Who reads the text_redact options

| # | Reader | Reads |
|---|---|---|
| 1 | `execution/_strategies/_text_redact.py:80` `TextRedactHandler.run` | `token`, `label_token`, `detectors` |
| 2 | `execution/out_of_core/_mask_group_b.py:258` `text_redact_array` | the same three |
| 3 | `execution/native/_operator_params.py:292` | the same three |
| 4 | `execution/out_of_core/_text_redact_native.py:66` `decline_reason` | the same three |
| 5 | `execution/_chunked_group_key.py:156` (the type a `group_key` sibling sees) | `token`, `detectors` |
| 6 | `execution/out_of_core/_mask_group_b.py:405` (the out-of-core output type) | `token` |
| 7 | `execution/native/_operator_config_rejections.py:390` `text_redact_config_rejection` | `token`, `detectors`, `ner` |

`ner` is resolved in one place (`_strategies/_ner_config.py`, shared with `text_mask`).

### 4.2 Checks beside this one

`ColumnConfig.provider_config` is `dict[str, Any]` (`config/_tables.py:99`), so the option rule is a plan check and not a model field. The neighbouring checks are `check_text_redact_ner_available` (`plan/_checks.py:410`; whether the NER model is installed), `check_text_mask_strategies` (the ids in `detectors` and `per_detector_strategy` of `text_mask`), the required-settings table and `check_nested_rules` (the key set of a rule; this row adds the column level).

### 4.3 What exists to reuse

- `plan/checks/_strategy_sites.py` `strategy_sites`: one walk over top-level columns and nested children.
- `_config_text` `config_refusal`, `config_root_position`, `ConfigPosition`, `Name`, `Problem`, `Expected`; `plan/_errors.py` `refusal_error`.
- `plan/checks/_required_settings.py` `check_required_strategy_settings`: already the host of two option checks, called by both compile entry points.
- `plan/checks/_nested_rules.py`: the rule-level key check and its `_refuse` helper.
- `detection/detectors.py` `SPAN_DETECTOR_IDS` and `detection/ner.py` `NER_ENTITY_MAP`: the two fixed id sets.
- `execution/_errors.py` `StrategyError`; the reasons catalog with `since=UNRELEASED`.
- `tests/unit/plan/checks/test_strategy_sites_matrix.py`: the matrix that holds every site consumer to all three forms.

### 4.4 Sentries that bound the design

- Module size (`tests/sentry/test_module_size.py`): `plan/_compile.py` is pinned at exactly 673 lines. The check is called from `check_required_strategy_settings`, as `check_mask_formulas` is, so `checks_passed` and its pinning tests do not move. `reasons/runtime/_part3.py` is at 595 lines, so the run-time identity goes in `_part1.py`.
- Package fan-out (`tests/sentry/layout/test_package_fanout.py`): `transforms/` holds 25 modules, the cap. The rule goes in the sub-package `transforms/text_options/`, with its row in `CODEMAP.md` ("Where Things Go") and in `_MAP.md`.
- Config refusal text (`tests/sentry/defects/test_config_refusal_text.py`), rule S2: in every `config_refusal` call the position is a `config_root_position(...)` call or a parameter annotated `ConfigPosition`, `expected=` is an `Expected.<MEMBER>` written at the call, and `choices=` is a module constant with an upper-case name.
- Reason registry (`tests/sentry/test_reason_registry.py`): the code passed to `refusal_error` is a `reasons` symbol written at the call, not a variable.
- Pending identities (`tests/sentry/test_reason_minor_fixtures.py`): each is named as a `namespace/code` span in a changelog fragment and described in `docs/reasons.md`; no numbered fixture.
- Nested site walker (`tests/sentry/test_nested_site_walker.py`): the option check uses `strategy_sites`.
- Import layers (`.importlinter`): `transforms` may import `detection`; `plan.checks` and `execution` may import `transforms`.

## 5. Design

### 5.1 The rule module

New sub-package `transforms/text_options/` (`__init__.py`, `_rule.py`):

- `TEXT_REDACT_OPTION_KEYS`, `TEXT_MASK_OPTION_KEYS`, `NER_KEYS`, `NER_ENTITY_IDS`.
- `text_redact_option_finding(options)`, `text_mask_option_finding(options)`, `ner_option_finding(ner)`: the first refused option in a fixed order, or `None`.
- `OptionFinding(fault, key, sub_key, index)`: a closed `OptionFault` (`not_a_mapping`, `unknown_key`, `wrong_type`, `unknown_id`, `empty`), engine-owned key names and an item index. It holds no refused value and no key the config wrote, so its `repr` is value-free.
- Types are compared with `type(x) is`, so `True` is not an integer and a `str` subclass is not a string. A list or a tuple is a list (a frozen seed holds tuples).
- No import of `plan`, `execution` or `reasons`.

### 5.2 The plan check

New module `plan/checks/_text_options.py`, one public function `check_text_options(config)`. For each site of `strategy_sites(config)` with strategy `text_redact` or `text_mask` it calls the rule on `site.config` and raises for the first finding:

- position: `config_root_position("tables", Name(table), "columns", Name(column), "provider_config", ...)`, then `"strategy_config"` for the single nested form or `"rules", <index>, "strategy_config"` for a rule, then the key, the sub-key and the item index. For an unknown key the position stops at the mapping;
- refusal: built by small functions that take `at: ConfigPosition` and write `Expected.<MEMBER>` at each call; the id and key lists are the module constants `_DETECTOR_CHOICES`, `_ENTITY_CHOICES`, `_REDACT_KEY_CHOICES`, `_MASK_KEY_CHOICES` and `_NER_KEY_CHOICES`;
- error: `refusal_error(reasons.config.MASK_TEXT_REDACT_OPTION_INVALID, refusal)` or `refusal_error(reasons.config.MASK_TEXT_MASK_OPTION_INVALID, refusal)`, each symbol written at its raise.

Call site: the last line of `check_required_strategy_settings`, after `check_mask_formulas(config)`. It runs in `compile_plan` and in `run_config_only_checks`.

What the user sees: the code, its summary and the path. The summary of the `text_redact` code names the four keys and the type of each; the summary of the `text_mask` code names its eight keys. The detector and entity ids are listed in `docs/strategies.md`; the path ends at the refused list item (`detectors[1]`), so the user knows which item to compare against that list.

One compile-time order to know: `compile_plan` runs the NER model check before this one, so a config with `ner` on, a refused `ner.entities` item and no installed model reports the model code first.

### 5.3 The nested key rule

In `plan/checks/_nested_rules.py`: `_check_keys(where, label, pc, allowed)` refuses a `provider_config` key outside `allowed` with `plan.nested_key_unknown` at `<column>.provider_config` (the key is not named). The single form allows `target`, `strategy`, `strategy_config`, `namespace`, `pool_size`. The rules form allows `rules` and `pool_size`; `target` and `strategy` beside `rules` keep their existing code (`plan.nested_rules_and_target_both_set`).

### 5.4 Reason codes

| Identity | Raised as | Where |
|---|---|---|
| `config.mask.text_redact_option_invalid` | `PlanCompileError` | `reasons/config/_part1.py` |
| `config.mask.text_mask_option_invalid` | `PlanCompileError` | `reasons/config/_part1.py` |
| `plan.nested_key_unknown` | `PlanCompileError` | `reasons/plan/_nested_rules.py` |
| `runtime.text_option_invalid` | `StrategyError` | `reasons/runtime/_part1.py` |

All four are `since=UNRELEASED`, named in the changelog fragment and described in `docs/reasons.md`.

### 5.5 The resolvers and every reader

`_strategies/_text_redact.py` gains `checked_options(cfg) -> (token, label_token, detector_ids)`: it raises `StrategyError(code=runtime.TEXT_OPTION_INVALID, strategy="text_redact")` when the rule returns a finding, and otherwise returns the three values with an empty or null `detectors` as `None` (every detector). `_strategies/_ner_config.py` gains `checked_text_mask_options(cfg)`, which raises the same code with `strategy="text_mask"`.

| Reader of 4.1 | After |
|---|---|
| 1 `TextRedactHandler.run` | calls `checked_options` |
| 2 `text_redact_array` | calls `checked_options` |
| 3 `_operator_params.py` | calls `checked_options` |
| 4 `_text_redact_native.decline_reason` | calls `checked_options` |
| 5 `_chunked_group_key.py` | calls `checked_options`, then returns `string` |
| 6 `_mask_group_b.py` output type | calls `checked_options`, then returns `string` |
| 7 `text_redact_config_rejection` | calls `checked_options` first; `ner` is the one decline |

`text_mask`: `TextMaskHandler.run`, the out-of-core `text_mask` entry (`_mask_group_c.py`) and `text_mask_config_rejection` call `checked_text_mask_options` before reading `ner`.

The module docstring of `_text_redact.py`, the docstrings of the two admission predicates and the `text_redact` paragraph of `docs/compatibility-contract.md` are rewritten to the rule.

## 6. Each route

| Route cell | A config the rule refuses | The same config with the plan check disabled |
|---|---|---|
| validate (`run_config_only_checks`) | refused with the compile code | n/a |
| single table: full-frame, auto-chunk lane, chunked entry (`run_mask_chunked`) | refused at compile | `runtime.text_option_invalid` |
| parent and child: `sequential`, `out_of_core`, default routing, `full_frame` | refused at compile | `runtime.text_option_invalid` |
| `nested` child, single form and rules form | refused at compile | `runtime.text_option_invalid` |
| a `group_key` column grouped by a `text_redact` column | refused at compile | `runtime.text_option_invalid` |

`nested` is not chunk-safe, so its cells are the full frame, the auto-chunk lane and the parent-and-child job. A config the rule admits is applied on every cell (promises 4 and 7).

## 7. Acceptance tests

Each test names the mutation that must turn it red.

| # | Test | Mutation that must go red |
|---|---|---|
| AT1 | `tests/unit/transforms/text_options/test_rule.py`: a table of every row of 1.1 and 1.2, accepted and refused, with the fault, key, sub-key and index of each finding; the `repr` of a finding holds no refused value and no written key. | Drop one clause of the rule; add the refused object to the finding. |
| AT2 | Property tests (Hypothesis) in the same file: for each key of `TEXT_REDACT_OPTION_KEYS`, a generated value of another type is refused at that key; a generated id outside the set is refused at its index; a generated key outside the set is refused; a config built only from accepted values passes. A second assertion fails when a key is added to the key tuple without a type rule in the test. | Replace `type(x) is bool` with `isinstance(x, int)`; accept a string for `detectors`. |
| AT3 | `tests/sentry/test_text_option_readers.py`: an AST scan of every function under `src/decoy_engine`, whether or not it names a strategy. Each function that reads `token`, `label_token`, `detectors` or `ner` by key is listed, with its number of reads of each value key; the `text_redact` readers are the resolver and the rule. A planted helper makes the scan report it. | Give any module its own `cfg.get("token")` in a `text_redact` function (readers 1 to 7 each). |
| AT4 | `tests/unit/plan/checks/test_text_options.py`: each fault gives `PlanCompileError`, the code and the exact `path` of promise 3; `compile_plan` and `run_config_only_checks` both raise it. | Remove the call from `check_required_strategy_settings`. |
| AT5 | `tests/unit/plan/checks/test_strategy_sites_matrix.py`: the option check on the three forms (top, single, rules) for both strategies, with the path of each. | Read `config["tables"]` columns directly instead of `strategy_sites`. |
| AT6 | Value-free: for each fault, with a canary string as the refused value, list item and written key, no rendered surface of the exception (`tests/_exception_surfaces.rendered_surfaces`) holds the canary. | Add the written key to the path; put the config in the exception's args. |
| AT7 | Agreement (promise 6), property test: for a generated config, the check refuses exactly when `checked_options` (or `checked_text_mask_options`) raises. | Give a resolver its own copy of one clause. |
| AT8 | Fail closed (promise 5), with the plan check disabled (`tests/unit/execution/test_text_option_routes.py`): each refused config raises `runtime.text_option_invalid` on the route cells of section 6, including a nested child in both forms and a `group_key` sibling; plus direct unit tests that need no compiled companion: `_text_redact_native.decline_reason`, `text_redact_config_rejection` and `text_mask_config_rejection` each raise for a refused config (`tests/parity/test_ooc_text_redact_native_routing.py`, `tests/sentry/defects/test_config_rejection_codes.py`). | Give any one reader its own normalization in place of the resolver. |
| AT9 | Promise 4, property test (`tests/unit/execution/test_text_redact.py`): for a generated admitted config (a detector selection, a non-empty `token` that does not occur in the source cells, `label_token`), each cell that holds a span of a selected detector comes out holding the token (or the label) in place of that span, on the handler and on the out-of-core array function, and the two agree. One fixed case covers a `token` equal to the matched text. Admitted configs on every route cell are in `tests/unit/execution/test_text_option_routes.py`. | Make `checked_options` return `[]` instead of `None` for an empty list; drop `label_token` from the resolver's result. |
| AT10 | No output change (promise 7): the existing parity suites for `text_redact` and `text_mask` stay green without edits to their admitted-config cells. | Change the default token or the meaning of `detectors: []`. |
| AT11 | Validation never mutates: a deep copy of the config equals the config after the check, for accepted and refused inputs. | Normalize `detectors` in place in the check. |
| AT12 | `tests/unit/plan/checks/test_nested_rules.py` `TestNestedKeysAreClosed`: a key beside `strategy` on the single form (an option written flat, `provider_config`, a misspelt `strategy_config`) and `strategy_config` or `namespace` beside `rules` are refused with `plan.nested_key_unknown` at the mapping, by both entry points; the four child keys pass. | Skip `_check_keys` on either form. |
| AT13 | Reason registry: the four identities are registered, `UNRELEASED`, named in the fragment and in `docs/reasons.md` (the existing registry sentries for the registry and the fragment; `tests/unit/plan/checks/test_text_options.py` for `docs/reasons.md`). | Remove the `docs/reasons.md` paragraph or a fragment span. |
| AT14 (CLI, blocked on an engine release that holds this row) | `CLI: tests/e2e/config_explicit/test_text_redact_options.py`: for a refused `token`, `detectors` and detector id, `decoy validate --json` exits with the input exit code and prints the code; `decoy run --no-native` exits non-zero and creates no target file; neither prints the option value. | Pin an engine without the check. |

## 8. What moves

Source (new): `transforms/text_options/__init__.py`, `transforms/text_options/_rule.py`, `plan/checks/_text_options.py`.

Source (changed): `plan/checks/_required_settings.py`, `plan/checks/_nested_rules.py`, `reasons/config/_part1.py`, `reasons/plan/_nested_rules.py`, `reasons/runtime/_part1.py`, `execution/_strategies/_text_redact.py`, `execution/_strategies/_ner_config.py`, `execution/_strategies/_text_mask.py`, `execution/_chunked_group_key.py`, `execution/native/_operator_params.py`, `execution/native/_operator_config_rejections.py`, `execution/out_of_core/_mask_group_b.py`, `execution/out_of_core/_mask_group_c.py`, `execution/out_of_core/_text_redact_native.py`, `plan/checks/_strategy_sites.py` (`tables` as any sequence), `detection/ner.py` (`ner` as any mapping); docstrings only in `execution/native/_chunked_schema_rule.py` and `execution/_sequential_native_ops.py`.

Docs: `docs/strategies.md` (the rule table under `text_redact`, the key list under `text_mask`), `docs/reasons.md` (one paragraph, placed before the GEN-REL E1 paragraph), `docs/compatibility-contract.md` (the `text_redact` route paragraph), `CODEMAP.md` (the Transforms row), `src/decoy_engine/_MAP.md`, `changelog.d/text-redact-options.md` (`### Changed`), this plan.

Tests (new): `tests/unit/transforms/text_options/test_rule.py`, `tests/unit/plan/checks/test_text_options.py`, `tests/sentry/test_text_option_readers.py`, `tests/unit/execution/test_text_option_routes.py`.

Size of the two code commits (source, tests, docs and fragment): 44 files, +1,472 / -332. New public names: the four reason identities of 5.4 and, in `transforms.text_options`, `TEXT_REDACT_OPTION_KEYS`, `TEXT_MASK_OPTION_KEYS`, `NER_KEYS`, `NER_ENTITY_IDS`, `OptionFault`, `OptionFinding`, `ner_option_finding`, `text_redact_option_finding` and `text_mask_option_finding`. Nothing is added to `decoy_engine.__all__`.

Sentries, baselines, registries and pins:

- `tests/sentry/baselines/config-refusal-text.json`: no entry added (the check is built with `config_refusal` in the S2 shape).
- `scripts/dev/sentry_registry.toml` `approved_growth`: no row.
- `tests/sentry/test_module_size.py`, `tests/sentry/layout/test_package_fanout.py`: no entry changes.
- `checks_passed` pins: unchanged (no new entry in `_compile.py`).
- Released reason manifests under `tests/fixtures/f29/`: unchanged.

## 9. Existing tests rewritten

These move to the rule in the same commit as the code they pin, and assert the refusal (on a compile path) or the raise (on a direct handler path):

| File | Change |
|---|---|
| `tests/unit/execution/test_text_redact.py` (`TestBadConfig`) | two tests become one parametrized raise test |
| `tests/unit/execution/test_group_key_chunked.py` | the two `text_redact` cells assert the compile refusal |
| `tests/physical/test_c6c_i_text_redact_unified.py`, `tests/native/test_c6c_i_text_redact_chunked.py`, `tests/native/_c6c_i_support.py` | the rule refuses two detector-list shapes; the `REFUSED_CONFIGS` cells assert the compile refusal |
| `tests/parity/test_phase_d_text_redact_seq.py` | the admit and T4b cells assert the raise |
| `tests/parity/test_phase_d_text_redact_seq_real.py` | the T2 case with an unknown detector id is removed; T4b holds the refusal |
| `tests/parity/test_ooc_text_redact_native_real.py` | the two cases with an unknown detector id are removed |
| `tests/parity/native/test_bucket_topcode_native.py` | the misspelled `detect` key of a `text_mask` column is `detectors` |
| `tests/parity/test_out_of_core_group_b_parity.py` | one test asserts the raise on both routes |
| `tests/parity/test_ooc_text_redact_native_routing.py` | a config the rule refuses raises `runtime.text_option_invalid` on every mode and on `decline_reason`; those configs have no decline cell |
| `tests/sentry/defects/test_config_rejection_codes.py` | the two decline rows become raise rows |
| `tests/native/test_c6c_i_text_redact_kernel.py` | five resolver rows and three `ner` rows that the rule refuses move to raise tests |
| `tests/native/test_c8_i_when_declines.py`, `tests/native/test_c8_i_when_auto_route.py` | the declined `when:` column is a `passthrough` column instead of a refused `text_redact` option |

A test that needs a column the native path declines keeps its purpose with `ner` or a non-string source in place of a refused option.

## 10. Slices

| Slice | Risk | Content | Gate |
|---|---|---|---|
| S1 | R2 | Everything in sections 5, 8 and 9: the rule module and its tests first (no behavior change), then the checks, the resolvers, every reader, the rewrites, the docs and the fragment. | Full gates. |
| S2 | R1 | CLI: AT14, after the CLI pins an engine release that holds S1. | Blocked on that release. |

One engine slice, not two. The slice is two commits (the pure rule module with AT1 and AT2; then the rest), and the two parts are one rule: they are released and cherry-picked together. Neither depends on a file that is not on `origin/main`.

## 11. Gates

The unit, parity, physical and native suites that name `text_redact`, `text_mask` or `nested`; `tests/sentry` whole; `tests/unit/plan`; `scripts/dev/ratchet_check.py --base origin/main --with-base`; `scripts/dev/registry_renumber.py --check --main origin/main`; `scripts/dev/check_fragment.py --base origin/main`; `scripts/dev/gates.sh --steps layers`; ruff and mypy as the repo gate runs them. The native suites run with and without the compiled companion.

## 12. Open points

1. `detectors: null` and `detectors: []` stay "every detector" (documented and tested). `token: null` and `label_token: null` are refused as a wrong type.
2. The detector and entity id lists are shown in `docs/strategies.md` and not in the refusal text. Adding them to the registered summary is possible (they are engine constants) at the cost of a summary that changes whenever a detector is added.
3. Retiring `route.text_redact_token_not_string` and `route.text_redact_detectors_malformed` (released identities that this row stops producing): a tombstone in the registry, as its own change.
4. A type rule for the other seven `text_mask` keys: a follow-up row, with the same module as its home.
5. The CLI prints a plan refusal as its summary and "At table ..., column ..., option ...". The engine `path` holds the option key; whether the CLI line shows it is CLI display work, checked in S2.

## 13. Not verified

- With the compiled companion installed: every native route cell.
- With spaCy installed: NER inference itself (the `ner` rule and its routes are covered with a stub model).
- The streaming sink, a `when:` gate on a parent-and-child job, and a resumed run.
- AT3 sees reads by a literal key; a loop over the mapping or a computed key is outside it.
