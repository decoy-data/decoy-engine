Status: plan

# KEY-LABEL-SEPARATION: one root per strategy

Date: 2026-12-26. Base: engine `origin/main` `84a955ca9`.

Roadmap row: KEY-LABEL-SEPARATION, a 0.1.0 row (engine; the CLI and the platform are read for effect only). 0.1.0 is not released, so the pre-GA rule applies: a replaced derivation is deleted, not kept beside the new one.

Rules consulted: engine repository rules (use established methodology and cite it in the module docstring, library code does not know its callers, validation never mutates, module size, land the assertion test first, pre-GA hard delete), dev-rules `development-loop.md`, `risk-and-exceptions.md`, `cross-cutting-concerns.md`, `security.md`, `api-and-compatibility.md`, `data-and-migrations.md`, `reuse-first.md`, `testing.md`, `proportionality.md`, `documentation.md`.

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. Line numbers are at the base commit.

Risk: R2 (masked values of keyed strategies change: compatibility contract 4.7 class C). No slice is R3: no vault format, no kernel ABI and no `SEED_PROTOCOL_VERSION` change.

Design in one paragraph: the mask root is the key of one strategy, `hash`, whose token is the join key of a namespace. Every other strategy derives its keys, seeds and draws from its own root, `HKDF-SHA256(ikm = mask root, salt = "decoy-engine/strategy-root/v1", info = "mask-strategy/<name>/v1")`, the shape the key provider, the positional PRF and the quarantine key already have. The root is chosen in one place, where a route hands a strategy its key, so a strategy body and a kernel are unchanged: they receive a root where they received the mask root. A fixed source that a strategy derives beside value-keyed sources is a purpose source. A purpose source carries its own two-byte domain tag. `hash` tokens, vault files, the kernel ABI and `SEED_PROTOCOL_VERSION` keep their values.

## 1. Goal and the rules

Goal: each keyed strategy derives its keys, seeds and draws from its own root (SP 800-57: one key, one purpose).

### 1.1 Rule 1: one key, one purpose

| Purpose | Key |
|---|---|
| `hash` (the join token of a namespace) | the mask root |
| every other strategy `<name>`, and the `<composite>` and `<group>` nodes | `strategy_root(mask_root, "<name>")` |
| vault keys and key-check values | the mask root, in the engine namespace `vault` and as a direct HMAC key |
| a non-deterministic `faker` position draw | the job seed, through the positional PRF; it reads no secret and no root |
| a non-deterministic `categorical` column | the positional PRF under the `categorical` root, so it needs the mask secret, on every entry point |

Two columns of one strategy in one namespace agree as before. A foreign-key child and its parent use the parent's strategy root. A `nested` leaf uses the root of the leaf's strategy. A pool that a route builds ahead of the draw is built under the `faker` root, the root the draw uses.

### 1.2 Rule 2: when a root is made

| Mask root handed to the dispatcher | Column | Result |
|---|---|---|
| 32 bytes or more (a custom provider may return more) | any | a 32-byte strategy root; `hash` keeps the mask root |
| shorter (the 8-byte job seed of a run with no secret) | keyed, not `hash` | refused with `KeyedStrategyRequiresSecret` before any root is made |
| shorter | not keyed | the context is handed on unchanged; no root is made |

"Keyed" is the shared per-column predicate `secret_providers.column_is_keyed`. `strategy_root` refuses a name that is not a registered strategy and a mask root under 32 bytes. A context that carries no mask root is an error at the dispatcher, never a pass-through.

Because a strategy root is always 32 bytes, the reduction `decoy-engine/formula-root/v1` in `transforms/formula.py` has no caller left: slice 2 deletes it and its label, and `value_seeds` takes a 32-byte root only.

### 1.3 Rule 3: a fixed source inside a strategy root

A fixed source added by this row is a purpose source; frozen tags keep their bytes. A purpose source is `FF 10 || label`, label 1 to 255 ASCII bytes. No canonical input starts with `FF 10`:

| Input | First bytes |
|---|---|
| text, decimal, date, zoned timestamp, binary (keyed on its text form) | UTF-8, never `F8`..`FF` (RFC 3629 section 3) |
| boolean | `00` or `01`, one byte |
| integer | the four length bytes of its body, below `FF` for any body under 4 GiB |
| float key domain | `FF 01` |
| naive timestamp key domain | `FF 02` |

| Strategy | Fixed source at base | After |
|---|---|---|
| `fpe`, `text_mask` fpe spans | `ff1-key/v1` | unchanged bytes, under the strategy root |
| `tokenize` | `tokenize-key/v1` + scope | unchanged bytes, under the strategy root |
| `shuffle` | column identity | unchanged bytes, under the strategy root |
| `joint_mask` | `joint_mask/keyed_row/v1`, `joint_mask/null_fallback/v1`, `joint_mask/gen_row/v1` | unchanged bytes, under the strategy root |
| `code_set` | `decoy.code_set.keyed_access.v1` | `purpose_source("code_set/keyed-access/v1")` |
| `faker` | empty source in namespace `faker/pool-build`; `faker/one-to-one-order` frames | `purpose_source("faker/pool-build/v1")`; `purpose_source("faker/one-to-one-order/v1")` + the frame |

### 1.4 Rule 4: engine namespaces

`vault` is an engine namespace, reserved as the `decoy-set-namespace-` prefix is. The `/computed:` marker, reserved today for a faker column's own `namespace` key, is reserved on every path. One predicate, `config.engine_namespace(name)`, answers for both, and it is asked in two places:

- Compile: every path a namespace is written on. A top-level column; a nested child; a nested rule (also when the column has a namespace of its own); a key of the `namespaces` block; a relationship binding. The refusal is `plan.namespace_reserved` for `vault` and the existing `plan.computed_draw_namespace_reserved` for the marker, each with a position that names the path, never the value.
- Run: the dispatcher of 5.2 asks it of the resolved namespace of the column it is about to run, so a plan built with checks off, or by a direct caller, is refused with `runtime.namespace_reserved` on every route before a value is derived.

### 1.5 What this row promises

