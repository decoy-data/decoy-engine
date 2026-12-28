Status: plan

# OUTPUT-CASE: the letter case of masked and generated text

Date: 2026-12-27. Base: engine work branch `a10f230c` (the 0.1.1 branch with OWN-VALUE-FOLD and NO-FOLDER-COLUMNS).

Roadmap row: OUTPUT-CASE (engine and CLI, release 0.1.1). The option is opt-in. A config that does not name it compiles to the same plan and writes the same bytes as at the base commit.

Rules consulted: engine repository rules (established methodology, validation never mutates, library code does not know its callers, module size, package fan-out), `.importlinter`, `CODEMAP.md`, `docs/compatibility-contract.md` (3.3, 4, 5, 9), `docs/frozen-surfaces.md`, `docs/relationships.md`.

Anchors: a path with no prefix is under the engine's `src/decoy_engine/`. `tests/` and `docs/` are repository paths. A number marked "prototype" is from a throwaway build of sections 4 and 5 at engine `534e1d61`, before the own-value fold.

Risk: R2 (changes what a keyed mask delivers when the option is set, adds reason codes and one public option). Rollback is a revert: nothing is persisted and no default changes.

Design in one paragraph: `letter_case` is a property of the **pool of fakes**, not a step after the draw. Every masking route picks from one pool that `PoolBuilder.build` makes, so mapping the pool's values there gives every route the same cased text with no route code. The own-value check, the uniqueness modes and the relationship map then work on the text that is delivered, with no change of their own. For generated columns the same map wraps the Faker call. One module in `contracts/` owns the words, the map and the lists of who takes the option.

## 1. The guarantee

For a column with `letter_case` set, in a run that ends with success:

1. Every fake written is `M(v)`, where `v` is a value the provider made and `M` is the map of section 3. A null stays null and an empty text stays empty.
2. On a mask column, a fake never equals the row's source text, and never equals `M(source text)`. So a source `SMITH` or `smith` is not written as `SMITH` under `upper`.
3. Equal source values give equal outputs under one mask key, namespace and option, on every route and in every chunking.
4. Every promise of distinct values (`cardinality_mode: unique`, `match_source_cardinality`, `scale_source_cardinality`, generate `unique: true`) counts the cased text.
5. A child key equals its parent's cased key. Exception, by the documented orphan rule: `preserve` and `warn` write an orphan key as the source wrote it.
6. A strategy, provider or generator that does not take the option refuses it at plan, before any source is read. No message holds a configured or source value.
7. Without the option: same output bytes, plan, plan hash, warnings and check verdicts.

## 2. The option

### 2.1 Name and place

| Where | Form |
|---|---|
| Mask column | `strategy: faker`, `provider_config: {letter_case: upper}` |
| Child of a `nested` column | `strategy_config: {letter_case: upper}`, in the single form and in `rules` (prototype: both came out cased) |
| Generate column | `type: faker`, `letter_case: upper` (flat, like `locale`) |
| `.decoy` | `last_name : faker(person_last_name, letter_case: upper)` and `last_name = faker(last_name, letter_case: upper)` |

Values: exactly `upper`, `lower`, `title`, `sentence`. Any other value, `null` included, is refused. To leave the case alone, leave the key out.

Why `provider_config`: `ColumnConfig` is a frozen schema with `extra="forbid"`, so a new column key would appear in the schema and every dump. `provider_config` is already free-form, already holds the other pool settings (`locale`, `pool_size`), already reaches a nested child, and already is a plain `key: value` option in `.decoy`. Checked at the CLI head: the mask line above compiles to `provider_config: {letter_case: upper}` and `format_text` and `convert_config` keep it, with no CLI source change.

### 2.2 Who takes it

One module, `contracts/letter_case.py`, holds three closed accept lists. Anything not listed is refused, so a new strategy, provider or Faker type is refused until someone decides.

