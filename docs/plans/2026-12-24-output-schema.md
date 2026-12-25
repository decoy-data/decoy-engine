Status: plan

# OUTPUT-SCHEMA: one declared output type per masked column

Date: 2026-12-24. Base: engine `origin/main` `592fdd057` (0.28.19) plus the two S0a commits `1b8bad6de` and `4ac1d0efc`. CLI `origin/main` `bc6f0d84` (pins `decoy-engine==0.28.19`). The S1a module imports the text-option rule (`decoy_engine.transforms.text_options`), which is not on `origin/main` at this base: S1a cannot merge before the text-option rule is on the main branch.

Plan path: `docs/plans/2026-12-24-output-schema.md` in the engine repo. Roadmap row: 5 OUTPUT-SCHEMA in CLI `docs/roadmap/no-guessing.md`; the row gets a link to this plan when the plan lands. V1 is not released. This plan is work ahead: S0a and S0b are tests only and change nothing a run reads or writes.

Scope of this plan: what is decided. S0a and S0b, a census of published column types, are built and held on a branch until 1.0.0 is out. The declaration (the function that states a column's type before any cell is read) is designed in section 7 on the census evidence and is slice S1a: a dark module that answers a type only where the census shows two routes agreeing, and `Undeclared` everywhere else. Every later slice is a blocked row in section 8.

Rules consulted: dev-rules `README.md` (routing table), `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `proportionality.md`, `reuse-first.md`, `architecture.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `documentation.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"), `CONTRIBUTING.md`, `docs/compatibility-contract.md` (section 4.7 change class B), `docs/strategies.md` ("Output type"); CLI `docs/roadmap/no-guessing.md`, `post-1.0-plan.md` ("The rule").

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `tests/`, `docs/` and `scripts/` are engine repository paths. Line numbers are at commit `4ac1d0efc`, except in section 7, which says its own.

Probes: every statement about what a run publishes was measured with the engine venv (pyarrow 24.0.0, pandas 2.3.3, polars 1.42.0) on a copy of the tree at `4ac1d0efc`, with the type-roundtrip builders in `tests/parity/type_roundtrip/_cells.py`. The native companion was not installed where the probes ran (section 12).

Risk: S0a and S0b are R1 (tests, one baseline, one data file, three registry rows). S1a is R2: a new module under `src/` that nothing imports.

## 1. Goal and the pinned guarantee

Goal of the row: the Arrow type of every published column is known before any cell is read. Compile holds the table's output schema, every executor writes that schema, and a check before delivery compares the two. No route takes a type from the cells.

What S0a delivered (built): the matrix inputs (source cells, sibling cells, strategy entries, cell keys) were pinned by a digest, and the digest did not change when the builders moved to `_cells.py`. The pin's job ends there; S0b's first commit deletes it (section 5).

What S0b promises, and nothing more: every listed cell's published type is pinned, on the routes named; a change shows as a diff.

1. The listed cells are those of sections 6.3 and 6.9. S0b built 121 labels in eight groups, 2,296 rows (label, source, route), four shapes per row (values, values with one null, all null, zero rows), 9,184 cells; S0c brings them to 194 labels in eleven groups, 3,672 rows and 13,470 cells.
2. "Published type" is the cell's outcome token: the Arrow type, `chunks:<types>` when the chunks of one run leave with different types, `refused:<code>` or `error:<class>`.
3. A row whose four tokens are not all equal, or that holds a `chunks:` token, is listed in a registered baseline with its four tokens. That list can only shrink. Every other row is listed in a data file with its one token. Each row is in exactly one of the two.
4. The census observes. It states no expected type, changes no source file and no run output.

Not promised: any type for a label, source, route or shape outside section 6.3; that two routes agree; that a listed type is the intended one.

## 2. Non-goals

- No caller for the declaration. S1a adds one module under `src/` that nothing imports (section 7); no run reads it.
- No executor, handler, assembler or route change. No config key. No reason code.
- No all-failed shape. A column whose every cell failed is typed from the handler by `repair_all_missing_types` (`execution/_row_errors.py:373`) and guarded by `tests/sentry/defects/test_all_failed_type_declared.py`.
- No generated columns. Generation has its own declared `output_type` (`generation/kinds/_output_type.py:99`).
- No removal. The seven existing type answers of section 4.3 stay as they are.

## 3. Established solutions

Search actually run on 2026-12-24: the documentation pages below were fetched and read; no search-engine query was run. In the codebase: `rg` for `output_arrow_type`, `output_declaration`, `masked_output_type`, `output_type_is_static`, `from_pandas`, `ROUTE-OUTPUT-CONTRACT`, and a read of the type-roundtrip matrix, both ratchet files and the plan types. Local probes checked each library claim.

| Source | What it says | Use here |
|---|---|---|
| Dask DataFrame design (docs.dask.org, read) | Every frame carries `_meta`, "an empty Pandas object with the same dtypes and names". Without it Dask runs the operation on fake sample data to find the output dtypes; that inference "may fail in user defined functions ... or may be prohibitively expensive", and a `meta` keyword "allows specifying the metadata directly, avoiding the inference step". | A declared output type beside an inferred one, with the declared one preferred. |
| Polars `Expr.map_batches` reference (read) | `return_dtype`: "It is recommended to set this whenever possible." "If this is `None`, it tries to infer the datatype by calling the function with dummy data". | A function over a column states its result type. |
| Apache DataFusion, "Adding UDFs" (read) | A scalar UDF gives its return type up front: the third argument of `create_udf`, or `return_type(&self, args: &[DataType])`. | Result type from (function, argument types), with no data in the signature. |
| dbt model contracts (docs.getdbt.com, read) | "dbt will run a "preflight" check to ensure that the model's query will return a set of columns with names and data types matching the ones you have defined." On a mismatch the model does not build. The page says nothing about zero-row results or all-null columns. | The shape of the later delivery check. The dbt check compares declared column types, not rows, so it has no degenerate case. |
| `pyarrow.Table.from_pandas` reference (read) | `schema`: "The expected schema of the Arrow Table"; with it the output has exactly that schema. | The later assembler change is this argument. |
| `pyarrow.array` reference and the Arrow "Data Types and In-Memory Data Model" page (read; the last tenth of the second page was not) | `type`: "Explicit type to attempt to coerce to, otherwise will be inferred from the data." "the Python object `None` is always converted to an Arrow null element". Neither page states what type an all-`None` or empty input gets. | The documentation does not define the degenerate case, so this plan relies on measurement for it. |
| Arrow "Pandas Integration" page (read, less the last 3,000 characters) | "In Arrow all data types are nullable"; it shows schema inference from pandas and does not describe all-null or empty columns. | Same: no documented rule to follow. |
| Local probe, pyarrow 24.0.0 with pandas 2.3.3 | `Table.from_pandas` without `schema`: an all-`None` object column is `null`, an empty object column is `null`, an empty `float64` column is `double`. With `schema=` all three are the stated type. | What Arrow does for degenerate columns, measured. |
| Local probe, polars 1.42.0 | `pl.DataFrame({"a": [None, None]})` and `pl.DataFrame({"a": []})` both have dtype `Null`; with `schema={"a": pl.String}` the dtype is `String`. | Polars behaves the same way. The Polars constructor documentation could not be loaded and is not cited. |
| Spark `pandas_udf`, DuckDB, PostgreSQL | Not read. | No claim made. |

In-house precedent: the out-of-core route resolves a type "from the plan alone so a streaming consumer can fix an output schema before any data is seen" (`execution/out_of_core/_mask.py:214-224`), and `docs/strategies.md:23-38` names that resolver as the written output-type rule and lists the full-frame differences as known exceptions. `docs/compatibility-contract.md` section 4.7 (`:2022`) names the change class: B, "Output type only, degenerate shapes (empty, zero-row, all-null)", "pre-GA correction" before GA and "next major" after. On the source side, `contracts/source_schema.py:37` (`resolve_source_schema`) already types in-memory source columns from physical types and declarations without reading a cell.

Design followed: a declared result type resolved before data (DataFusion `return_type`, Dask `meta`, Polars `return_dtype`) and a conformance check before publication (dbt contracts). S0b is the step those sources do not need and this engine does: a record of what is published today, per input, so a declaration can be compared with it. The citation line and the methodology-registry entry land with the declaration module, not with S0.

## 4. Current state

### 4.1 Published types depend on the cells

Measured on the full-frame route with the matrix builders, one masked column, 21 source types, four shapes:

| Label | With values | All null | Zero rows |
|---|---|---|---|
| `passthrough` | source type | source type | source type |
| `hash` (18 source types) | `string` | `null` | `double` |
| `redact` with a string literal or none | `string` | `null` | `double` |
| `redact` with `0`, `1.5`, `True` | `int64`, `double`, `bool` | same | same |
| `truncate` | `string` | `null` | `double` |
| `faker` (pool provider) | `string` | `null` (15 types), `string` (6 types) | `double` (15), `string` (6) |
| `categorical` (text, integer, float labels) | `string`, `int64`, `double` | same | same |
| `text_redact` | `string` | `null` | `null` |
| `group_key` | `string` | `string` | `double` |
| `top_code`, `bucketize` (numeric sources) | `string` | `null` | `null` |
| `date_shift` over `date32`, `date64` | source type | source type | `double` |
| `fpe` over 32 and 64-bit integers | `string` | `null` | `double` |

On `run_mask_chunked` the same labels publish, in all four shapes, the type they publish with values for `hash`, `redact`, `truncate`, `text_redact` and `group_key`, and the full-frame pattern for `faker`, `top_code`, `bucketize`, `fpe` and `date_shift`.

Counted over the 29 matrix labels: of 2,436 all-null and zero-row cells, 667 differ from the cell with values of the same label, source type and route (542 full-frame, 125 chunked).

### 4.2 The cause on the full-frame route

The assembler converts the masked part of the frame with `pa.Table.from_pandas(part, preserve_index=False)` (`execution/pipeline/_source_types.py:414`), a row of the inference baseline (`tests/sentry/baselines/runtime-inference.json`, key `decoy_engine/execution/pipeline/_source_types.py::table_from_pandas_keeping_source_types::Table.from_pandas:no-schema`). Two repairs follow it: `_with_source_types` restores a date column's source type (`_source_types.py:30-54`), and `repair_all_missing_types` types a column whose every cell failed (`execution/_row_errors.py:373-393`).

### 4.3 Seven places answer "what type does this strategy write"

| Id | Answer | Where | Domain | Result |
|---|---|---|---|---|
| A1 | handler member `output_arrow_type` | `execution/_strategies/__init__.py:228`; declared by 6 of 25 handlers (`_top_code.py:248`, `_code_set.py:158`, `_date_shift.py:160`, `_bucketize.py:171`, `_bucket_perturb.py:107`, `nested/_handler.py:204`) | handlers that can fail a cell; the type of the cells the handler writes, before the assembler restores a source type | a type, or `None` |
| A2 | `output_declaration` and its reader `_declared_output` | `execution/_strategies/__init__.py:215-226`; `execution/pipeline/_lifecycle_inputs.py:203-217` | size estimates; `passthrough`, `hash`, `redact` | the source type, `string`, or nothing |
| A3 | `masked_output_type(seed, source_type)` | `execution/out_of_core/_mask.py:214`, with `_mask_group_b.py:394` and `_mask_group_c.py:518` | the 11 strategies the out-of-core route admits | a type |
| A4 | `masked_output_type(strategy, date_shape)` and `output_arrow_schema` | `execution/native/_operator_config_rejections.py:182`, `:196` | nodes the native compile admits whose capability row has `output_type_is_static` (`execution/native/_capabilities.py:80`) | `date32` for a typed `date_shift`, the source type for `passthrough` and `shuffle`, else `string` |
| A5 | the chunked schema rule | `execution/native/_chunked_schema_rule.py:84`, `:274` | ungated columns only (`_has_when`, `:87`) | `string`, or no pin |
| A6 | `category_output_type` | `contracts/value_keyed.py:528` | `categorical` label lists | `string`, `int64`, `double` |
| A7 | `_expected` in the matrix builders | `tests/parity/type_roundtrip/_cells.py:152`, with `STRING_OUT` at `:29` and `REDACT_TYPE` at `:30` | the test's own expectation | exact, a type, or "computed" |

`attach_outputs` (`execution/pipeline/_lifecycle_inputs.py:220-262`) is the one place that combines an answer (A2) with table context: "An FK child column takes its parent key column's output".

### 4.4 Where the answers disagree today

Measured by calling each answer for every matrix label and six config variants over the 21 source types, and comparing with the published type of a column with values on the two matrix routes.

| Answer | Label and source | It says | Published |
|---|---|---|---|
| A1 | `date_shift` over `date32`, `date64`, `timestamp[ms, tz=UTC]` | `string` | the source type (the assembler restores it) |
| A1, A3, A4 | `bucket_perturb` over `date32`, `date64` | `string` | the source type on full-frame, sequential and chunked; `string` on out-of-core (section 4.6 item 2) |
| A4, called outside its admission | `redact` with `0`, `1.5`, `True`; `categorical` with integer or float labels; `faker` with a computed integer draw; `grouped_series` | `string` | `int64`, `double`, `bool` |
| A4, A7 | `shuffle` over a dictionary source | the source type | `string` (full-frame; chunked refuses) |
| A7 | `bucketize`, `categorical`, `code_set`, `faker`, `fpe`, `geo_generalize`, `group_key`, `top_code`, `windowed_date` | the source type ("computed") | `string` |
| A7 | `derived`, `derived_aggregate`, `grouped_series` | the source type | `int64` (full-frame; chunked refuses) |
| A5 against the full-frame route | `hash`, `truncate`, `redact`, `text_redact`, `text_mask`, `group_key` | `string` in every shape | `null` or `double` for all-null and zero-row columns |

A2 and A6 agree with the published type everywhere they answer, for a column that is not an FK child.

### 4.5 The matrix

`tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` runs every catalogue strategy plus four `redact_with` literals (29 labels) over 21 source types, with and without one null, on the full-frame route and on `run_mask_chunked`: 2,436 cells. Each cell that misses its expectation is a key of `tests/sentry/baselines/type-roundtrip-drift.json` (1,516 keys), registered at `scripts/dev/sentry_registry.toml:495-499`. Measured: 4 tests pass in 70 seconds.

- It has no all-null shape, no zero-row shape, no gated label, no linked table, no table transform (`_variant`, `_cells.py:112`; `_strategies`, `:121`; `_cells`, `:244`).
- Its chunked half calls `execution.native._chunked_entry.run_mask_chunked` directly (`_cells.py:190-205`). That entry masks the chunks it is given; it does not cast declared columns.
- `joint_mask`, `nested` and `tokenize` refuse every cell (`UNREACHABLE`, `test_type_roundtrip_matrix.py:47`).
- It does not choose between the engine's two chunked implementations. `run_mask_chunked` takes the native route when the table is admitted and the companion is installed, and the Python route otherwise (`execution/native/_chunked_entry.py:506-538`). The matrix sets no execution mode beyond `auto_chunk=False` and `RunTuning(probe_routing=False)` for its full-frame half, patches `_resident_fit.kill_ceiling`, never removes the companion, and records no route in its token or key. One baseline serves every environment.
- Two CI jobs run it. The sharded regression gate (`.github/workflows/ci.yml:199-203`: `-n 4 --dist loadfile --ci-shard`) has no companion. `core-companion-wide` (`.github/workflows/native-companion.yml:495-509`; `ci/companion-runs.toml:88-89`) runs all of `tests/parity` with the companion, on push to main, schedule and dispatch, not on pull requests. So the matrix is green in both only if both chunked implementations give the same token for every cell. That was not observed here (section 12).
- Every test has a 300-second limit (`pyproject.toml:436`), and fixture setup counts toward the limit of the first test that requests the fixture. The matrix fixture is module-scoped and takes about 61 seconds.
- The ratchet does not look at reasons. Measured: rewriting the text of two reasons, with no key added or removed, passes `scripts/dev/ratchet_check.py` with exit code 0. The test that owns a baseline is what holds its reasons.

### 4.6 Inputs measured to move a published type

Each item names what was run. "Lane" is `run_pipeline` with auto-chunking on (threshold 10 rows, chunk 16 rows); "entry" is `run_mask_chunked` called directly.

1. Row shape. Section 4.1.
2. Route, for a column with values. `bucket_perturb` over a `date32` source publishes `date32` on full-frame, sequential and chunked in all four shapes, and on the out-of-core route `string` with values and `null` for all-null and zero rows (linked job, measured at the base commit). No contract paragraph states the type.
3. Gate. With `when: "o > 734932"` on the masked column (true for the second chunk only), over all 29 labels: full-frame refuses a text-writing strategy over a non-text source when the column holds values (`gated_string_output_on_numeric_unsupported`, `when_string_output_on_numeric_unsupported`) and publishes the source type, `null` or `int64` for the all-null and zero-row shapes of the same config. Full-frame publishes a gated `redact` with `redact_with: 0` over a `double` source as `double` in all four shapes; ungated it is `int64`. The entry returns chunks of different types for 248 cells with values in 11 labels (for example `date32` then `string` for a gated `hash` over `date32`). A5 is the only answer that reads the gate.
4. `faker` provider. The registry holds 36 providers. Sixteen pool providers publish `string` in every cell with values. `person_dob`, also a pool provider, publishes `date32` on both matrix routes. Ten are refused on both routes (`non_poolable_provider_with_pool_backend`). The computed draws `uuid` and `random_choice` publish `string`; `random_int_range` publishes `int64` on full-frame and is refused by the entry. The six composite providers are refused as a single column. `provider` is a column key, not part of `provider_config`.
5. Declared casting (`logical_type`, `parse_format`, `output_format`). In the pipeline a declared column is cast before masking and rendered after it: `_declared_wrap` (`execution/_pipeline_auto_chunk.py:244-255`) wraps the lane with `cast_stream` and `format_stream`, and the other routes open the same `cast_run`. The entry has no `cast_run` parameter. Measured over a text source of 40 rows:

   | Column | Full-frame (values / all null / zero rows) | Lane | Entry |
   |---|---|---|---|
   | `passthrough`, `logical_type: integer` | `int64` / `int64` / `int64` | `int64` | `string` |
   | `passthrough`, `logical_type: date` | `date32` / `date32` / `date32` | `date32` | `string` |
   | `passthrough`, integer with `output_format: integer/zero-pad/v1` | `string` / `string` / `string` | `string` | `string` |
   | `hash`, `logical_type: integer` | `string` / `null` / `int64` | `string` / `string` / `int64` | `string` |
   | `hash`, `logical_type: date` | `string` / `null` / `date32` | `string` / `string` / `date32` | `string` |
   | `top_code`, `logical_type: integer` | `string` / `null` / `int64` | `string` / `null` / `int64` | `string` / `null` / `null` |
   | `bucketize` `format: lower`, `logical_type: integer` | `int64` in all shapes | `int64` (the run did not take the chunked lane) | `int64` |
   | `bucketize` `format: lower`, integer with zero-pad | `string` in all shapes | `string` (the run did not take the chunked lane) | `int64` |

   Every zero-row lane run was below the chunk threshold and ran full-frame. For declared columns the entry is not a pipeline route, so the census measures them through `run_pipeline`.
6. Relationships. One parent table and one child table, a single-column key, `orphan_policy: preserve`, 40 rows, key types `int64`, `string` and `date32`, nine pairs of (parent strategy, child strategy), on `full_frame`, `sequential`, `out_of_core` and the default `auto` mode:
   - With values, the child FK column has the parent key column's published type in every cell that published, whatever strategy the child entry names. Parent `hash`: child `string` for a child entry of `passthrough`, `hash`, `truncate`, `redact` with `0` and `redact` with `'X'`. Parent `passthrough`: child has the source type for a child entry of `hash` or `redact` with `0`.
   - `sequential` equals `full_frame` in all 108 cells (27 label and key-type pairs, four shapes).
   - `out_of_core` refuses a hashed parent key of type `int64` or `date32` (`out_of_core_fk_key_dtype_unsupported`, 48 cells) and publishes the rest. Where it publishes, 18 cells differ from `full_frame`, all in the all-null and zero-row shapes. Example, parent `hash`, `string` key: `full_frame` publishes parent `null` and child `null` for all null, parent `double` and child `null` for zero rows; `out_of_core` publishes parent `string` and child `null` in both. Example, parent `passthrough`, `int64` key: `full_frame` publishes the child as `int64` in all four shapes; `out_of_core` publishes it as `null` for all null and zero rows.
   - `auto` equals `out_of_core` in every cell `out_of_core` publishes, and `full_frame` in every cell it refuses for the key type. No linked run reported the chunked lane, with the lane's thresholds set or not.
   - A parent key masked by `redact` with `0` is refused with values (`primary_key_duplicates_introduced`) and published for the degenerate shapes.
7. `text_redact` with a `detectors` list. With `detectors` absent, `[]` or `['email']` the column has the same token in every cell measured: `string` with values on both matrix routes, full-frame `null` for all null and zero rows, the entry `string` in all four shapes. The two list labels were run over the 21 source types, four shapes and both matrix routes (336 cells) and each cell equals the `text_redact[default]` cell. The census therefore has no separate group for them; `text_redact[default]` and the matrix's `text_redact` label are its rows for this strategy.
8. `joint_mask`. Three target columns (`zip`, `city`, `state`) keyed by a fourth, reference `us_zip5_city_state`, target sources `string` and `int64`: full-frame publishes the three targets as `string` for both source types with values and all null, and as `double` for zero rows. The entry refuses (`strategy_not_chunk_safe`) and the lane ran full-frame. A target column's type comes from the group, not from its source type. The config schema has no table-level `joint_masks` key (`config/_tables.py:354-382`); joint masking is the `joint_mask` column strategy with `columns`, `reference` and `key_by` in `provider_config` (`execution/_strategies/_joint_mask.py:8-17`).
9. Table transforms (`config/_tables.py:378`; ops in `config/_transforms.py:46-122`). Seven op configs (`derive`, `filter`, a `filter` no row passes, `sort`, `limit`, `limit` 0, `dedupe`) over `hash`, `passthrough` and `redact` with `0`, sources `string` and `int64`:
   - The entry refuses any table with transforms (`per_table_transforms_present`; `execution/_transforms_gate.py:90`, `execution/_chunked.py:306`), and no lane run took the chunked lane. So a column the lane publishes as `string` for all null without transforms (`hash` over a `string` source) is `null` with `derive`, `filter`, `sort`, `limit` or `dedupe`.
   - A `filter` no row passes and `limit` 0 give the zero-row type for a table that has rows: `hash` is `double` in all four shapes.
   - `derive` adds a column; `o * 2` over an `int64` column is `int64` in all four shapes.
   - `drop_column` was not measured: the config refuses dropping a column that has a strategy.
10. Other column keys. The column model (`config/_tables.py:66-150`, `extra="forbid"`) has 21 fields. Thirteen labels were run over four source types, with values and all null, on both matrix routes, changing one key at a time (measured at the base commit). No key other than `strategy`, `provider`, `provider_config`, `when` and the declared-casting keys changed a published type. `coherent_with` is not covered by that statement: set alone on a column it is refused, so its effect on a type is not measured. `cardinality_mode` other than `reuse` made the entry refuse `faker` while full-frame published.
11. `global_settings`. All eleven fields of the model (`config/_global_settings.py:114-124`), 13 settings, over six labels (`hash`, `passthrough`, `redact` with `0`, `faker`, `categorical`, `bucket_perturb`), three source types, four shapes and three routes: 2,808 cells compared with the same cell under the default settings. None differed.
12. Repeatability. The four largest groups of section 6.3 (8,136 cells) were run twice, once on a copy of the base tree and once at `4ac1d0efc`, and gave the same token in every cell. The linked group was run twice with the same result.

Ratchet rules, read from `tests/sentry/_ratchet.py`: a key added to a registered baseline fails unless the registry carries an `approved_growth` row for that exact key; a sentry id that is new in the diff is admitted as a first inventory with a review line (`:566-567`). A registered id also needs a `Source` row in `tests/sentry/_baseline_sources.py` (the form at `:775-782`) and an identity row in `tests/sentry/ratchet/_identity.py` (the form at `:110`).

## 5. S0a: the matrix inputs are pinned and the builders moved (built)

Two commits on the work branch.

1. `1b8bad6de` adds `tests/parity/type_roundtrip/test_matrix_inputs_pin.py`. `test_the_matrix_inputs_are_the_pinned_ones` computes one SHA-256 over the source tables (types and cells) of every cell, the sibling cells, each strategy entry and the sorted cell keys, and compares it with a literal.
2. `4ac1d0efc` moves the builders into `tests/parity/type_roundtrip/_cells.py` (304 lines): the cell data, `_source_types`, `_variant`, `_strategies`, `_holds_dictionary`, `_expected`, `Cell`, `_run`, `_execute`, `_cells_match`, `_observe`, `_cells` and the error-text helpers. The matrix module (142 lines) keeps the drift rule, the fixture and the four tests. The pin literal and the drift baseline are unchanged across the move.

What the pin was for: the matrix stays green when a source cell changes, so it could not prove the move kept its inputs. Measured before the move: with one source cell changed (`734911` to `734910`), the four matrix tests pass and the pin test fails.

Decided: the pin is not kept. Its job, proving the move, is done, and it would fail on every change to a catalogue example option. S0b's first commit deletes `tests/parity/type_roundtrip/test_matrix_inputs_pin.py` and nothing else.

## 6. S0b: the census of published types

This section is enough to build S0b. It adds tests and data only.

### 6.1 Files and commits

Commit 1 deletes `tests/parity/type_roundtrip/test_matrix_inputs_pin.py` (section 5).

Commit 2 creates:

| File | Content |
|---|---|
| `tests/parity/type_roundtrip/_census.py` | the eight groups: label builders, sources, routes and one executor per kind of run (section 6.4) |
| `tests/parity/type_roundtrip/test_output_type_census.py` | one module-scoped fixture parametrized by group, and the tests AT-C1 to AT-C4 |
| `tests/sentry/baselines/output-type-census.json` | the shape-dependent rows (first inventory: 823 keys without the companion) |
| `tests/parity/type_roundtrip/uniform_rows.json` | every other row (1,473 without the companion) |
| rows in `scripts/dev/sentry_registry.toml`, `tests/sentry/_baseline_sources.py`, `tests/sentry/ratchet/_identity.py` | section 6.6 |

`_cells.py` is imported and not edited. No file under `src/` changes.

### 6.2 Rows, tokens and the two files

- A row is `<group>|<label>|<source>|<route>`. Each row has four cells: `nonull`, `null` (one null among the values), `allnull`, `empty` (zero rows).
- A cell's token is the matrix's token without the `!values` suffix (the census pins types; the matrix pins values): the Arrow type, `chunks:<types>`, `refused:<code>`, `error:<class>`. A `lane` cell whose run did not report `chunked_route` in its quality metrics carries the suffix `@full-frame`; the suffix is recorded and is ignored when tokens are compared for equality between shapes. A linked cell's token is `<parent key type>><child key type>`; it records types only, not which route `auto` took. A `joint_mask` cell's token is the three target types joined by `/` and the key column's type. A transform cell's token is the masked column's type, and the derived column's type for `derive`.
- A row is shape-dependent when its four tokens are not all equal or any of them is a `chunks:` token.
- Shape-dependent rows are the keys of `tests/sentry/baselines/output-type-census.json`, each with the reason `nonull=<token>; null=<token>; allnull=<token>; empty=<token>; retired by OUTPUT-SCHEMA`. The test compares the reason text for equality, so a changed token fails.
- Every other row is a line of `tests/parity/type_roundtrip/uniform_rows.json`: row key to its one token (to its four tokens when they differ only by the `@full-frame` suffix). The test compares the group's whole mapping for equality.
- A row that stops being shape-dependent leaves the baseline and appears in `uniform_rows.json` in the same change. A row that becomes shape-dependent is baseline growth and needs an `approved_growth` row.

Why two files: the registered baseline is a list that should reach zero, and the ratchet holds it to shrinking. Rows that are already the same in every shape are pins, and in a registered baseline every new census label would need one `approved_growth` row per row. Why a new sentry id and not new keys in `type-roundtrip-drift.json`: that id is registered, so each added key would need its own `approved_growth` row; a new id is one first inventory.

Environments. The census does what the matrix does (section 4.5): it forces `auto_chunk=False` and `RunTuning(probe_routing=False)` on its `full` route, patches `_resident_fit.kill_ceiling`, calls `run_mask_chunked` directly for `chunked` and `entry`, and never removes or requires the companion. It differs in one way, because its promise is per cell: where the companion changes a token, both are recorded.

- The first inventory is taken in the sharded regression gate (no companion). That is the lane every pull request runs.
- Before merge, `core-companion-wide` is dispatched on the S0b head. For each row whose four tokens differ there, the reason (or the `uniform_rows.json` value) gains a second set: `...; with companion: nonull=<token>; null=<token>; allnull=<token>; empty=<token>`. A row with two sets is always a baseline row.
- The test compares the observed tokens with the `with companion` set when `support.COMPANION_PRESENT` is true and the row has one, and with the first set otherwise. No row is skipped in either lane.
- If the companion job cannot be dispatched on the branch, S0b stops and reports; it is not merged on the default lane's evidence alone.

The census runs the matrix's existing check on error text (`_leaked`) over every cell whose run raised.

### 6.3 Groups, labels, sources and routes

| Group | Labels | Sources | Routes | Rows | Shape-dependent rows (measured, no companion) | Fixture setup time (measured, `-n 4 --dist loadfile`) |
|---|---|---|---|---|---|---|
| `matrix` | the 29 matrix labels (`_strategies()`) | the 21 source types | `full`, `chunked` | 1,218 | 407 | about 130 to 147 s |
| `variant` | 6 | the 21 source types | `full`, `chunked` | 252 | 78 | about 17 s |
| `gated` | 10 | the 21 source types | `full`, `chunked` | 420 | 178 | about 50 s |
| `provider` | 36 | `c_str`, `c_i64_null` | `full`, `chunked` | 144 | 36 | about 135 to 156 s |
| `declared` | 8 | a text column of 40 rows | `full`, `lane` | 16 | 6 | 1 s |
| `linked` | 9 | key types `int64`, `string`, `date32`, 40 rows | `full_frame`, `sequential`, `out_of_core`, `auto` | 108 | 90 | about 51 s |
| `joint_mask` | 2 | target sources `string`, `int64`, 40 rows | `full`, `lane`, `entry` | 12 | 8 | 1 s |
| `transform` | 21 | `string`, `int64`, 40 rows | `full`, `lane`, `entry` | 126 | 20 | about 5 s |
| Total | 121 | | | 2,296 | 823 | folder wall: about 393 to 416 s |

The 9,184 cells include 2,436 cells with values for the 29 matrix labels. The census runs them itself: under `--dist loadfile` and file-level shards a fixture is per worker and per file, so the census file cannot reuse the matrix file's run. The `matrix` fixture time above includes them and the two degenerate shapes.

Exact labels:

- `matrix`: every key of `_strategies()` in `_cells.py`: the 25 catalogue strategies and `redact['X']`, `redact[0]`, `redact[1.5]`, `redact[True]`.
- `variant`: `categorical[int]` (categories `[1, 2, 3]`), `categorical[float]` (`[1.5, 2.5, 3.5]`), `faker[uuid]` (`provider: uuid`), `redact[default]` (empty `provider_config`), `text_redact[default]` (empty `provider_config`), `bucketize[lower]` (`format: lower`). Each is the matrix entry of its strategy with that one change.
- `gated`: `hash@when`, `redact['X']@when`, `redact[0]@when`, `faker@when`, `passthrough@when`, `categorical@when`, `text_redact@when`, `date_shift@when`, `truncate@when`, `bucket_perturb@when`: the matrix entry plus `when: "o > 734932"`, true for the second chunk only.
- `provider`: `faker[<provider>]` for every name of `get_default_registry().known_providers()` (36 today): the matrix `faker` entry with `provider` replaced.
- `declared`: `passthrough+integer`, `hash+integer`, `top_code+integer`, `bucketize[lower]+integer`, `passthrough+date`, `hash+date`, `passthrough+integer+zero-pad`, `bucketize[lower]+integer+zero-pad`. `integer` is `logical_type: integer` with `parse_format: {id: integer/ascii/v1, signed: true, bit_width: 64}`; `date` is `logical_type: date` with `parse_format: {id: date/iso8601/v1}`; `zero-pad` adds `output_format: {id: integer/zero-pad/v1, width: 8, width_unit: code_points, pad: "0", align: right, signed: true, bit_width: 64}`. Strategy options: `hash` with a namespace; `top_code` with `cap: 20`, `over_label: "20+"`; `bucketize` with `width: 10`, `format: lower`. The source is 40 text cells: `"1"` to `"40"` for integer labels, ISO dates for date labels.
- `linked` (parent key strategy `>` child FK strategy): `hash>passthrough`, `passthrough>hash`, `hash>redact[0]`, `hash>redact['X']`, `hash>hash`, `hash>truncate`, `passthrough>passthrough`, `passthrough>redact[0]`, `redact[0]>passthrough`. Parent table: `id` (the key) and one passthrough text column. Child table: one passthrough text column and `parent_id` with the same cells as `id`. One `relationships` entry (parent `id`, child `parent_id`, `orphan_policy: preserve`, namespace `ns`); `hash` uses that namespace; `truncate` uses `length: 3`.
- `joint_mask`: `joint_mask` (key column `c` is `passthrough`) and `joint_mask+hash(c)` (key column is `hash`). Targets `zip`, `city`, `state`, each `strategy: joint_mask` with `provider_config: {columns: [zip, city, state], reference: us_zip5_city_state, key_by: c}`; the key column is text; the three targets have the row's source type.
- `transform` (op `+` strategy): the ops `derive` (`column: m`, `expression: "o * 2"`, with `m` declared `passthrough`), `filter` (`o >= 5`), `filter-none` (`o < 0`), `sort` (by `o`, descending), `limit` (`n: 20`), `limit0` (`n: 0`), `dedupe` (`columns: [k]`), each with `hash`, `passthrough` and `redact[0]` on column `c`. Siblings: `k` (text, five distinct values) and `o` (`int64`, the row index).

Not in the census, with the reason: `global_settings` keys and the other column keys (measured to change no type, section 4.6 items 10 and 11); `coherent_with` (not measured: set alone on a column it is refused; listed with the composite keys as not censused); the generate-only table keys `generate_columns`, `row_count` and `unique_together` (not censused; AT-C3 keeps every list of keys closed); `drop_column` (not measured); the chunked lane for linked jobs (no linked run took it); generate tables; composite groups; a linked job with transforms.

### 6.4 Executors

| Route name | How the cell runs |
|---|---|
| `full` | `support.run_full_frame(cfg, table, key_provider=key_provider(), tuning=RunTuning(probe_routing=False))`, as `_cells._execute` |
| `chunked`, `entry` | `run_mask_chunked(cfg, slices, table=..., engine_version=..., key_provider=key_provider())`; slices of two rows for the 4-row matrix tables (`_cells._execute`), of 16 rows for the 40-row tables |
| `lane` | `support.run_default(cfg, table, key_provider=key_provider(), tuning=RunTuning(probe_routing=False))`: `run_pipeline` with `auto_chunk_threshold_rows=10`, `chunk_size_rows=16` |
| `full_frame`, `sequential`, `out_of_core` (linked) | `run_pipeline(cfg, {"parent": ..., "child": ...}, engine_version=..., key_provider=key_provider(), execution_mode=<name>)`, with `auto_chunk=False` for the first two |
| `auto` (linked) | the same call with no `execution_mode` |

Every group's fixture patches `_resident_fit.kill_ceiling` to return `None`, as the matrix fixture does. Sources are written with `support.write_source` and configs built with `support.make_cfg` (single table) or as a literal two-table config (linked). The `matrix`, `variant`, `gated` and `provider` groups build their four shapes from `_source_types()`: `_variant(arr, False)`, `_variant(arr, True)`, four nulls of the source type (for the dictionary source, a dictionary-encoded all-null text array), and `arr.slice(0, 0)`, with the sibling columns of `SIBLING_CELLS` cut to the same length.

### 6.5 Acceptance tests

`tests/parity/type_roundtrip/test_output_type_census.py`. The fixture `group_rows` is module-scoped and parametrized over the eight groups; it runs one group's cells and returns its rows. AT-C1, AT-C2 and AT-C4 take it, so each runs once per group and no test pays for more than one group's setup. AT-C3 runs no cell.

| Id | Test | Asserts | Mutation that must turn it red |
|---|---|---|---|
| AT-C1 | `test_every_shape_dependent_row_is_listed_with_its_exact_tokens[group]` | the group's shape-dependent rows are exactly the baseline's keys for that group, and each reason equals the row's tokens for this environment (section 6.2) | Pass `schema=` with `string` fields to the `from_pandas` call at `_source_types.py:414` for `hash` columns: the listed full-frame `hash` rows become uniform and fail as stale. Delete one baseline entry: an unlisted row. Edit one token in one reason. |
| AT-C2 | `test_every_other_row_has_its_pinned_token[group]` | the group's remaining rows equal the group's part of `uniform_rows.json`, key for key and token for token | Make `category_output_type` (`contracts/value_keyed.py:528`) return `string` for integer labels: the `categorical[int]` rows change. Delete one line of the file. |
| AT-C3 | `test_the_census_covers_what_it_lists` | the keys of the two files together are exactly the product of each group's labels, sources and routes, and no key is in both; the `matrix` labels are a superset of `SCALAR_HANDLERS`; the `provider` labels are exactly the default registry's providers; every `gated` entry has a non-blank `when`; every `linked` config has one `relationships` entry; the `transform` ops plus the named exclusion `drop_column` are exactly the ops of the transform model; every field of the column model, the table model and the global-settings model is either read by a census group or in one of the test's named lists: keys measured to change no type, composite column keys, and generate-table keys | Drop the `empty` shape from a reason. Remove `when` from the gated entries. Register a provider in the default registry. Add a field to the global-settings model. |
| AT-C4 | `test_no_sibling_value_reaches_an_error_of_a_census_cell[group]` | no canary of the source or sibling columns on any rendered error surface of the group's cells | Chain a cause carrying a sibling cell value to one refusal raised for an all-null column (the refusal type drops values placed in its message). |
| AT-C5 | the registry and ratchet tests on the committed S0b head | `tests/sentry/ratchet/` and `tests/sentry/test_baseline_registry.py` pass; a case of `test_source_matches_its_registered_baseline` for another sentry may be excused only if it is red on the merge base in the same environment with the same missing keys; `scripts/dev/ratchet_check.py` prints `output-type-census: first inventory, <n> key(s), review required` and no finding (`<n>` is 823 plus the rows that gained a `with companion` set) | Remove the `Source` row: `test_registry_has_no_source_less_sentry` fails. Remove the identity row: `test_the_identity_table_covers_the_registry_exactly` fails. |

What this is: a census. It pins today's tokens for an enumerated list of inputs. It does not prove any token is right, and it says nothing about inputs outside the list. AT-C3's last clause makes the list of config keys closed: a new key fails the test until it is given a census label or added to a named list. The list of keys measured to change no type is a record of one-time measurements (section 4.6 items 10 and 11), not something the suite re-measures. The composite and generate-table lists name keys that are not censused. AT-C4 has two limits: the integer source values of the `declared` group are not searched for, because they cannot be told from counts, and log records emitted during a refused run are not scanned.

### 6.6 Registry rows

- `scripts/dev/sentry_registry.toml`: one `[[sentry]]` row, `id = "output-type-census"`, `baseline = "tests/sentry/baselines/output-type-census.json"`, no `approved_growth`.
- `tests/sentry/_baseline_sources.py`: one `Source` row of the same form as `type-roundtrip-drift` (`:775-782`), reading the baseline's `entries`.
- `tests/sentry/ratchet/_identity.py`: `"output-type-census": "a census row id, not a site"` beside the `type-roundtrip-drift` row (`:110`).
- The baseline file has `sentry_id`, `created_in: "OUTPUT-SCHEMA-S0b"` and `entries`, as `type-roundtrip-drift.json`.

Measured on a copy of the base tree with a stand-in baseline under another id: the ratchet admits a new id with the first-inventory line, and each of the `Source` row and the identity row is required (the two tests named in AT-C5 fail without them).

### 6.7 Size, run time and stop marks

| Part | Hand-written lines | Generated |
|---|---|---|
| `_census.py` | 462 | |
| `test_output_type_census.py` | 174 | |
| registry, `Source` and identity rows | 14 | |
| `output-type-census.json` | | 823 keys |
| `uniform_rows.json` | | 1,473 lines |

The hand-written total is 650 lines, which is the stop mark below.

Run time. Measured with the built test module under `-n 4 --dist loadfile`: the group setup times of section 6.3, and about 393 to 416 seconds wall for the folder. In CI the census file is one file on one worker, so it adds its group setup time to the one shard that owns it in the regression gate, and again in `core-companion-wide`. It was not measured in CI or with the companion.

The 300-second limit. Fixture setup counts toward the first test that uses the fixture, so one fixture for the whole census would exceed it. With one fixture per group the two largest setups are `matrix` at about 130 to 147 seconds and `provider` at about 135 to 156 seconds, about half the limit on the measuring machine (the upper `provider` figure is slightly over half). A worker about 1.5 times slower passes the 200 second split trigger. No `timeout` mark is planned. If a group's first test passes 200 seconds in CI, split that group's fixture in two (`matrix` by route, `provider` by source column) before considering a mark.

Stop marks. Stop and report, before adding a marker or dropping a label, if any of these holds:

- the hand-written total passes 650 lines;
- the first full run without the companion gives a count other than 823 shape-dependent rows and the difference is not explained by commits merged since `4ac1d0efc`;
- two runs on the same tree and environment differ in any token;
- a group's first test passes 200 seconds in CI after its fixture was split;
- the companion job cannot be dispatched on the branch;
- AT-C4 finds a value on an error surface. That is never listed in a baseline.

### 6.8 Failure modes

| Failure | What happens |
|---|---|
| A cell with values is refused and its degenerate cell is published, or the reverse | The row is shape-dependent and is listed with all four tokens. |
| A token changes because of unrelated work | AT-C1 or AT-C2 fails and names the row. The change either restores the token or updates the file in the same commit, where review sees it. |
| A new strategy, provider, transform op or config key is added | AT-C3 fails until it has a label or a named placement. A new catalogue strategy also adds `matrix` rows, which the same change lists. |
| A catalogue example option changes | The `matrix` rows may change token; the change updates the files. Nothing else pins the example options once the S0a pin is deleted. |
| A row becomes shape-dependent | The ratchet reports baseline growth; it needs an `approved_growth` row with a decision. |
| The companion gives a different token | The row carries a `with companion` set (section 6.2). It is recorded, never skipped. |

### 6.9 S0c: what the census holds now (built)

Sections 6.1 to 6.8 describe S0b as it was built. S0c adds to it; no file under `src/` changes.

- A token names every published column: the masked columns as in 6.2, then ` + <column>=<type> & ...` for the others (`<table>.<column>` in `linked`). The S0b part of every token is unchanged and no row moved between the two files.
- `_census_groups.py` holds the group registry and the three new groups; `_census.py` keeps the S0b groups and executors.
- `linked` also has five labels `<pair>+<payload>` that mask the non-key text column of both tables: `hash`, `truncate` and `redact[0]` beside `hash>passthrough`, `hash` and `redact[0]` beside `passthrough>passthrough`. The payload takes the row's shape.
- `declared` has a third route, `entry`.
- `several` (new): ten one-table jobs with two or three masked columns of one source type (`string`, `int64`, `date32`, 40 rows) on `full`, `lane` and `entry`.
- `allnull-chunk` and `norows-chunk` (new): every `matrix` label and source type on the directly called chunked entry, as the matrix's two chunks of two rows plus an all-null chunk of two rows, or a chunk of no rows. The three cells of a row are the odd chunk first, middle and last (`first`, `middle`, `last`), not the four shapes.

| Group | Rows | Shape-dependent rows (no companion) | Cells | Fixture setup, the census file alone |
|---|---|---|---|---|
| `matrix` | 1,218 | 407 | 4,872 | 120 s |
| `variant` | 252 | 78 | 1,008 | 14 s |
| `gated` | 420 | 178 | 1,680 | 44 s |
| `provider` | 144 | 36 | 576 | 114 s |
| `declared` | 24 | 7 | 96 | 1 s |
| `linked` | 168 | 142 | 672 | 70 s |
| `joint_mask` | 12 | 8 | 48 | 1 s |
| `transform` | 126 | 20 | 504 | 4 s |
| `several` | 90 | 54 | 360 | 18 s |
| `allnull-chunk` | 609 | 31 | 1,827 | 43 s |
| `norows-chunk` | 609 | 54 | 1,827 | 42 s |
| Total | 3,672 | 1,015 | 13,470 | |

What the new cells show:

- Every `passthrough` sibling of a one-table job publishes its source type in every cell. Every masked column of a `several` job that publishes on `full` has the type the same label publishes alone on the matching `matrix` or `gated` source.
- A chunk with no values is typed `null` for `top_code`, `bucketize`, `fpe` and, on 15 source types, `faker`; `categorical` and `truncate` refuse it over the five integer types (`null_bearing_int_unsupported`), as they refuse one null.
- A chunk with no rows is typed `null` for `top_code` and `bucketize`; `double` for `fpe`, for `faker` on 15 source types, for `windowed_date` on all 21, and for `date_shift` over `date32` and `date64`.
- In linked jobs with a masked payload, `out_of_core` (and `auto`, where it takes that route) types an all-null or zero-row payload differently from `full_frame` and `sequential`: `string` for `hash` and `truncate` where those publish `null` or `double`, and `null` for `redact[0]` where those publish `int64`.

The declaration is compared with these rows by the same test module: 865 of 2,361 jobs answered, no answered column published with another type on any cell with values, 93 refused cells. All-null and zero-row cells of answered rows: 1,169 conform, 512 drift, 63 refused. The jobs of the two chunk groups are the `matrix` jobs, so they are not asked again on the source-type, entry and job-shape axes; the `several` jobs, whose columns are single-column entries, are not asked on the source-type and entry axes.

## 7. Declaration: the design

Line numbers in this section are at commit `1326deb0d`, the head with the census built.

### 7.1 What the declaration is, and what it promises

One function in a new private sub-package `decoy_engine.plan._output_type`, module `_mask.py`:

```python
@dataclass(frozen=True)
class Undeclared:
    reason: str

def mask_output_types(
    config: Mapping[str, Any],
    source_schemas: Mapping[str, pa.Schema],
) -> dict[tuple[str, str], pa.DataType | Undeclared]: ...

MEASURED_SOURCE_TYPES: tuple[pa.DataType, ...]
RULED_STRATEGIES: frozenset[str]
```

`config` is the validated pipeline config: `tables` (each with its column entries and `transforms`) and `relationships`. `source_schemas` holds each mask table's physical Arrow schema, before any declared cast. The result has one key per configured column of every mask table.

Promises:

1. **What a type means.** If the job is admitted and the column is published, a column with values has this type on every route the census runs for that job shape, and in every chunk the directly called chunked entry (`run_mask_chunked`) yields, a chunk with no values or no rows included. The `allnull-chunk` and `norows-chunk` groups hold that: every answered label keeps its type or refuses the chunk (6.9). It is not yet what a route writes for an all-null or zero-row column; that is S3.
2. **Declared-contract columns.** A `passthrough` column with a declared contract and no output format is `Undeclared`. The full-frame route and the lane publish the contract's cast type; `run_mask_chunked` called directly does not apply the contract and publishes the uncast type. The column stays `Undeclared` until that entry applies the contract. The declared labels that are answered (`hash`, and `passthrough` with a zero-pad output format, all `string`) are `string` on that entry too (the `entry` route of the `declared` group).
3. **An answer is not admission.** A column can be answered in a job every route refuses (an out-of-range option, an orphan under a hashed parent). The function never says a job runs, and no test of S1 reads an answer as "this job is admitted": a refused cell is counted apart, never as agreement.
4. **Undeclared means no claim.** It is not a guess, a default or an error. For an undeclared column S2 keeps the existing answer, S3 leaves today's published type, S5 does not check the column. No slice may default an undeclared column to a type or refuse a job because a column is undeclared.
5. **When a type is given.** Only for a job shape, a column entry and a source type the census measures on at least two routes that agree for a column with values. Everything else is `Undeclared` with the reason. Nothing is declared because it is probably right.
6. **The job shape comes first.** Whether the job has a measured shape is decided before any column rule (7.4). A job outside the two measured shapes has no answered column.
7. **No data.** The function reads no cell, no row count and no route.
8. **One owner per fact.** A fact that already has an owner is read from the owner, never restated (7.3). One exception: the `group_key` rule, whose owner is in the tier above, is written in the module and held to the owner by a test (AT-U6). S2 removes the copy and the test together.
9. **Unknown strategy.** A strategy name with no rule and no named `Undeclared` entry raises `KeyError`, whatever else the job holds: the check runs before every fence.
10. **Dark.** In S1 no module under `src/decoy_engine` outside the sub-package imports it, by statement or by name in a string.
11. **Default provider registry.** The job fence reads the default provider registry to learn what an entry writes. A job run with a caller-supplied registry is outside the claim. A registry parameter is not added: the census runs the default registry only, so an answer for another registry would have no census row.

The name is not `declared_output_types`: generation already has a function of that name for generate tables (`generation/kinds/_output_type.py:105`). S4 joins the two answers on the plan. Text under `src/` does not name the census, which is a test artifact: the module's docstring and reasons say "measured" and "not measured".

### 7.2 Why the input is the validated config and the source schemas

Both candidate inputs were recorded for every census cell: each of the 9,184 cells was run with the census's own executors while every `compile_plan` call was captured (the config it received, the source schemas it received, the plan it returned). The answer was then computed from three inputs and compared: the census builders' raw column entries, the validated config compile received, and a config rebuilt from the compiled plan alone (column seeds, `relationships`, `declared_casting`).

| Finding | Count | Meaning |
|---|---|---|
| A published cell without a compiled plan | 0 | Both inputs exist wherever something is published. 2,656 cells are refused before or at compile and publish nothing. |
| Raw entries and validated config give different answers | 0 of 4,931 cells | Defaults filled by validation do not move an answer. |
| Validated config and plan-only give different answers | 336 cells, all in the `transform` group | The plan has no field for table transforms (`plan/_types.py:303-341`; the config has one, `config/_tables.py:378`). Plan-only gives a type the run does not publish with values in 16 cells (a filter no row passes, `limit` 0), and cannot place the derived column in 48. |
| The last plan compiled in a run does not hold the masked column | 1,597 cells, all on the `chunked` route | `run_mask_chunked` compiles zero to five times per run, some of them for a reduced column set. "The compiled plan" is not one object on that route. |
| Source schemas compile receives for a declared column | physical type on full-frame; physical and cast type across the compiles of one lane run | The schema handed to compile is not consistently before or after the declared cast, so the declaration takes the physical schema and reads the contract itself. |
| Facts only the plan carries | `declared_integer_output` added to `bucketize` options under an integer contract (16 cells); `column_shapes` (268 cells) | No rule the census supports needs either. |

What each census group's rule needs, and where each input carries it:

| Group | The rule needs | In the validated config | In the compiled plan |
|---|---|---|---|
| `matrix`, `variant` | strategy, options with their value kinds, source type | column entry (`config/_tables.py:66-150`) | `ColumnSeed.strategy`, `provider_config` (`plan/_types.py:84`, `:93`); source type in neither, passed beside |
| `provider` | `provider` | column entry | `ColumnSeed.provider` (`:88`) |
| `gated` | whether a gate is present | `when` on the entry | `ColumnSeed.when` (`:112`) |
| `declared` | the contract and the physical type | `logical_type`, `parse_format`, `output_format` on the entry | `Plan.declared_casting` (`:472-491`, `:338`) |
| `linked` | the whole job: its tables, its one relationship, every column entry of both tables | `tables`, `relationships` (`config/_relationships.py:41-53`) | `Plan.relationships` (`:211-232`, `:325`), seeds |
| `joint_mask` | that a column writes other columns | column entries | column seeds |
| `transform` | that a table has transforms | `transforms` on the table (`config/_tables.py:378`) | not carried |

Decision: the validated config plus the physical source schemas. It carries everything a rule needs for all eight groups; the plan carries the same facts for seven and lacks the eighth. Compile holds both arguments when it runs (`plan/_compile.py:126-136`), so the later slice that puts an output schema on the plan (S4) calls this function during compile: the plan becomes the carrier of the answer, not its input.

What neither input carries, and the answer there:

| Not carried | Answer |
|---|---|
| The route | The answer is route-independent by construction: a type is given only where every census route that publishes with values agrees, and at least two do. |
| Row counts and cell values | Not read. The all-null and zero-row types of today are counted as drift (7.5), not declared. |
| The effect of table transforms on rows | `Undeclared` for every column of a job with a transform. |

### 7.3 Facts read from their owners, and the placement that follows

Six single-owner guards forbid a second copy of a fact this function needs: `tests/sentry/defects/test_faker_native_allowlist_total.py` (the list of text-pool providers), `tests/sentry/generation/test_faker_draw_contract_choke_point.py` (computed draw names), `tests/sentry/test_date_shift_window_reader.py` (window keys), `tests/sentry/test_text_option_readers.py` (reads of the free-text option keys by name), `tests/sentry/test_f06_declared_casting.py` (format ids) and `tests/sentry/test_table_kind_classifier.py`. A rule table held as literals in the module fails all six. The design reads each fact from its owner and adds no entry to any of those guards' lists.

| Fact | Owner | Tier | How the function uses it |
|---|---|---|---|
| The columns an entry writes | `column_access` (`plan/column_access/_declarations.py:402`) | plan | imported; the job fence |
| The `text_redact` and `text_mask` option keys, and the accepted `text_redact` value types | `TEXT_REDACT_OPTION_KEYS`, `TEXT_MASK_OPTION_KEYS`, `text_redact_option_finding` (`transforms/text_options`) | plan | imported; the module spells neither `token` nor `label_token`. The owner does not check the `text_mask` token's type, so the rule asks only that the value under the owner's first key is text |
| The declared contract and its format classes | `build_contract`, `CONTRACT_FIELDS` (`contracts/declared_casting.py:221`, `:230`); `IntegerAscii`, `DateIso`, `IntegerZeroPad` (`contracts/_declared_formats.py:41`, `:121`, `:372`) | contracts | imported |
| The type a contract casts to | `arrow_type` (`declared_casting/_boundary.py:84`) | plan | imported |
| The computed Faker draws and their families | `faker_draw_contract`, `FAMILY_UUID`, `FAMILY_CHOICE` (`providers_v2/_faker_draw_contracts.py:93`, `:32-34`) | plan | imported |
| The date-shift window keys | `WINDOW_BOUND_KEYS` (`transforms/date_shift.py:38`) | plan | imported |
| An ungated `group_key` column is `string` | `group_key_pinned_columns` (`execution/native/_chunked_schema_rule.py:274-284`) | execution | cannot be imported from the plan tier; the rule is written in the module and a test holds every answered column inside the owner's set (AT-U6, promise 8) |
| The value type of a pool provider | no owner. The list of providers whose pool holds text is the native operator's admission list (`execution/_operator_registry.py:244`) | execution | `Undeclared` |
| The type `windowed_date` writes | no owner. One code comment says string (`execution/_chunked_group_key.py:177`); no function or rule states it | | `Undeclared` |

A strategy is answered from the census alone only where the answer is the source type or follows from an option's value kind. `group_key` and `windowed_date` write a fixed type whatever the source; the first has a stated rule outside the census and is answered, the second has none and is `Undeclared` although both census routes agree.

Placement. The owners sit at the `contracts` row and the `plan` row of the tier contract (`.importlinter:19-27`), so the module sits at the `plan` row. Three more guards shape where and how:

- `plan/` is a frozen over-size package (`tests/sentry/layout/test_package_fanout.py:40`: 30 modules, may only shrink), so the module goes in a new sub-package, and the same guard requires the sub-package to be named in the "Where Things Go" section of `CODEMAP.md`.
- A sub-package with a public name is counted as public surface (`tests/sentry/release/test_public_census.py`). The declaration is not public, so the sub-package is `plan/_output_type/`; its `__init__.py` holds a docstring only.
- Inside `plan`, no module may test an Arrow type for a date, timestamp or decimal family; that is a shape decision owned by `contracts/column_shape.py` (`tests/sentry/test_column_shape_classifier.py`). The `hash` and `date_shift` rules therefore name exact source types and compare for equality. The choice-draw rule uses a string family test; it is exact only because the measured-type check (rule 4) runs first, so the family test never sees a type outside the 20.

### 7.4 The rules

In this order. The first match decides.

0. Any entry names a strategy with no rule: `KeyError`.

Job fences. If one matches, every column of the job is `Undeclared`:

1. A table of the job has `transforms`.
2. An entry of the job writes a column other than its own, or cannot name what it writes (`column_access`): a `joint_mask` group, a composite provider, `nested`.
3. The job is neither of the two measured shapes:
   - **one table**: exactly one mask table and no relationship (a generate table beside it makes two tables);
   - **one link**: exactly one relationship with one child, a single-column key on each side, `orphan_policy: preserve`, parent table distinct from child table, and no table in the job besides those two.

A job of a measured shape in which a table has no source schema is `Undeclared` in every column, and so is a link whose key column is not configured. A column missing from its table's schema raises `KeyError`.

Columns of a one-link job:

- Every column that is not one of the two key columns must be a `passthrough` with no option, gate or contract; if one is not, both keys are `Undeclared`. Those columns are themselves `Undeclared` (the census records them since S0c; no rule reads that).
- The parent key answers its own rule when its strategy is `hash` or `passthrough` with no options, no gate and no contract, both keys have the same source type and it is `int64`, `string` or `date32`, the child entry has no gate and no contract, and the (parent strategy, child strategy) pair is one the census runs (`hash` with `passthrough`, `hash`, `truncate`, `redact` with an integer or a text literal; `passthrough` with `passthrough`, `hash`, `redact` with an integer literal). Otherwise both keys are `Undeclared`.
- The child key takes the parent key's answer.

Columns of a one-table job, each by its own entry:

4. The source type is not one of `MEASURED_SOURCE_TYPES` (the 20 distinct types of the census catalogue, compared for equality): `Undeclared`.
5. A column key the census does not vary is set (`cardinality_mode`, `scale`, `coherent_with`, `backend_type`, `backend_version`, `pool_size`, `vault`, `allow_collisions`, `dtype`, `sentinel_to_null`, an `error_policy` other than `fail`): `Undeclared`.
6. The column has a gate: `passthrough` with no options and no contract answers the source type; anything else is `Undeclared`.
7. The column has a declared contract: only over a `string` source and only for the three contract shapes the census runs: an ASCII integer parse that casts to `int64`, an ISO date parse, and the first with a zero-pad output format. `passthrough` with the output format answers `string`; `passthrough` without one is `Undeclared` (promise 2). `hash` without an output format answers `string`. Anything else is `Undeclared`. A strategy that is `Undeclared` for every input (below the table) keeps that reason under a contract or a gate.
8. Otherwise the strategy's rule:

| Strategy | Options accepted | Source types | Declared |
|---|---|---|---|
| `passthrough` | none | all 20 | the source type; `large_string` as `string` |
| `hash` | none | all but `float`, `double`, `timestamp[ns]` (17), each by equality | `string` |
| `truncate` | `length`, `mask_char`; `keep: tail` | all 20 | `string` |
| `redact` | `redact_with` absent or a text, integer (in the `int64` range), finite float or boolean literal | all 20 | `string`, `int64`, `double`, `bool` by literal kind |
| `text_redact` | no options, or a text `token` with `label_token: true` | all 20 | `string` |
| `text_mask` | a text `token`; `unmatched_span_policy: replace_with_token` | `string`, `large_string` | `string` |
| `group_key` | `group_by` | all 20 | `string` (7.3) |
| `categorical` | `categories` of one kind (text, integer, float), `weights` | all 20 | `string`, `int64`, `double` by label kind |
| `date_shift` | the two window keys; `date_format: "%Y-%m-%d"` | `timestamp[ms, tz=UTC]` (`date32` and `date64` are `Undeclared`, below) | the source type |
| `faker`, no options, a computed draw of the uuid family | | all 20 | `string` |
| `faker`, same, a computed draw of the choice family | | `string`, `int64` | `string` |
| `faker`, any other provider (every pool provider; the integer draw) | | | `Undeclared` |

An option key outside the "accepted" column, or an accepted option at another value where the table fixes one, is `Undeclared`. `bucket_perturb`, `windowed_date`, `code_set`, `derived`, `derived_aggregate`, `formula`, `geo_generalize`, `grouped_series`, `shuffle`, `joint_mask`, `nested`, `tokenize`, `top_code`, `bucketize` and `fpe` are `Undeclared` for every input. The last three publish `string` on the census routes, but the directly called chunked entry types a chunk with no values from that chunk (`null`), inside a column whose other chunks are `string`, on every source type: nothing fixes their chunk type, and no owner at the plan tier states one. `date_shift` over `date32` and `date64` is `Undeclared` for the same reason: the census routes publish the date type, and the same entry publishes a zero-row chunk inside such a column as `double`. Over `timestamp[ms, tz=UTC]` every chunk keeps the type, zero-row and all-null chunks included.

How the design answers each input that moved a type in section 4.6:

| Input | Answer |
|---|---|
| Gate | Rule 6. A gated `passthrough` is the source type in all four shapes on both routes (42 rows); every other gated column is `Undeclared` (378 rows). A gate on a parent key leaves both keys `Undeclared`. |
| `faker` provider | The answer comes from the provider's draw contract, not from the strategy name. Two computed families are answered. Every pool provider is `Undeclared` until its value type has an owner. |
| Declared casting | Rule 7 builds the contract with its owner. Three of the eight census labels are answered, all `string`. The two `passthrough` labels that take the cast type are `Undeclared` (promise 2); `top_code` and the two `bucketize` labels are `Undeclared` with their strategy. |
| Relationships | The one-link shape only. The child's own strategy does not set its type. Every other relationship shape is `Undeclared` for the whole job. |
| A sibling that rewrites a column | Fence 2, checked before any key or column rule, for every table of the job. |
| Option value kinds | The literal and label kinds are read; any option outside the table is `Undeclared`. |
| A cell one route publishes | `Undeclared` (`shuffle`, `formula`, `derived`, `geo_generalize`, `text_mask` over non-text, `joint_mask`, every job with a transform, the integer draw). |
| Routes that differ with values | `bucket_perturb` over a typed date is `Undeclared` by name: the two census routes agree, and the out-of-core route, which the census does not run for it, publishes another type. A hashed key the out-of-core route refuses is answered: a refusal publishes nothing, and the three routes that publish agree. |

### 7.5 The evaluation against the census

What a declared type is compared with: for one row (label, source, route), the two cells with values (`nonull`, `null`). A cell that publishes must have exactly the declared type; a `chunks:` token counts as a disagreement; a refused cell publishes nothing and is counted apart (promise 3). The two degenerate cells (`allnull`, `empty`) are not part of the agreement: they are counted as already conforming, as drift (the cells S3 changes), or as refused. A lane cell marked `@full-frame` counts as a full-frame run when routes are counted.

Result at S1a, all 2,296 rows of both files (the counts after S0c are in 6.9; 1,098 jobs, one per pair of label and source; 388 answered; four cells per row):

| Group | Rows | Rows answered | Rows `Undeclared` | With values: agree | With values: refused | With values: disagree | Degenerate: conform | Degenerate: drift | Degenerate: refused |
|---|---|---|---|---|---|---|---|---|---|
| `matrix` | 1,218 | 462 | 756 | 904 | 20 | 0 | 680 | 224 | 20 |
| `variant` | 252 | 210 | 42 | 400 | 20 | 0 | 316 | 84 | 20 |
| `gated` | 420 | 42 | 378 | 84 | 0 | 0 | 84 | 0 | 0 |
| `provider` | 144 | 8 | 136 | 16 | 0 | 0 | 16 | 0 | 0 |
| `declared` | 16 | 6 | 10 | 12 | 0 | 0 | 6 | 6 | 0 |
| `linked` | 108 | 96 | 12 | 172 | 20 | 0 | 12 | 160 | 20 |
| `joint_mask` | 12 | 0 | 12 | 0 | 0 | 0 | 0 | 0 | 0 |
| `transform` | 126 | 0 | 126 | 0 | 0 | 0 | 0 | 0 | 0 |
| Total | 2,296 | 824 | 1,472 | 1,588 | 60 | 0 | 1,114 | 474 | 60 |

- Disagreements: zero. Every answered job is published with values by at least two census routes.
- The 474 drift cells are what S3 has to change for the answered rows; the 60 refused cells with values are 40 where one of the two shapes with values is refused and 20 hashed keys the out-of-core route refuses.
- `Undeclared` rows by reason: gated 336; one route publishes 374 (`matrix`), 4 (the integer draw); a chunk with no values not fixed 130 (`matrix`), 42 (`variant`), 6 (`declared`); a declared `passthrough` without an output format 4; a table has transforms 126; an entry writes other columns 42 (`nested`), 20 (composite providers), 12 (`joint_mask` group); no measured route publishes the source type or the label 42 + 42 (`matrix`); a key masked by `redact` 12 (`linked`); a pool provider 42 (`matrix`) + 112 (`provider`); `windowed_date` 42; a route outside the census publishes another type 84 (`bucket_perturb`, gated and not).
- The unfixed type of a chunk with no values leaves 24 jobs (48 rows: `matrix` 36, `variant` 10, `declared` 2) `Undeclared` although two census routes agree with values: `top_code` 7 jobs, `bucketize` 5 and `bucketize[lower]` 5, `fpe` 4, `date_shift` over `date32` and `date64` 2, and `top_code` over the integer contract 1. The rows of `top_code`, `bucketize` and `fpe` that no route publishes for their source type carry the same reason.
- Jobs left `Undeclared` although two census routes agree with values: 118. They are 55 pool-provider jobs, those 24 jobs, 21 `windowed_date`, 14 gated jobs (text-writing labels over text sources, `redact` with an integer literal over integers, `date_shift` over its three source types, `bucket_perturb`), ungated `bucket_perturb` over the two date types and the two declared `passthrough` labels. All are deliberate.
- The counts in this section are over the token set taken without the native companion. Once a row carries a `with companion` set, AT-D1 holds two sets of literals, one per token set, each named by the lane that produces it.

The fences are tested, not argued. Three sets of questions are asked beside the comparison, and each must come back `Undeclared`:

| Axis | Questions | Answered (must be 0) |
|---|---|---|
| Source type: every census label over the 20 measured types and 10 types outside them | 3,630, of which 389 are answered and each of those is an entry and source type the census runs | 0 outside the census |
| Entry: every answered column again with each unvaried column key set, an unknown option, a gate and an unknown contract; for a one-link job on the parent key and on the child key | 5,384 | 0 (a gate on `passthrough` in a one-table job excepted) |
| Job shape: every one of the 1,098 census jobs with one element added | 6,750 jobs, 35,661 columns | 0 |

The job-shape additions, each applied to every job it fits: another mask table (1,098 jobs); a transform on another table (1,098); a generate table (1,098); a `joint_mask` group on the first table (1,098); a self-reference (1,098); a relationship plus a third table (1,071 one-table jobs); and for the 27 one-link jobs: a `joint_mask` group on the child table, a second child, a second relationship, a gate on the parent key, a masked non-key column, the child key as a `joint_mask` target, the parent key as a `joint_mask` target of a sibling. No column of any of them is answered.

One of these shapes was also run. A one-link job whose parent key is a target of a sibling's `joint_mask` group publishes `string` for both keys on the full-frame, sequential and auto routes for `int64`, `string` and `date32` keys (the out-of-core route refuses). A function that looks at siblings only for non-key columns answers `int64` and `date32` there; with fence 2 ahead of the key rules both keys are `Undeclared`. The mirrored job, a child key that is a `joint_mask` target, is refused by every route for all three key types, and is `Undeclared`.

What the evaluation cannot see: an answer for an input where the census routes agree and something else decides. Answering `bucket_perturb` over dates with the source type, `windowed_date` with `string`, or a declared `passthrough` with its cast type leaves every check above green. Those three are held by their named entries and unit vectors (AT-U1, AT-U7). The chunk type of a chunk with no values or no rows is seen since S0c (6.9): answering `top_code`, `bucketize`, `fpe` or `date_shift` over a date turns AT-D1 red.

Merge gate. The census files were taken without the native companion and hold no second token set. S1a may be built on the work branch. It may not merge until the two census files are on the main branch with the companion job's token sets recorded and AT-D1 is green in the companion lane, reading a row's `with companion` set where one exists. If the companion lane shows a disagreement, the rule becomes `Undeclared`; no token is edited. Merge order: the module imports the text-option rule (`decoy_engine.transforms.text_options`), which is not on the main branch at the plan's base, so S1a cannot merge before the text-option rule is on the main branch.

### 7.6 What the census does not vary

Each is an `Undeclared` condition in the rules above, or needs a census group before a rule may exist.

| Not varied | Today's answer | To lift it |
|---|---|---|
| Any job shape but the two of fence 3: a second table without a relationship, a second child, a second relationship, a self-reference, a chain, a third table beside a link, a composite key, an orphan policy other than `preserve` | `Undeclared`, whole job | a census group for the shape |
| A masked non-key column in a one-link job; non-key columns of a one-link job | `Undeclared`; measured since S0c (6.9) with a `hash`, `truncate` or `redact` payload, where the routes differ for all-null and zero-row columns | a rule for the payload column |
| An entry that writes other columns beside any answered column (`joint_mask`, composite providers, `nested`) | `Undeclared`, whole job | a second publishing route for such a job |
| Table transforms, in any table of the job | `Undeclared`, whole job | a second route that publishes a transformed table |
| Generate tables beside mask tables | `Undeclared`, whole job | S4 joins generation's own answer (`generation/kinds/_output_type.py:105`), after a census group runs the mixed job |
| Combinations of column keys; the keys of rule 5; key types beyond three; key strategies beyond `hash` and `passthrough` | `Undeclared` when set | a census group that sets them |
| `tokenize`; `windowed_date`; pool providers | `Undeclared` | an owner that states the type (7.3) |
| Contract shapes beyond the three; a zero-pad width other than the one the census runs | `Undeclared`; the width is not read | more `declared` labels |
| A chunk with no values or no rows inside a column with values, on the directly called chunked entry | Measured since S0c (6.9). `top_code`, `bucketize`, `fpe`, and `date_shift` over `date32` and `date64`, are `Undeclared`; every answered label keeps its type or refuses the chunk | a chunk type the entry fixes without reading the chunk |
| A declared `passthrough` without an output format | `Undeclared` (promise 2) | the directly called chunked entry applying the contract, and a census route that shows it |
| The directly called chunked entry for the three answered declared labels | `string`; measured since S0c (6.9) | nothing |
| Sibling columns of a one-table job | each is answered by its own entry; fence 2 removes the siblings known to write other columns. Measured since S0c (6.9) for the ten `several` jobs | more `several` labels |
| Columns the config does not name | no key in the result | S4 |
| The native companion | not measured | the merge gate (7.5) |
| Source types outside the 20 | `Undeclared` | more catalogue types |

None of these blocks building S1: the function is dark. The three assumptions S1a was designed on (the answered declared labels on the directly called chunked entry, the chunk type of the answered labels on a chunk with no values or no rows, and sibling independence in a one-table job) are census rows since S0c.

### 7.7 Acceptance tests of S1

No test below asserts that a job runs, and none counts a refused cell as agreement (promise 3).

S1a, `tests/unit/plan/test_mask_output_type.py`:

| Id | Test | Asserts | Mutation that must turn it red |
|---|---|---|---|
| AT-U1 | `test_each_rule_declares_its_type` | one vector per row of the table in 7.4 and one per `Undeclared` condition of rules 4 to 7, with the exact type or reason; `bucket_perturb` over `date32`, `date_shift` over `date32` and `date64`, `windowed_date`, `top_code`, `bucketize` and `fpe` are `Undeclared` | Answer `top_code`, `bucketize` or `fpe` with `string`. Return `pa.binary()` for `hash`. Test `int` before `bool` in the literal map. Answer `bucket_perturb` with the source type. Answer `windowed_date` with `string`. Answer `date_shift` over a date with the source type. Drop the `label_token` value check of `text_redact`. |
| AT-U2 | `test_there_is_one_rule_or_one_named_reason_per_registered_strategy` | `RULED_STRATEGIES == set(SCALAR_HANDLERS)`; an unknown name raises `KeyError` alone, with a gate, over an unmeasured source type and inside a fenced job | Remove `tokenize` from the named list. Move the unknown-name check after the fences. |
| AT-U3 | `test_an_unvaried_key_or_option_declares_nothing` | every answered vector with each key of rule 5, an unknown option, a gate and an unknown contract set in turn is `Undeclared` (a gate on `passthrough` excepted) | Ignore `vault`. Ignore an unknown option of `truncate`. |
| AT-U4 | `test_only_the_two_measured_job_shapes_are_answered` | the eight census pairs over the three key types answer, child from parent; each of these leaves every column `Undeclared`: a composite key, a chain, a second child, a second relationship, a self-reference, a third table, another orphan policy, a gated parent, a gated child, a masked non-key column, a `joint_mask` group in the parent table, in the child table, on the parent key, on the child key, a transform in either table, a second mask table without a relationship, a generate table, and the pairs the census does not run (`passthrough>truncate`, `passthrough>redact[str]`, `passthrough>redact[bool]`, `hash>redact[float]`). Beside it, `test_a_missing_schema_or_key_entry_is_undeclared` and `test_a_one_table_job_without_its_schema_is_undeclared`: a table without a source schema and an unconfigured key column are `Undeclared` with their reasons | Remove the link-pair check. Remove the schema check or the key-entry check. Answer the child from its own entry. Check siblings only for non-key columns. Drop the table count of fence 3. |
| AT-U5 | `test_the_answer_needs_no_data` | the module's own import statements name no `pandas`, no `decoy_engine.execution` and no `decoy_engine.generation` (direct imports only; what those modules import is not in scope); the function has the two parameters of 7.1 | Add `import pandas`. Add a `rows` parameter. |
| AT-U6 | `test_an_answered_group_key_is_pinned_by_the_chunked_schema_rule` | every answered `group_key` vector's column is in `group_key_pinned_columns` of its table (answered is a subset of pinned, not equal: the function also declines for unvaried keys and options); a gated one is in neither. Removed by S2 with the copied rule | Answer a gated `group_key`. On the execution side, make `group_key_pinned_columns` return an empty set. |
| AT-U7 | `test_a_declared_passthrough_without_an_output_format_is_undeclared` | `passthrough` with the integer contract and with the date contract over `string` are `Undeclared`, with the reason; with the zero-pad output format the answer is `string`. This is the line S3 turns green when the directly called chunked entry applies the contract | Answer the contract's cast type. |
| AT-N1 | `test_nothing_outside_the_sub_package_names_the_declaration` (an AST scan of `src/decoy_engine`) | outside `plan/_output_type/`, no import statement and no string constant names the sub-package (this covers `importlib.import_module` and `__import__` with a literal, including a relative or bare `_output_type` in `plan/`); `plan/__init__.py` does not export it | Add the import to `execution/_strategies/__init__.py`. Add `importlib.import_module("decoy_engine.plan._output_type._mask")` to any module. |

S1a, `tests/parity/type_roundtrip/test_declaration_agrees_with_census.py` (no cell is run; it reads the two committed files and builds inputs with `_census.groups()`, `Group.columns`, `linked_config` and `TRANSFORMS`):

| Id | Test | Asserts | Mutation that must turn it red |
|---|---|---|---|
| AT-D1 | `test_no_cell_with_values_differs_from_its_declared_type` | for every one of the 3,672 rows: a published cell with values has the declared type; no `chunks:` token on an answered row; the per-group counts of 7.5 and 6.9 as literals, named as the counts of the token set without the companion, with a second set of literals for the `with companion` tokens once they exist | Declare the uuid draw as `binary`. Answer a gated `hash`. Answer the child from its own entry. Answer a zero-pad contract with `int64`. |
| AT-D2 | `test_an_answered_input_is_published_by_two_agreeing_routes` | every answered job has at least two census routes publishing with values | Answer `shuffle` with the source type. Answer every pool provider with `string`. |
| AT-D3 | `test_no_answer_outside_the_census` | the source-type axis and the entry axis of 7.5, with their counts | Drop the source-type restriction of the choice draw. Remove the measured-type check. Ignore `vault`. |
| AT-D4 | `test_the_drift_cells_are_the_counted_ones` | the degenerate counts of 7.5 (conform, drift, refused) per group, as literals | Change a census token of an all-null cell. |
| AT-D5 | `test_one_added_element_leaves_no_column_answered` | the job-shape axis of 7.5: each addition to each census job it fits, every column `Undeclared`; the counts 7,110 and 37,440 | Turn off fence 2, the table count, the one-relationship check, the distinct-tables check, the bare non-key check or the parent-gate check, one at a time. Fence 1 cannot turn this test red, because every addition also meets another fence; AT-D1 to AT-D4 and AT-U4 hold it. |

S1b:

| Id | Test | Asserts | Mutation that must turn it red |
|---|---|---|---|
| AT-M1 | the existing matrix tests, with `_expected` reading the declaration | the drift baseline equals the matrix's findings; `git diff --stat` on the baseline shows deletions and the ten rewritten reasons only | Declare `group_key` as `int64`: 76 cells become unlisted drifts. |
| AT-M2 | `test_a_baseline_key_on_a_declared_cell_is_a_refusal` | the twenty named keys, and that each reads `observed refused:` | Narrow the `truncate` rule to text sources. |

What these are: AT-U1 to AT-U7 are enumerated vectors, the written rule. AT-D1 to AT-D5 are the evaluation kept as a test: they prove the declaration matches every census row it answers, and that one step away from a census job, in source type, entry or job shape, it answers nothing. They prove nothing about inputs further away, which the fences answer `Undeclared`, and nothing about the three cases named at the end of 7.5. AT-N1 is the dark guarantee and is removed by S2.

### 7.8 S1a: what is built

Files added:

| File | Content |
|---|---|
| `src/decoy_engine/plan/_output_type/__init__.py` | a docstring only |
| `src/decoy_engine/plan/_output_type/_mask.py` | `Undeclared`, `mask_output_types`, `MEASURED_SOURCE_TYPES`, `RULED_STRATEGIES`; the rules of 7.4 in that order; the docstring carries the `Pattern:` line `declared return type (Apache DataFusion ScalarUDFImpl::return_type, Apache-2.0; Dask DataFrame meta, BSD-3-Clause)` |
| `tests/unit/plan/test_mask_output_type.py` | AT-U1 to AT-U7, AT-N1 |
| `tests/parity/type_roundtrip/test_declaration_agrees_with_census.py` | AT-D1 to AT-D5 |
| `changelog.d/output-schema-s1a.md` | one `### Added` block: the module states the type a masked column is published with from the config and the source schemas; it is internal by path, nothing calls it, no behavior changes |

Files edited: `docs/methodology-registry.yaml` (one entry, `pattern: declared return type`); `CODEMAP.md` (the sub-package named in the "Plan compile and checks" row of "Where Things Go", and a module row); `src/decoy_engine/_MAP.md`.

Names: nothing is exported from `decoy_engine.plan` or from the package root. The four names above are importable only by the module path. No reason code, no config key and no public signature changes.

The module imports: `pyarrow`; `column_access` from `decoy_engine.plan.column_access`; `get_default_registry` from `decoy_engine.providers_v2`; `faker_draw_contract`, `FAMILY_UUID`, `FAMILY_CHOICE` from `decoy_engine.providers_v2._faker_draw_contracts`; `build_contract`, `CONTRACT_FIELDS`, `DeclaredCastContractError` from `decoy_engine.contracts.declared_casting`; `IntegerAscii`, `DateIso`, `IntegerZeroPad` from `decoy_engine.contracts._declared_formats`; `arrow_type` from `decoy_engine.declared_casting`; `WINDOW_BOUND_KEYS` from `decoy_engine.transforms.date_shift`; `TEXT_REDACT_OPTION_KEYS`, `TEXT_MASK_OPTION_KEYS`, `text_redact_option_finding` from `decoy_engine.transforms.text_options`. Nothing from `execution`, `generation` or `pandas`.

Behavior: the eleven promises of 7.1 and the rules of 7.4. Reasons are short fixed strings that say "measured" and "not measured"; no text under `src/` names the census.

Done when: AT-U1 to AT-U7, AT-N1 and AT-D1 to AT-D5 pass with the literals of 7.5; each listed mutation was applied once and seen red; the checks of "Baselines and sentries moved" in section 8 pass; the module is under its stop mark of 470 lines (section 8 also states the hand-written total). Merge is gated as 7.5 says.

## 8. Slices

| Slice | What | Risk | Contract bucket | State |
|---|---|---|---|---|
| S0a (engine) | Pin the matrix inputs; move the builders to `_cells.py` | R1 | tests only | built: `1b8bad6de`, `4ac1d0efc` |
| S0b (engine) | Delete the S0a pin test; the census of section 6: one baseline, one data file, three registry rows | R1 | tests only | built; held until 1.0.0 |
| S1a (engine) | `plan/_output_type/_mask.py` as 7.1 to 7.4, dark; its unit tests; the census agreement test; the no-importer test; methodology-registry entry; `CODEMAP.md` rows and the `_MAP.md` row; a changelog fragment. Section 7.8 is the build sheet | R2 | no visible change, no public name; the fragment says so | built on the work branch, not merged: cannot merge before the text-option rule (`decoy_engine.transforms.text_options`) is on the main branch; merge is also gated on the census files being on the main branch with the companion token sets and AT-D1 green in the companion lane (7.5) |
| S1b (engine) | The matrix's `_expected` reads the declaration; `type-roundtrip-drift.json` shrinks | R1 | tests only | needs S1a merged |
| S0c (engine) | Census extensions of 7.6: every column's type in the token; a group of one-table jobs with several masked columns; a masked payload column in the `linked` group; a shape with a chunk with no values or no rows inside a column with values (an all-null chunk and a zero-row chunk), run on the directly called chunked entry; the directly called chunked entry as a route of the `declared` group | R1 | tests only | built; independent of S1 |
| S2 (engine) | The existing answers A1 to A6 read the declaration where it answers and keep their own answer where it is `Undeclared`; the tables that become unread are deleted, with the copied `group_key` rule and AT-U6, and AT-N1 | R2 | no visible change | blocked by S1a; by other in-flight work on the handler files; by 1.0.0 (it touches route files) |
| S3 (engine) | The assemblers write the declared schema for answered columns, so their all-null, zero-row and all-failed columns leave with it; an undeclared column leaves as today | R2 | contract 4.7 class B | blocked by S2; an engine release |
| S4 (engine) | One output schema per table on the compiled plan, computed by the declaration during compile; generation's own answer joined in | R2 | minor | blocked by S3 |
| S5 (engine) | The check before delivery for answered columns, with one coded, value-free refusal; an undeclared column is not checked | R2 | a new refusal | blocked by S4 |
| S6 (CLI) | The CLI writer reads the compiled schema | R2 | patch or minor | blocked by an engine release with S4 and the CLI minimum pin |

To be planned, not a slice yet: a stated value type for pool providers, so that 55 jobs can be answered. It needs a decision on where the fact lives (the provider capability row, or elsewhere at the `providers_v2` tier) and on its contract bucket. The same applies to `windowed_date`: a stated rule first, then the answer.

S2 to S6 are bound by promise 4 of 7.1.

S0a, S0b and S1a are held on the work branch until 1.0.0 is out. Rebase: if the pin test fails when S0a alone is rebased, the matrix inputs changed on main; S0b's first commit deletes the test, so nothing is re-pinned. Regenerate both census files from the rebased tree in both environments; the id is still new in the diff, so it is still a first inventory. Then rerun AT-D1 to AT-D5: a census token that moved under an answered row is a finding, and the rule becomes `Undeclared` unless the cause is named. `scripts/dev/sentry_registry.toml` is also edited by other work in flight; the conflict is one row, keep both sides.

Size and stop marks. S1a: the module is about 415 lines as designed (limit 600 without a size-census entry); stop past 470. Unit tests about 260, agreement test about 240, no-importer test 30; stop past 1,100 hand-written in all. Built: module 404, unit tests 535, agreement test 314, 1,253 in all, past that mark, because the unit vectors and the job-shape changes are written out one by one. Stop also if any guard of 7.3 needs a new list entry: that means a fact is being restated. S1b: about 30 changed lines in `_cells.py` and the matrix module; stop if any key is added to the drift baseline or if the counts below differ after a rebase without a named cause.

Baselines and sentries moved:

- S1a moves no baseline and adds no entry to any guard's list. Its one registered addition is the `CODEMAP.md` row the package guard requires. Measured on a copy of the tree with the module, its registry entry, both `CODEMAP.md` rows and the fragment committed as a `feat` commit: `scripts/dev/ratchet_check.py` exits 0 with no finding; `scripts/dev/check_fragment.py` exits 0 (1 without the fragment); the nine guards of 7.3, `tests/sentry/layout/test_no_runtime_inference.py`, `tests/sentry/test_module_size.py`, `tests/sentry/test_public_import_boundary.py` and `tests/sentry/test_methodology_citations.py` pass. `docs/methodology-registry.yaml` gains the module's entry with `pattern: declared return type`, the text of the docstring's `Pattern:` line.
- S1b, recounted by script over all 2,436 matrix cells, a matrix run's observed tokens against the declaration as the expectation: `type-roundtrip-drift.json` goes from 1,516 to 1,374 keys. Removed: 142 (`group_key` 76, `categorical` 66). The `top_code` 28, `bucketize` 20 and `fpe` 16 keys stay, because those rules are `Undeclared` (7.4). Reasons rewritten in their `expected` part: 10 (`categorical`). Added: 0. Twenty surviving keys sit on a declared cell (10 `categorical`, 10 `truncate`); each is a refusal. The one `approved_growth` key of the registry row survives. The 76 `faker` keys and the 76 `windowed_date` keys stay until those types have an owner.

## 9. Choke point

S0 adds no rule to production code. The guards it leaves are the two census files (S0b); the S0a pin is deleted once the move is merged with it. S1a adds one function and no caller: its choke point is the function itself, held to the census by AT-D1 to AT-D5 and kept without callers by AT-N1. The mutation that shows the census is live is AT-C1's first: give the full-frame assembler a stated type for `hash` columns and the listed rows fail as stale.

## 10. Placement

| New file | Directory | Beside |
|---|---|---|
| `_census.py`, `test_output_type_census.py`, `uniform_rows.json` | `tests/parity/type_roundtrip/` | `test_type_roundtrip_matrix.py`, `_cells.py` |
| `output-type-census.json` | `tests/sentry/baselines/` | `type-roundtrip-drift.json` |

| `_mask.py`, `__init__.py` (S1a) | `src/decoy_engine/plan/_output_type/` (new) | `plan/column_access/`, `plan/checks/` |
| `test_mask_output_type.py` (S1a) | `tests/unit/plan/` | the other plan unit tests |
| `test_declaration_agrees_with_census.py` (S1a) | `tests/parity/type_roundtrip/` | `test_output_type_census.py` |

`CODEMAP.md` has no row for `tests/parity/type_roundtrip/` today and S0 adds none. S1a adds the rows 7.8 names. Why the module is in a private sub-package of `plan` is in 7.3.

## 11. Recurring-defect classes touched

- A type taken from data (the inference row of section 4.2): S0b counts where it shows; it does not remove it.
- Parallel tables kept in step by hand (the seven answers): unchanged by S0. S1a adds an eighth answer that nothing reads; it is the one the others are replaced by in S2, and until then one copied rule (`group_key`) is held to its owner by AT-U6.
- A second source for a fact that has an owner: S1a reads owners (7.3); nine guards fail if it restates one.
- A test that stays green when its inputs change: the S0a pin closed it for the builder move only. After S0b the census tokens are what a changed input shows up in.

## 12. Unverified

- The native companion was not installed. Every `chunked`, `entry` and `lane` token is the engine without it. What `core-companion-wide` publishes for any census cell could not be determined. That the existing matrix is green there with its single baseline is inferred from the job covering `tests/parity`, not observed. The fallback is section 6.2: the census forces exactly what the matrix forces, and records a second token set for any row the companion changes.
- The 300-second limit: the group times were measured under `-n 4 --dist loadfile` on one machine. On CI hardware or with the companion they were not measured; 6.7 names the split to make if a group passes 200 seconds.
- Whether `core-companion-wide` can be dispatched on a branch head by the builder was read from the workflow's trigger comment only.
- Of the mutations of section 6.5, this plan ran only the two registry-row removals and the first-inventory line, on a stand-in baseline with a different id.
- The linked group is one parent, one child, a single-column key, `orphan_policy: preserve`, three key types, 40 rows. Composite keys, chains of more than two tables, other orphan policies and larger tables (where `auto` may choose differently) were not run.
- `joint_mask` was run on full-frame, the lane and the entry only, with one reference table.
- Transforms were run on single-table jobs only. `drop_column` was not measured.
- The `global_settings` sweep used six labels and three source types, with every column declared and a key provider passed in.
- The column-key sweep and the out-of-core measurements of section 4.6 items 2 and 10 were taken at the base commit and not repeated at `4ac1d0efc`; the files they exercise are unchanged between the two.
- `Plan.column_shapes` was empty in the plan examined; what it holds for a shape-reading strategy was read from the type only.
- Generate tables, `nested`, `tokenize` and composite `faker` groups have no census row.
- Polars constructor documentation, Spark `pandas_udf`, DuckDB and PostgreSQL were not read.
- The declaration against the native companion: the census files hold no companion token set, so no answer of section 7 was compared with what that lane publishes. Section 7.5 makes this a merge gate for S1a.
- Sibling independence in a one-table job (7.6): the census runs ten jobs with several masked columns. Outside the census, 7,004 one-table jobs with two masked columns and one table of 90 columns were run and every answered column was published with its declared type. Other combinations were not run.
- A generate table beside a mask table was not run. The declaration answers `Undeclared` for every column of such a job.
- The import tiers of the S1a module were checked with import-linter 2.15: 4 contracts kept, 0 broken. The S1a mutations of 7.7 were applied to the built module; the S1b matrix mutations were not run.
- The S1b count compares a matrix run's observed tokens with the declaration by script; the matrix test itself was not run with a changed expectation.
- The chunk groups run one all-null or zero-row chunk among two chunks of values; other chunk layouts were not run.

## 13. Open points

1. Where the value type of a pool provider is stated, and its contract bucket (section 7.3, section 8). The same for `windowed_date`.
2. The published type of `bucket_perturb` over a typed date source, where the routes differ for a column with values (section 4.6 item 2). The declaration answers `Undeclared` until this is settled and a census group runs it on the out-of-core route.
3. Whether the `provider` group keeps both source columns. Its setup takes about 135 to 156 seconds; the whole folder takes about 393 to 416 seconds wall.
4. Whether the directly called chunked entry applies a declared contract. Until it does, a declared `passthrough` without an output format stays `Undeclared` (promise 2 of 7.1).

Closed by section 7: the declaration takes the validated config and the source schemas, not the compiled plan (7.2); an FK child's own entry does not set its type, and is read only to check that the pair is a measured one (7.4).

## 14. Test depth

| Level | What | Why this level |
|---|---|---|
| Census | AT-C1, AT-C2: 3,672 rows, 13,470 cells, exact tokens | The subject is what whole runs publish; only whole runs show it. |
| Coverage | AT-C3 | Keeps the enumerated list equal to the registries and models it was built from. |
| Error text | AT-C4 | The census raises refusals the matrix never raised (all-null and gated cells). |
| Registry | AT-C5 | A new sentry id has three rows that fail closed. |

| Unit (S1a) | AT-U1 to AT-U7: enumerated vectors | The rule table is a pure function of a config and schemas; a vector per rule is the written rule. |
| Comparison (S1a) | AT-D1 to AT-D5: the declaration against every census row and three perturbation axes, no cell run | The census already holds what whole runs publish; the test only has to compare. |
| Structure (S1a) | AT-N1 | Dark is a property of the import graph. |

S0b adds no unit test: it adds no function under `src/`.