1. A `hash` token is `derive(mask_root, namespace, canonical(cell))`: byte-equal to the base for every cell.
2. For every strategy but `hash`, every key, seed and draw that reads a secret is derived from `strategy_root(mask_root, name)`, on every route (full frame, sequential, chunked, out of core, physical shadow), in every pool pre-build, in `unmask` and in the support probe.
3. The mask root keys nothing but hash tokens, strategy roots, vault keys and key-check values.
4. Every route gives the same bytes for the same job (route parity holds at every slice).
5. An `fpe` column masked by this version is reversed by `unmask` of this version.
6. A vault written by an earlier build is read; `SEED_PROTOCOL_VERSION` stays 7; the companion ABI stays `decoy-native-abi-5`.
7. A strategy registered without a root name, a route that hands a handler an unscoped key, a fixed source that is not a purpose source or a listed frozen tag, and a second two-byte `FF` domain each fail a sentry.
8. An engine namespace is refused on every path and every route, with checks on and off.

## 2. Non-goals

- No change to `derive`, the canonical bytes, the `derive` salt or `SEED_PROTOCOL_VERSION`.
- No change to a vault format, a vault label or the key-check labels.
- No change in the companion: no label enters or leaves the kernel.
- No change to generation (`gen:` roots), subset sampling, the key provider, quarantine keys or pack signing: each has its own root or salt.
- No change to the faker position draw: it reads the job seed.
- No reader for values masked by an earlier build (pre-GA hard delete). The release note says: "Masked values of every keyed strategy except `hash` differ from earlier builds (`faker`, `categorical`, `shuffle`, `date_shift`, `formula`, `fpe`, `text_mask`, `tokenize`, `code_set`, `joint_mask`, `bucket_perturb`, `grouped_series`, `windowed_date`, `group_key`, multi-column groups, and these strategies inside `nested`). `hash` tokens, vault files and vault-backed reversal are unchanged; `categorical` with `deterministic: false` changes once too; a faker position draw is unchanged. To join old and new rows, mask the source again with this build, parents and children together. Reverse an `fpe` column with the build that masked it, before upgrading. No config change is needed, and an existing mask secret stays in use. A caller that ran `categorical` without a mask secret must supply one."
- No per-namespace or per-column roots: a root is per strategy; the namespace stays the HKDF `info` of `derive`.

## 3. Established solutions

| Source | What it gives |
|---|---|
| NIST SP 800-57 Part 1 Rev. 5, section 5.2 | a key is used for one purpose |
| NIST SP 800-108r1, section 4 (Label, Context) | derived keys are separated by a fixed-input label that encodes the purpose |
| RFC 5869 sections 3.1 and 3.2 | a salt of its own per application; `info` binds derived key material to its use |
| RFC 3629 section 3 | octets `F8`..`FF` never appear in UTF-8: the basis of the purpose-source tag |
| In repo: `keyprovider.py` (`decoy-engine/keyprovider/v1`), `determinism/_positional_prf.py` (`decoy-engine/positional-prf/v1`), `declared_casting/_quarantine_local.py` | a key derived with `hkdf_sha256` under a salt of its own and an `info` label; this row adds a fourth |
| In repo: `tokenize` subkey (`_strategies/_tokenize.py:120`) | a strategy subkey used as the key of its own `DeriveContext` |
| In repo: `faker_key_bytes` tags `FF 01`, `FF 02` | tagged domains outside UTF-8; the purpose-source tag is a third |

Not taken: the purpose as a new field of the `derive` frame. The kernels canonicalise values themselves and take a namespace string, so that shape needs a kernel signature change at every site and a companion release.

## 4. Where the work sits

### 4.1 Where a route hands a strategy its key