| List | Accepts | Refuses, and why |
|---|---|---|
| Mask strategies | `faker`; `nested` only through its `faker` children | Codes, where case is part of the value: `hash`, `fpe`, `tokenize`, `group_key`, `code_set`, `ip_prefix`. Source text kept, read or moved: `passthrough`, `truncate`, `shuffle`, `text_redact`, `text_mask`, `email_mask`, `joint_mask`, `geo_generalize`, `formula`, `derived`. The user writes the text already: `redact`, `categorical`, `constant`. Numbers, dates and groups: the rest. `from_parent` and `lookup`: the parent decides |
| Mask providers | `person_name`, `person_full_name`, `person_first_name` (and `_female`, `_male`), `person_last_name`, `person_email`, `address_street`, `address_city`, `address_state`, `lorem_text` | Identifiers (every `synthetic_*`), `uuid`, `random_*`, `person_dob`, `person_phone`, `address_zip`, `address_full` (no pool), every `composite_*`, and any provider the user registers |
| Generate `faker_type` | names, `prefix`, `suffix`, `job`, `company`, `city`, `state`, `country`, `street_name`, `street_address`, `address`, `email` types, `user_name`, `word`, `sentence`, `paragraph`, `text` | everything else: codes, numbers, dates, URLs, custom types |

A `faker` column in a coherent group (`coherent_with`) is also refused. Six composite generators build members from each other (an email from a name), so each needs its own rule; that is a follow-up (section 9).

**Sentry.** `tests/sentry/generation/test_letter_case_choice.py` walks the live registries, in the form of `tests/sentry/defects/test_faker_native_allowlist_total.py`: `execution._errors.strategy_names()` (27 handlers and three names without one), `get_default_registry().known_providers()`, and the Faker types the engine names itself (`FAKER_VALUE_CAPS`, `POOL_ELIGIBLE_FAKER_TYPES`, `POOL_ELIGIBLE_LOCALE_PAIRS`). Each name must be in the accept list or in the test's refused table with a reason, and in only one. A new registry row fails the test until its author chooses.

### 2.3 Refusals

| Code | Stage | When |
|---|---|---|
| `plan.letter_case_invalid` | plan | the value is not one of the four words |
| `plan.letter_case_unsupported` | plan | the strategy, provider, Faker type or coherent group does not take it |
| `plan.letter_case_relationship_differs` | plan | a child key column names a `letter_case` that is not its parent key's (section 6) |
| `runtime.letter_case_requires_text` | run | an accepted name was overridden by the user and gave a non-text value |

The position names the table, the column and the key. `plan/checks/_letter_case/` is one function called from `check_required_strategy_settings`, beside `check_email_mask`; it walks `strategy_sites`, so nested children in both forms are held to it. A refusal is a `config_refusal` at the key's position, raised with `refusal_error`, and the codes are `since=UNRELEASED`. `letter_case` joins the `faker` row of `transforms/option_lists`, so `strategy_option_unknown`, which runs later, accepts it there and `plan.letter_case_unsupported` is the code for every other place.

## 3. The map

Python's text functions on the whole value: full Unicode case mapping, no locale, no normalization.

| Word | Rule |
|---|---|
| `upper` | `str.upper()` |
| `lower` | `str.lower()` |
| `title` | Lower the whole text. Then put the first character of each word in title case |
| `sentence` | Lower the whole text. Then put the first letter that begins a word in title case |

`upper` has one more step. A text whose canonical decomposition holds U+0345 (Greek ypogegrammi) is decomposed (`NFD`) before `str.upper` and composed (`NFC`) after. `str.upper` turns that mark into a capital iota, a letter, and a combining mark that follows would then change its place, so that the cased text and the source no longer fold alike (section 4.3). For composed text with no such following mark the result is `str.upper`'s.

A word is a run of letters and digits, and of combining marks after the first one. Every other character ends it: space, hyphen, apostrophe (`'`, `’`, `ʼ`), full stop, `@`, underscore. `ʼ` (U+02BC) is a letter in Unicode, so the map names it.

