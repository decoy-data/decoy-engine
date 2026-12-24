Status: plan

# OUTPUT-SCHEMA: one declared output type per masked column

Date: 2026-12-24. Base: engine `origin/main` `592fdd057` (0.28.19) plus the two S0a commits `b0255b444` and `b57253627`. CLI `origin/main` `bc6f0d84` (pins `decoy-engine==0.28.19`).

Plan path: `docs/plans/2026-12-24-output-schema.md` in the engine repo. Roadmap row: 5 OUTPUT-SCHEMA in CLI `docs/roadmap/no-guessing.md`; the row gets a link to this plan when the plan lands. V1 is not released. This plan is work ahead: S0a and S0b are tests only and change nothing a run reads or writes.

Scope of this plan: what is decided. S0a and S0b, a census of published column types, are built and held on a branch until 1.0.0 is out. The declaration itself (the function that states a column's type before any cell is read) is not planned here: section 7 records the facts any design must satisfy, the two candidate inputs, and the condition for planning it. Every later slice is a blocked row in section 8.

Rules consulted: dev-rules `README.md` (routing table), `00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `proportionality.md`, `reuse-first.md`, `architecture.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `documentation.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md`, `CODEMAP.md` ("Where Things Go"), `CONTRIBUTING.md`, `docs/compatibility-contract.md` (section 4.7 change class B), `docs/strategies.md` ("Output type"); CLI `docs/roadmap/no-guessing.md`, `post-1.0-plan.md` ("The rule").

Anchors: a path with no prefix is under the engine `src/decoy_engine/`. `tests/`, `docs/` and `scripts/` are engine repository paths. Line numbers are at commit `b57253627`.

Probes: every statement about what a run publishes was measured with the engine venv (pyarrow 24.0.0, pandas 2.3.3, polars 1.42.0) on a copy of the tree at `b57253627`, with the type-roundtrip builders in `tests/parity/type_roundtrip/_cells.py`. The native companion was not installed where the probes ran (section 12).

Risk: S0a and S0b are R1 (tests, one baseline, one data file, three registry rows).

## 1. Goal and the pinned guarantee

Goal of the row: the Arrow type of every published column is known before any cell is read. Compile holds the table's output schema, every executor writes that schema, and a check before delivery compares the two. No route takes a type from the cells.

What S0a delivered (built): the matrix inputs (source cells, sibling cells, strategy entries, cell keys) were pinned by a digest, and the digest did not change when the builders moved to `_cells.py`. The pin's job ends there; S0b's first commit deletes it (section 5).

What S0b promises, and nothing more: every listed cell's published type is pinned, on the routes named; a change shows as a diff.

1. The listed cells are those of section 6.3: 121 labels in eight groups, 2,296 rows (label, source, route), four shapes per row (values, values with one null, all null, zero rows), 9,184 cells.
2. "Published type" is the cell's outcome token: the Arrow type, `chunks:<types>` when the chunks of one run leave with different types, `refused:<code>` or `error:<class>`.
3. A row whose four tokens are not all equal, or that holds a `chunks:` token, is listed in a registered baseline with its four tokens. That list can only shrink. Every other row is listed in a data file with its one token. Each row is in exactly one of the two.
4. The census observes. It states no expected type, changes no source file and no run output.

Not promised: any type for a label, source, route or shape outside section 6.3; that two routes agree; that a listed type is the intended one.

## 2. Non-goals

- No declaration function, no rule table, no new module under `src/`. Section 7.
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
12. Repeatability. The four largest groups of section 6.3 (8,136 cells) were run twice, once on a copy of the base tree and once at `b57253627`, and gave the same token in every cell. The linked group was run twice with the same result.

Ratchet rules, read from `tests/sentry/_ratchet.py`: a key added to a registered baseline fails unless the registry carries an `approved_growth` row for that exact key; a sentry id that is new in the diff is admitted as a first inventory with a review line (`:566-567`). A registered id also needs a `Source` row in `tests/sentry/_baseline_sources.py` (the form at `:775-782`) and an identity row in `tests/sentry/ratchet/_identity.py` (the form at `:110`).

## 5. S0a: the matrix inputs are pinned and the builders moved (built)

Two commits on the work branch.

1. `b0255b444` adds `tests/parity/type_roundtrip/test_matrix_inputs_pin.py`. `test_the_matrix_inputs_are_the_pinned_ones` computes one SHA-256 over the source tables (types and cells) of every cell, the sibling cells, each strategy entry and the sorted cell keys, and compares it with a literal.
2. `b57253627` moves the builders into `tests/parity/type_roundtrip/_cells.py` (304 lines): the cell data, `_source_types`, `_variant`, `_strategies`, `_holds_dictionary`, `_expected`, `Cell`, `_run`, `_execute`, `_cells_match`, `_observe`, `_cells` and the error-text helpers. The matrix module (142 lines) keeps the drift rule, the fixture and the four tests. The pin literal and the drift baseline are unchanged across the move.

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
- the first full run without the companion gives a count other than 823 shape-dependent rows and the difference is not explained by commits merged since `b57253627`;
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

## 7. Declaration: open design

The function that states a column's published type before any cell is read is not designed in this plan. A signature of one column entry and one source type does not hold every input section 4.6 measured. This section records what a design has to satisfy.

### 7.1 Inputs any design must account for

Each is measured (section 4.6) and each has a place in the code where it acts.

| Input | Effect on the published type | Where it acts |
|---|---|---|
| Strategy and its options | the written type | the handlers and A1 to A6 (section 4.3) |
| The value type of an option, not only the key | `redact_with` literal kind; `categorical` label kind | `execution/_strategies/_redact.py:49-52`; `contracts/value_keyed.py:512-528` |
| `provider` | `person_dob` is `date32`; computed draws carry their own type | `providers_v2/_faker_adapter.py:65`; `execution/native/_provider_class.py:151` |
| Source Arrow type | source-preserving strategies; which sources a strategy admits | `execution/pipeline/_source_types.py:30-54`; the refusals of section 4.6 |
| `when` | chunk-by-chunk types on the entry; a different type or a refusal on full-frame | `execution/native/_chunked_schema_rule.py:87`; `contracts/value_keyed.py:592-600` |
| Declared casting keys | the type the strategy reads and the rendered type | `execution/_pipeline_auto_chunk.py:244-255`; `plan/_types.py:472-491` |
| Membership in a relationship | an FK child has the parent key column's type; the child entry's own strategy does not set it | `execution/pipeline/_lifecycle_inputs.py:220-262`; `execution/_fk_resolve.py:101` |
| Membership in a `joint_mask` group | target columns are `string` whatever their source type | `execution/_strategies/_joint_mask.py:8-17`; `transforms/joint_mask.py:345` |
| Table transforms | which routes admit the table; a table with rows can reach masking with none; `derive` adds a column | `execution/_transforms_gate.py:90`; `execution/_chunked.py:306`; `config/_transforms.py:99-113` |
| Route | full-frame infers, the chunked rule pins, out-of-core resolves; `auto` picks one from the job | `execution/pipeline/_source_types.py:414`; `execution/native/_chunked_schema_rule.py:84`; `execution/out_of_core/_mask.py:214`; `execution/_pipeline_routing.py:425` |
| Row shape and chunk boundaries | all-null, zero-row, and a chunk no gated row matches | sections 4.1 and 4.6 item 3 |

Measured not to be inputs: the other column keys, and every `global_settings` key (section 4.6 items 10 and 11). `coherent_with` is not measured (item 10).

The goal removes the last two rows (route and row shape must stop being inputs). A declaration has to take every other row as an argument, or answer "no declared type" for a column where one of them is present.

### 7.2 Two candidate inputs

Candidate A: the column's config entry plus table context. The function reads the raw column entry, the source type, and a context object the caller builds: the column's role in `relationships`, its `joint_mask` group, whether the table has transforms.

- It can sit at the `contracts` tier, below `plan`, `generation` and `execution` (`.importlinter:19-27`), and be called before a plan exists.
- It has to resolve again what compile already resolves: which column is whose FK child, which declared contract applies, whether a gate is present. `attach_outputs` shows the size of that work for one answer (`_lifecycle_inputs.py:220-262`).
- Each input of section 7.1 that is not in the column entry is one more field of the context object.

Candidate B: the compiled plan. The function reads a `Plan` (`plan/_types.py:303-341`) and a table's source schema, and returns the table's output schema.

What the compiled plan already carries, read from the types and checked on a plan compiled for a linked job with one gated column and one declared column:

| Fact | Where on the plan |
|---|---|
| Per column: `strategy`, `provider`, `provider_config` (as a tuple of pairs), `namespace`, `cardinality_mode`, `deterministic`, `coherent_with` | `ColumnSeed`, `plan/_types.py:67-102`, under `seed_envelope.per_table[*].per_column` (`:174-189`, `:192-204`) |
| The gate, as its expression text | `ColumnSeed.when`, `plan/_types.py:112` |
| Composite groups and their members | `TableSeed.per_group`, `per_group_member`, `plan/_types.py:157-189` |
| Key links: parent table and columns, each child table and columns, in matching order | `Plan.relationships`, `PlanRelationship`, `plan/_types.py:211-232`, `:325` |
| Masking order (parents before children) | `Plan.ordering`, `plan/_types.py:268-276`, `:327` |
| Declared casting: per declared column, the frozen contract (`logical_type`, `parse_format`, `sentinel_to_null`, `error_policy`, `output_format`) and the strategy it was proved against | `Plan.declared_casting`, `PlanDeclaredColumn`, `plan/_types.py:472-491`, `:338` |
| A coarse shape class per column under a shape-reading strategy | `Plan.column_shapes`, `plan/_types.py:341-350`; empty in the plan measured |

Measured on that plan: the child FK column's seed still names the child entry's own strategy (`redact` with `redact_with: 0`) while the published child column is `string`, the parent's type. So the link has to be followed through `relationships`; the seed alone does not give the child's type.

What the compiled plan does not carry: the source Arrow types (compile receives them as `SourceFacts`, `contracts/column_shape.py:68-75`, `plan/_compile.py:126-136`, and does not store them); the table's transforms (they stay in the config, `config/_tables.py:378`); the route; any row count.

- It reuses the resolution compile has done for gates, casts and key links.
- It sits above `contracts`, so generation and compile-time callers reach it only through `plan`.
- It still needs the source schema and the transforms as arguments.

No choice is made here.

### 7.3 Exit condition for planning the declaration

The declaration is planned when all of these hold:

1. The S0b baseline and `uniform_rows.json` exist on the main branch, with the companion job's tokens recorded.
2. For every census group and every row of the table in 7.1, the design states either a rule (the type, from named inputs) or an explicit "no declared type".
3. The proposed rule table is evaluated by a script against every census row it covers: for each row and each of its four cells the script prints the rule's answer, the recorded token and whether they agree. The result has zero unexplained disagreements; each explained one names the later slice that removes it (for example an all-null full-frame cell that S3 changes). The script and its output are attached to the declaration's plan.
4. No rule covers a cell the census lacks. A rule for an input with no census row means the census is extended first, in its own change.

## 8. Slices

| Slice | What | Risk | Contract bucket | State |
|---|---|---|---|---|
| S0a (engine) | Pin the matrix inputs; move the builders to `_cells.py` | R1 | tests only | built: `b0255b444`, `b57253627` |
| S0b (engine) | Delete the S0a pin test; the census of section 6: one baseline, one data file, three registry rows | R1 | tests only | built; held until 1.0.0 |
| S1 (engine) | The declaration | | | to be planned (section 7.3) |
| S2 (engine) | The existing answers A1 to A6 read the declaration; their tables are deleted | R2 | no visible change | blocked by S1; by other in-flight work on the handler files; by 1.0.0 (it touches route files) |
| S3 (engine) | The assemblers write the declared schema, so all-null, zero-row and all-failed columns leave with it | R2 | contract 4.7 class B | blocked by S2; an engine release |
| S4 (engine) | One output schema per table on the compiled plan; generation reads the same declaration | R2 | minor | blocked by S3 |
| S5 (engine) | The check before delivery, with one coded, value-free refusal | R2 | a new refusal | blocked by S4 |
| S6 (CLI) | The CLI writer reads the compiled schema | R2 | patch or minor | blocked by an engine release with S4 and the CLI minimum pin |

S0a and S0b are held on the work branch until 1.0.0 is out. Rebase: if the pin test fails when S0a alone is rebased, the matrix inputs changed on main; S0b's first commit deletes the test, so nothing is re-pinned. Regenerate both census files from the rebased tree in both environments; the id is still new in the diff, so it is still a first inventory. `scripts/dev/sentry_registry.toml` is also edited by other work in flight; the conflict is one row, keep both sides.

## 9. Choke point

S0 adds no rule to production code. The guards it leaves are the two census files (S0b); the S0a pin is deleted once the move is merged with it. The mutation that shows the census is live is AT-C1's first: give the full-frame assembler a stated type for `hash` columns and the listed rows fail as stale.

## 10. Placement

| New file | Directory | Beside |
|---|---|---|
| `_census.py`, `test_output_type_census.py`, `uniform_rows.json` | `tests/parity/type_roundtrip/` | `test_type_roundtrip_matrix.py`, `_cells.py` |
| `output-type-census.json` | `tests/sentry/baselines/` | `type-roundtrip-drift.json` |

`CODEMAP.md` has no row for `tests/parity/type_roundtrip/` today and S0 adds none.

## 11. Recurring-defect classes touched

- A type taken from data (the inference row of section 4.2): S0b counts where it shows; it does not remove it.
- Parallel tables kept in step by hand (the seven answers): unchanged by S0.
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
- The column-key sweep and the out-of-core measurements of section 4.6 items 2 and 10 were taken at the base commit and not repeated at `b57253627`; the files they exercise are unchanged between the two.
- `Plan.column_shapes` was empty in the plan examined; what it holds for a shape-reading strategy was read from the type only.
- Generate tables, `nested`, `tokenize` and composite `faker` groups have no census row.
- Polars constructor documentation, Spark `pandas_udf`, DuckDB and PostgreSQL were not read.

## 13. Open points

1. Which candidate of section 7.2 the declaration takes.
2. The published type of `bucket_perturb` over a typed date source, where the routes differ for a column with values (section 4.6 item 2).
3. Whether the `provider` group keeps both source columns. Its setup takes about 135 to 156 seconds; the whole folder takes about 393 to 416 seconds wall.
4. Whether the declaration reads an FK child's own entry at all; today the child's published type follows the parent key column.

## 14. Test depth

| Level | What | Why this level |
|---|---|---|
| Census | AT-C1, AT-C2: 2,296 rows, 9,184 cells, exact tokens | The subject is what whole runs publish; only whole runs show it. |
| Coverage | AT-C3 | Keeps the enumerated list equal to the registries and models it was built from. |
| Error text | AT-C4 | The census raises refusals the matrix never raised (all-null and gated cells). |
| Registry | AT-C5 | A new sentry id has three rows that fail closed. |

No unit test is added: S0b adds no function under `src/`.