| Route | Site | Selects on |
|---|---|---|
| full frame, sequential | `execution/_when_gate.py:473` `run_with_when_gate` | the column seed |
| nested leaf | `execution/_strategies/nested/_handler.py:149` | the leaf seed |
| orphan and parent mint | `execution/_strategies/_orphan.py:173` | the parent node's seed |
| composite node | `execution/_pandas_adapter.py:401` | `<composite>` |
| composite FK group node | `execution/_pandas_adapter.py` `_resolve_fk_node` | `<group>` (the parent's strategy root is used for a minted parent; the node itself derives nothing) |
| sequential native calls | `execution/_sequential_native.py` (5 builders), `execution/sequential/_computed_faker.py:81` | read the handler's context, already scoped |
| chunked native step | `execution/native/_operator_step.py:136` `run_kernel_step` (the masked step at `:396` calls it and does not scope again) | the params type |
| chunked hand-off | `execution/native/_chunked_entry.py:205`, `execution/_chunked_oracle.py:273` | resolve the mask root once and pass it on unscoped; the step and the per-chunk adapter scope it |
| chunked pool pre-build | `execution/_chunked.py:479-531`, `execution/native/_chunk_masking.py:452` `state_key_box`, `execution/native/_chunked_pools.py:67` | `faker` |
| out of core | `execution/out_of_core/_mask.py:74` `mask_column`: the one dispatcher, also for the FK relation (`_relation.py:156`) and the remap mint (`remap/_mint.py:78`); groups b and c run inside it | the column seed |
| out-of-core hand-off and pool | `execution/out_of_core/_preflight.py:72` (unscoped, as chunked), `execution/out_of_core/_faker_pool.py:151` | `faker` |
| physical shadow | `execution/physical/_shadow_operators.py:379/397` call the chunked native step, which scopes; the pool build at `_shadow_batch_runner.py:318` | `faker` for the pool |
| unmask | `unmask.py:452` | `fpe` |
| support probe | `support/_probe.py:73/91` and its pool part | `hash`, `fpe`, `faker` |
| protocol reference | `execution/native/protocol/providers_mask.py`, `execution/native/_draw_site_providers.py:118` | take a key argument: their callers pass the strategy root |

A bytes route scopes exactly once, in the one function named for it above. Route parity is red for a site scoped twice or not at all.

### 4.2 Fixed sources that become purpose sources

`transforms/code_set.py:539`, `generation/pool/_builder.py:125`, `generation/pool/_modes/_one_to_one.py`, and their copies in `execution/native/protocol/providers_mask.py`.

### 4.3 Where a namespace is written or resolved

| Path | Compile check | Resolved into |
|---|---|---|
| column `namespace` | `relationships/_namespace.py:290` | `ColumnSeed.namespace` |
| `namespaces` block key, relationship binding | `relationships/_namespace.py:229-233`, `:249` | `ColumnSeed.namespace` (`plan/_seed_envelope.py:305`, `:348`) |
| nested child, nested rule | `plan/checks/_nested_rules.py:60-98` | the leaf seed (`nested/_handler.py:294`) |

Every route runs a column from its seed, so the run check of rule 4 sits in the dispatcher and covers all five.

### 4.4 Reused

`determinism.hkdf_sha256`, `determinism.derive`, `OpaqueBox`, `StrategyContext`, `gated_context` (the copy pattern), `column_is_keyed`, `refuse_namespace_placeholder` and `_check_namespace_name`, the `DRAW_SITES` catalogue and its goldens, the tag census, `contracts.stability.DERIVATION_LABELS`.

### 4.5 Sentries that bound the design

- Tag census (`tests/sentry/release/test_tag_census.py`): every `"<name>/vN"` literal is classified. The salt and the labels are text literals and are registered in `DERIVATION_LABELS` and contract 3.3.
- Secret-material census (`tests/sentry/secret_material_census.json`): every function that names key bytes has a row and a verdict. The new functions are written in the `wiped` form.
- `DRAW_SITES` (`execution/native/_draw_sites_*.py`): each mask site states `seed_derivation`; the text moves with its strategy.
- Route parity (`tests/parity`, `tests/native`, `tests/acceptance/*/test_routes.py`): every slice keeps all routes equal.
- Load-time known answers of the companion feed the kernel a literal key and do not move.

## 5. Design

### 5.1 `determinism/_purpose.py` (new)

`STRATEGY_ROOT_SALT = b"decoy-engine/strategy-root/v1"`, `MIN_ROOT_BYTES = 32`, `ROOT_STRATEGIES`, `STRATEGY_NAMES` (every handler name, `<composite>`, `<group>`), `strategy_label(name)` (`mask-strategy/<name>/v1`; the two node names drop their brackets), `strategy_root(mask_root, name)`, `PURPOSE_LEAD = b"\xff\x10"`, `purpose_source(label)`. The docstring states the rules and cites section 3. `determinism` imports nothing above itself, so the name set is a literal that a sentry holds equal to the handler registry.

### 5.2 The choke point: `execution/keys/_strategy.py` (new)

- `strategy_key(mask_root, strategy, *, keyed, namespace)` returns the key a strategy runs under: it refuses an engine namespace (rule 4), applies rule 2, and returns the mask root for a name in `ROOT_STRATEGIES` and the strategy root otherwise. Routes that pass key bytes call it.
- `strategy_context(ctx, seed, *, strategy=None)` returns a copy of the context whose `mask_key` is `strategy_key(ctx.mask_root, ...)` for the seed's strategy (or the node name given: `<composite>`, `<group>`), with `keyed` and `namespace` read from the seed. `mask_root` is unchanged on the copy and the sinks stay shared. Routes that carry a context call it.
- `seed_is_keyed(seed)` is `column_is_keyed` over a compiled column, its `vault` flag included.

Each site of 4.1 calls one of the two at the point where it selects the strategy. A handler, a transform and a kernel wrapper keep reading `mask_key`. `StrategyContext` gains the keyword-only field `mask_root` (defaults to `mask_key`).

### 5.3 The order of the change

Slice 0 lands the choke point at every site with `ROOT_STRATEGIES` holding every strategy name, so no byte changes and route parity proves the plumbing. Each later slice removes a group of strategies from the set and rewrites that group's pinned values. The final value is `{"hash"}`, pinned by a sentry. The set only shrinks: the slice 0 set is a literal, and a name added after slice 0 enters `STRATEGY_NAMES` only. Rule 2 and the missing-root error hold from slice 0 for every name but `hash`, whatever the set holds, so the hand-built contexts of section 9 are fixed once, in slice 0. Slices 1 to 3 ship in one release; no release is cut between them.

### 5.4 Reason codes

| Code | Stage | Position |
|---|---|---|
| `plan.namespace_reserved` (new) | compile | the path of 4.3: table, column, and rule index or block key |
| `runtime.namespace_reserved` (new) | run, at the dispatcher | table and column |

`plan.namespace_reserved` is raised in the form `plan/checks` uses (`_located`). `plan.computed_draw_namespace_reserved` is a released code and keeps its name; it now answers for the marker on every path of 4.3.

### 5.5 Public names

New: `determinism.STRATEGY_ROOT_SALT`, `MIN_ROOT_BYTES`, `ROOT_STRATEGIES`, `STRATEGY_NAMES`, `PURPOSE_LEAD`, `purpose_source`, `strategy_label`, `strategy_root`; `StrategyContext.mask_root`; `config.engine_namespace`; the two reason codes. Removed: the label `decoy-engine/formula-root/v1`. Contract 3.3 gains `decoy-engine/strategy-root/v1`, `mask-strategy/<name>/v1`, `code_set/keyed-access/v1`, `faker/pool-build/v1`, `faker/one-to-one-order/v1`. Contract 3.1 keeps `ff1-key/v1` and the vault tags unchanged.

### 5.6 The support probe

`support/_probe.py` moves with the strategies: its FF1 part derives the key from the `fpe` root of `PROBE_KEY` (slice 1) and its pool part builds under the `faker` root (slice 3). `PROBE_GOLDEN[7]` gets a new value in each of the two slices. The rule above the table is reworded: "One row per seed protocol. Changed only in a PR that bumps the protocol, repins Faker or changes the derivation of a strategy the probe runs, and that PR's changelog fragment names the change."

### 5.7 Unmask of a column masked by an earlier build

Rule for users, in `docs/strategies.md` (fpe, unmask) and the release note: an `fpe` column is reversed by the build that masked it. `unmask` reads the config, the masked tables and, for vault columns, the vault; none of them records the build that masked an `fpe` column, and FF1 has no integrity check, so `unmask` of a column masked by an earlier build returns a wrong value with status `reversed_unverified` and no code. No input that `unmask` reads today carries a mark it could refuse on, so this row adds no coded refusal; the status and the rule are the contract. A mark in the run manifest that `unmask` would read is a new input of `unmask` and is left to its own row.

### 5.8 Companion, CLI, platform, later rows

- Companion: unchanged. The engine passes a strategy root in the `mask_key` argument. No label is shared by the two packages beyond `ff1-key/v1`, which keeps its bytes, so any companion that passes the load-time gate gives the bytes of the Python reference. A later row that moves a label into the kernel bumps the ABI string so the loader falls back to the reference.
- CLI pins: `tests/demo_pin.py` `DEMO_MASKED_SHA256` (keyed faker columns; moves with slice 3) and any test that reads the probe digest. Rewritten in a CLI change against the released engine.
- Platform pins: `tests/test_obs1_job_narrative.py:641-644` (`ORACLE_STREAMING`, `ORACLE_FULL_FRAME`); `EXPECTED_SEED_PROTOCOL_VERSION = 7` stays true. Re-pinned in a platform change.
- Engine examples: `examples/out/*.csv` (eight `fpe` columns in `examples/complex_healthcare_claims.yaml`) are regenerated once, in slice 3.
- The 0.1.1 rows `email_mask` and `ip_prefix` are new keyed strategies. Each adds its name to `STRATEGY_NAMES` and gets its own root from the dispatcher. After this row each derives its subkey under its own root; a label is plain ASCII or uses `purpose_source` (the two-byte tag), never a bare `FF`. Their `len(ctx.mask_key) < MIN_SECRET_BYTES` guard is dead code after this row (rule 2 refuses at the dispatcher) and is removed; their tests of it move to the dispatcher case of test 14. `email_mask` joins at slice 0 and moves to its own root in slice 1, where its length guard goes; `ip_prefix` joins after slice 3. The option-rule rows and the date-format row are independent of this one: whichever lands second reruns section 9.

### 5.9 Draw-site notes

Each moved site in `_draw_sites_*.py` carries the note form of `_draw_sites_mask.py:392`: what the key was, what it is, "output changed once pre-GA with SEED_PROTOCOL_VERSION unchanged (see the compatibility contract)", and `provider_version` gains the dated clause.

## 6. Placement

| Thing | Home | Why there |
|---|---|---|
| salt, labels, `strategy_root`, purpose sources | `determinism/_purpose.py` | derivation rules live in `determinism`; beside `_positional_prf.py` |
| `strategy_context`, `strategy_key` | `execution/keys/_strategy.py` | route code, in a new sub-package with its own `CODEMAP.md` row (the module count of `execution` is frozen); keeps `_adapter.py` (588 lines) under the module cap |
| `engine_namespace` | `config/_namespaces.py` | beside `refuse_namespace_placeholder` |
| compile checks | `relationships/_namespace.py::_check_namespace_name`, `plan/checks/_nested_rules.py` | where a blank namespace is refused on the same paths |
| acceptance tests | `tests/acceptance/key_purposes/` | one folder per promise group, as `tests/acceptance/key_one` |
| sentries | `tests/sentry/keys/` | walk the registry and the source tree |
| label registry | `contracts/stability.py::DERIVATION_LABELS`, contract 3.3 | existing owner of derivation labels |

## 7. Acceptance tests

Each lands red (strict expected-failure) in slice 0 unless marked, and is turned green by the slice named.

| # | Test | Promise | Mutation that turns it red | Green in |
|---|---|---|---|---|
| 1 | `test_a_hash_token_is_derived_from_the_mask_root` | 1 | `hash` removed from `ROOT_STRATEGIES` | 0 |
| 2 | `test_the_fpe_key_is_derived_from_the_fpe_root` | 2 | `fpe` added to `ROOT_STRATEGIES` | 1 |
| 3 | `test_a_date_shift_offset_is_derived_from_the_date_shift_root[group_by, own]` | 2 | `date_shift` added to `ROOT_STRATEGIES` | 2 |
| 4 | `test_the_mask_root_keys_only_tokens_and_strategy_roots[route x case]`: records every HKDF and HMAC keyed by the mask root. The `derive` frames are the hash tokens of the job; the HKDF calls under the strategy-root salt are the labels of the job's strategies; no direct HMAC; the positional PRF is never keyed by the mask root or by a strategy root (a positional case asserts its key is the job seed). One case per name in `STRATEGY_NAMES` that draws, per route. | 2, 3 | the scoping line removed from `_when_gate.py`, or from any site of 4.1 for that route | per group, 1 to 3 |
| 5 | `test_every_registered_strategy_has_a_root_name` (`STRATEGY_NAMES` equals the handler registry plus `<composite>` and `<group>`) and `test_every_drawing_strategy_has_a_case` (the case table of test 4 equals `STRATEGY_NAMES` minus the no-draw strategies of `_determinism_protocol.py`); `DERIVATION_LABELS` holds each `strategy_label(name)`, and `_STRATEGY_OF` of the chunked native step equals the `OperatorParams` union | 7 | a handler registered with no name; a name with no case | 0 |
| 6 | `test_a_strategy_root_is_hkdf_of_the_mask_root_under_its_own_salt`; `test_a_name_that_is_not_a_strategy_has_no_root` | rule 1, 2 | the salt changed; the name check removed | 0 |
| 7 | `test_no_key_bytes_start_with_the_purpose_lead` (property, with examples built from the lead) | rule 3 | `PURPOSE_LEAD = b"p:"` or `b"\xff\x01"` | 0 |
| 8 | `test_the_0xff_domains_are_pairwise_distinct_and_the_only_ones` (walks every bytes literal under `src`) | rule 3, 7 | a new two-byte `FF xx` literal | 0 |
| 9 | `test_a_fixed_source_is_a_purpose_source_or_a_frozen_tag`: runs every drawing case of test 4 with `derive` recorded and classifies each built source by the bytes it has at the call: a canonical value of the job, a purpose source, or a listed frozen tag with its rule 3 reason. A source built from parts (a label plus a frame) is judged as built. | rule 3, 7 | a new `derive(key, ns, b"x/v1" + frame)` in a transform | 0 (the list shrinks in 1 and 3) |
| 10 | `test_root_strategies_is_hash_only` | 1 | any name added | 3 |
| 11 | `test_an_engine_namespace_is_refused[path x route x checks]`: paths column, nested child, nested rule on a column with its own namespace, `namespaces` block key, relationship binding; names `vault` and `x/computed:uuid`; routes full frame, sequential, chunked, out of core; checks on (compile code and position) and off (run code); no value in the message; no output written | 8 | the dispatcher check removed (checks-off cases); a path dropped from the compile check (checks-on cases) | 1 |
| 12 | `test_fpe_round_trips_through_unmask` (existing unmask suite, kept) | 5 | `unmask.py` left on the mask root | 1 |
| 13 | `test_a_vault_of_an_earlier_build_is_read` (existing compat corpus, kept green) | 6 | `SEED_PROTOCOL_VERSION = 8` | 0 |
| 14 | `test_a_short_key_makes_no_root[dispatcher site]`: through `run_with_when_gate`, the nested leaf, `mask_column` and `run_kernel_step`: an 8-byte key with a keyed column is refused with `KeyedStrategyRequiresSecret` and no handler runs; with an unkeyed column the handler receives the same bytes; a 64-byte root gives a 32-byte key. `test_a_context_without_a_mask_root_is_an_error`. | rule 2 | the length check removed; the dispatcher returning the context it was given | 0 |
| 15 | companion gate: the kernel receives the strategy root (argument spy at `_fpe_ext`, `_index_ext`, `_crypto_ext`, `_group_key_ext`; runs where the companion is installed) | 2 | `_operator_step.py` passing the unscoped key | per group |
| 16 | `test_a_pool_built_ahead_is_the_pool_the_draw_uses[chunked, chunked native, out of core]`: the pre-built pool's cache identity is hit by the draw (no second build) | 2 | a pre-build site left on the mask root | 3 |

## 8. Valid documented configs

No config that is valid at the base becomes invalid, except one that binds a column to an engine namespace on a path of 4.3. Every recipe in `docs/recipes.md` and `docs/strategies.md` runs unchanged; only the masked values of keyed strategies other than `hash` differ.

## 9. Existing tests rewritten

Measured on a build with every route of 4.1 scoped and `ROOT_STRATEGIES = {"hash"}`, so the list is the union of all slices. About 220 ids.

Known-answer vectors that feed a transform or a kernel a literal key keep their bytes: the fpe strategy vectors, the determinism goldens and protocol tests, the draw-site provider goldens (except a provider whose fixed source rule 3 changes), the date_shift known answers, the vault and compat-corpus suites, the integration tree and the property tree are green unedited. Route-parity tests carry no pinned value and are green. The bucket and categorical baselines of `tests/parity` pin pipeline outputs under a test mask key, so their pins move in slice 2: all of them passed on the slice with `bucket_perturb` and `categorical` kept on the mask root, the new values come from the Python route, and the native and out-of-core routes are compared with them. A value a test computes by handing a kernel a literal key, and every `hash` and unkeyed row, keeps its bytes.

| File | Ids | Slice | Rewrite |
|---|---|---|---|
| `tests/acceptance/geo_keep/test_draw.py` | 2 | 3 | searched fixture: the pinned source tuple is found again by the search the file documents |
| `tests/acceptance/key_one/test_position_digests.py` | 5 | 3 | pinned digests regenerated |
| `tests/acceptance/key_one/test_unaffected_configs.py` | 1 | 1 to 3 | pinned outputs of the strategies leaving the set regenerated in their slice; `hash` rows untouched |
| `tests/acceptance/mask_value_keyed/test_routes.py` | 1 | 3 | searched fixture: two keys on one home slot are searched again under the faker root |
| `tests/acceptance/mask_value_keyed/test_same_value.py` | 1 | 3 | pinned value regenerated |
| `tests/acceptance/no_own_value/test_composite.py` | 7 | 3 | searched fixtures: pinned tuples are searched again (the file's own oracle, keyed by the composite root) |
| `tests/acceptance/no_own_value/test_leak_guard.py` | 2 | 3 | searched fixture: pinned keys of `_cases.py` searched again |
| `tests/acceptance/no_own_value/test_refusals.py` | 3 | 3 | searched fixture: pinned keys of `_cases.py` searched again |
| `tests/parity/test_phase_d_d2c_fpe_seq.py` | 1 | 1 | the expected kernel key is the fpe root |
| `tests/parity/test_phase_d_faker_seq.py` | 2 | 3 | the expected kernel key is the faker root; the first test is renamed `..._keyed_on_the_faker_root` |
| `tests/unit/execution/test_bucket_perturb_format_guard.py` | 13 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_bucket_perturb_format_guard.py` | 1 | 1 to 3 | `TestOracle`: pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_c5c_a_unchanged_jobs.py` | 4 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_c8_iii_c_boundaries.py` | 1 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_categorical_one_pick.py` | 2 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_categorical_seeded_nondet.py` | 7 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_categorical_seeded_nondet.py` (categorical always keyed) | 5 | 3 | the four `when` gate cases and the orphan remap, `TestHandlerFrameOrdinal`: the context carries a 32-byte root and the pinned positions are those of its `categorical` root |
| `tests/secret_providers/test_keyed_columns.py` | 2 | 3 | `categorical` moves from the unkeyed list to the always keyed list; the oracle follows the classification |
| `tests/native/test_chunked_bucket_perturb_parity.py` (post count) | 1 | 2 | reference side: the draw takes the `bucket_perturb` root; searched fixture: months found again so that two rows are written as their own source and two as each other's |
| `tests/parity/test_phase_d_audit_no_legacy.py` | 1 | 3 | reference side: the expected cell is drawn under the root of its strategy |
| `testflight/golden_fingerprints.json` | 6 jobs | 2 and 3 | pipeline pin: recorded once on the finished row; only the columns of moved strategies and their `from_parent` children differ |
| `tests/unit/execution/test_dgrn_windowed_date.py` | 1 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_expression_log_redaction.py` | 1 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_faker_positional_nondet.py` | 3 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_gated_categorical_source_type.py` | 26 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_group_key_chunked.py` | 2 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_handler_row_count.py` | 3 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_nested_rules.py` | 15 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_nested_strategy.py` | 21 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_nested_strategy_strict_json.py` | 22 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_orphan_fk.py` | 1 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_r3_route_executors.py` | 1 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_r3_within_route_baseline.py` | 1 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_shuffle_categorical.py` | 1 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/test_top_code.py` | 2 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_when_gate_mutation_kills.py` | 14 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/test_when_gate_mutation_kills.py` | 3 | 0 | the handler receives a copy with the same sinks, not the context object itself |
| `tests/security/test_when_eval_scope.py` | 1 | 0 | the hand-built context gains `mask_root` |
| `tests/perf/test_throughput_budgets.py` | 1 | 0 | the hand-built context gains `mask_root` |
| `tests/native/test_draw_site_providers_golden.py` | 1 | 1 | the `mask.code_set` digest of `test_provider_output_matches_golden`: its per-column key comes from the purpose source of rule 3 |
| `tests/parity/test_ooc_fpe_native_real.py` | 33 | 1 | the reference side of the file is given the `fpe` root instead of the mask root; no assertion or pinned output changes |
| `tests/unit/execution/strategies/test_shuffle_exact_output.py`, `test_shuffle_exact_readers.py` | 94 | 1 | the reference key of `_shuffle_exact_support.py` is the `shuffle` root |
| `tests/unit/execution/strategies/test_shuffle_exact_output.py`, `test_shuffle_exact_readers.py` | 6 | 1 | pinned orders of `test_at14_a_gated_shuffle_keeps_the_integer_type` and `test_at8_remap_through_a_shuffled_parent_is_unchanged` regenerated; each equals the order the Python reference gives (`shuffle` has no compiled kernel) |
| `tests/unit/execution/strategies/test_value_keyed_typed_source.py` | 1 | 1 | searched fixture: `test_code_set_mask_neighbor_null` takes the integer 9, where `7` and `7.0` now draw one code; guard and assertions unchanged |
| `tests/unit/execution/test_nested_rules.py` | 5 | 1 | the direct shuffle the tests compare with is given the `shuffle` root |
| `tests/parity/test_phase_d_d1b1_bucket_baseline.py` | 26 | 2 | pipeline pins of `_d1b1_bucket_expected.py` regenerated from the Python route |
| `tests/fileaccess/route_corpus_golden.json` | 1 | 2 | the output digest of `holdback_spill`, a `bucket_perturb` job, in both sections |
| `scripts/faker-determinism/output_lock.json` | 78 | 3 | only the `mask_pool` cells move: a masking pool is built and drawn under the `faker` root |
| `tests/fixtures/scanml_m4/regex_only_reports.json` | 1 | 3 | `output_distinct` of the `faker` name column: two of the 40 sources draw one name from the pool |
| `tests/parity/test_phase_d_d1b1_bucket_native.py` | 20 | 2 | the same pins; the pipeline reference is given the `bucket_perturb` root; one locked native selection re-locked |
| `tests/parity/test_phase_d_d1b1_bucket_pinning.py` | 23 | 2 | the same pins |
| `tests/parity/test_phase_d_d1b2_categorical_baseline.py` | 10 | 2 | pipeline pins of `_d1b2_categorical_data.py` regenerated from the Python route |
| `tests/parity/test_phase_d_d1b2_categorical_disposition.py` | 3 | 2 | the same pins |
| `tests/parity/test_phase_d_d1b2_categorical_native.py` | 13 | 2 | the same pins; the reference is given the `categorical` root; the divergence namespace is `n5`, where the two canonical forms still select differently |
| `tests/parity/test_phase_d_d1b2_categorical_pinning.py` | 14 | 2 | the same pins |
| `tests/parity/test_phase_d_d2c_ii_cat_seq.py` | 1 | 2 | the expected kernel key is the `categorical` root |
| `tests/native/test_chunked_date_shift_admission.py` | 2 | 2 | the expected kernel key is the `date_shift` root |
| `tests/native/test_chunked_date_shift_parity.py` | 4 | 2 | the formula reference is given the `date_shift` root; the frozen vectors, which are pipeline outputs, are regenerated from it |
| `tests/native/test_r1b_cross_route_kwargs.py` | 9 | 2 | the expected kernel key of each case is the root of its strategy |
| `tests/native/test_draw_sites_catalogue_pinned.py` | 2 | 2 | six entry digests and the catalogue digest: the entries name their strategy root |
| `tests/unit/execution/test_bucket_perturb_format_guard.py` | 1 | 2 | the pinned offset of `TestNestedChildAtRunTime::test_a_valid_child_still_masks` |
| `tests/unit/execution/test_categorical_one_pick.py` | 2 | 2 | searched fixture: `_NESTED_ROOT` searched again; the fixture test takes the `categorical` root, guard and labels unchanged |
| `tests/unit/execution/test_dgrn_windowed_date.py` | 1 | 2 | the oracle is given the `windowed_date` root |
| `tests/unit/execution/r3_within_route_baseline.json` | 2 | 2 | the 13 `date_shift` cells of `ff_quarantine_format_error`, regenerated by the file's writer on the Python route |
| `tests/unit/execution/test_when_predicate.py` | 10 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/when/test_gated_write_back.py` | 10 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/when/test_gated_write_back.py` | 2 | 1 to 3 | the absent group key cases: pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/when/test_main_order.py` | 2 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/execution/when/test_main_order.py` | 2 | 1 to 3 | pinned value or expected key regenerated in the slice of its strategy |
| `tests/unit/execution/when/test_reads_source.py` | 16 | 0 | the hand-built context gains `mask_root`; a keyed case is given a 32-byte root |
| `tests/unit/transforms/test_formula_keyed_seed.py` | 5 | 2 | expected seeds computed from the formula root; the 64-byte case asserts a 32-byte formula root and no reduction |
| `tests/unit/transforms/test_formula_namespace_binding.py` | 3 | 2 | expected draws computed from the formula root |
| `tests/native/test_column_access_surfaces.py` | 1 | 0 | a pinned call inventory that names the new call |
| `tests/sentry/defects/test_resolved_operation_writes.py` | 2 | 0 | `test_gated_stitch_and_exact_selection_cover_the_secondary_output`, `test_the_compiled_record_carries_the_secondary_output`: a test-only strategy declares its root name in the test |
| `tests/parity/test_phase_d_d1b1_bucket_native.py` | 2 | 0, 2 | input key changed; labels recorded on the base with the new key: `test_native_selection_for_a_post_python_version_suffix_is_locked`, `test_post_python_version_suffix_selects_the_same_on_both_paths` |
| `tests/acceptance/no_own_value/test_composite.py` | 4 | 3 | `test_at_c2_name_email_pipeline_delivers_no_own_row` (2), `test_at_c2_provider_practice_address_pipeline_delivers_no_own_row` and `test_at_c9_the_sequential_route_delivers_the_whole_frame_bytes`: green before, and their searched pins and pool sources follow the composite root so the guard stays live |
| `tests/acceptance/no_own_value/test_leak_guard.py`, `test_refusals.py` | 6 | 3 | the pipeline pins of `test_at_n15*`, `test_at_n18*` and `test_at_n17*` are searched under the faker root; `ZIP_NAMESPACE` is searched again |
| `tests/acceptance/key_one/_digests.py` | 3 | 3 | one first name of `PEOPLE` changes: under the faker root two of the four names share a home slot, which `scale` refuses |
| `tests/unit/generation/pool/_modes/test_one_to_one.py` | 6 | 3 | the order oracle `tag()` builds the purpose source from literal bytes: `test_duplicate_pool_values_are_never_shared_and_free_homes_match_reuse`, `test_forbidden_values_are_never_given_and_the_map_is_one_to_one_and_order_free` (3), `test_pool_with_two_spellings_swaps_the_earlier_key_to_a_free_alias`, `test_last_key_with_only_its_own_value_left_swaps_with_the_key_before_it` |
| `tests/unit/generation/pool/test_identity.py`, `tests/native/test_determinism_protocol.py` | 2 | 3 | `test_a_value_keyed_rule_builds_from_the_mask_key_not_the_job_seed` and `TestKeyedPoolBuildEmulation::test_build_seed_is_the_mask_key_derivation`: the source of rule 3 |
| `tests/native/test_draw_site_providers_golden.py` | 1 | 3 | the `gen.pool_build_faker_keyed` digest: the source of rule 3 |
| `tests/native/test_draw_sites_catalogue_pinned.py` | 2 | 3 | five entry digests and the catalogue digest: the entries name their strategy root |
| `tests/parity/test_group_key_null_vector.py`, `support/rule_vectors.py` | 10 | 3 | the pinned keys are recorded again from the full-frame route; the formula is given the `group_key` root |
| `tests/native/test_chunked_group_key_parity.py`, `_chunked_group_key_support.py` | 137 | 3 | `expected_key` defaults to the `group_key` root; the frozen answers are recorded again |
| `tests/native/test_chunked_nondet_faker_step.py` | 1 | 3 | `test_the_deterministic_step_path_is_unchanged`: the direct draw is given the faker root |
| `tests/unit/execution/test_nested_rules.py` | 2 | 3 | `test_the_child_scope_and_output_equal_the_scalar_rules`: the direct scalar rule is given the faker root |
| `tests/unit/execution/test_group_key_chunked.py`, `test_c5c_a_unchanged_jobs.py`, `when/test_gated_write_back.py`, `when/test_main_order.py` | 2, 4, 4, 4 | 3 | pinned values recorded again (ids counted per parameter) |

Six kinds of rewrite:

- Slice 0, hand-built contexts (files of `tests/unit/execution`): a test double that stands in for `StrategyContext` gains `mask_root`, and a test that runs a keyed strategy off an 8-byte seed is given a 32-byte root. The edit is one line per double or context factory (about 25 lines), with the key taken from `tests/_keyed_secret.py`. These follow from rule 2 and change no pinned value. Slice 0 edits these and the ids of the other slice 0 kinds below.
- Slices 1 to 3, pinned values and expected keys: regenerated from the Python reference of the slice.
- Slice 3, searched fixtures (15 ids in `tests/acceptance/no_own_value`, `geo_keep`, `mask_value_keyed/test_routes.py`): a fixture found by a search under the old key does not hold under the new one; the search each file documents is run again and the new pin recorded. Where a search finds no fixture in its candidate set, the candidate set grows; the test's claim does not change.
- Slice 0, one id: a pinned call inventory that names the new call (`strategy_context` takes the context and the node's plan slice, never a frame, so it reads no column values). This kind covers that id only.
- Slice 0: a test-only strategy declares its root name in the test. This covers a test that already puts its own strategy into `SCALAR_HANDLERS` or an adapter's `_handlers` by monkeypatch: only the declaration line is added, no assertion changes, and every such id is listed in the table. Production code has no fallback for an unknown name.
- Slice 0, one file: input key changed; labels recorded on the base with the new key. The two tests call `mask_batch` with a keyed column; rule 2 requires a key of 32 bytes or more. They pass one fixed 32-byte key, and the three locked labels are those the base gives for that key on the native and the Python path. These are the only pinned values slice 0 edits. They change once more in slice 2, which moves `bucket_perturb` to its own root.

In slices 1 to 3 a searched fixture whose guard fails only because two inputs now draw one value under the new root may take another input value, with the guard and the assertions unchanged. The second kind also covers a parity or companion test that meets all four: it is red only because its reference side is given the raw mask root for a strategy that has moved; it is green with the reference key set to that strategy's root and nothing else changed; no assertion and no pinned output is edited; and the test itself checks that route equals route. Each file is in the table with its id count. `tests/sentry/keys/test_strategy_root_vectors.py` checks every strategy root against RFC 5869 computed with `hmac` and `hashlib` alone.

The builder runs every tree of section 12 on slice 0 and on each later slice before editing a test, adds each further id to this table in the PR, and edits no test outside it without saying so. STOP before editing if a further id is not one of the six kinds, if any `hash` value, vault, compat-corpus, determinism golden, draw-site provider golden or route-parity test is red (goldens and vectors keep their bytes, except a provider whose fixed source rule 3 changes), or if a slice 0 id needs a pinned value beyond the one file of the sixth kind.

## 10. What moves

| File | Slice | Change | Lines |
|---|---|---|---|
| `determinism/_purpose.py` (new), `determinism/__init__.py` | 0 | rules, exports | 90 |
| `execution/keys/_strategy.py` (new sub-package), `execution/_adapter.py` (`mask_root`) | 0 | choke point | 75 |
| `_when_gate.py`, `nested/_handler.py`, `_orphan.py`, `_pandas_adapter.py` | 0 | one call each | 25 |
| `native/_operator_step.py`, `native/_chunk_masking.py`, `_chunked.py`, `out_of_core/_mask.py`, `out_of_core/_faker_pool.py`, `physical/_shadow_batch_runner.py` | 0 | one call per site; `_chunked.py` stays at 600 lines or fewer | 70 |
| `unmask.py`, `support/_probe.py` | 0 | same choice | 20 |
| `contracts/stability.py` (`DERIVATION_LABELS`), `docs/compatibility-contract.md` 3.3 | 0 | salt and labels | 15 |
| `tests/sentry/secret_material_census.json`, `tests/sentry/baselines/secret-material-census.json`, `scripts/dev/sentry_registry.toml` | 0 | rows for `strategy_root`, `strategy_key`, `StrategyContext mask_root (field)` and each site that names key bytes anew, each with a dated `approved_growth` row | 40 |
| `tests/sentry/baselines/module-size.json`, `import-layers.json` | 0 | only if the new modules or the import of `secret_providers` from `execution` show as growth; then with an `approved_growth` row | 6 |
| `docs/methodology-registry.yaml`, `CODEMAP.md` | 0 | the HKDF strategy-root entry; the new modules | 12 |
| `determinism/_purpose.py` (`ROOT_STRATEGIES`) | 1, 2, 3 | the set shrinks | 3 each |
| `config/_namespaces.py`, `relationships/_namespace.py`, `plan/checks/_nested_rules.py`, `plan/checks/_computed_draw.py`, `execution/keys/_strategy.py` | 1 | `engine_namespace`, compile and run refusals | 70 |
| `reasons/plan`, `reasons/runtime` (the runtime parts are nearly full: the part with room is named, `since=UNRELEASED`, owner `ExecutionError`), `docs/reasons.md`, and the config-refusal-text, config-rejection-codes, reason-summary-literals and f29-reason-baseline registries the sentries hold equal to them | 1 | two codes in | 40 |
| `transforms/code_set.py`, protocol copy | 1 | purpose source | 10 |
| `support/_probe.py` (`PROBE_GOLDEN[7]`, the rule text) | 1, 3 | new digest | 6 |
| `transforms/formula.py`, `contracts/stability.py`, contract 3.3 | 2 | `formula-root/v1` deleted | 15 |
| `generation/pool/_builder.py`, `_modes/_one_to_one.py` | 3 | purpose sources | 15 |
| `_draw_sites_mask.py`, `_draw_sites_provider_backed.py`, `_draw_sites_tokenize.py`, `tests/native/test_draw_sites_catalogue_pinned.py` | 1, 2, 3 | `seed_derivation`, notes of 5.9 | 60 |
| `docs/compatibility-contract.md` (a dated "Changed" paragraph per slice with its fixed vector), `docs/frozen-surfaces.md` (row `ff1-key/v1`: the key input is the fpe root), `docs/determinism.md` (lines 15-18, below), `docs/security/key-derivation.md` (a "Strategy roots" section with the formula of 5.1), `docs/strategies.md:865` and the fpe and unmask sections (5.7), changelog fragments, `docs/determinism.md` lines 144-145 and 237, `docs/strategies.md` lines 442, 475, 858, 1050 and 1123, contract 3.3 line 846, the docstring at `generation/pool/_identity.py:74` | 1, 2, 3 | rules as they stand | 140 |
| `examples/out/*.csv` | 1, 3 | regenerated | data |

`docs/determinism.md` lines 15-18 become: "The same `(seed, namespace, source)` produces byte-identical output across processes and across days. A masked value also depends on the key its strategy derives from (`docs/security/key-derivation.md`, Strategy roots). Across engine versions a masked value is stable while the seed-protocol version is unchanged and the compatibility contract lists no change for its strategy. The current `SEED_PROTOCOL_VERSION` is exposed as `decoy_engine.SEED_PROTOCOL_VERSION`; a bump re-keys every keyed value and is release-noted."

Size: about 34 source and registry files and 520 lines; 3 new public functions, 5 constants, 1 field, 2 reason codes, 1 label out. Tests: about 900 new lines, and the rewrites of section 9 (217 ids measured).

## 11. Slices

| Slice | Content | Risk | Size | Stop |
|---|---|---|---|---|
| 0 | purpose module, choke point at every site of 4.1, `ROOT_STRATEGIES` = every name, registries of section 10, tests 1, 5, 6, 7, 8, 9, 13, 14 green and 2, 3, 4, 10, 11, 16 expected-red. No masked byte changes. | R1 | L (20 files, 350 lines + 700 new test lines; 169 ids in 14 unit test files given a root) | STOP before merge: the `approved_growth` rows carry a dated decision |
| 1 | `fpe`, `text_mask`, `tokenize`, `code_set`, `joint_mask`, `shuffle` leave the set; code_set purpose source; engine namespaces; `unmask`; probe FF1 part; pinned values; contract paragraph | R2 | M (14 files, 170 lines + rewrites) | STOP before merge: class C approval (contract 4.7) with its fixed vector |
| 2 | `date_shift`, `bucket_perturb`, `formula`, `grouped_series`, `windowed_date`, `categorical` leave the set; `formula-root/v1` deleted; pinned values; contract paragraph | R2 | S (6 files, 50 lines + rewrites) | STOP as slice 1 |
| 3 | `faker`, `<composite>`, `<group>`, `group_key` and every remaining name leave the set; faker purpose sources; probe pool part; `ROOT_STRATEGIES == {"hash"}` pinned; the frozen-tag list of test 9 at its floor; docs complete | R2 | L (9 files, 80 lines; 5 searched-fixture files and 15 ids searched again; pinned values of about 20 further ids) | STOP as slice 1; then the release, then the CLI and platform pin changes |

Slices 1 to 3 merge in order and ship in one release.

## 12. Gates

Per slice: the row's tests; the trees `tests/acceptance`, `tests/unit`, `tests/native`, `tests/physical`, `tests/integration`, `tests/property`, `tests/generation`, `tests/parity`, `tests/sentry`, `tests/fileaccess`; the companion suites on a runner with the companion installed; lint, format, types; the ratchet check (`scripts/dev/sentry_registry.toml`); the tag census; the docs build; `python scripts/release/hygiene_check.py file <each changed path>` run from inside the repository checkout (outside one it scans nothing). Slice 0 additionally: no pinned value edited (the diff of `tests/**/_*data*.py`, `tests/**/_*expected*.py`, `tests/vectors`, golden JSON and `examples/out` is empty). Slices 1 to 3: the edited pinned values are exactly those of the strategies leaving the set; a `hash` value never changes.

## 13. Decisions

| # | Question | Decision |
|---|---|---|
| 1 | Which outputs change. Rule 1 moves every keyed strategy but `hash`: ciphers, tokens, shifts, perturbations and selections. | All three slices, in one release, before 0.1.0. |
| 2 | `SEED_PROTOCOL_VERSION` stays 7: hash tokens and vaults keep their bytes and the platform pin holds. The release note is the text of section 2. | Decided: 7. |
| 3 | `vault` is an engine namespace, reserved as the `decoy-set-namespace-` prefix is; a config that binds a column to it stops at compile. | The refusal on every path of 4.3. |
| 4 | `ff1-key/v1` stays the frozen tag of contract 3.1; its row in `docs/frozen-surfaces.md` says the key input is the fpe root. | Keep the tag. |
| 5 | A short key with a keyed column is refused at the dispatcher (rule 2). Tests that hand-build an 8-byte context for a keyed strategy are given a 32-byte root (section 9). | As written. |
| 6 | `unmask` of an `fpe` column masked by an earlier build: status and rule only (5.7), or a build mark in the run manifest that `unmask` reads, as its own row. | Status and rule now; a build mark is its own row. |