| Source of the row | `upper` | `lower` | `title` | `sentence` |
|---|---|---|---|---|
| `O'Neill` | `O'NEILL` | `o'neill` | `O'Neill` | `O'neill` |
| `John's` | `JOHN'S` | `john's` | `John'S` | `John's` |
| `SMITH-JONES` | `SMITH-JONES` | `smith-jones` | `Smith-Jones` | `Smith-jones` |
| `McDonald` | `MCDONALD` | `mcdonald` | `Mcdonald` | `Mcdonald` |
| `3rd street` | `3RD STREET` | `3rd street` | `3rd Street` | `3rd Street` |
| `12 MAIN ST.` | `12 MAIN ST.` | `12 main st.` | `12 Main St.` | `12 Main st.` |
| `straße` | `STRASSE` | `straße` | `Straße` | `Straße` |
| `ΟΔΟΣ` | `ΟΔΟΣ` | `οδος` (final sigma) | `Οδος` | `Οδος` |
| `ǆep` (one-letter digraph) | `ǄEP` | `ǆep` | `ǅep` | `ǅep` |
| `İzmir` | `İZMIR` | `i̇zmir` (i and a combining dot) | `İzmir` (I and a combining dot) | same as `title` |
| `ibrahim`, Turkish locale | `IBRAHIM` | `ibrahim` | `Ibrahim` | `Ibrahim` |
| null, empty | unchanged | unchanged | unchanged | unchanged |

What established tools do for `title`:

| Tool | A word ends at | `O'NEILL` | `SMITH-JONES` |
|---|---|---|---|
| PostgreSQL `initcap` (libc and builtin providers) | any non-alphanumeric | `O'Neill` | `Smith-Jones` |
| Oracle `INITCAP` | white space or any non-alphanumeric | `O'Neill` | `Smith-Jones` |
| Snowflake `INITCAP` | a default list that has the hyphen and not the apostrophe | `O'neill` | `Smith-Jones` |
| Databricks `initcap` | white space only | `O'neill` | `Smith-jones` |
| Python `str.title()` | anything that is not a letter | `O'Neill` | `Smith-Jones`; but `3rd` gives `3Rd` |
| ICU `CaseMap.toTitle` | a word break iterator for the locale | not run here | not run here |

The outputs are read from each tool's documented rule; only Python was run. The plan takes the PostgreSQL and Oracle rule. Reason: the values are mostly names. In pools of up to 4,000 values, `title` left 97 of 97 Irish last names with an apostrophe as they were (`O'Friel`), and the no-split rule left 0 of 97. The cost is `John'S` in running text, which the docs state. ICU also lets a digit begin a word, so `3rd` stays. PostgreSQL's page advises a custom function when exact word rules matter, because `initcap` differs by provider and version: so the engine owns the rule and pins it with a table.

Properties, checked by a run over every Unicode code point in seven positions and 700,000 random mixes of the special ones, for all four words: `M(M(x)) == M(x)`, and `fold_text(M(x)) == fold_text(x)`. UTF-8 length grows at most 3 times for one character (`ΰ`).

The docstring of the module cites: Unicode Standard 3.13 (default case conversion), the Python `str` documentation, PostgreSQL `initcap`, Oracle `INITCAP`, ICU `CaseMap`. Sources are listed in section 11.

## 4. Where the map sits (masking)

1. **Pool build.** `PoolBuilder.build` (`generation/pool/_builder.py`) takes `letter_case` out of the provider config before it hashes the config, derives the pool seed and calls the provider. It maps the values before it freezes them and counts the distinct ones. The word joins the pool's cache identity (the config part) only when set. `ValuePool` gets no field.
2. **Same draw as without the option.** The option enters no key derivation: not the pool seed, not the `faker` strategy root, not the default namespace digest (`contracts/value_keyed.py::_config_digest`), which leaves the key out. So a column with `upper` gives the upper case of what it would give without it, except on rows that the own-value rule or a uniqueness mode redraws. Two columns that share a namespace agree on the name and each has its own case.
3. **Own value: no code.** The rule of `docs/plans/2026-12-27-own-value-fold.md` already compares under `fold_text`: a pick that is the source in another letter case is redrawn. The pool holds cased values, so the comparison is between `fold_text(M(v))` and `fold_text(source)`. Because `fold_text(M(x)) == fold_text(x)` for every word (section 3), a delivered value that differs from the source after folding also differs from `M(source)`. So `keyed_slots` is not changed.
4. **Merged fakes.** One rule: **draw on the cased form**. The modes already place on distinct pool values, so two fakes that became one count once. If too few remain, the run fails with the existing `uniqueness_impossible`, whose text says to raise `pool_size`. No second rule, no fallback. Merges are real but rare (prototype: 0 in the `en_US` pools of 10,000; 1,296 to 1,294 for Turkish first names under `upper`).

## 5. Routes

| Route | Why it is equal | Prototype |
|---|---|---|
| pandas full frame, sequential | build the pool through `resolve_faker_pool_identity` and `PoolBuilder` | equal |
| `auto_chunk`, both chunked entries | same pool; pick by source value | equal at chunks of 500 |
| native kernel | the kernel draws slot numbers; values are gathered from the same pool | native route admitted, equal in 12 of 12 runs |
| out of core | builds the pool in `execution/out_of_core/_faker_pool.py` through the same builder; DuckDB joins and sorts and never evaluates case | equal |
| shadow and unified slices | the same builder (`execution/physical/_shadow_batch_runner.py`) | not run; T6 |

So the native route is matched, not refused. No kernel and no SQL function maps case, and a sentry keeps it so (T6). Arrow is a container on these routes, not a separate evaluator.

## 6. Relationships

- A child key gets the parent's delivered key through the source-to-masked map, so it is cased by construction; `remap` orphans are drawn with the parent's settings and are cased too. Prototype: `upper` parent with a `faker` child and with a `from_parent` child, both equal; the `remap` orphans came out cased.
- A child column's own `letter_case` has no effect on a key. So a child key column that names a word must name its parent's; anything else is refused with `letter_case_relationship_differs`, including a parent that is not `faker`. A child that names none follows the parent. `from_parent` never takes the key (2.2). Composite keys are checked by position through `key_pairs`.
- A masked primary key with two fakes merged is handled by 4.4 under `unique`; under `reuse` the existing duplicate-key check after the run decides, as today.
- Generated keys: a `reference` or `inherit` column copies the parent's delivered value. A `unique: true` parent stays unique by section 7.

## 7. Generated text

- `type: faker` wraps the provider call with the map at the three places it is called: `generation/synthesize.py::_faker`, `_column_streams.py::PerRowFakerStream`, `_faker_pool.py::build_pool_values`. The loop for `unique: true` (`_unique.py`) then sees the cased text and redraws a repeat.
- `letter_case` joins `_EXCLUDED_FROM_FINGERPRINT` (`generators/derivation.py`), as `output_type` did: it changes how a value is written, not which is drawn. Prototype: for 3,000 and 60,000 rows and for a unique column of 900, the cased column was the upper case of the plain one in every row; streamed and whole-table output were equal, pooled and per row.
- `_bounds.py::faker_payload_bound` multiplies its byte cap by 3 when a word is set.
- Other generators refuse: `categorical`, `sequence`, `constant` and `formula` hold text the user writes, and the option set of a `provider` column is closed and does not gain this key. The closed option sets of `config/_generate_options.py` refuse it with their existing code.

As built: one helper, `generation/pool/_cased.py`, cases each value as it leaves the provider and
grows the byte cap. The accept list names each `faker_type` in full. `null` is refused at config
parse with `generate_option_type`, as every option is; any other wrong value is
`plan.letter_case_invalid`. A masked child of a generated key is compared with the generated word
(section 6).

## 8. Targets and checks

- **Fixed width.** `ß` becomes `SS`, so a cased value can be one or more characters longer. The writer already refuses a value wider than its column and publishes nothing (`FixedWidthWriteError`; run: `STRAUSS` in a width of 6). Nothing is cut and the map does not depend on the target. Docs name the case.
- **Declared output type.** Text in, text out. `plan/_output_type/_mask.py` already treats a `faker` column with options as undeclared; no change.
- **Post-run checks.** `leak_check`, the leakage scan and the residual scan read the delivered frame, so they compare the cased text with no change. Prototype: a source in capitals that shares every name with the pool passes with enforcement on, with and without `when`.
- **`when`.** Rows the gate leaves alone keep the source text, not cased. **Vault** stores the cased text.

## 9. Not in this row

| Cut | Why |
|---|---|
| `match_source` (follow the source's own pattern) | Needs a profile fact and a rule for mixed columns, and it carries a trait of the source into the output. The user can read the source and write one word. Question 1 |
| Coherent groups and `composite_*` | Six generators, about seven places. Question 2 |
| Providers the user registers | The user's function can return the case it wants. Additive later |
| `decoy init` choosing a word | choosing the word from the data needs `match_source`'s profile fact. The scaffold stays as it is; the docs show the one word to add |
| Name-aware case (`McDonald`, `van der`), Turkish and other locale rules, trimming, accents, casing at the target | No tool in section 3 has a name rule; the rest is another feature |

## 10. Slices

Order: engine first, then the CLI after an engine release with S1 and S2. Each slice leaves main green. S1 and S2 are independent in use and ship in one release.

### S1. Engine: masked text (730: 230 source, 440 test, 60 docs and changelog)

`contracts/letter_case.py` (90: the words, the map, the two mask lists, the value rule); `plan/checks/_letter_case/` (70) and its call; four reason symbols (30); pool build, pool identity, digest, option list (30). Docs: `docs/strategies.md` (`faker`), `docs/determinism.md`, `docs/relationships.md`, one compatibility note. `contracts/value_keyed.py` is at 600 lines: the digest edit must be net zero or bring its size entry. Tests T1 to T8.

Stop if: a route needs its own map; `ColumnConfig` or the pipeline schema snapshot moves; a pinned output, plan hash or pool identity moves for a config without the key; `title` over 1,000,000 distinct values adds more than 5 s (a plain loop measured 3.9 s, `upper` 0.13 s). The map runs over the pool, not over the rows.

### S2. Engine: generated text (420: 90 source, 300 test, 30 docs and changelog)

The Faker type list in `contracts/letter_case.py`; the option in `config/_generate_options.py`; the three wrapped calls; the fingerprint row; the byte cap; the schema snapshot. Tests T9 to T12.

Stop if: a value drawn without the option changes; the streamed and whole-table routes differ; the option is read in more than one place per route.

### S3. CLI: language, docs, pin (200: 0 to 20 source, 110 test, 70 docs)

The engine pin; `02-masking.md`, `04-generating.md`, `cheat-sheet.md`, `agent-card.md` in `docs/guides/decoy-language/`; round-trip tests; the three plan refusals shown at the right source position. Test T13.

Stop if: the grammar or the lowering needs a change.

### Class table

| Class of case | Decided by | Guard | Slice |
|---|---|---|---|
| a new strategy, provider or Faker type | closed lists in `contracts/letter_case.py` | T1 | S1, S2 |
| a second copy of the map | one owner module | T6 (scan) | S1 |
| a route that skips the map | the pool build | T6 | S1 |
| fake equals source after mapping | the fold of `keyed_slots`; `fold_text(M(x)) == fold_text(x)` | T2, T4 | S1 |
| two fakes become one | distinct cased pool values | T5 | S1, S2 (T10) |
| parent and child differ | the plan check | T7 | S1 |
| the setting is ignored where it has no meaning | refusal at plan | T3 | S1, S2 |
| a config without the key moves | key left out of seed, digest and identity when absent | T8, T12 | S1, S2 |

### Tests

| Id | Promise | Mutation that must fail it |
|---|---|---|
| T1 | The sentry of 2.2, over the live registries | register a handler or provider with no row |
| T2 | The table of section 3, cell by cell, and over every code point `M(M(x)) == M(x)` and `fold_text(M(x)) == fold_text(x)` | use `str.title()`; treat the apostrophe as part of a word; upper instead of title case for `ǆ`; plain `str.upper` for a ypogegrammi before an accent |
| T3 | Each refusal of 2.3 has its code and position, top-level and in both nested forms, through every entry before a read; no value in the text | check top-level columns only; accept `Upper` |
| T4 | A pool of 20 and sources that are its names as given, in capitals and in lower case: no output equals the source or `M(source)`, on pandas and native, `reuse` and `unique` | map after the pick; compare exact text only |
| T5 | A pool with values that merge (`Ali`, `ALI`): `unique`, `match` and `scale` count the cased text, or refuse with `uniqueness_impossible` | count before mapping |
| T6 | One config, equal output on every route of section 5, native admission recorded; no other module calls a case function on pool values | map in the pandas handler instead of the builder |
| T7 | Section 6: `faker` and `from_parent` children, composite key, self-reference, four orphan policies; differing words refused | compare the first key column only; accept a child word under a `hash` parent |
| T8 | Without the key: literals captured at the base commit for output, serialized plan, plan hash, `checks_passed` and pool identity. With it: rows equal `M(plain)` unless redrawn, and the word reaches no provider call | add the word to the seed; add an empty word to the identity |
| T9 | Generated text equals `M(plain)` row by row: per row, pooled, streamed at two batch sizes | leave one of the three calls unwrapped |
| T10 | `unique: true` gives distinct cased values where the plain ones merge | wrap after the uniqueness loop |
| T11 | A `reference` child holds the parent's cased keys; a refused Faker type fails at plan; an overridden type that returns a number fails with `letter_case_requires_text` | convert the number to text |
| T12 | Generate configs without the key: outputs equal literals from the base commit; the byte cap covers a `ΰ` value under `upper` | leave the key in the fingerprint; drop the factor 3 |
| T13 | `.decoy` to YAML and back for mask, nested and generate; `fmt` is stable; `validate` shows each refusal at its line | drop the option in `convert` |

T1 to T7 land first and red. T8 and the cells of T4 that rest on the fold alone are green before and after. T5 also holds one fixed-width cell: a longer value is refused and nothing is published.

## 11. Compatibility, questions and sources

Additive (contract section 5): one option on two surfaces, four reason identities (`since` unreleased), an additive change to the pipeline schema snapshot (generate only). From release, the map of section 3 and "same draw as without the option" are determinism surface (contract 3.3). A strategy other than `faker` that carries a `letter_case` key in `provider_config` was refused at plan as an unknown option, and is now refused with `plan.letter_case_unsupported`. The map follows the Unicode tables of the running Python, as Python's own functions do.

Questions, each with the choice this plan takes:

1. `match_source`: cut from 0.1.1? **Recommended: yes**, as its own later row.
2. Coherent groups: refuse now, follow-up row later? **Recommended: yes.** If a user must have an upper-case name and email that agree, this is the first thing to add.
3. `title` for the apostrophe: `O'Neill` (and `John'S`), the PostgreSQL and Oracle rule? **Recommended: yes**, names are the common use.
4. `person_email`: accept, although `title` gives `John@Example.Com`? **Recommended: yes**, all four words; upper-case email columns are common.

Sources: postgresql.org/docs/current/functions-string.html; docs.oracle.com (SQL Language Reference 19c, INITCAP); docs.snowflake.com/en/sql-reference/functions/initcap; docs.databricks.com (SQL functions, initcap); docs.python.org/3/library/stdtypes.html; unicode-org.github.io/icu-docs (ICU4J `CaseMap.Title`); Unicode Standard, section 3.13.

## 12. Changes from the first draft

| First draft | Now | Why |
|---|---|---|
| `keyed_slots` compares `M(source)` with the pool (4.3), `ValuePool` stores the word | no code; no field | OWN-VALUE-FOLD redraws a pick that is the source in another case, and `fold_text(M(x)) == fold_text(x)` |
| `upper` is `str.upper` | one step for U+0345 | needed for the equality above |
| the option is kept out of the seed and the digest | also out of the `faker` strategy root and every other derivation | each strategy now has its own key root |
| another strategy with the key was accepted | it was `strategy_option_unknown`; the key is now listed for `faker` | the closed option lists landed |
| release 1.1 | release 0.1.1 | renamed |
