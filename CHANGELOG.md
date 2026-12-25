# Changelog

All notable changes to the `decoy-engine` package land here. The engine
ships inside the signed `decoy` CLI bundle, not from PyPI.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Engine versions are independent of the CLI's version; each CLI release pins
the exact engine it was tested with (`decoy-engine==X.Y.Z`).

## [Unreleased]

## [0.28.22] - 2026-12-25

### Breaking for consumers

- the package now needs `duckdb` 1.5.0 or later (below 1.5.5); an environment that pins an older DuckDB must upgrade it
- a failure of a key stream the engine reads (the out-of-core foreign key join, its parent key build, and `column_distinct`, which the post-mask check calls) reaches the caller as a different class. In 0.28.21 the join's own scans of the child keys raised `duckdb.InvalidInputException`, and the parent key build and `column_distinct` raised `FileAccessReadError` (`file could not be read: engine.scratch`). Now memory and storage failures are sorted first: an `OSError` for a full disk, a quota or no memory stays an `OSError`, and a `MemoryError` stays a `MemoryError` (an Arrow memory error keeps its Arrow class). Neither is a `DecoyError`. An `ExecutionError` keeps its reason code. A connector error keeps its kind: an unknown kind reads as `unexpected`, and a subclass arrives as the engine class it derives from. A plain `KeyboardInterrupt` from the stream stays one, so `except Exception` does not catch it; an interrupt that carries a memory failure arrives as that memory error. A file-access denial or unavailability passes as it is. Any other ordinary failure raises `FileAccessReadError`. Code that caught the old classes around an out-of-core run or `column_distinct` must catch these. The post-mask run no longer raises `FileAccessReadError` when a full disk, memory or connector failure hits a distinct count: its report carries an error finding that names the exception class, in place of the rows it could not compute

### Changed (dated decisions have one form, RELEASE-HYGIENE, 2026-12-25)

The test registries write a dated decision as `decided DATE`, and the ratchet check refuses the
earlier wording. Notes about the development process are gone from comments, docstrings and records.
The installed package behaves as before.

### Changed (DuckDB 1.5.0 is the lowest supported version, OOC-STREAM, 2026-12-25)

The declared range is now `duckdb>=1.5.0,<1.5.5`; it was `>=0.10.0,<1.5.5`. The out-of-core joins already needed 1.5.0, because they read their results with `to_arrow_reader`, which 1.4 does not have. The locked version stays 1.5.4.

### Fixed (out-of-core reads no longer load a whole key stream into memory, OOC-STREAM, 2026-12-25)

The out-of-core foreign key join writes the child table's keys to disk and joins them one batch at a time. DuckDB read that file through a pyarrow scanner that loads ahead in the background, so most of the file could be in memory at once, outside the engine's memory budget. The join now reads each batch only when it needs it. In the 3-million-row memory test the peak on one 4-CPU host fell from about 610 or 690 MB to 492-511 MB. The parent key build and the distinct count of the post-mask check read their input the same way and have the same fix. The output of a run that succeeds is unchanged.

A failure while one of these streams is read now keeps its type when it is a memory or storage failure, an `ExecutionError`, a connector error, a file-access denial or unavailability, or a plain cancellation; any other ordinary failure raises `FileAccessReadError`. Before, these failures came back as a DuckDB input error or as `file could not be read: engine.scratch`. The DuckDB error could also carry the text of the original failure; that text is no longer shown.

### Changed (native companion release public key, KEY-PIN-ENGINE, 2026-12-25)

The pinned release public key in `.github/release-keys/` is now the real Ed25519 key, in place
of the placeholder. Its SHA-256 fingerprint is in the README beside it. The release script now
also refuses a pin file that does not parse, holds a private key, is not Ed25519, or holds
anything besides the one public key.

### Changed (old GitHub organization name, CLI-REL-E1, 2026-12-25)

The current links that pointed at the former GitHub organization now use `decoy-data`, and the onboarding
tour names private platform documents as plain paths. The trusted login of the self-hosted gate has
one definition, `TRUSTED_ACTOR` in `scripts/dev/gate_tree_proof.py`, and a new sentry checks each
workflow job guard against it. The same sentry holds the remaining uses of the old name, in dated
history and in those guards, to a list that can only shrink.

### Removed (local tooling files leave the source tree, RELEASE-HYGIENE, 2026-12-25)

The repository no longer tracks editor and assistant instruction files, their settings, handoff
notes or two internal note files at the root. `.gitignore` now refuses the paths listed under
`paths.deny` in `ci/hygiene.toml`. The engineering rules from the instruction file are in
`CONTRIBUTING.md` under "Engineering rules". The installed package behaves as before.

## [0.28.21] - 2026-12-25

### Breaking for consumers

Three kinds of CSV read now refuse a NUL byte (`source_file.nul_byte`) and a lone carriage return (`source_file.lone_cr`), meaning a CR that no LF follows, inside a quoted value or not. 0.28.20 applied this rule only to a local CSV read with `has_header: false` and to a `column_names_file`, which keeps its own code, `source_file.column_names_file_invalid`. To keep a read that succeeded on 0.28.20, stay on 0.28.20. Otherwise end every line with LF or CRLF, replace or remove a lone CR inside a quoted value, remove NUL bytes, and save the file as UTF-8. A local source or profile read of a compressed file applies the rule to the decompressed content; `iter_csv_chunks` does not decompress.

- a local CSV read with a header, which includes `read_csv_source`, the profile schema and sample, the scans and a run that reads a path source. 0.28.20 let pandas read these bytes: an unquoted lone CR ended a record (so a file with CR-only line endings read normally, and a stray CR changed the row count), a CR inside a quoted value was kept, and with a one-byte delimiter a NUL byte cut its cell short. `read_csv_bytes` refuses the same way
- a local CSV read with a header no longer expands `~` in the path and no longer opens a `file://` URL. 0.28.20 did both for a read that was not chunked, because it handed the path to pandas. The read now opens the path as written, as every other local read already does, and can raise `FileNotFoundError` under the default file access. That error text can include the path or URL you gave, with any credentials or signed query in it. Expand `~` yourself, for example with `os.path.expanduser`, and pass a file path that holds no credentials
- a CSV `lookup` file that is not blank and has these bytes is now refused at compile with `plan/lookup_file_unreadable`, and a saved plan that embeds such a file no longer loads. Clean the file and compile the plan again, or stay on 0.28.20
- a CSV object read from S3 or GCS (`to_frame`, `sample_frame`, `schema`, `row_count`). 0.28.20 passed these bytes to pandas, and its `row_count` split the first 1 MiB at LF, so a CR-only object could count as zero rows. `to_frame` checks the whole object. The other three check only the bytes they fetch, and `sample_frame` can return its rows without deciding a CR that is the last byte it fetched. `schema` and `row_count` now read past the first 1 MiB until they find a line feed. An object larger than 64 MiB whose first 64 MiB pass the byte check and hold no line feed is now refused with `connector/sample_window_exceeded`; shorten the first line or profile a local copy. A header longer than 1 MiB with a quoted newline inside it can still be cut there
- a CSV read through `decoy_engine.io.iter_csv_chunks`. 0.28.20 ended a record at a lone CR outside quotes and passed a NUL byte to the Arrow parser. The refusal is a `BoundedReadError` subclass, `CsvNulByte` or `CsvLoneCr`, and can come after earlier chunks have been yielded, so discard them

A bounded read (a sample or a schema probe) of a file with a header, or of an S3 or GCS object, can refuse a bad byte that sits just past the last row it returns, and does not see one far beyond it. A headerless sample now also refuses a bad byte in the read-ahead of its width scan; the pandas read that follows the scan is not checked. A zero-row read of a file with a header checks the header. The local `row_count` estimate parses nothing and does not check.

A headerless read of a file with both faults can now report `source_file.nul_byte` where 0.28.20 reported `source_file.lone_cr`, and a byte refusal can now come before the error for text that is not UTF-8.

### Fixed (address masking no longer keeps a whole state per source address, GEO-KEEP-MEM, 2026-12-25)

`composite_city_state_zip` and `composite_address` kept a list of every excluded row for each different source address. On a full mask that list held the whole source state, about 21 KB for a Texas address, so a table with a million different addresses could run out of memory. The exclusion is now held as runs of rows, and the memory of past addresses is capped. Every masked value stays the same.

### Fixed (one CSV byte guard for every CSV reader, QA-CONNECT-2, 2026-12-25)

A CSV object read from S3 or GCS and a CSV read through the Arrow chunk reader now refuse a NUL byte and a lone CR, as the local reader does. When the window that `schema` or `row_count` reads holds a line feed and ends at a CR before the end of the object, one more byte decides the CR. The byte rule is in `decoy_engine.io.csv_bytes`.

### Fixed (CSV source with a header refuses a NUL byte and a lone CR, QA-CONNECT-1, 2026-12-24)

A CSV source with `has_header: true` now refuses a NUL byte and a lone CR, as a headerless source already did. The check is one guarded byte stream that the parser reads, so it covers what the parser reads, including a NUL in the header of a zero-row read.

## [0.28.20] - 2026-12-24

### Breaking for consumers

- masked output changes once for the rules below. A run that succeeds can deliver different values than 0.28.19. `SEED_PROTOCOL_VERSION` does not change. To keep the 0.28.19 output, stay on 0.28.19; going back later moves these values back once
  - a value-keyed masking `faker` pick never delivers the row's own source value. This covers the pooled providers in modes `reuse`, `unique`, `match_source_cardinality` and `scale_source_cardinality`, `random_choice` and `random_int_range` (mode `reuse`), and the `faker` children of a `nested` column. 0.28.19 could deliver the source value when the keyed pick landed on it. A value whose keyed pick is its own value now gets a second keyed pick over the other values, under the namespace plus `/computed:own-value`. In `reuse`, every other value keeps its output. In `unique` and `match_source_cardinality`, a changed claim can move another value, and output can change even when no draw picks its source: `Decimal("1.0")` and `Decimal("1.00")` collapsed into one key during factorization in 0.28.19 and can now receive different replacements. A scale draw that was corrected can newly raise `uniqueness_impossible`. A batch that is all null skips the tiny-pool refusal. `uuid` does not draw from a set and is unchanged
  - the picked members of a composite group never deliver the row's own source value. The picked roles are `first_name` and `last_name` (`composite_name_email`, `composite_person`), `dob` (`composite_person`), `provider_name` and `practice_address` (`composite_provider`, compared as the whole `practice_address` value), and every `composite_custom` slot. A pick that lands on the source value gets the same second keyed pick under the group namespace plus `/computed:own-value`. A member whose first pick was allowed keeps its output. `email` is built from the delivered names, so it changes with them, and `email` and `npi` are derived values with no comparison against their own source cells. The email domain and `npi` draws are unchanged
  - masked and generated addresses can change. The three address composites (`composite_city_state_zip`, `composite_address`, `composite_provider`) read the new GeoNames table (see the reference-table bullet), so generated addresses change with the table. Framed masking of `composite_address` and `composite_city_state_zip` also leaves out the rows of the source city, zip and, on a full mask, state; generation has no source locality and applies no such exclusion. A framed full mask no longer returns the source state, and a framed `composite_address` redraws a street that equals the source street. A lone `composite_address` or `composite_city_state_zip` column also leaves out the source values of the roles it does not list, so its locality can move once. Grouped address output from the own-value rule alone keeps its bytes
  - a `joint_mask` over the shipped table `us_zip5_city_state` changes, because the table changed
- a value-keyed masking `faker` job can now refuse where it ran. A pool with fewer than two distinct replacement values is refused with `runtime/own_value_no_alternative`. A two-value set that holds the source value is refused with `runtime/own_value_forced_swap`. A small set where the key and the leak checks disagree is refused with `runtime/own_value_comparison_unproven`. A `composite_custom` slot with fewer than two values, or two values that include the source, gets the first two refusals. All are raised before any output. The error names no value. On the whole-frame and pandas routes a `faker` error names the table and column; on the native route, and for every composite member on every route, it reads `masking draw` and names neither. Give each slot at least two values that differ from the source, or remove the rule
- the masking pool byte budgets now count each pool's own-value index. A `faker` pool that fitted before can exceed its budget even when no row draws its own value. It is refused with `pool_exceeds_cache_budget` (pool cache) or `out_of_core_faker_pool_budget_exceeded` (out-of-core). Shrink the pool or raise the budget
- a `generate_bundle` call with `frames` now needs `deterministic=True` and a typed source for every output column, or it is refused with `deterministic_requires_source_and_seed`. The two address generators (`composite_city_state_zip`, `composite_address`) called with `frames` also need `member_sources` for every role, and the same refusal applies. `composite_person` with its optional `age` or `sex` fields refuses every framed call with the same code, including a deterministic call with all typed member sources, which 0.28.19 accepted; a caller that needs those fields must use the seeded `source=` path instead of `frames`. Pass the typed source of each output column
- the shipped reference table `us_zip5_city_state` is version 2.0. It holds 40,977 rows for 50 states and DC from GeoNames postal codes (CC BY 4.0), where 0.28.19 held 50 rows. It has the columns `id`, `zip`, `city`, `state` and `state_name`. The `population` column is gone, so a `joint_mask` that lists it is refused with `joint_mask_column_not_in_reference`; remove it from the column list. `geo_generalize` with a `state` level now finds the state of any ZIP in the table, where most ZIPs had none. `us_localities.csv` is deleted. `NOTICE` now carries the GeoNames credit and the change note; ship `NOTICE` with the engine as before. The pool tag `locality/v1` does not change
- `composite_city_state_zip` and `composite_address` take `provider_config: {keep: [state]}` on the masked members, with `state` declared as a `passthrough` column outside the group. The option is new, but 0.28.19 accepted any free-form `provider_config`, so a complete masked address group that already carried a stray `keep: [state]` is now checked and can be refused with `plan/composite_keep_invalid`. Remove the stray `keep`, or declare `state` as a `passthrough` column outside the group. The state is delivered exactly as the source had it, including its Arrow type, and city and zip come from a row of that state. A null or unknown state stays as written and its row draws from the whole table. A bad `keep` is refused with `plan/composite_keep_invalid` before any source is read. Two warnings count rows and never quote a value: `locality_keep_unknown_value`, and `locality_small_candidate_set` when a kept state leaves fewer than twenty candidate rows (Washington, DC is one). A warning does not stop the run. A kept state that leaves no candidate row at all is a refusal, `own_value_no_alternative`.
- a column whose provider is a composite must be written by the group it runs in. A column the group does not write, or a `composite_custom` bundle whose columns cannot be read, is refused with `runtime/composite_output_column_missing`: as `PlanCompileError` at `decoy validate` and as `ExecutionError` at every run, before any output. This includes a foreign-key child, which the earlier check never saw. `compile_plan` takes `registry=` (the default registry when omitted) for its keep-group and wiring checks, so a composite name rebound to a scalar backend is checked as a scalar. Add the missing group column or give the column another provider
- the post-run `composite_coherence` check changes. It requires keep roles and a passthrough state column before it accepts a kept state, and it reads the masked cells in their existing types. A row with a null kept state was skipped before; it is now counted when city and zip are present, and it fails the check if that pair is not in the locality table. The engine records the failure in `failed_checks` and returns; the platform promotes that finding to a job failure when enforcement is enabled. A ZIP that is not text gets a full in-scope scan. A run that passed can now fail this check, and its coherence report can change
- a null-bearing integer column now keeps every digit from the source read on. Before, a scalar integer source column with a null was read into pandas as `float64`, so an integer above 2**53 rounded before any strategy ran, and a `formula` or `derived` expression over it saw `7.0` and `9007199254740992.0`. Each such column (any `int8` to `int64` or `uint8` to `uint64` field with a null) is now reread with the matching nullable pandas dtype (`int8` becomes `Int8`, `uint64` becomes `UInt64`), so an expression sees the exact integer. A stored pandas index no longer comes back as a data column when other fields were projected away. A masking rule that keyed or printed the rounded float now keys or prints the exact integer, so its output can change once. Resident and sequential memory pricing counts the reread, so a run close to its memory limit can route differently. A reader that expects `float64` for such a column must accept the nullable integer
- a `formula` result keeps large integers beside a missing value. 0.28.19 mapped the column with `Series.apply`, so an integer result beside a null read as `float64` and rounded above 2**53. Each row is now evaluated once from its original Python value (a draw-free `formula` over a categorical source evaluates each category once, including unused ones, as before) and the results go through the exact-value boundary: a signed result with a null is `Int64`, one past int64 is `UInt64`, a null-free result is `int64`, and a result of 2**63 or more is `uint64`. An integer too large for a float, beside a float, stays exact in the frame; if that mixture is still there when the output table is built, the job fails with `masked_output_not_convertible` instead of rounding. A small integer beside a float is unchanged. Keyed draws are unchanged. A reader that expects `double` or `float64` must accept the integer type
- a cell a handler could not mask is now missing in the frame from the point where its row error drains, on the full frame, sequential, gated `when:` and chunked oracle routes. Before, the raw value stayed in the column, and a `code_set` column over an integer source with one failed cell and one masked cell stopped with `masked_output_not_convertible` before quarantine could remove the row. Now the row goes to quarantine with its exact original value, or, with no covering quarantine trigger, the job raises `RowErrorsFailedError` before anything is published. Four effects reach a consumer. A validator judges the output where the failed cell is missing, so `column_in_set` with `allow_null: false` can reject a row that passed, a `reconciliation_holds` sum can change, and a cell-tier `leak_check` that flagged the raw failed cell now passes. A `derived` column with `null_propagation: sentinel` or `default` can raise `derived_evaluation_failed` on the newly missing operand, so the job fails where it used to quarantine the row. A `derived_aggregate` reads the missing input, so a raw failed maximum is no longer broadcast into published rows. Vacating a NumPy integer or bool column gives nullable pandas storage, so the pandas metadata of a published Parquet file can read `Int64` or `boolean` where it read `int64` or `bool`; the physical Arrow type of surviving rows does not change. When every cell of a column fails, an integer-source `code_set` column can produce a `string` output schema. In quarantine, a copy made by a `derived` column with explicit null propagation is now null. When a validator and a quarantine trigger both cover a row, the validator trigger is attributed first. Post-mask declared formatting sees the null cell and can no longer add a second format disposition for it. A REMAP orphan whose parent handler cannot mask its key now reports the failure on the child row and key column, and a row error that names a row outside its copy is refused with `runtime/orphan_remap_row_error_unmappable` or `runtime/when_gate_row_error_unmappable`
- `generated_table_to_pandas` and `table_to_pandas_exact` (new, experimental) drop a stored pandas index and return a fresh unnamed `RangeIndex`, and label columns with the stored text display labels (the physical field name otherwise). Column dtypes are the ones the pandas footer describes, as a plain `to_pandas()` gives them, with two changes: an integer column with nulls that `to_pandas()` would widen to `float64` is a matching-width signed or unsigned nullable integer, and a null-free integer with no footer dtype is a NumPy integer, where 0.28.19 gave a nullable integer. A list or struct column with an integer leaf beside a null is returned as exact Python cells. A retained pandas column descriptor without an explicit `field_name` that matches exactly one physical field, a footer that cannot be checked, repeated physical field names and repeated final labels are refused with a coded, value-free refusal (`source_column_unrepresentable`), as are ordinary PyArrow or pandas conversion failures; resource failures keep their value-free resource outcome. Read the index from your own data if you used the stored one
- `parent_window_respected` no longer guesses how to read a date. It binds the parent window start, the parent window end and the child date one by one from each field's Arrow type, before any cell is read. A date or timestamp field needs nothing. A text field needs its strptime layout in `params.window_start_format`, `params.window_end_format` or `params.child_format`. A number needs its unit (`day`, `s`, `ms`, `us` or `ns`) in `params.window_start_unit`, `params.window_end_unit` or `params.child_unit`. 0.28.19 let the first cell choose the parser, so integer bounds such as 1000 and 3000 with a child of 2000 passed as timestamps. A field with no declaration is refused with `runtime/validator_date_binding_undeclared`; the error names the table, the column and the param to add, and holds no cell value. A text cell that misses its layout is a finding, as an unparseable date was before. A typed timestamp can also give a different verdict with no config edit: 0.28.19 truncated to microseconds, and a child one nanosecond past an inclusive upper bound now fails. A layout with `%b` or `%Z` is refused, because those directives read the host locale or zone; normalize such text to a supported numeric layout (`%Y %y %m %d %H %M %S %f %z %j`) or a typed timestamp. Add the layout or unit to each text or numeric date field the validator reads
- `run_pipeline` and `explain_pipeline` no longer take `chunked_dispatcher_enabled`, `multi_table_dispatch_enabled`, `unified_slice_enabled`, `use_byte_estimate_routing`, `use_probe_routing` or `resident_fallback`; each now has 39 parameters. An old keyword raises `TypeError`, also through `run_pipeline_isolated` and `run_job_with_governor`, which forward their keywords and bind them against the `run_pipeline` signature before any staging or worker start. `probe_peak_bytes` forwards them too, and its default isolated runner rejects an old keyword when the probe reaches it; a skipped or deferred probe can return inconclusive before binding them. Pass `tuning=RunTuning(...)` instead, with the fields `chunked_dispatcher`, `multi_table_dispatch`, `unified_slice`, `byte_estimate_routing`, `probe_routing` and `resident_fallback` (defaults as the keywords had them). `run_pipeline_isolated` now accepts `tuning=`: it sends the six `RunTuning` fields to the worker, which rebuilds the object with the new `RunTuning.from_json`. A missing `tuning` and `tuning=None` stay different on the wire. A plain dict for `tuning`, an unknown field, or a value that is not a boolean is refused, and no error contains the key or value. A `RunTuning` subclass sends only its base fields

### Changed (composite members, NO-OWN-VALUE S3a, 2026-12-23)

Picked composite members never deliver the row's own source value. The derived `email` and `npi` are not compared with their source cells and can equal them. In `composite_name_email`, `composite_person`, `composite_provider` and `composite_custom`, a picked member (`first_name`, `last_name`, `dob`, `provider_name`, `practice_address` compared as a whole, every custom slot) whose keyed pick is the row's own value gets a second keyed pick over the other values, under the group namespace plus `/computed:own-value`. A member whose first pick was allowed keeps its output.

`email` is built from the delivered names. `npi` and the email domain are unchanged. Grouped `composite_address` and `composite_city_state_zip` outputs keep their bytes. A lone address or city/state/zip column now excludes the source values of the roles it does not list, and a lone address also checks its source street, so its locality can move once.

A `composite_custom` slot with fewer than two values, or two values that include the source, refuses with `own_value_no_alternative` or `own_value_forced_swap`. These errors read `masking draw` and name no table or column, on every route. A direct `generate_bundle` call with `frames` now needs `deterministic=True` and a typed source for every output column, or it refuses with `deterministic_requires_source_and_seed`.

`SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect self-picked members and affected lone localities to move back once.

### Removed (the six run_pipeline switch keywords, PRE-FREEZE E2c-2, 2026-12-23)

The six rollout switches are set only through `tuning=RunTuning(...)`, with the fields `chunked_dispatcher`, `multi_table_dispatch`, `unified_slice`, `byte_estimate_routing`, `probe_routing` and `resident_fallback`. An old keyword now raises `TypeError`, also through `run_pipeline_isolated`. `run_pipeline` and `explain_pipeline` each have 39 parameters.

### Changed (run-time inference sentry counts only real guess sites, INFER-NARROW, 2026-12-23)

`tests/sentry/layout/test_no_runtime_inference.py` no longer counts callers of a function that holds a guess site. Typing the helper clears every caller, so callers are not a debt of their own. A call into a setup-time file is still counted. The 860 `via:` rows and their approved-growth rows are gone. No behavior change.

### Changed (no own value, NO-OWN-VALUE S2, 2026-12-23)

A value-keyed masking `faker` pick (pooled providers in modes `reuse`, `unique`, `match_source_cardinality` and `scale_source_cardinality`, `random_choice` and `random_int_range` in `reuse`, and nested children) never delivers the row's own source value. A value whose keyed pick is its own value gets a second keyed pick over the other values, under the namespace plus `/computed:own-value`. Other values keep their output in `reuse`. In `unique` and `match_source_cardinality` a changed claim can move another value.

Three refusals now have producers. `own_value_no_alternative`: the replacement set holds fewer than two distinct values. `own_value_forced_swap`: the set holds two values and the source holds one of them. `own_value_comparison_unproven`: the key and the leak checks disagree about a small set. On the whole-frame and pandas routes the error names the table and column. On the native route it names neither. No error quotes a value.

The pool byte budgets now count each masking pool's own-value index. A pool that fitted before can now exceed its budget even when no row draws its own value. It then refuses with `pool_exceeds_cache_budget` (pool cache) or `out_of_core_faker_pool_budget_exceeded` (out-of-core).

Composite members follow in a later change. `SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect self-picked values to move back once.

### Fixed (exact Arrow-to-pandas read, EXACT-READ, 2026-12-22)

A stored pandas index no longer comes back as a data column, and an integer column with nulls keeps every digit. `table_to_pandas_exact(table)` is the new experimental public read; `generated_table_to_pandas` calls it.

### Added (`keep: [state]` for address groups, GEO-KEEP G2, 2026-12-22)

`composite_city_state_zip` and `composite_address` take `provider_config: {keep: [state]}` on the masked members, with `state` declared as a `passthrough` column outside the group. The state is delivered exactly as the source had it, including its Arrow type, and city and zip come from a row of that state. A null or unknown state stays as written and its row draws from the whole table. Three pending reasons: `plan/composite_keep_invalid` (the config check refuses a bad `keep` before any source is read), `warning/locality_keep_unknown_value` and `warning/locality_small_candidate_set` (both are counts of rows, never a value).

#### Changed (address draws leave out the source row's own values, GEO-KEEP G2, 2026-12-22)

In framed masking with `composite_address` and `composite_city_state_zip`, the draw leaves out the rows of the source row's own city and zip, and the source state on a full mask, and a masked street is never the source street. Generation has no source locality to leave out. A masked address can change from the 0.28.19 output, and a full mask no longer returns the source state. The framed draw of the two address generators takes the typed `member_sources` of every role, so a call with `frames` and no member sources is refused with `deterministic_requires_source_and_seed`. The post-run determinism sample includes a kept role in the source tuple.

#### Changed (a composite column its group does not write is refused, GEO-KEEP G2, 2026-12-23)

A column whose provider is a composite under the registry of the run must be written by the group it runs in. A column the group does not write, or a `composite_custom` bundle whose columns cannot be read, is refused with `runtime/composite_output_column_missing`: as `PlanCompileError` at `decoy validate`, and as `ExecutionError` at every run, before any output. This includes a foreign-key child, which the earlier handler check never saw. A plan handed straight to an execution adapter is judged the same way, with the registry the adapter is given. `compile_plan` takes `registry=` (the default registry when omitted) for its keep-group and wiring checks, so a composite name rebound to a scalar backend is checked as a scalar. The plan gains an optional `per_group_member` block under a table's seeds, written only when a child column of a multi-column foreign key names a provider.

### Changed (parent_window_respected binds dates by type, NO-INFER-DATES, 2026-12-22)

`parent_window_respected` now binds the parent window start, the parent window end and the child date one by one, from each field's own Arrow type. A date or timestamp field needs nothing. A text field needs its strptime layout in `params.window_start_format`, `params.window_end_format` or `params.child_format`. A number needs its unit (`day`, `s`, `ms`, `us` or `ns`) in `params.window_start_unit`, `params.window_end_unit` or `params.child_unit`. Before, the first cell chose the parser, so integer bounds such as 1000 and 3000 with a child of 2000 passed as timestamps.

A field with no declaration is refused with the new reason code `runtime/validator_date_binding_undeclared`. The message names the table, the column and the param to add, and holds no cell value. A text cell that misses its layout is a finding, as an unparseable date was before. The validator no longer imports pandas.

The out-of-core `bucket_perturb` decline code still says "autodetect". Renaming it is left for a later change.

### Added (pandas-import and run-time inference sentries, NO-INFER-SENTRY, 2026-12-22)

Two test guards freeze today's pandas use and run-time type inference so neither can grow. `tests/sentry/layout/test_no_pandas_import.py` counts pandas imports and `to_pandas` or `from_pandas` conversions in `src/`. `tests/sentry/layout/test_no_runtime_inference.py` counts calls that guess a type from cell values in the run-time packages. Each reads one baseline under `tests/sentry/baselines/`, which may only shrink. No behavior change.

### Added (RunTuning.from_json, PF-E2c, 2026-12-22)

`RunTuning.from_json` builds a `RunTuning` from a decoded JSON object. It refuses a value that is not an object, an unknown field, and a value that is not a boolean, and its error never contains the offending key or value. The isolated worker and the audit replay scripts now use it, so the two readers can no longer disagree. The audit and bench scripts pass `tuning=` instead of the six run keywords.

### Fixed (nullable integer source columns stay exact when read, EXACT-PRODUCED-INTS E8, 2026-12-22)

A source integer column with a missing value was read into pandas as `float64`, so an integer above 2**53 could round before any strategy ran. Each scalar integer data column with a null is now reread using the matching nullable pandas dtype, with the same width and signedness (`int8` becomes `Int8`, `uint64` becomes `UInt64`). Resident and sequential memory pricing counts that reread when the conversion shape is known. One rule now decides which pandas footer is valid after a projection, and conversion, index lookup, output assembly and pricing all use it. A stored pandas index stays the index: it no longer comes back as a data column when other fields were projected away. A footer that the converter discards names no index and no longer stops the read.

### Fixed (run_pipeline_isolated accepts tuning=, PF-E2c, 2026-12-22)

`run_pipeline_isolated` could not pass a `RunTuning` to its worker: the object is not JSON, so the call failed before the worker started. The call now sends the six `RunTuning` fields to the worker, which rebuilds the object before it calls `run_pipeline`. A missing `tuning` and `tuning=None` stay different on the wire. A plain dict for `tuning` is refused, and so is a payload with an unknown field or a value that is not a boolean; the error never contains the offending key or value. A `RunTuning` subclass sends only its base fields. The same applies to `run_job_with_governor` and `probe_peak_bytes`, which forward their keywords.

### Security (lightgbm advisory exception, SEC-SCANS, 2026-12-22)

The nightly pip-audit now ignores CVE-2026-92786 in lightgbm, which has no fixed release. The engine never calls pred_contrib or SHAP, which the CVE needs; it loads its bundled pack, or a caller pack that must carry a valid HMAC signature. The ignore sits in one reviewed file, `.github/security-ignores.toml`, and the sentry fails when an entry is incomplete, unused, or past its 2027-02-01 review date.

### Changed (locality index and kept-state coherence check, GEO-KEEP G1, 2026-12-22)

The `us_zip5_city_state` table gains one locality index (scope, candidates, block) with state-scoped candidate selection. The address generators do not use it yet, so generated and masked addresses do not change.

The post-run composite coherence check changes. It now requires keep roles and a passthrough state column before it accepts a kept state, and it checks the masked output cells in their existing types. A row with a null kept state was skipped before; it is now counted when city and ZIP are present, and it fails if that pair is not in the locality table. A ZIP that is not text gets a full in-scope scan instead of the ZIP prefilter. The coherence report and its pass or fail result can therefore change.

### Fixed (formula results keep large integers beside a missing value, EXACT-PRODUCED-INTS E7, 2026-12-21)

`formula` mapped the column with `Series.apply`, so an integer result beside a null was read as `float64` and rounded above 2**53. Each row is now evaluated once from its original Python value (a draw-free `formula` over a categorical source evaluates each category once, including unused ones, as before) and the results go through the shared exact-value boundary: a signed result with a null is `Int64`, one past int64 is `UInt64`, a null-free result is `int64`, and a result of 2**63 or more is `uint64`. An integer too large for a float, beside a float, stays an exact object cell in the frame; if that mixture is still there when the output table is built, the job stops with `masked_output_not_convertible` instead of rounding. A list-valued source cell is a value, not a missing cell. A categorical source keeps pandas' per-category mapping and a one-to-one mapping stays categorical, with the same category order. An empty nullable integer source keeps its object dtype. Keyed draws are unchanged: one source value still gets one draw in any row order.

### Changed (full GeoNames locality table, GEO-KEEP G0, 2026-12-21)

The shipped table `us_zip5_city_state` now holds 40,977 rows for 50 states and DC, from GeoNames
postal codes (CC BY 4.0). It has the columns `id`, `zip`, `city`, `state` and `state_name`. The
`population` column is gone, so a `joint_mask` that lists it is refused with
`joint_mask_column_not_in_reference`.

The three address composites read this one table, and `us_localities.csv` is deleted. Every masked
and generated address changes, and so does every `joint_mask` output on this table. `geo_generalize`
with a `state` level now finds the state of any ZIP in the table.

`NOTICE` carries the GeoNames credit. `scripts/reference_tables/build_us_zip5.py` rebuilds the
table from the committed snapshot. Each shipped table has a SHA-256 pin in the registry.

### Changed (pool byte budgets count the own-value index, NO-OWN-VALUE S2, 2026-12-21)

A masking `faker` pool now keeps an index of its values (its own-value set), built once when the pool enters a byte budget. Both budgets count it: the pool cache (`pool_exceeds_cache_budget`) and the out-of-core faker pool allowance (`out_of_core_faker_pool_budget_exceeded`). A run that sat close to either budget can now refuse where it ran before. The pre-build floor for the out-of-core pool is the larger of the build peak and the finished pool plus its index. No output changed at that step: nothing read the index yet.

Computed `random_choice` and `random_int_range` arguments are parsed once per distinct call (a memo of 256 specs) instead of once per batch.

### Fixed (a failed cell leaves the frame where its row error drains, EXACT-PRODUCED-INTS E6b, 2026-12-21)

A `code_set` column over an integer source could not be assembled when one cell failed to mask and another succeeded: the kept integer and the new text were one mixed column, so the job stopped with `masked_output_not_convertible` before quarantine could remove the failed row. The pandas routes (full frame, sequential, the gated `when:` write and the chunked oracle) now set a failed cell aside at the one point where its row error is drained. The cell is missing in the frame from then on, so a later node, a validator, the assembler and a public `run` never read it as a masked value; this also closes a copy of a failed cell through a `derived` column or a `derived_aggregate`. With a covering quarantine trigger the row goes to quarantine with its exact original value (including integers above 2**53 and up to the unsigned 64-bit limit) in the failed column, and the main output keeps its other rows in order. Without one, the job raises `RowErrorsFailedError` before anything is published. A REMAP orphan whose parent handler cannot mask its key now reports the failure on the child row and key column it came from. A REMAP key with two failed components reports each one on its own child column. Two new pending reasons, `runtime/orphan_remap_row_error_unmappable` and `runtime/when_gate_row_error_unmappable`, refuse a row error that names a row outside its copy.

## [0.28.19] - 2026-12-21

### Breaking for consumers

- masked output changes once for the rules below. A run that succeeds can deliver different values than 0.28.18. `SEED_PROTOCOL_VERSION` does not change
  - a composite group (`coherent_with`) now keys on the complete tuple of its source members, so a difference in any member can change the bundle. 0.28.18 keyed a group that wrote `deterministic: true` on its first sorted member only, and drew any other group from the job seed without reading the source. A group with no namespace and no binding now takes a kind scope, so two tables with the same roles link. A whole-group binding now applies in any member order
  - `code_set` in `mode: gen` keys on the source value and the full mask key, where it used the row position and the first 8 bytes of the key
  - a `formula` that names `randint`, `choice`, `random` or `gauss` seeds each cell from the mask key, the scope and the source value, where it used the table, the column and the row number
  - a `nested` child changes on two paths. A `namespaces:` or relationship binding now reaches a child that wrote no namespace and used its strategy default. A single-form child namespace, which 0.28.18 ignored, now takes effect with or without a binding. The `faker` and `categorical` children already keyed on the source value; only their scope moves
  - over an integer column that holds a null, `code_set` mask keys the integer as `"7"`, not `"7.0"`, and a drawing `formula` evaluates `7`, not `7.0`
  - a nested `hash` or `code_set` child keeps an integer leaf above 2**53 exact when another leaf in the batch is a float, so its output changes once. No null or namespace change is needed for this
  - a sliced `list_view` or `large_list_view` source column delivers its real rows. With pyarrow 24, 0.28.18 read those rows as `None`
- a composite group refuses more configs. `deterministic: false` on a member is refused with `config/faker_requires_value_key`. The group needs the mask secret: a run with none is refused with `keyed_strategy_requires_secret`. Conflicting namespace claims raise `namespace_ambiguity` in two new cases: a namespace written on a member that does not list `coherent_with`, and a binding that names the members in a different order. Remove `deterministic: false`, set the mask secret and make the claims agree
- a `nested` column that writes a namespace different from its binding is refused with `namespace_ambiguity`, and a single-form child namespace that is blank, null or not a string is refused with `nested_rule_namespace_invalid`; before, the single-form child namespace was ignored. Make the namespaces agree or remove one
- `CarrierError`, `TransformError`, `DpError` and `DpBudgetError` now subclass `CodedRefusal` and take `(code, /, *, column=None)`. In 0.28.18, `CarrierError`, `DpError` and `DpBudgetError` took `(*, code, message)` and `TransformError` took `(code, message)`. A call that passes `code` by keyword or passes `message` raises `TypeError`. `code` must be a registered `ReasonCode` symbol from `decoy_engine.reasons`. A plain string or an unknown code is stored as `decoy/unregistered_reason`, and the column is then dropped. A column name that fails the run-result name check is stored as `None`. The text is `[code] column 'name': ` followed by the registry summary and a fixed hint. The `[code]` prefix stays, and `TransformError` now has it too. The free text of 0.28.18 is gone, so read `.code` and `.column`. A concrete family cannot be subclassed, and a new subclass of `CodedRefusal` may declare only `HINTS`
- public DP and transform entries now raise a coded refusal (`quality/dp_input_malformed`, `quality/dp_fit_failed`, `runtime/transform_failed`, `runtime/derive_result_length_mismatch`) where a pandas, numpy or OpenDP error reached the caller. An `except` clause for those foreign types no longer catches the failure. Catch `CodedRefusal` (new, exported from `decoy_engine` and `decoy_engine.reasons`)
- the text of `ExecutionError` and its subclasses and of `PlanCompileError` (with `NamespaceConfigError` and `DateShiftWindowError`) is now the reason registry summary of the code, with no `[code]` prefix and no table, column, header, type, value or count. `message=` is still accepted and dropped. A code the family does not know is stored as `decoy/unregistered_reason`. Code that parses the message must read `.code` and the checked fields (`column`, `path`, `strategy`, `cleanup_state`, `table`, `chunk_index`, `detail`). The `column` of an `ExecutionError` is `None` when the name fails the run-result name check. A subclass of either family that defines `__str__`, `__repr__`, `__reduce__`, `__reduce_ex__` or `args` raises `TypeError` when the class is defined. `PlanCheckError` for a config reason keeps its `config` namespace where it carried a plain string
- a strict text key that holds a lone surrogate (for example a nested JSON leaf `"\ud800"` under a value-keyed child) now raises `UnreadableCellError` (`runtime/cell_unreadable`, a `ValueError`) where it raised `UnicodeEncodeError`. The job fails in both versions, but `except UnicodeEncodeError` or `except UnicodeError` no longer catches it. `except ValueError` still does
- a forced out-of-core run that is not compatible still reports the code of the compatibility check, as 0.28.18 did (for example `out_of_core_no_relationships`). Fifteen of those codes were plain strings and are now registered `runtime` reasons with the same wire spelling, so `.code` still compares equal to the string. The error text is now the registry summary of the code (for example `Out of core no relationships.`), not the message of the check
- derived integers, a nullable integer, a nested integer list, and a `faker`, `redact` or `joint_mask` integer beside a null now keep their exact type where 0.28.18 gave `float64` or `double` and rounded anything above 2**53: `Int64` or `UInt64` with a null, `int64` or `uint64` without one. A `list<int64>` source with a null leaf is read as Python integers and `None`, not floats. A nested `redact` with `redact_with: 7` on `$.x` writes `{"x": 7}` where it wrote `{"x": 7.0}`. A gated nested integer write that a later node only reads now delivers the proven type, for example `list<int32>` where 0.28.18 delivered `list<int64>`. A `code_set` row whose lookup fails keeps its exact integer until it is quarantined; the codes of successful rows are still text. A reader that expects `double` there, or a pandas frame of `float64`, must accept the integer type. A computed integer `random_int_range` over a column with no source value is `int64` where it was a null-typed column, and a float `categorical` label column takes the Arrow type its label kind names
- a `when`-gated text `categorical` column is always `string`, whatever the gate matches. A single output text value of 2 GiB or more, kept from the source or picked as a label, is refused with `chunked_schema_mismatch`. 0.28.18 could deliver it in a `large_string` column. A column of many smaller values still delivers as several `string` arrays, and a large source value that the gate replaces with a short label still delivers
- a `derived` expression changes in these ways. A comparison with an integer above 2**24 is exact. Arithmetic on a `Float32` column runs at 64 bits. `c == 0.1` on a `Float32` column is now false (it was true). A native Python float or a float literal divided or floor-divided by zero gives a signed infinity or NaN; this case failed the run in 0.28.18. Integer-only `1 / 0` and `1 // 0` still fail. Unsigned subtraction goes below zero and does not wrap: `c - 9223372036854775814` with `c = 2**63 + 5` gives `-1`
- `derived` bounds clip exactly. An integer bound above 2**53 is not rounded, and a `Float32` result is now clipped by its bounds. A float clipped by an integer or decimal bound lands on the nearest float inside the interval. When the interval holds no float, the row fails with a fixed reason. A bound that is not a number, or an integer past the interpreter's digit limit, is refused with `derived_bounds_invalid`
- an object column whose integers no single Arrow type holds exactly (an integer a float cannot represent beside a float, or integers that fit neither `int64` nor `uint64`) is refused with `runtime/masked_output_not_convertible` (`generation_value_type_mismatch` in a generated derived column). The same refusal now covers a gated nested integer write whose cells fall outside the proven type
- the `mask.formula` reference provider `MaskFormulaProvider` still takes one `DrawSite`; get it with `provider_for("mask.formula")` from `decoy_engine.execution.native._draw_site_providers`. `row_seed` is now `value_seed`. It, `rng` and `partitioned_draw` take `(mask_key, namespace, canonical_value)` in place of `identity` and `r`. `transforms.formula.row_seeds` is replaced by `value_seeds`, which takes `canonical_sources` in place of `rows`. Pass `faker_key_bytes(value, surrogatepass=True)` of each non-null source, as the engine does. The `"formula/" + identity` namespace is gone

### Changed (breaking, nested; MASK-VALUE-KEYED S6, 2026-12-21)

A `nested` child now takes its scope in this order: its own `namespace` (in the single form or in a rule), then the column's resolved namespace, then the default of its strategy. A binding from a `namespaces:` block or a relationship reaches the children of a nested column that wrote no namespace of its own. A nested column that writes a namespace different from its binding is refused with `namespace_ambiguity`, as `faker` and composite columns are. A single-form child namespace that is blank, null or not a string is refused with `nested_rule_namespace_invalid`, as a rule's was.

Output can move once in two cases: a binding now reaches a nested child that used its strategy default, or a single-form child namespace that was ignored now takes effect. Nothing else in a nested job changes. `SEED_PROTOCOL_VERSION` does not change.

The draw-site catalogue entries for `mask.categorical_deterministic`, `mask.faker`, `mask.code_set` and `mask.formula` now describe the value-keyed draws of S2 to S5, and `mask.formula` is keyed on `source_value`. A new sentry fails when a value-replacing mask draw is keyed on a row. `docs/strategies.md` gains a nested section and drops the position-draw text for faker.

A text key that holds a lone surrogate (for example a nested JSON leaf `"\ud800"`) is now refused with `runtime/cell_unreadable`. The message is fixed and carries no part of the value. Before, the raw encode error reached the caller with the character in its text.

### Changed (breaking, formula; MASK-VALUE-KEYED S5, 2026-12-20)

A `formula` that names `randint`, `choice`, `random` or `gauss` now seeds each cell from the mask key, the scope and the bytes of its source value. It used to seed from the table, the column and the row number. One value gets the same draws, and so the same output, in every row, order, subset, chunk and table that shares the key and scope. A column with few distinct values gives few distinct outputs. The scope is the column's written or bound namespace, else `mask.formula`.

Output moves in two cases:

1. Every drawing formula job changes once, even a column with no nulls, because the seed now uses the value bytes and not the row number.
2. A drawing formula over an integer column that holds a null now evaluates the integer, where the widened float gave `7.0`. `len(str(value))` of `7` is 1, not 3, and the draw no longer depends on a null elsewhere in the column.

A formula with no draw function keeps its bytes and still reads the widened float. `drawing formula` joins `scalar_reads_live`, so the column stays an exact nullable integer in the frame. The reference provider for `mask.formula` has `value_seed` in place of `row_seed`, and `value_seed`, `rng` and `partitioned_draw` take `(mask_key, namespace, canonical_value)`. `transforms.formula.row_seeds` is replaced by `value_seeds`. A text cell that holds a lone surrogate still delivers. No new error text. `SEED_PROTOCOL_VERSION` does not change.

### Fixed (faker pools keep large integers beside a missing value, EXACT-PRODUCED-INTS E5, 2026-12-20)

`faker` wrote the picked pool values through a Python list beside the source's missing cells, so pandas read an integer pool with a null as `float64` and rounded anything above 2**53. The picks now go through the shared exact-value boundary: a signed pool with a null is `Int64`, an unsigned one past int64 is `UInt64`, and a null-free pool stays `int64` or `uint64`. Text and float pools are unchanged. A numeric faker column with a null in one chunk no longer comes out as `double` next to an `int64` chunk. Float `categorical` labels are now built with the Arrow type the label kind names. A computed integer draw (`random_int_range`) over a column with no source value keeps its declared `int64` type in the output instead of becoming a null-typed column. A pool of mixed sign, such as 7 and 2**63 + 5, gives one `uint64` column in every chunk, so whole-frame and chunked runs agree.

### Fixed (public refusals no longer quote submitted values, F31-AUDIT--V1FIX-ENG, 2026-12-19)

- A failed `filter` or `derive` expression, or a `filter` that does not return booleans, now raises `TransformError` with the reason registry's fixed text and no expression. A literal such as an email or a URL password is never in the message, `args`, `__cause__` or `__context__`.
- `check_dp_fit_request` and `fit_dp_snapshot` refusals for `carrier`, `kind`, `epsilon`, `delta`, `numeric_bins`, number bounds and the epsilon budget ceiling name the column and the allowed choices. They no longer quote the rejected value.
- `CarrierError` now builds its message from the reason code, the column name and a fixed phrase. A negative `row_count`, or a validity, values or text length that does not match the declared count, is refused without the submitted number. An unreadable bound and a derive result that Arrow cannot convert no longer chain the underlying error.
- The four coded public refusals (`CarrierError`, `TransformError`, `DpError`, `DpBudgetError`) now take `(code, /, *, column=None)` and build their whole text from the reason code, an approved column name and fixed guidance. The text keeps the `[code]` prefix. The free-text `message` argument is gone, and `code` must be a registered `ReasonCode` symbol. Public DP and transform entries refuse a foreign failure (a pandas, numpy or OpenDP error) with a coded, chain-free refusal: `quality/dp_input_malformed` and `quality/dp_fit_failed` for DP inputs and fits, `runtime/transform_failed` for transforms, and `runtime/derive_result_length_mismatch` for a derive whose result length differs from the table.
- `CodedRefusal`, the base class of `CarrierError`, `TransformError`, `DpError` and `DpBudgetError`, is exported from the engine root as `decoy_engine.CodedRefusal` (and from `decoy_engine.reasons`), so a caller can catch every coded public refusal with one class.
- The `column` field of an `ExecutionError` now passes the same name check as the run result. A name that fails it, such as a credential-shaped source key or file header, is stored as `None`.
- A public refusal boundary no longer reads the exception its caller was already handling. `ReleaseLedger.charge("x", epsilon=-1)` called inside an `except MemoryError` block raises its fixed `ValueError`, not a `MemoryError`. A memory failure raised inside the operation still comes out as a fresh `MemoryError`.
- `ExecutionError` and its subclasses and `PlanCompileError` (with `NamespaceConfigError` and `DateShiftWindowError`) now carry the reason registry summary of their code as their whole text, with no `[code]` prefix and no table, column, header, type, value or count. A chunk-join mismatch, a later-chunk schema drift, a work-order cycle, a short pre-mask snapshot and an invalid count knob no longer echo a credential-shaped name or value. Read `.code` (a registered `ReasonCode`) and the checked fields (`column`, `path`, `strategy`, `cleanup_state`, `table`, `chunk_index`, `detail`).
- `validate_plan` builds `PlanCheckError` for every caught failure in one place: the code resolved by the raising family, the path only when every segment is an approved name, and the message from the checked renderer.
- A config reason raised by a plan check (`mask.formula_invalid`, `mask.text_mask_detector_unknown`, the generate option codes) now keeps its `config` namespace instead of a plain string.
- A code those families do not know, such as an unregistered string, is stored as `decoy/unregistered_reason` and the supplied token is dropped.
- The output-type cast refusal (`runtime/output_type_cast_failed`) and the chunked passthrough refusal (`runtime/chunked_passthrough_value_unrepresentable`) now name the column in `.column`, since the text no longer does.
- Ten DP snapshot refusals are now registered reasons: `plan/dp_release_id_conflict`, `plan/dp_snapshot_budget_malformed`, `plan/dp_snapshot_carrier_invalid`, `plan/dp_snapshot_column_block_schema_mismatch`, `plan/dp_snapshot_column_schema_mismatch`, `plan/dp_snapshot_kind_not_dp_eligible`, `plan/dp_snapshot_missing_release_id`, `plan/dp_snapshot_not_dp_fit`, `plan/dp_snapshot_provenance_uncertified`, `plan/dp_snapshot_query_count_mismatch`. Their wire codes are unchanged, and the plan check reports them by symbol.
- Fifteen out-of-core compatibility refusals are now registered reasons: `runtime/out_of_core_child_dispatch_unsupported`, `runtime/out_of_core_composite_fk_chain_unsupported`, `runtime/out_of_core_composite_fk_scalar_child_unsupported`, `runtime/out_of_core_composite_group_uncovered`, `runtime/out_of_core_cross_row_strategy_unsupported`, `runtime/out_of_core_dynamic_output_type_unsupported`, `runtime/out_of_core_fk_arity_mismatch`, `runtime/out_of_core_no_relationships`, `runtime/out_of_core_non_scalar_work_unsupported`, `runtime/out_of_core_parent_namespace_missing`, `runtime/out_of_core_relationship_cycle_unsupported`, `runtime/out_of_core_row_error_strategy_unsupported`, `runtime/out_of_core_self_referential_fk_unsupported`, `runtime/out_of_core_when_predicate_unsupported`, `runtime/out_of_core_whole_column_aggregation_unsupported`. Each keeps its wire spelling. A forced out-of-core run already reported the code of the compatibility check; that code is now a registered `ReasonCode`, and the error text is its registry summary.

### Fixed (a `code_set` column keeps the original integer of a failed row beside a null, EXACT-PRODUCED-INTS E6, 2026-12-20)

A `code_set` row whose lookup fails keeps its original cell until the row is quarantined. When every such cell was an integer and another row was null, pandas made a `float64` column, so an integer above 2**53 was rounded and one at or above 2**63 changed type. The handler now builds the column from the original cells through the shared exact-value entry, so the integer reaches the row error step unchanged. Valid rows keep their code, a null stays null, and an empty chunk is still a string column. The row error carries the row index and the fixed reason, never the cell.

### Fixed (a later read keeps the type of a gated nested write, EXACT-PRODUCED-INTS E3, 2026-12-20)

A gated write of a nested integer column (`formula` with a `when:` over a `list<uint64>` column, for example) proves the whole column. A later node that only read that column dropped the proof, and the job then refused with `masked_output_not_convertible` when the cells held an unsigned value above the signed range beside a null, or delivered a wider type than the one proven (`list<int64>` for `list<int32>`).

A read now keeps the proven Arrow type and drops only the recorded values. The output takes every value from the final frame, so a cell a later node changed is delivered as changed, at the proven width. This holds for a list, large list, fixed-size list and struct built only from these, with an integer at every leaf. A map, a list view, a dictionary and any struct that holds a non-integer field keep their earlier path.

Each cell is checked against the proven type before Arrow builds the column, with no type inference and no float round trip. A float (including `1.0` and `NaN`), a bool, an integer outside the proven width, a wrong fixed-list length and a struct key the type does not name are refused with `masked_output_not_convertible`, naming the column and no value. The refusal carries no cause or context. No rule, draw or row order changes.

### Changed (breaking, code_set; MASK-VALUE-KEYED S4, 2026-12-20)

`code_set` in `mode: gen` now picks its code from the source value and the full mask key, never from the row position. For one corpus and namespace, a value gets the same code in every row, order, subset and table that shares the rule, key and corpus. A column with few distinct values now gives few distinct codes, and code frequencies in the source carry into the output. With `chapter_preserve`, the source text still picks the chapter and the excluded code before the draw. Without it, gen can return the source code itself for the same fixed share of distinct values on every repeat.

Output moves in three cases:

1. Every `code_set` gen job changes once, even a column with no nulls, because the draw now uses the value bytes and the whole key where it used the row number and the first 8 bytes of the key.
2. `code_set` mask on an integer column that holds a null now keys the integer as `"7"`, where the widened float gave `"7.0"`. The code for `7` no longer depends on a null elsewhere in the column.
3. A `chapter_preserve` job on such a column that was refused with `code_set_chapter_absent` on `"7.0"` can now deliver.

`code_set` is added to the one test that keeps an integer column exact in the frame (`scalar_reads_live`). Both modes memoize one answer per distinct value, keyed on the text and the value bytes, so an integer 7 and the string `"7"` are two keys. A text cell that holds a lone surrogate still delivers: `faker_key_bytes` takes a `surrogatepass` option, which `code_set` and the drawing `formula` use. The chunked and out-of-core routes keep declining gen. A nested `hash` or `code_set` child now keeps an integer leaf exact when another leaf in the batch is a float, so its output for an integer above 2**53 beside a float changes once. No new error text. `SEED_PROTOCOL_VERSION` does not change.

### Fixed (redact and joint_mask keep large integers beside a missing value, EXACT-PRODUCED-INTS E4, 2026-12-19)

`redact` (a nested child, or the fallback for a column Arrow cannot read) and `joint_mask` wrote their results through a Python list, so pandas read an integer beside a missing value as `float64` and rounded anything above 2**53. Both now build the column from the original values: an integer column with a missing cell is `Int64` (or `UInt64` past the signed range), and a null-free one is `int64` or `uint64`. A nested `redact` with `redact_with: 7` on `$.x` writes `{"x": 7}` where it wrote `{"x": 7.0}`. A `redact_with` integer outside int64 is still refused by the Arrow kernel before this step.

### Changed (breaking, composite groups; MASK-VALUE-KEYED S3, 2026-12-18)

A composite group is value-keyed as a whole. Each member is a `faker` rule that draws by source value from the mask key, and the group keys on its complete source tuple in provider-role order, so a difference in any member can change the bundle. A null member stays null, and a row whose members are all null delivers a null bundle. Masking output of every composite changes once, including one that writes `deterministic: true`. `deterministic: false` on a member is refused with `config/faker_requires_value_key`, and a composite needs the mask secret.

A group with no `namespace` and no binding takes the kind scope `kind/<composite provider>/default/10000/<digest>` in place of `composite/<table>/<members>`, which held the table and column names. Two tables with the same roles link. A `namespaces:`, relationship or profile binding of the whole group, in any column order, outranks that default. Conflicting claims raise `namespace_ambiguity`, now also when a namespace is written on a member that does not list `coherent_with`, or when a binding names the members in a different order.

The masking handler no longer has a `job_seed` branch. `generate_bundle` takes an optional `frames` argument (framed bytes, one per row) beside `source`, and its scalar `source` path keeps its results while now keying floats and timezone-naive timestamps. Reads of a composite in the column-access declaration cover every group member.

#### Changed (exact integers in the frame, MASK-VALUE-KEYED S3, 2026-12-19)

A null-bearing integer column that a deterministic Faker, an ungated hash or a composite group reads now stays an exact nullable integer in the working frame, so a value above 2**53 keys exactly whatever runs before it. The separate copy of the source integers is gone. A `when:`-gated write into such a column follows the GATED-TYPE-LEAK rule: the column ingests exact as a gated-write target, a zero-match gate and an integer or whole-float write deliver `int64` with the untouched values exact, and a bool or a fraction beside the retained integers is refused with `gated_string_output_on_numeric_unsupported`, naming no value. Example: source `[2**53, 2**53+1, 7, null]` with a gate that selects only the 7 and writes 10 delivers `int64 [2**53, 2**53+1, 10, null]`.

A formula, FPE or other non-keyed reader of such a column that no gated write targets and no `derived` expression reads still sees float64 with NaN (`str(value)` gives `"7.0"`) until a whole-column write replaces the column. After a gated write targets it, the reader sees the integers (`"7"`), whether or not the gate matched a row.

### Fixed (a nested integer column keeps large integers beside a null, NESTED-SOURCE-EXACT, 2026-12-19)

A source column such as `list<int64>` that held a null inside one of its lists was read into pandas as `float64` for every cell, so each integer above 2**53 was rounded. The same happened for a list inside a struct, a `large_list`, a `fixed_size_list`, a list of lists and an unsigned list. A gated write over such a column (`formula` with a `when:`) then refused or returned the rounded integer.

The source read now rebuilds only these columns: a list-like or struct column with an integer leaf under a list and a null in that leaf. A cell that holds a null integer becomes an `object` array of Python integers and `None`. A cell with no null keeps the integer array pyarrow gives, and a column with no null leaf is not reread. Nested formula math on a cell that holds a null integer now gives Python integers, so the output type follows the source integer type and not `double`.

A list view (`list_view` or `large_list_view`) column is now read exactly as well. pyarrow 24 read a sliced list view with its real rows as `None`, which lost data in any read of such a column. The source read rebuilds every list view as a list before pyarrow converts it, including a view inside a list, a struct or a map.

### Fixed (when-gated categorical admits large_string text, ENGINE-REPIN--GATED-LARGE-STRING, 2026-12-19)

A whole-frame run no longer refuses a `when`-gated `categorical` rule with string labels over a
`large_string` source. The shared admission table now takes both text widths, so the whole-frame and
chunked routes agree. Numeric sources under string labels are still refused with
`gated_string_output_on_numeric_unsupported`.

The column type of a `when`-gated text categorical no longer depends on how many rows the gate
matches, the pandas storage of the column or the chunk boundaries: it is always the label type
(`string`), on the whole-frame and the chunked route. A column that holds more than 2 GiB of text
is written as several `string` arrays. A single output text value of 2 GiB or more is refused with
`chunked_schema_mismatch`, whether the gate keeps it from the source or picks it as a label. A large
source value that the gate replaces with a short label delivers.

### Fixed (a `derived` column keeps large integers beside a missing value, EXACT-PRODUCED-INTS, 2026-12-19)

A `derived` expression that gave an integer on one row and a missing value on another produced a `float64` column, so an integer above 2**53 was rounded and one at or above 2**63 changed type. The handler now builds the column from the original integers: `int64`, or `uint64` past the signed range, and a nullable integer array when a row is missing. The value and the missing rows reach the output exactly, and a later `derived` reader of that column sees the exact integer, including an unsigned one.

The final conversion to Arrow now checks object columns first. Integers that no single Arrow type holds exactly (an integer a float cannot represent beside a float, or integers that fit neither `int64` nor `uint64` together) are refused with `masked_output_not_convertible`, naming the column and no value. FK key arrays use the same integer range rule as the new shared helper; their errors and messages are unchanged.

#### Changed (one numeric model for `derived`, EXACT-PRODUCED-INTS E1, 2026-12-19)

The `derived` evaluator, its comparisons, functions and bounds now see only Python numbers. A NumPy scalar used to round a Python integer to its own width, so one mixed comparison could pick the wrong branch. Four results change, and the first three reach a masked `Float32` column (a pandas-written parquet file with `Float32` reads back as one):

- A comparison with an integer above 2**24 is exact. It was rounded to float32.
- Arithmetic on a `Float32` column (`c + 1`, `c * 2`) runs at 64 bits, in type and in value. It ran at 32 bits.
- A comparison with a float literal compares the stored float32 value exactly, so `c == 0.1` is now false. It was true.
- Division and floor division of floats follow IEEE on every route: a zero divisor gives a signed infinity or NaN. A native float or literal division by zero used to fail the run. Integer-only `1 / 0` and `1 // 0` still fail.

Bounds are parsed once and clipped exactly. A quoted integer bound (`"9223372036854775809"`) stays an exact integer. A float32 result is now clipped by its bounds, which it skipped before. An integer past the interpreter's digit limit, or text that is not a number, is refused as `derived_bounds_invalid` without echoing the value. An inverted interval is compared exactly and refused without the numbers. A float clipped by an integer or decimal bound lands on the nearest float inside the interval, and an interval with no such float fails the row with a fixed reason. A `Float32` column with no missing cell stays `float32` when it is selected unchanged.

A derived column in generation keeps exact integers: `int64`, or `uint64` past the signed range, with the null rows in place. Integers that fit neither together, or an integer a float cannot hold beside a float, are refused with `generation_value_type_mismatch`.

## [0.28.18] - 2026-12-18

### Breaking for consumers

- outside a composite group, `faker` output in the `unique`, `match_source_cardinality` and `scale_source_cardinality` modes and `categorical` masking output change once: these rules now draw from the pool by a mask-keyed value, not by row position. A run that succeeds can still deliver different values than 0.28.17. A rule inside a composite group keeps the positional draw
- the supported Python is now 3.12 only (`requires-python` is `>=3.12,<3.13`); installs on 3.10 and 3.11 refuse. The DuckDB ceiling is also lower: 0.28.17 allowed `duckdb<2.0` and this release needs `duckdb<1.5.5`, so an environment pinned to DuckDB 1.5.5 or later cannot install it; pin DuckDB below 1.5.5
- a masking `faker` rule outside a composite group with `deterministic: false` is refused with `config/faker_requires_value_key`, and `categorical` with `from_profile: true` is refused; remove both options, and give such a `categorical` rule a nonempty `provider_config.categories` list
- these rules now need the mask secret, and a run with none is refused with `keyed_strategy_requires_secret`: outside a composite group, a `faker` rule in the `unique`, `match_source_cardinality` or `scale_source_cardinality` mode, every `categorical` rule, and `faker` or `categorical` children of a `nested` column. Removing `deterministic: false` is not enough for such a job; set the mask secret
- in `scale_source_cardinality` mode at a scale of 1 or more, a run is refused with `uniqueness_impossible` when the fixed draws collide, even if the pool is large enough; below 1 it is refused when the distinct pool values drawn exceed the target
- a profiled compile that proves the pool is too small for a `unique`, `match_source_cardinality` or `scale_source_cardinality` (scale of 1 or more) column now raises `PoolCapacityError` with `uniqueness_impossible` at compile time. In 0.28.17, `unique` raised `PlanCompileError` with `pool_capacity_pre_flight_unique`, and `match_source_cardinality` deferred the check (or raised `PoolCapacityError` with `pool_too_small_for_source` under `on_pool_exhaustion="fail"`), so a match or scale job that compiled before can now fail to compile; catch the new error or enlarge the pool
- `categorical` labels must all be strings, all integers within int64, or all floats; a mixed list, a boolean label or an integer outside int64 fails validation
- a `when`-gated `categorical` rule with integer labels refuses an `int32` source with `gated_string_output_on_numeric_unsupported`, even when the gate matches no row; the source type must match the label kind (string, int64 or float64). No label kind admits `int32`, so cast the source to `int64` for integer labels. An Arrow `null` source is admitted with any label kind
- an explicit chunked call (`run_mask_chunked` or `run_mask_pipeline_chunked`) refuses a keyed `faker` or `categorical` rule whose `when` predicate reads a column that is not Arrow `string`, `large_string` or `null` (a numeric or boolean column, for example), with `chunked_faker_nondeterministic_when_not_supported` or `chunked_categorical_nondeterministic_when_not_supported`; drop the predicate or use the automatic route
- an all-null or empty `categorical` column now leaves in its label type (string, int64 or float64) instead of Arrow `null`; a reader that expects the `null` type must accept the label type
- a forced out-of-core run of `categorical` over a date, decimal, timestamp, float or dictionary source is refused with `out_of_core_strategy_unsupported`; the automatic route falls back to another route
- on PyArrow 26, reading a Parquet file with a repeated top-level column name and asking only for other, unique columns used to succeed; it now fails. Under permissive file access it raises `ArrowInvalid` ("the file has duplicate field names and cannot be read as a table"); under strict file access it raises `FileAccessReadError` with the field key. Rename the repeated column in the file or rewrite it
- the `explain_plan=True` block no longer has the `mode` and `reason` keys; read `route`, `route_reason` and `chunk_class` (the old `mode` held the chunk classifier answer). The `lane` of the `route` progress event is now `chunked` or empty, never a chunk class such as `pandas_fallback`
- the strict run-result writer accepts `native.state` values `native`, `arrow`, `python` and `mixed` only; writing `pandas` or `unified_slice` is refused. The reader still accepts documents that hold the old values
- an automatic linked job on the sequential route is now refused with `runtime/fk_sequential_capacity_exceeded` (exit 5) before any output opens when the lowest memory it can need is above the host or cgroup limit; 0.28.17 started such a job and let the host kill it. A forced `execution_mode="sequential"` is not checked. Give the job more memory, or split it
- a `when`-gated `redact` with an integer, float or bool literal now writes the literal's type into the selected rows, so a gated column of retained integers stays an integer column (for example `int64`, or the narrower or unsigned integer type the source had) where 0.28.17 gave `double`; a reader that expects `double` there must accept the integer type. A gated write that puts a float beside retained integers is accepted only when the float converts exactly to the retained integer type (`7.0` is stored as `7`); `7.5`, `-0.0` or a value outside that type's range is refused with `gated_string_output_on_numeric_unsupported`, and so are a bool beside an integer and an integer that `float64` cannot hold exactly beside retained floats; make the produced values match the kind of the retained values

### Erratum for 0.28.17

The default faker namespace (the kind scope `kind/<provider>/<locale>/<pool_size>/<config digest>`) and the mask-key seed for shared faker pools (S1b) shipped in 0.28.17, not in this release. A keyed `reuse` consumer on 0.28.17 sees no further output change from them on this upgrade.

### Fixed (a `when`-gated write over a different kind no longer quotes a source value, GATED-TYPE-LEAK, 2026-12-17)

A `when:`-gated `faker` (`random_int_range`) or `formula` over a text column, or the reverse, raised a raw `ArrowInvalid` that quoted a retained source value. The gated write now compares the produced values with the values the gate left and raises `gated_string_output_on_numeric_unsupported` with the two kind names and no value. It also refuses a bool beside an integer, a float that does not convert exactly to the retained integer type, and an integer that `float64` cannot hold exactly beside retained floats, so no value is rounded. Retained nulls stay in place, and a null-bearing integer column stays integer. A gate that selects every non-null row still replaces the whole column.

A `when:`-gated `redact` with an integer, float or bool literal now writes the literal's type, so a gated integer redact stays integer. A nested redact keeps its earlier JSON text. Two types of the same kind share a gated column through Arrow's common type, and a list or struct never changes the kind inside.

### Added (assembler refusal for an unstorable masked column, GATED-TYPE-LEAK, 2026-12-17)

New reason `runtime/masked_output_not_convertible` (registry 1.45.0). The output assembler raises it when a masked column holds values that no single Arrow type can store together, in place of a raw `ArrowInvalid` that quoted a source value. The message names at most the column.

### Added (checkpoint measurement, 1.1b RE1, 2026-12-10)

`decoy_engine.publication.measure_checkpoint(fd, name)` measures one open file with the same code that measures a publication unit. The caller opens the file and passes the descriptor and the base name; the function opens nothing and leaves the descriptor open. It returns an `Artifact` with the size, the SHA-256 and, for a `*.parquet` file, the footer row count. Any other file, such as a CSV, has `rows=None`. A file that cannot be measured raises `ValueError("checkpoint file cannot be measured")`, with no path or detail in the message. `decoy run --resume` will use it to compare a stored table with its record. Nothing changes for current callers.

### Fixed (value-keyed masking docs, KEY-ONE, 2026-12-18)

The key-derivation guide now says that a `faker` rule with `deterministic: false` still needs the
mask secret when it sets `allow_collisions: true`, and that `vault: true` needs a secret of its own.
The backend guide now says to set `deterministic: true` and a `namespace` on the outer `nested`
column, not on a `provider_config.rules[]` child, and that a deterministic `coherent_with` group keys its bundle by
the first member in sorted name order. The strategy reference now gives the provider-based default
`namespace`.

### Changed (breaking, faker modes, categorical, post-validation; MASK-VALUE-KEYED S2, 2026-12-16)

A masking `faker` rule is value-keyed in every cardinality mode, and `categorical` masking always draws from the source value and the mask key. `unique` and `match_source_cardinality` give each distinct source value its own pool value and refuse with `uniqueness_impossible` only when the pool has fewer distinct values than the column. `deterministic: false` on a masking `faker` rule is refused with `config/faker_requires_value_key`. `categorical` accepts floats and naive timestamps, and `from_profile: true` on it is refused. Post-validation judges `unique` and `match_source_cardinality` on the delivered rows only. Output of these rules changes once; no switch restores the old bytes. Post-validation warns `warning/cardinality_not_checked` when it cannot judge a `unique` or `match_source_cardinality` column on the delivered rows (a `when` gate).

An out-of-core `categorical` now admits only string, large_string and integer sources. A job with any other source type (date, decimal, timestamp, float, dictionary) falls back to another route automatically, and a forced out-of-core run refuses it with `out_of_core_strategy_unsupported`. An all-null or empty `categorical` column now leaves in its label type (string, int64 or float64) instead of Arrow `null`.

### Changed (reference docs for value-keyed masking, KEY-ONE E4, 2026-12-18)

`docs/security/key-derivation.md` now describes the value-keyed model: the mask key controls every masked value drawn by its source value, and the job seed does not key a value-keyed `faker` rule. `docs/execution-backends.md` has a route table for value-keyed `faker` and a Known limits section for the float source on the chunked route and for composite and `nested` columns. `docs/strategies.md` states the default namespace. `CODEMAP.md` and `_MAP.md` list the KEY-ONE modules.

### Changed (the memory refusal names its counts in its record, MEMLIMIT-REFUSE M5e, 2026-12-18)

The reason record of `runtime/fk_sequential_capacity_exceeded` now carries the lower bound, the budget and the host limit as integer counts, and its phase is `resolve` instead of `unknown`. The code, the message and the exit status do not change. A caller can show the three numbers from the record without reading the message.

### Changed (pre-read memory check for linked jobs, MEMLIMIT-REFUSE M4, 2026-12-18)

A linked job that `decoy run` would read whole for the sequential route is now refused before the read when its Parquet footers already prove it cannot fit. The refusal is the `runtime/fk_sequential_capacity_exceeded` check above (exit 5), raised earlier. A CSV with no cached row count, and any table the caller already holds, add nothing to this check. Routes, plan hashes and output bytes do not change.

### Added (explain_pipeline plans a run without running it, ROUTE-OUTPUT-AGREE E3, 2026-12-15)

`explain_pipeline` is a new experimental root export. It takes the parameters of `run_pipeline` and
returns the `RoutePlan` the run would start from. It plans through the same prelude and scopes as a
run and never starts an executor or writes output. For a route that depends on the sink, pass a
stand-in sink of the kind the run would pass; the engine never writes to it.
The plan matches the run's route wherever the router decides without a memory measurement. Where a
run would measure memory first, the plan starts no probe and sets `probe_required`. A job that only
a measured fit could admit shows a provisional `full_frame` with the reason that explains the
bounded routes, not `probe_recovered_full_frame`. A plan never authorizes a later run.

### Changed (route transitions, one label and executed backends, ROA-E2, 2026-12-15)

`route_plan.transitions` now records a late change of route. A mixed generate and mask job that declines after generation keeps its planned route `mixed` and gains one transition to `full_frame` with the code `mixed_runtime_declined`. A planned lane that was not taken, or a lane that ran without a plan, is recorded the same way. The planned fields are never rewritten.

`route_summary` gains `planned_route`, `planned_reason_code`, `lane`, `transitions`, `label`, `native_applicable` and `native_state`. The label is the route that ran plus the backend that ran, for example `chunked (native)` or `full_frame (python)`. The native fields read the executed backends, so `native_applicable` is true whenever the run recorded a backend.

A run on the pandas adapter now records `full_frame_backends` in its quality metrics, one entry per column that ran, read from what the adapter did: `rust_pool_select` when the compiled index kernel drew, `pandas_oracle` otherwise. A `when` that matched no row, an empty table and a passthrough column record nothing. The chunked kill-switch lane and the dispatcher's oracle fallback fold this evidence per chunk, so a chunked job that used the compiled index kernel reports `native`, and a column that ran in no chunk reports no executed backend. Such a run reports `backend_mix` `python` where it reported nothing before.

The run-result `native.state` values are now `native`, `arrow`, `python` and `mixed`. Documents that hold `pandas` or `unified_slice` still read.

### Added (memory check for linked jobs on the sequential route, MEMLIMIT-REFUSE M3, 2026-12-16)

A linked job that `execution_mode="auto"` sends to the sequential route is now priced before the first table is masked. When the lowest memory it can need is above the host or cgroup limit, the run stops with the new code `runtime/fk_sequential_capacity_exceeded` (exit 5) before any output opens. Otherwise it runs. When the engine finds a host or cgroup limit, the progress channel gets one warning with the new code `route/fk_sequential_fit_unverified`. When it finds no limit, the job runs without that warning. The warning carries three counts: `lower_bound_bytes`, `budget_bytes` and `host_limit_bytes`. A forced `execution_mode="sequential"` is not priced. Routes, plan hashes and output bytes do not change.

#### Refusal floors on the other routes

The refusal floors on the full-frame, pre-transform, sequential and isolated-readback paths no longer count caller-held Arrow buffers. A memory map or a slice of a large allocation proves nothing about what is resident. The floors charge the pandas exact-integer reread only where the conversion shape is proven. A lazy table that a declared cast, a subset or a pending transform reshapes one at a time adds no input to the floor. These cuts only lower the floor, so they can miss a refusal but never cause a false one. The FIT and probe-FIT checks keep the same bound as before.

### Changed (Python floor raised to 3.12, PY-FLOOR, 2026-12-11)

The release bundle ships CPython 3.12.16, so the tests, the lock and the certified DP rows now run
on the same interpreter (decided 2026-12-11). The ruff, black and mypy targets, the classifiers, the
CI matrices and the docs follow. `uv.lock` is re-resolved to the bundle's pins except
`python-dateutil` and `markdown-it-py`, which the cloud and docs extras cap. `3.12.16.final` joins
the certified DP rows; the `3.10.20.final` rows stay so snapshots recorded earlier still validate.
The Parquet byte pins in the stream tests hash the data read back from the file, not the file, so
they no longer move with the pyarrow version that wrote it.

### Changed (one route plan for explain and the route event, ROA-E1, 2026-12-14)

The engine now builds one route plan from the routing decision before it dispatches the job. The explain block, the `route` progress event and a new `route_plan` entry in the run metrics all read that plan.

The explain block (`explain_plan=True`) now holds `route`, `route_reason`, `lane`, `chunk_class`, `chunk_class_reason` and `rejections`. The old `mode` and `reason` keys are gone. They held the chunk classifier's answer, so a sequential job showed `pandas_fallback` as its mode. That answer is now `chunk_class`, and `route` is the route the engine planned before dispatch. Later changes appear as transitions (E2).

The `route` progress event now reports `chunked` as its lane for the single-table lane, a streamed run and a multi-table split that dispatches at least one table. Otherwise the lane is empty. It no longer carries a chunk class such as `pandas_fallback`.

Every run now adds `route_plan` to its quality metrics: job type, planned route, reason code, lane and the list of later route changes. The run record maps a route to its `execution_mode` through one shared table.

`run_result` now reports the observed route even when `--chunked` was requested.

### Changed (the byte-estimate refusal names its byte counts, MEMLIMIT-REFUSE M2, 2026-12-16)

When the memory estimate stops a linked job (`fk_full_frame_oom_risk_rejected`), the text now
gives the estimate, the figure with its 30% error band, the memory budget and the host limit,
all from the calculation that made the decision. `run_pipeline` and the physical-plan compiler
give the same text for the same job. If the estimate cannot be priced, or the host limit cannot
be detected, the text stays as before. Codes, routes and the size comparison do not change.

### Fixed (repeated Parquet column names refused the same way on PyArrow 24 and 26, PF-1b, 2026-12-15)

A Parquet file with a repeated top-level column name is refused with the same message on both supported PyArrow versions, including when the read asks only for other columns. A missing or malformed file raises the same error type and text that PyArrow gives, and a badly encoded name on a nested column the read does not use no longer breaks the read.

### Added (one-to-one placement can exclude value ids, NO-OWN-VALUE S1, 2026-12-16)

One-to-one pool placement takes an optional per-key set of value ids that the key must not receive. An excluded home slot moves the key to the next free allowed slot, or swaps it with a placed key when both stay legal. A key with no legal slot raises a placement error that names counts only. No caller passes excluded ids yet, so no output changes.

### Changed (positional Faker draw moved, NO-OWN-VALUE R1a, 2026-12-14)

The positional Faker draw moves from `execution/native/_operator_step.py` into `execution/native/draw/_faker_array.py`. The sequential, chunked, computed and out-of-core callers import it from there. No output changes.

### Added (starter short notes, INIT-REVIEW-QUIET E1, 2026-12-16)

- `StarterConfig.reasons` holds one short, value-free note per column (`ColumnNote`: its kinds, its text and the
  `(table, column)` names its long note embeds). `profiling` exports `ColumnNote`, `NotePart`, `NoteKind`,
  `NOTE_LEGEND` and `note_legend`, which gives one legend line per kind. The wording of every starter note now lives in
  `profiling/starter/_notes.py`. The long notes in `StarterConfig.notes` are unchanged.
- `apply_review` keeps `reasons` in step with `notes`: a confirm, edit or drop removes the reason, a reject writes a
  `rejected` note, and a shared key group rewrites its claim from the final members.

### Fixed (linked CSV parsed once, CSV-READ-ONCE, 2026-12-15)

For a linked job without a subset, the resident fallback no longer counts the rows of each CSV before it reads the file. Bounded admission was reading `num_rows` of every mask table only to drop the count, so each headered CSV was parsed twice before masking. It now parses once. Routes and refusal codes do not change.

### Added (one-to-one placement module, MASK-VALUE-KEYED S2b, 2026-12-14)

`generation/pool/_modes/_one_to_one.py` holds `place_one_to_one`, the keyed one-to-one placement that the `unique` and `match_source_cardinality` modes will use. Each distinct source value gets the pool slot `reuse` would give it, unless another value of the same column claimed that pool value first; then it takes the next free slot. It refuses with `uniqueness_impossible` only when the column has more distinct values than the pool. The `unique` and `match_source_cardinality` samplers call it, so their output follows this placement.

### Changed (link by kind of data, MASK-VALUE-KEYED S1b, 2026-12-14)

Columns of one faker provider that use the same locale, build settings and pool size now give one source value one fake, in every table. Before, each column had its own scope. To keep two columns apart, write `namespace:` on them. A `namespaces:` block or a relationship binding still wins over the default.

The shared pool of a value-keyed faker rule is now built from a seed derived from the mask key, not from `global_settings.seed`. Changing only `global_settings.seed` no longer changes masked output. Output of pooled `reuse` rules changes once, including rules that write or bind a namespace.

## [0.28.17] - 2026-12-15

### Breaking for consumers

- `resolve_seed` refuses a missing seed with `seed_required`; composite `generate_bundle` and `build_pool`, `PoolAdapter.generate_batch`, `FakerAdapter.generate_batch` and `MimesisAdapter.generate_batch` with no seed use the default seed zero
- `run_mask_pipeline_chunked` and `run_pipeline` with `execution_mode="stream"` refuse a foreign-key pair of `decimal32`, `decimal64`, differently sized decimal or differently typed aware timestamp keys when the edge uses `orphan_policy: remap`; an identical `decimal64` pair stays unsupported for remap. Declare matching `decimal128` precision and scale, or a matching aware timestamp unit and zone, in both column declarations and in the data. `check_chunked_compatibility` can report the declaration failure.
- `run_pipeline` and `run_sequential` with `orphan_policy: remap` on the sequential and pandas routes now refuse a foreign-key pair of bool with int, int with float, or decimal with int or float, with `out_of_core_fk_key_dtype_unsupported`, and refuse a missing parent source or parent key type with `orphan_remap_parent_missing`. The refusal comes when the child table reaches its join, so a plain callable sink may already hold the parent tables. Cast both key columns to one admitted pair (same class and width family, or the declared set in the Fixed entry below) and pass the parent source.
- `run_pipeline` with `orphan_policy: remap` and boolean parent and child keys now passes an orphan's boolean value, not the integer 1 or 0, to the parent strategy, so masked foreign keys, including `hash` output, can change from 0.28.16; regenerate linked outputs together.
- `derive_validated_indices` without a `kernel` accepts only an Arrow array of a type the compiled kernel admits, so on a Python-only install an ordinary integer list is now rejected; pass an Arrow array. A key column that mixes classes, such as bool with integer in an object column, now raises `runtime/key_column_mixed_types` on every route; normalize each key column to one class.
- a top-level masking `faker` rule outside a composite group now uses the mask key and its source value when `deterministic` is omitted and the mode is omitted or `reuse`, so its output changes and it needs the mask secret; set `deterministic: false` to keep the position draw. A value-keyed `faker` rule also builds its pool without its namespace, so an explicit `deterministic: true` rule with a namespace gets different values too. The testflight job `a_healthcare_claims` is re-recorded for this reason.. A positional `faker` rule with `deterministic: false` can now raise `namespace_missing` for a blank written namespace or `namespace_ambiguity` when its written namespace conflicts with a column, block or relationship binding; remove blank namespaces and reconcile conflicting ones before repinning.
- Text-keyed output (`hash` and every other text-keyed strategy) changes for text whose NFC normalization differs under Unicode 17.0.0, because the Python route now uses pinned `unicodedata2==17.0.1` data; regenerate linked outputs together.
- An explicitly seeded Mimesis `person_dob` pool now fixes its upper year at 2025, so its values change for the same seed; regenerate any output that depends on it.
- the reason code `route.legacy_lane` is now `route.dispatcher_off`, and `safe_output.legacy_withheld` is now `safe_output.unchecked_withheld`.
- `records.build` of an `evidence` record refuses an inner `cli-local-1` tag from this engine on, so the CLI pin must move with its F3 change. Upgrade every reader (CLI and platform) before enabling a writer of `cli-evidence/v1`: an older engine cannot read the new records. Stored `cli-local-1` records stay readable.
- constructing `decoy_engine.ExecutionError` directly with code `fk_full_frame_oom_risk_rejected` or `fk_full_frame_oom_risk_rejected_estimated` now raises `TypeError`; only the engine's own capacity-refusal builder makes these two. Catch the error as before; do not raise it from your own code.
- `arrow_to_frame`, `arrow_to_series` and `arrow_to_frame_pair` now raise `TypeError` for a dictionary column with unsigned 64-bit indices when `types_mapper` returns anything but `None` or a pandas `ArrowDtype` for the source type, such as a categorical or sparse dtype, or returns `None` for it but a dtype for the same dictionary with int64 indices. Return `None` or an `ArrowDtype` for that column.

### Fixed (in-memory Parquet reads no longer abort at exit, PARQUET-EXIT-ABORT, 2026-12-15)

Opening a vault, for example with `decoy report vault`, could crash the process at exit after the output was complete. With six workers running at once, 55 of 3000 runs aborted (1.83%); after the change, 0 of 3000. In-memory Parquet, including a pinned lookup file, is now read through one helper that copies the bytes into Arrow-owned memory and turns off threaded column reads and prebuffering. A sentry test fails when engine code passes an in-memory source straight to a Parquet read call.

### Changed (linked-job capacity refusals built by one factory, MEMLIMIT-M1, 2026-12-14)

The four refusals that stop a linked job before it reads (`fk_full_frame_oom_risk_rejected` and
`fk_full_frame_oom_risk_rejected_estimated`) now share one builder. The codes do not change. The
text now starts with the code's registered summary, says whether a row count is exact or
estimated, names the out-of-core and sequential reasons as codes, and no longer points at an
internal plan file. `ExecutionError` now refuses these two codes unless the builder made it, so
no other code path can raise them.

### Fixed (macOS peak memory reading, MAC-GATE, 2026-12-14)

On macOS, the peak memory that isolated runs and the memory probe scripts report from `getrusage` is now correct. macOS reports `ru_maxrss` in bytes and Linux in KiB; the old code read both as KiB, so a macOS peak came out 1024 times too high. Linux readings do not change.

### Fixed (Python 3.12 stack and 3.10 stack agree on two source reads, PF-1, 2026-12-13)

On the Python 3.12.16 bundle stack (pyarrow 26) two source reads gave a different result from the 3.10 stack for the same input, and the zone fix keeps the 3.10 result. A zoned nanosecond timestamp near the 1677 or 2262 edge was refused as `source_date_unrepresentable`, because the zone offset came from pyarrow, which changed its time zone library between the two stacks. A dictionary column with unsigned 64-bit indices now converts on both stacks. On the 3.10 stack (pyarrow 24) it was refused as `source_column_unrepresentable`; pyarrow 26 converted it. The index is recast to int64 before the pandas conversion, so values and nulls are unchanged and both stacks give the result of a signed-index dictionary.

A list view column (`list_view`, `large_list_view`) is now profiled as a nested column, so its distinct count is skipped like a list's. Before, the profile failed with `bounded source profile failed (TypeError)`. pyarrow 26 can read a list view from Parquet; a table in memory could always hold one.

### Changed (unseeded generation is deterministic, MASK-VALUE-KEYED S1, 2026-12-14)

A composite spec with no seed, and a `generate_batch` call with no seed on PoolAdapter, FakerAdapter or MimesisAdapter, now give the same values as an explicit seed of zero. Before, each call drew a fresh seed from the operating system. For fresh values, set `determinism: fresh` in config or pass `seed=fresh_seed()` in the library. A new helper, `resolve_generation_seed`, applies this default in one place. `resolve_seed(None)` now raises `runtime/seed_required` (new reason code) so no masking draw can take OS entropy by accident.

An explicitly seeded Mimesis `person_dob` pool now fixes its upper year at 2025, so the same seed gives different dates than before.

The six composite factories (address, city_state_zip, custom, name_email, person, provider) no longer keep a pool between calls, so a changed slot config shows in the next call.

The new acceptance harness, `tests/acceptance/mask_value_keyed/`, holds the case registry and one delivery checkpoint (`run_case`) for the value-keyed masking row. Cells that fail on the base are strict expected failures; each later slice removes its own.

### Fixed (keyed `faker` default, KEY-ONE E3 review, 2026-12-12)

- A `faker` column over non-null floats or timezone-naive timestamps no longer fails under the value-keyed default. One boundary, `faker_key_bytes`, decides faker key bytes for every draw, the pool draw and the uuid draw. An integral float of any size keys like the integer (-0.0 is 0), any other float as `FF 01` plus its binary64 bytes, and a naive timestamp as `FF 02` plus its epoch nanoseconds. The tags cannot start any text, bool or integer key, so no real value aliases them. The hash strategies still refuse both types. These keys never reached a release.
- Text keys are normalized with pinned Unicode 17.0.0 data (new dependency `unicodedata2==17.0.1`) on the Python route, the version the native companion already uses. Before, text with characters newer than the interpreter's Unicode version, such as U+105D2 U+0307, got a different fake on each route. This changes `hash` and other text-keyed output only for such characters.
- An orphan foreign key under `orphan_policy: remap` is masked from its own value, so its fake does not change when a parent row with that key appears. That holds for a declared set of key type pairs: bool with bool, any integer width with any integer width, float32 or float64 with either, string or large string with either, naive timestamps of any unit, and identical zone-aware timestamp, date32 or decimal128 types. Every other pair is refused before a row is read with `out_of_core_fk_key_dtype_unsupported` on every route; its message names the two columns and types, never a value. This changes the sequential and pandas routes, which used to run bool with int, int with float, and decimal with int or float. On the out-of-core route an orphan boolean under a boolean parent is keyed as a boolean, not folded to the integer 1, so that output changes for any parent strategy, `hash` included.
- The default namespace `<table>.<column>` escapes a dot or backslash inside a name, so table `sales.eu` with column `name` and table `sales` with column `eu.name` no longer share a namespace. Names without those characters keep their namespace.
- A key column that mixes classes (a naive and a zone-aware datetime, a bool and an integer, text and a number) is refused with `runtime/key_column_mixed_types`, with or without the native companion, instead of being keyed by its first value. `derive_validated_indices` without a `kernel` accepts only an Arrow array of a type the compiled kernel admits, on both installs.
- The key pair check now runs at one choke point that both orphan-mint paths require. It judges the types after any declared cast, for every parent of a child with several parents. A missing parent type is refused as `orphan_remap_parent_missing`. `run()` also refuses when a remap parent table is missing from the sources, instead of minting without it. There is no early check: the refusal comes when the child table reaches its join, never before a table is read twice. A one-shot source loader is read once per table.
- A refusal at the join leaves the child table unwritten, and a `TransactionalSink` publishes nothing. A plain callable sink may already hold the parent tables, as it does for `orphan_policy: fail`. This replaces the earlier rule of zero sink calls before the refusal.
- The module-level `run_sequential` and the physical driver are internal entry points. Called outside `run_pipeline`, they refuse an unpaired key at the choke only, after the parent table is written. The result is a refusal, never a wrong value.
- A zone-aware timestamp held in an object column is keyed through the reference path with its full nanosecond value, so the native kernel and the reference agree.
- Chunked and stream foreign-key keys follow the same pair rule as every other route. A `decimal32` or `decimal64` key, a decimal pair with different precision, and an aware timestamp pair with a different unit or zone are now refused with `chunked_fk_child_key_dtype_mismatch` at compile time, or `chunked_fk_declared_dtype_mismatch` when a chunk's real type differs from the declared one. Declare the same `decimal128` or timestamp type on both columns.
- `StrategyContext.source_schemas` is keyword-only, so positional callers of the exported constructor are unchanged.
- On the out-of-core route a `float`/`int`, `float`/`decimal` or naive/aware timestamp key pair is refused by the key-hashing check of the parent column before any output, with `float_canonicalization_unsupported` or `timezone_naive_datetime`, not with `out_of_core_fk_key_dtype_unsupported`. Nothing is published.

### Changed (masking `faker` is keyed by value by default, KEY-ONE E3, 2026-12-11)

A masking `faker` rule that omits `deterministic` (with `cardinality_mode` omitted or `reuse`, outside a `coherent_with` group, not a `nested` child) now draws by its source value from the mask key. Equal source values give equal fake values in every row order, subset and route. With no mask secret the run refuses with `keyed_strategy_requires_secret` before any source is read. A rule with no `namespace` gets the namespace bound by a `namespaces:` block or relationship, else `<table>.<column>`; the same default now covers an explicit `deterministic: true` and `allow_collisions: true` on `faker`, which were refused before. `deterministic: false`, `unique`, `match_source_cardinality`, `scale_source_cardinality`, composite groups, `nested` children, every other strategy and generation keep their bytes. `config/_pipeline.py` writes the default into the validated config, and the new `decoy_engine.contracts.value_keyed` module holds the one resolver that the pre-validation secret walk shares. The fingerprints of `a_healthcare_claims` and `a_healthcare_claims.data` move; no determinism golden moves.

The keyed pick is cheaper for repeated and wide inputs. A value-keyed rule builds one pool per provider, locale, config and size and keys only the pick by namespace, so a table with 20 `faker` columns builds one pool, not 20. The compiled index kernel hashes each distinct string or integer value once per batch, and the native companion reuses one scratch buffer per row range and skips the normalizer for text that is already NFC. The companion change needs a new `decoy-engine-native` build to take effect; the Python path is unchanged without it.

### Added (experimental `RunTuning` for the `run_pipeline` rollout switches, PRE-FREEZE E2a, 2026-12-13)

`decoy_engine.RunTuning` is a frozen options object with the six rollout switches: `chunked_dispatcher`, `multi_table_dispatch`, `unified_slice`, `byte_estimate_routing`, `probe_routing` and `resident_fallback`. `run_pipeline` takes it as the new keyword `tuning`. The six old keywords still work. Passing `tuning` together with an old keyword set away from its default raises `TypeError` and names the keyword. `RunTuning` is in the experimental tier.

### Changed (reason codes renamed, PRE-FREEZE E1, 2026-12-13)

A run with the chunked dispatcher turned off now reports `route/dispatcher_off` where it reported `route/legacy_lane`. The older log line placeholder code `safe_output/legacy_withheld` is now `safe_output/unchecked_withheld`. Both old codes stay in the reason registry as tombstones that name their replacement, so saved evidence that carries them still reads.

### Added (own-value draw helpers, NO-OWN-VALUE S0c, 2026-12-13)

`keyed_slots` and `nth_allowed_slot` in `decoy_engine.generation.pool`: a keyed draw over a replacement set that takes a second keyed draw when the first pick is the row's own source value. Small sets are checked against the pair rules first and refused with the S0b reasons when they disagree. Nothing calls them yet, so no output changes.

### Changed (the evidence record writes `cli-evidence/v1`, PRE-FREEZE E4b, 2026-12-13)

The `evidence` record kind stamps `cli-evidence/v1` on new records. Records already stored under `cli-local-1` keep their bytes and ids, still decode, and still export with paths stripped, because the kind lists `cli-local-1` as an exact read alias. The manifest's own `schema_version` must match the tag on the envelope, so a new record carries `cli-evidence/v1` in both places. An engine older than this change does not read a `cli-evidence/v1` record, so the CLI and platform pins move together with this release. A `cli-evidence/v1` or `cli-local-1` manifest with no statement `schema` is still reported as unsigned legacy evidence. A new compat corpus entry holds the `cli-evidence/v1` manifest and one stored `cli-local-1` record with its original id and digest.

### Added (record kinds can read older schema tags, PRE-FREEZE E4a, 2026-12-13)

A record kind can list exact older payload tags it still reads (`KindSpec.read_aliases`). An aliased record decodes with the kind's current read model and is stripped in a default export instead of withheld. Any other tag is refused as before. No kind lists an alias yet and no write tag changes.

### Changed (the 1.x contract notice, PRE-FREEZE D-E, 2026-12-13)

`docs/compatibility-contract.md` gains section 3.7, the 1.x notice. It lists what can change in 1.x: the per-route metrics blocks are not a stable contract, the reported route value may change (`chunked` may be added, `mixed` may be removed), and a new `when:` function uses call syntax and adds no reserved word. It also lists what stays: the nine held `when:` words stay reserved and case-sensitive, and `execution_mode="sequential"` is deprecated but still supported. The two exit-code lines now point to the CLI exit-code table, and the evidence payload text names `cli-evidence/v1` with `cli-local-1` as an exact read alias. Docs only; no behavior changes.

### Added (own-value run refusals, NO-OWN-VALUE S0b, 2026-12-13)

Three pending runtime reasons for masking draws that would deliver the row's own source value or have no other value to deliver: `runtime/own_value_no_alternative`, `runtime/own_value_forced_swap` and `runtime/own_value_comparison_unproven`. Each message names the table and column and nothing from the data. A run raises them before delivery and before a second draw. Nothing raises them yet.

### Changed (shared own-value identity helpers, NO-OWN-VALUE S0a, 2026-12-13)

The leakage check's cell comparison and cell reader moved to one internal module that later own-value slices share. The leakage check gives the same results as before. No public API changes.

### Fixed (subset preflight no longer prints key categories, AE-PREFLIGHT-DTYPE, 2026-12-13)

Subset preflight refusals for float keys and key type mismatches named the full column type. For an Enum or a fixed-category Categorical key, that text listed the categories, which are cell values. The messages now name the type family only, for example `Enum`.

## [0.28.16] - 2026-12-13

### Fixed (post-run leak scans see rows a declared-type quarantine dropped, POST-CHECK-FIX-B, 2026-12-12)

With `post_validation` on, the source-value leak scans now compare outputs with the source from before any quarantine drop. Before, a row dropped by a parse or format failure on another column left the scan, so its values could appear in other rows' output without a `source_value_leak` warning. The shuffle and categorical fixed-point count still reads the row-aligned source, so a dropped row no longer suppresses `value_reuse_fixed_point`.

### Fixed (multi-table split declines when a token vault writer is present, POST-CHECK-FIX-A, 2026-12-12)

A job with a token vault writer no longer runs on the multi-table split route. The split declines and the job runs whole, as it already did when a vault writer is present. The split's grouped call does not pass the token vault, so tokens written there were lost.

### Changed (row-level leakage check compares own rows, LEAK-ROWLEVEL, 2026-12-12)

The leakage check compares each faker and date_shift cell with its own source cell. It no longer asks whether a masked value appears anywhere in the source column. A column with a `when` gate, an FK child column, or a column the scan cannot compare row by row keeps the earlier check: any source value that reappears in the output fails. A date_shift column's declared `preserve_values` rows are left out of the comparison. Every other column compares all its rows.

### Changed (post_validation keeps the run on the full-frame route, LEAK-ROWLEVEL, 2026-12-12)

With `post_validation` on, the chunked lane and the multi-table split decline with `route/post_validation_requested`, and the job runs on the full-frame route. The scan compares each whole output with its whole source, which a chunked or split run does not hold. Jobs that turn on post validation use more memory and run slower than chunked or split runs. A job too large for memory is refused with a clear reason.

### Added (sampled_values_withheld quality warning, LEAK-ROWLEVEL, 2026-12-12)

`sampled_values` withholds the samples of a column whose output text can come from its own source. It records the quality warning `warning/sampled_values_withheld` with the detail `reason` set to `text_not_fresh` and `withheld_samples` set to the number of samples withheld.

### Fixed (GA output projection for derive targets and stored index, RG-GA-1b0, 2026-12-12)

At GA, where `unconfigured_column_policy` defaults to `error`, two valid jobs were refused with `undeclared_output_columns`. A `derive` transform target that is not listed in `columns` now counts as a declared output when no later transform drops it, so it is also no longer named in the `undeclared_output_columns` warning under `warn`. Where undeclared columns are refused, the sequential route no longer carries the stored pandas index as an output column, as the full-frame route already did, and still keeps an index level the plan declares. Under `warn` the sequential output is unchanged.

### Changed (compat corpus capture and explicit fixture policy, RG-GA-1, 2026-12-12)

`tests/integration/compat_corpus/regenerate.py` gains `--real --out DIR`. It appends version-named vault and v2 distribution snapshot files written by the production writers and keeps every existing entry. Default regeneration now refuses a corpus that holds real entries. The out-of-core and FK performance fixtures that carry undeclared payload columns now set `unconfigured_column_policy` to `warn` on purpose, so they no longer depend on the pre-GA default. No engine behavior changes.

## [0.28.15] - 2026-12-11

### Breaking for consumers

- `starter_config` `seed` no longer defaults to 42; a starter config has no seed. Regenerating a starter config can change seed-dependent masked values; set `seed: 42` to reproduce the old starter output.

### Fixed (vault open no longer aborts at exit, VAULT-EXIT-ABORT, 2026-12-11)

Opening a vault, for example with `decoy report vault`, no longer crashes the process at exit some of the time after the output is complete.

### Added (compiled pipeline fingerprint in run evidence, LANG-SIDECAR FP-E1, 2026-12-10)

The `cli-local-1` evidence payload accepts the optional `compiled_pipeline_fingerprint`: 64 lowercase hex digits, the SHA-256 of the YAML a `.decoy` pipeline compiles to. A manifest without it reads as before. A value in any other form is refused. A reader from before this change refuses the key, so the CLI writes it only after it pins this release. `Hex64` is now exported from `decoy_engine.run_result`.

### Fixed (nested keep_bin check uses the shared walker, RED-MAIN FPE-WALKER, 2026-12-10)

The plan check that refuses `keep_bin` inside a `nested` column now finds the nested sites through the shared strategy-site walker. It reads the same sites as every other nested check, so each nested form, the `rules` list included, gets the same refusal. A config without a nested `keep_bin` plans as before.

### Added (several rules per nested column, 82-E3b, 2026-11-18)

A `nested` column can take `provider_config.rules`, a list of rules that each have a `target`, a child `strategy` and an optional `namespace`. Every rule matches on the parsed cell before anything is written, and each rule draws on its own identity. Two rules that reach the same position, or an ancestor and its descendant, fail the column. A rule takes only `target`, `strategy`, `strategy_config` and `namespace`, and a `faker` rule can name its own provider. The single `target` and `strategy` form works as before.

New reason codes: `plan/nested_rules_and_target_both_set`, `plan/nested_rules_empty`, `plan/nested_rule_target_duplicate`, `plan/nested_rules_code_set_repeated` and `plan/nested_rule_key_unknown`, `plan/nested_rule_namespace_invalid`, `plan/nested_rule_faker_provider_missing`, `plan/nested_rule_provider_invalid` and `runtime/nested_rules_overlap`.

### Added (card mask that keeps the BIN, MASK-KEEP.2, 2026-12-10)

`fpe` with `checksum: luhn` takes an opt-in `keep_bin: 6` or `keep_bin: 8`. The masked card keeps its first 6 digits (BIN) or 8 digits (ISO/IEC 7812-1:2017 IIN), its length and its separators, and ends in a valid Luhn digit. The account digits are FF1-encrypted with the kept prefix added to the tweak, so the same seed gives the same output and `unmask` reverses it. Nothing changes unless a config names the option.

Plan compile refuses a bad value or combination with three new codes: `plan/fpe_keep_bin_invalid`, `plan/fpe_keep_bin_requires_luhn` and `plan/fpe_keep_bin_non_fpe_strategy`. The Python handler runs the option on every route. The compiled kernel has no path for it, so every native route declines the column with `fpe_checksum_not_native` and the kernel refuses a direct call. `strategy_catalog()` does not offer the option yet. What the kept prefix reveals is in `docs/what-we-cannot-prove.md`.

### Changed (seed is optional, KEY-ONE E1, 2026-12-09)

`global_settings.seed` is optional and means seed 0 when omitted. The new constant `DEFAULT_SEED` (0) in
`decoy_engine.contracts.job_seed` is read by the plan's seed validator and by `profile_source`. `profile_source` with no
`seed=` and no config seed now samples with seed 0 and no longer warns or reads OS entropy. `starter_config` takes
`seed: int | None = None` and writes a `seed` key only when one is passed. The frozen config schema drops `seed` from
`required`. Every config that was valid keeps its output.

An omitted or null seed hashes as seed 0, so `pipeline_config_hash` of a config with no seed equals that of the same config with `seed: 0`. Hashes of configs with an explicit seed do not change.

### Added (generalization hierarchies, V2-3.1, 2026-11-07)

V2 track, built ahead, opt-in by import only. `decoy_engine.anonymize.hierarchies` builds per-column
generalization hierarchies for quasi-identifiers: `interval_hierarchy` (fixed widths), `band_hierarchy`
(cut points), `prefix_hierarchy` (fixed-length codes such as ZIPs), `date_hierarchy` (month, quarter,
year) and `category_hierarchy` (a user tree). Levels run from 0 (the value) to the top (`"*"` for
every row); coarser levels only merge classes, and a label depends only on the value.
`check_hierarchy` reports coverage, classes per level and monotonicity without values; `Lattice` gives
the level vectors a search walks and applies one to a pandas or Arrow table.
`decoy_engine.anonymize.type_family` is the shared value-identity rule (`1`, `1.0` and `True` are
three values). No config key, strategy, catalog row, planner check or reason code is added, and
`import decoy_engine` does not load the package.

### Added (starter config keeps shared key columns joinable, INIT-FK-KEYS E1, 2026-12-09)

`starter_config` now gives a key-named column that appears in two or more scanned tables `hash` in
one namespace in every one of them, so equal source keys give equal masked keys across tables. A
name is key-named when its last word is `id`, `key`, `uuid` or `guid`, after case and `_`, `-` and
space differences are removed (`customer_id` and `CustomerID` are one name). The bare names `id`,
`key`, `uuid`, `guid`, `pk` and `rowid` are never shared. A declared relationship still wins.
A group forms only when its members span two or more tables, each reads and writes `csv` or `parquet`, and all
share one stored shape, text or integer. Any other column keeps the suggestion it had before. A key stored as float
or as a timestamp with no zone never gets `hash`, whichever rule chose it. The namespace is the column name of the
first table, made unique within the scan. A review that edits a grouped key to `hash` without a namespace keeps the
group's namespace, and `shared_keys` of the reviewed result lists only members still hashed in it.

New names, all additive: `StarterConfig.shared_keys` (a tuple of `SharedKey`), `ColumnSuggestion.inferred_key`,
two `ColumnSuggestion.decided_by` values (`shared_key`, `unique_key`), and `profiling.DECIDED_BY`, the one
ordered list of `decided_by` values. A consumer with a closed list of `decided_by` values must read
`DECIDED_BY`; the first CLI pin past this release must read `profiling.DECIDED_BY` and drop its own
tuple. The new modules live in the `profiling.starter` package.

### Changed (Native kernels use the usable cores, NATIVE-THREADS-DEFAULT S1b, 2026-12-06)

The default native thread knee of 4 is removed. A kernel call runs on the requested count, cut to the host's cores, and to `DECOY_NATIVE_MASK_THREAD_KNEE` only when that variable is set. A batch splits into one range per 16,384 rows at most, so small batches stay on one thread. Inside `run_pipeline`, the run's count now also reaches the index draws behind faker, pool and windowed_date columns, and the FF1 worker pool, which used the machine's core count and ignored CPU quota and affinity. Masked output is byte-identical at every thread count for a fixed seed.

Governed and isolated memory-capped runs pass one thread, so their FF1 worker pool now has 1 worker.

### Changed (one resolver for the deterministic flag, KEY-ONE E2, 2026-12-09)

The pre-validation secret walk now reads `deterministic` and `allow_collisions` through the new `resolve_deterministic` and `resolve_allow_collisions` in `contracts/value_keyed.py`, so a raw config and its validated form agree on which columns need the mask secret. The walk now reads a spelled flag such as `"false"` as false, the way the config model does; before, any non-empty string counted as true. Masked output, dumps and config hashes do not change.

## [0.28.14] - 2026-12-09

### Breaking for consumers

- positional mode (`deterministic: false`, the default) of the `categorical` strategy draws each pick from the positional PRF. The masked values of positional categorical columns, uniform and weighted, change for every seed; re-mask them
- positional mode (`deterministic: false`, the default) of the `faker` strategy draws pool indices from the positional PRF, so the masked values of positional faker columns and of positional `random_int_range` and `random_choice` columns change for every seed; re-mask them

### Changed (Positional categorical draws use the positional PRF, NATIVE-THREADS-DEFAULT S2e, 2026-12-09)

Each row's pick is AES-256 of its site code and full-table row number under a key derived from
`mask_key` and the column namespace, on the oracle and on every native route alike. Deterministic
categorical columns keep their values, and so do all other sites that still draw through the hash
kernel. Positional columns are not joinable, so no join breaks.

### Fixed (text_mask masks a street address that overlaps a phone number or SSN, QA-MASK-5, 2026-12-09)

With the default detectors, `555-867-5309 at 42 Oak Street` left `42 Oak Street` in the `text_mask` output. The street match started inside the phone number, and the overlap rule dropped the street span whole. `text_mask` now keeps the part of such a span that the earlier span does not cover and replaces it with the redact token. The earlier span keeps its configured strategy. The tail never goes to FPE or a synthetic strategy, because a clipped tail is not a valid value for them, and it is the token even where its detector is set to `passthrough`. The native splice entry now declines a cell with a partly overlapping match when `keep_partial_tails` is off, and the engine masks that cell on the Python path. The load-time check rejects a wheel built before this change, so the engine runs the Python path until the wheel is rebuilt. Output changes only where two matches partly overlap.

### Changed (engine errors carry their literal message as safe text, F31-AUDIT AE1c2, 2026-12-09)

Engine errors of nine simple classes now carry their literal message as safe text, so
`render_failure` prints the message or the registry summary instead of only a label. No message
text changed: `str(exc)`, `args` and the default pickle are the same. A sentry fails the build on
any new unwrapped literal message of a simple engine error.

### Fixed (text_redact redacts a street address that overlaps a phone number or SSN, QA-MASK-2, 2026-12-08)

With the default detectors, `555-867-5309 42 Oak Street` left the street address in the output. The street match started inside the end of the phone number. The overlap rule kept the phone span and dropped the street span whole, so the address survived. `text_redact` now keeps the part of such a span that the earlier span does not cover, under its own detector id (with `label_token` it reads `[REDACTED:us_phone][REDACTED:street_address]`). `text_mask` got the same fix in this release (QA-MASK-5, above). The native splice entry takes an optional `keep_partial_tails` keyword. The catalog and contract versions are unchanged, so a wheel built before this change fails the load-time check and the engine runs the Python path until the wheel is rebuilt. Redaction output changes only where two matches partly overlap.

### Changed (Positional faker draws use the positional PRF, NATIVE-THREADS-DEFAULT S2d, 2026-12-07)

Positional mode is the default (`deterministic` defaults to `False`), so the faker output of most
configs changes. Each row's index is AES-256 of its site code and full-table row number under a key
derived from `job_seed` and the column namespace, on the oracle and on every native route alike.
Deterministic columns, the uuid draw and `windowed_date` keep their values. Positional categorical columns change too, in the same release (NATIVE-THREADS-DEFAULT S2e, above).
Positional columns are not joinable, so no join breaks. The testflight golden fingerprints of the
columns that use the default are regenerated.

### Added (Safe failure renderer, F31 AE1b3, 2026-12-06)

`decoy_engine.safe_output` exports `render_failure` and `safe_text_of`. `render_failure(exc)`
returns `SafeText` made from a registry summary, the text a `DecoyError` was raised with, or a
closed label. `DecoyError` keeps an exact `SafeText` first argument; `str(exc)`, `args` and the
default pickle do not change.

#### Changed

`UnknownReasonError` from `get_reason` now reads `unknown reason` and no longer repeats the
namespace and code it was given. The subset collision error names the source, not its path.

## [0.28.13] - 2026-12-08

### Changed (subset stage staging, F25 S2c, 2026-12-06)

The subset stage now stages its sources through the scratch directory's writable protocol, and `stage_typed_sources` takes any `ScratchDir` as its root.

### Changed (batch FK joiners scratch, F25 S2a-2, 2026-12-06)

The out-of-core FK batch joiner (`ChildFkBatchJoiner`) and the whole-child join (`mask_child_fk`) now spill into a spill child of their own, removed when the joiner closes or the join ends, instead of one shared `duckdb` directory. Their DuckDB calls and the parquet footer read go through the scratch boundary, so their failures carry no path or cell text. `_batch_join.py` and `_join.py` leave the pending set of the scratch-native sentry.

### Added (A public way to turn on the strict text checks, F31 AC0a, 2026-12-07)

`decoy_engine.safe_output` gains `strict_checks()` and `strict_checks_enabled()`. `strict_checks()` is
a context manager for tests: inside it a refused `SafeText` build raises `TypeError`, and on exit the
earlier state comes back, even after an exception. Production code never calls it and keeps
withholding and logging. The CLI registrar name changes from `decoy.cli._mint_callers` to
`decoy._safe_slots`; the engine's own mint list stays empty.

### Changed (scan integrity scratch, F25 S2a-1c-iii-a, 2026-12-06)

The relationship scan integrity check now spills into one stage scratch scope under the caller's `spill_dir`, with one `r<position>` child per relationship. The scope is removed when the scan ends, also after an error. On Windows the check no longer reaches the POSIX-only arena path, so it uses the stand-in scope. Its DuckDB calls go through the scratch boundary, so their failures carry no path or cell text. `profiling.key_facts` and `profiling.column_distinct` now take `scratch=` as a `ScratchDir`, the win32 stand-in or a `Path`, and `connect_duckdb` accepts the stand-in too (it uses only its `local_path()`); a `Path` works as before. `_scan_integrity.py` leaves the pending sets of the scratch and scratch-native sentries.

### Changed (strict stream keeps base --chunked output, RUN-STREAM E8, 2026-12-06)

#### Four parity fixes

`run_pipeline(execution_mode="stream")` now matches the base chunked run in four places.

- A `large_string` passthrough column with a sink keeps base's text width: `string` while every value fits 32-bit offsets, `large_string` once one does not. Before, the stream widened every such column to `large_string`. Runs that do not require streaming are unchanged.
- The empty-table schema handed to the sink goes through `output_schema`, so the allowed footer metadata (the `pandas` entry) survives. Before, all schema metadata was stripped.
- `fpe_join_group` and a frame-scoped `when` no longer veto the stream. They still keep an `auto` run on the full-frame route.
- `stream_precheck(config)` (in `decoy_engine.execution`) returns the reason a config alone keeps the output resident (declared casting), reading no data. A `stream` run now calls it before the source is profiled, so a declared-casting job is refused with `streaming_unavailable` before any row is read.

#### New parameter: stream_tables

`run_pipeline(..., stream_tables=frozenset({...}))`, valid only with `execution_mode="stream"`, streams just the named mask tables. Admission, declared-column checks and FK edge checks still read the whole config. `sources` holds only the named tables. A run narrowed this way never takes the out-of-core route, because that route masks every table, and is refused with `streaming_unavailable` when it would need it. `stream_tables` is a keyword-only addition to the frozen `run_pipeline` signature (now 44 parameters); `None` changes nothing. A bad value, or `stream_tables` without `execution_mode="stream"`, raises `invalid_execution_knob`.

`classify_job` adds a `stream_required` keyword next to `ignore_size_threshold`; it also drops the two preferences above.

### Changed (multi-parent merge scratch, F25 S2a-1c-ii-b, 2026-12-06)

The out-of-core multi-parent merge now spills into a spill child of its own, removed when the merge ends. It writes the merged relation to a uniquely named part file and renames it onto the final name only after the merge is complete, so a failed rebuild keeps an earlier merged relation. Its DuckDB calls and the parquet footer reads in the merge and the route policy go through the scratch boundary, so their failures carry no path or cell text. `_multi_parent.py` and `_route_policy.py` leave the pending set of the scratch-native sentry.

### Added (Positional PRF reference in Python, NATIVE-THREADS-DEFAULT S2a, 2026-12-06)

`decoy_engine.determinism` gains `derive_positional_indices`, `PositionalPrfContext`,
`positional_prf_key` and `POSITIONAL_SITES`: a keyed index draw from a row number (AES-256 over
the site code and the position, keyed by HKDF-SHA256 from the root and namespace). A known-answer
file, `decoy-engine-native/vectors/positional_prf_kat.json`, pins it. No run calls it yet, and no
masked or generated output changes.

### Added (scratch directory protocol, F25 S2a-1c-iii-a0, 2026-12-07)

`decoy_engine.fileaccess` now exports `ScratchDir`, the protocol a scratch child satisfies: `local_path`, `create_dir`, `create_file`, `remove_tree`, `rename` and `reader`. `ScratchScope` names what the opener of a stage holds: one `reclaim()` that returns the same report each time. `ScratchArena` satisfies both. The win32 stage stand-in is not a `ScratchDir`: `scratch_arena()` and `connect_duckdb(temp_dir=)` refuse it with `TypeError` before they touch disk. `connect_duckdb(temp_dir=)` accepts any `ScratchDir`, and the Arrow writers in `fileaccess.adapters.arrow` take any directory that can create a file.

## [0.28.12] - 2026-12-07

### Breaking for consumers

- the `generation_route` block of a plan with held columns reports `streamed` or `resident` and lists them in `declines`; it reported `legacy`
- `decoy_engine.quality.dp_budget.OpenDpReleaseSession` is removed; import `OpenDpReleaseSession` from `decoy_engine.quality.dp_session`.
- `decoy_engine.register_secret_provider` and `decoy_engine.ConnectorAuthError` are removed from the package root; import `register_secret_provider` from `decoy_engine.secret_providers`, where it works as before, and note that `ConnectorAuthError` is deleted (nothing raised it)
- `ParquetTransactionalSink.spill_parent` is removed; a sink takes a hold-back spill through `open_spill_scratch`; a stock Parquet job that used to spill beside its output can now stop with `hold_back_spill_unavailable` when `TMPDIR` has too little space, so point `TMPDIR` at a volume with room
- `CallbackSink`, `StructuredEventsSink`, `emit_lineage`, `emit_step`, `emit_throughput_sample` and `event_to_dict` are no longer importable from `decoy_engine`; import the sinks and `event_to_dict` from `decoy_engine.progress`, and the three `emit_*` helpers from `decoy_engine.context`
- `AdapterError`, `CardinalityMode`, `CompositeAdapter`, `CompositeGenerator`, `PoolAdapter`, `PoolBuilder`, `PoolSampler`, `generate_tables`, `get_default_pool_cache`, `load_custom_providers`, `register_faker_list_provider`, `register_faker_provider`, `register_faker_provider_v2` and `unregister_faker_provider` are no longer importable from `decoy_engine`; import them from their home modules (`decoy_engine.providers`, `decoy_engine.providers_v2`, `decoy_engine.generation.pool`, `decoy_engine.generation.composite`, `decoy_engine.generation.synthesize`)
- `RELEASE_PHASE`, `ReleasePhase`, `is_pre_ga`, `DeterminismError`, `Domain`, `IdentityDomain`, `derive`, `derive_index`, `derive_value`, `SeedKeyProvider`, `WeakMaskSecret`, `SecretCachePolicy`, `SecretProviderRegistry`, `SecretProvider`, `SecretDescriptor`, `SecretRef`, `SecretProviderError`, `KeyedColumn` and `keyed_columns_for_config` are no longer importable from `decoy_engine`; import them from `decoy_engine.release`, `decoy_engine.determinism`, `decoy_engine.keyprovider` or `decoy_engine.secret_providers`
- `CompositeCoherenceReport`, `ConfigRuleError`, `DistinctCount`, `FkValidityReport`, `NullCount`, `PlanCheckError`, `PlanValidationResult`, `PostValidationRunner`, `QualitySummary`, `ValidationError`, `check_columns_declared`, `declared_columns`, `is_value_sensitive`, `reasons_from_report`, `redact_profile_dict`, `source_columns`, `validate_config` and `validate_plan` are no longer importable from `decoy_engine`; import them from their home modules (`decoy_engine.errors`, `decoy_engine.plan.validate`, `decoy_engine.profile`, `decoy_engine.profiling`, `decoy_engine.reason_adapter`, `decoy_engine.validation`, `decoy_engine.validation.post`)
- a generate column of the legacy-ten Faker types (`first_name`, `last_name`, `name`, `prefix`, `suffix`, `city`, `state`, `country`, `job`, `company`) or of an original certified locale pair now pools at any row count, join-key columns included, so its values (and the values of columns that join on it) change for a given seed below 50,000 rows; `generate_rows` refuses a table holding such a column at any row count with `CODE_NOT_CLASS_A`
- `CAP_DRY_RUN`, `CAP_INTROSPECTION`, `CAP_MULTIPART`, `CAP_RESUMABLE`, `CAP_SIGNED_URL`, `CAP_STREAMING`, `SDK_VERSION`, `CheckResult`, `ConnectorConfig`, `FileMeta`, `FileSink`, `FileSource` and `WriteResult` are no longer importable from `decoy_engine`; import them from `decoy_engine.sdk`
- with `run_pipeline(unified_slice_enabled=False)` the chunked lane runs on the pandas oracle, which converts every column, so a passthrough column the stock lane carried unread, such as a `time64[ns]` value with a nanosecond part, now fails with the oracle's coded refusal, as base `--chunked` does with `--no-native`
- `SFTPFileSource.open` reads at most 1 MiB per request and never past the size it saw at open, fails with kind `source_changed` if the file changes during the read, refuses a FIFO, device or directory before opening it, and times out each channel wait after 60 seconds as a transient error

### Changed (`bucketize` runs natively on the chunked routes, BUCKET-TOPCODE-NATIVE A5b, 2026-12-07)

On the chunked routes, `bucketize` on an `int8` to `int64`, `uint8` to `uint32` or `float64` column
now runs on the native operator, on the explicit and the automatic entry. Output values and Arrow
types equal the pandas path. A `bucketize` column that declares an integer output, or has a width
of `2**53` or more, still runs on the pandas path. When a `bucketize` column runs natively and
another column of the same table stays on the pandas path and can raise a row error, the whole table
runs on the pandas path, so the failing chunk returns every row error in order. The unified route is
unchanged.

### Changed (per-column routes, GEN-PER-COLUMN S2a, 2026-12-06)

A plan with a declined column no longer always runs the whole-table loop. When every declined column is one of seven simple cases, the table keeps a streamed column, and nothing else reads the declined column, the streamed columns keep their streams and each declined column is computed once by its own function. The run record names the route that ran and lists the held columns in `declines`. Any other plan runs as before. Generated bytes do not change. Under a byte ceiling, a plan whose held stage does not fit takes the whole-table route and its rule. A held column whose values share no Arrow type and declare no `output_type` raises `generation_value_type_mismatch`, without the value. Registered as `runtime/generation_value_type_mismatch`.

### Added (Closed text sources for safe text, F31 AE1b2, 2026-12-06)

`decoy_engine.safe_output` exports `SafeText`, `SafeName`, `SafePath`, `SafeCount`, `WITHHELD`,
`register_mint_callers`, `safe_reason_summary` and `safe_error_label`. The last two are the only
functions that may call `SafeText.from_closed_source`: one reads a reason summary from a catalog
snapshot taken at import, the other the closed exception label. The names are internal and no
existing text or behavior changes.

### Changed (`date_shift` on a `date32` column runs natively on the chunked route, DATE-SHIFT-TYPED T3b, 2026-12-06)

On the chunked routes, `date_shift` on a `date32` column with no `date_format` now runs on the native
operator, beside native and Python columns in the same table. Output values and chunk types equal the
pandas path. A `date64` column, a `when:` predicate and a column with a declared parse format keep
running on the pandas path.

### Added (Public listings of mask strategies, checksum schemes and validators, BD-E4, 2026-12-07)

`decoy_engine.execution.list_mask_strategies()`, `decoy_engine.checksums.list_schemes()` and
`decoy_engine.validators.list_validators()` return the registered names, sorted. A caller no
longer has to read a private registry to list them.

### Changed (`top_code` runs natively on the chunked routes, BUCKET-TOPCODE-NATIVE A5a, 2026-12-06)

On the chunked routes, `top_code` on an `int8` to `int64`, `uint8` to `uint32` or `float64` column now
runs on the native operator, on the explicit and the automatic entry. Output values, Arrow types and
the `top_code_generalized` warning counts equal the pandas path. Any other source type, such as
`float32`, still runs on the pandas path and reports `source_type_not_numeric`. The unified route is
unchanged.

### Removed (deprecated DP session import path, 24zk-S2a2, 2026-12-05)

The `decoy_engine.quality.dp_budget.OpenDpReleaseSession` alias warned since the class moved and
is now gone. Import it from `decoy_engine.quality.dp_session`.

### Added (Accept a deliberate testflight value change, NATIVE-THREADS-DEFAULT S2t, 2026-12-06)

`scripts/test_flight.py --update-fingerprints --accept-data-change JOB` records a moved data-only
digest for the named job. Every other job must still match. A name that is not a recorded job, or a
job whose digest did not move, is refused. `--job` with `--update-fingerprints` is now refused.

### Added (SafeText literal codemod, F31-AUDIT AE1c1, 2026-12-06)

A dev script, `scripts/dev/codemods/safe_text_const.py`, finds engine errors of a simple class that
are built with a string literal and wraps the literal in `SafeText.const(...)`. It has a `check`
mode and an `apply` mode, checks every file before it writes it, and is not run on `src/` yet. No
engine behavior changes.

### Added (per-column admission allowlist, GEN-PER-COLUMN S1, 2026-12-06)

`generation/stream/_column_plan.py` adds `plan_needs_legacy` and `plan_table_columns`. They decide which plans may stream some columns while a few simple declined columns are computed once per table. No run calls them yet, so no output changes.

### Removed (root surface, 24zj W7, 2026-12-05)

The last two pending rows are gone from the root-surface table, and the `pending` reason kind is no longer accepted, so a new `pending:` row fails the reason check. `register_secret_provider` stays at `decoy_engine.secret_providers` because the published Vault integration example calls it. The engine root now exports only names with a recorded reason. The floors `HEAD_FLOOR` (350) and `MIN_NAMES` (1186) in `tests/sentry/release` are unchanged and were not lowered.

### Changed (One more certified CLI runtime row for the repinned advisory fixes, 24zc E1, 2026-12-06)

The DP certified rows gain one CLI runtime row for engine 0.28.11 with decoy-cli 0.1.0. It covers
the CLI pin file that moves certifi, cryptography, pyasn1 and urllib3 past their advisories. No row
is removed, so snapshots recorded on earlier rows still compile. The distribution-integrity guide
now counts 70 third-party pins in the CLI runtime profile.

### Fixed (Failed cells are null in the chunk sink on the oracle and native-only chunked routes, ORACLE-SINK-LEAK S1, 2026-12-06)

A chunk that raised row errors used to hand `chunk_result_sink` a table whose failed cells still held
the source value. This happened on the oracle and native-only chunked routes. The failed cells are
now null in the sink. Output for chunks with no row errors does not change.

### Changed (out-of-core relation build spills into its own child, F25 S2a-1c-ii-a, 2026-12-06)

Each out-of-core relation build now spills into its own private child folder, and the folder is removed when the build ends. The relation is written to a private `.part` file and renamed into place only when it is fully built, so a failed rebuild keeps the earlier relation and leaves no partial file. The file-access sentry also checks DuckDB `execute` calls routed through `scratch_native`. Output values do not change.

### Changed (one column loop moved, GEN-PER-COLUMN S0b, 2026-12-06)

The per-table column loop of the whole-table generator moved from `generation/synthesize.py` to `generation/stream/_whole_column.py` as `table_column_values`. Generated values do not change.

### Changed (table stage moved, GEN-PER-COLUMN S0a, 2026-12-06)

The per-table stage of the generation core moved from `generation/_streamed.py` to `generation/stream/_table_stage.py`. It reads one `StageContext` that the run builds once. Generated values do not change.

### Changed (text_mask Arrow splice, TEXT-REDACT-RUST-SPLICE S2a, 2026-12-06)

`text_mask` with `redact` and `passthrough` spans now detects and splices in Rust over Arrow buffers on the unified, chunked, sequential and out-of-core routes. Each span detector and the unmatched-text policy carry their own outcome. A cell the kernel declines is masked whole by the Python oracle, so bytes, notices and the per-cell passthrough warning do not change. Calls to the Rust entry carry at most 65,536 rows.

The run card changes with it. The planned backend for `text_mask` is `rust_companion`. A column reports `rust_companion` as its executed backend only when a batch spliced at least one cell in Rust, and `arrow_python` when it was admitted but idle, or when its config needs the Python splice (`fpe`, `faker` or `date_shift` spans, `replace_with_token`). A failure of the Rust splice after the wheel check follows the same rule as `text_redact`.

### Changed (text_redact Rust splice, TEXT-REDACT-RUST-SPLICE S1c, 2026-12-05)

`text_redact` now detects and splices spans in Rust over Arrow buffers on the unified, chunked, sequential and out-of-core routes. A cell the kernel declines is repaired through the Python oracle. Masked bytes, null positions and schema do not change.

The run card changes with it. The planned backend for `text_redact` is `rust_companion`. A column reports `rust_companion` as its executed backend only when a batch spliced at least one cell in Rust, and `arrow_python` when it was admitted but idle (all null, all declined, or a `when:` predicate that selected no row). The `when:` branch counts as activated when the predicate selected a row, even if every cell ran on Python. A failure of the Rust splice after the wheel check is not retried on Python. A registered splice error keeps its own code, any other failure raises the fixed `text_splice_output_invalid` error, and `MemoryError` passes through untranslated (the unified route reroutes it to the oracle).

### Added (Safe text composes parts, counts and clips, F31-AE1b1, 2026-12-06)

`decoy_engine._safe_text` gains `SafeCount.item_count`, the `texts` and `counts` slots of
`SafeText.literal_template`, and `SafeText.clipped(limit)`. The names are internal and no existing
text or behavior changes. No engine function is listed as a count caller.

### Changed (isolated worker read, F25 S3a-read, 2026-12-05)

The isolated worker now reads an eager Parquet source through the file-access capability and the Arrow adapter, as it already did for Arrow IPC sources. `_isolated_worker.py` has no bare scratch read left and leaves the pending set of the scratch-native sentry. A lazy Parquet source is unchanged.

### Fixed (Strict discovery no longer forwards a marked library error, F25 S2a-0, 2026-12-05)

Under a strict file policy, a DuckDB error in `run_discovery_sql` that the engine recognises as a
memory failure by its text is now raised again as the same type around fixed text. Before, the
library message went out unchanged and could quote a source cell. A memory error nested in the
chain is raised as a fresh typed error with the fixed text. The local policy is unchanged.

### Added (SafeName and SafePath mints, F31 AE1a2, 2026-12-04)

Internal only: `decoy_engine._safe_text` gains `SafeName.identifier` and `SafePath.local_display`.
Each mints only when the calling function is listed in the mint registry, and the path rules
withhold URLs, userinfo, queries and connection strings. A `SafeText.literal_template` slot now
prints a minted name or path and withholds any other value. `approve_name` moved into the leaf;
`decoy_engine.reasons` still exports the same object.

### Changed (`unified_slice_enabled=False` reaches the chunked lane, RUN-STREAM E7, 2026-12-05)

`run_pipeline(unified_slice_enabled=False)` now turns native execution off for the chunked lane as well. The
strict stream and the auto-chunk lane send each table to the pandas oracle and record the new route reason
`route/native_off_requested` as the decline, so `compiled_kernel_ran` is False. Before, only the unified slice read the
flag and a chunked run kept its compiled kernels.

### Changed (bounded SFTP reads, F25 G7-2, 2026-12-05)

`SFTPFileSource.open` now reads at most 1 MiB per request and never past the size it saw at
open. It pins the file to the open handle (size, mtime and type). A change during the read ends it
with kind `source_changed`; the Breaking list names the break. A FIFO, device or directory is not opened. Each channel wait times out after 60 seconds as a transient error.

Every SFTP failure now leaves with fixed text and a kind (`not_found`, `access_denied`,
`credentials`, `host_key_rejected`, `transient`, `source_changed`, `unexpected`). Server and
library text is no longer copied into the message or chained as the cause.

### Changed (hold-back scratch, F25 G6-3, 2026-12-05)

A schema hold-back that spills to disk now goes into a scratch arena under the one scratch root (`TMPDIR`), not into a stage beside the output directory. `ParquetTransactionalSink` and the isolated child's staging sink each open that arena on their first spill and close it on commit or abort. A spill that would pass the scratch disk budget (0.9 of the free space at the scratch root) stops the run with `hold_back_spill_unavailable`, which names `TMPDIR`. The file-access policy no longer issues the hold-back, so a strict policy that names only the output directory does not see it. A custom sink supplies `open_spill_scratch` (a callable returning a `ScratchArena`) to take a spill; without it a spill refuses as before. Where the arena is unavailable (win32), a spill refuses with `FileAccessUnavailable`.

### Removed (progress and context helper root re-exports, PROP-SURFACE-W3, 2026-12-05)

The six names above leave the `decoy_engine` root. They stay in `decoy_engine.progress` and `decoy_engine.context` with the
same objects and behavior. The CLI source does not import them from the root; one CLI test imports `event_to_dict` and moves
with the repin.

### Removed (provider and generation root re-exports, PROP-SURFACE-W4, 2026-12-05)

The 14 names above leave the `decoy_engine` root. The objects and behavior are unchanged at their home modules. The CLI
and platform repins retarget their root imports (the platform tests import `unregister_faker_provider` from the root). `atomic_swap_db_providers` and `list_generate_faker_providers` stay at the root.

### Removed (keys, determinism and release root re-exports, PROP-SURFACE-W5, 2026-12-05)

The 19 names above leave the `decoy_engine` root. The objects and behavior are unchanged at their home modules, and
`decoy_engine.release` keeps `RELEASE_PHASE` with the same value. `SEED_PROTOCOL_VERSION` stays at the root. Import `register_secret_provider` with `from decoy_engine.secret_providers import register_secret_provider`.

One CLI consumer imports a moved name from the root: `src/decoy/cli/project/_scan_scaffold.py` (lines 289 and 315) imports
`keyed_columns_for_config`. Slice C2 retargets both to `decoy_engine.secret_providers` with the CLI repin. The platform
reads `RELEASE_PHASE` in process and must read it from `decoy_engine.release` at repin.

### Removed (scan, plan, validation and error root re-exports, PROP-SURFACE-W6, 2026-12-05)

The 18 names above leave the `decoy_engine` root. The objects and behavior are unchanged at their home modules. The CLI
and platform repins retarget their root imports (the platform tests import `validate_config` from the root). `PipelineValidationError`, `ConfigProblem` and `profile_document` stay at the root.

### Changed (pool rule for small tables, GEN-STREAM-ALL S1b-C, 2026-12-05)

The 50,000 row minimum now covers only the types S1b-B added (`word`, `sentence`,
`date_of_birth`, `text`, `paragraph`, `email` and the other key-like types). The legacy-ten types
and the original certified locale pairs have no minimum. The pool holds
`min(rows, 10,000)` values. A table of 10,000 rows or fewer is the pool in build order. A table of
10,001 to 49,999 rows picks from a 10,000 value pool. At 50,000 rows or more nothing moves.

Join keys follow the same split. The key opt-out still covers only the group A and B types, which keep
per-row draws as keys. A legacy-ten or original-pair column that a `reference` or `inherit` column joins on
(for example a `company` parent key) now pools below 50,000 rows too, so the parent values and the child values
drawn from them change for the same seed. Mark such a key `unique: true` or `pooled: false` to keep per-row draws.

The pool reservation and the preflight charge the pool actually built, so a small table no longer
reserves room for 10,000 values.

`generate_rows` cannot serve a pooled column from a window. A table with one of these columns is
now refused at any row count with `CODE_NOT_CLASS_A` and the reason `pooled_faker`. The full run
still serves the table.

### Changed (A typed date column shifts on the native unified slice, DATE-SHIFT-TYPED, 2026-12-04)

On the unified slice, `date_shift` on a `date32` source column now runs on the native kernel. It
needs no `date_format`. Output values and schema do not change: the column is still `date32`, and
the pandas metadata equals the pandas path. A `date64` column, a column with a `when:` predicate and
a column that declares its own parse format stay on the pandas path. The chunked route still runs a
typed column on the pandas path.

### Changed (stage scratch, F25 G6-2, 2026-12-05)

The post-scan check and the subset stage now take their scratch from one arena per stage, opened by `fileaccess.stage_scratch()`, instead of one plain temp directory per producer. A run killed in either stage leaves one arena that the scratch sweep can prove and remove, not `decoy-post-scan-*` or `decoy-ooc-run-*` directories. `run_post_mask` and `fk_findings` always spill into a stage arena; their internal callers pass an arena child. The out-of-core runner and the no-sink collector open their arena through the same call. Where the arena is unavailable (win32), the call refuses with `FileAccessUnavailable` unless a stage opts into the owner-only stand-in, which only the post-scan check and the subset stage do, for work that needs no arena.

### Removed (connector SDK root re-exports, PROP-SURFACE-W2, 2026-12-05)

Experimental: the 13 connector SDK names above leave the `decoy_engine` root. They stay in `decoy_engine.sdk` with the same
objects and behavior. `PermanentError`, `TransientError` and `ConnectorError` stay at the root. The CLI and platform do not
import these names from the root.

## [0.28.11] - 2026-12-05

### Breaking for consumers

- a mixed chunked table reports `executed_backend` per column, so `pandas_oracle` can appear inside an admitted table and `chunked_route` carries a new `mixed` key; native columns keep their Arrow type (`large_string` against `string`) and warnings follow column work order with projection warnings last

### Added (Error codes for the text_redact Arrow splice, TEXT-REDACT-RUST-SPLICE, 2026-12-04)

The text_redact splice helper over the Arrow entry of the native extension raises a fixed engine
error when that entry fails after its capability probe. No job route calls the helper yet, so no
job behavior changes in this release.

New codes: `runtime/text_splice_unsupported_type`, `runtime/text_splice_catalog_mismatch`,
`runtime/text_splice_contract_mismatch`, `runtime/text_splice_unknown_detector` and
`runtime/text_splice_output_invalid`.

### Changed (chunked native computed draws, GEN-NONFAKER-DRAWS-S1b, 2026-12-04)

A table with a uuid or string random_choice faker column over a string source can now run chunked.
Output bytes are unchanged.

### Changed (a targeted `large_string` column runs on the unified slice, LARGE-STRING-CAST S3a, 2026-12-04)

A table under 100,000 rows with a masking rule on a `large_string` column (written by Polars, DuckDB and some Parquet writers) now runs on the unified slice, like the same table with a `string` column. Before, it went to the pandas oracle. The rule can be `redact`, `truncate`, `text_redact`, `text_mask`, `hash`, `faker`, `categorical`, `bucket_perturb`, `date_shift` or `fpe`. The output is the output of the oracle on the same table. If one array holds more than 2 GiB of text, nothing changes and the table stays on the oracle.

Tables of 100,000 rows or more, and a targeted column with its own `when:`, keep the oracle. No reason code, `--json` shape or contract changes.

### Changed (Mixed native and Python columns on the chunked lane, PER-COLUMN-ROUTING S1, 2026-12-02)

A table with some columns the native kernels cannot run no longer sends every column to pandas. The chunked lane masks the columns that admit natively and runs the rest on the pandas oracle for the same chunk, then builds one output. A created column runs on the oracle together with the columns it reads. Tables in a relationship, and the legacy `run_native_or_oracle_chunked` entry, keep today's single route.

The mixed route lives in `native/chunked/_mixed_route.py` (the plan called it `_mixed_loop.py`), and `frame_columns` moved from `_unified_slice_resident_types.py` into `_chunked_carry.py` beside `carried_columns`, still importable from its old place.

### Added (generation route in the run record, GEN-STREAM-ALL S4b, 2026-12-04)

A run that generates tables now records `quality_metrics["generation_route"]`. It holds the route
(`streamed`, `resident` or `legacy`) and, for a `legacy` route, one entry per declining column with
its table, column and registered `gen_legacy_*` code. It holds no value and no summary text.
`generate_tables` takes an optional `on_route` callback that receives the same route.

### Changed (faster weighted and sequential reference draws, GEN-VECTOR-STREAMS S3, 2026-12-04)

Performance: a `weighted` reference column draws each batch of keys with one `choices` call, not one call per row. The cumulative weights are built once per batch, so a large parent pool no longer slows every row. A `sequential` reference column indexes the parent keys in one pass. Seeded output is unchanged.

### Changed (reference random draws replayed in chunks, GEN-VECTOR-STREAMS S2-lite, 2026-12-04)

Generating a `reference` column with `distribution: random` is faster. The engine now draws
the key indices in chunks of up to 4096 and picks the keys from the parent list, instead of
calling `choice` once per row. Output bytes and the generator state after each batch are the
same as before. Weighted, sequential and empty-pool references, and all other column types,
are unchanged.

### Removed (dead environment names, ENV-FREEZE E1, 2026-12-04)

The `PKDuplicatesError` message no longer suggests `DECOY_PK_LENIENT=1`; no code read that variable. The comment naming `DECOY_FK_STRICT_DETERMINISM` is gone for the same reason.

### Documentation (environment names frozen, ENV-FREEZE E1, 2026-12-04)

`docs/frozen-surfaces.md` lists every `DECOY_*` environment variable the engine reads as public or internal, and a sentry fails when a read has no tier or a tier has no read.

## [0.28.10] - 2026-12-04

### Breaking for consumers

- generated uuid4, random_int, random_element, text and paragraph columns, and provider uuid, random_int_range and random_choice columns, draw new values for the same seed
- a fitted datetime bound with more than microsecond precision, or with a UTC offset, is refused with `plan/generation_unbounded_column` on plan compile, `sample_column` and window admission; the offset case used to fail at the draw with an uncoded `TypeError`

### Fixed (redact keeps the type of a non-string literal, TYPE-ROUNDTRIP S2, 2026-12-04)

`redact` with an int, a float that is not NaN or a bool `redact_with` now writes `int64`, `double` or `bool` on every pandas route and in every chunk, with a nullable field. Before, a column with a null became `double`, an all-null chunk was typed `null`, and a chunked job whose chunks differed in nulls failed with `chunked_schema_mismatch`. `group_key` and `derived` columns that read a redacted column now see `0`, not `0.0`. A `when:`-gated or nested call, an int outside `int64`, NaN and `None` keep the earlier output.

A `derived` expression that reads an `Int64` or `boolean` column now gets plain Python values, so its bounds and `slice()` apply to those cells as they do to other columns.

The pandas `redact` output type for an int, float or bool literal now equals the native kernel's type, so the kernel test that pinned that difference now asserts they agree. `derived` bounds keep an integer above 2**53 exact, and a `derived` identity over a `UInt32` or `Int32` column keeps its type.

### Changed (A typed date column shifts on the native sequential route, DATE-SHIFT-TYPED, 2026-12-04)

On the sequential route, `date_shift` on a `date32` source column now runs on the native kernel. It
needs no `date_format`. The output for a given seed and input equals the pandas path. A column that
holds a cell that is not a date keeps that cell and reports one row error for it. A typed column
that is not `date32` (for example `date64`), or that has a `when:` predicate, stays on the pandas
path. The full-frame and chunked routes still run it on the pandas path.

New code: `route/date_shift_typed_type_not_native`.

### Added (declared sentinel dates in fitted datetime columns, DATE-RANGE-SENTINEL S7, 2026-12-03)

A fit can now count chosen calendar dates exactly. `distribution_snapshot_document` and `compute_distribution_snapshot` take `preserve_values_by_column`, a mapping of column name to ISO dates. Each named date column gets `stats.sentinels`, one `{date, count}` entry per declared day (a zero included), and its `min`, `max` and `year_bins` leave those rows out. The option needs `include_values=True` because the dates are real values; a redacted fit refuses it before writing. A fit that uses it writes `distribution-snapshot/v2` with one-year ranges. A fit without it is byte for byte as before.

A `statistical` generate column names the same dates in `preserve_values`. A declared day comes out as itself at its observed rate, and no other row lands on it. Both fitted date generators do this: the statistical sampler, and the `distribution` strategy when it is given the whole fit as `snapshot_document`. The loader refuses, with no date or count in the message, a declaration that does not match the recorded days, a recorded day with no declaration, a malformed or inconsistent block, and a block in a snapshot that is not a raw release. A generated `windowed_date` column accepts `preserve_values` too, so a derived cell keeps its anchor's sentinel.

#### Changed (calendar-date columns and datetime bounds)

A column of plain `datetime.date` cells is now a datetime column in the fit and a date column in the profile. It was a categorical or a mixed column, and a `9999-12-31` cell was dropped by a nanosecond parse. The cell is now counted once (snapshot year bin 9999, profile decade 9990s). A column that mixes dates with other cells keeps its old kind.

A fitted datetime bound with more than microsecond precision, or with a UTC offset, is now refused with `plan/generation_unbounded_column` on plan compile, on `sample_column` and on window admission. Python 3.10 refused the first at compile and 3.11 drew a value below the fitted minimum; the second failed at the draw with an uncoded `TypeError`.

Snapshot format: `stats.sentinels` is an optional field inside `distribution-snapshot/v2`. Readers from before it read the ordinary bins and emit no sentinel.

Seeded output of a fitted date range from `snapshot_document` can change for the same seed, because a draw now picks its range once and is placed on the range's open instants. A fit with no declared dates keeps its draws.

### Changed (generate side of the computed draws, GEN-NONFAKER-DRAWS S3, 2026-12-03)

A `faker_type` of `uuid4`, `random_int` or `random_element`, and a `provider` of `uuid`,
`random_int_range` or `random_choice`, now draw from one seeded word stream per column instead of
one Faker call per row. A value depends only on its row number, so batch layout does not change a
column. The same seed gives new values. Ranges, step, element sets, column types and the version 4
uuid layout are the same. A `faker_type` column keeps its type (int64 for `random_int` when numeric
typing applies, text otherwise). A `provider` column stays text.

`faker_type: text` and `paragraph` join the pooled types in every certified locale (en_US, en_GB,
fr_FR, de_DE, es_ES). They draw from a pool of 10,000 values and give new values for the same
seed. Join-key columns of these two types stay per row.

Arguments outside the contract (a `uuid4` with `cast_to`, float or bool bounds, weighted or mixed
`random_element`, a `unique` column, or a custom provider that claims the name) keep the per-row
path and their bytes.

Re-pin checklist: any stored output of these seven generate shapes made before this change.

### Changed (coded declines for streamed generation, GEN-STREAM-ALL S4a, 2026-12-04)

When a generate plan cannot stream, `GenerationResult.reason` is now `legacy:<code>` with a
registered `route.gen_legacy_*` code, in place of `legacy:<table>.<column>:<free text>`. Each
decline has its own code, and the text names no table, column or value. `GenerationResult.declines`
and the generated bytes do not change.

New reason codes: `route/gen_legacy_unique`, `route/gen_legacy_derived`, `route/gen_legacy_formula`, `route/gen_legacy_grouped_series`, `route/gen_legacy_derived_aggregate`, `route/gen_legacy_group_key`, `route/gen_legacy_inherit_self`, `route/gen_legacy_provider_batch`, `route/gen_legacy_provider_group`, `route/gen_legacy_provider_custom_callback`, `route/gen_legacy_provider_unresolved`, `route/gen_legacy_categorical_condition_on`, `route/gen_legacy_categories_not_a_nonempty_list`, `route/gen_legacy_weights_do_not_match_categories`, `route/gen_legacy_by_entries_malformed`, `route/gen_legacy_int_category_outside_int64`, `route/gen_legacy_mixed_or_unsupported_category_types`, `route/gen_legacy_reference_to_own_table`, `route/gen_legacy_reference_cardinality_repair`, `route/gen_legacy_reference_fitted_fanout`, `route/gen_legacy_reference_parent_unresolved`, `route/gen_legacy_reference_parent_ineligible`, `route/gen_legacy_reference_cycle`, `route/gen_legacy_unique_pair`, `route/gen_legacy_determinism_fresh`, `route/gen_legacy_windowed_date_anchor_via`, `route/gen_legacy_windowed_date_anchor_not_in_table`, `route/gen_legacy_windowed_date_anchor_not_earlier`, `route/gen_legacy_windowed_date_anchor_not_reproducible`, `route/gen_legacy_windowed_date_anchor_ineligible`, `route/gen_legacy_windowed_date_anchor_type_unsupported`, `route/gen_legacy_lookup_empty_table`, `route/gen_legacy_lookup_all_null_output`, `route/gen_legacy_lookup_value_type_unknown`, `route/gen_legacy_lookup_null_entry`, `route/gen_legacy_lookup_nan_entry`, `route/gen_legacy_lookup_value_type`, `route/gen_legacy_inherit_parent_unresolved`, `route/gen_legacy_inherit_via_not_earlier`, `route/gen_legacy_inherit_parent_ineligible`, `route/gen_legacy_statistical_dependent`, `route/gen_legacy_statistical_spec_unknown`, `route/gen_legacy_statistical_spec_unpinned`, `route/gen_legacy_statistical_type_inferred`, `route/gen_legacy_statistical_untyped`, `route/gen_legacy_statistical_condition_not_earlier`, `route/gen_legacy_statistical_condition_ineligible`, `route/gen_legacy_faker_custom_or_unresolved_provider`, `route/gen_legacy_duplicate_column_name`, `route/gen_legacy_unknown_kind`.

### Changed (Typed date columns shift through one checked path, DATE-SHIFT-TYPED, 2026-12-04)

`date_shift` on a typed date column now reads `date32` cells without a per-cell loop and shifts
them with whole-day arithmetic in one place, keyed by the same canonical date text as before. The
output for a given seed and input is unchanged. Nulls, declared sentinel dates and invalid cells
keep their source value.

## [0.28.9] - 2026-12-03

### Breaking for consumers

- drawing mask formulas now give different output and need a mask secret.
- a source date or timestamp cell outside years 1 to 9999, or one pandas cannot hold, now fails the job with `runtime/source_date_unrepresentable`, also in a column with no rule. Before, an unconfigured column passed it through.
- a rule or `when:` predicate must name the source field, not a stored pandas label. A stored label now gets the unknown-column error.
- a null `group_by` value now gives a null `group_key`. Keys made by earlier releases for null groups no longer match.

### Changed (Mask formula draws are keyed by the mask secret, EXPR-ENGINE-P1, 2026-12-03)

A mask `formula` that calls `randint`, `choice`, `random` or `gauss` used to draw from one `random.Random` per column, seeded from the column name and the formula text. Anyone with the config and the output could replay the noise and undo it, and a null row moved every later row.

Each row now seeds its own Random from the mask secret, the table and column, and the full-table row number. The output of every drawing formula changes, so regenerate stored output. A job with a drawing formula now needs a mask secret and is refused at admission without one (`keyed_strategy_requires_secret`). A formula that names no draw function is unchanged and still needs no secret. A nested child formula keys on its JSON leaf position.

### Changed (post-mask sentinel exclusion, DATE-RANGE-SENTINEL S6, 2026-12-03)

The post-mask residual-PII check now leaves declared sentinel rows out of its source comparison. A `date_shift` or `bucket_perturb` column that lists a date in `preserve_values` keeps those rows unmasked on purpose. Before, a column made of such rows read as a mask that did not fire and graded `fail`. Now only the other rows count, so a real unchanged row still grades `fail`.

A residual-PII finding on such a column carries a new field, `declared_sentinel_rows`, the number of rows left out, and its message says so. A column that declares no sentinels has no such field, so existing reports keep their shape. A column with a `when` gate is not excluded. `windowed_date` columns are not excluded either: their derived cell holds the anchor's sentinel, never the source value.

Policy validation reads whole-column equality from the full columns, so a column that is unchanged only because every non-null row is a declared sentinel date grades `info`, not `fail`. A date column that holds only nulls matches no sentinel on either path.

Limit: a column with a `when` gate keeps every row comparable in the post-mask check. Its declared sentinel rows are therefore not excluded, and its check can grade `fail`.

### Fixed (assembler labels, ASSEMBLER-LABELS, 2026-12-03)

A source file can store pandas column labels that differ from its real field names. Examples are a
relabelled field, two fields that swapped labels, a stored index named like a data column, and
integer, `None` or tuple labels. These sources now run. The engine names every column by its field
name, whatever the stored labels say. A rule, a `when:` predicate and the profile all use the field
name, and each output column holds the values of the field the rule named. Before, a rule or a
`when:` predicate could read the wrong column, or the source column could be copied over a masked
one.

A rule that names a stored label instead of the field name now gets the unknown-column error.
The unused pandas-adapter `read_parquet` helper is removed.

The pandas metadata of an output Parquet file is rebuilt from the output schema, so a stored
source label is never carried into the output.

### Fixed (shuffle keeps the source type and exact values, TYPE-ROUNDTRIP S1, 2026-12-03)

`shuffle` now writes the source column's Arrow type and exact values for flat types on the full-frame and sequential routes. Before, an integer column with a null became `double` and values above 2**53 were rounded, a null-free `uint64` above 2**63 failed the job with an uncoded error, NaN became null, nanoseconds were lost, and decimal, `date64` and timestamp unit types were re-inferred. A null or NaN stays in its row, and the permutation does not change. A `when:`-gated shuffle, a column an earlier step wrote, a list, struct, map, view or dictionary column, a very large text column, and a column a later step reads keep the older output. A float NaN in a shuffled column now stays NaN; the old path wrote null.

### Fixed (group_key gives a null group value a null key, GROUP-KEY-NULL, 2026-12-02)

A row whose `group_by` value is null now gets a null `group_key` on every route (full frame, unified, chunked and sequential). Before, the null was keyed from the text "None", "<NA>" or "nan", so it shared a key with a real string of that spelling. Real "None", "<NA>" and "nan" strings keep their keys. Jobs with a null `group_by` value produce different output for those rows.

### Fixed (Date range sentinel, source cells no route can hold, DATE-RANGE-SENTINEL S5a-2, 2026-12-03)

A source date or timestamp cell that pandas and Python cannot hold is now refused at the source, on every route, with `runtime/source_date_unrepresentable`. The check covers days outside years 1 to 9999, the nanosecond `NaT` value, and zoned timestamps whose zone is unknown or whose local time leaves the calendar. It names the table and column and shows no value. It judges every date column, including a passthrough or carried column no strategy reads, so such a value no longer passes through a run unchanged. A dictionary-encoded date column is still judged only by its own rule.

### Fixed (Route evidence records only compiled calls, ROUTE-LABEL-TRUTH E-EV, 2026-12-02)

`text_redact` and `text_mask` columns report `rust_companion` when the compiled span kernel handled at least one batch, and `arrow_python` when it handled none. The chunked merge keeps a compiled chunk whatever order idle chunks arrive in. The out-of-core text dispositions stop counting a call for an empty array. `RouteSummary` gains `compiled_kernel_ran` and `backend_mix`, read from the slice, chunked, out-of-core and sequential evidence (including `group_key` and a mixed REMAP entry).

### Changed (Shared ingest gates for bucketize and top_code, BUCKET-TOPCODE-NATIVE S1g, 2026-12-03)

The F06 provider-config projection and the `top_code` column selection each have one definition now. Unified admission reads `top_code` columns as exact integers, the same set the plan route uses. Compiled plans are unchanged and no run changes.

### Changed (windowed_date preserve_values, DATE-RANGE-SENTINEL S3, 2026-12-03)

`windowed_date` now accepts `preserve_values`, a list of ISO dates that mark sentinel anchors. A row whose anchor is a declared date, such as `9999-12-31`, gets that same date as its derived cell, never the derived column's own source value. The row is kept, and the other rows draw the offsets they would have drawn anyway.

An anchor outside 1700-01-01 to 2200-12-31 that is not declared now fails with `runtime/date_outside_strategy_range`, the code `date_shift` and `bucket_perturb` use. The reason `runtime/windowed_date_anchor_out_of_range` is deprecated and replaced by it. The offset check keeps `runtime/windowed_date_offset_out_of_range`.

The kept rows are counted in `quality_metrics["date_preserve"]`. A declared day with a malformed clock is refused as an invalid anchor. `preserve_values` applies to masked `windowed_date` columns only, not to generated ones.

The generated output of `windowed_date` is unchanged for every input that has no out-of-range anchor. Only the error code and text of an out-of-range anchor changed.

### Fixed (A mask formula that cannot run is refused, EXPR-ENGINE-P2, 2026-12-02)

A mask column with `strategy: formula` and no usable formula used to warn and write the source column unchanged, so a job succeeded and published the raw values. A missing, empty, blank or non-text formula is now refused at plan compile (and in `decoy validate`) with `plan/mask.formula_missing`, and again when the handler runs, with `runtime/mask.formula_missing`. A formula that does not parse, or uses syntax the evaluator cannot run, is refused with `config/mask.formula_invalid` at plan compile and `runtime/mask.formula_invalid` in the handler. A `nested` formula child is checked the same way.

A row that fails now raises `runtime/mask_formula_evaluation_failed`. The text names the table, the column, the full-table row number and a fixed reason. It never carries the cell value or the formula text, and the original error is not chained.

The formula is parsed once per column instead of once per row. One shared parser, `parse_formula`, now serves the mask check and both generate-formula checks. Output of formulas that already worked is unchanged. A generate formula that does not parse is now refused by the plan check as well as by the config layer.

### Fixed (FK dtype hazard routing for source-loader jobs, ORACLE-SPEC--FK-OOC-HAZARD-ROUTE, 2026-12-03)

A relationship job whose tables come from a `source_loader` is now typed from its declared `source_loader_schemas` when the router checks for the FK dtype hazard. Before, those tables counted as an unknown schema, so every large loader job was kept off out-of-core and ran sequential, whatever its key types. A loader job with clean keys routes to out-of-core again when it is large. A loader job with a real hazard (decimal, uint64, mixed int and float keys) still runs sequential.

A `source_loader` that returns field types different from its `source_loader_schemas` entry is now refused with `source_file.declared_column_missing` before the table reaches execution, so a loader cannot slip a mismatched key type past the routing check.

## [0.28.8] - 2026-12-03

### Breaking for consumers

- deterministic `faker` output changes for the listed provider and locale pairs because the pinned Faker moves from 40.23.0 to 40.54.0 (`faker`, `uuid1`, `uuid7`, `currency_code`, `currency_name`, `currency_symbol`); re-run masking to keep joins stable across the change

### Changed (operator diagnostics for bucketize and top_code, BUCKET-TOPCODE-NATIVE S1d, 2026-12-03)

The row-error reason text of bucket_perturb and date_shift now lives in `contracts/format_error_reasons.py` beside bucketize's, and `format_error_reason(operator_id)` reads it through the operator spec. The texts are unchanged. The native step runs bucketize and top_code with valid-NaN labels, bucketize range exits and top_code counts, and the chunk and unified routes carry them as attributed row errors and one warning per chunk or column. No operator is registered yet, so no job route changes.

### Fixed (FK dtype hazard routing, ORACLE-SPEC--FK-OOC-HAZARD-ROUTE, 2026-12-02)

A relationship job whose parent keys mask to different types (for example one `int64` parent and one `float64` parent feeding the same child column) no longer fails with `out_of_core_fk_key_dtype_unsupported` after the parent tables are written. On `auto` the job now runs on the sequential route whether the size estimate fits, does not fit, cannot be priced, or the row count would have chosen out-of-core. The physical-plan explanation reports `out_of_core_fk_key_dtype_hazard` for these jobs in every case. A forced `execution_mode="out_of_core"` run still refuses.

### Added (data-only fingerprint digest, FP-DATA-DIGEST, 2026-12-02)

Testflight fingerprints now record a data-only digest (cell values, no schema) beside the
combined digest. `--update-fingerprints` refuses to rewrite the golden file when a recorded
data digest no longer matches, so a re-record cannot hide a value change. No output change.

Integral floats and ints share one data-only encoding. A re-record is refused when a job failed or lacks a fresh digest.

### Changed (Faker 40.54.0 repin, FAKER-MIGRATE S2, 2026-12-02)

The pinned Faker moves from 40.23.0 to 40.54.0. `scripts/faker-determinism/output_lock.json` is rewritten with `scripts/faker-determinism/output_lock.py --write`. The diff has no removed pair, no newly unstable pair and no newly calendar-dependent pair.

In `en_US` only the currency providers and `uuid1` and `uuid7` change. The name, email, phone and address providers are unchanged there, and so is every `provider` route cell and composite cell of the five harness locales.

Changed digests, by locale and provider (names only, generated from the `output_lock.py --write` diff; `argumented` cells are folded into their provider):

- `am_ET`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_AA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_AE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_BH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_DZ`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_EG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_JO`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_PS`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ar_SA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `az_AZ`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `bg_BG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `bn_BD`: `bank`, `currency_symbol`, `date_time_between`, `swift`, `swift11`, `swift8`, `uuid1`, `uuid7`
- `bs_BA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `cs_CZ`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `da_DK`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `de`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `de_AT`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `de_CH`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `de_DE`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `de_LI`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `de_LU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `dk_DK`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `el_CY`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `el_GR`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_AU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_BD`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_CA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `ssn`, `uuid1`, `uuid7`
- `en_GB`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `en_IE`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `en_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_KE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_MS`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_NZ`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_PH`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_PK`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_TH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `en_US`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `es_AR`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es_CA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es_CL`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `es_CO`: `adapter synthetic_account_number`, `ascii_company_email`, `ascii_email`, `bank`, `bank_country`, `bban`, `company_email`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `dga`, `domain_name`, `hostname`, `iban`, `swift`, `swift11`, `swift8`, `tld`, `uri`, `url`, `uuid1`, `uuid7`, `xml`
- `es_ES`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `mask_pool synthetic_account_number`, `uuid1`, `uuid7`
- `es_MX`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `license_plate`, `uuid1`, `uuid7`
- `et_EE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fa_IR`: `adapter synthetic_account_number`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `fi_FI`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fil_PH`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_BE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_CA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_CH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_DZ`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_FR`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `fr_QC`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ga_IE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `gu_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ha_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `he_IL`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hi_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hr_HR`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hu_HU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `hy_AM`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `id_ID`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ig_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `is_IS`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `it_CH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `it_IT`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`, `vat_id`
- `ja_JP`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ka_GE`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ko_KR`: `address`, `administrative_unit`, `csv`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `dsv`, `json`, `land_address`, `province`, `psv`, `road_address`, `street_address`, `tsv`, `uuid1`, `uuid7`
- `la`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `lb_LU`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `lt_LT`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `lv_LV`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `mr_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `mt_MT`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ne_NP`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ng_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `nl_BE`: `adapter synthetic_account_number`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `nl_NL`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `no_NO`: `adapter synthetic_account_number`, `bank`, `bban`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `or_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `pl_PL`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `pt_BR`: `adapter person_phone`, `adapter synthetic_account_number`, `bank`, `bank_country`, `bban`, `cellphone_number`, `cnpj`, `company_id`, `cpf`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `iban`, `job`, `job_female`, `job_male`, `msisdn`, `phone_number`, `rg`, `ssn`, `swift`, `swift11`, `swift8`, `uuid1`, `uuid7`
- `pt_PT`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ro_RO`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ru_RU`: `adapter synthetic_account_number`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `sk_SK`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sl_SI`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sq_AL`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sv_SE`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `sw`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `ta_IN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `th`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `th_TH`: `bank`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `tl_PH`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `tr_TR`: `bank`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `tw_GH`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `uk_UA`: `adapter synthetic_account_number`, `bban`, `currency_symbol`, `date_time_between`, `iban`, `uuid1`, `uuid7`
- `uz_UZ`: `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `vi_VN`: `adapter address_city`, `adapter address_full`, `adapter address_state`, `adapter address_street`, `adapter address_zip`, `address`, `administrative_unit`, `building_number`, `city`, `city_prefix`, `csv`, `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `dsv`, `json`, `postcode`, `postcode_in_state`, `psv`, `state`, `state_abbr`, `street_address`, `street_name`, `tsv`, `uuid1`, `uuid7`
- `yo_NG`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `zh_CN`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `zh_TW`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`
- `zu_ZA`: `currency_code`, `currency_name`, `currency_symbol`, `date_time_between`, `uuid1`, `uuid7`

Added: the locales `mk_MK`, `si_LK` and `sr_BA`; the `file_path` keyword `allowed_path_traversal_elements` in every locale; `use_alphanumeric` on `pt_BR` `cnpj` and `company_id`; `license_plate_by_state` `state_abbr`; new `vi_VN`, `es_MX` and `pt_BR` provider names.

Changed: `uuid1` and `uuid7` in every locale (reflected and argumented, 428 cells): digest changed and no longer depends on the calendar. They now draw their timestamp from the seeded generator, so two calls from one seed give equal values.

Changed: `date_time_between` with equal bounds, every locale: digest changed.

Changed: `pyfloat(positive=True, max_value=0)` raised `RecursionError` under 40.23.0 and returns a float under 40.54.0. A negative `max_value` raises `ValueError` on both versions.

The parked platform stays on Faker 40.23.0 until it repins. `.github/dependabot.yml` now excludes `faker` from the `python-minor-patch` group.

### Changed (pandas is not the oracle, OS-1, 2026-12-02)

The docs now define correct output by a written rule per mask strategy (`strategies.md`,
"Output rules"), not by the pandas route. Byte parity with pandas is a metric. The
compatibility contract gained section 4.7 with the change classes and the rule for
disagreements with pandas. Docs only: no code, output or route changed. A regression check
(`tests/sentry/defects/oracle/test_oracle_doc_claims.py`) keeps the retired sentences out of the docs.

## [0.28.7] - 2026-12-03

### Breaking for consumers

- `arrow_table` requires the keyword `declared_types`, and `classify_plan` takes the keyword `numeric`.
- `run_mask_chunked` default `native_threads` changes from `1` to `None` (the usable cores); pass `native_threads=1` to keep one thread
- `run_pipeline` loses the keywords `progress_interval_s`, `secret_registry` and `secret_cache_policy`; `ExecutionContext` loses `resolve_connector`, `captured_outputs`, `pool_resolver`, `column_relationships` and `export()`, so its positional parameters `derive_key`, `pipeline_derive_key` and `instance_default_locale` move up; `emit_fidelity` and `emit_quarantine` are removed; the `StructuredEvents` methods `fidelity` and `quarantine` are removed and its `step` loses `node_id`; `emit_step` loses `node_id`
- `run_pipeline` loses the keyword `stream_chunked_output`
- a generate column of Faker type `word`, `sentence`, `date_of_birth`, `email`, `safe_email`, `free_email`, `company_email`, `user_name`, `phone_number`, `url`, `domain_name`, `ipv4`, `street_address`, `address`, `postcode` or `zipcode` now draws from a pool at 50,000 rows or more, so its values change for a given seed; `generate_rows` refuses a table holding such a column at 50,000 rows or more with `CODE_NOT_CLASS_A`
- eligible string `fpe` payload columns with luhn, npi, ean13, gtin, isbn13 or vin checksums now run in the native companion. Checksum FK keys stay on Python. The companion ABI is now `decoy-native-abi-4`.
- an out-of-core `code_set` column now runs only when its payload is `string`, `large_string` or an integer column proven to hold no null. An `auto` job with any other payload, such as a `float64` column or an integer column with a null, runs on the sequential or full-frame route. A forced out-of-core run is refused with `route/out_of_core_ineligible`, and the loader preflight can raise `runtime/out_of_core_code_set_source_not_text` directly, before any output is written
- `date_shift` and `bucket_perturb` refuse a date they cannot compute with `runtime/date_outside_strategy_range`. The refusal happens when the offending batch is read, so a chunked caller may already hold earlier masked chunks. A text date outside the pandas range now stops the run instead of becoming a row error. The source date check also runs on the raw Arrow table where data enters execution, before any step can drop a row, but it checks only the schema and type and the time of day of a `date64` column, which is refused under a date strategy with `runtime/source_date_type_unsupported`. It does not parse text dates: a text date is still checked when the strategy reads it, so an out-of-range text date that dedupe or quarantine drops first is not refused
- `date_shift` refuses `date_format: mixed`, `ISO8601`, a pattern with no date directive, a pattern that ends in a bare `%` and a pattern with an unsupported directive, at plan compile with `plan/date_shift_date_format_unsupported`
- a `code_set` or `corpus_source` value that is not a string (any non-null list, mapping or other type) is refused at `decoy validate` and compile, as is a URL with userinfo, a query or a fragment, with `plan/code_set_corpus_source_credentials`. A `code_set` name outside the ASCII allowlist, such as `café`, now fails the same way even with a clean local `corpus_source`. An unsupported `code_set` `mode` is refused when the column's config is read
- `emit_step` now always passes `error_class` and `error_msg` to a step sink. A legacy sink whose `step()` lacks those parameters raises `TypeError`, which is swallowed, so it loses every step event and is no longer retried with fewer keywords
- an admitted run no longer falls back to the pandas route on any exception from the unified slice. Of the exceptions that reach the unified slice's fallback handler, only `pyarrow.ArrowInvalid`, `pyarrow.ArrowTypeError`, `pyarrow.ArrowCapacityError` and `MemoryError` fall back; any other exception reaches the caller with its own type. Three explicit reroutes to the pandas route remain: a `when` predicate that raises `StrategyError` (pandas then decides which error the caller sees, so an earlier provider failure can surface instead), a Faker pool whose provider yields non-strings, and a source table whose object is no longer the one the plan compiled against. A `PoolBuildFailed` provider failure is raised, not rerouted, and a derived-column expression whose `compile_expr` raises anything but the engine's `ValidationError` now stops plan compile
- the engine now needs pandas 2.0 or later (was 1.5); a consumer pinned to pandas 1.5 cannot install it

### Changed (Unified slice reroutes only named errors, PROP-FALLBACK E-F2, 2026-12-02)

An admitted run used to fall back to the pandas route on any exception from the unified slice, which hid lane bugs as slower runs. Now, of the exceptions that reach the fallback handler, only `pyarrow.ArrowInvalid`, `pyarrow.ArrowTypeError`, `pyarrow.ArrowCapacityError` and `MemoryError` fall back, because the pandas route finishes those runs. Any other exception reaches the caller with its own type, and the log line names no value. Three explicit reroutes to the pandas route remain: a `when` predicate that raises `StrategyError` (pandas then decides which error the caller sees, so an earlier provider failure can surface instead), a Faker pool whose provider yields non-strings, and a source table whose object is no longer the one the plan compiled against. A `PoolBuildFailed` provider failure is raised, not rerouted. A malformed derived-column expression is still skipped by the plan check, but only when `compile_expr` raises the engine's `ValidationError`; any other error from it now stops plan compile.

### Fixed (The unified slice raises the oracle's FPE checksum error text, PROP-FALLBACK E-F2, 2026-12-02)

With the native companion present, a failed FPE checksum raised different text in the unified slice than in the standard route. The full-frame handler and the out-of-core handler now build the message from the same per-code text the native route uses, kept in one place in `_strategies/_fpe.py`.

### Fixed (Date range sentinel at the ingest door, DATE-RANGE-SENTINEL S5a-1c, 2026-12-02)

The source date check now bounds the lazy date scan read like the chunked route does. It also runs on the raw Arrow table before dedup and quarantine can drop a row, but only for the schema and type and the time of day of a `date64` column. Text dates are still checked when the strategy reads them, so an out-of-range text date that dedup drops first is not refused. Output for in-range dates is unchanged.

### Changed (execution backends doc matches the code, DOC-EXEC-BACKENDS-TRUTH, 2026-12-02)

`docs/execution-backends.md` now states the fpe checksum schemes that run natively, the
out-of-core `code_set` Arrow dict-map, the file formats the unified slice admits, the compiled
index kernel use on the full-frame path and in `windowed_date` generation, the chunked-lane
admission of operator-less strategies, and the full set of generation kinds. A comment in
`execution/_operator_registry.py` no longer says `bucketize` and `top_code` run natively.

### Changed (date_shift preserve_values with group_by, DATE-RANGE-SENTINEL S2, 2026-12-02)

`date_shift` now accepts `preserve_values` together with `group_by`. A row that holds a declared date keeps it. The other rows of its group shift by the group offset, the same as a run without the preserved rows.

The reasons `plan/date_preserve_values_with_group_by_unsupported` and `runtime/date_preserve_values_with_group_by_unsupported` are deprecated with no replacement, because the refusal is gone. The pair runs on the pandas routes. The native routes still decline `group_by`.

### Added (Scratch arena sweep removal, F26 E3b-2, 2026-12-02)

`decoy_engine.fileaccess.sweep_scratch(apply=True)` removes the scratch arenas in the scratch root that are proved dead, and counts each one as `removed` or `failed`. It uses the same removal steps as an arena's own reclaim, so a live arena, another user's arena and any directory without a valid marker are left alone. An empty arena-named directory with a free lock is removed with a plain `rmdir`.

### Changed (Cross-table inherit columns stream, GSA-S3B, 2026-12-02)

A plan with an `inherit` column whose `via` and `column` name a parent table in the plan now runs on the streamed lane, with a sink or in memory. Output bytes, schema, null positions and refusals are the same as the whole-table route. The parent's key and inherited cells are kept for the run as the parent streams, and are priced in the preflight, in the public lifecycle estimate and as one `inherit_index:<table>.<key>` ledger reservation per parent key. An inherit from its own table, or from a parent that cannot stream, still runs whole.

### Added (Read a date past year 9999, DATE-SHIFT-TYPED S1b-2, 2026-12-01)

`arrow_to_frame`, `arrow_to_series` and `arrow_to_frame_pair` take `widen=True` for read-only callers. A `date32`, `date64` or nanosecond `time64` column that pandas cannot hold now converts to `datetime64[ms]` or `timedelta64[ns]` with its real values, and the new experimental `widened_columns(frame)` returns each such column with its Arrow type. A pair widens a column on both sides if either side needs it. Execution routes keep `widen=False` and still fail coded.

The fidelity report and the post-scan and post-mask checks now read such a column instead of failing. The profile readers do not widen yet and still fail coded. `FieldStats.source_arrow_type` records the original Arrow type of a widened column. A date inside a list, struct or dictionary is not widened and still fails closed with the same coded reasons. Sentinel and date-range profiling no longer call Python date conversion on a year-10000 date.

### Changed (Profile reads widen a far date or time, DATE-SHIFT-TYPED S1b-2b, 2026-12-01)

Profile reads now widen a far date or a nanosecond time that pandas cannot hold, for every Parquet reader (local, S3, GCS), resident tables, and both bounded and full residency. The column profiles with the same fields as an in-range twin. The bounded-Parquet recovery path (`profile.arrow.recover_temporal_profile`) is removed; widening covers every case it handled. A nanosecond time outside one day is still refused with `source_column_unrepresentable`. Execution conversions do not widen.

Breaking: the engine now needs pandas 2.0 or later (was 1.5).

### Fixed (Profiling speed on plain text columns, PERF-PROFILE-CPU, 2026-12-02)

Profiling an object column whose cells are all plain `str` reads each cell with the builtin `str` again, instead of one `cell_text` call per cell. Values, index and dtype are unchanged; a `str` subclass, bytes or any other cell keeps the `cell_text` path. The profile speed test now measures process CPU time, with a 50 s bound.

### Changed (out-of-core code_set source gate, CODE-SET-NATIVE S2, 2026-12-02)

The out-of-core route masks a `code_set` column only when it is text (`string` or `large_string`) or an integer column proven to hold no null. Before, an integer column with a null was masked out-of-core to a different code than full frame gave for the same value, because pandas reads that column as float64. An `auto` job with such a column now runs on the sequential or full-frame route. A forced out-of-core job is refused with `runtime/out_of_core_code_set_source_not_text` before any output is written. A forced run also scans a Parquet column whose footer has no null count. Other column types are declined the same way.

### Changed (The rest of statistical streams, GEN-STREAM-ALL S3a-2, 2026-12-02)

A `statistical` column with a fitted `cell_format` now generates through the streamed core for every spec kind (numeric, datetime, categorical and freetext), with or without a column `null_probability`. A categorical column with `condition_on` streams when its parent is an admitted column declared earlier in the same table. The output bytes equal the earlier whole-table draw for the same seed. The null mask still reads `snapshot_file` at run time, as the whole-table route does: a file replaced after compile changes the mask, and a deleted one fails the run before the first row is written.

The `generation_condition_parent_unseen` warning counts over all rows on the streamed route and keeps its text and detail. On a table with several conditioned columns, those records can come in a different order than the whole-table route gives them, but they still come before the fidelity record.

The fidelity sample is now priced by the widest text a column can draw, in the run-time preflight, the ledger reservation and the lifecycle estimate. The public estimate still cannot see the specs and is unchanged.

### Added (root exports for the file-access errors, 24zj W0e, 2026-12-01)

`decoy_engine` now also exports `FileAccessDenied` and `FileAccessUnavailable`, the two errors a caller catches when file access refuses a path or has no policy. Each is the same object as in `decoy_engine.fileaccess`, so `except` agrees on both paths. No name is removed or renamed.

### Changed (Text results carry chunks, TEXT-REDACT-RUST-SPLICE S1t, 2026-12-02)

The routes that run text_redact and text_mask now carry a masked text column as several pieces when its bytes would not fit one 32-bit-offset array, instead of combining them. This covers the unified route's column assembly and admission check, the `when:` scatter on the chunked route, and the out-of-core drivers, which stage child keys and vault pairs once per stored piece. Masked bytes, labels and route evidence are unchanged.

### Changed (native companion version 0.2.0, N-ver, 2026-12-02)

The native companion `decoy-engine-native` is now version 0.2.0. Its ABI is `decoy-native-abi-4`, unchanged from main; only the package version moves from 0.1.0, so the `native-v0.2.0` release check passes. No masking, generation or determinism change.

### Changed (Native PAN and NPI text_mask spans, FPE-CHECKSUM-NATIVE S3, 2026-12-02)

`text_mask` spans for the `pan` (luhn) and `npi` detectors now run on the Rust companion when their strategy is `fpe`, like the other digit detectors. Which detectors are eligible comes from the same checksum decision the `fpe` column routes use, and the span path forwards the scheme to `fpe_transform_batch`. Output bytes do not change. A span the detector accepts but the scheme refuses (for example the NPI `3234567899`, which does not start with 1 or 2) is rejected by the kernel and handled by the Python oracle path, so the sub-floor policy and its notice apply exactly as before.

### Changed (One Arrow type per generated column on every route, GSA-TYPE-FIX, 2026-12-01)

A generated column has the Arrow type its config declares on every route, not the type Arrow infers from the drawn values. Three cases change, on a plan that runs the whole-table route: a zero-row table, or a column whose values are all null, now has the declared type where it had `null`; and a `reference` to a column with `output_type: decimal(n)` now has `decimal128(38, n)` where it had the precision of its values. No value changes. The streamed, whole-table, windowed and pinned routes now give one schema for the same plan.

### Changed (Chunked entry uses the usable cores, NATIVE-THREADS-DEFAULT S1, 2026-12-02)

`run_mask_chunked` with no `native_threads` now resolves the count the way `run_pipeline` does: the usable cores from CPU affinity and cgroup quota, capped at 1024, or 1 when the host limit cannot be read (this includes a denied CPU-affinity probe, which used to escape as a raw OS error). Before, it ran the native kernels on one thread. An explicit value is kept and checked as before. Masked output is byte-identical at every thread count for a fixed seed.

### Added (Route summary declines and executed backends, ROUTE-LABEL-TRUTH 1b-ii-b, 2026-12-01)

`route_summary` now returns `declines`, the first cause that kept each routed table off the native lane, as `RouteDecline(table, column, strategy, code, summary)` records, and `executed_backends`, the sorted backends that ran. `RouteDecline` is exported from `decoy_engine.execution.pipeline`. A multi-table split that ran a non-empty table full frame on the pandas adapter now lists `pandas_oracle` in `executed_backends`. Output data does not change. See "Why a table did not take the native lane" in `docs/execution-backends.md`.

### Changed (Statistical columns stream, GEN-STREAM-ALL S3a-1, 2026-12-01)

A `statistical` column that is fixed width (int, float, date or timestamp), has a fitted `cell_format`, has no `condition_on` and has no `null_probability` now generates through the streamed core. The output bytes equal the earlier whole-table draw for the same seed. The seed still comes from the pinned snapshot digest, so a file changed or deleted after compile changes nothing. Any other statistical column keeps the whole-table route, and so does a plan that holds an all-null `reference` to a statistical column.

The generation fidelity warning (`generation_fidelity_below_threshold`) gains the detail key `rows_scored`. On the streamed route the score covers the first 100,000 rows of each statistical column; the whole-table route still scores every row.

The capacity estimate for a config with a statistical column now adds the tables' floors, because the estimate cannot see the pinned specs. It can over-state memory for a plan that later takes the whole-table route.

### Added (Scratch arena sweep preview, F26 E3b-1, 2026-12-01)

`decoy_engine.fileaccess.sweep_scratch(*, apply)` judges every scratch arena in the scratch root and counts what a removal would take as `eligible`. With `apply=False` it changes nothing on disk. The report is the same value-free `ReclaimReport` that `reclaim_stages` returns.

### Changed (Faker lock covers the provider route output, FAKER-MIGRATE S1b, 2026-12-01)

The Faker output lock now records what each provider route produces, not only the raw Faker calls. It locks the route cells of every admitted provider and locale pair, the optional-slot cells of `composite_person`, and the default mask pools (10,000 values) in every harness locale. A Faker upgrade that changes masked output now fails the lock with the changed cell named. The per-provider digest tables are replaced by these route cells.

### Fixed (Error type names are safe to show, SAFE-ARROW-NAMES, 2026-12-01)

A pyarrow error in the scan set, the postmask key check or the post-scan gate is now reported by its safe class name. Before, these three places could report the raw exception type, which for a pyarrow error can carry text from the data. The list of pyarrow error classes now lives in one place, `_arrow_types.py`.

### Removed (unused run and context surface, PROP-SURFACE E-S1b, 2026-11-30)

No caller used these names. Progress samples keep the 1.0 second default. The keyed-mask secret is admitted through the process registry with the cache disabled, so `SecretCachePolicy` has no per-run setter; `admit_mask_key` still takes both. `ExecutionContext` keeps `logger`, `derive_key`, `pipeline_derive_key` and `instance_default_locale`.

The structured-event helpers now share one dispatcher. A sink that raises is still swallowed, and now logs its exception class name at DEBUG. A sink `step()` that raises `TypeError` is called once, not retried with fewer keywords.

### Removed (stream_chunked_output and its reason, PROP-SURFACE E-S1c, 2026-11-30)

Only tests passed this keyword. A run with a sink that needs resident outputs now passes no sink and writes `result.outputs`; the streamed file is still byte-identical to `pq.write_table` of the resident table. The default behavior of every call that did not pass the keyword is unchanged.

The reason `route/streaming_disabled` is retired with no successor. Its code stays resolvable, and no run produces it.

### Added (root exports for consumed types, 24zj W0a, 2026-11-30)

`decoy_engine` now also exports 28 types that callers receive or catch: `PipelineConfigError`, `FixedWidthLayout`, `GenerateColumnConfig`, `CustomDetectorSpec`, `FixedWidthWriteError`, `TokenVaultWriter`, `FileAccess`, `FileHandle`, `FileRequest`, `FileRole`, `OutputDir`, `OutputTxn`, `PlanCompileError`, `ColumnSeed`, `Plan`, `PlanCompileResult`, `SeedEnvelope`, `DpVerification`, `GenerationPlan`, `PinnedSnapshot`, `PinnedStatisticalSpec`, `LazySource`, `Profile`, `PublicationState`, `ConfigRef`, `Links`, `NativeRoute` and `TableDelivery`. Each is the same object as in its owning package, so `isinstance` and `except` agree on both paths.

Six of them are also new exports of their owning package: `decoy_engine.config.GenerateColumnConfig`, `decoy_engine.execution.TokenVaultWriter`, `decoy_engine.plan.DpVerification`, `decoy_engine.plan.GenerationPlan`, `decoy_engine.plan.PinnedSnapshot` and `decoy_engine.plan.PinnedStatisticalSpec`. No name is removed or renamed.

### Added (routing flag constants, PROP-SURFACE E-S1d-a1, 2026-11-30)

`_pipeline_routing.USE_BYTE_ESTIMATE_ROUTING` and `USE_PROBE_ROUTING` are the single place that turns the byte-estimate and probe routing off. Both stay on, and `run_pipeline` is unchanged. A test overrides them with the `routing_overrides` fixture ahead of the keyword removal.

### Changed (Unified-slice decline record, ROUTE-LABEL-TRUTH 1b-ii-a, 2026-12-01)

When the unified slice is offered a table and does not run it, the first cause is now recorded under `quality_metrics["unified_slice_decline"]` as `{code, table, column, table_wide, strategy}`. The code is a registered `route` reason. The key is absent when the slice ran the table and when the slice was not offered. The table still runs on the pandas oracle as before, and output data does not change.

Breaking: `chunked_route.decline_records` name the kernel-less family code for shuffle, geo_generalize, formula and derived kinds, nested, joint_mask, tokenize and per-row faker columns, instead of `fallback_policy_not_native` or `no_native_kernel_or_pool`.

Breaking: `chunked_route.decline_records` name the config rule that kept a column off the native kernel (for example `date_shift_requires_namespace`) instead of `fallback_policy_not_native`. The `reroute_reason` text is unchanged.

New codes: `route/slice_quarantine_present`. The slice also reuses the existing `route` codes `non_pandas_substrate_requested`, `fidelity_report_requested`, `post_validation_requested`, `vault_writer_requested`, `post_scan_models_resident`, `fk_relationship`, and the declared-casting refusals.

### Changed (Provider columns stream, GEN-STREAM-ALL S2b, 2026-11-30)

A `provider` column that draws from a pool or through a keyed identifier now generates through the streamed core. A plan with such a column can run to a bounded sink, and the output bytes equal the earlier whole-table draw for the same seed. A provider on the seeded batch path and a provider in a composite group keep the whole-table route. A byte budget still refuses a provider column, because its value width has no declared bound.

### Changed (Scratch arena removal order, F26 E3a-2, 2026-12-01)

A scratch arena is now removed by one routine. It clears the arena except its marker, renames it to a reclaim name, removes the marker, then removes the empty directory. The owner keeps its lock until the name is gone, so another process cannot remove the directory first. A stop at any point leaves a directory that a later cleanup can finish. No output bytes change, and `reclaim` and `remove_tree` report the same values as before.

### Added (Typed decline codes, ROUTE-LABEL-TRUTH 1b-i, 2026-12-01)

Each config check that keeps a column off the native lane now returns a decline code with its reason text. The codes are new `route` reasons: one per kernel-less strategy family, one per config rule, and one per decline cause of the unified slice. The reason text in `reroute_reason` is unchanged. Nothing reads the new codes yet, so no run changes.

New codes: `route/kernel_less_whole_column`, `route/kernel_less_expression`, `route/kernel_less_multi_column`, `route/kernel_less_vault`, `route/kernel_less_per_row_faker`, `route/no_native_operator`, `route/categorical_not_deterministic`, `route/categorical_requires_namespace`, `route/categorical_categories_not_nonempty_list`, `route/categorical_categories_not_all_string`, `route/categorical_weights_shape`, `route/categorical_weights_not_numeric`, `route/categorical_weights_negative`, `route/categorical_weights_unbuildable_cdf`, `route/categorical_from_profile_not_chunk_safe`, `route/bucket_perturb_requires_namespace`, `route/bucket_perturb_unsupported_bucket`, `route/bucket_perturb_requires_date_format`, `route/bucket_perturb_timezone_directive`, `route/bucket_perturb_special_date_format`, `route/bucket_perturb_date_format_unsupported`, `route/bucket_perturb_preserve_values_invalid`, `route/date_shift_requires_namespace`, `route/date_shift_group_by_not_native`, `route/date_shift_requires_date_format`, `route/date_shift_special_date_format`, `route/date_shift_timezone_directive`, `route/date_shift_preserve_values_invalid`, `route/date_shift_min_days_not_int`, `route/date_shift_max_days_not_int`, `route/date_shift_jitter_days_with_bounds`, `route/date_shift_jitter_days_invalid`, `route/date_shift_jitter_days_out_of_range`, `route/date_shift_min_days_invalid`, `route/date_shift_max_days_invalid`, `route/date_shift_min_days_out_of_range`, `route/date_shift_max_days_out_of_range`, `route/group_key_requires_group_by`, `route/group_key_length_not_int`, `route/group_key_length_out_of_range`, `route/text_redact_ner_not_native`, `route/text_redact_token_not_string`, `route/text_redact_detectors_malformed`, `route/text_mask_ner_not_native`, `route/bucketize_integer_width_out_of_range`, `route/bucketize_declared_integer_output`, `route/truncate_length_invalid`, `route/truncate_keep_invalid`, `route/truncate_mask_char_invalid`, `route/redact_with_not_string`, `route/slice_source_loader_present`, `route/slice_not_single_mask_table`, `route/slice_source_not_admitted_file`, `route/slice_resident_sources_mismatch`, `route/slice_source_not_resident`, `route/slice_duplicate_resident_field`, `route/slice_table_transforms_present`, `route/slice_columns_malformed`, `route/slice_config_names_mismatch`, `route/slice_vault_column_present`, `route/slice_when_name_collision`, `route/slice_when_reference_missing`, `route/slice_source_malformed`, `route/slice_source_stored_index`, `route/slice_source_null_typed_field`, `route/slice_frame_conversion_failed`, `route/slice_frame_index_mismatch`, `route/slice_frame_columns_mismatch`, `route/slice_frame_round_trip_failed`, `route/slice_frame_round_trip_mismatch`, `route/slice_table_not_full_frame`, `route/slice_node_set_invalid`, `route/slice_node_not_scalar`, `route/slice_operator_obligation_not_routed`, `route/slice_resident_type_not_admitted`, `route/slice_namespace_not_utf8`, `route/slice_key_binding_missing`, `route/slice_node_coverage_mismatch`, `route/slice_null_bearing_integer`, `route/slice_strategy_not_bound`, `route/slice_output_type_indeterminate`, `route/slice_source_identity_changed`, `route/slice_runtime_reroute`.

### Changed (pooled Faker types and key columns, GEN-STREAM-ALL S1b-B, 2026-11-30)

These types now pool, in the five locales the determinism harness certified (`de_DE`, `en_GB`,
`en_US`, `es_ES`, `fr_FR`; `zipcode` only in `en_US`). A pooled column draws from about 10,000
values with repeats, which is faster (10M `email` rows were about 20 minutes) and reproduces the
same bytes for any batch size and for resident or sink runs.

A column of these types that another column joins on keeps per-row draws, so its values stay
distinct: the target of a `reference` column, and the parent key an `inherit` column reads
through. A join target outside the plan is not visible to the engine. Mark it `unique: true` or
`pooled: false`. Columns of the older pooled types (`first_name`, `company` and the certified
locale pairs) are not affected.

`generate_rows` cannot serve a pooled column from a window, so it refuses such a table with
`CODE_NOT_CLASS_A` and the reason `pooled_faker`. A table below 50,000 rows, or one where the
column is a join key, is served as before.

### Changed (gate verdict, TEST-SPEED--G1-rule, 2026-12-01)

`scripts/dev/gates.sh` now fails when a test skips and no CI lane runs it. A skip is accepted when its file is under a path a companion-present job runs, or its reason is listed in `ci/companion-runs.toml` with the job that runs it. The gate prints the rest under `UNRUN SKIPS` and exits 1 in every mode. A test sentry keeps the registry equal to `native-companion.yml`. The companion-present job now also runs four companion-gated files that no lane ran, and names the output metadata canary by node id.

### Changed (Date range sentinel at the first door, DATE-RANGE-SENTINEL S5, 2026-12-01)

The date range check now runs before a run starts. It reads every declared source schema, on every route that reads source dates, and refuses a date column that its `date_shift` or `bucket_perturb` strategy cannot compute with `runtime/date_outside_strategy_range`. Earlier, the same column failed partway through the run. The check judges both the source schema and the declared schema, and it keeps the column metadata of a projected read, including a custom `RangeIndex`. Output for in-range dates is unchanged.

The source date check now also runs where data enters execution, on the raw Arrow table, before any pandas conversion: the pandas adapter, the sequential and chunked routes (each chunk, and the raw chunk before carried columns are replaced), the unified slice, the out-of-core preflight (a lazy source by footer and a column-only scan), and resident transforms. A `date64` time of day under a date strategy refuses with `runtime/source_date_type_unsupported` on these routes.

### Changed (Private spill writes in one routed form, RATCHET-BURNDOWN BD-E1b, 2026-12-01)

The out-of-core spill writers in `_stream`, `_multi_parent`, `_payload_store` and `_relation` now open each private file in the one form the private-file sentry recognizes: `open_private` or `precreate_private`, then a DuckDB `COPY ... TO ?` with the target bound as a parameter and the exact `FORMAT PARQUET, USE_TMP_FILE false` options. The files stay owner-only (0600), and output is unchanged. The sentry baseline drops the 11 entries these writes held, and the sentry accepts no other spelling of the COPY options.

### Changed (Date shift zoned text offsets, DATE-SHIFT-FORMAT S1, 2026-12-01)

Breaking: a zoned text cell now keeps the UTC offset it was written with. Each cell shifts by its whole-day offset in that fixed offset and is written with `date_format` in that offset, so its output no longer depends on the other cells in its batch or chunk. A `%Z` column of one named zone whose cells span a DST change used to write `EDT` for a summer cell and now writes `UTC-04:00`, the text pandas already wrote for any batch with a single offset. A cell shifted across a DST change keeps its source offset.

Breaking: a text date cell that is exactly `now` or `today` used to be read as the current time. It is now a `format_error` row error and keeps its source value. This applies to `date_shift` and `bucket_perturb`. Out-of-core `bucket_perturb` has no row-error channel, so there the cell gives the existing coded job refusal.

### Fixed (Date shift zoned text offsets, DATE-SHIFT-FORMAT S1, 2026-12-01)

`date_shift` no longer fails with an `AttributeError` on a text column whose `%Z` or `%z` cells carry two or more zones or UTC offsets. The failure hit every route.

### Added (run_mask_chunked takes the caller's source schemas, COLUMN-SHAPE-RULE E6, 2026-11-30)

`run_mask_chunked` has a new keyword, `sources`, a `SourceFacts` that carries the caller's Arrow schemas. It gives a schema for each other table of the config, and for the masked table when the input has no chunk. Without it, a multi-table config or a zero-chunk input is refused with `column_shape_required` when a strategy needs a column shape. `None` keeps the old behavior. When the input has a first chunk, the chunk's own schema still decides the shape of the masked table.

### Changed (Date range sentinel, DATE-RANGE-SENTINEL S1, 2026-11-30)

`date_shift` and `bucket_perturb` now refuse a date they cannot compute, on every route and key, with the new reason `runtime/date_outside_strategy_range`. The error names the table, column and strategy and counts the dates. It never shows a value, and quarantine does not absorb it. A column keeps a date it declares in `preserve_values`.

Behavior changes. A text date outside the pandas range, or within the shift window or bucket of its edge, used to be a `format_error` row error or a silent pass-through. It now stops the run. A typed date within the shift window or bucket of year 1 or year 9999 used to shift or fail as a row error. It now stops the run. The out-of-core native path no longer aborts near the pandas bounds with `runtime/out_of_core_bucket_perturb_date_out_of_native_range`, which is deprecated in favor of the new reason. The Python and native paths refuse the same dates. `apply_bucket_perturb` and `apply_bucket_perturb_dates` take a `DatePartition` (keyword `partition`).

`date_shift` now refuses `date_format: mixed`, `ISO8601` and any pattern with no date directive at plan compile, with the new reason `plan/date_shift_date_format_unsupported`, at the top level and in a `nested` child. The handler refuses the same formats if a caller skips compile. On earlier releases those formats wrote the format name over every date, and the far-date reader fell back to dateutil, which disagreed with pandas. Pandas alone decides whether a failed text cell is out of range or malformed, and `strptime` only reads the day of a far cell. The rule is shared with `bucket_perturb`.

### Fixed (pool-quality spool file mode, BD-E1, 2026-11-30)

The temporary spool file that the pool-quality check writes is now created with mode 0600, whatever the umask. The private-file sentry now accepts writes that go through `open_private` or `precreate_private` in one function body, and its baseline lost the rows that rule covers.

### Changed (Native fpe checksum columns, FPE-CHECKSUM-NATIVE S2b, 2026-11-30)

An `fpe` column with a `checksum` scheme (luhn, npi, ean13, gtin, isbn13, vin) now runs on the Rust companion on every route when its charset is inside the scheme's ASCII alphabet. The audit probe, `fpe(checksum: npi)` over 120,000 rows, took 39.8 s on the pandas oracle. Output bytes do not change: the Python oracle stays the reference and the tests compare against it. A wider charset, `iban` and checksum FK keys still run on Python and carry their existing decline reasons.

`fpe_transform_batch` takes a keyword-only `checksum` argument, so the companion ABI tag moves from `decoy-native-abi-3` to `decoy-native-abi-4`. An older companion no longer loads with this engine. The load self-test now checks one known answer per scheme as well as the plain FF1 vector, and the loader and the companion status record share that one probe.

### Added (Native bucketize and top_code entry points, BUCKET-TOPCODE-NATIVE A2, 2026-11-30)

The native route now has entry points for `bucketize` and `top_code`, with the params they read and the config checks that send a column to the pandas strategy. A `bucketize` integer width of 2**53 or more, or a declared integer output, is declined by code. Nothing calls the entry points yet, so no run changes.

### Changed (ratchet follows pure code moves, RATCHET-GROWTH MK-E1, 2026-11-30)

The sentry ratchet no longer counts a pure move of a site as baseline growth. A lost key and a grown key of the same sentry pair up when they keep their bound and exactly one of file or qualname, their entries match (`max` may fall, `min` may rise, `category` stays), the two defs are equal once the def's own name is masked, and the old site is gone. File-level keys follow git's rename record. A tie, a raised bound or a surviving old site stays growth. Each admitted move prints `ratchet: <id>: moved <old> -> <new> (inferred or declared; proof)` in the gate output.

A `moved_from` declaration now works on every sentry with a key shape, and a counted entry may be declared moved when its `max` does not rise. The old `re-homed` report line is now the `moved ... (declared` line.

### Changed (Lookup columns stream, GEN-STREAM-ALL S2a, 2026-11-30)

A `lookup` column now generates through the streamed core. A plan with a lookup column can run to a bounded sink, and the output bytes equal the earlier whole-table draw for the same seed and list. A byte budget still refuses a lookup column, because its value width has no declared bound.

### Fixed (code_set diagnostics, CODE-SET-NATIVE, 2026-11-25)

`code_set` error text, `codesets verify` reports and corpus evidence no longer carry URL credentials, a corpus label or an OS error message. A locator that starts with a URL scheme is shown without its userinfo, query and fragment, including a password that contains `@` and a Windows backslash form; a local path that only contains `:` and `@` is shown as written. An unsupported `mode` is refused when the column's config is read, so a column with no non-null row is refused too.

A `code_set` `corpus_source` or `code_set` name that holds URL userinfo, or a query or fragment on a URL, with or without the `customer:` prefix, is refused at `decoy validate` and compile with `plan/code_set_corpus_source_credentials`. The value would otherwise be copied into the plan YAML. Clean URLs, a Windows-form `https:\\host\path` and local paths still pass. A network path `//user:secret@host/file` is shown without its userinfo.

### Changed (code_set memo, CODE-SET-NATIVE, 2026-11-24)

In mask mode the `code_set` handler masks each distinct value once per call and reuses the code for repeats, up to a memory cap of 65,536 entries or 8 MiB of key text. Past a cap, new values are masked one call at a time as before. Output, row errors and evidence do not change. Gen mode is unchanged.

A `code_set` or `corpus_source` value that is a list or a mapping is refused when the plan is compiled. It used to pass, and a secret inside it could reach the plan file.

## [0.28.6] - 2026-11-30

### Breaking for consumers

- three refusals on a `provider` column change: a composite with only `group` now gets `generate_provider_field_required` (was `generate_provider_field_unexpected`), an unknown `field` gets the new `generate_provider_field_unknown`, and a composite with a known `field` is accepted (was refused).
- a job with a `validators:` block now takes the route the same job takes without it on the auto-chunk streamed, multi-table split, sequential FK, out-of-core FK and generation-with-a-sink routes, so its output bytes are that route's bytes (see `tests/parity/SEMANTIC_DIFFERENCES.md`); the reason codes `route.validators_present` and `runtime.out_of_core_validators_not_admitted` are retired.
- a `when:` condition now reads the original value of every column it names, as documented. Before, on the pandas routes, it read a value that a column earlier in work order had already masked, so the rows it selected depended on column names. The native lanes no longer decline a `when:` that names a column masked earlier; the reason codes `route.when_reads_masked_column` and `runtime.when_predicate_reads_masked_column` are deprecated and no longer produced.
- a job with a `validators:` block now takes the route the same job takes without it for the unified slice, the mixed route and the physical full-frame, mixed and generation drivers, so its output bytes are that route's bytes (see `tests/parity/SEMANTIC_DIFFERENCES.md`); the physical plan hash no longer includes the validator count.
- a generate column `provider: lorem_text` now draws from a pool of Faker paragraphs, so its values change for a given seed. The column is still text.
- a `when:` on the pandas routes that names a column only a masking column creates (not a source column or a `derive` target), or a name that matched only a stored pandas index, now fails with `when_expression_error`; before, it could read the created values or the index.
- a gated `joint_mask` feeding a deterministic `faker` column on a rewritten nullable-int column now fails with `float_canonicalization_unsupported`; before, it ran and keyed Faker from the source integers.
- the post-scan residual-PII checks now give an `error` finding for a column whose source comparison raised or whose cells they cannot read (bytes that are not UTF-8 raise `UnreadableCellError` with `runtime/cell_unreadable`, a NumPy record or a container that holds itself raises `CellNotComparableError`); before, the column read as a clean check.
- a CSV sample through the S3 or GCS profile readers (`to_frame`) that needs more than 64 MiB now fails with `connector/sample_window_exceeded`; before, the read grew to the whole object.
- a resident table with a source column pandas cannot hold (a `date32` past year 9999, a `time64[ns]` with nanoseconds) now fails the profile read with `runtime/source_column_unrepresentable`, and the post-mask check reports that column as an error finding with `runtime/postmask_column_not_inspectable`; before, the profile read it as text.
- `run_mask_chunked` and `run_mask_pipeline_chunked` raise `ExecutionError` (`runtime/source_column_unrepresentable` or `full_frame_value_unrepresentable`) for a column pandas cannot hold, where a raw `ArrowInvalid`, `ArrowTypeError` or `ValueError` escaped before; catch `ExecutionError` and read `.code`.
- a `faker` generate column with no `locale` now fails validation with `generate_locale_unknown` when the platform default locale is not a Faker locale; before, it fell back to `en_US`. Set `locale` on the column.

### Fixed (Scratch cleanup keeps engine directories it cannot prove dead, F26 E3a-1, 2026-11-30)

Removing a scratch arena or a subtree of one no longer deletes the files of a live nested arena, of a publication stage (live or dead), of a pending arena, or of a directory that carries an arena name or arena marker without proving it. Those directories are kept and the call reports `RETAINED`. Before, they were deleted and the call reported `REMOVED`. A nested arena whose owner is gone is still removed with the arena that holds it. `ScratchArena.remove_tree` applies the same check to the directory it is asked to remove. The owner of an arena also keeps its lock until the arena name is gone.

### Fixed (mountinfo escape decoding without a regex, ENGINE-MAIN-HOTFIX-MOUNTINFO, 2026-11-30)

The mountinfo reader decodes the kernel's `\ooo` octal escapes with a plain character scan instead of a regex, so the locator-grammar sentry passes on main again. The decoded paths do not change.

### Changed (pool locale-pair set generated from certified pairs, GEN-STREAM-ALL S1b-A, 2026-11-30)

The set of Faker locale pairs that may use the pool path is now generated from the certified pairs file instead of a hand-written list, and a test fails when the committed set and the generator disagree. The set is the same 135 pairs, so generated output does not change.

### Changed (the unified slice takes passthrough columns of any Arrow type, UF-DOMAIN S2, 2026-11-26)

The unified slice now converts only the columns a rule changes or reads to pandas. A passthrough
column that nothing reads (no `group_by` sibling, `when:` or `derived` read, or `joint_mask`
`key_by`) stays in the source table and is written from it, so a `decimal`, a nullable `int64` or
a `timestamp` column that no rule touches no longer sends the whole table to the full-frame
route. Columns the lane converts keep the round-trip check and the per-strategy type check.
The output bytes are the ones the previous change already wrote for untouched columns; only more
tables now reach this route. A source with a stored `pandas` index or a null-typed column keeps
the full-frame route.

An untouched column that `pandas` cannot hold, such as a `time64[ns]` value with nanoseconds or a
`date32` past the year 9999, is now written unchanged when its table runs on the unified slice. On the
full-frame route, for example a `hash` or `faker` table without the native companion, Decoy still
refuses it with `full_frame_value_unrepresentable`.

### Changed (Experimental: `arrow_to_frame` pandas blob filter, DATE-RANGE-SENTINEL S5a-1a, 2026-11-30)

`arrow_to_frame` now passes pyarrow only the pandas descriptors of the fields the table still holds. A malformed or mismatched descriptor of a column that a projection removed no longer breaks the conversion or changes another column. The signature is unchanged.

### Added (composite person sex and age, 24p E3, 2026-11-30)

`composite_person` can emit `sex` and `age` when a generation group asks for them. `sex` is `F` or `M`, drawn from the row's own derive, and the first name then comes from the matching female or male pool (new registry names `person_first_name_female` and `person_first_name_male`). `age` is whole years from the row's `dob` to the fixed anchor date, with the birthday rule; it reads no clock. A group that asks for neither field gives the same output as before.

### Added (Checked source dates, DATE-RANGE-SENTINEL S5a-1a, 2026-11-30)

Two reason codes for the checked source read: `runtime/source_date_unrepresentable` and `runtime/source_date_type_unsupported`. No run route raises either yet. The checker `decoy_engine.io.check_source_dates` refuses a column that holds dates inside a container type. For a column a date strategy reads, it also refuses a date dictionary, pandas metadata that would change the column or cannot be read, and a `date64` with a time of day. The error names the table and the column, and no value.

### Added (shared digit checks, FIT-CODES-TEXT slice E, 2026-11-29)

`decoy_engine.profiling` now exports `ascii_digits_mask` and `leading_zero_mask`. The first is true for a cell that is only ASCII digits. The second is true for an optional sign, a zero, then another ASCII digit. The scan leading-zero count and the digit-class learner both use them, so the scan now counts signed codes such as `-01` and no longer counts a zero followed by a Unicode digit. The starter-config note says the count only.

`distribution_snapshot_document` takes an optional keyword `padded_code_columns`. A digit-only categorical column named there, and withheld by a detector or by the release floor, is written as redacted free text with its lengths and digit class and no labels. Without the keyword, or with `include_values=True`, nothing changes.

### Added (Recursive scratch child removal, F25-S2A-1C-II-A0, 2026-11-25)

`ScratchArena.remove_tree(component)` removes a child directory and everything under it without following links, and returns a `CleanupReport`. It never raises `OSError`: a failure leaves the rest in place and reports `RETAINED`. The existing `remove` is unchanged.

Tree removal stops at a mount. On Linux it reads `/proc/self/mountinfo` and keeps the tree when the table cannot be read, parsed or matched to the directory. Every removal compares its root with the held parent's device, and the proof marker of a stage or arena is removed last, so a removal that stops part way can still be reclaimed.

### Added (locator credential recognizer, LOCATOR-CREDENTIALS E-S1, 2026-11-25)

`decoy_engine.safe_output` gains `scan_locator`, `LocatorScan` and `LocatorKind`: one recognizer that decides whether a file locator carries credentials (userinfo, a non-empty query or fragment, an authority that is not a host) and returns the text to show and the text safe to publish to a third party.

`fileaccess.shown` now returns the locator with credentials replaced by `<redacted>` under the ambient policy. Engine messages that showed a credential-bearing URL now show it redacted. Nothing outside the replaced span changes: case, separators and backslashes stay as written.

### Security (Default export drops non-local locations, ENGINE-EXPORT-REMOTE-PATH E1, 2026-11-28)

A default library export (`records.export_lines` without `keep_paths`) no longer leaks a URL,
host, query token or userinfo. A path field or the `pipeline` label keeps its file name only when
the whole value is a plain local path; any other value becomes `(remote location)`. An evidence
name (a fingerprint or `row_counts` key, a strategy table, a warning column and the other loose
names) that `approve_name` refuses gets `(remote location)` or a numbered form, the same for each
raw value in the record. Envelope, label, link and producer keys that the envelope models do not
declare are left out. Each such record is listed under `unstripped`. `Member.shown()` in config
refusals shows `<file>` for any value that is not provably local.

Local paths that change: paths with `@`, `?`, `#` or `%` (`payroll#2026.csv`), paths with a
doubled or leading double separator (`//tmp/x.csv`, `\\server\share\f.csv`) and paths with a
colon outside a drive prefix (`customer:/data/t.parquet`) now export as `(remote location)`. A
run-result `sample.scratch` folder is now reduced to its file name like the other run-result
paths. `keep_paths` output is unchanged.

### Added (Numeric source admission code, BTN-A1, 2026-11-29)

A new route decline code, `route/source_type_not_numeric`, names a `bucketize` or `top_code` column whose source type the native numeric path does not take. Nothing routes to the native path yet, so no run changes. The check that proves pandas metadata keeps a column as it is now takes the target type set, and Faker admission is unchanged.

### Added (GEN-PROVIDERS, E2, 2026-11-23)

A generate column can now use a composite provider: `composite_person`, `composite_name_email`, `composite_city_state_zip`, `composite_address` and `composite_provider`. Each output is its own `type: provider` column, named by `field`. Columns of one table that share a `provider` and a `group` (default: the provider name) take their values from one draw per row, so an email is built from that row's first and last name and a ZIP belongs to that row's state. A second `group` in the same table gives a second person. `composite_custom` is still refused.

`decoy validate` refuses a composite column with no `field`, an unknown `field`, the same `field` twice in one group, and a group whose columns disagree on `locale` or `determinism`. A group's values do not change when you reorder, rename or add columns.

The six masking composites are now built from one descriptor table (`COMPOSITES` in `decoy_engine.generation.composite`), read by the registry binding, the wiring check, the masking handler and the column-access declarations. Masking output is unchanged; a new digest test pins the handler's output for all six composites in both modes.

New reason codes (all unreleased): `plan/generate_provider_field_unknown`, `plan/generate_provider_field_duplicate` and `plan/generate_provider_group_mismatch`. The registry version and manifests change at the release.

### Added (Sample marker in build_run_result, SAMPLE SE4, 2026-11-29)

`build_run_result` takes an optional `sample` keyword that sets `RunResult.sample`, and `decoy_engine.run_result` exports `SampleMarker`. Without the keyword the document has no `sample` key and is unchanged. The `decoy-run-result/v1` contract text now says a sample run sets this member.

### Changed (validators run on the streamed and bounded routes, EXPECT-OFF-ROUTE S3, 2026-11-29)

A `validators:` block no longer keeps a job resident or off the out-of-core route. A write proxy
(`decoy_engine.validators.observe_sink`) wraps the run's sink and hands each published batch to the
run's validation session. The session finishes in `observed_commit`, before the post-scan gate and
before the inner commit, so a failing check raises `ValidatorFailedError` and the ordinary publish
unwind aborts the stage. A validator failure is not recorded as a failed commit. A table that
reaches the sink around the proxy is refused at the commit with `runtime/validator_table_not_observed`.
The proxy keeps the inner sink's capabilities: a write, commit and abort sink gets no `write_batches`,
and a four-method sink keeps all four.

A check that compares output to input (`leak_check`) reads the source rows that match each published
batch: a resident table is sliced at the published offset, a lazy source is read a second time in
batches (scoped columns only), a loader-backed sequential table is kept narrow by the loader tee, and
the out-of-core route feeds the pair at the join. A keyed check (`fk_intact`, `parent_window_respected`,
`reconciliation_holds`) takes parent and child in either order.

Two jobs stay resident: quarantine on the `validation_fail` trigger (`quarantine_enabled`, unchanged),
and a job whose sink is a plain callable that cannot take a written table back
(`route/validators_need_transactional_sink`). The callable receives each table once, after the run is
judged. The out-of-core collector (`_validate_batch.py`) and its admission allowlists are removed, and
the out-of-core route now runs every validator on every strategy. The routing helpers
(`decide_execution_route`, `_sequential_eligible`, `bounded_admission`, `resolve_execution_route`) no
longer take `validators` or `validators_ooc_safe`; the physical plan inputs carry `sink_resident`, the
reason a validator job stays resident for its sink, in place of `validators`. `post_scan_sink_kind`
looks through the validation observer, so the post-scan gate still reads a wrapped reference sink.

The reason codes `route.validators_present` and `runtime.out_of_core_validators_not_admitted` are
tombstoned (`deprecated_in` is stamped at release). `route.validators_need_transactional_sink` is new.

### Changed (Sequence, constant and distribution columns build Arrow arrays directly, GEN-VECTOR-STREAMS S1, 2026-11-28)

Streamed generation now builds sequence, constant and distribution columns as Arrow arrays without an intermediate Python list. Output bytes do not change for any seed or batch layout.

### Fixed (residual-PII checks fail closed, POSTMASK-FAIL-CLOSED, 2026-11-24)

- The resident-frame residual-PII check now reports an error finding when its source comparison raises, as the batch check already did. Before, the failure read as a clean check.
- Both residual-PII checks report a source comparison that raised on a column the run may write, even when no detector fires on it. One writer query (`decoy_engine.plan.column_access.written_columns_by_table`) names the written columns per table: each entry's own target, joint_mask siblings, composite bundles, `derive` targets and every FK child key column. `run_pipeline` asks it once, over the run's own graph and registry, and the post-scan reads that answer. A passthrough column is exempt from the source comparison only when the query proves no other writer owns it, so a passthrough on a joint_mask sibling, an FK child key or a table with an unknown writer is now compared. Both checks compare and count list, map and struct cells in one form, so a list never equals its one element and a constant list counts as one value on either path.
- A source distinct count that failed is no longer read as a varied source. The column is graded as both a constant and a varied source. When the two final grades differ the finding is an error, and when they agree that grade stands, so unchanged hash output with an email hit stays `fail`.
- The detectors and the post-scan runner read every cell as text through one rule. Bytes of any kind, including numpy fixed-width bytes and Arrow binary columns, decode as strict UTF-8, so a byte-encoded email reads as the email. Bytes that are not UTF-8 raise `UnreadableCellError` (a `DecoyError` and a `ValueError`) with fixed text and the new code `runtime/cell_unreadable`, and the check reports an error finding.
- A post-scan check that cannot compare a source cell no longer turns a blocking finding into a warning. A coded engine error inside the policy comparison propagates unchanged.
- The resident column suite reads nullable integer columns as exact integers, as the staged batch reader does, so a nine-digit number with a null in its column no longer reads as a float and goes unscanned.
- A deferred (report-only) post-scan whose suite raised now reports the error class in `pass_failed_with` with a verdict, where the run used to continue with no report. Under `post_scan.ner_findings: fail` that `check_error` blocks the run, because the NER findings it would have judged are unknown.
- A relationship that cannot be read now raises from the gate's tee and quarantine hooks instead of being left for the check.
- One comparison authority (`decoy_engine.internal.cell_identity`, PM-1) decides whether a source cell is the same value as its output cell and counts distinct cells, on the frame, standalone and batch paths. The frame path reads the frame cells before any Arrow conversion, so `{"k": None}` and `{}` stay two values and a column Arrow refuses keeps its identity. Numbers compare at their exact value, so `Decimal("0.1")` is not the float 0.1 and an int past 2**53 is not its nearest double; dates and durations compare as exact attoseconds whatever their unit, calendar months stay apart from durations, and an aware instant matches a naive one at its UTC or its own wall clock. Text matches a non-text cell only when it is a listed export spelling of it (`str`, `repr`, a plain numeral of the same value, ISO and pandas date text, or JSON), so a Decimal written as its exact text, or UTF-8 bytes written as their text, now count as unchanged. Equal sets in another order are one value. A NumPy record at any depth, a container that holds itself, or an unhashable object of no known kind is refused with `CellNotComparableError` (a `DecoyError`, fixed text, classified as `post_scan/check_error`): only that column gets an `error` finding, and its other columns and tables are still checked. A policy column whose source holds one value passes as unchanged only when its output holds one value too.

### Fixed (when: reads the original value, WHEN-READS-SOURCE S2, 2026-11-23)

A `when:` picks rows by the row's original values, from any column. "Mask `email` only on rows
where the original `country` = 'US'" now holds when the job also masks `country`. Before, a job
that hashed `status` and gated `zz_email` on `status == 'active'` compared the hash to `'active'`,
selected no rows and wrote every email unmasked; renaming `zz_email` to `aa_email` changed the
result. Output is now independent of column order and names. A config whose `when:` named a column
masked earlier masks different rows than before.

The chunked native route and the unified slice already read the original values, and they now take
these tables instead of declining them. Their evidence no longer lists
`when_predicate_reads_masked_column`, and `executed_backend` is the native backend.
Out-of-core still refuses `when:`.

A route that forgets the pre-mask snapshot of a `when:` column fails with the new runtime error
`when_source_snapshot_missing`. No supported route does.

On the pandas routes, a `when:` on a masked column must name columns the table holds before masking
starts (source columns and `derive` targets). For a config that passes the existing declaration
and stored-index checks (which can refuse first with their own codes), a name that only a masking
column creates fails with `when_expression_error` before that table is masked. Main raised the
same error when the creating column ran after the gated one, and read the created values when it
ran before. On main, a read missing from the table could resolve to a stored pandas index when the
engine's internal alias for that read (`_w0`, `_w1`, ...) matched the index name. It now fails
with `when_expression_error`. If the gate should read index values, materialize them as a data
column and use that column's name in `when:`. A `when:` on an FK child column or a composite
bundle is not evaluated, as on main, and those jobs run as before. The refusal follows each
route's existing failure contract: a transactional sink publishes nothing, and a plain callable
sink or a chunk stream may already hold earlier tables or chunks.

Work order is unchanged: the order of masking nodes is the order it was before, a plan raises
`cyclic_work_ordering` exactly when it did, and nodes write into the live frame one at a time.

Fixed: a `when:` gate, a gated `joint_mask` and a `date_shift` with `group_by` now pick rows and
their pre-mask source values by position. A source that stores a repeated, unsorted or string
index (a Parquet file written from a pandas frame) no longer gives a gated joint mask both source
keys, and the stored index comes back unchanged in the output.

Added: the runtime reason code `runtime/when_source_snapshot_missing` (value-free) is raised when a route evaluates a `when:` without the pre-mask snapshot of a column it reads.

Changed: a gated joint mask feeding deterministic Faker on a rewritten nullable-int column now fails closed (`float_canonicalization_unsupported`) until S2b. Before, Faker keyed from the integers the source held before the rewrite.

### Added (isolated readback memory cap, F25-G7-3, 2026-11-27)

`run_pipeline_isolated` refuses to read a child's staged output back when a strict lower bound on what the driver would then hold is above the host or cgroup memory ceiling. The run ends `crashed` with the new reason `decoy.isolated_readback_capacity_exceeded` (`decoy/isolated_readback_capacity_exceeded`, in `CAPACITY_REASON_CODES`), nothing is published and the stage is removed. A run whose bound is at or under the ceiling, or whose ceiling cannot be detected, reads back exactly as before. `IsolatedRunResult.extra["readback"]` carries the figures. `decoy_engine.execution.pipeline` exports `check_readback`, `kill_ceiling` and `INSUFFICIENT`.

#### Memory failure while reading staged output

A memory failure while the driver reads staged output back, including `OSError` with `ENOMEM` and Arrow errors with a known memory marker, now ends the run `crashed` with reason `decoy.process_out_of_memory` and fixed text. It was `decoy.publication_failed`, and a bare `MemoryError` escaped as a raw exception.

On the isolated route, a memory error once publication may have started reports an unknown publication state (`decoy.process_out_of_memory` with publication state `unknown`). Rerun with the same operation id to confirm. A memory error before that point reports `not_published` and removes the stage. Neither path raises a raw `MemoryError`.

#### One memory boundary on both routes

`run_pipeline_isolated(isolate=False)` returns the same coded memory result as the isolated route: `process_out_of_memory` with publication state `unknown` from just before `publish_resident`, and `not_published` before that when there is no `output_dir`. It no longer lets a raw `MemoryError` escape.

An `ArrowMemoryError` during publication measurement or vault segment decoding is raised like any `MemoryError`. It is no longer reported as a failed receipt or a malformed vault segment. `ParquetTransactionalSink.commit` and `DeliveryStage` raise it, as they already raised a bare `MemoryError`. The reason adapter reports `process_out_of_memory` when classification itself runs out of memory, and a strict file-access policy raises `MemoryError` when rebuilding a scrubbed error runs out of memory. `fileaccess.reraise_memory` is removed.

#### One private job directory per isolated run

`run_pipeline_isolated(staging_dir=...)` now works in its own private `decoy-isolated-run-*` directory under `staging_dir` and removes it when the run returns. `payload.json`, the source copies and `staging_output/` no longer appear at the top level of `staging_dir`, a file or folder already there is ignored and kept (it was refused with `SCRATCH_UNSAFE`), and a retry or a governor reroute in the same root never meets an earlier run's files. A run's cleanup is owned by one `CleanupLedger`: a path is recorded before it is created and released only when a lookup shows it gone, and a removal that fails is retried. A refused or failed publication reports its cleanup state from that record. `fileaccess.remove_tree` is no longer exported; new exports are `CleanupLedger`, `Deferred`, `allocate_protected_dir`, `capture_publication_stage` and `discard_publication_stage`.

### Fixed (Quiet fallbacks that weaken output, PROP-FALLBACK-E-F1, 2026-11-25)

A8a: a `targets:` key that names no configured table is now refused with `config/target_table_unknown`. Before, the writers skipped it and the run exited 0 with no file. A source name alone is not a valid target key.

A2: `geo_generalize` with `state` in its cascade raises `ExecutionError` with `runtime/reference_table_unavailable` when the shipped `us_zip5_city_state` table cannot load. Before, it logged a warning and blanked every state value. A cascade without `state` never loads the table.

D9: importing `OpenDpReleaseSession` from `decoy_engine.quality.dp_budget` still works but emits a `DeprecationWarning`. Import it from `decoy_engine.quality.dp_session`. The old path goes away in v0.30. A3 and A6 remove two catch-alls that could not trigger on a correct build. A new `swallowed-broad-except` sentry fails any new broad handler under `src/` that keeps going after the exception, with a shrink-only baseline.

### Changed (ratchet base run, RG-E3, 2026-11-29)

Test tooling only; no engine behavior changes. `scripts/dev/ratchet_check.py --with-base` runs the checker copied from the merge base against the branch tree, so a branch cannot excuse a baseline change by editing the checker or its helpers. The gate's `sentry` step uses it on the branch tree, fails when the checker is missing, and prints decision and waiver lines to stderr even when it passes. A new registry field is admitted only with a fresh `[checker_change]` row, a matching checker edit, and no baseline edit.

### Security (log records carry no exception text, F31 AE3, 2026-11-24)

Every log handler the engine builds now carries `decoy_engine.safe_output.SafeRecordFilter`. An exception passed as a log argument prints as its type name, and a logged traceback prints only the exception type and the file, line and function of each frame. A traceback text cached by another handler is not printed. A host program can attach the same filter to its own handlers. The disguise loader, Faker locale fallback, memory monitor and model pack loader no longer log exception messages.

Host log handlers that run after the engine handler (for example Sentry integrations) no longer see the exception object, because the filter clears `exc_info` on the record.

A mapping argument that is not a plain `dict` (a `Counter`, `OrderedDict`, `defaultdict`, `UserDict`, `mappingproxy`, `ChainMap` or a caller `Mapping`) prints as `<mapping>` in engine logs, and so does a `dict` with a key that is not a `str`, `int`, `float`, `bool` or `None`. Pass `dict(counter)` at the call site to print its items.

A list, tuple, set, frozenset or dict that sits deeper than the filter scans prints as `<nested>`, and a `str` subclass prints as a plain `str`, so an exception inside a deeply nested argument cannot print its text.

Any other iterable (a generator, a custom class with `__iter__`, an array library object) prints as `<nested>`, a dataclass or attrs instance prints as `<object>`, and a `deque`, dict view or `slice` is shown with its exception items as labels. Attributes passed with `extra=` go through the same filter.

An object the filter has no row for (a `SimpleNamespace`, an `argparse.Namespace`, a `functools.partial`, a bound method, or any caller class) now prints as `<object>`. Numbers, paths, `Decimal`, enum members, dates and times, `UUID`, classes and functions still print as before. When the filter itself fails, attributes passed with `extra=` are replaced as well as the message.

Only an exact builtin or an exact scalar type (`Path`, `Decimal`, `date`, `datetime`, `UUID` and similar) prints through its own repr. A subclass is rebuilt as the plain builtin (a `namedtuple` prints as a plain tuple), a number subclass (an `IntEnum` member too, so `%d` still works) is copied to `int`, `float` or `complex`, any other enum member prints as `Class.NAME`, and any other subclass prints as `<object>`.

The filter also drops the formatter's cached `record.message`, so a JSON formatter that dumps the record's attributes cannot print text an earlier formatter cached, and an `extra=` key that is not a string no longer sends the record to the fallback.

The set of standard record fields the filter leaves alone is read from a `LogRecord` built directly, so a host record factory that adds a field (for example `error`) no longer exempts it from scrubbing.

### Added (impact map builder for test selection, ENGINE-SELECT S1, 2026-11-26)

`scripts/dev/impact_map.py build` now records, for every default test file, which src functions it
executes and which tracked repo files it opens or lists. Each file runs in its own process under
coverage (sysmon on Python 3.12, subprocesses included), and the audit hook proves it ran in every
child process. The map is a versioned `impact-map.json.gz`, written only when every file has an
outcome and the build venv matches the gates venv. `impact_select/_select_map.py` reads it and
refuses any map it cannot trust.

No engine behavior changes and `gates.sh` selection is unchanged. The selector that uses the map
comes in a later slice.

### Fixed (Validator parameter refusal at a list entry, ENGINE-MAIN-S7, 2026-11-28)

A bad parameter on a `validators` list entry now gives its refusal with the entry position, for example `validators[2].params.min_rows`. Before this fix, it stopped with a `TypeError`.

### Changed (fitted datetime range, DATE-RANGE-SENTINEL S5b, 2026-11-28)

The fitted datetime sampler refuses a snapshot it cannot hold, before it draws anything, with `plan/generation_unbounded_column`. The error names the property (`min`, `max` or `year_bins`) and never a value.

- A fitted bound outside the pandas nanosecond limits (1677-09-21 00:12 to 2262-04-11 23:47 UTC) now refuses with `FittedRangeError`. Before, it failed with an uncoded `OverflowError`, `OutOfBoundsDatetime` or `ValueError` that could quote a date.
- Behavior change on `ColumnGenerator.generate_column` (QA F7 is reversed): a live year bin outside the snapshot's min and max years now refuses with `year_bins`. Before, a bin past the max was clamped into the max year, and a bin before the min put every row on the min instant. Snapshots written by profiling never trip this, because the min, max and bins come from the same values. A snapshot with max before min still gives null cells only when both bounds are inside the nanosecond range; a far bound refuses first.
- The statistical generator now refuses a live year bin outside years 1 to 9999 on plan compile and on `sample_column` with `plan/generation_unbounded_column`. Before, it failed at draw time with an uncoded `ValueError`. A profile with a live 9999 bin (a `9999-12-31` sentinel) still compiles and samples: the final year ends at its last instant. Window admission still refuses a live 9999 bin, as before. A far fitted bound with in-range bins, and a zero-weight far bin, still generate.
- The first and last partial years of the nanosecond range (1677 and 2262) now sample inside the snapshot's min and max.

### Changed (validators run on the resident route that was chosen, EXPECT-OFF-ROUTE S2, 2026-11-24)

`execute_route` opens one validation session beside the post-scan gate, before any source is read, so
a bad validator entry fails at the start of the run. It feeds the session every resident output that
no earlier step folded, finishes it before `settle`, and stores the report in
`quality_metrics["validation"]`. On the unified slice, full frame, the mixed route and the physical
drivers, a failing check raises `ValidatorFailedError` before the run returns. The out-of-core route
checks each batch as the sink receives it, after declared formatting, and a `TransactionalSink`
aborts on a failure. A standalone `ShadowCoordinator.run` of a generation or mixed plan also raises
when its configured validators reject the result. A bad validator entry or parameter is reported by
entry index and parameter name, never by value. A table has one folding observer: a second observer adds nothing.
Validators do not change what a plain callable sink receives. The unified slice judges the rendered
bytes after post-mask quarantine, as full frame does. A lazy source that a check pairs with its output
is read in batches.

The unified slice, the mixed route and the physical drivers no longer decline a job for having
validators. The streamed and bounded routes (auto-chunk streamed, sequential foreign-key,
out-of-core, multi-table split) still keep a validator-bearing job resident until the next slice.
`ShadowContext.from_key_provider` no longer takes `validators` and `ShadowContext` has no
`validators_requested`, because validators do not decide admission.

A validator parameter error or finding never carries the parameter text: a bad regex, a non-numeric
`max_identical_ratio`, `min_rows` or `tolerance` is reported by validator and parameter name through one
parser (`validators/_params.py`), and a failing `regex_match` finding no longer quotes its pattern.
A standalone shadow run judges its result with the judgement config its physical plan carries (`PhysicalPlan.validation_config`: the validator entries plus the tables, relationships and quarantine setting they read, frozen with the captured inputs), whatever route it takes. With a validation session bound, it feeds that session instead, and refuses the run (`runtime/validator_config_not_owned`) when the session judges a different config (compared with types preserved). A table left to an owner needs an open session (`runtime/validator_session_unavailable`). Leaving a `bind_validation_session` scope cleanly closes the session, so rejected rows cannot leave it unjudged. `close()` raises the same verdict each time it is called. `ParamError` is a config rule error, also when `ValidationSession` rethrows it with its entry index.

Every table a run delivers is judged exactly once. Marking a table complete no longer counts as
judging it: `ValidationSession.close()` finishes the session, then raises `ValidatorFailedError` for a
finding on any table no caller judged, whichever step fed it. Full frame's quarantine pass records
its verdict, so a covered failure is not raised twice. The out-of-core collector records its own
verdict under an owner token. A step may leave a table to another caller only with an explicit owner
token (`ShadowContext.validation_owner`; the unified slice sets it), and `close()` refuses a table
that was deferred or marked complete but never fed, with the new reason code
`runtime/validator_table_not_observed`.

### Fixed (bounded Parquet profile recovers unholdable dates and times, PREFLIGHT-ARROW-PROFILE, 2026-11-25)

A Parquet file can hold a `time64[ns]` value with a sub-microsecond part or a date outside
years 1 to 9999. Arrow reads it, but converting the first 10,000 rows to pandas failed, so
`estimate_job_capacity` returned `capacity_source_unprofilable` for a file the run publishes
exactly. The bounded profile now tries the whole sample through pandas first, as before. Only
when that conversion fails on a flat Parquet file (local, S3 or GCS) made of date32,
time64[ns], text and integer columns does it convert the sample column by column and profile
the failing date or time column from Arrow. A plain `run_pipeline` over such a file fails with
the coded `full_frame_value_unrepresentable`, and that error no longer chains the pyarrow error
that quoted the value.

When the recovery does not apply, a column pandas cannot hold fails with the coded
`source_column_unrepresentable` from the shared source read, in the profile and in
`estimate_job_capacity`. Any other conversion failure in a bounded profile of a Parquet file or
a supplied table now fails with `bounded source profile failed (<label>)`, with no value, name
or pyarrow text. The
profile's duplicate-column `ValueError` now says "table 't' has N duplicated field name(s)"
without naming the columns.

### Added (Array bucketize and top_code kernels, BTN-S1K, 2026-11-25)

Bucketize and top_code now have shared array kernels that give the same labels as the pandas strategies. They are available for native and out-of-core integration and are not yet used by those paths. A bucketize value outside the supported range becomes a row error. A bucketize integer width of 2**53 or more is now refused by the plan check. A float width works on any integer dtype, and top_code prints its labels from the integer source.

Plan checks and kernels refuse a label or truncate mask character that has no UTF-8 form. The error messages for top_code bounds, presets and labels, and for truncate, name the column and the rule but no longer repeat the submitted value.

Snapshot refusals now hide credentials in column names in both the error message and the reported config path.

### Fixed (S3 ranged reads are checked before the body is read, F25 G7-1, 2026-11-25)

A profile read of an S3 object accepted any answer to a range request. A store that ignored the
range and sent the whole object, or answered other bytes, was read as if it were the bytes asked
for. S3 and GCS now share one check: the answer must be a 206 whose `Content-Range` is exactly the
range asked and whose `Content-Length`, when sent, matches. Anything else stops the read with the
existing `unexpected` connector error before a byte of the body is read. GCS size and generation
come from one metadata reload in the connector stream and in the profile reader.

A CSV sample or schema read over a wide window parses as it did before the value-free change, so
its memory use is the same as before. A column that mixes numbers and text is still read as text in
`schema()`. Parquet `to_frame` keeps `attrs` from the file metadata, as `pandas.read_parquet` does.

### Fixed (cloud profile reads no longer carry data in their errors, F25 G7-1, 2026-11-25)

A Parquet conversion failure on an S3 or GCS object, and a CSV schema read over a window that
mixes numbers and text, could put a data cell in the error text. Both now leave with fixed text.
A CSV column that mixes numbers and text is text in the schema. An
invalid-UTF-8 CSV no longer keeps its input bytes in the error.

### Added (cloud table reads are bounded and pinned to one object version, F25 G7-1, 2026-11-24)

`to_frame` on the S3 and GCS profile readers no longer downloads the whole object. Parquet is
read through the footer and one row group at a time over ranged requests. CSV is streamed to
pandas in 1 MiB ranges. Every ranged read is pinned to the object version seen at open: the S3
ETag through `IfMatch`, the GCS generation through `ifGenerationMatch`. An object that changes
mid-read, or a range that comes back short, stops the read with the existing source-changed
error. A GCS media response that ignores the range or arrives transcoded is refused before its
body is read. The CSV sample window now stops at 64 MiB with `connector/sample_window_exceeded`
instead of growing to the whole object. The GCS connector's `open` uses the same pinned ranged
read. SFTP reads stay at 1 MiB.
A GCS object stored with a content encoding (for example uploaded with `gsutil cp -Z`) is
refused with `connector/stored_content_encoding`, not a generic GCS error.

### Added (Strategy shapes in the catalog, COLUMN-SHAPE-RULE E5, 2026-11-26)

`StrategyInfo.shape` says which column shapes a strategy reads: its family, the column-entry field that declares how to read text (`provider_config.date_format` or `logical_type`), and the shapes it admits. It is read from the plan check's own shape table. `decoy_engine.profile.source_schema(reader)` is now public. The scan records each column's observed shape on `FieldStats.shape` for the starter; scan and profile documents do not carry it.

#### Changed: the starter writes date_format only for text dates

The starter config writes `date_format` for a date column that is text or of unknown shape, as before. When a detector matches a typed date (a Parquet date or zoned timestamp), it writes a `date_shift` with no `date_format`. A column whose shape `date_shift` cannot read (integer, naive timestamp) gets the fallback strategy instead of a `date_shift` the compiler would refuse.

### Fixed (text_mask date spans at the calendar edge, DATE-RANGE-SENTINEL S4, 2026-11-27)

A `text_mask` date span that the `date_shift` offset would move past year 1 or year 9999, such as `9999-12-31` with a positive offset, used to stop the run with a bare `OverflowError`. It now becomes the configured `token`, the same result as a date span that does not parse. The rest of the cell is masked as before. The token holds no part of the source date, and no log line or error names it.

### Changed (internal, PER-COLUMN-ROUTING S0, 2026-11-28)

The oracle route wrapper of a chunked mask run moved into its own module, `_oracle_route`. The per-chunk oracle step itself is in `_oracle_step.py`. Output, routes and errors do not change. This prepares per-column routing, where one table can send some columns to the native route and the rest to the oracle.

### Added (lazy compressed CSV and route sink fact, RUN-STREAM-E6, 2026-11-25)

A compressed CSV source (gzip, bzip2, xz, zip, tar or zstd, by the declared file name) now gets the lazy CSV backend, so a streamed run reads it one chunk at a time instead of loading it whole. `read_csv_source` takes an optional `compression`; the default still infers from the name. A decoder failure (gzip, bzip2, xz, zip, tar, zstd or invalid UTF-8), including one found by the headerless width scan of a direct `read_csv_source` call, is the value-free refusal `chunked_passthrough_value_unrepresentable`, with the decoder's text never carried.

`decoy-run-result/v1` gains the optional `route.sink`, and `build_run_result` takes `sink=` (default `None`). The value is `"used"` or one reason code and is a safe reference, so free text is refused. A document without it reads as `null`.

The compatibility contract now lists `spill_parent`, `committed_table_path` and `bounded_write_batches` as optional members of a caller's sink.

### Changed (One FPE checksum decision, FPE-CHECKSUM-NATIVE-S1, 2026-11-25)

Every route that admits an fpe column now asks one function whether a checksum config may run natively. Today none may, so a checksum column still declines to the pandas oracle and its output does not change. The compiled kernel wrapper refuses a direct checksum call before the FFI with a value-free error.

An fpe charset or checksum scheme string no longer appears in plan, kernel or oracle error messages. The reason codes are unchanged. A checksum scheme that is not a string now declines with the coded reason instead of raising `TypeError` on the native routes. A nonempty list as the scheme still raises `TypeError` at plan validation.

Unmask refuses an unrecognized checksum scheme before any row work and never copies the configured string into its report. A nondigit in an NPI or ISBN-13 prefix raises a checksum error that does not quote it, and an oversized fixed-width cell is refused without a copy sized to the cell.

An over-length NPI or other fixed-width value now reports "more than N" instead of a count that was cut short by the memory bound. Plan compile, the cipher and unmask now classify an FPE checksum scheme in one place (`checksums.classify_fpe_scheme`), so an all-null `iban` column is refused by unmask just like a populated one. Each caller keeps its own error code.

### Changed (Detector lists no longer need regex, INIT-SCAN-SCAFFOLD E1, 2026-11-26)

A `pre_scan` or `post_scan` detector list without `regex` is accepted and completed instead of refused with `config.detectors_invalid`: `[ner]` parses as `[regex, ner]` and `[]` as `[regex]`. Repeats and unknown sources still raise, and `ner_model` without `ner` still raises. The run-start pre-scan check uses the same rule through `PreScanConfig`, so its verdict is unchanged.

### Fixed (Fixed native type error text, F31-AE6, 2026-11-25)

When a keyed-hash or index derivation rejects a column whose Arrow type the native kernel does not admit, the `GenerationError` message is now the fixed text `the native kernel does not admit the input column type`. The error code `native_type_not_admitted` is unchanged. The message no longer carries the Arrow type, so struct field names and field metadata values from the caller's data cannot reach logs or error reports. The error also no longer chains the native exception as its cause or context.

### Changed (every source read goes through one conversion, SOURCE-READ-BOUNDARY S1b-1, 2026-11-24)

A source column that pandas cannot hold, such as a `date32` past year 9999 or a `time64[ns]` with
non-zero nanoseconds, now fails with a coded error that names the table and column and carries no
value. The error text of pandas and Arrow quotes the cell, so it is never shown. The full-frame,
sequential and chunked routes keep `full_frame_value_unrepresentable`. Profile, scan and fidelity
reads raise the new `runtime/source_column_unrepresentable`. The post-scan check raises
`runtime/post_scan_column_not_inspectable`, and the post-mask check marks the column with
`runtime/postmask_column_not_inspectable` and reports it as an error finding, even for a column with no configured strategy, so neither check
passes a column it did not read. A source stream that ends before the output marks every compared column
with `runtime/postmask_source_length_mismatch`, and the extra output rows are still inspected. A resident table with such a column used to be profiled as text and
now fails the profile read the same way.

The public chunked oracles `run_mask_chunked` and `run_mask_pipeline_chunked` used to let the raw
`ArrowInvalid`, `ArrowTypeError` or `ValueError` escape for such a column. They now raise
`ExecutionError`: `runtime/source_column_unrepresentable` when the first chunk holds the value (and
for a uint64-indexed dictionary column, at any chunk), `full_frame_value_unrepresentable` when a later
chunk does. Callers that caught the raw exception should catch `ExecutionError` and read `.code`.

Experimental: `arrow_to_frame`, `arrow_to_series` and `arrow_to_frame_pair` are exported as experimental names.
Each takes a required `on_unrepresentable(column)` callback that must raise.

When the distinct count of such a column also fails with an uncoded error, the column keeps
`runtime/postmask_column_not_inspectable`, so the error finding is still raised. Code outside
`execution/pipeline/post_scan` imports the gate functions from the package, not from `_gate`.

### Changed (stream-all pool take and pool memory charge, GEN-STREAM-ALL S1a, 2026-11-25)

Pooled Faker columns now hand Arrow arrays to the batch assembler instead of Python lists, through one pooled pick, `pool_take`. Output bytes do not change.

- Bounded generation charges a pooled Faker column for the pool's object form, its Arrow form and the conversion peak. Faker's locale provider tables are charged once per distinct locale of the run, before any locale opens. The charge covers every column that opens Faker (pooled, per-row and Faker-backed provider columns), the platform default locale, the default-locale check and every entry of a locale list. Each locale is charged its measured cold build: `it_IT` and `de_AT` cost more than the others. A job that needs more than the budget fails with `generation_budget_exceeded` before the first provider call.
- `PoolCache` counts the root buffers a pool's Arrow form keeps alive, including dictionaries nested in structs, lists and maps, so a small slice of a large array, or a column read from Arrow IPC, no longer passes a small cache limit.
- `generation.pool` exports `pool_take`, `faker_pool_resident_bytes`, `provider_init_bytes`, `provider_init_bound` and `run_faker_footprint`. The locale rule (`requested_locale`, `effective_locale`, `locale_entries`, `open_column_faker`, `DEFAULT_GENERATE_LOCALE`) is in `internal/faker_locale.py`, used by validation, budgeting, per-row and pooled generation and preflight. A locale alias such as `it` is charged as the locale Faker opens (`it_IT`). `table_batches` and `check_width` moved to `generation/stream/_batches.py` and load on first use.
- A Faker column with no `locale` now fails validation when the platform default locale is not a known Faker locale. The plan check refuses it with the reason code `generate_locale_unknown`, at `tables.<table>.generate_columns.<column>.locale`. Before, Faker fell back to `en_US` without a message, so the job produced English values. To fix it, set `locale` on the column, or correct the platform default locale.

Fixed: a validated locale list such as `["de_AT", "it_IT"]` no longer raises `NotImplementedError` when a Faker column generates.

### Changed (ratchet bounds, RG-E2, 2026-11-24)

Test tooling only; no engine behavior changes. `scripts/dev/ratchet_check.py` now fails a raised or dropped `max` and a lowered or dropped `min` on any baseline entry, unless an `approved_growth` row that is new in the diff names the key. The module-size, log-interpolation, locator-waiver and date-shift baselines record their ceilings as `max`. A new `sentry-limits` baseline records the scalar caps and floors the sentries read (module-size GOAL, MAX and MARGIN, the package fan-out limit, and the outbound-client and public-signature floors). It is a guard baseline: dropping a key needs an `approved_growth` row, and retiring the id needs a `[retired]` decision plus one `[retired_growth]` row per old key. An approval already on the merge base never re-arms a raise.

### Changed (Chunked entry contract and value-free schema error, PARQUET-CHUNKED-NULLABLE-INT S1, 2026-11-26)

The compatibility contract for `run_mask_chunked` now states a narrower exception. The oracle writes untouched columns from the source, so nullable integers above 2^53 and a `timestamp[ns]` of `-2**63` agree on both entries. The remaining differences are values pandas refuses, an adapter that is not exactly `PandasExecutionAdapter` (it runs the oracle leg and carries nothing), and the oracle typing each chunk alone.

The `chunked_schema_mismatch` message from the chunk schema rule no longer includes pyarrow's text, which can quote a source value, and the error carries no exception context. Callers that match on the code are not affected.

### Fixed (Test-flight failure text carries no cell values, TEST-FLIGHT-FIX bucket-perturb-date-format, 2026-11-25)

The test-flight assertion message and `report.md` now show the exception type name for a job error and the invariant name with a fixed category for a failed invariant. They no longer print the raw error or detail text, which could quote a cell value into the CI log. The checks run in the default suite.

### Added (native text span splice core, TEXT-REDACT-RUST-SPLICE S1a, 2026-11-24)

The native companion gains an additive entry, `text_span_splice`, with a contract getter, `text_span_splice_contract_version`. It stays on ABI 3, so an older core keeps working with a newer wheel and a newer core falls back when the entry is missing. The entry reads one `string` or `large_string` Arrow column and detects the requested built-in detectors per cell. Each detector has its own replacement (or keeps its text), and unmatched gaps have a separate replacement. It returns pieces of a string array and a Boolean mask. The mask is true for a non-null cell that Rust could not handle, so the caller repairs that cell in Python. A cell whose byte length does not fit the detector's 32-bit offsets is declined the same way. Overlaps follow the existing leftmost-longest rule, and the first requested detector wins an exact tie.

The core now reads one compatibility result per companion for the candidates loader, the legacy text_mask splice loader and the new entry. The result checks the ABI tag, the catalog version, the detector order and a known-answer test on synthetic cells, run through the same wrapper the jobs call (so an entry that cannot take `native_threads` is rejected on its own). No job calls the new entry yet, and masked bytes do not change. The splice buffer grows only from accepted output bytes, so a declined oversized cell reserves no memory. The piece ceiling is clamped to the 32-bit offset limit inside the splice loop, so a Rust caller that passes a larger ceiling cannot wrap an offset.

### Added (computed Faker draws on more routes, GEN-NONFAKER-DRAWS S2, 2026-11-24)

- The sequential route runs `uuid` and `random_choice` over strings on its kernels, in deterministic and non-deterministic mode. The values equal the whole-frame run.
- The out-of-core route runs a deterministic `uuid` or string `random_choice` over a string source. Its output type comes from one descriptor, so `masked_output_type` reports `int64`, `float64` or `bool` for a numeric `random_int_range` or `random_choice`.
- A computed draw whose output is not `string` is declined before it runs, with the new reason `route/faker_computed_output_type_unsupported` on the chunked and sequential routes. A forced out-of-core run refuses it with `runtime/out_of_core_faker_computed_output_type_unsupported` before any write. Auto routing falls through to the whole frame.
- `lorem_text` is a pool provider. It joins the native faker allowlist, so it runs on the chunked, unified and out-of-core routes like the other string pool providers. `address_full` is still refused at compile.
- A computed draw follows the live provider binding. A provider rebound through `ProviderRegistry.override` takes the same variant (computed, pool, or unsupported) on the whole-frame, sequential and out-of-core routes. The out-of-core route declines a rebinding that differs from the stock one, including a pool rebound to an adapter that is not the stock string one.
- The out-of-core route runs a pool column under a registered Faker callback only when the live adapter cannot reach that callback for the column's locale. The adapter resolves a given, empty or omitted locale itself (`faker_callback_reachable`), so a Mimesis binding with another default locale and a Faker fallback is declined instead of failing in Arrow.
- An all-null or empty computed column is Arrow `string` on every route.
- A `uuid` draw is admitted only when its hash kernel is bound and passes its self-test. A column whose kernel is missing stays on pandas (sequential) or runs the byte-identical reference hash (out-of-core).
- Chunked and unified native execution of computed draws stays deferred to a follow-up slice.
- The chunked pool-type checks skip a computed draw, so a stock `uuid` or string `random_choice` never builds a pool there.

### Fixed (config loader refusal text, F31 AE5, 2026-11-25)

Config loader errors now name the field and the expected type, not the supplied value or the file path.

- Every refusal in the name-hint, plan snapshot, joint-mask, code-set, statistical spec, reference table, model-pack and DP provenance loaders is built by one function, `config_refusal`. The text and the `path` come from a position, a closed problem and a closed expected type.
- A YAML value that fails to convert (`!!int text`), a list given where a name belongs, a URL given as a corpus name, a time zone in a Parquet column and a JSON syntax error no longer put their text in the error. A parse error keeps only its line and column.
- The name-hint loader no longer prints the directory path under the CLI policy. It names `pre_scan.name_hints/<file>`.
- A refusal from these loaders has no `__cause__` or `__context__`.
- `verify_corpus` returns `ok=False` for a corpus whose cells cannot be converted. `load_corpus` raises `CODE_SET_CORPUS_READ_ERROR`.
- The joint-mask missing `reference` path now carries the table and column bound by `at_position`, like its two sibling refusals.
- New sentry `tests/sentry/defects/test_config_refusal_text.py` fails on a runtime value in a loader refusal. The remaining sites outside the nine modules sit in a shrink-only baseline, migrated in AE5b.
- A file-system failure on a loader's first probe or read (an unreadable parent directory) is a value-free refusal too, for corpora, name hints and model packs.
- `verify_corpus` shows a report path with any credential removed (the config position under a strict policy).
- A name-hint manifest member given as a URL (`https://host/path/token`, or `//host/path`) shows as `<file>`. Its last path segment is no longer shown.
- A statistical column's `source_column` defaults to the column name only when the key is absent. An explicit `[]`, `{}`, `false` or `0` is refused as a wrong type with `statistical_column_not_in_snapshot`; before, it silently selected the column of the same name.
- One function, `decoy_engine.plan.refusal_error`, turns a built refusal into a `PlanCompileError`. The plan checks and the transforms use it. The sentry fails on a second construction that maps a refusal's `detail` and `key`.

## [0.28.5] - 2026-11-27

### Breaking for consumers

- `PipelineConfig` and `compile_plan` refuse `delivery.mode: best_effort`, a value that was accepted and had no effect.
- `TelemetryClient`, `ExecutionEvent` and `event_to_legacy_dict` are removed from the public surface; `ExecutionContext` loses its `telemetry` parameter, so its positional parameters `resolve_connector`, `derive_key`, `pipeline_derive_key`, `captured_outputs`, `pool_resolver`, `column_relationships` and `instance_default_locale` move up one (pass them by keyword); the 21 root names `BundlePool`, `CompositeAddress`, `PoolCache`, `composite_city_state_zip`, `EinAdapter`, `EinDomain`, `EinValidator`, `MrnAdapter`, `MrnDomain`, `MrnValidator`, `NdcAdapter`, `NdcDomain`, `NdcValidator`, `NpiAdapter`, `NpiDomain`, `NpiValidator`, `SsnAdapter`, `SsnDomain`, `SsnValidator`, `IdentifierError` and `IdentifierFormatError` are removed from `decoy_engine`; and the `FK_SELF_REFERENCE` validation code alias is removed (the reason code `fk.self_reference` stays)
- `read_fixed_width` on a file with no record (or with `max_records=0`) now types each column by the layout, a text field as a pandas `string` column, so an untouched column of an empty fixed-width source is written with its declared type (`int64`, `float64` or `string`) on every route, not `null` on the resident routes. For an empty fixed-width source this also moves: full and bounded `profile` dtypes change from `object` to `string`, `int64` and `float64`, so `profile_hash` and the physical `plan_hash` change; head, random and full scans report `integer` and `float` for numeric fields; and a `when` that gives string output on a numeric field (for example `redact` with `when: c > 2` on an int field) is now refused with `when_string_output_on_numeric_unsupported`, as it already was on a non-empty file, where it used to return 0 rows.
- `bucketize` with an integer width now turns a finite value of magnitude 2**53 or more, and any infinity, into a `format_error` row error with a null cell. A float width on an `int64[pyarrow]` column now labels a large value instead of raising.
- Parquet output with a null fixed-size list cell now raises `ParquetFixedListNullError` and publishes nothing.
- `ValidatorFinding` gains `failing_row_count` and lists at most `FINDING_INDEX_CAP` (10,000) row positions in `failing_row_indices` (all of them under quarantine `validation_fail`); `ValidationReport` gains `results` and its `elapsed_ms` is the time spent folding rows; `parent_window_respected` parses each date column with the format of its first value that pandas would use, and a parent table without its key or window column raises `ValidatorStateError` instead of a pyarrow `KeyError`.
- a job with no foreign keys under `auto` is now refused with `nonfk_full_frame_capacity_exceeded` in three more places where it used to start and be killed for memory: before a lazy Parquet source is read whole, before a resident table is copied for its transforms, and after a mixed generate and mask job declines to the full-frame route.
- the physical `plan_hash` and `activation_hash` of every unified-slice job change once, because the provider capability matrix gains a `draw` field and the registry fingerprint hashes it. `pipeline_config_hash` does not change, and no output value changes.
- `run_pipeline` with `subset_request="skip"` now refuses an invalid `subset:` edge at `split_subset_config` (the same codes as when the subset stage runs). 0.28.4 skipped the check under `skip`, so a config that ran there can now fail at the split.
- A temp directory that cannot take a new directory now stops the run with `runtime/scratch_root_unusable`. Before, the engine moved to another temp directory. `fileaccess.scratch_root()` chooses the directory from the first non-empty of `TMPDIR`, `TEMP` and `TMP`.

### Added (internal safe-text leaf, F31 AE1a1, 2026-11-24)

An internal `SafeText` type holds text written as a string literal in the calling code. An AST
sentry fails the build for any call that passes anything else, so a row value cannot become safe
text. At run time a refusal withholds the text and logs one warning per call site with no value;
under the test-only strict switch it raises instead.
No public name changes. Later F31 slices route error and log text through it.

### Changed (starter_config reads model hits, INIT-SCAN-SCAFFOLD E2, 2026-11-26)

`starter_config` now reads `TableScan.model_hits`. With no confident regex match, the first high-band classifier hit writes the entry of its detector (`source="classifier"`, `live=False`); a date detector without a complete format still writes `redact`. A confident regex match always wins. Review-band classifier hits and NER hits never change an entry. Every hit adds one line of evidence to the column's note (model id, version, detector id, band or rate bucket, no cell text), and a hit that disagrees with the regex match says the regex was kept.

`ColumnSuggestion.live` now means a deterministic rule chose the entry (regex, declared key, integer-unique hash, fallback). It is false when a model chose it. Before, it meant "written into the config", which is true of every starter entry. `ColumnSuggestion.decided_by` is new and read-only: `declared_key`, `regex`, `classifier`, `integer_key` or `fallback`. `confident_matches` in `_starter_inference` is now the one rule for a confident regex match.

`starter_config` refuses a scan whose table carries `scan_header_suspect`, with the new config reason `config/starter_header_suspect` at `tables[<index>]`. The message names no table or column.

### Changed (best_effort delivery refused at validation, DELIV BE0-E, 2026-11-27)

`delivery: {mode: best_effort}` now fails validation with the new reason `config/delivery_best_effort_unreleased`, reported at the location `delivery`. No run implemented the mode, so a config that asked for it ran as `strict` without a word. `decoy_engine.config.refuse_unreleased_delivery` runs the same refusal on a raw mapping, and `compile_plan` calls it first for entries that never build a `PipelineConfig`. `strict` and an omitted block behave as before, and `DeliveryConfig` and the frozen config schema still list `best_effort`, so lifting the refusal later is additive.

### Removed (unused root names, PROP-SURFACE E-S1a, 2026-11-25)

The root `decoy_engine` no longer exports `TelemetryClient`, `ExecutionEvent` and `event_to_legacy_dict`. `ExecutionContext` loses its `telemetry` field and parameter. Use `event_to_dict` for progress events.

The 21 top-level bindings that the F9 trim kept outside `__all__` are gone: `BundlePool`, `CompositeAddress`, `PoolCache`, `composite_city_state_zip`, the `Ein`, `Mrn`, `Ndc`, `Npi` and `Ssn` adapter, domain and validator names, `IdentifierError` and `IdentifierFormatError`. Import them from `decoy_engine.identifiers`, `decoy_engine.generation.pool` or `decoy_engine.generation.composite`.

`decoy_engine.internal.crypto.deterministic_hash` and the `FK_SELF_REFERENCE` alias on the validation codes are deleted. The reason code `fk.self_reference` stays.

### Added (Stability seam for the CLI census, EXPERIMENTAL-TIER S0, 2026-11-26)

`decoy_engine.contracts.stability` now holds `is_experimental_export` and `tier_key`, the engine census's identity rule moved out of the test tree so the CLI census can call it. No tier changes and no runtime behavior changes. `is_experimental_export` takes a source reader from the caller, so the module does no file I/O. Contract 3.6 names these functions as the consumer seam.

### Fixed (empty fixed-width type parity, EMPTY-LAYOUT-PARITY, 2026-11-24)

An empty fixed-width file written to a Parquet target gave different column types on the lazy
and resident runs. The lazy source takes its schema from the layout. The resident read built its
frame from the records, so with none every column was `object` and converted to Arrow `null`.
Since 0.28.4 writes an untouched column from the source table, the resident run wrote that `null`.
`read_fixed_width` now builds the zero-record frame from the layout, and the lazy and resident
readers share one layout-to-Arrow type map (`layout_arrow_schema`).

### Added (end-to-end proof and docs for the non-FK memory guard, NONFK-OOM S5, 2026-11-25)

The route narrative in `docs/execution-backends.md` now covers large jobs with no foreign keys: the
three routes, the resident-fit verdict, what "before the read" means for each entry point, and that
`--max-memory` does not move the memory ceiling. The bench script
`scripts/bench-auto-chunk/bench_nonfk_fallthrough.py` now records a refused run and an end-to-end
`decoy run` under a memory cap. The end-to-end run writes only into a fresh subdirectory of
`--workdir`, only the registered capacity refusal counts as a refusal, and the lower bound binds
full-frame trials only (`--phase after` expects W-P on the chunked route).
No engine behavior changes in this slice.

### Changed (Companion check-digit arithmetic, FPE-CHECKSUM-NATIVE S2a, 2026-11-25)

The native companion now holds one Rust copy of the luhn, npi, ean13, gtin, isbn13 and vin check-digit rules, locked to `decoy_engine.checksums` by a generated known-answer corpus. The FPE kernel and the text_redact `pan` and `npi` detectors call it. No masked value and no detector result changes.

### Fixed (bucketize range errors and float-width integer sources, BUCKET-TOPCODE-NATIVE S1a, 2026-11-24)

Three byte changes in the `bucketize` handler. None of them moves a plan hash or a seed.

- B2: with an integer width, a finite value whose float64 magnitude is at least 2**53 gives one `format_error` row error with the reason `value is out of range under bucketize` and a null cell. Before, the label was rounded or the cast failed with no code.
- B3: with an integer width, positive and negative infinity give the same row error and null cell. Before, the cast failed with no code. A valid NaN is still ordinary missing and gives no error. With quarantine on, the row leaves the main output. With the fail policy, the job fails before it publishes.
- B4: with a float width, an integer source of any pandas dtype is converted to float64 with round-to-nearest before the division. An `int64[pyarrow]` value of magnitude above 2**53 used to raise `ArrowInvalid` with the value in the message. It now gets the label NumPy `int64` and nullable `Int64` already had: 9007199254740993 at width 2.5 gives lower `9007199254740992.0`. Values below 2**53 and float sources are unchanged.

The range exit uses one function, `kernel.integer_width_exit_mask`, and one limit, `contracts.bucketize_width.EXACT_INT_BOUND`, which the `top_code` handler and compile check now share. The reason text has one owner, `contracts/format_error_reasons.py`.

### Fixed (native text_redact detector, TEXT-REDACT-RUST-SPLICE S0, 2026-11-24)

The Rust text_redact detector now declines a cell whose byte length does not fit its 32-bit offsets. `text_redact_candidates` and `text_mask_detect_splice` return their usual `None` decline for such a cell, and every released core already sends a declined cell to the Python path. Before this, a cell 4 GiB or more could wrap an end offset and leave part of a match unredacted. The release wheel smoke test now also refuses a wheel built with the test-only `test-detector-offset-limit` feature.

### Changed (one scratch root and temp budget, F25 G6-1, 2026-11-24)

One function, `fileaccess.scratch_root()`, now names the directory every engine scratch root goes under. The first non-empty variable of `TMPDIR`, `TEMP` and `TMP` chooses it. If that directory cannot take a new directory, the run stops with `runtime/scratch_root_unusable` instead of moving to another temp directory. The out-of-core disk preflight and the runtime temp-disk cap measure the directory the run spills under.

### Changed (ratchet registry integrity, RG-E1, 2026-11-24)

Test tooling only; no engine behavior changes. `scripts/dev/ratchet_check.py` now fails a diff that removes a sentry id without a dated `[retired]` decision (or keys moved to a new id), deletes or empties the registry, deletes a sentry test file without a rename or a `[retired_files]` decision, adds an unknown key to a registry row, names a baseline path with `..`, a backslash or an absolute part, or adds a baseline file with no `created_in`. A replacement or split now matches each key to one removed id and spends each pair once. A base commit that does not exist, or a base file that cannot be read, fails instead of reading as empty. Each new decision row prints as a `ratchet: decision ...` line. The registry gains empty `[retired]`, `[retired_files]` and `[checker_change]` tables.

### Added (delivery stage, DELIV E2b, 2026-11-23)

`decoy_engine.publication` exports `DeliveryStage`, `StagedMember`, `StageDecision` and `DeliveryReceipt`. A stage opens beside a run folder and hands out members with `reserve`; the writer writes to the member's path and calls `complete()`, which claims the file into the unit with a no-clobber hard link, so the target file system decides name collisions. Under the pointer lock the stage re-checks each claimed file, binds the unit, and swaps `LATEST` with a compare-and-swap on the state read at open. Only claimed files of tables the decision does not deliver are removed. A moved pointer, a refused bind or a failed swap gives receipt `nothing` with a reason code; a bind or swap whose durability is unknown gives `uncertain`, which counts as delivered. A target that cannot hard-link or ignores `chmod` fails at open (named limit `delivery_links_unsupported`). A vault passed with `set_vault` is published create-only before the bind.

`decoy_engine.fileaccess` adds `StageDir.claim_from` and `seal_of`, `FileSeal`, `LinkUnsupported`, `OutputDir.leaf` and `parent_identity`, and the `delivery_slots` stage label. One no-clobber link (`link_noclobber_at`) now serves the durable vault publish, the strict and ambient exclusive file publish, and the claim.

### Fixed (Exact in-memory source handoff, FIXED-LIST-NULL, 2026-11-23)

The engine hands in-memory sources to the isolated child with their Arrow types and values intact. A plain run can return a fixed-size list with null cells in memory. When the child must write such a result as Parquet, `run_pipeline_isolated` returns a crashed result where it previously could raise in the caller. Parquet output reports `runtime/parquet_fixed_list_null` where it previously raised a raw Arrow error or published an unreadable file.

### Added (shared memory failure classifier and refreshed connector error, F25-G7-A1A, 2026-11-24)

`decoy_engine.fileaccess` exports `classified_failure`, `is_memory_failure` and the one chain walker `typed_memory_member`, and `decoy_engine.connectors` exports `refreshed_error`, which rebuilds a caught `TransientError` or `PermanentError` with fixed text and the same class and kind.

### Changed (job-level validators are folds with exact counts, EXPECT-OFF-ROUTE S1, 2026-11-23)

Each validator now takes rows span by span and keeps an exact failing count with at most 10,000
listed row positions. The count is `failing_row_count` on every finding. Quarantine
`validation_fail` lists every failing row, because quarantine removes exactly those rows. A
whole-table `validate()` call gives the same findings, wording and order as before for any
finding under the cap. `ValidationReport.results` has one `ValidatorResult` per configured entry
(`passed`, `failed` or `skipped`), and `ValidationSession` is the public way to feed it batches.
The keyed validators (`fk_intact`, `parent_window_respected`, `reconciliation_holds`) accept their
parent and child tables in either order. `parent_window_respected` now guesses one date format
for each column from its first value that is not null or a null string, so a column that mixes formats gives the same
verdict at any chunk size. `leak_check` records every column and table it does not check. Each
skip has a registered code: `warning/leak_check_skip_passthrough`, `warning/leak_check_skip_fk_child`,
`warning/leak_check_skip_when`, `warning/leak_check_skip_exempt`,
`warning/leak_check_skip_missing_column`, `warning/leak_check_skip_below_min_rows` and
`warning/leak_check_skip_table_not_produced`. A column that
`leak_check` names in `columns:` and then skips raises a `QualityWarning`,
`warning/leak_check_column_not_checked`, in `quality_metrics["validation"]["warnings"]`; the run still
passes. The new runtime codes are `runtime/validator_key_state_over_budget` and
`runtime/validator_source_pairing_mismatch`, `runtime/validator_column_missing` (a parent table lacks a key or window column) and `runtime/validator_span_repeated` (a whole-table validator was given a table in several batches), all raised as `ValidatorStateError`. A validator that checked a column or table that is not there now reports it in `ValidatorResult.skipped` with `warning/validator_skip_missing_column` or `warning/validator_skip_missing_table`, and an entry that checked nothing has status `skipped`. No route changes in this
slice.

### Added (resident fit before the read, the transform copy and a mixed decline, NONFK-OOM, 2026-11-23)

The no-FK capacity check now runs at the three points where the engine makes a whole-table copy
before it has chosen a route. All three use the same ceilings as the route check: only a strict
lower bound above the host or cgroup kill ceiling refuses, and a bound between 85% of it and the
ceiling runs as before.

- Before a lazy Parquet source is read whole (the `resident_fallback` read), the bound is the
  footer input bytes of the tables about to be read. No table is charged a pandas copy there, a
  vault run included, because the chunked lane may still take it; a job that ends on full-frame is
  priced at the full bound in the route decision. A source with no footer is not priced.
- Before a resident table is copied to pandas for its transforms, the bound is every resident input
  byte plus that table's pandas copy. A bound in the gap between 85% and 100% of the ceiling caps
  the final verdict at `route/nonfk_full_frame_unverified`.
- When a mixed job declines after generation and continues on the full-frame route, the replaced
  decision is priced like any no-FK full-frame decision, with the generated tables counted at their
  input bytes, before the lazy mask sources are read.

`execution_mode` other than `auto` and any job with a foreign key are not priced. The CLI's own
whole read of a source is not covered here.

### Changed (subset edge directions are checked in the split, VALIDATE-SUBSET-EDGES, 2026-11-24)

`split_subset_config` now checks the `subset:` edge directions, so a bad edge is refused before any source is read, on every path that splits a config: `run_pipeline` (including `subset_request="skip"`), `validate_plan` and the CLI gate. The codes stay `subset_unknown_edge` and `subset_dangling_not_acknowledged`. A `SubsetRequest` override skips the block it replaces, so it is not refused for that block. The dangling refusal text names `allow dangling` (`.decoy`) and `allow_dangling: true` (YAML) before the Python `FanOutPolicy` spelling.

`decoy_engine.subset` adds `drop_subset_block(config)`, the run config with its `subset` block set to `None` (the input dict itself when it has no block).

### Added (computed Faker draws on masking, GEN-NONFAKER-DRAWS, 2026-11-23)

A `faker` column with `provider: uuid`, `random_int_range` or `random_choice` now compiles and runs. Before, `compile_plan` refused it with `plan.non_poolable_provider_with_pool_backend`, even though `decoy scan` and `decoy init` write `provider: uuid` for a UUID column. These providers build no pool. The value is drawn from the key: for the source value and namespace in deterministic mode, for the row number under the job seed otherwise. A null source stays null.

- `uuid` writes an RFC 9562 version 4 string. `random_int_range` writes an int64 from `min`, `max` and `step`. `random_choice` writes one of `elements`, typed as the one Arrow type of the list.
- The new plan reasons `plan/computed_draw_range_invalid`, `plan/computed_draw_elements_invalid`, `plan/computed_draw_mode_unsupported` and `plan/computed_draw_namespace_reserved` refuse arguments, cardinality modes and namespaces a computed draw cannot honor. The new runtime reason `runtime/computed_draw_position_out_of_domain` covers a row number outside the unsigned 64-bit domain. None carries an argument value.
- `address_full` and `lorem_text` are still refused at compile.
- Computed providers run the whole frame. The chunked, unified, sequential and out-of-core native routes do not admit them yet; auto routing falls through, and a forced out-of-core run refuses before any write.
- The argument and default facts for the three providers live in one table, `providers_v2.FAKER_DRAW_CONTRACTS`, which the Faker adapter and the numeric-typing integer table now read. `generation.pool.derive_pool_indices` is the public name of the former private index helper. `classify_provider` gains the class `computed_native`.

## [0.28.4] - 2026-11-23

### Breaking for consumers

- columns no rule changes are written exactly as stored in the source on every route (decimal and nullable int columns, and all-null or zero-row columns, keep their type, and a float NaN stays NaN instead of becoming null). Carried text still leaves as `string` while it fits 32-bit offsets, as before.
- person name, email, phone and address faker providers (and the synthetic account, member and plan ids) now run on the native and chunked routes; an empty or all-null chunked output column, and a deterministic column over an all-null or empty int/bool source on any route, is typed string, and a non-string custom provider under one of these names fails on the chunked route.
- a faker column with no pool_size now runs on the native and chunked routes; an empty or all-null chunked output column is typed string, a non-string custom person_first_name or person_last_name provider now fails on the chunked route but still reroutes on the unified slice, an out-of-core job whose faker pools exceed the pool budget now fails before the run starts, and `PoolCache` now charges each pool its measured bytes (string object sizes plus array slots) instead of a character-count estimate, so it evicts or raises `pool_exceeds_cache_budget` at different pool sizes, and `estimate_pool_bytes` is removed in favour of `measured_pool_bytes`.
- `nested` `provider_config.target` accepts only a closed RFC 9535 subset, so `compile_plan` and `run_config_only_checks` now refuse with the new reason `plan.nested_target_unsupported` what used to compile: `$..x` and `$..*`, `,` unions, a target without `$` (including `($.a).b`), dot-quoted names, backtick selectors, `|`, `&` and `where`, `$['*']`, a slice step below 1, leading-zero and `-0` integers and integers beyond plus or minus 2^53 - 1 in an index or in a slice start, end or step (`$[01:]`, `$[-0:]`, `$[9007199254740992:]`), a quoted name with an invalid escape (`$['a\\qb']`), a raw control character or a raw unpaired surrogate inside quotes, `wherenot` and other words after a name, blank space outside a quoted name, member names with `-` or `@` or a leading digit, unquoted bracket names (`$[a]`, `$.a[b]`), a dot before a bracket (`$.x.[0]`, `$.[0]`, `$.a.[*]`), parentheses (`$.a.(b)`) and `$.$`; quoted-name escapes are now decoded per RFC 9535 2.3.1.2, so `$['a\nb']` selects the key `a` newline `b` and `$['a\'b']` selects `a'b` (they selected nothing); `.*` on any array, at any depth (`$.a.*`, `$.*.a`, `$.*.*`, `$[*].*`), now selects its items (it selected nothing); an array selector (`[*]`, an index, a slice, or `.*[0]` over objects) applied to an object, a scalar or an empty container (`$[5]` on `{"a":1}`, `$[0]` on `{}`, `$[*].a` on `5`, `"s"` or `{}`) used to pass the cell through and now fails the run with `nested_target_unwritable_container`; `$[-5]` on a 3-item array used to raise `IndexError` and now selects nothing; `nested_jsonpath_path_overlap` is no longer raised; the `jsonpath-ng` requirement is removed
- `bucket_perturb` on a text column with no `date_format` is now refused at compile (`column_shape_required`); before, the engine guessed the format from the column. Set `date_format`, or read the column as a date.
- `bucketize` and `top_code` on text need an F06 numeric declaration, and a decimal under `bucketize` has a 15-digit, integer-width bound.
- an engine older than this release refuses a `distribution-snapshot/v1` or `/v2` snapshot that holds `cell_format.char_class`, and refuses a pinned plan whose stored `cell_format` holds it, with `statistical_cell_format_invalid`; upgrade the engine or refit with the old one
- a plain run now gives an untouched list, large list, fixed-size list, struct or map column its source type, not an inferred one.
- removed the public names `LicenseError`, `LicenseExpiredError`, `FlagPauseSignal`, `get_default_executor` and `VALIDATION_CODES` from `decoy_engine`; use `decoy_engine.reasons.config` for codes and `select_execution_adapter` for the adapter

### Changed (one output assembler, UF-DOMAIN S1, 2026-11-22)

The full-frame, sequential and unified-slice routes now build output through one function,
`table_from_pandas_keeping_source_types`. It takes the source table, writes each untouched column
from the source Arrow column, and converts only the masked columns from pandas. Before, a
`decimal(12,2)` column that no rule changed came back as `decimal(3,2)`, a nullable `int64`
as `float64` on those routes, while the chunked route kept the source type. All routes now agree. The function checks that the frame still has the source's row
count, index and column order, and raises an `ExecutionError` (`runtime/output_assembly_rows_changed` or `runtime/output_assembly_columns_mismatch`) before any output exists if it does not. A carried `Int64` or `string` column keeps its pandas dtype hint.

### Added (pre-scan coverage verdict, PRE-SCAN-RUN E2, 2026-11-21)

`decoy_engine.profiling.evaluate_pre_scan(config, core)` decides which flagged source columns a pipeline leaves unmasked: a column with no rule, a `passthrough` rule, or a rule gated by `when:` is uncovered, and a mask table the scan did not cover is a `not_scanned` finding. The `PreScanVerdict` holds names only and builds the `pre_scan` run result check. `PreScanBlockedError` and `PreScanFailedError` map to `pre_scan.uncovered_pii_blocked` and `pre_scan.profile_failed` in the reason adapter. No run calls it yet; the run-start step ships in the CLI.

### Changed (faker providers run native, FAKER-NATIVE-WIDEN, 2026-11-23)

`person_name`, `person_full_name`, `person_email`, `person_phone`, `address_street`,
`address_city`, `address_state`, `address_zip`, `synthetic_account_number`,
`synthetic_member_id` and `synthetic_plan_id` join `person_first_name` and `person_last_name` on the
native route. Output values do not change. All four CLI templates now run their faker columns
native, and a deterministic faker column with a namespace and one of these providers is admitted on
the out-of-core route.

### Added (when: reference prefixes and quoted names, WHEN-READS-SOURCE S1, 2026-11-22)

A `when:` column can now be written `source.<name>`, which means the same as the bare name
(the original value). A name with a dot or another character outside letters, digits and `_`
is written in backticks, for example `` `a.b` == 'x' ``. `masked.<name>` is reserved: it is
refused with the new error type `when_masked_reference_unsupported`, because V1 reads original
values only. Every predicate that worked before selects the same rows.

The new reason codes are `config/when_masked_reference_unsupported`,
`plan/when_masked_reference_unsupported` and `runtime/when_masked_reference_unsupported`.

### Changed (faker without pool_size runs native, FAKER-DEFAULT-POOL, 2026-11-22)

A faker column that leaves out `pool_size` now takes the default of 10,000 on every route, the same
as the full-frame run. Output values do not change. Default `person_first_name` and
`person_last_name` columns run on the native route, and tables of 100,000 rows or more run chunked
instead of full frame. `chunked_strategy_conditions_unmet` no longer names `pool_size`. The
out-of-core pool budget error no longer lists the provider, pool size or byte counts.
The out-of-core pool budget now counts the measured size of each built pool, not 4,096 bytes per
value, so a job with many default pools no longer fails for a reservation its pools do not use.
The out-of-core run also refuses a pool before building it when the builder's construction peak
(the strings plus four pointer copies and a distinct-count set) cannot fit the budget.

### Fixed (physical plan hash no longer depends on the input form, COMPANION-REDS, 2026-11-23)

The physical plan hash of a no-FK job covered the stored resident-fit verdict with its byte figures. Those figures come from the host memory ceiling and from how the table was priced (a lazy source by its Parquet footer, a resident one by its Arrow size), so the same job got a different `plan_hash` and `activation_hash` for a lazy source against a resident one on one host. The hash now covers the verdict and its code only. On the same host, a lazy and a resident input of the same job now give the same `plan_hash`. The hash still covers `budget_bytes`, which comes from the host memory when no explicit budget is set, so it can differ between hosts. Against release 0.28.3 the physical plan hash of no-FK full-frame pipelines changes once, because the verdict and its code join the hash (#767 is unreleased) and the byte figures stay out.

### Added (publication members, DELIV E2f, 2026-11-22)

`publish_unit` takes `members=[Member(path, role), ...]` beside `tables=`. A member can sit in a nested folder, be a CSV or fixed-width table, or have the role `quarantine` or `report`. In the `decoy-publication/v1` descriptor, `rows` is now `null` for every member that is not a `.parquet` table (the key stays required), and the path rule is shared by writer and reader: at most 8 components, no duplicate, no path that is a folder of another, no reserved name.

The publisher now refuses a stage that holds any entry no member names (a stray file, a link, a special file, an empty folder). `StageDir` gains `open_subdir` and `entries`, which never follow a link; `open_subdir` gives a read-only view.

A reader older than this release that meets a unit with `rows: null`, a `quarantine` or `report` member, or a nested path cannot load its descriptor and treats the folder as occupied, so it refuses and never overwrites the unit. Rerunning the same run id on such a reader refuses; a new run id is unaffected.

Contract entry: "Pre-GA correction (DELIV E2f, `decoy-publication/v1` members, 2026-11-23)" in `docs/compatibility-contract.md`.

### Changed (nested target grammar, NESTED-FREEZE, 2026-11-23)

A `nested` target is `$` followed by `.name`, `.*`, `['name']`, `[*]`, `[index]` or `[start:end:step]`. One function, `decoy_engine._nested_json.parse_target`, reads it for the plan check and the handler, and `TargetPath.find` evaluates it, so what a target selects no longer depends on a JSONPath library (jsonpath-ng 1.8 and 1.16 disagreed on an array selector applied to an object). A target outside the subset fails at compile and in `decoy validate` with the position and the form found, under the new reason `plan/nested_target_unsupported`. No shipped doc, example, CLI or platform config used a refused form.

The overlap warning `nested_jsonpath_path_overlap` is no longer raised: no subset target can match a path and its prefix.

The engine no longer imports jsonpath-ng, so the requirement, its mypy override and its NOTICE line are gone.

### Changed (bucket_perturb stops detecting formats, COLUMN-SHAPE-RULE E2, 2026-11-22)

`bucket_perturb` no longer detects a date format from the cells. A text column needs `provider_config.date_format`, and a `nested` child of `bucket_perturb` needs it too. A CSV or fixed-width column with none is refused by `decoy validate`. A Parquet, database or Arrow column is refused at compile when it holds text. A caller that reaches the strategy with no format on a column the plan does not list as a date stops with `bucket_perturb_requires_date_format`. `apply_bucket_perturb` takes `date_format` as a required argument.

`bucket_perturb` now runs on a column that is already a date (Parquet, DuckDB, a database or an Arrow table) with no `date_format`, and the output keeps the date type. A date column shifts as a calendar date, so `0001` and `9999` dates work; a position that would leave years 1 to 9999 is a row error. A typed date and the same date as ISO text in one namespace get the same position. A `date_format` set on a date column is not used, and compile adds the warning `column_shape_format_unused`. `preserve_values` needs no `date_format` on a date column. A timestamp, number, boolean or decimal column is refused at compile with `column_shape_mismatch`. The new reason `plan/column_shape_required` is pending.

### Added (a job with no foreign keys is refused before it can run out of memory, NONFK-OOM, 2026-11-22)

Under `auto`, a job with no foreign keys that stays on the full-frame route is now priced before
the route opens an output. If the input plus one pandas copy of it is larger than the memory the
host or cgroup allows, or a measured probe clears that ceiling by the calibration band, the run
stops with `runtime/nonfk_full_frame_capacity_exceeded`. This is a capacity code, so `decoy run`
exits 5. A job between 85% of the ceiling and the ceiling still runs as before. The verdict is
stored on the route decision (`RouteDecision.resident_fit`) using `route/nonfk_full_frame_fits`,
`route/nonfk_full_frame_probe_fits` and `route/nonfk_full_frame_unverified`. A lazy source is
priced from its Parquet footer; the CLI's own whole read of a source is not covered here.
`execution_mode="full_frame"` is never priced.

### Changed (numeric strategies read the column shape, COLUMN-SHAPE-RULE E3, 2026-11-21)

`bucketize` and `top_code` no longer read numbers out of text on their own. A CSV, fixed-width or string column needs an F06 declaration (`logical_type: integer` with a `parse_format`; `bucketize` also takes a `decimal` of at most 15 digits). Without one, plan compile refuses it with `plan/column_shape_required`. A handler that meets a column the plan does not list as typed refuses with `runtime/column_shape_required`. Typed integer and float sources run with no declaration, as before.

A column the strategy cannot compute exactly is refused at compile with `plan/column_shape_mismatch`: a date, timestamp, boolean or other type under `bucketize` or `top_code`; any decimal under `top_code`; a decimal under `bucketize` with more than 15 digits, a negative scale or a width that is not an integer from 1 to 10^15. Today these run with wrong buckets or fail at run time. `fpe` is refused on typed float, decimal, date, timestamp and boolean columns; text and integer columns run as before. A `nested` child has no declaration of its own, so a `bucketize` child of `nested` is refused with `plan/column_shape_required`.

The F06 proof now admits `top_code` on a declared integer and `bucketize` on a declared decimal with an integer width. `bucketize` takes its width from one contract, `contracts/bucketize_width.py`, shared by the handler, the compile check and the shape rule.

Adding the recommended declaration changes typed output: `bucketize` under `lower` writes integers where it wrote text.

Plans record a shape for every `bucketize`, `top_code` and `fpe` column, so the plan and physical plan hashes of pipelines that use them change once. The reasons `plan/column_shape_required` and `runtime/column_shape_required` are pending; `plan/column_shape_mismatch` comes from the date slice.

### Added (digit-only text columns generate digit strings, FIT-CODES-TEXT, 2026-11-22)

A fitted `freetext` column whose non-blank cells are all ASCII digits (`0` to `9`) now records
`cell_format.char_class: "digits"`, in both `distribution-snapshot/v1` and `/v2`. The sampler
draws digit strings at the fitted lengths for such a column, leading zeros included, in place of
lorem words. The member is one fixed token and holds no source value, so the redacted fit writes
it for flagged columns too. A snapshot without the member generates the same bytes as before.
Unicode digits (`٣`, `５`, `²`) do not count.

### Added (public signature sentry, SIGNATURE-SENTRY E1, 2026-11-22)

A test now compares the public signatures with the newest release tag. A change to a frozen or experimental name that breaks a caller (a parameter removed, moved or made required, a default changed, an object removed) fails unless a `Breaking:` line in a `changelog.d` fragment names the object and, for a parameter, the parameter, in backticks. The tool is `griffelib`, a dev dependency, so nothing in the wheel changes.

`decoy_engine.plan` exports `NO_SOURCES` (frozen) and `SourceFacts` (experimental), so a caller of `compile_plan` can build its required `sources` argument from a public path. The 0.28.3 notes now list the `compile_plan` and `VaultWriter` signature breaks that release carried without a line.

### Fixed (nested passthrough columns keep their type, CHUNKED-STRUCT, 2026-11-21)

`run_mask_pipeline_chunked` no longer raises `unhashable type: 'dict'` on a source with a struct,
list or map column that passes through, and a null-only chunk no longer breaks the concatenation.
An untouched nested column now keeps its source field type on every pandas rebuild route: an int32
struct field no longer widens, a large or fixed-size list no longer becomes `list`, and an all-null
column no longer becomes `null`. A table whose columns are all untouched maps or nested types keeps
its row count instead of raising `ArrowInvalid`.

### Removed (dead public names, FREEZE-SURFACE E-DEAD, 2026-11-22)

Five names had no caller in the engine. `LicenseError`, `LicenseExpiredError` and `FlagPauseSignal` are deleted. `get_default_executor` and its cache are deleted. `VALIDATION_CODES` leaves `decoy_engine.__all__`; the internal `validation_result.CODES` stays for its internal users. The `run_paused` reason code is unchanged.

## [0.28.3] - 2026-11-22

### Breaking for consumers

- `date_shift` on a number, boolean or decimal column (for example an `int64` holding `20240115` with a `date_format`) is now refused at compile; write the column as text first.
- a stored plan from an older engine is refused until you compile it again, and every profile hash changes once.
- `bucket_perturb` no longer passes source values through. When no `date_format` is set and the engine cannot detect one from the cells, the run now stops with `bucket_perturb_requires_date_format` instead of writing the column unchanged. A non-null cell that does not parse under the format is now a `format_error` row error, as it is for `date_shift`, so the run fails or quarantines the row instead of keeping the source text. A date outside pandas' range (before 1677 or after 2262, such as the sentinel 9999-12-31) is now a row error too; `preserve_values` keeps such a sentinel unchanged. Set `provider_config.date_format` (for example `%Y-%m-%d`) and fix or quarantine bad cells.
- a vault written by this engine is `decoy-vault/v3`, which an older engine cannot open; keep the older engine's vaults for it or re-run the mask.
- windowed_date produces different dates for the same seed (output-changing, pre-GA).
- `compile_plan` now requires the keyword `sources`; pass `NO_SOURCES` when you hold no tables.
- `VaultWriter`: the first parameter is renamed `mask_key` to `prepared`; a positional key still works, a `mask_key=` keyword call fails.

### Added (native companion missing notice, NATIVE-MISSING-WARN E1, 2026-11-21)

`ExecutionResult` gains `native_fallback_code`. It is `native_companion_missing` when the compiled plan needs a compiled kernel (hash, faker, categorical, bucket_perturb, group_key, date_shift or fpe columns) and none of the kernels it needs is available, so masking ran in Python. It is `None` otherwise. `run_pipeline` sets it after the route returns, so every route reports the same way, and a caller such as the CLI can print one notice. The field is hidden from `repr`, not compared and never written to the result document, so outputs and documents are byte-identical to before.

The new reason `warning/native_companion_missing` is pending. `run_pipeline_isolated` does not carry the field.

### Added (managed delivery pointer, DELIV E2a, 2026-11-21)

`decoy_engine.publication` now exports `CurrentPointer`, `LocalPointerStore`, `PointerState`, `PointerResult`, `PointerStore`, `PointerUnreadable` and `read_value`. They read and swap one small pointer file under its F22 lock with a compare-and-swap on the raw bytes. The write uses a new private file-access label, `pointer`: it fsyncs the stage and the parent directory, and a parent fsync failure after the replace is reported as `uncertain`, not swallowed. No existing output changes.

### Changed (date_shift on typed dates, COLUMN-SHAPE-RULE E1b, 2026-11-21)

`date_shift` now runs on a column that is already a date or a zoned timestamp (Parquet, DuckDB, a database or an Arrow table) with no `date_format`. The column's type comes from its source schema. The output keeps the type: a date stays a date, and a `date64` stays `date64`, an all-null chunk keeps the source type, and a zoned timestamp keeps its unit and its zone. A zoned timestamp moves by whole calendar days in its own zone, so its time of day holds across a DST change (as with PostgreSQL `timestamptz + interval '1 day'`). A typed date shifts as a calendar date, so `9999-12-31` no longer becomes a missing value. Before, a typed date was written back as text. A typed date and the same date as ISO text in one namespace get the same offset.

A `date_format` that is not text is refused on every column. A `date_format` set on such a column is not used, and compile adds the warning `plan/column_shape_format_unused`. A timestamp with no time zone, a number, a boolean or a decimal is refused at compile with `plan/column_shape_mismatch`. Before, a naive timestamp failed on the first row (`timezone_naive_datetime`), and a number column with a `date_format` (an `int64` holding `20240115`) was parsed as a date; write such a column as text first. `preserve_values` needs no `date_format` on a typed column. A text column still needs its format (`date_shift_requires_date_format`). Both new reasons are pending.

`decoy validate` (the config-only check) no longer refuses a missing `date_format` on a Parquet, database or Arrow column, because it cannot tell a date from text without the schema. A CSV or fixed-width column is still refused there, and `validate compile` and `run` refuse a text column with no format.

### Fixed (a table cannot take a reserved publication member name, F26-RESERVED-NAME, 2026-11-21)

`publish_unit` and `publish_tables` now refuse a table named like the publication stage marker (`.decoy-publication-stage`) as well as the descriptor (`_decoy_publication.json`), in any letter case, before any file is touched. Before, only the exact descriptor name was refused. The error text is unchanged and does not name the table. Both names now come from one exported set, `fileaccess.RESERVED_MEMBER_NAMES`.

### Changed (route docs match the code, DOC-DRIFT-ROUTES, 2026-11-22)

The route docs and the native thread comments now match how a run picks its route. They cover the mixed route, cyclic FK jobs, the FK dtype-hazard rule, the out-of-core faker limits and when the shared thread pool is built. There is no behaviour change.

### Changed (column shape in the profile and the plan, COLUMN-SHAPE-RULE E1a, 2026-11-21)

Each profile column now carries a `shape` (`text`, `date`, `timestamp_tz`, `timestamp_naive`, `integer`, `float`, `decimal`, `decimal_wide`, `boolean`, `other` or `unknown`), read from the source format and the Arrow schema. A csv or fixed-width column is always `text`. The shape is part of `profile_hash`, so profile hashes and the physical `plan_hash` change once. A profile saved before this loads with `shape: unknown`. A shape token the engine does not know is refused when the profile is loaded.

`PLAN_VERSION` is now 5 and a plan records `column_shapes` for each column under a strategy that reads the value (today `date_shift`). A stored plan is checked for its version before any other field. A version-4 plan is refused with `plan/plan_recompile_required`; compile it again from its config. A missing, non-integer or newer version is refused with `plan/plan_version_unsupported`, and a stored shape the engine does not know with `plan/stored_shape_unknown`. All three reasons are pending. `compile_plan` requires `sources` and `capture_physical_plan_inputs` gains `source_loader_schemas`, so a source-loader table and a zero-chunk typed input get their shapes too.

No masking output changes: `date_shift` still needs `date_format` on every shape. The shape rule for typed sources lands in later slices.

### Added (pre-scan config for the run-start check, PRE-SCAN-RUN E1, 2026-11-21)

Writing a `pre_scan` block now turns the run-start pre-scan on, so a written default block stays in the dump (a block never written is still dropped). `decoy_engine.config.pre_scan_requested` is the one reader of that switch. `pre_scan.on_findings: warn | fail` (default `warn`) is new; under `fail` the effective `on_findings`, `detectors` and `ner_model` are part of the plan hash. `decoy-run-result/v1` gains the check id `pre_scan`, and `build_run_result(pre_checks=...)` accepts it before `scan_drift`. New pending reasons: `pre_scan/uncovered_pii`, `pre_scan/uncovered_pii_blocked` and `warning/drift_not_checked`. No run reads the block yet; the run-start step ships in the CLI.

### Changed (bucket_perturb safety, COLUMN-SHAPE-RULE E0, 2026-11-21)

Both the pandas transform and the native route (full-frame, sequential, chunked and shadow) report unparseable cells as row errors with the reason "value is not a parseable date under bucket_perturb". The out-of-core route has no row-error channel, so it refuses with `bucket_perturb_unparseable_no_row_channel` when it meets such a cell. `apply_bucket_perturb` takes an optional `format_errors` list and raises when a value fails to parse with no list given; `native_bucket_perturb` returns `(array, positions)`. New reasons, pending: `runtime/bucket_perturb_requires_date_format` and `runtime/bucket_perturb_unparseable_no_row_channel`. Detection itself stays until slice E2.

### Changed (authenticated, versioned vault header, F09 E1, 2026-11-20)

The vault is one libsodium secretstream (`crypto_secretstream_xchacha20poly1305`, through PyNaCl) with a closed-set JSON header bound to every segment as additional data. Each vault has its own key, derived with `vault-key/v2` and a random `vault_id`. The header records `key_version`, a key check value bound to `vault_id`, `entry_count` and `segment_rows`. A wrong secret gives `vault_key_mismatch` before any segment is decrypted and names the recorded key version. Once the key is right, any change, reorder, drop, duplicate or cut gives `vault_tampered` and returns no rows. A single entry over 64 MiB of Parquet gives `vault_entry_too_large` before any file is written. `load_vault` keeps its signature. The resume store's key check moved to one function, `key_check_value`, with byte-identical output.

#### Added: header API and reasons

`open_vault(path, prepared, *, vault=None, file_access=None)` returns an `OpenedVault` (`mapping`, `ambiguous_dropped`, `header`), where `header` is a `VaultHeader` of the non-secret fields (`format`, `key_version`, `vault_id`, `entry_count`, `ambiguous_dropped`, `segment_rows`). `VAULT_REFUSAL_CODES` names every code a vault read or write can raise. New reasons `runtime/vault_tampered` and `runtime/vault_entry_too_large`, pending.

#### Changed: v2 vaults and the writer

A `decoy-vault/v2` vault still opens: the v2 reader is kept, read-only, beside v3, and the compat corpus holds both files. A v2 vault is never adopted as a current vault. `VaultWriter` takes a `PreparedSecret` and still accepts the older `bytes` mask key; both give the same vault. The `bytes` form is not deprecated and has no removal date. A failed vault read now gives fixed error text and no longer repeats the file adapter's error message.

### Fixed (release stamp keeps the UNRELEASED import, STAMP-IMPORT, 2026-11-21)

The release stamp no longer deletes `from decoy_engine.reasons._types import UNRELEASED` from a reason module once its unreleased codes are stamped. Before, a branch that added a new `since=UNRELEASED` code to such a module merged clean and then raised `NameError` when `decoy_engine.reasons` loaded. Every reason module now binds it as the re-export `UNRELEASED as UNRELEASED`, so the unused-import rule stays on, and a sentry fails if a module lacks that binding. No code, version or message changed.

### Fixed (a mask handler may not change the row count, HANDLER-ROW-COUNT, 2026-11-21)

The pandas mask paths now refuse a handler that returns a different number of rows, or the same rows under a different index, than it was given. Before, a `when:`-gated run wrote the result back by index, so a dropped row became a null and the run reported success. The plain, gated, composite and chunked routes all raise `handler_row_count_changed`; the message names the table, column, strategy and the two counts, never a value. New reason, pending: `runtime/handler_row_count_changed`. No built-in handler changes rows, so shipped output is unchanged.

### Changed (windowed_date offsets, GEN-WINDOWED-BATCH, 2026-11-20)

`windowed_date` now draws each row's offset from the keyed index derivation that pooled sampling uses, in one batch per column, instead of a separate numpy generator per row. It is about 3 times faster on 200,000-row columns without the native companion and about 10 times faster with it, and about 2 to 3 times faster in a full generation run (see `docs/records/2026-11-20-gen-windowed-offsets-bench.md`). Dates stay inside the configured window, null anchors stay null, and output stays the same across runs, batch sizes, routes and thread counts. Output from earlier releases does not match: regenerate stored `windowed_date` output.

Global row numbers must now be below 2^62 (before: below 2^64). A negative or larger row number raises the new reason `runtime/windowed_date_row_number_out_of_range`.

`SEED_PROTOCOL_VERSION` does not change. A bump would rekey every keyed column and vault before GA, and only this site moves.

A `windowed_date` window with `min_days` or `max_days` more than 106751 days from zero is now refused when the config is parsed, with the new reason `plan/windowed_date_window_out_of_range`. Before, such a window passed parsing and failed on the first row whose offset left the date range.

### Changed (masked int, decimal and binary columns keep large tables chunked, NONFK-OOM, 2026-11-20)

Under `auto`, a large non-FK table with a masked integer-with-nulls, decimal or binary column no
longer falls back to full-frame when the column uses `hash` (no `when:`), `redact` (a string
`redact_with`) or deterministic `faker` (integer sources only) and no other column reads it. The
output values equal the full-frame result. An all-null column keeps the type the chunked route
already gives it (`string` for `hash` and `redact` on an all-null int, decimal or binary column,
where full-frame gives `null`), as for the types that were chunked before. Other strategies on
these types, a `when:` on the column and `chunked_dispatcher_enabled=False` keep the full-frame
route.

### Fixed (post-scan relationship check on DuckDB 2.x, DUCKDB2-REGISTER, 2026-11-20)

The post-scan relationship check no longer fails on DuckDB 2.x. A one-row count left its result unfinished, and DuckDB 2.x then refused the next `register()` on that connection (`ResourceInUseException`), so every run with a declared relationship ended in `check_error`. The same read pattern in the out-of-core joiners and the Postgres connector now drains its result too, through `fetch_row` and `fetch_scalar` in `decoy_engine/_duckdb_read`. A sentry fails on a new `fetchone` or `fetchmany` in a module that uses DuckDB. No output change on DuckDB 1.x.

## [0.28.2] - 2026-11-21

### Breaking for consumers

- a plain `decoy fit` snapshot writes one numeric histogram bin when it releases an `exact_values` or `quantile_grid` block; otherwise it widens to the finest 1, 2, 5 step at which every non-empty bin holds 10 rows. It can therefore have fewer bins than `numeric_bins`. `numeric_bins` outside 1 to 1000 is refused with `quality.numeric_bins_invalid` by every snapshot writer, and above 1000 by the DP fit.
- a `date_shift` column without `provider_config.date_format` is refused at plan compile (`date_shift_requires_date_format`). Add the column's format, for example `%Y-%m-%d`. The engine no longer guesses the format from a sample. Top-level date_shift columns whose own format comes from a declared-casting contract are not affected; nested date_shift children do not inherit that exemption. Starter configs write a detected variant only when every detector hit parses with it under the runtime parser; otherwise they fall back to redact. The starter now offers the same guarded date_shift choice for eu_date that the platform descriptor already carries.
- date_shift output changes. It now honours `jitter_days: N` as the window `[-N, N]`; before, it was ignored and shifts used -365 to 365. `jitter_days` together with `min_days` or `max_days` is refused. Affected: the shipped disguises (ccpa, cpni, default, ferpa, gdpr, glba, hipaa, pc, pci, sox) when a client applies them; the recommendations default for iso_date, us_date and eu_date (`jitter_days: 15`); platform fixtures that use `jitter_days` (`fixtures/build_hr.py`, `build_logistics.py`, `build_retail.py`, `build_energy.py`, `build_mortgage_credit.py`, `build_insurance.py`). Configs that set `min_days` and `max_days` keep today's `int()` coercion and resulting window. New refusals are a `jitter_days` combined with either bound, a non-integer or negative `jitter_days`, and any int-coerced bound outside [-106751, 106751]. No min_days or max_days value that today's handler successfully coerces is refused for its type.
- a `when:` predicate that reads a column named `null`, `true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith` or `endswith` is refused with `when_outside_closed_grammar`; rename the column.
- a generated `reference` column with infeasible or conflicting per-parent bounds, `null_probability` beside a bound, mismatched `weighted` weights, or an empty parent under `orphan_policy: fail` is now refused instead of generated; a bounded reference whose repair runs produces different values once.
- a `text_mask` config that names a detector id the engine does not know, or a detector and strategy pair it cannot run (for example `date_shift` or `faker` on `email`, `fpe` on `email`), now fails at compile and in `decoy validate` instead of running
- CUSIP `generate_random` now refuses locales other than `en_CA` and `en_US`. Pass one of those two locales.
- a config that lists the same column name twice in one table's `columns` is now refused when it is validated. Before, the later entry won on every lane, so `[{name: s, strategy: redact}, {name: s, strategy: passthrough}]` shipped `s` unmasked and the redact entry was dropped without a message. Names are compared exactly, the same rule the source-schema checks use. The same name in two different tables is still allowed. The same leak through a table declared twice (`tables: [{name: t, columns: [s redact]}, {name: t, columns: [s passthrough]}]`) is closed too: a repeated table name is refused at `tables[i].name`. No shipped example, template or fixture config listed a column twice.
- a column that reads a `formula` column with `references` while it is drawn (a `condition_on`, a `derived` expression, a `group_by` or an `anchor`) is now refused with `plan/generate_column_forward_reference`. Before, it read nulls. Move the reading column after the formula's inputs or drop the read.

### Changed (interior numeric bin floor and numeric_bins ceiling, 24F-E2, 2026-11-20)

A plain numeric histogram no longer holds a bin of 1 to 9 rows, because the grid is one uniform global recoding level and no edge follows where rows sit. The old promise of at least `numeric_bins` bins is withdrawn: `numeric_bins` sets the finest step the search may use. The float-max fallback now writes one bin. `compute_distribution_snapshot` checks `numeric_bins` first (new `MAX_NUMERIC_BINS` and `check_numeric_bins`, new reason `quality/numeric_bins_invalid`, pending). `fit_dp_snapshot` refuses `numeric_bins` over 1000 with `dp_numeric_bins_invalid`, and its message now reads `from 2 to 1000`. `contingency_top_k` and `numeric_bins` accept numpy integers. Raw (`include_values=True`) and DP output are unchanged for valid values. Schema and policy tags stay `distribution-snapshot/v2` and `flagged-redacted/v2`. Accepted residual: the chosen level shows that the next finer step failed (plan section 2). Swapping the K-1 extreme cells changes no bin edge or count within one branch; a swap can still flip a column between the shape and no-shape branch.

A numeric histogram that numpy refuses for the range (narrow column near 1e15, cells at +-1e308) now writes the most bins numpy accepts instead of raising.

### Changed (gate verdict status and macOS path scope, fix24-e5, 2026-11-17)

CI only. A `gate-selfhosted.yml` dispatch now posts the commit status `engine-gate/verdict`, and
`required_checks.py verify --tier merge` requires it on the PR head. The macOS wheel legs in
`native-companion.yml` run only when a PR touches the native companion; the new check
`companion-wheel-macos-ok` stands in for the three per-leg checks.

### Changed (date_shift format required, DATE-SHIFT-FORMAT, 2026-11-20)

Refusal added, see the first line. The plan compile check reads the requirement from the strategy requirements registry and also walks `nested` children. `DetectorMatch` and `FieldStats` gain `format_pattern_complete`. The strategy catalog now marks the `date_shift` option `date_format` as required. New reasons, pending: `plan/date_shift_requires_date_format` and `runtime/date_shift_requires_date_format`. Required-setting refusals (a namespace, a date_shift format) now come before the other run preflight checks and before any source read.

### Changed (date_shift reads one window resolver, DATE-SHIFT-JITTER, 2026-11-19)

Output-changing for every config that sets `jitter_days`, see the first line. The date_shift handler, the native operator parameters, the native admission and the plan compile check all read the window through `shift_window` and `shift_window_problem` in `transforms/date_shift.py`. New reason, pending: `plan/date_shift_window_invalid`. A sentry fails on a new route that reads `min_days`, `max_days` or `jitter_days` itself.

### Changed (fidelity policy marks value-replacing columns as intended, DI-CLOSE-E2, 2026-11-20)

`apply_quality_policy` no longer fails a correct mask in `fail` mode on a column whose strategy replaces values by design (`hash`, `fpe`, `tokenize`, `group_key`, `faker`, `grouped_series`, `redact`, `text_redact`; the set derives from the distribution-behavior table). The default 0.05 minimums for `hash`, `faker` and `redact` are removed; an explicit column threshold or `strategy_expectations` entry still sets a minimum. The `quality-policy/v1` result gains `intended_columns` and `intended_joints`, and `pairwise_skipped` (`all_joints_intended`) when a pairwise minimum is skipped because every joint is intended; a pairwise minimum otherwise ignores joints that name an intended column. Aggregates and the grade are unchanged. New public helper `decoy_engine.quality.mean_comparable_similarity`. `report integrity` without a config entry for the table says the config has no entry for its table, with unchanged severity.

### Added (publication stage liveness lock and marker, F26 E1, 2026-11-17)

Every `publication` stage, on both POSIX policies, now holds `flock(LOCK_SH)` on its own directory from creation until it is bound, aborted or collected, and carries a `0600` `.decoy-publication-stage` marker (`decoy-publication-stage-v1:` plus the stage token). The marker stays in the bound unit as reserved metadata, outside the descriptor. A lock the filesystem refuses leaves the run unlocked with the unit unchanged; `EINTR` is retried. The descriptor helpers the stage, arena and later reclaim code share moved to a standard-library-only leaf, `fileaccess/_fdtree.py`, which imports without `fcntl`.

### Added (dead publication stage preview, F26 E2a, 2026-11-17)

`decoy_engine.fileaccess.reclaim_stages(directory, apply=False, min_age_s=3600)` judges the `._decoy_publication_pending_*` and `._decoy_publication_reclaim_*` entries directly in one directory, changes nothing, and returns a `ReclaimReport`: one count per `ReclaimOutcome` (`eligible`, `live`, `young`, `foreign`, `unproven`, `kept`, `lock_unavailable`, and `removed`/`failed` for the removal arm still to come) plus `scope_unavailable`. An entry is `eligible` only as an owned `0700` directory, matched by inode without following a link, with a valid stage marker carrying its own token, older than the grace over its whole tree, and exclusively lockable, all checked again after the lock. Ambient policy only; win32 returns an empty report. `apply=True` raises `NotImplementedError` in this release.

### Changed (`when:` reserves nine more names, FREEZE-S5, 2026-11-20)

`RESERVED_NAMES` gains `null`, `true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith` and `endswith`, so the grammar can grow these words later without another breaking change. Matching is exact and case-sensitive: a column named `NULL` or `Between` is still a column. An exact snapshot test pins the set, and a sentry fails when a keyword is added to `when_grammar.lark` and not reserved.

### Added (tag census and 19 frozen format tags, FREEZE-S7a, 2026-11-20)

Contract 3.1 now lists 19 more tags that the engine already persisted or exported: `decoy-publication/v1`, `immutable_directory/v1`, `publication/v1`, `checkpoint-index/v1`, `pinned-plan/v1`, `decoy-safe-output/v1`, `decoy-quarantine/v1`, `decoy-support-bundle/v1`, `decoy-reasons/v1`, `decoy-model-pack/v1`, `dps-marginal/v3`, `post-scan-integrity/v2`, `canary-span-report/v1`, `flagged-redacted/v1`, `phase-result/v1`, `phase-event/v1`, `decoy.evidence.statement/v1`, `decoy.trust-policy/v1` and `decoy.required-catalog/v1`. Contract 3.3 lists ten derivation labels, and `decoy_engine.contracts.stability` holds the same set plus one internal tag. A test fails on any new `"<name>/vN"` literal in engine source until it is classified. Nothing about written bytes changes.

### Added (public renames table, FREEZE-S7c, 2026-11-20)

Contract section 1 now holds one table of public renames since the 0.11.0 taxonomy split: old name, new name, kind, engine version. It covers the detection symbols, the 0.17.0 config and wire names, the route reason codes and the custom provider folder variable. A test checks the table shape and that each new symbol imports and each old one does not. No code changes.

### Added (public code set catalog, GEN-CATALOG GC3-E, 2026-11-17)

`decoy_engine.code_set_catalog()` returns each shipped code set name with its one-line description, in name order. Callers can list the shipped code sets without a hand-kept list. No behavior changes.

### Added (GEN-PROVIDERS, E1, 2026-11-17)

A generate column can now use `type: provider` with `provider: <name>`. The name is any scalar provider that masking can use: the nine synthetic identifiers (`synthetic_ssn`, `synthetic_ein`, `synthetic_npi`, `synthetic_ndc`, `synthetic_mrn`, `synthetic_pan`, `synthetic_icd10`, `synthetic_iban`, `synthetic_cusip`) and the Faker-backed names such as `person_phone`. Values come from the same adapters that masking uses, so an NPI or PAN has its check digit. An optional `locale` must be one the provider declares. `decoy validate` refuses an unknown provider, an unsupported locale and a composite provider. The composite providers need a later release. A provider column runs on the resident route, is refused in pinned mode, and does not take `unique`.

A `faker` column whose `faker_type` is a registry name now gets `generate_faker_type_is_domain_provider`, which points to `type: provider`.

#### Identifier locale scope

Each synthetic identifier now reads one locale constant for both its capability row and its generator. SSN, EIN, NPI and NDC stay `en_US` only. CUSIP declares `en_CA` and `en_US` and now refuses any other locale in `generate_random`. IBAN, PAN, ICD-10 and MRN declare every engine locale, because their output does not depend on it.

New reason codes (all unreleased): `plan/generate_provider_unknown`, `plan/generate_provider_unsupported`, `plan/generate_provider_field_required`, `plan/generate_provider_field_unexpected`, `plan/generate_provider_locale_unsupported`, `plan/generate_faker_type_is_domain_provider`, `plan/pinned_provider_unsupported` and `runtime/generation_provider_failed`. The registry version and manifests change at the release.

The support bundle `StrategyKind` enum gains `provider`, so a bundle can name a provider generate column.

A `provider` column always yields text, even for providers whose adapter returns an int or a date, so formulas and derived columns see the type the plan reports.

### Changed (per-parent bounds are exact and an empty parent follows its orphan policy, GEN-REL E1, 2026-11-12)

A generated `reference` column now gets the parent and child shape its config asks for or is
refused with a coded reason.

- `min_per_parent` and `max_per_parent` are exact. The repair no longer lets a parent pass
  `max_per_parent` on a feasible request, and an infeasible request is refused instead of
  repaired on a best-effort basis. Validate refuses `min` above `max`
  (`config/generate_per_parent_bounds_conflict`), a bound beside `null_probability`
  (`config/generate_per_parent_null_conflict`), a bound beside `distribution: fitted`
  (`config/generate_fitted_reference_bounds_conflict`) and a maximum the parent `row_count`
  cannot carry (`config/generate_per_parent_infeasible`). The run re-checks both bounds on the
  real distinct parent keys (`runtime/generate_per_parent_infeasible`), refuses a bound on a
  fitted column that skipped validation (`runtime/generate_fitted_reference_bounds_conflict`)
  and checks the repaired counts (`runtime/reference_bounds_unsatisfied`).
- An empty parent with child rows follows the `orphan_policy` of the relationship that covers
  the column: `fail` stops the run (`runtime/reference_parent_pool_empty`), `warn` keeps the null
  column and raises one warning (`warning/reference_parent_pool_empty`), and `preserve`, `remap`
  or no relationship keep the null column silently, as before. A fitted column keeps its
  existing refusal under every policy.
- `distribution: weighted` with a weights list that does not match the real parent key count is
  refused at run (`runtime/reference_weights_length_mismatch`) instead of falling back to
  uniform draws.
- The rules are one check on the in-memory, streamed, whole-table and pinned routes. A pinned
  plan gains the optional `reference_policies` field; a plan without it reads as before, and a
  plan with a covering relationship gets a new fingerprint while its generated values stay the
  same.
- Relationship policy errors (`orphan_fk_policy_invalid`, `orphan_fk_policy_duplicate`,
  `orphan_policy_conflict`) name the tables and columns only; a submitted policy value is no
  longer echoed. `decoy_engine.relationships` exports `normalize_orphan_policy_lookup`.
- A capacity probe keeps per-parent bounds and loosens them to its scaled row counts.

Output changes once, before GA, for a bounded reference whose repair fill runs, on the v2 route
and the V1 `ColumnGenerator` route. Every other config keeps its bytes.

### Fixed (importing the ML stack helper no longer loads lightgbm, MLSTACK-LAZY, 2026-11-20)

`model_pack/_mlstack.py` bound `LGBMClassifier` at import time. A test that stubbed `lightgbm` without that class made the import fail, so four model-status tests passed or failed by worker order. The class now comes from `lgbm_classifier()`, which imports the stack on first call. The sklearn-before-lightgbm order for Windows is unchanged.

### Fixed (Source metadata no longer rides on in-memory output tables, OUTPUT-METADATA-LEAK E2, 2026-11-20)

The out-of-core builders, the resident transform route and the faker degenerate pin used to copy the source file's schema metadata into the tables they return. Each now builds its schema without metadata and attaches only the sanitized pandas blob, so a returned table carries no source schema key and no pandas `attributes`. A sentry fails any new place that hands source metadata to a schema.

### Fixed (text_mask detector and strategy pairs, E-F0, 2026-11-16)

`per_detector_strategy: {ssn: date_shift}` (and `email: date_shift`) wrote the real SSN or email into the output, because `date_shift` returned a span unchanged when it did not parse as a date. `fpe` on any detector ran a digits cipher whatever the span held, `faker` on a detector with no Faker method wrote a person name, and an unknown strategy name fell to the redact token. An unknown id in `detectors:` or in `per_detector_strategy` was skipped silently. A new compile check, `text_mask_strategies`, refuses all of these with two new reasons, `config/mask.text_mask_detector_unknown` and `config/mask.text_mask_strategy_unsupported`; the name of the detector and strategy is in the message, never a cell value. `detectors:` accepts only the built-in span detector ids; `per_detector_strategy` keys also accept the NER and library ids (`person_name`, `location`, `iso_date` and the rest of `DETECTOR_DEFAULTS`). `docs/strategies.md` lists the supported pairs. A date span that does not parse (a library `extra_spans` span such as `2024-02-30`) now becomes the token instead of its real text. A direct `mask_cell` call with an unsupported pair raises `PipelineValidationError` tagged `config/mask.text_mask_strategy_unsupported`; the full-frame handler reports it as a value-free `StrategyError` with code `unsupported_strategy`. The compiled plan YAML gains a final `checks_passed` item, `text_mask_strategies`, for every config.

A library caller of `mask_cell` that passes `extra_spans` with a custom detector id now gets the unsupported-pair refusal instead of the redact token. This fails closed, and no engine caller does this.

### Fixed (numeric profile chart on a subnormal edge, 24f-e2-fix, 2026-11-21)

A numeric column whose range reaches a subnormal float (for example a maximum near 2e-313, or a column made only of values near 1e-316) made the profiler's 10-bin chart raise a `ValueError` from pandas or return no bins, so `distribution_snapshot_document` and `profile_columns` refused or mis-charted a legal column. The chart now falls back to the shared right-closed histogram (the same bins as `pd.cut`), which also charts `[-float_max, 0, float_max]` and edges near float max. Output for every other column is unchanged.

### Changed (engine thread default, ENGINE-THREADS-DEFAULT, 2026-11-20)

`run_pipeline` uses the usable CPU cores for native kernels by default instead of one thread. Pass `native_threads=1` for the old behavior. Output is the same on every route. The run record gains `quality_metrics["execution"]["native_threads"]`, a mapping with `count` (the requested value; the kernels apply at most 4) and `source` (`explicit`, `auto` or `auto_fallback`). A memory-capped `run_pipeline_isolated` call and a `run_job_with_governor` job that omit `native_threads` use one thread.

### Added (inherit generate type, GEN-INHERIT E1, 2026-11-14)

A generated child column can now copy a column of the parent row its foreign key points at, so a
denormalized attribute agrees with its parent on every row.

- New generate type `inherit` with the required options `via` (an earlier `reference` column of
  the table) and `column` (a column of that reference's parent table). Each row gets the parent
  row's value; a null foreign key or a null parent value gives a null, and nothing is drawn.
  `null_probability` applies after the copy. A column of the child, or of any other table, with
  the same name as `column` is never read. Copies chain across tables, and a conditional
  `categorical` can condition on an inherited column.
- The column has the parent column's Arrow type, nulls and declared `output_type` included, even
  when every copied value is null. `inherit` takes no `output_type` and no `unique`
  (`config/generate_unique_unsupported`).
- Refusals reuse the existing codes: a `via` that is not a `reference`, or whose parent key is not
  a `sequence` column with no `null_probability`, is `config/generate_parent_lookup_key_not_unique`;
  a `via` referencing its own table is `config/generate_parent_lookup_self_reference`; a `via`
  declared later or a `column` missing from the parent table is
  `plan/generate_column_forward_reference`; a `column` naming a per-parent aggregate is
  `config/generate_aggregate_read_before_fill`; a foreign key value with no parent row is
  `runtime/parent_lookup_key_missing`. Pinned compile refuses the type with
  `plan/pinned_relational_option_unsupported` and pinned execute with
  `runtime/pinned_relational_option_unsupported`. Streaming admission declines it, so the run
  stays on the whole-table route. No reason code is added.
- Numeric typing judges the copy with the column it copies: a child `formula` reading the copy as
  text keeps the parent column text in both tables. A per-parent aggregate over an inherited
  column is judged by the column it copies.
- The support bundle's `StrategyKind` gains `inherit`, so a bundle can name the type.

### Added (conditional categorical, GEN-INHERIT E2, 2026-11-13)

A generated `categorical` column can now declare its category mix per value of an earlier column,
with no fitted snapshot.

- New options `condition_on` and `by`, given together. `condition_on` names an earlier column of
  the table; `by` maps a value of it to an entry with `weights` (for the top-level `categories`)
  or with its own `categories` and optional `weights`. Each row draws from the entry its parent
  value selects; the parent is matched by its text (`str`), the rule a fitted `condition_on`
  uses, so `1`, `true` and a null parent match the keys `"1"`, `"True"` and `"None"`.
- A row whose parent value has no entry draws from the top-level `categories` and `weights`. The
  whole-table route reports it once per column with `warning/generation_condition_parent_unseen`,
  `provider: categorical`, with the same value-free detail keys as a fitted `condition_on`.
  Pinned mode draws the same rows without a warning. The streaming route declines the column and
  the run stays on the whole-table route.
- Config checks: a `by` key must be a quoted string (a YAML number or bool key is
  `config/generate_option_type`, located by position and with a hint to quote it); an entry key
  other than `categories` and `weights` is `config/generate_option_unknown`; an entry with
  neither, a non-list or empty `categories`, or a `by` that is not a mapping is
  `config/generate_option_type`; entry weights follow the `weights` rule against the entry's own
  categories, else the top-level ones (`config/generate_weights_invalid`); either key without the
  other is missing; `unique: true` with `condition_on` is `config/generate_unique_conflict`.
  Locations never name a `by` key. A later or missing `condition_on` column is
  `plan/generate_column_forward_reference`, and the top-level and entry categories together must
  fit one Arrow type (`plan/generate_categories_mixed`).
- A `formula` with `references` is filled after every other column of its table is drawn, so a
  column of another type that reads it while it is drawn (a `condition_on`, fitted or
  conditional, a `derived` expression, a `group_by` or an `anchor`) is now refused with
  `plan/generate_column_forward_reference`, as a read of a later column is, instead of reading
  nulls. A formula reading it, and any column reading a formula without `references`, is
  unchanged.
- New `runtime/categorical_condition_column_unavailable`: a conditional column whose
  `condition_on` column is absent from the generated data (a config that skipped the checks)
  is refused on the whole-table and pinned routes, instead of sending every row to the fallback
  mix.
- The column consumes one draw per row from its one seeded stream, as a plain column does; its
  seed hashes `condition_on` and `by`. Its type is that of every category it can draw. The
  parent column is read as text by numeric typing, so a `sequence` parent stays text, as under a
  fitted `condition_on`. A pinned `windowed_date` anchored on a conditional column checks the
  entry categories too. The streaming width bound and the memory estimate price the column by
  the widest category it can draw, entry categories included.
- `decoy_engine.config` exports `categorical_categories`.

Every `categorical` column without `condition_on` keeps its bytes and its type.

### Added (parent-anchored dates and coded date failures, GEN-REL E3a, 2026-11-12)

A generated `windowed_date` column can now be anchored to a date of its parent row.

- New option `anchor_via` names an earlier `reference` column of the same table; `anchor` is
  then a column of the table that reference points at. Each child date is the parent row's
  anchor plus the usual `min_days` to `max_days` offset. A same-named column of the child table
  is never read. A null foreign key gives a null date. The same seed gives the same dates.
- The lookup column must be a `reference` to another table whose key is a `sequence` column
  with no `null_probability` (`config/generate_parent_lookup_key_not_unique`); a reference to
  the column's own table is refused (`config/generate_parent_lookup_self_reference`).
- At run time a foreign key with no parent row is refused
  (`runtime/parent_lookup_key_missing`), as is a parent key that occurs twice
  (`runtime/parent_lookup_key_not_unique`); both are `GenerationError`. A parent row whose
  anchor is null is refused, not nulled (`runtime/windowed_date_parent_anchor_null`).
- Every `windowed_date` failure, generated or masked, now has a registered code and a fixed
  message with no row position, type name or cell value: `runtime/windowed_date_anchor_invalid`,
  `runtime/windowed_date_anchor_out_of_range` and `runtime/windowed_date_offset_out_of_range`.
  `WindowedDateError` carries the code and is reported under it instead of as an unexpected
  error; the two range failures are subclasses of it.
- A generated `windowed_date` column whose `anchor` is missing is now refused at plan compile
  with `generate_column_forward_reference`, the same code as an anchor generated later.
  `windowed_date_missing_anchor_ref` remains the refusal of a masked column.
- An `anchor_via` column runs in memory on the whole-table route. Streaming admission declines
  it, and pinned mode refuses it with the existing `pinned_relational_option_unsupported` codes
  at compile and at execute.
- Which column each generate option reads is now declared once in the option registry and
  resolved by `decoy_engine.config.iter_generate_input_refs`. The plan check, numeric typing and
  the reproducibility report use those resolved inputs, so an input in a parent table is
  judged against the parent column: an unrelated numeric child column of the same name keeps
  its numeric type, and a child date is not reported reproducible when its parent anchor or its
  foreign key is not. A `derived` expression's inputs are the columns it reads; a column name
  that only appears inside a string literal is no longer counted as an input.
- `decoy_engine.config` exports `GenerateInputRef`, `iter_generate_input_refs`,
  `parent_key_problem` and `parent_lookup_problems`. An input read through a foreign key
  carries its parent table and the parent key column (`GenerateInputRef.source_key`).
- `decoy_engine.expressions.column_refs` returns the column names a compiled expression reads.
  The derived-column plan check, the generate-input resolver and numeric typing all use it; the
  private `transforms.derived._get_column_refs` is removed.

Every config without `anchor_via` keeps its bytes.

### Added (per-parent aggregates, GEN-REL E3b, 2026-11-12)

A generated `derived_aggregate` column can now aggregate each parent row's own children.

- New options `from_table` and `via`: `from_table` names a child table and `via` the child's
  `reference` column back to this table; `column` is then a column of the child. Each parent
  row gets `op` (`sum`, `count`, `mean`, `min` or `max`) over the children whose foreign key
  names it, as SQL `GROUP BY` over the child with a `LEFT JOIN` from the parent. A same-named
  column of the parent table is never read. Null values are skipped and a child with a null
  foreign key belongs to no parent.
- A parent with no children gets 0 for `sum` and `count` and a null for `mean`, `min` and `max`,
  never NaN. The column is filled after every table exists and the returned parent table holds
  the filled values; a declared `output_type` applies to them. Without one the Arrow type
  follows the op and the child column, even when no parent has children: `count` is `int64`,
  `mean` `float64`, and `sum`, `min` and `max` take the child column's type.
- `via` must be a `reference` to this table whose key is an earlier `sequence` column with no
  `null_probability` (`config/generate_parent_lookup_key_not_unique`); a `via` through a
  self-reference is refused (`config/generate_parent_lookup_self_reference`). `via` without
  `from_table` is an unknown option, and `from_table` without `via` is missing.
  `null_probability` on the aggregate is refused (`config/generate_per_parent_null_conflict`).
- The child column must hold numbers as numeric typing types it for an aggregate: a declared
  numeric `output_type` (`int` or `decimal(n)`), else a `distribution`, or a `categorical` or
  `constant` of numbers, or a `reference` copying one. Any other child column is refused at
  validate, before any data is read (`config/generate_aggregate_input_not_numeric`), including
  a `sequence` or `faker` integer column, which an aggregate reads as text, and a column whose
  values the config does not type (`derived`, `formula`, `lookup`) without a numeric
  `output_type`. The message names the child table, the column and the aggregate.
- Any column input, child `anchor` or `reference` that names a per-parent aggregate is refused
  at validate (`config/generate_aggregate_read_before_fill`): it would read the column before it
  is filled.
- A per-parent aggregate runs in memory on the whole-table route, as every `derived_aggregate`
  does. Pinned mode refuses it with the existing `pinned_relational_option_unsupported` codes at
  compile and at execute.
- The option registry declares `derived_aggregate.column` and `derived_aggregate.via` as inputs
  of the `from_table` table, read after it is filled. Numeric typing and the reproducibility
  report read the child's column and foreign key: an unrelated numeric parent column of the
  same name keeps its numeric type, and the aggregate is not reported reproducible when its
  child column or foreign key is not.
- A generated `derived_aggregate` whose `column` is missing is now refused at plan compile with
  `generate_column_forward_reference`, the same code as an input generated later.
  `derived_aggregate_missing_column_ref` remains the refusal of a masked column.
- `decoy_engine.config` exports `aggregate_problems`, `aggregate_via_target` and
  `is_per_parent_aggregate`.

Every config without `from_table` keeps its bytes.

### Fixed (tag census gaps, FREEZE-S7a, 2026-11-20)

The tag census now also finds a constant that starts with a tag and then a non-letter, such as a bytes label or the leading part of an f-string. That found two derivation labels it missed: `decoy-publication-result/v1` (the stored result digest) and `fpe-sub-floor-synthetic/v1` (the HMAC input for synthetic masked bytes). Both are now in contract 3.3 and `DERIVATION_LABELS`. `policy-expansion/v1` and `secret-provider/v1` are format tags, so they moved from the derivation labels to contract 3.1 and the frozen-surface map. Nothing about written bytes changes.

### Added (self-reference trees for generated reference columns, GEN-REL E2, 2026-11-12)

A generated `reference` column may now name its own table, so manager and employee or
category trees can be generated.

- The draw is a random recursive tree: the first `root_count` rows (default 1) are roots with a
  null value, and every later row takes the key of an earlier row. Every chain ends at a root,
  so there is no cycle. An optional `max_per_parent` caps the children of each key. The same
  seed gives the same tree.
- The key must be an earlier `sequence` column of the same table with no `null_probability`
  and no `output_type` (`config/generate_self_reference_key_invalid`): the tree copies the
  key's drawn values, so a cast key would match none of them. Only `distribution: random` and
  `max_per_parent` are accepted: `sequential`, `weighted`, `fitted`, a positive
  `min_per_parent`, `null_probability`, `unique` and `unique_together` membership are refused
  (`config/generate_self_reference_option_unsupported`). `root_count` outside 1 to the table's
  `row_count` is refused with the existing `generate_option_range`, and `root_count` on a
  reference to another table with the existing `generate_option_unknown`; a table with
  `row_count: 0` ignores it.
- Only the self-edge is exempt from the reference-cycle check. Two tables that reference each
  other are still refused.
- A self-reference runs in memory on the whole-table route. Pinned compile refuses it
  (`plan/pinned_relational_option_unsupported`, a `PinnedModeError`), and pinned execute
  refuses it again for a plan that did not come from pinned compile
  (`runtime/pinned_relational_option_unsupported`, a `GenerationError`).
- Pinned execute now refuses a recorded `reference_policies` field of the wrong type or with an
  unknown policy with `runtime/pinned_relational_option_unsupported` (a `GenerationError`)
  instead of `pinned_plan_malformed`. Decoding a serialized plan with such a field still
  refuses with `pinned_plan_malformed`.
- A capacity probe holds an explicit `root_count` to its scaled row count.
- `decoy_engine.config` exports `is_self_reference`, `self_reference_problems` and
  `is_exact_sequence_key`, the one test for a key column whose every row is a distinct value.

Every config without a self-reference keeps its bytes.

### Changed (large non-FK tables carry passthrough columns exactly, NONFK-OOM, 2026-11-20)

Under `auto`, a large non-FK table whose only non-chunk-stable columns are passthrough columns
that nothing reads now takes the chunked lane. Those columns come back as the source column,
type and values exact: integers with nulls above 2^53 stay `int64`, `decimal128(p, s)` keeps its
declared precision, dictionary columns keep their index width, and binary, list and struct
columns pass through unchanged. A map column keeps its map type: the chunked lane carries it, and the full-frame
and sequential adapters rebuild it from the source's declared type instead of failing on it. The
full-frame route is otherwise unchanged, so the output type of the other columns now depends on
table size. With
`chunked_dispatcher_enabled=False` the legacy lane converts every column to pandas, so no column
is exempt and the table runs full-frame as before.

A source with a list, struct or map column no longer raises an uncoded `TypeError` at profile
time. The column's `distinct_count` is `None`.

### Fixed (one duplicate-name check for mask and generate columns, DUP-COLS, 2026-11-20)

The `TableConfig` validator that refused repeated generate columns now covers `columns` too, with one scan for both. The generate case keeps `config/generate_column_duplicate`. New reason, pending: `config/column_duplicate`, reported at `tables[i].columns[j].name` for the second and each later repeat.

New reason, pending: `config/table_duplicate`, reported at `tables[i].name` for the second and each later declaration of one table name.

## [0.28.1] - 2026-11-19

### Breaking for consumers

- a `when:` predicate over an integer column now selects blank rows with one rule on every route and column class (`!=`, `not in` and `not (...)` select them), so FK keys, declared integers, `date_shift` anchors, `top_code` columns and `group_key` siblings mask more rows than before.
- `scan_sources` no longer lists `key_candidates` for a sampled scan, and `scan-set/v1` tables and `profile_document` gain `basis` (and `scanned_rows` on the table).
- a pass-through `large_string` column is now written as `string` (32-bit offsets) when its values fit; a value that cannot fit keeps `large_string`
- published Parquet files no longer carry the source file's custom metadata, field metadata or pandas `attrs`, and extension-type columns (opaque, tensors, custom types) are written as their storage type

### Added (resident lower bound, NONFK-OOM S1, 2026-11-19)

`decoy_engine.execution.pipeline` exports `lower_bound_bytes`, `TableBytesSpec`, `resident_spec` and `lazy_spec`: a pure strict lower bound on the bytes a full-frame run holds resident (input tables plus one pandas copy). Nothing in the run path calls it yet; the NONFK-OOM baseline bench does.

### Changed (`when:` on integer columns is exact and has one blank-row rule, FREEZE-O1, 2026-11-18)

Integer comparisons in `when:` are exact beyond 2**53. A value or an integer literal outside the range a float64 holds exactly, and any comparison of an integer column with a float literal, is compared as Python integers. Before, a plain integer column with a blank was widened to float64 and `id == 9007199254740993` also selected `9007199254740992`.

A blank integer cell is `NaN` for the predicate on the whole-frame, sequential, chunked, native and unified routes. `!=`, `not in` and a `not` around a comparison that is false for the blank select it; `==`, `in` and the ordering tests do not. FK keys, declared integers, `date_shift` anchors, `top_code` columns and `group_key` siblings used the pandas `NA` rule, which selected no blank row for `!=`, so they now mask more rows.

`lossless_int_columns` in `execution/_fk_keys.py` is the one construction of the columns every ingestion site reads as exact integers. It adds the columns a `when:` reads. A null-bearing integer column that a `when:` reads and that passes through is written as `int64` instead of `double` on every route (CSV text `5`, not `5.0`). A job with such a column can now take the unified full-frame route.

### Changed (windowed_date batches its date work, GEN-WINDOWED-BATCH, 2026-11-19)

`windowed_date` now derives the per-row keys in one batch, parses the anchors and formats the dates as vectors, and keeps the per-row numpy draw. Output is the same as before for every input: same dates, same errors, same messages. It is faster for string, `date`, naive `datetime` and naive `Timestamp` anchors. Anything else (mixed types, subclasses, time zones, windows past the nanosecond range) runs the earlier per-row loop.

### Changed (the multi-table split is decided with the route, NONFK-OOM S4a, 2026-11-19)

`run_pipeline` now decides which mask tables of an independent multi-table job dispatch alone while it decides the route, and stores the result on `RouteDecision.split`. The executor reads it instead of deciding after the route is published. Output is unchanged.

### Added (post-scan review: `finding_edits`, INIT-WIZARD E2, 2026-11-17)

`decoy_engine.validation.finding_review` adds `finding_edits(config, report, decisions)`, with `FindingDecision`, `ConfigEdit`, `ReviewDismissRefusedError`, `ReviewIntegrityOffError` and `ReviewConflictError`. These names are experimental: no 1.0 command calls them, and they are outside the frozen surface. It reads a `post-scan-integrity` v2 or v3 report and returns the edits that carry out one decision per finding: at most one replacement entry per column, and one `post_scan.dismissed` entry per rejected finding, bound to the column's final strategy. Only a `warning` from a detector match (or a promoted NER finding) can be dismissed. The result does not depend on the order of the decisions. A relationship key column keeps its namespace and takes only a join-safe strategy. `decoy_engine.profiling` exports `detector_entry`. A dismissal needs `post_scan.integrity: true` in the config; without it the call refuses with `post_scan/review_integrity_off` and writes nothing. The edits are applied to a copy and validated before they are returned, and a report with two rows of one finding identity is refused. New reasons, pending: `post_scan/dismiss_refused`, `post_scan/review_conflict` and `post_scan/review_integrity_off`.

### Fixed (package init back within its size budget, RED-MAIN-INIT, 2026-11-19)

`decoy_engine/__init__.py` drops a redundant filename comment so it is back at 600 lines. No behavior change.

### Changed (partial-read profiles are labelled samples, PROFILE-SAMPLE-LABELS E2, 2026-11-19)

A first-chunk profile of a chunked mask run now marks every column `sampled` and sets no candidate-key flag, because the chunk is only the head of the source. `profile_source` on a CSV now reads one row past the sample size, so a file whose row estimate falls below the sample no longer reads as the whole table. Its columns are marked `sampled` and carry no key flag. The `profile_hash` of such a partial profile changes. The hash of a profile read to the end of its source does not change, and masked output does not change.

### Changed (profile basis labels, PROFILE-SAMPLE-LABELS E1, 2026-11-19)

A table in `scan-set/v1` now has `basis` (`whole` or `sample`) and `scanned_rows`, and a profile document has `basis`. `whole` means the read reached the end of the source; the head scan reads one row past the cap to prove it, and a head scan of a file with exactly the cap rows is `whole` with an exact `row_count`. `key_candidates` is empty on a `sample` basis, because a key needs counts over every row. The scan-set write model refuses a sampled key claim, and reading an older record (or an unknown basis) drops its stored key candidates. A record written before this change reads as `sample` with no `scanned_rows` and still exports. A `basis` value a later minor adds reads as `sample`.

`ColumnProfile` gains a last field, `basis`, default `sample`. The scan-set read models are now derived by the one central deriver (`_value_free.derive_read`); the table row counts and basis are checked together on write and read.

### Changed (PyNaCl is a base dependency, F09 E-DEP, 2026-11-19)

The engine now requires `pynacl>=1.6.2,<2`. It was already in the lock through `paramiko` (the `sftp` extra). Nothing imports it yet; the vault v3 format uses it in a later change. The dev/CI lock profile has a new certified DP row, and `NOTICE` lists PyNaCl as a runtime package.

### Added (starter-config review: `column_entry` and `apply_review`, INIT-WIZARD E1, 2026-11-17)

`decoy_engine.validation.starter_review` exports `column_entry`, `apply_review`, `ReviewDecision`, `ReviewVerdict`, `SuggestionRef` and `ReviewInputError`. `column_entry` builds one column entry and checks it against `strategy_catalog` (strategy, option names, exact types, choices, required options, namespace). `apply_review` folds one verdict per column (`confirm`, `reject`, `edit`, `skip`, `drop`) into a new `StarterConfig`. `drop` removes the column and lists it in the table's one `drop_column` transform. A column of a declared relationship keeps that relationship's namespace, takes only a join-safe strategy and cannot be dropped.  `apply_review` is a declared file-access entry point (keyword-only `file_access` and `base_dir`), because it runs the profile-free plan checks. `ColumnSuggestion` gains `source`, `detector_id`, `model`, `band`, `confidence_bucket`, `entry` and `live` (all defaulted), and `StarterDecision` gains `detector_id` and `confidence_bucket`. `decoy_engine.profiling` exports `build_entry`, `check_starter_config`, `declared_key_namespaces`, `detector_entry` and `swap_placeholder_namespaces`. `decoy_engine.execution` re-exports `strategy_catalog`, `StrategyInfo` and `StrategyOption`. New reasons, pending: `pre_scan/review_unknown_column`, `pre_scan/review_duplicate`, `pre_scan/review_stale`, `pre_scan/review_empty_table`, `config/entry_invalid` and `config/key_column_not_join_safe`. These names are experimental: no 1.0 command calls them, and they are outside the frozen surface.

### Added (scan declaration, ROW27-E-S1c, 2026-11-19)

`DeclarationRequest.for_scan(config, tables=None)` turns a sources-only file or a full pipeline into the inputs of `scan_sources`, before any data row is read. `prepare_declared_sources` returns a `PreparedDeclaredSources` whose new `scan_declaration` property is a frozen `ScanDeclaration`: validated `descriptors`, the selected `tables`, the `relationships` to check, `relationship_positions` (each kept relationship's place in the file), `unchecked_relationships` (a count of full-pipeline relationships that touch a generate table) and `ignored_keys`. A `column_names_file` is read once and carried inline. `scan_sources` takes the new keyword `relationship_positions` so a refusal names the relationship's place in the user's file; without it the numbering is unchanged.

### Changed (pass-through text width, FREEZE-O3, 2026-11-19)

Pass-through text columns used to keep the source's `large_string` type on `run_mask_chunked` chunks and resident results, so a Parquet schema or Arrow consumer saw `large_string` where the whole-frame route wrote `string`. One width state per column now decides per batch from the offsets, without a source pre-scan: values that fit leave as `string`, a batch over the 32-bit limit is split by rows, and one value that cannot fit promotes the column to `large_string` for the rest of the run. A sink whose writer schema is fixed before the first batch (the out-of-core sink, the streamed `run_auto_chunk` sink, any `TransactionalSink`) keeps the source `large_string` field, byte-equal to the previous release. CSV text is unchanged. Parquet still cannot store a value of 2 GiB or more.

### Security (output Parquet metadata allow-list, OUTPUT-METADATA-LEAK E1, 2026-11-19)

Out-of-core output files written from pandas-made sources change bytes: the source's pandas metadata is replaced by a cleaned copy, and custom keys and field metadata are removed.

Before, the out-of-core route copied the source schema's key/value metadata into the masked file. A custom key such as `table_comment`, the field metadata of a column and the pandas blob, including the frame's `attrs`, reached the output footer. Now every Parquet file the engine publishes carries only an allow-list. In 1.0 the list holds one schema key, `b"pandas"`, rebuilt from the output schema, the running pyarrow and pandas versions and one descriptor table. No field has metadata at any nesting depth. An extension-type column other than `arrow.uuid`, `arrow.bool8`, `arrow.json` and the pandas period and interval types is written as its storage type, because its type name or parameters can hold source text. Masked values, column names, other Arrow types, nullability and row groups do not change, and an output from a source with no custom metadata is byte-identical to before.

`output_schema` and `output_table` are new public names. The Arrow adapter gains `write_output_table` and `output_parquet_writer`, and the engine sinks and `publish_tables` write through them. A new sentry fails on a Parquet write that skips them. The in-memory tables a run returns are unchanged. See `docs/security/output-metadata.md`.

### Changed (experimental tier and public census, freeze batch X0, 2026-11-18)

The compatibility contract gets section 3.6. Every public engine name now has one tier: frozen,
experimental or documented internal. These names are experimental and may change in any minor
release: the connector SDK objects in `decoy_engine.sdk` (`FileSource`, `FileSink`, `ConnectorConfig`,
`FileMeta`, `CheckResult`, `WriteResult`, `TransientError`, `PermanentError`), `SDK_VERSION`, the
`CAP_*` flags, and the provider registration functions (`register_faker_provider`,
`register_faker_provider_v2`, `register_faker_list_provider`, `unregister_faker_provider`,
`load_custom_providers`, `atomic_swap_db_providers`). Their docstrings start with `Experimental:`.
`ConfigError` and `ConnectorError` stay frozen. No name is removed or renamed. The registry is
`decoy_engine.contracts.stability`, and new sentries check it against the exports and the map.

### Fixed (engine imports and opens files on Windows, EW1, 2026-11-18)

Every open flag the engine uses now comes from one module, `fileaccess/_osflags.py`. On POSIX the
values are the same as before. On Windows the POSIX-only flags are 0, and file descriptors open in
binary mode and are not inherited, so a file with the bytes 0x0A, 0x0D or 0x1A reads back as
written. `import decoy_engine` no longer fails on Windows. `RootedFileAccess` raises
`FileAccessUnavailable` where the platform has no directory descriptors.

### Added (Faker output lock and test-only clock freeze, FAKER-MIGRATE, 2026-11-18)

`scripts/faker-determinism/output_lock.json` now records digests of what Faker returns for every locale on the two surfaces the engine uses, and a required CI job fails when a Faker release changes them. The lock is captured under Faker 40.23.0, so the later repin shows exactly which provider and locale pairs move. `time-machine` joins the `dev` extra to freeze the clock in the lock's worker processes, and `_CERTIFIED_STACKS` gains the matching dev/CI row. No runtime behavior changes.

### Changed (sample_frame end-of-source contract, PROFILE-SAMPLE-LABELS E0, 2026-11-19)

`ProfileSource.sample_frame(n)` now returns exactly `n` rows when the source holds that many, and fewer only at the end of the source. S3 and GCS CSV readers fetch more ranged windows until they hold `n` rows or the object ends, instead of parsing only the first 1 MiB.

Cloud CSV `profile_source` now profiles the requested 10,000 rows when available. Null counts, distinct counts and profile hashes can change from first-window results.

### Fixed (DP certified row for the CLI runtime profile, CERT-ROW, 2026-11-19)

The 0.28.0 release certified the CLI runtime profile from the 0.27.0 pin file, which lacks `joserfc` and `rfc8785`. Engine 0.28.0 needs both, so no real 0.28.0 install had a certified row and `fit_dp_snapshot` refused with `dp_stack_uncertified`. 0.28.1 adds the row for the 70-pin profile (the 0.27.0 closure plus `joserfc==1.7.7`, `rfc8785==0.1.4` and `pynacl==1.6.2`, which became a base dependency in this release). Every earlier row stays.

Release prep now refuses a CLI pin file that leaves out any package of the engine's own base requirements closure in `uv.lock`, so a new engine dependency cannot be missed again.

### Removed (unused strategy base modules, FREEZE-S1, 2026-11-18)

`decoy_engine.internal.base` (`MaskingStrategy`, the config validator and IO handler base classes) and `decoy_engine.transforms.base` (`BaseMaskingStrategy`) are removed. Nothing in the engine or the CLI used them. `decoy_engine.transforms.__all__` is now empty. `FormulaStrategy` keeps its name, module path and output; it is now a plain class that logs through its module logger.

Importing `decoy_engine` no longer sets the `decoy_engine` logger to INFO as a side effect; a host that wants engine INFO lines sets that level itself.

## [0.28.0] - 2026-11-18

### Breaking for consumers

- `scan_baseline.on_drift: fail` now needs `scan_baseline.sha256`, the SHA-256 of the baseline file. Without it the config is refused with `config/scan_baseline_unbound`.
- a plain `profile_document` or `redact_profile_dict` document now redacts, in every column, any top value or label held by fewer than 10 rows, any label of a column whose labels read as sentences, every numeric bin label, any numeric or date extreme it cannot prove is held by 10 rows, and the invalid-date samples. Date decades are merged until each holds 10 rows, and the outer decades are those of the 10th earliest and 10th latest dated rows; a column with fewer than 19 dated rows releases no decade. `include_values=True` output is unchanged.
- A plain `decoy fit` snapshot now keeps no label, joint cell or year held by fewer than 10 rows and no exact numeric or date extreme, and it writes short sentence columns as free text. A column too small to floor is withheld and listed. Use `--include-values` for the old content. `value_policy` is now `flagged-redacted/v2`.
- the two v0.16.0 route tombstones are removed from the reason registry; a record that names one now reads as `decoy/unknown_reason_from_future`.
- a generate snapshot with a negative or non-finite weight or count is now refused at run, even when its total is positive
- a `pre_scan` or `post_scan` config that names an NER model other than en_core_web_sm or en_core_web_md (for example en_core_web_lg) now refuses at load with `provider.ner_model_uncalibrated`; `text_redact` is unaffected.
- a DuckDB interrupt that is not the deadline (Ctrl-C) is now raised as `KeyboardInterrupt`, no longer reported as `export_failed`
- ten connector reasons now carry outcome `configuration` and retry class `configuration_repair`: `ambiguous_name`, `column_name_unsupported`, `column_not_found`, `duplicate_relation`, `extension_unavailable`, `extension_untrusted_location`, `relation_not_found`, `relation_shape_changed`, `unsupported_column_type` and `value_not_representable`
- the `group_key` distribution-behavior label is now `destroys_frequency` instead of `preserves_cardinality_only`, in newly compiled plan YAML and the strategy manifest
- `build_fingerprint` adds a `decoy-ner:<surface>` component per NER surface, so a run resumed under a different NER model is refused with `resume.fingerprint_changed`, and a caller component named `decoy-ner:...` raises `ValueError`
- `estimate_job` changes three values on a mask job with string columns that used to be unpriceable: `priceable` goes from False to True, `peak_bytes` from None to a number and `runtime` from None to a band, and it adds the note texts `row counts estimated from file size` and `lifecycle not priced: ...`, which a consumer keeping a closed set of known note shapes must add
- `QualityWarning` now refuses an empty `provider`, an empty `column` and a non-scalar `detail` value when it is built, and joins a list of names in `detail` with ", ". Several producers changed their `detail` fields: `text_mask_sub_floor_span_handled`, `top_code_generalized`, `geo_generalize_cascade`, `generation_fidelity_below_threshold`, and the `out_of_core_caller_managed_residency` and `orphan_fk` warnings. A consumer that reads those fields must follow the new shapes.
- the `nested` strategy now fails a row with a coded warning for a cell that repeats an object key, is over 16 MiB or 64 levels deep, or holds a raw lone surrogate (it passed through before), and it no longer rewrites numbers it does not mask, so some written values change.

### Added (signed evidence verifier, F33 E1, 2026-11-17)

New `decoy_engine.signed_evidence` package: a closed `EvidenceStatementV1` signed as RFC 8785 (JCS) canonical bytes inside a detached ES256 JWS, and an offline verifier that returns independent result dimensions. A valid signature is never a release pass. `verify_signed_evidence` takes a caller-named artifact directory; `verify_signed_bundle` takes a `SignedBundle` from `open_signed_bundle`, which reads `evidence.json` and `evidence.sig.json` once through a held directory handle. `parse_expectations` loads a digest-pinned expectations document (version 1) and builds the one `VerificationContext` the verifier accepts. An unbound output count above zero gives the PARTIAL exit class.

New base dependencies `joserfc` and `rfc8785`. Artifact files are read through the engine file-access layer with no-follow opens, a changed-during-read check and fail-closed enumeration. Producing a signed bundle is not part of this change, and the verifier refuses a Windows host until the Windows chain lands.

Engine owners gained what the verifier needs: `jcs_bytes` joins the canonical byte forms, `strict_json_loads` accepts `forbid_float` and `forbid_negative_zero` (defaults unchanged), `VersionSpec` joins the strict specs, `FileAccessDenied` carries an optional closed `kind` (its text is unchanged), and `fileaccess.open_ambient_tree` opens a caller-named directory once. New `evidence` reason identities, released in registry 1.30.0: `evidence/adopt_not_verified`, `evidence/artifact_changed_during_read`, `evidence/artifact_enumeration_failed`, `evidence/artifact_missing`, `evidence/artifact_not_regular_file`, `evidence/artifact_path_unsafe`, `evidence/artifact_platform_unsupported`, `evidence/artifact_unreadable`, `evidence/bom`, `evidence/bundle_construction_forbidden`, `evidence/bundle_member_missing`, `evidence/bundle_member_unavailable`, `evidence/bundle_root_missing`, `evidence/bundle_root_not_directory`, `evidence/canonicalization_failed`, `evidence/carrier_construction_forbidden`, `evidence/carrier_fields_invalid`, `evidence/catalog.bom`, `evidence/catalog.duplicate_member`, `evidence/catalog.float_not_allowed`, `evidence/catalog.integer_out_of_domain`, `evidence/catalog.invalid_unicode`, `evidence/catalog.non_finite_number`, `evidence/catalog.not_json`, `evidence/catalog.not_utf8`, `evidence/catalog.too_deep`, `evidence/catalog.too_large`, `evidence/catalog.too_many_nodes`, `evidence/catalog_duplicate_requirement`, `evidence/catalog_no_required_checks`, `evidence/catalog_schema_invalid`, `evidence/catalog_schema_unsupported`, `evidence/context_incomplete`, `evidence/context_invalid`, `evidence/duplicate_member`, `evidence/envelope.duplicate_member`, `evidence/envelope.float_not_allowed`, `evidence/envelope.integer_out_of_domain`, `evidence/envelope.invalid_unicode`, `evidence/envelope.non_finite_number`, `evidence/envelope.too_deep`, `evidence/envelope.too_large`, `evidence/envelope.too_many_nodes`, `evidence/envelope_alg_not_es256`, `evidence/envelope_base64url_invalid`, `evidence/envelope_crit_invalid`, `evidence/envelope_cty_invalid`, `evidence/envelope_header_field_invalid`, `evidence/envelope_header_field_missing`, `evidence/envelope_header_member_forbidden`, `evidence/envelope_not_json`, `evidence/envelope_payload_present`, `evidence/envelope_protected_not_json`, `evidence/envelope_shape_unsupported`, `evidence/envelope_typ_invalid`, `evidence/envelope_unprotected_header`, `evidence/expectations.bom`, `evidence/expectations.duplicate_member`, `evidence/expectations.float_not_allowed`, `evidence/expectations.integer_out_of_domain`, `evidence/expectations.invalid_unicode`, `evidence/expectations.non_finite_number`, `evidence/expectations.not_json`, `evidence/expectations.not_utf8`, `evidence/expectations.too_deep`, `evidence/expectations.too_large`, `evidence/expectations.too_many_nodes`, `evidence/expectations_artifact_id_duplicate`, `evidence/expectations_artifacts_empty`, `evidence/expectations_bad_path`, `evidence/expectations_bad_token`, `evidence/expectations_digest_mismatch`, `evidence/expectations_missing_field`, `evidence/expectations_out_of_range`, `evidence/expectations_pin_invalid`, `evidence/expectations_schema_unknown`, `evidence/expectations_unknown_field`, `evidence/expectations_wrong_type`, `evidence/float_not_allowed`, `evidence/input_access_denied`, `evidence/input_invalid`, `evidence/input_too_large`, `evidence/input_unavailable`, `evidence/integer_out_of_domain`, `evidence/invalid_unicode`, `evidence/legacy_integrity_only`, `evidence/non_finite_number`, `evidence/not_json`, `evidence/not_utf8`, `evidence/permit_construction_forbidden`, `evidence/permit_fields_invalid`, `evidence/signature_encoding_invalid`, `evidence/signer_bad_signature`, `evidence/signer_identity_invalid`, `evidence/signer_identity_mismatch`, `evidence/signer_invalid`, `evidence/signer_key_invalid`, `evidence/signer_verify_unsupported`, `evidence/signing_failed`, `evidence/statement.bom`, `evidence/statement.duplicate_member`, `evidence/statement.float_not_allowed`, `evidence/statement.integer_out_of_domain`, `evidence/statement.invalid_unicode`, `evidence/statement.non_finite_number`, `evidence/statement.not_json`, `evidence/statement.not_utf8`, `evidence/statement.too_deep`, `evidence/statement.too_large`, `evidence/statement.too_many_nodes`, `evidence/statement_array_order`, `evidence/statement_artifact_id_duplicate`, `evidence/statement_coverage_invalid`, `evidence/statement_missing_field`, `evidence/statement_not_canonical`, `evidence/statement_path_duplicate`, `evidence/statement_path_invalid`, `evidence/statement_publication_incoherent`, `evidence/statement_schema_invalid`, `evidence/statement_schema_unsupported`, `evidence/statement_too_many_artifacts`, `evidence/statement_too_many_checks`, `evidence/statement_unknown_field`, `evidence/too_deep`, `evidence/too_large`, `evidence/too_many_nodes`, `evidence/trust_policy.bom`, `evidence/trust_policy.duplicate_member`, `evidence/trust_policy.float_not_allowed`, `evidence/trust_policy.integer_out_of_domain`, `evidence/trust_policy.invalid_unicode`, `evidence/trust_policy.non_finite_number`, `evidence/trust_policy.not_json`, `evidence/trust_policy.not_utf8`, `evidence/trust_policy.too_deep`, `evidence/trust_policy.too_large`, `evidence/trust_policy.too_many_nodes`, `evidence/trust_policy_alg_unsupported`, `evidence/trust_policy_digest_mismatch`, `evidence/trust_policy_duplicate_kid`, `evidence/trust_policy_key_conflict`, `evidence/trust_policy_key_invalid`, `evidence/trust_policy_lifecycle_incoherent`, `evidence/trust_policy_pin_invalid`, `evidence/trust_policy_schema_invalid`, `evidence/trust_policy_schema_unsupported`, `evidence/trust_policy_thumbprint_mismatch`.

### Fixed (run warnings pass the evidence model, R2-ooc-warning, 2026-11-17)

The `out_of_core_caller_managed_residency` warning carried an empty `provider` and a list in `detail`, and the `orphan_fk` warning carried lists in `detail`. `EvidencePayload` refuses both, so the CLI stored no evidence record for those runs. The residency warning now names the route (`provider="out_of_core_route"`) and `detail` holds one `True` flag per caller-managed shape (`resident_source`, `no_sink`, `source_loader`) plus the fixed `message`. The `orphan_fk` warning's `parent_columns` and `child_columns` are now comma-joined strings, the same form its `column` already used. The `quality_metrics["residency"]` record is unchanged. A new test checks that the warnings of the three out-of-core FK runs and of the R3 baseline scenarios are accepted by `EvidencePayload`. The rule for every other warning is enforced where it is built (`QualityWarning`, see the warning-class entry), and a property test checks that anything the constructor accepts is accepted by `EvidencePayload`.

### Changed (every QualityWarning is built evidence-ready, R2-warning-class, 2026-11-17)

`EvidencePayload` refuses an empty `provider` and any non-scalar `detail` value, so a run whose warning broke either rule stored no CLI evidence record. `QualityWarning` now enforces both when it is built. `provider` must be a non-empty string and `column` is `None` or non-empty. A list or tuple of names in `detail` is joined with ", " in the constructor, the one place that does it. Any other non-scalar `detail` value raises a `TypeError` that names the key and never the value. The `detail` annotation is narrowed so mypy flags a producer that passes a dict.

Producers changed: `text_mask_sub_floor_span_handled` is built by one factory (`by_detector` is now `name=count` pairs). `top_code_generalized` drops its per-row `generalized` map and keeps `over_count` and `under_count`. `geo_generalize_cascade` reports `rows_generalized` and per-decision counts instead of a row map. `generation_fidelity_below_threshold` carries `name=score` strings in `worst_columns` and `below_columns`. `cardinality_collisions` and `cardinality_match_deviation` name the strategy as `provider` for scalar transforms. `fit_joint_cells_truncated`, `mimesis_locale_fallback` and `undeclared_output_columns` now carry joined strings.

### Added (subset inputs for remote sources, F02-E6, 2026-11-18)

`subset_inputs_from_config(config, *, local_copies=None)` takes a mapping from table name to a local path. An `s3`, `gcs` or `sftp` source with a copy in that mapping becomes a local `SubsetSource` on the copy, so a caller can fetch the object first and subset it. Without a copy the source is still refused as `config.subset_source_type_unsupported`; the text now names the table only and no longer echoes the source type. A `file` source ignores the mapping. The caller owns fetching and removing each copy.

Three codes are registered ahead of the callers that raise them: `config/remote_uri_invalid` and `runtime/spool_disk_full` (the disk or quota for the local copy of a remote source is too small; listed in `CAPACITY_EXCLUSIONS` as disk, not memory, so it never maps to a capacity verdict), and the warning `warning/sftp_lock_not_removed`.

### Fixed (memory-capped bench and probe runs use the one capped child env, CAPPED-S1, 2026-11-18)

The memory probe and the capped bench driver now start their child with the shared capped env, so they get the same BLAS thread limits as the capped worker. Before, they built their own env without those limits and could fail on a many-core host the same way the worker did. The build-floor probe now uses the shared memory-cap setter. Engine output does not change.

### Added (connector retry executor and S3 resume, F02-E1, 2026-11-18)

Connector reads now have one retry executor, `connectors/_retry.py`, with bounded backoff (3 attempts, 1 s base, 2x, plus or minus 25 percent jitter, 120 s deadline). An S3 object read that fails mid-stream resumes at the byte it reached, pinned to the first ETag with a conditional `Range` request. If the object changed, the read stops with the new connector error kind `source_changed`. `digest_mismatch` and `host_key_rejected` join the closed kind set for later F02 slices. Retry progress reports now keep one attempt floor per retried operation. The object store gains `size(key)` for S3 and GCS. No output changes.

### Added (full-lifecycle estimate for generate and mixed jobs, F24 84-E2, 2026-11-18)

`estimate_job` now fills `lifecycle_peak_bytes`, `limiting_phase` and `phase_bytes` for generate-only and mixed jobs. A generate table has no source, so it adds no ingest bytes. Its execute bytes are what a resident run holds for its columns, with the width of each text column included, plus the largest unique-draw working set. Its write bytes are the Arrow output beside the mask outputs. A plan that runs the legacy whole-table path is priced with every cell as a Python object. A mixed job adds the generated bytes to the mask route's execute phase.

`peak_bytes` of a generate-only job stays `None`, and a mixed job stays `priceable=False`; no existing value changes. A generate column with no width source (a `formula`, for example) leaves the three fields unset and adds the note `lifecycle not priced: generated column {column} has no width source`. A consumer that keeps a set of known note shapes (the platform's `_KNOWN_NOTE_SHAPES`) must add it at its next engine repin.

New public function `decoy_engine.generation.generated_lifecycle_terms`.

### Added (bound scan baseline, F15 E2, 2026-11-18)

`scan_baseline.sha256` pins the baseline file's bytes. `decoy_engine.profiling.bind_baseline` checks the digest before it parses, then reads the file with the strict JSON parser; a changed file raises `BaselineBindingError` with `pre_scan/baseline_digest_mismatch`, and a file that is not a readable `scan-set/v1` scan with `pre_scan/baseline_unreadable`. The config refusal for `on_drift: fail` without a digest is `config/scan_baseline_unbound`. A baseline with no digest never passes silently: `evaluate_drift` returns `warned` with `pre_scan/baseline_unbound` when nothing drifted. `evaluate_drift` returns a `DriftVerdict` (`passed`, `warned`, `failed`) that names each drifted table and column and holds no cell value. `starter_config` takes `baseline_sha256`. The strict JSON parser now also refuses a number that overflows to infinity, such as `1e999`. The digest is part of the plan hash when `on_drift` is set. The new names are exported from `decoy_engine.profiling`.

### Fixed (a Postgres host that does not answer now reports as unreachable, capped-s2, 2026-11-18)

When a Postgres source host dropped the connection attempt without any reply, the engine waited for the whole job deadline and reported `deadline_exceeded`. Every Postgres connection now carries a connect timeout shorter than the deadline (10 s at most), so the same case reports `source_unreachable` and points the user at the address or firewall. A connect timeout written in the connection string is replaced by the engine value. A key/value connection string that ends in an odd number of backslashes is now refused as `source_unreachable` before any connection is made. No new reason code.

### Changed (redact and truncate are faster on `large_string` text columns, LARGE-STRING-FAST, 2026-11-18)

`redact` and `truncate` now take the vectorized Arrow path when a text column is stored as `large_string`, which is what Polars Parquet files and pandas `string[pyarrow]` columns produce. Before, those columns fell back to a per-row Python loop that was 8 to 55 times slower in the kernel and about 10 times slower for a whole job. The column is cast to `string` first, so output values, nulls and types do not change. Text that does not fit 32-bit offsets, or is not valid UTF-8, still takes the per-row path as before.

### Added (post_scan.distribution config and report section, DI-1b, 2026-11-18)

`post_scan.distribution: {tolerance_pct, on_breach}` turns on the distribution check of row 31. With `post_scan.integrity: true`, each mask table's masking input is compared with its output on the facts its strategy keeps (`row_count`, `null_rate`, `distinct_ratio`, `mean`, `std`), and a fact that moved by more than `tolerance_pct` is a `warning` row in a new optional `distribution` section of the `post-scan-integrity/v3` report. The section holds table and column names, the fact, a severity and a rounded percent change, never a value. The `post_scan_integrity` check of the run result is `warned` when a row breaches.

`tolerance_pct` must be a number above 0 and at most 100. `on_breach` accepts `warn` only, so no release takes a strict setting that cannot block yet; `fail` is refused at config load. The block needs `post_scan.integrity: true`. A config without it keeps its dump and plan hash; a set block changes both.

A run that asks for the check is refused before any route read when a mask table declares transforms (`post_scan_integrity_transforms_unsupported`) or when the run reads its sources through a loader or another deferred gate (`runtime/post_scan_distribution_deferred`, new). Rows quarantined by D8 are subtracted from the expected `row_count`. The output-side null counts and moments are tallied only when the check is configured, and only for columns with a checked fact.

A declared-cast table with a quarantine-policy column may now give fewer rows on a read-back than its footer declares (the cast drops the quarantined rows). The stream-length check accepts that for such a table only, so an integrity run that used to fail the column suite for it now completes without the positional source comparison. Tables with a `fail` or null policy keep the exact check.

### Changed (plain profile document floors every unflagged column, 24zm E1b, 2026-11-18)

A profile document written with `include_values=False` no longer stores the cells of a column the profiler did not flag. A top value, mode, categorical label or numeric bound stays only when a count in the same document shows at least 10 rows hold it. A label with no exact count stays only when its rounded share puts it at 10 rows or more. Numeric bin labels and the distribution `min` and `max` are `[redacted]` or `null`, and `mean_value` stays only for 20 or more non-null cells, and not when 1 to 9 non-null rows sit outside the released top values (a reader could subtract them). Date decade buckets are coded at the 10th row from each end and merged until each holds 10 rows. A sentinel flag keeps its text only when it is the fixed table text. Bool columns are exempt, and flagged columns are handled as before. The tail coding that the fit snapshot uses for years is now one function, `release_ranges_at_k`, shared with the profile document.

### Changed (pure re-export __init__ files need no hand entry, fix24-e3, 2026-11-17)

Tests only. The physical-seam byte-identity sentry permits a new or changed `__init__.py` under
`execution/` that only re-exports, so the hand entry for `_strategies/nested/__init__.py` is gone.

### Fixed (memory-capped jobs no longer crash on hosts with many cores, main-red, 2026-11-18)

A job run under a memory cap could stop with a segmentation fault on a host with many CPU cores. numpy's bundled OpenBLAS starts one thread per core when the worker imports numpy, and each thread reserves about 40 MiB before the cap is applied. On a 26-core host the worker was over a 768 MiB cap before it read any data. The capped worker now starts with `OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS` and `MKL_NUM_THREADS` set to 1. The engine does no BLAS work and sizes its own native threads, so output and speed do not change.

### Changed (residual PII, row 24zu, 2026-11-17)

Residual PII no longer fails a `redact`, `hash` or `bucketize` column on hits from name-hint-only detectors (`mrn`, `person_name`, `first_name`, `last_name`, `address`, `cvv`, `fax_number`, `health_plan_id`, `license_num`, `device_id`, `biometric_id`) when the source comparison ran and no row kept its source value. Those detectors fire on a loose shape plus a column name, so the constant `REDACTED` or a hash output can match. The finding is now `info` at zero identity, `warning` when some rows still equal their source, and `fail` when every comparable row equals its source or at least half do (three or more rows). The messages carry no rate or value. `text_redact` columns, columns with any other detector hit, and columns with no source comparison grade as before. A `post_scan.dismissed` entry never lowers a gated warning. `NAME_HINT_GATED_DETECTORS` is a new name in `decoy_engine.detection`.

### Changed (plain fit snapshots, row 24zp, 2026-11-17)

A datetime column's year ranges in a plain fit snapshot are now bottom and top coded, as numeric columns already are. Every row below the year of the K-th lowest row counts under that year, and every row above the K-th highest counts under that year (K is 10, `MIN_RELEASE_COUNT`). Before this, one row at 1850 among 1990s rows made the first range start at 1850, and the plain `min` named that year. Now the outer edges and the plain `min` and `max` come from the K-th row at each end, so moving any of the 9 lowest or 9 highest rows further out changes nothing. When the K-th highest row's year is below the K-th lowest row's year (fewer than 19 rows, 2K-1), any range would name a tail row's year, so no range is released, the 2K-1 floor numeric columns already have. The snapshot schema v2 shape is unchanged.

### Fixed (nested cells are read under bounds and numbers are kept as read, 82-E1, 2026-11-17)

The `nested` strategy no longer rewrites a number it does not mask: `1.10`, `1e400` and a long decimal come back as written. A cell that repeats an object key, is over 16 MiB or 64 levels deep, or holds a raw lone surrogate fails its row with a coded warning instead of passing through. A leaf list of integers with a null reaches the child as integers and a null (it was `float64` with `NaN`, which `hash` refused), and a child output of `NaN` is written as JSON `null`. Pre-GA behavior change; see the compatibility contract.

New warning codes: `warning/nested_cell_oversized`, `warning/nested_cell_too_deep`, `warning/nested_cell_duplicate_key`, `warning/nested_cell_number_out_of_range` and `warning/nested_child_non_finite`.

### Changed (cell-format fit helpers move below generation, main-red fix, 2026-11-17)

Internal move with no user-visible change. The cell-format fit helpers (`learn_cell_format`, `add_cell_format`, `scrub_cell_format` and the member descriptor) now live in `profiling/cell_format.py`, and `finite_numeric_cells` lives in `internal/pandas_compat.py`. `decoy_engine.generation.statistical` and `decoy_engine.quality.snapshot` still export every name they did before, and snapshot output is byte-identical. This removes the last import from `profiling` into `generation` for these helpers, so the layer ignore list only shrinks.

### Added (full-lifecycle estimate for mask jobs, F24 84-E1, 2026-11-17)

`estimate_job` now returns three more fields on `JobEstimate`, all defaulted: `lifecycle_peak_bytes`, `limiting_phase` and `phase_bytes`. They give the largest of three phase peaks (ingest, execute, write) for a caller that reads every file source whole, holds inputs and outputs, and writes the last target, and name the phase that sets it. The ingest and write phases are new. The execute phase is the existing measured model, plus the input tables the caller holds that the measurement did not. The estimate stays advisory: it never raises, gates or changes a route, and its notes hold names, byte counts and exception type names only. No reason code is added.

Three values change on a mask job with string columns that used to be unpriceable (a CSV source is all strings): `priceable` goes from False to True, `peak_bytes` from None to a number, and `runtime` from None to a band. Each string width now comes from a sample of at most 10,000 rows of the source file. A column with no value in that sample, or a type with no size model, still leaves the job unpriceable and is named in the notes.

New note texts: `row counts estimated from file size` and the `lifecycle not priced: ...` family. A consumer that keeps a set of known note shapes (the platform's `_KNOWN_NOTE_SHAPES`) must add them at its next engine repin.

Generate-only and mixed jobs, and subset jobs, get no lifecycle fields yet.

### Added (policy prohibitions and explanation, F16-E2b, 2026-11-17)

`expand_policy` now checks the `policy.prohibit` list on every decided mask field, including a column's own strategy. A `forbid` entry refuses a field whose strategy is listed, a `require` entry refuses a field whose strategy is not, and a strategy name that is not a known masking strategy is refused as `config/policy_unknown_strategy`. A prohibition that selects no field is not an error and reports `matched: 0`. All violations come back in one error with the new reason code `config/policy_prohibited`; the message names the prohibition id, the strategy and the `table.column` only.

`expansion_to_dict` writes the `policy-expansion/v1` explanation: per field the strategy, level, `sources` (every source that agreed on the decision, ordered column, rules in policy order, disguise, default), overridden rule ids and a decision digest, the rules and prohibitions with their match counts, and a fingerprint of the decisions and the disguise pin. It never holds `provider_config`. A column whose own strategy is empty or longer than 64 characters is refused as `config/policy_unknown_strategy`. Nothing calls either yet: `PipelineConfig` does not read a `policy` block until slice E3, so no config, dump or hash changes.

### Added (vault before output in publish_unit, F22 b2, 2026-11-16)

`PublicationRequest(vault=VaultBinding(writer, out))` is accepted by `publish_unit` and `publish_tables` (it raised `NotImplementedError` before). Under the destination lock and after a bind verdict, the vault is written durably (`VaultWriter.publish`) or, when one is already at its leaf, adopted in place if it holds this writer's rows, and only then is the unit bound; its descriptor records the vault's `sha256`, `size` and `entry_count`, and the receipt's `vault_digest` is set. A vault at the leaf with other rows is refused with `publication_vault_conflict`, and nothing is bound. Any other vault failure (`vault_commit_failed`) is raised as `VaultError` after the stage is aborted, with nothing bound. A republish of the same result reports `already_committed` only when the request and the bound unit both have a vault or both have none, the vault leaf (fsynced with its chain first) has the descriptor's size and digest, and its rows are this writer's; otherwise `publication_vault_mismatch`, and an fsync failure gives `commit_uncertain`. A republish writes no vault. A request whose `vault.writer` is not a `VaultWriter` raises `TypeError`.

### Changed (NER not-installed message and resume model identity, SCAN-ML-MD M-2a2, 2026-11-17)

A missing NER model is now refused with one message for every surface (`pre_scan`, `post_scan`, `text_redact`, `text_mask`). It names the surface, the refused model, that model's pinned wheel URL and the config key that selects another model. The text carries no config value other than the model name. `ner_status()` and `ner_rates()` resolve a missing `model` through the one resolver, and the `NER_MIN_RATE` alias is removed.

`build_fingerprint` now adds one engine-owned `decoy-ner:<surface>` component per NER surface the run uses, holding the resolved model and installed version. A run resumed under a different NER model is refused with `resume.fingerprint_changed`. A caller component whose name starts with `decoy-ner:` raises `ValueError`. A run with no NER surface has the same fingerprint as before. A resume record written earlier for a run with NER is refused once.

### Changed (nested handler moves into its own package, 82-E1a, 2026-11-17)

The private nested strategy handler module moved from `execution/_strategies/_nested.py` to `execution/_strategies/nested/_handler.py`. The handler code is unchanged, the `nested` strategy name is unchanged, and no output changes.

### Added (policy selectors and expansion, F16-E2a, 2026-11-17)

New package `decoy_engine.config.policy` with the models of the pipeline `policy` block (`PolicyConfig`, `PolicyRule`, `Prohibition`, `ColumnDecision`), the closed `Selector` grammar (table and column globs, classification, tag, logical type, relationship role), the 5-level precedence registry (`PrecedenceLevel`) and `expand_policy`, a pure function that decides each mask column from the highest level that matches it. It refuses two different decisions at one level, a column no level decides, a column without a strategy that sets strategy-only keys, and a rule that selects nothing, all in one error. Nothing calls it yet: `PipelineConfig` does not read a `policy` block until a later slice, so no config, dump or hash changes.

Eight reason codes join the `config` namespace: `config/policy_block_invalid` (a duplicate id, a prohibition without exactly one of forbid and require, or a `provider_config` value JSON cannot carry), `config/policy_selector_invalid`, `config/policy_unknown_classification`, `config/policy_unknown_strategy`, `config/policy_selector_unmatched`, `config/policy_rule_conflict`, `config/policy_field_undecided` and `config/policy_column_partial`. Their messages name rule ids and `table.column` only.

### Added (synthetic probe and the `probe` lock field, 78-E2, 2026-11-17)

`decoy_engine.support` adds `run_probe()`, `probe_status()` and `ProbeError`. The probe runs fixed public inputs through the keyed hash core, FF1 and the seeded Faker pool, and returns a SHA-256 digest. `probe_status(digest)` is `ok` only when the digest equals the golden for the current seed protocol (`PROBE_GOLDEN`), and `mismatch` otherwise, including a protocol with no golden row. The probe covers the Python reference path; the native companion has its own known-answer vectors. It reads no key, file or environment variable. It refuses to run while a custom provider overrides `person_first_name`. A failure raises `ProbeError` with the new reason `runtime/probe_failed` and fixed text.

`lock/v1` gains an optional `probe` field. `build_runtime_lock()` always sets it. A lock written without it still reads (as `None`) and rewrites to the same bytes; a `null` `probe` is refused.

`decoy_engine.providers_v2.custom_provider_names()` is the public reader of the V2 custom-provider table (the former private `_v2_custom_provider_names`, renamed).

The probe golden changes only in a PR that bumps the seed protocol or repins Faker, and that PR's fragment names the change. The CI `import-smoke` job now runs the probe on Python 3.11.9 and 3.12.7.

### Changed (plain fit snapshot floors every unflagged column, fit E1, 2026-11-17)

`distribution_snapshot_document` with `include_values=False` applies one floor, `MIN_RELEASE_COUNT`, to the columns the profiler did not flag. Categorical labels and joint cells under 10 rows fold into `other_count`. Numeric `min`, `max` and histogram edges sit on a 1, 2 or 5 times power-of-ten grid at or beyond the 10th smallest and largest cell, and a `quantiles` entry is kept only with 10 rows on each side. Datetime columns, flagged ones included, are stored as contiguous year ranges of at least 10 rows, so the document is `distribution-snapshot/v2`. A string column whose median label has 3 or more words is written as free text. A column with nothing left to release (a numeric under 20 finite cells, a categorical with every label under 10 rows, a datetime with no year held by 10 rows) gets the flagged treatment and is listed in `redacted_columns`. Bool columns are exempt. The raw writer, the DP writer and `include_values=True` are unchanged. Readers accept `flagged-redacted/v1` and `/v2`.

### Changed (Postgres source prep, CLI-DB-SRC E1, 2026-11-17)

The Postgres snapshot primitive now shares its session helpers with the coming Postgres source and target. The connection, extension load and identifier rule moved to `connectors/_postgres_session.py`. `connectors/postgres_catalog.py` adds `relation_columns`, which reads a relation's columns before any row, and a shape guard: a `RelationSelection` with `whole_relation=True` is refused with `relation_shape_changed` if the relation's columns changed inside the snapshot transaction. `validate_identifier` and `POSTGRES_SOURCE_USAGE_CODES` are new names in `postgres_snapshot`.

Snapshot errors no longer keep DuckDB's text as `__context__`, so a connection string cannot reach a traceback. A DuckDB interrupt that is not the deadline (Ctrl-C) is raised as `KeyboardInterrupt` and no longer reported as `export_failed`. On DuckDB 2.x the extension directory is set through `extension_directories`.

New connector reason codes `connector/relation_shape_changed` and `connector/column_name_unsupported` are new in registry 1.30.0. Ten connector codes now have outcome `configuration` and retry class `configuration_repair`: `ambiguous_name`, `column_name_unsupported`, `column_not_found`, `duplicate_relation`, `extension_unavailable`, `extension_untrusted_location`, `relation_not_found`, `relation_shape_changed`, `unsupported_column_type` and `value_not_representable`. The registry version and manifests change at the release.

A merge-required `pg-gate` CI job runs every `pg_integration` test against a Postgres service container and fails on any skip.

### Added (scan-diff/v1 and read_scan_set, F15 E1, 2026-11-17)

`decoy_engine.profiling` gains `scan-diff/v1`, the drift rules between two scans in one module. `diff_scan_tables` is the CLI's `compute_scan_diff` rules over two table dicts (a legacy profile table still diffs). `diff_scan_documents` matches tables by name and adds the set-level drift kinds `table_added` and `no_common_table`. `scan_diff_to_dict` writes the value-free `scan-diff/v1` document through the strict `ScanDiffCore`; `ScanDiffCoreRead` reads `scan-diff/v1.<minor>`, ignores unknown members and refuses an unknown drift kind. `pii_bucket` holds the bucket thresholds. `read_scan_set` is the one reader of a parsed `scan-set/v1` document and raises `ScanSetReadError` with a closed `kind`. Nothing changes for a caller until the CLI uses these names. The names are not exported from `decoy_engine`.

### Added (distribution facts and findings for the post-scan distribution check, DI-1a, 2026-11-17)

New pure building blocks for the distribution check of row 31. They add no config key and change no run: the config block, the report section and the block on breach come in later slices.

`contracts.distribution_behavior` gains `NULLS_NOT_PRESERVED`, the strategies whose output nulls do not follow their source nulls (`joint_mask`, `group_key`, `windowed_date`, `grouped_series`, `derived`, `derived_aggregate`, `formula`, `geo_generalize`). `verification.postmask.distribution.preserved_facts` derives the facts a column is checked on (`row_count`, `null_rate`, `distinct_ratio`, `mean`, `std`) from the behaviour label and that set; `categorical` is checked on the row count and null rate only. `distribution_findings` turns the measured facts of a source and an output into one value-free row per fact (`table`, `column`, `fact`, `severity`, `delta_pct`); a fact that is undefined or not finite is a row with `delta_pct: null`, never NaN or infinity. The column-facts passes gain null counts and streamed moments (`ColumnFacts.output_values`, and `value_facts` for a source-only pass), merged per batch by the pairwise formula of Chan, Golub and LeVeque, so batch cuts do not change the result. The standard deviation is the sample one (`ddof=1`).

The `group_key` distribution-behavior label changes from `preserves_cardinality_only` to `destroys_frequency`: its output cardinality is that of its `group_by` column, not of the column it is configured on. The label is written into newly compiled plan YAML for `group_key` columns and into the strategy manifest. `pipeline_config_hash` does not change.

### Deprecated (workflow reason tombstones, WFR-E1, 2026-11-17)

The platform workflow reasons are retired with the workflows. `platform/workflow_restart_interrupted`, `platform/workflow_step_not_run` and `platform/workflow_step_failed` keep their code, symbol and text and still resolve, so a stored record that names one still reads. Each now carries `deprecated_in` and points at a live reason: `platform/startup_failed`, `platform/job_cancelled` and `platform/job_failed`. The declarations moved to `reasons/platform/_retired.py`. Release prep stamps the deprecation.

### Removed (two route tombstones, RETIRED-NAME E1, 2026-11-16)

The registry no longer holds the two v0.16.0 route tombstones, the reasons that `route/post_scan_integrity_requested` and `route/post_scan_integrity` replaced. `reasons.find` returns `None` for them, and `reasons.route` no longer has their symbols. A persisted record that names one decodes as `decoy/unknown_reason_from_future`, with the original identity kept in its context. This ships in registry version `1.30.0`.

### Changed (one degenerate-snapshot rule for validate and run, QA-GATE G-eng, 2026-11-16)

A statistical snapshot with a negative or non-finite weight or count is now refused with `statistical_stats_degenerate` by the sampler, window admission and the compile check alike. Before, the sampler only refused a total of zero or less, so a snapshot with one negative weight and a positive total was sampled at run. The compile check that `decoy validate` runs now applies the same rule, so a snapshot with an empty label set or all-zero counts is refused before the run, with the code the run gives. An inverted datetime range and negative or descending freetext length edges are now refused by the sampler and the compile check too, not only by window admission.

#### Offline declared-column request

`DeclarationRequest.for_validate(config)` reads the header or footer of local file sources only and never opens an `s3` or `gcs` source. Its `remote_sources` property names the sources it skipped so a caller can report them as not checked. `decoy run` keeps using `for_descriptors`, which still refuses a missing declared column before any row.

### Added (faker collision report, Z-E1, 2026-11-16)

A `--post-validate` run now reports, for each deterministic `faker` column that is not `unique` and has no `when:`, how many distinct source values merged into shared masked values. The warning code is `cardinality_collisions` (`warning/cardinality_collisions`). Its detail holds `table`, `source_distinct`, `output_distinct`, `distinct_lost` and `pool_size`: names and counts only. `decoy_engine.generation.pool.effective_pool_size` is a new public name.

`docs/strategies.md` and `docs/security/token-vault.md` no longer say deterministic identifier and pool strategies map distinct source values to distinct masked values. Deterministic `faker` is a keyed many-to-one pick. Only `fpe` is one-to-one, and an untruncated `hash` or `tokenize` is collision-resistant, not collision-free.

### Added (runtime lock envelope, 78-E1, 2026-11-16)

`decoy_engine.support` adds `build_runtime_lock()`, `RuntimeLock`, `read_runtime_lock()`, `compare_runtime_locks()` and `LockDifference`. A `lock/v1` document records the engine, NumPy, pandas, PyArrow, Python, seed protocol, time zone, compatibility phase, Faker version, a provider registry digest, a digest of the shipped data files, the versions of the engine's other base dependencies and an optional `key_version` label. It holds no key, no key check value, no path and no host name. The reader refuses an unknown tag, a missing field and a wrong type, and ignores a field added under `lock/v1`. `compare_runtime_locks` names each field that differs.

`decoy_engine.keyprovider.is_key_version_label()` is the one check of the `key_version` label rule. The resume store records and the lock both use it. A bad label given to the lock raises `MaskSecretError` with the new reason `runtime/key_version_invalid`.

### Added (per-model NER hit rates and the md wheel, SCAN-ML-MD M-1, 2026-11-16)

The NER hit threshold is now per model (`NER_MIN_RATES`): en_core_web_sm keeps 0.211 and en_core_web_md gets 0.122, measured by the same rule over the calibration corpus plus a committed clinical-vocabulary negative corpus (Synthea drug, vaccine, lab, procedure, condition and device terms, pinned by digest). `NerRate` carries its threshold. `NER_MODEL_WHEELS` pins the en_core_web_md 3.8.0 wheel, and the ner-gate CI job installs every pinned wheel. The default NER model is unchanged. `load_detectors` refuses an installed NER model that has no calibrated rate with `provider/ner_model_uncalibrated`, before any row is read.

### Changed (datetime snapshot buckets read through one decoder, fit E0, 2026-11-16)

A distribution snapshot may now store a datetime column as year ranges, `distribution-snapshot/v2` entries `{start_year, end_year, count}`, so a run of sparse years folds into one bucket. Every reader (spec loading, window admission, the sampler and both fidelity scorers) goes through `decoy_engine.contracts.distribution_snapshot`, which also reads the existing v1 `{year, count}` entries unchanged. No writer emits v2 yet, and v1 scores do not move. A malformed, inverted, overlapping or out-of-range bucket list is refused with a fixed-text error that quotes no snapshot value.

### Changed (the distribution behavior table moves to contracts, 24e E0, 2026-11-16)

The table that maps each strategy to its distribution behavior moved from the private module `execution/_distribution_behavior.py` to `decoy_engine.contracts.distribution_behavior`, so the plan layer reads it without importing `execution`. The labels and `distribution_behavior_for` are unchanged, and no output or manifest byte moves. The type alias of the labels is private (`_DistributionBehavior`).

### Changed (unkeyed date_shift is refused and the MD5 path is gone, row 24zb, 2026-11-16)

An unkeyed `date_shift` already stopped with `keyed_strategy_requires_secret` before any source read. That behavior is now pinned on every run route, and the dead code that held the reversible MD5 offset is deleted: `decoy_engine.transforms.date_shift.DateShiftStrategy` and its private helpers `_parse_date`, `_shift_for_value_md5` and `_shift_for_value_keyed` are removed. None of them was exported from `decoy_engine` or `decoy_engine.transforms`. `_detect_format` and `_COMMON_FORMATS` stay. Keyed `date_shift` output does not change.

`keyed_columns_for_config` and `secret_requirements_for_config` now classify the mask `columns` of a raw table dict that also holds `generate_columns`. Before, they skipped such a dict. A validated config cannot have both kinds, so schema-valid input gives the same result.

A source-hygiene sentry now fails on any MD5 call or `noqa: S324` waiver in `src/decoy_engine`, and a keyed-strategy sentry fails when a handler that reads `mask_key` is classified unkeyed or a `StrategyContext` is built without `require_mask_key`. The `mask.date_shift` draw-site entry now names the live handler (metadata only; no output changes).

### Changed (generate-only relationship edges need no namespace, DI-CLOSE E1, 2026-11-16)

A relationship whose parent and child tables are both generate tables no longer needs a `namespace`. The engine derives a private label for the edge, so `compile_plan`, the capacity estimate and `run_pipeline` accept it, and the generated rows are the same as without the `relationships:` block. Edges with a mask table on either side still need a namespace and are refused with `namespace_missing`. A config with relationships runs on the full-frame route. `docs/recipes.md` and `docs/strategies.md` no longer tell users to write a top-level `mode: generate` key.

### Added (scan baseline evidence member and the on_drift check surface, SCAN-CHECKS B-1 and D-1, 2026-11-16)

The `cli-local-1` evidence payload takes an optional `scan_baseline` member (path, fingerprint, method, size) so a run can record the hash of the baseline its pipeline points at. A manifest without it is unchanged, and a default export withholds its path like other machine paths. `scan_baseline` takes an optional `on_drift: warn | fail`. When set it is part of the plan hash; `path` and `schema` still are not. The run result gains the check id `scan_drift`, and `build_run_result` takes `pre_checks`, checks the caller ran before the engine did. A blocking pre-check that failed makes the status `findings`. `Check` and `CheckCounts` are exported from `decoy_engine.run_result`. New reasons: `pre_scan/drift_detected`, `pre_scan/drift_blocked` and `warning/scan_baseline_missing`. A 0.27 reader refuses the new payload member and the config key, so the CLI writes them only after it pins this engine. A tolerant `RunResultRead` from 0.27 reads the new check id as a plain token.

### Added (vault commit and durable adopt, F22 b1, 2026-11-16)

`VaultWriter.publish(out)` writes the vault and returns a `VaultCommit(sha256, size, entry_count, adopted)` that only the vault module can issue, after the leaf and its whole directory chain were fsynced. `VaultWriter.write` now fsyncs that chain too. `OutputDir` gains `adopt_file(limit=)`: it opens the file leaf read-only without following a link, reads at most `limit` bytes (`LeafTooLarge` beyond), fsyncs the same descriptor and then the chain, and only then returns the bytes. `publication._vault_order` adds `adopt_vault`, `same_rows` and `BytesHandle`: an existing vault is adopted only when it opens under the writer's key to the same rows; `adopt_vault` returns `None` for a conflict (the caller refuses with `publication_vault_conflict`) and raises `VaultError` `vault_commit_failed` with fixed text when the leaf cannot be made durable. A directory fsync reported as unsupported (`EINVAL`, `EBADF`, `ENOTSUP`) no longer fails a chain walk. `iter_vault_columns` and `collect_vault_entries` moved to `decoy_engine.internal.vault_entries` and stay importable from `decoy_engine.vault`.

### Changed (the no-sink collector opens its scratch arena on the first spill, RUN-STREAM E5b, 2026-11-16)

A lazy source with no sink now creates the private scratch directory only when a held-back chunk first spills. A run that never spills makes no directory, and no longer fails on a Windows host, where the scratch arena is unavailable. A run that must spill on Windows still fails, at the first spill.

## [0.27.0] - 2026-11-16

### Breaking for consumers

- `run_pipeline_isolated` with an `output_dir` now binds a unit holding `_decoy_publication.json` (lock file `.<leaf>.decoy-lock` beside it), returns `already_committed` for a retry of the same result instead of failing, refuses a stage holding anything the child did not name, and reports a failed publication with the receipt's code (`publication_target_occupied` for a target holding something else) instead of `publication_failed`; the isolated `atomic_commit`, `stage_tables` and `sibling_staging_dir` helpers are removed
- every directory the engine's reference sink publishes now holds `_decoy_publication.json`, its parent holds `.<leaf>.decoy-lock`, and a commit onto a target holding another result raises `PublicationRefused` instead of `OSError`
- `joint_mask` output changes for null `key_by` values and for `mode: gen`, and `apply_joint_mask` takes a required `table` keyword
- `ScratchArena.open(under=...)` is removed with no alias; call `ScratchArena.fresh(under=...)`
- `decoy_engine.verification.postmask.post_scan_verdict` no longer takes `ner_blocked`; pass the run's `ner_findings` mode (`warn` or `fail`, default `warn`) instead, and expect the new reason code `post_scan/ner_blocked` for a blocking model finding
- `run_pipeline_isolated` no longer writes `row_errors.json` into `output_dir`; read row errors from `IsolatedRunResult.row_errors`
- the post-scan report is emitted as `post-scan-integrity/v3` (it was `post-scan-integrity/v2`) and allows `match_rate: null` for a classifier finding; a reader that checks the tag must accept v3, and the engine's own verdict reader still accepts v2 and v3

### Changed (isolated route publishes through publish_unit, F22 c2, 2026-11-12)

`run_pipeline_isolated` publishes `output_dir` through `publish_unit` in both modes and returns the receipt on `IsolatedRunResult.publication_receipt`; it takes `request=PublicationRequest(...)` (keyword) so a retry keeps its `operation_id`, and refuses a request carrying a vault. The isolated child stages owner-only Parquet files into a `publication` stage the parent opened beside `output_dir`, through the reference sink's write half (`StagedParquetWriter`): no descriptor, lock file or rename in the child, and its row errors travel in the result envelope. The parent admits exactly the tables the envelope names, each a regular file, refuses a child-written descriptor, an extra file, a directory, a link or a missing table with nothing bound, makes each admitted file `0600` and the stage `0700`, and lets `publish_unit` measure sizes, digests and row counts itself. The in-process fallback stages into its own `publication` stage and binds it the same way. A publication that does not commit is a `crashed` result whose `error` is `publication <outcome>: <code>` (plus the errno name) and whose F29 reason is the receipt's code. Payload source copies and the result envelope are written owner-only from creation, so the route works under a umask that strips owner bits. The unused `CommitError` class stays registered with the reason adapter.

Behaviour changes on the isolated route: a target that already holds something else is refused with the pending reason `decoy.publication_target_occupied` (it was `decoy.publication_failed`); a publication that ends `commit_uncertain` is a `crashed` result that carries the receipt and an `unknown` publication state; `row_errors.json` is no longer written into `output_dir` when a run has row errors, because row errors now reach the caller only on `IsolatedRunResult.row_errors`; the lock file `.<staging>.decoy-lock` that the isolated child left beside `output_dir` since the sink began publishing is gone.

### Changed (no-sink lazy input reaches the collector, RUN-STREAM E5a, 2026-11-15)

A lazy source with no sink now runs the auto-chunk lane through `run_pipeline` and returns one resident output. `run_pipeline` keeps a routed lazy table lazy when its output stays resident only because no sink was supplied. The auto-chunk lane reads it in batches and returns the masked table in `ExecutionResult.outputs`, where the table used to be read whole first. Runs with validators, quarantine, a fidelity report, post-validation or declared casting still read the source whole, as before. On that lane, a table whose column types resolve only after more than one row group spills its held-back chunks into a private engine scratch directory, removed on every exit. `chunked_dispatcher_enabled=False` does not move this lane to the legacy masker, as on today's lazy sink lane.

### Added (resume records and plan, F23 E2, 2026-11-16)

`decoy_engine.delivery.resume` gains the two persisted records of a resume store and the keep or rerun decision. `RunRecord` (`decoy-resume-run/v1`, written once before any table) holds the run, invocation and operation ids, the route, the `RunFingerprint` and the chunked tables in order. `TableRecord` (`decoy-resume-table/v1`, written after a table's file is placed) holds the table's index and digests, the measured `Artifact`, `source_sha256` and the fingerprint digest. Both are canonical JSON, read by a strict reader (exact tag, every field, no unknown field, exact types, `re.fullmatch` shapes, relative paths, at most 64 KiB); a refusal is a `ValueError` naming a closed check token, `resume_record_refused:<check>`. `plan_resume` takes the stored record, the current fingerprint and table entries and one `TableCheck` per table, and returns a `ResumePlan` (`keep`, `rerun`, `warnings`) or raises `ResumeRefusedError` with `resume_fingerprint_changed` (naming the field, `tables` or `bindings`) or `resume_source_changed`. A kept table whose file no longer verifies is rerun with a `resume_checkpoint_invalid` warning. Nothing calls them yet. Also an internal move: the strict reader specs of the publication descriptor now live in `decoy_engine._canonical._strict_spec`, with no change to the descriptor format or its refusals.

### Added (frozen-surface map and schema snapshots, REL-GATE RG-F1, 2026-11-15)

`docs/frozen-surfaces.md` lists each surface that freezes at the D-4 engine release CLI 1.0.0 pins, with the code that owns it and the test that pins it; a sentry fails when a contract 3.1 tag or a public name has no row. The JSON schemas of `PipelineConfig` and `RunResult`, without their descriptions, are committed under `tests/snapshots/frozen_schemas/` and checked by `scripts/release/frozen_schemas.py --check`, which prints a file name and a JSON pointer, never a value. The compatibility pre-flight reads its frozen paths from that map, so it covers every owning path the map lists.

### Changed (reference sink commits through publish_unit, F22 c1b, 2026-11-12)

`ParquetTransactionalSink.commit()` now publishes through `publish_unit`: the staged tables are measured, judged under the destination lock and bound with one durable rename, with the `decoy-publication/v1` descriptor `_decoy_publication.json` inside the unit and the lock file `.<leaf>.decoy-lock` beside it. `commit()` returns a `CommitReceipt` (also on `sink.receipt`) for `published` and for `already_committed`, which a retry of the same result now gets instead of `OSError` 39; a target holding another result raises `PublicationRefused` (`publication_target_occupied`, or `publication_operation_conflict` for the same `operation_id`) and is never replaced; a failed rename raises `PublicationFailed`; a bound unit whose chain fsync failed raises `CommitUncertain`. Unit files are `0600` and directories `0700`. The sink takes `request=PublicationRequest(...)` (keyword) so a retry keeps its `operation_id`, refuses a request carrying a vault, and gains `reconcile()`, which seals an uncertain sink once its own result is bound and fsynced to the anchor. An empty commit binds a unit holding only the descriptor. The sink's F29 evidence follows its state (sealed `published`, uncertain `unknown`, refused, failed and aborted `not_published`). `ExecutionResult` and `GenerationResult` gain `publication_receipt`, set by `run_sequential`, `run_fk_out_of_core`, the full-frame streamed and mixed routes of `run_pipeline`, and streamed generation.

### Added (model hits in the pre-scan, SCAN-ML M3a, 2026-11-16)

`scan_sources` takes a keyword `pre_scan` (a `PreScanConfig`). With `classifier` or `ner` in its
`detectors`, the scan loads those models strictly before the first table and records one
`ModelHit` per column and detector in `TableScan.model_hits`. The classifier reads a 60-row
subsample per column and a `high` or `review` band is a hit. NER scores free-text columns only and a
hit carries a rate bucket (`<10%`, `10-50%`, `>=50%`). `ScanSet.detectors` lists each source that
ran with its model id and version, and `scan-set/v1` gains `detectors` and a per-field `model_hits`,
both additive: a record written earlier still validates and reads back with empty lists. The scan
logs `pre_scan.detectors` and one `pre_scan.models` line per table on `decoy_engine.detectors`,
counts only. The starter config ignores model hits until the suggestions land in a later slice.
`pre_scan=None`, the default, runs the regex detectors as before.

### Added (resident fallback and compiled-run evidence, RUN-STREAM E5, 2026-11-15)

`run_pipeline` takes a keyword `resident_fallback` (default `False`). With `True` on a plain `auto` run, it reads whole, before routing, each caller `LazySource` it cannot keep lazy: vault runs, declared-casting tables, relationship jobs without a bounded route, and transform-bearing mask tables when the post-scan gate applies. `RouteSummary.native_executed` is true only when a column ran a compiled backend from the operator registry; an idle kernel or a Python-planned column reports false. The auto-chunk lane now collects a lazy source with no sink into one resident output.

### Added (scratch native boundary, F25 S1b, 2026-11-12)

`decoy_engine.fileaccess` exports `scratch_native(fn, *args, **kwargs)` and `scratch_native_iter(batches)`. `scratch_native` runs one DuckDB or pyarrow call on engine scratch and, under every policy, the ambient one included, turns a library failure into `FileAccessReadError("engine.scratch")` with no library text, cause or context. Memory failures and resource-errno `OSError`s keep their class, rebuilt without text that could carry a path or cell value where needed, and a file-access denial passes unchanged. `scratch_native_iter` applies the same mapping to each pull of a native batch iterator. No engine route calls either yet.

### Changed (declared staging hands one scratch arena to the route, F25 S2a-1, 2026-11-12)

A declared out-of-core job stages its typed copies into one scratch arena (a private child of the caller's `temp_dir`, ambient policy only, or in the system temp directory) and hands that arena to the route, so the copy and the route's spill sit in one root and count against one `temp_disk_budget_bytes`, under a strict file-access policy too. Each typed copy is created 0600 by the arena. The arena is removed when the job ends. The internal staging writer `stage_typed_sources` takes the arena or, for the subset stage until it moves onto the arena, a directory as before. The internal helper `scratch_root` is removed; `engine_scratch_root` stays with the subset stage as its only caller.

### Changed (out-of-core scratch root on the arena, F25 S2a-1, 2026-11-12)

`run_fk_out_of_core(temp_dir=...)` now runs in a fresh private (0700) scratch arena made inside the caller's directory, ambient policy only as before, and removes that arena when the run ends. The caller's directory keeps its own mode: it is no longer tightened to 0700, and one that already holds other files is no longer refused. A missing `temp_dir` is still created 0700. With no `temp_dir` the run opens its arena in the system temp directory. A symlinked `temp_dir` is followed, as the arena's own base open does.

### Changed (out-of-core scratch subtrees made through the arena, F25 S2a-1a, 2026-11-12)

The out-of-core route now makes its per-table relation, multi-parent merge, join and per-edge join directories as children of its scratch arena (0700 under any umask, read back before use), instead of leaving each callee to create them by path. Output bytes and scratch modes are unchanged; each table's join and merge directories now exist from the start of its pass, empty when unused. Callees not yet on the arena still receive these directories as paths.

### Changed (scratch reader issued by the arena, F25 S2a-1b-i, 2026-11-12)

The reader that serves engine scratch files (`ScratchAccess`) now lives with the scratch arena and is issued only by `ScratchArena.reader()`, on a descriptor of its own. Declared staging reads its typed copies through the arena's reader. The arena's transitional path adoption now accepts a path at or below a live issued root under every file access policy, as `open_protected_dir` does; any other path still needs the ambient policy. Output bytes are unchanged.

### Changed (out-of-core key stager on the scratch arena, F25 S2a-1b-ii, 2026-11-12)

The out-of-core masked-key stager now writes its narrow copy through the scratch arena (created 0600 by the arena, read back by component through the arena's reader, no path released), and the internal helper `scratch_access_for` is removed. Callers that still name the staged file by path have its directory adopted by the arena without being owned by it, so the run's own cleanup still removes it. A non-resource Parquet failure while staging now raises the value-free `FileAccessReadError("engine.scratch")`, as other scratch writes do. Output bytes are unchanged.

### Changed (out-of-core DuckDB connections on the scratch arena, F25 S2a-1c-i, 2026-11-12)

`connect_duckdb` now spills into a scratch arena directory: an arena child it is handed, or (transitionally) a path it adopts as one, made 0700 where missing and checked, never chmodded, where it exists. Building the connection goes through the scratch native boundary, so a DuckDB failure while connecting now raises the value-free `FileAccessReadError("engine.scratch")` instead of DuckDB's own error with its text; memory and resource-errno failures keep their class. An existing spill directory that is not owner-only is now refused (`ProtectedDirUnsafe`) instead of being chmodded to 0700. Output bytes are unchanged.

### Changed (ScratchArena.open is now ScratchArena.fresh, F25, 2026-11-15)

`ScratchArena.open(under=...)` is renamed `ScratchArena.fresh(under=...)`. The name `open` collided with the GCS `Blob.open` name the outbound client sentry matches, and an arena is not a GCS client. Behavior is unchanged; there is no alias for the old name (pre-GA hard rename).

### Changed (reference sink state table, F22 c1a, 2026-11-12)

`ParquetTransactionalSink` now moves every call through one state table (`decoy_engine.publication._sink_state`: open, writing, committing, recovering, sealed, uncertain, refused, failed, aborted), with the transition under one lock and the I/O outside it. After a commit the sink is sealed: a second `commit()` returns at once with no I/O and a `write` is refused with `publication_attempt_sealed` (it used to be accepted into a new stage whose commit then failed). A call that arrives while another is in flight is refused busy (`publication_write_in_progress`, `publication_commit_in_progress`); an `abort()` that arrives in flight is applied when that call ends. After a failed write or commit every call but `abort()` is refused, and after an abort every call is (`publication_attempt_aborted`). The write half is split out as `StagedParquetWriter`, which only stages Parquet files. The commit still publishes with the plain rename; the published output is unchanged.

### Added (model findings in the post-scan, SCAN-ML M4, 2026-11-12)

The post-scan runs the classifier and spaCy NER detectors a pipeline names in
`post_scan.detectors`, after the regex detectors, over every output table. `run_post_mask` takes a
keyword `detectors`; without it the post-scan runs the regex detectors only, as before.
`run_pipeline` loads the requested models strictly at run start, so a model that cannot run
refuses the run before any row is masked. A model finding names its `source`, the `model` that
ran and a rate (NER) or a band (classifier), never a value; its severity comes from one table by
the column's configured strategy, and classifier findings are never above `warning`. NER scores
free-text columns only. Each model pass runs in its own `try`: a coded engine error propagates
unchanged, and any other exception adds one `error` finding and keeps the regex findings.
`post_scan.dismissed` entries lower the exact `warning` they name to `info`; a stale one is counted
in the `post_scan.models` log line. Under
`post_scan.ner_findings: fail` an NER warning becomes `fail` (`promoted`), and an NER `fail` or
`error` makes `run_pipeline` raise `PostScanBlockedError`, now exported from `decoy_engine`, before
it returns, so no output is published. The post-scan gate decides that block with the run's mode,
and a deferred gate, whose column suite is otherwise report-only, still raises it and drops the run's quarantine file. `post_scan_verdict` takes the `ner_findings` mode in place
of `ner_blocked`: a model finding blocks only through new reason code `post_scan/ner_blocked`,
which ranks after every other code, and a classifier finding never blocks. The report gains
`detectors`, `tables_checked` and `config_sha256`; the tag is `post-scan-integrity/v3`. The post-scan report is now `post-scan-integrity/v3`: v3 allows `match_rate: null` for a classifier finding, whose band is in its own field, and readers of v2 are unaffected (the engine's verdict reader accepts both).
The regex-only hook, `run_post_mask` with `detectors=None`, now honours `post_scan.dismissed`: a
matching regex `warning` is reported as `info` with `dismissed: true`.

### Added (publish_unit judge and bind, F22 a3, 2026-11-12)

`decoy_engine.publication.publish_unit(out, txn, request, tables=[...])` binds an `immutable_directory/v1` output unit under the destination lock: it reads the bound `_decoy_publication.json`, measures the staged Parquet tables itself (size, SHA-256, footer row count), judges, and only then writes the descriptor and publishes the `publication` stage durably. The same result already bound gives `already_committed` after the unit tree and its directory chain are fsynced; the same `operation_id` with a different result gives `operation_conflict`; a different result, files without a descriptor, or an unreadable, oversized or malformed descriptor is refused with `publication_target_occupied`, and the bound unit is never replaced or merged into. `publish_tables(out, {name: table}, request)` is the resident entry. Every exit is a value-free `CommitReceipt`; `raise_for_outcome` turns a receipt into `PublicationRefused`, `PublicationFailed` or `CommitUncertain`. Thirteen reasons in the `decoy` namespace, all pending release: `decoy/publication_attempt_aborted`, `decoy/publication_attempt_sealed`, `decoy/publication_commit_in_progress`, `decoy/publication_commit_not_visible`, `decoy/publication_commit_uncertain`, `decoy/publication_lock_timeout`, `decoy/publication_lock_unavailable`, `decoy/publication_operation_conflict`, `decoy/publication_recovery_in_progress`, `decoy/publication_target_occupied`, `decoy/publication_vault_conflict`, `decoy/publication_vault_mismatch`, `decoy/publication_write_in_progress`. `CommitUncertain`, `LockUnavailable`, `LockTimeout` and `LeafTooLarge` now map to registered reasons. A request carrying a vault is not accepted yet.

### Added (publication descriptor and receipt types, F22 a2, 2026-11-12)

New package `decoy_engine.publication` with the `decoy-publication/v1` descriptor (`_decoy_publication.json`): canonical JSON in the engine's one canonical form, `canonical_json_bytes` (sorted keys, fixed separators, UTF-8 text as-is) holding `schema`, `unit` (`immutable_directory/v1`), `operation_id`, `result_id`, the sorted artifacts (`path`, `role`, `rows`, `sha256`, `size`), the vault (`null` or `sha256`, `size`, `entry_count`) and `engine_version`. `result_id` is a domain-separated SHA-256 of the canonical artifact list only. One field declaration drives the writer (`build_descriptor`, `encode_descriptor`) and the strict reader (`decode_descriptor`), which refuses a missing or unknown schema, missing or unknown fields, any non-exact JSON type (a `bool` is never a count), negative or oversized counts, unknown tokens, any digest or `operation_id` that does not `re.fullmatch` its shape (a trailing newline included), duplicate keys, non-finite numbers, absolute or `..` paths, unsorted artifacts, a `result_id` that does not recompute, non-canonical bytes and anything over 1 MiB, with a `ValueError` naming a closed check token only. Also `PublicationRequest`, `CommitReceipt`, `ArtifactSummary` and `VaultBinding`, each shape-checked when built. Nothing calls them yet; publishing with the descriptor arrives in a later slice.

The descriptor bytes and the `result_id` input use `decoy_engine._canonical.canonical_json_bytes`, the one canonical JSON owner (D3), instead of an ASCII-escaped form, so a non-ASCII artifact path is written as UTF-8; an artifact path with no UTF-8 form (an undecodable filename byte) is refused as `not_canonical`.

### Added (durable directory publish, destination lock and member reads, F22 a1b, 2026-11-11)

`fileaccess` gains the `publication` stage label. On Linux and macOS, on both the ambient and strict policies, a `publication` directory stage keeps its pending name `._decoy_publication_pending_<token>` for its life, its files are 0600 (owner bits restored when the umask stripped them), and `publish()` is durable: every staged file and directory is fsynced deepest first, the stage is renamed onto the leaf, then the parent (the commit point) and each directory above it are fsynced up to and including the anchor (the strict capability root; on the ambient policy the mount boundary). A failure before the rename raises with the errno only and keeps the stage for `abort()`; a failure after it raises the new `CommitUncertain` with the leaf bound and kept. On the ambient policy an unreadable directory above the ones this attempt created ends the walk only when another uid owns it. `OutputDir` gains `lock(timeout_s)` (`flock` on `.<leaf>.decoy-lock` beside the leaf, never unlinked; `LockTimeout`, or `LockUnavailable` with no lock-free fallback), `read_member(component, limit=)` (bounded, `None` when absent, `LeafTooLarge` over the limit) and `sync_chain()`. The new errors carry an errno name only, with no cause or context, and map to three new `decoy` reasons, all pending release: `decoy/publication_commit_uncertain`, `decoy/publication_lock_timeout` and `decoy/publication_lock_unavailable`; `LeafTooLarge` maps to `decoy.publication_failed`. A publication destination leaf is at most 243 bytes (255 less the lock name's 12), so its lock name fits one component: `lock()` and `begin(..., label="publication")` deny a longer leaf with `FileAccessDenied` before any I/O, on both policies. A strict `begin` that cannot make its stage directory closes every descriptor it opened, and the ambient `sync_chain()` mount-boundary probe keeps only its errno. Other labels and Windows are unchanged.

### Changed (one seed form for joint_mask streams and composite specs, DUP-FREEZE-E2, 2026-11-14)

- Breaking, pre-GA: the two seeded `joint_mask` streams no longer start from the first 8 bytes of the job seed. The null-key fallback of mask mode and the whole of gen mode now derive their NumPy seed from `derive(job_seed, namespace, source)`, where the source is a label, then the length-prefixed table name, reference name and `\x1f`-joined target columns. Before, every `joint_mask` group of a run, in every table, walked one stream and picked the same reference row index, so two groups with disjoint columns on one reference were coupled row for row. Rows that use a non-null `key_by` value are byte-identical to before (the keyed path is unchanged). Output moves for rows with a null `key_by` and for every row of a `mode: gen` group. `apply_joint_mask` takes a required keyword-only `table`, which the strategy handler fills from the context table; an empty name is a `ValueError`, since it would put every group on one stream. `joint_mask` stays off the chunked and out-of-core routes (it is declined with `out_of_core_cross_row_strategy_unsupported`), so gen mode has one route.
- `decoy_engine.determinism` gains `seed_bytes_to_int`, `resolve_seed` and `fresh_seed` (`determinism/_seeds.py`). `seed_bytes_to_int` takes exactly 8 bytes and is the one conversion from seed bytes to a NumPy seed integer; it replaces the private copy in the pool sampler and a `ValueError` (no seed text) replaces that copy's `GenerationError` for a wrong width.
- A composite generator resolves its seed once per call. `generate_bundle` and `build_pool` of `composite_address`, `composite_city_state_zip`, `composite_custom`, `composite_name_email`, `composite_person` and `composite_provider` run `resolve_seed(spec.seed)` first and pass that spec to every draw, so the street pool, the bundle build, `BundlePool.seed` and the sample of one call share one seed. A spec with no seed gets one fresh 8-byte seed per call instead of an all-zero seed for the pools and a separate `os.urandom(8)` for the sample. A spec that carries an 8-byte job seed or the 32-byte deterministic mask key is byte-identical to before. Each composite caches its pools by the seed they were built with, so a second call on one instance with a different seed equals a fresh instance.
- The native mirror `CompositeBuildPoolProvider.generator` needs an 8-byte seed and no longer maps a missing seed to zeros.
- Draw-site catalogue: `mask.joint_mask_null_fallback` and `mask.joint_mask_gen_row` join `mask.joint_mask_keyed_row`, each with one provider that reproduces the source bytes. `gen.composite_build_pool` names `resolve_seed(spec.seed)` in its seed text. `SEED_PROTOCOL_VERSION` and every `derive` input layout are unchanged; the two new sources are new inputs to `derive`.

### Added (lazy source builder, RUN-STREAM-E4, 2026-11-15)

`decoy_engine.profile.build_lazy_source(table, descriptor)` returns the lazy backend for a local source: `LazySource` for Parquet, `CsvLazySource` for CSV, `FixedWidthLazySource` for fixed-width. It returns `None` for a compressed CSV, a cloud source and an unknown format, so a caller keeps its resident read. Building opens no data row and names `sources.<table>.path` in a refusal. The resident source builder now reads the same one format table, so a new format is added in one place.

### Added (lazy fixed-width source, SAMPLE-SE3b, 2026-11-14)

`decoy_engine.profile.FixedWidthLazySource` reads a fixed-width file as bounded Arrow batches behind the `LazySource` surface, through the one fixed-width record parser. The schema comes from the layout, the row count is one framing pass, and a file that changes between the count and the read is refused with `runtime.lazy_source_changed`. Nothing in the run path uses it yet; it is the fixed-width backend for the stream route.

### Changed

- The README install section now says the engine ships inside the `decoy` CLI bundle and that a public `decoy-engine` package comes later; it no longer offers `pip install decoy-engine`. A test pins the wording.

## [0.26.0] - 2026-11-14

### Breaking for consumers

- a config where two declared tables share one target destination now refuses (`config/target_shared_destination`); give each table its own target. `config.target_identity` is removed in favour of `config.duplicate_target_groups`.

### Changed (one destination per table, DUP-DEST-E1, 2026-11-14)

`PipelineConfig` validation refuses (`config/target_shared_destination`) two declared tables whose targets write to one destination, so the second write can no longer replace the first. File paths compare after normalization unless they contain `..`, S3 targets by endpoint, bucket and key, GCS targets by bucket and object. Targets whose key names no declared table are ignored. `decoy_engine.config.duplicate_target_groups` is the one grouping function.

### Changed (one fixed-width parser, SAMPLE-SE3a, 2026-11-14)

Every fixed-width read (profiling, sampling, the full read and the row count) now goes through one record parser, `profile._fixed_width_reader.iter_fixed_width_records`, which is also the one place the file is opened. A failing record is reported with the same value-free parse error on every path. `row_count` for a fixed-width source is a framing pass: it checks UTF-8, short and overlong records but does not cast values, so a bad value no longer fails the count. A missing file or a directory is reported before the layout is validated. A sentry keeps other modules from parsing fixed-width records on their own.

## [0.25.0] - 2026-11-14

### Breaking for consumers

- a namespace beginning `decoy-set-namespace-` on a column or a relationship now refuses (`config/namespace_placeholder_unset`); no shipped config uses the prefix.
- a table masked through `source_loader` with strategies under `tables:` and no `sources:` entry now refuses (`config/loader_table_undeclared`) instead of returning the loader's rows unmasked.
- environment flags read one accepted set (`1`, `true`, `yes`, `on`, `0`, `false`, `no`, `off`); an unknown `DECOY_PACK_REQUIRE_SIGNATURE` raises `EnvFlagError` instead of `ModelPackLoadError`, and the custom provider folder variable `CUSTOM_PROVIDERS_DIR` is now `DECOY_CUSTOM_PROVIDERS_DIR`.
- a config holding a YAML date or timestamp, NaN, Infinity or an unpaired surrogate is now refused at plan compile (`plan/config_value_not_json`); quote the value or remove it.
- every digest, HMAC and signature input is built by one canonical writer, so `pipeline_config_hash`, the phase envelope bytes, the pinned-plan fingerprint, the model pack signature scope, `profile_hash`, `PinnedEnvelope.digest`, the reproducibility `config_digest` (non-ASCII content), the physical-input identity hash and the subset request fingerprint change; a pinned plan or resume fingerprint from an older engine is refused with its existing mismatch code and must be rebuilt, and a model pack signed over non-ASCII manifest text must be signed again.
- with `post_scan.integrity: true`, a sink the gate cannot read back (anything but the engine's own Parquet sink) now refuses the run before any sink is written (`runtime/post_scan_integrity_sink_unreadable`).

### Added (starter_config builder, SCAN-MULTI S3-engine.2, 2026-11-14)

`profiling.starter_config(scan, *, baseline_path, targets, seed, relationships)` turns a `ScanSet` into one starter pipeline config (`StarterConfig`: `config`, REVIEW `notes`, `suggestions`, `relationship_template`). Every column gets an entry, and a column no detector flagged is redacted with a note. Declared relationships are copied unchanged and never inferred. Their key columns hash under one shared namespace, or under the reserved `decoy-set-namespace-<n>` placeholder when none is declared, which `PipelineConfig` refuses until the user sets a real one. Cloud sources write to a local `masked/` folder with a note.

`contracts.strategy_requirements` now holds the strategy requirement table (`StrategyRequirement`, `REQUIREMENTS_BY_STRATEGY`, `requirements_for`, `requirement_applies`); `plan.checks` re-exports the same names. `config.relationship_shape_error` is the shared shape check for a declared relationship (unknown table, key column count, missing key column). `starter_config` refuses two tables that would write one target path, and an empty explicit target.

`config.target_identity` is the one definition of "same destination" (normalized file path, S3 bucket and key, GCS bucket and object). `starter_config` compares it, so two equal cloud targets or `out/a.csv` and `out/./a.csv` are refused.

### Changed (regex integrity streams, only a model ask stays resident, POSTSCAN-PS12, 2026-11-14)

`post_scan.integrity: true` with regex detectors no longer keeps a run on the resident route. It takes the sequential, out-of-core, chunked and unified-slice routes when they are eligible, and `execution_mode: stream` no longer refuses it. The gate runs the column suite over the staged output before the commit, so a failing finding blocks the run and nothing is published. A `fail` finding withholds the run on every route, as a failed key check does; now it does so also on the streamed routes.

A model detector, or `post_scan.ner_findings: fail`, still needs resident values. Those runs stay resident with the new reason `route/post_scan_models_resident`, and stream mode still refuses them. The reason `route/post_scan_integrity_requested` is retired and points at it.

An explicit integrity check is never run unchecked. With `post_scan.integrity: true`, a sink the gate cannot read back (anything but the engine's own Parquet sink), or a deferred gate while a sink is present, refuses the run before any sink is written or route reads a source, with `runtime/post_scan_integrity_sink_unreadable`. A transform-bearing table on a staged commit refuses before the commit with `runtime/post_scan_integrity_transforms_unsupported`, because its rows no longer line up with the raw source. Integrity with no sink and a deferred gate still runs report-only. Declared keys without integrity keep deferring on such a sink, and the result carries `quality_metrics["post_scan_gate_deferred"]`.

Sink runs with relationships were held back while the staged gate, the tee and this change landed; with this change every route is gated and the `POSTSCAN-STREAM` hold ends.

### Added (detector descriptors, starter decision and scan_baseline, SCAN-MULTI S3-engine.1, 2026-11-14)

`profiling.recommendations.DETECTOR_DESCRIPTORS` holds one descriptor per detector id with the platform default and the starter choice `decoy scan` writes. `DEFAULT_STRATEGY_BY_DETECTOR` is now derived from it and its content is unchanged. `profiling._starter_inference.infer_starter_strategy` is the CLI's `_infer_strategy_for_column` at 8fba6af, ported as it was (the review copy was renamed: the retired product word became "The scan"; the decisions are ported exactly), including its read of `confidence_bucket` (a field `DetectorMatch` does not carry; it names it `confidence`) and its strict 0.1 ambiguity window. A parity fixture and its capture script sit in `tests/fixtures/scan_multi/`.

`PipelineConfig` gains the optional `scan_baseline: {path, schema}` block. `schema` is the closed tag `scan-set/v1`; unset it stays out of dumps and hashes.

The prefix `decoy-set-namespace-` is reserved for the placeholder a starter pipeline writes where a declared relationship names no namespace. `ColumnConfig.namespace` and `RelationshipConfig.namespace` refuse it with the new reason `config/namespace_placeholder_unset`, which names the field location and never the value.

### Changed (loader and transformed tables are checked on the sequential route, POSTSCAN-PS11, 2026-11-14)

A sequential run whose tables come from a `source_loader`, or whose lazy tables declare transforms, now gets the blocking key check instead of the report-only deferral. The gate wraps the route's own loader and copies each key table's key and declared-cast columns, as the route read them (after transforms), into scratch Parquet. The baseline is read from that copy, so the loader is still called once per table and a table filtered or reshaped by its transforms is compared after the transforms. A key the run breaks blocks and commits nothing. The scratch copy is removed when the run ends.

Loader and transform-bearing runs on the full-frame, out-of-core and mixed routes keep the deferral, and their result still carries `quality_metrics["post_scan_gate_deferred"]`.

### Changed (staged sink read back before commit, POSTSCAN-PS10, 2026-11-14)

A run that streams its tables into a `ParquetTransactionalSink` (the sequential, out-of-core and mixed routes, and the streamed full-frame lane) is now judged from the staged Parquet files before anything is published. A blocking key verdict commits nothing and removes the stage. The gate reads each staged table one row group at a time and re-reads lazy inputs in batches under the footer snapshot taken at bind time, so a source changed in between refuses with `runtime.lazy_source_changed`. Declared casting on a bounded route no longer defers the gate: the baseline re-read applies the run's own cast.

`ParquetTransactionalSink.staged_tables()` returns each staged table with an opener for a new read-only descriptor of its file. A sink class the gate cannot read (a callable adapter or any foreign sink) keeps the route it takes today and delivers through the sink as before. The gate is deferred for that run: the result carries `quality_metrics["post_scan_gate_deferred"]` and the new warning `warning/post_scan_output_unreadable`, and an explicit `sequential` or `out_of_core` request runs rather than being refused. Runs the gate still defers are those with a `source_loader` and lazy tables that declare transforms.

### Fixed (declared table never dropped from the plan, LOADER-SRC, 2026-11-14)

`run_pipeline` with a `source_loader` and a `tables:` entry that has no `sources:` entry profiled the table as nothing, so the plan held no work for it and the raw rows came back as output; only a quality warning noted the undeclared columns. The run now refuses before the loader runs or any data row is read, with `ConfigError`, reason `config/loader_table_undeclared`.

A second guard runs after the plan is built. A supplied mask table that has no plan entry is refused with `config/declared_table_dropped`, so no other path can echo a declared table. Both reasons are new and name only the table.

### Fixed (one canonical JSON owner, DUP-FREEZE-E1, 2026-11-14)

Breaking: every digest, HMAC and signature input is now built by one private package, `decoy_engine._canonical` (`canonical_json_bytes`: sorted keys, compact, UTF-8 text as written, NaN and Infinity refused), instead of ten local `json.dumps` variants. These digests change: `pipeline_config_hash`, the phase envelope bytes, the pinned-plan fingerprint, the model pack signature scope, `profile_hash`, `PinnedEnvelope.digest` and the reproducibility `config_digest` for content with non-ASCII text, and the physical-input identity hash and the subset request fingerprint for every config. A pinned plan or resume fingerprint made on an older engine is refused with its existing mismatch code and must be rebuilt, and a model pack signed over non-ASCII manifest text must be signed again. Record ids, CLI evidence manifest hashes, seeds, pool seeds and generated output do not move: the two seed-feeding fingerprints keep their bytes as `seed_fingerprint_bytes`, frozen under `SEED_PROTOCOL_VERSION`.

A YAML date or timestamp, NaN, Infinity or an unpaired surrogate in a config is now refused at plan compile with the new reason `plan/config_value_not_json`, and NaN, Infinity or an unpaired surrogate in a `subset:` predicate or `keys` list is refused when the subset request is built with `config/config_value_not_json`, with no value in the message. Quote a config value as a string. A naive timestamp in a `subset:` literal stays valid, since a zone-less timestamp column takes no other spelling. A string with an unpaired surrogate in canonical JSON raises `config/canonical_json_invalid_string`. Before, a date raised a bare `TypeError`, NaN compiled, and a surrogate crashed with codec text.

### Changed (one engine flag rule, DUP-FREEZE-E3, 2026-11-14)

Boolean environment flags go through one parser, `decoy_engine.internal.env_flags.env_flag`. It accepts `1`, `true`, `yes`, `on`, `0`, `false`, `no` and `off` in any case, and gives the flag's default for an unset or empty variable. Any other value raises the new public `decoy_engine.errors.EnvFlagError`, code `config/env_flag_invalid`, whose text names the variable and never the value.

`DECOY_ML_DISABLED` used to disable ML only for `1`; it now accepts the full set. An unknown value leaves ML off, and `classifier_status()` reports it down with cause `disabled`. `DECOY_PACK_REQUIRE_SIGNATURE` with an unknown value raises `EnvFlagError` from `ModelPackLoader.load()`; `load_with_fallback()` still returns `None`, and its warning no longer holds the value. The worker marker `DECOY_INSIDE_ISOLATED_WORKER` reads through the same parser. The custom provider folder variable `CUSTOM_PROVIDERS_DIR` is renamed `DECOY_CUSTOM_PROVIDERS_DIR`, with no alias. The new reason is `config/env_flag_invalid`.

`VAULT_SKIP_VERIFY` decodes through the same registry with the Vault spelling set it already used (`t` and `y` count as true, any unknown value is false), so its behavior is unchanged and the adapter's own truth table is gone.

## [0.24.0] - 2026-11-14

### Breaking for consumers

- A generate `formula` now reads a plain `sequence`, an int or float `faker` column and a numeric column with nulls as numbers. Text use (`'ID-' + id`, `id.zfill(5)`, `id[-4:]`, `id == '1'`) is refused at compile; write `str(id)`, or compare with a number. A formula that raises fails the run with `generate_formula_evaluation_failed` instead of writing nulls. A null number reference gives a null result. A column a formula reads keeps its numeric Parquet type unless another reader needs it as text. `x if id else y` is now false for `id` 0.
- a column that leaves out a setting its strategy needs (a namespace for `hash`, `fpe`, `date_shift`, `bucket_perturb`, `categorical`, `tokenize` and `shuffle` with `deterministic: true`, or `provider_config.strategy` and `target` for `nested`) is now refused at validation and compile; add the setting.
- `derived` and `formula` now treat `Decimal('NaN')`, numpy NaN scalars, `pd.NaT`, `numpy.datetime64('NaT')` and `pd.NA` as missing, so a `derived` column that references a null parquet timestamp writes a null cell where it used to write a value such as `0`.
- a vault writer is refused with a sink or a chunked entry, a `TokenVaultWriter` needs `derivation_scope`, tokenize output changes, and an existing vault file is refused instead of overwritten; see the entry.
- with relationships declared, a run whose output gains primary key duplicates or nulls, or foreign key orphans the inputs did not have, now fails with `PostScanBlockedError` and publishes nothing; `decide_execution_route` takes `post_scan_resident` in place of `post_scan_integrity`, and `compute_post_scan_integrity` is removed; see the PS-8 entry.
- a profile's `generated_at` ends `+00:00` instead of `Z`; a stored profile with `Z` still loads.
- `run_pipeline_isolated` and `run_job_with_governor` gain the outcome `blocked`, so a caller that switches on the outcome needs a new case; see the PS-9 entry.

### Changed (isolated runs report a post-scan block as its own outcome, POSTSCAN-PS9, 2026-11-14)

`run_pipeline_isolated` now returns `outcome="blocked"` when the post-scan gate withholds a run, in the child process and on the in-process fallback. Before, the block read as `crashed`. The result keeps the reason (for example `post_scan/foreign_key_orphans_introduced`) and the value-free report in `quality_metrics["post_scan_integrity"]`, has `outputs=None`, and commits nothing to `output_dir`. `IsolatedRunOutcome` gains `blocked`.

`run_job_with_governor` treats `blocked` as terminal. It tries no further route, records no trip, and returns `GovernorResult(outcome="blocked")` with the attempted route in `final_route` and the isolated result in `result`. `GovernorOutcome` gains `blocked`, so a caller that switches on `completed` and `exhausted` needs a third case. An envelope outcome that is not one of the four known strings (a bool, an unknown token) is still classified as a dead child.

### Changed (one generated-at shape and one NER mismatch message, DUP-FREEZE-E4, 2026-11-14)

- `ColumnProfile.generated_at` is now `datetime.now(timezone.utc).isoformat()`, the shape the
  report, quality and post-mask writers already use. A stored profile that carries the older
  `Z` suffix is a plain string field and loads unchanged.
- The out-of-core `text_mask` route and the whole-frame `text_mask` handler call
  `enforce_ner_model_version` instead of raising `ner_model_version_mismatch` inline. Both routes
  now give the helper's text for the same column and versions (the out-of-core text used to be
  shorter and named no column). The code is unchanged.
- Two sentries hold the result: `tests/sentry/profiling/test_generated_at_shape.py` fails a `Z`
  suffix or a naive `datetime.utcnow()` in the source, and
  `tests/sentry/defects/test_ner_mismatch_single_site.py` fails any second raise site of the code.

### Changed (post-scan gate wired into run_pipeline, POSTSCAN-STREAM PS-8, 2026-11-13)

`run_pipeline` now runs the post-scan gate before a run's output becomes visible. When relationships are declared, a primary key that gains duplicates or nulls, or a foreign key that gains orphans the inputs did not have, withholds the run with `PostScanBlockedError`. With `post_scan.integrity: true`, a failing column finding also withholds the run; before this it was only reported. The report lands in `quality_metrics["post_scan_integrity"]` on every run that ran the gate.

The gate blocks wherever it can read the output back: the resident full-frame route (with or without a sink, with lazy inputs re-read in batches), and the sequential, out-of-core and mixed routes when they return resident outputs. Where it cannot yet, the run is checked as before (the column suite, report only, and only under `post_scan.integrity`) and the result carries `quality_metrics["post_scan_gate_deferred"]`, the reason `post_scan/gate_deferred_route`. That covers a bounded route that writes its output to a sink as it goes, inputs supplied by a `source_loader`, and declared casting on a bounded route. No run that succeeded before is refused for this.

A relationship whose parent table is generated treats the orphans its input child rows already carried as inherited, so `preserve` and `warn` runs on generated parents keep passing. Orphans that point at a parent row quarantine removed no longer withhold the run; they are reported as the warning `post_scan/foreign_key_orphans_quarantined`, and any other new orphan still blocks. A null-typed key column (zero rows, or all null) compares with every key type. Parent and child key ends match by the FK join's own key identity: when the ends have one type, or differ only in integer width, string encoding, or the unit (or zone) of zone-aware timestamps and durations, the values compare by type in DuckDB; any other mix (a string against an integer, an integer against a float, a date against a timestamp, timestamp units, decimals, booleans) is mapped to the join's key token first, so the gate counts the orphans the join sees. A run that turns a comparable key into a value the join refuses blocks with `post_scan/key_type_mismatch`; a refusal the input already had is reported and does not block. The gate's key scan uses the run's memory budget share, capped at 512MB and at least 128MB, honours `out_of_core_threads`, and spills to its scratch directory. `decide_execution_route` takes `post_scan_resident` in place of `post_scan_integrity`, and `compute_post_scan_integrity` is removed. A NaN float key counts as a null key, as the join reads it. Durations, zone-aware timestamps and nanosecond times of day compare at their finest unit, so keys one nanosecond apart stay distinct. A run the gate blocks writes no quarantine file: the file waits for the verdict on both the full-frame and sequential routes.

### Changed (generate formula column types, GEN-FORMULA-SEQ, 2026-11-13)

A `formula` that reads a plain `sequence`, a `pyint` or `pyfloat` style faker column or a numeric categorical gets the number, so `round(a / 3)` and `a * 2` give numbers where they gave nulls or repeated text. New plan refusal `plan/generate_formula_number_used_as_text` names the reference and a fix. New run failure `runtime/generate_formula_evaluation_failed` names the table, column, row index and a fixed reason word and never a cell value; a formula with no `references` that raises now fails the same way. `numeric_plan` and the new `reader_types` share one candidate-type rule. The `derived` failure text is unchanged; its helper is renamed `failure_text`.

### Added (post-scan column suite on facts, PS-6, 2026-11-13)

`run_post_mask_tables` runs the post-scan report over tables held as batches: residual PII and policy validation are computed from exact per-column counts (`residual_pii_findings`, `policy_findings`), and the declared key facts come from the caller. `run_post_mask` keeps its signature and builds the same facts from its frames, so its findings do not change. Nothing in a run calls the tables entry yet.

A frame whose column names are integers now gets findings (the column named as text); the old runner reported one error for the whole check. A column that cannot be compared or converted (mixed int and str, Decimal with float, list or map cells) is isolated: the other columns and tables keep their findings, and a policy-validation error names the class only.

On a column that has to be compared as text, equal numbers now match across types (float 10001.0 with int 10001, Decimal("1.50") with 1.5), and an int source value against the output text "1" now counts as identical (main reported it as different). Both can only raise a finding, never hide one.

### Fixed (isolated probe child hang, nightly, 2026-11-13)

- Classifying a run failure no longer imports engine modules. The classifier used to import every
  registered error family, including `quality.dp` with opendp, scikit-learn and scipy's OpenBLAS.
  A memory-capped isolated child that had just run out of address space then spun at 100% CPU in
  OpenBLAS's init retry loop instead of reporting the failure, so the route probe hung until its
  timeout and the nightly `test_width_change_flips_route_at_a_fixed_budget_and_row_count` failed.
  The same path covered `safe_error_type` while a failure is serialized, and two table entries that
  named a re-export module instead of the defining one, so a live exception could miss its family.

### Fixed (chained column-level derived columns, DERIVE-CHAIN, 2026-11-13)

A `derived` column that reads another column-level `derived` column is now accepted as a created column, so a declared column the source lacks is no longer refused when it sits at the end of such a chain. A chain whose root reads a missing source column, and a cycle, are still refused.

### Changed (required strategy settings, CONFIG-EXPLICIT E2b-s, 2026-11-13)

`compile_plan` and `run_config_only_checks` refuse a column with a missing required strategy setting before any executor runs, with the code the executor's own guard already raised: `fpe` with no namespace now fails `decoy validate` instead of failing at run. Nine plan-namespace reasons, all pending release, carry the same code text as their runtime counterparts: `plan/hash_requires_namespace`, `plan/fpe_requires_namespace`, `plan/date_shift_requires_namespace`, `plan/bucket_perturb_requires_namespace`, `plan/categorical_requires_namespace`, `plan/tokenize_requires_namespace`, `plan/shuffle_requires_namespace`, `plan/nested_strategy_unset` and `plan/nested_target_unset`. `code_set` in `gen` mode keeps its existing plan code. Existing specific checks keep precedence and the executor guards stay.

The requirements live in `decoy_engine.plan.checks` (`StrategyRequirement`, `REQUIREMENTS_BY_STRATEGY`, `requirements_for`) and each `StrategyInfo` from `strategy_catalog()` gains a `requirements` tuple that projects the same descriptors.

`run_config_only_checks` (and so `decoy validate`) now also raises `namespace_ambiguity` for a `coherent_with` group whose members declare different explicit namespaces, the same code and path `compile_plan` already raised. A blank or non-string setting counts as missing.

### Fixed (a memory error behind an interrupt is classified out of memory, MEMCAP-OOM, 2026-11-13)

An isolated run whose child hits its memory cap and surfaces the failure as a `KeyboardInterrupt` chained from a `MemoryError` (an Arrow cancellation can do this) is now classified `oom_killed`, so the governor can reroute it, instead of `crashed`. Only exception types along the `__cause__`/`__context__` chain are read, never their text. A bare interrupt stays `crashed`. A self-reported crash sampled near its cap now carries `suspected_memory_pressure`.

### Fixed (chunked when guard accepts large_string, DUP-DEFECTS E3, 2026-11-13)

A seeded categorical or non-deterministic faker column under `when:` now runs with `--chunked` on a parquet source whose text columns are `large_string`. The per-chunk guard refused them with `chunked_categorical_nondeterministic_when_not_supported` and a widening reason that does not apply to `large_string`. A new private leaf, `decoy_engine._arrow_types`, holds the `is_text` and `is_text_or_null` predicates.

### Fixed (non-UTF-8 statistical snapshot, DUP-DEFECTS E1, 2026-11-13)

A statistical `snapshot_file` holding a byte that is not valid UTF-8 is now refused with `statistical_snapshot_unreadable`, the same code a truncated snapshot gets. `decoy validate` no longer reports an internal error and `decoy run` exits 1 instead of 3. The message names the field and the path and carries no byte of the file. New `decoy_engine.generation.statistical.parse_snapshot_json` is the one parse step for snapshot bytes.

### Fixed (one missing-cell rule for derived and formula, DUP-DEFECTS E2, 2026-11-13)

`derived` and `formula` now treat `Decimal('NaN')`, numpy NaN scalars, `pd.NaT`, `numpy.datetime64('NaT')` and `pd.NA` as missing, like `None` and float NaN, and like the masking kernels. A `derived` column with `explicit_null` (the default) that references a null parquet timestamp now writes a null cell, where it used to run the expression with `NaT` and write a plausible value such as `0`. With `sentinel` or `default` the null date is replaced by `""` or `0` first, so an expression that compares it with a date can now fail that row. `formula` substitutes `""` for such cells and counts them. The strings `"NaT"` and `""` stay values. Rows without such a reference are unchanged.

### Added (resume fingerprint and reasons, F23-E1, 2026-11-13)

Thirteen reasons in the `decoy` namespace, all pending release: `decoy/resume_run_dir_invalid`, `decoy/resume_layout_unsupported`, `decoy/resume_route_unsupported`, `decoy/resume_vault_unsupported`, `decoy/resume_platform_unsupported`, `decoy/resume_no_checkpoint`, `decoy/resume_store_invalid`, `decoy/resume_superseded`, `decoy/resume_fingerprint_changed` and `decoy/resume_source_changed` (usage failures), `decoy/resume_in_progress` (failure, retry the operation), `decoy/resume_checkpoint_invalid` (decision) and `decoy/resume_store_not_removed` (warning).

New `decoy_engine.delivery.resume` sub-package with `RunFingerprint`, `build_fingerprint` and `binding_digest`: the value-free key a resume store is tied to (config hash, injected component versions, an HMAC key check, chunk size) and the per-table hash of a source and target spec. Nothing in the engine calls them yet.

### Changed (vault crypto core, B-6, 2026-11-12)

- HKDF-SHA256 (`determinism/_hkdf.py`) delegates to PyCA `cryptography` (`HKDF`, `HKDFExpand`,
  and `HKDF.extract` for the extract step) instead of a hand-written loop. Every derived key is byte-identical (RFC 5869 A.1 to
  A.3 vectors and a corpus captured from the stdlib implementation). The empty-salt refusal holds
  on both `hkdf_extract` and the one-shot `hkdf_sha256`.
- Breaking, pre-GA, hard cut: `tokenize` derives each token under a per-vault subkey,
  `derive(mask_key, namespace, b"tokenize-key/v1" || len(scope) || scope)`, where `scope` is the
  new required `TokenVaultWriter.derivation_scope` (16 to 64 non-secret bytes the vault owner
  mints once). The tokenize output changes: two vaults with the same key, namespace and plaintext
  mint different tokens, and a `hash` output (any `truncate`) is no longer a token payload. A
  writer without a scope (a vault from before this change) is refused with
  `runtime/token_vault_derivation_unsupported`, a malformed scope with
  `runtime/tokenize_vault_scope_required`. Both are raised before any source is read, with the
  registered summary as their only text. There is no dual derivation and no migration: tokens
  from an earlier vault cannot be reproduced.
- Breaking, pre-GA: boundary rule B0. A file-vault `vault_writer` is refused with
  `runtime/vault_requires_resident_output` wherever the engine cannot hold every output row until
  the vault is published: `run_pipeline` with both a `sink` and a `vault_writer`,
  `run_mask_chunked` and `run_mask_pipeline_chunked` with any `vault_writer`, and
  `run_fk_out_of_core` with both. With a sink the engine commits output inside the run, so the
  vault could only follow it. The refusal runs before any source or chunk is read.
  `run_pipeline` without a sink, including its auto-chunk lane, is unchanged. The `decoy` CLI's
  `run --chunked --vault` uses the refused combination and must refuse the flag pair before it
  repins to this release.
- Breaking, pre-GA: the file vault is published privately, durably and exclusively.
  `VaultWriter.write` (a path string under the ambient policy, or a policy `OutputDir`) creates a
  stage beside the vault through the private-file creator (mode `0600` whatever the umask), writes
  and fsyncs it, links it to the vault name, fsyncs the directory and attempts to remove the stage (a failed removal leaves only the
  encrypted 0600 stage). An
  existing vault is refused with `runtime/vault_exists` (the ambient policy used to overwrite it
  in place, writing through hard links). A write, fsync or link failure is
  `runtime/vault_commit_failed`. Both texts are fixed and name no path. No failure path removes a
  published vault. The ambient in-place write (the `vault_direct` stage label) is deleted.
- The `cryptography` floor rises from 42 to 49: the HKDF extract step uses `HKDF.extract`, which
  PyCA added in 49.

## [0.23.0] - 2026-11-12

### Breaking for consumers

- post-scan `fk_preservation` findings now come from the declared keys' facts, with no orphan-rate thresholds: one orphan the run introduced now fails at any table size (it used to be `info` in a large table), an `error` finding carries `total_child_rows` 0, composite `parent_column` and `child_column` join names with `", "` (was `","`), and a relationship entry that does not parse now raises `PipelineConfigError`.
- `run_sequential` and `run_fk_out_of_core` take a required keyword-only `config`; pass the raw pipeline config
- the mask entries that run no post-scan (`run_sequential`, `run_fk_out_of_core` and the three chunked entries) now refuse a config with `post_scan.integrity` on that asks for a model post-scan detector or `ner_findings: fail`, with `route/post_scan_models_unsupported`; such a config used to run without the model check.
- the engine license changes from Apache-2.0 to FSL-1.1-ALv2 (source-available; Competing Use is not permitted)
- a token vault opens and writes only under the 32-byte mask root of a secret; a vault keyed on the job seed by an older engine no longer opens and must be regenerated with its masked output under a secret
- S3 and GCS connector errors carry fixed text and a `kind`, and `S3Config.region` has no default.
- `PLAN_VERSION` is 4 (was 3). A plan this engine writes carries `plan_version: 4`, and an older engine does not check the version at load: it loads the plan and fails when a run reaches a `lookup` column. This engine still loads version 2 and 3 plans. A plan with no `lookup` column differs from its version-3 form only by the version line.
- a column the config declares for a mask table but the source lacks is now refused before any row is read; remove the entry or fix the name.
- `decoy_engine.errors.CAPACITY_REASON_CODES` gains `out_of_core_faker_pool_budget_exceeded`, `out_of_core_reorder_budget_too_small`, `pool_exceeds_cache_budget`, `isolated_worker_out_of_memory` and `process_out_of_memory`; a caller that treats the set as capacity now sees these five as capacity too. A bare `MemoryError` now maps to `decoy/process_out_of_memory` (retry class `environment_repair`) instead of `decoy/unexpected_error`.
- a reorder edge whose disk ledger exceeds the disk budget now raises `runtime/out_of_core_reorder_disk_budget_too_small` instead of `runtime/out_of_core_reorder_budget_too_small`; the new code is in `CAPACITY_EXCLUSIONS`, so that case is no longer a capacity verdict. A memory ceiling too small for the sorter keeps the old code.
- a full scratch disk (`ENOSPC` or `EDQUOT`) during declared-casting staging now raises `ExecutionError` with `runtime/out_of_core_temp_disk_exceeded` instead of a raw `OSError`; that code is in `CAPACITY_EXCLUSIONS` (disk, not memory), not in the capacity set.
- a bound iterator (`bind_iterator`) runs in a private context copied when it was bound: `ContextVar` values the consumer sets after binding no longer reach the iterator, and values the iterator sets no longer reach the consumer.
- a generated relationship parent whose key is not provably unique is now refused at validate and run; set `unique: true` on the key column or use a `sequence`.
- the `ml` extra is removed; scikit-learn and lightgbm are now base dependencies, so drop `[ml]` from installs.
- `run_mask_pipeline_chunked` requires the keyword `source_schema`, and the three chunked entries refuse an undeclared table or column before masking.
- a source column or table the config does not declare is now refused by `profile_source`, `run_pipeline` and `run_pipeline_isolated` before any data row is read; list such columns as `passthrough`.

### Added (post-scan gate core, POSTSCAN-STREAM PS-7, 2026-11-12)

`config.post_scan_gate_applies(config)` is the one decision whether a run needs the post-scan gate:
a declared relationship or `post_scan.integrity: true`. The gate core
(`execution/pipeline/_post_scan.py`) checks resident outputs once per run: declared keys through
`check_keys`, the column suite through `run_post_mask` when integrity is on, and the decision through
`post_scan_verdict`. A blocking verdict, or a commit reached by a required gate that never ran,
raises `PostScanBlockedError` with an empty exception chain. No route calls the gate yet.
`profiling.MEMORY_LIMIT` is now public and is the one key-scan memory cap; the gate uses the smaller
of it and the run's out-of-core budget. `verification.postmask.blocked_error` builds the error from
its verdict.

### Changed (FK findings from the key facts, POSTSCAN-STREAM PS-4, 2026-11-12)

The post-scan report's `fk_preservation` findings now come from the declared keys' facts instead of
a pandas orphan count with rate thresholds. A finding fails when the run introduced orphans, warns
when every output orphan was already in the source or the key carries only warning codes, and is an
`error` only when the key could not be counted. One introduced orphan now fails at any table size.
Composite keys fill the new `parent_columns` and `child_columns` tuples, and `source_orphan_count`
is null when the source side was not counted. `run_post_mask` takes an optional `keys=`. A key
result's `source` is now `None` whenever its baseline was not counted. A float key column whose
values are all whole numbers, such as a nullable integer self-reference, is checked as an integer
key, so `decoy report integrity` still fails on an orphan the run introduced there. The report tag
stays `post-scan-integrity/v2`.

### Added (post-scan route guard, SCAN-ML M5, 2026-11-12)

The entries that mask without running the post-scan (`run_sequential`, `run_fk_out_of_core`,
`run_mask_pipeline_chunked`, `run_mask_chunked` and `run_native_or_oracle_chunked`) refuse a config
that turns on `post_scan.integrity` and asks for a model post-scan detector or for
`ner_findings: fail`. The refusal comes before any source is read, as the new public
`PostScanRouteError` with the new reason code `route/post_scan_models_unsupported`. Its text is
the fixed registry summary and it carries no exception chain. Regex-only `integrity: true` keeps
its behavior on these routes, and `run_pipeline` is unchanged: its resident auto-chunk lane runs the
post-scan itself. `run_sequential` and `run_fk_out_of_core`, and the wrappers that forward to them
(`PandasExecutionAdapter.run_sequential`, the physical sequential and out-of-core adapters), now
require a keyword-only `config`, so a direct caller cannot leave out what the guard reads.

### Added (S3 object store, CLI-CLOUD EC2b, 2026-11-12)

`decoy_engine.connectors` exports `S3ObjectStore`, `ObjectStore`, `PutResult`, `Version` and `GCSObjectStore`. The S3 store creates objects that must not exist (`put_new`), swaps a small pointer object only if its version is unchanged (`put_if`, one request, no SDK retry, result `won`, `rejected`, `conflict` or `unknown`), deletes only the object a run made (`delete_created`), reads a pointer with a hard size limit (`read_small`) and checks the bucket's region against the client's (`check_region`). Errors carry fixed text and a `kind`. `GCSObjectStore` only streams an object; its writes are not built.

### Changed (engine license moves to FSL-1.1-ALv2, LICENSE-FSL, 2026-11-10)

`decoy-engine` and `decoy-engine-native` are now licensed under the Functional Source License,
Version 1.1, Apache 2.0 Future License (`FSL-1.1-ALv2`), the same license as `decoy-cli`.
Any use is permitted except a Competing Use: making the software available to others in a
commercial product or service that substitutes for it or offers substantially similar
functionality. Internal production use is permitted. Each release converts to Apache-2.0 on the
second anniversary of its release. Releases published earlier keep the Apache-2.0 license they
shipped with. The package metadata now reads `license = "FSL-1.1-ALv2"` with the
`License :: Other/Proprietary License` classifier, and `NOTICE` names Decoy Labs LLC as the
licensor (pending formation of the LLC and counsel review, release item R1-c).

### Added (chunked progress events, RESULT-E3b, 2026-11-12)

`run_mask_pipeline_chunked` and `run_mask_chunked` now report a `mask` phase for their table on the active progress channel: it starts when the stream is first pulled and finishes with `rows_out` equal to the rows the caller received. Only a drained stream finishes the phase; a producer error, or a consumer that stops early, leaves it open, and the run's own scope closes it as an error when the run fails. Before this the oracle entry reported nothing and the native entry only reported rate samples.

A table that fails while loading its source now reads `failed` in the run record's collector facts instead of `not_run`, because its `mask` phase starts before the load. The sequential route's start event no longer carries `rows_in` (the finish event still does). The out-of-core route now reports `rows_out` on every table's `mask` finish, so tables on the reorder driver have a row count.

### Changed (pydantic floor 2.12, SAMPLE SE2, 2026-11-12)

The engine now requires pydantic 2.12 or later. The run result leaves an unset `sample` off the wire with pydantic's per-field `exclude_if`, which first shipped in 2.12.

### Added (the sample stage inside a run, SAMPLE SE2, 2026-11-12)

A `SubsetRequest` made by `decoy_engine.subset.sample_request` now runs inside `run_pipeline`. Tables with no relationship edge are read as their first N rows, with no row count and no key load, and every other table goes through the subset closure. `quality_metrics["subset"]["sample"]` records the rows, the seed tables, the rows read from each edgeless table and the columns whose values may differ from a full run. `ExecutionResult.sample_source_rows` (hidden from `repr`, off unless `display_rows` is set) holds the first kept source rows per table. `RunResult.sample` is an optional marker; a record without it reads as before and is written without the key.

### Changed (vault key floor and simpleeval floor, SLICE0-VAULT, 2026-11-12)

A token vault is a re-identification database, and the engine could still key one on the 8-byte
public `job_seed`.

- `VaultWriter`, `load_vault` and the run-entry key-match guard (`assert_vault_writer_keyed`, so
  `run_pipeline`, `run_mask_pipeline_chunked` and direct out-of-core callers) refuse a key that is
  not the 32-byte mask root as `bytes`/`bytearray` with `VaultError(code="weak_mask_secret")` and
  fixed text. A longer key is refused too: the key derivation accepts no other strong length, so
  such a key used to pass construction and fail at the first write or load. The check runs at construction and again at
  every write, load and key-match, before any file is created, changed or read.
- `vault_writer_for_config` never keys a vault on `job_seed`: with no admitted secret it raises
  `KeyedStrategyRequiresSecret` for every config, keyed or not.
- A writer stores an immutable `bytes` copy of its key, and `SecretKeyProvider` freezes its secret
  to `bytes`, so a caller-held `bytearray` cannot change a key after admission.
- Seed-keyed vaults written by older engines no longer open under any key. There is no migration
  and no recovery path: regenerate the vault together with its masked output by re-running the mask
  job under a secret of at least 32 bytes (its mask root is 32 bytes). The `decoy-vault/v2` format
  and the `vault-key/v1` label are unchanged, so a vault written under a 32-byte key opens
  unchanged.
- `simpleeval>=1.0.5` (was `>=0.9.13`): GHSA-44vg-5wv2-h2hg / CVE-2026-32640 is patched in 1.0.5.
  The lock already resolved 1.0.7; nothing installed changes.

What a caller has to do: build a vault writer from an admitted secret, either a `key_provider`
whose `mask_key()` is the 32-byte mask root or a `global_settings.mask_secret_ref` the engine can
admit, and open a vault with that same 32-byte mask key. A `SeedKeyProvider` gives the 8-byte job
seed and is refused. The CLI already does both. A platform vault job keeps working after it moves
its `decoy-engine` pin past this change only if the `key_provider` it passes to
`vault_writer_for_config` yields a 32-byte mask root; otherwise the job fails closed.

### Changed (reorder disk shortfall code, RESULT-E-CAP follow-up, 2026-11-12)

`runtime/out_of_core_reorder_disk_budget_too_small` is a new reason, pending release. A reorder edge whose disk ledger exceeds the remaining disk budget now raises it in place of `runtime/out_of_core_reorder_budget_too_small`, so that disk case is no longer a capacity verdict (exit 5) and is excluded like `runtime/out_of_core_temp_disk_exceeded`. A memory ceiling too small for the sorter still raises the old code, which stays in `CAPACITY_REASON_CODES`.

### Changed (S3 put path and SDK floors, CLI-CLOUD EC2a, 2026-11-12)

S3 client construction and body reads now go through the same classified-error path as every other S3 call. An invalid endpoint, half-set credentials, an unknown profile, a read timeout, a dropped connection or a truncated body leaves as a `PermanentError` or `TransientError` with fixed text, a `kind` and no `__cause__` or `__context__`; before, the raw botocore or `ValueError` escaped. `S3FileSource.check()` and `S3FileSink.check()` return `ok=False` on a construction error instead of raising.

`S3FileSink` writes through one `s3_put` in `connectors/_clients.py` (same 5 MiB parts, same abort on failure). The `cloud` extra needs `boto3>=1.43.36` (the first release checked for conditional-write parameters) and the dev extra `moto[s3]>=5.2.2`.

### Added (run result builder, RESULT E2b, 2026-11-12)

`decoy_engine.run_result.build_run_result` builds the `decoy-run-result/v1` document from the per-table projection, the run's quality metrics, an optional `FailureInput` and the caller's exit map. Status and exit code come from `derive_outcome`, and `blocking` is the caller's `blocking_failed`. The route is a caller fact: pass `decoy_engine.route_summary(quality_metrics)` as `route`. Checks and warnings carry codes and counts only, and warning codes outside the registry read `unregistered_reason`. The input types `FailureInput`, `RouteView`, `RunFacts`, `ConfigRef`, `Links`, `LogLink`, `EvidenceLink`, `BaselineLink` and `NativeRoute` are exported from `decoy_engine.run_result`.

### Added (one blocking verdict and key baseline status, POSTSCAN-STREAM PS-2b, 2026-11-12)

`decoy_engine.verification.postmask` gains `post_scan_verdict`, the one decision on whether a
post-scan report blocks, with the reason codes in a fixed order and the warnings that do not
block. It also gains `PostScanBlockedError`, `severity_counts` and the one value-free block
location. Each declared key result now says how its source side was counted (`baseline`:
`measured`, `no_source`, `key_column_missing`, `key_type_mismatch`, `error` or `not_run`), so a
zero from an unmeasured source is never read as a measured zero; source counts are `null` unless
they were counted. New reason code, `post_scan`: `post_scan/finding_blocked`.
`decoy_engine.reasons.reason_ref_payload` is the one serializer for a reason identity. The key
loader refuses a batch wider than its declared type with a value-free error, and the post-scan
runner lets a coded engine error through unchanged. Nothing calls the verdict yet.

### Fixed (support bundle lookup kind, GEN-TYPES E3, 2026-11-12)

The support bundle's `StrategyKind` now has `lookup`, so a column using the new lookup generate type is named in the bundle instead of failing the mirrored-enum check.

### Changed (one S3 client and classified connector errors, CLI-CLOUD EC1, 2026-11-12)

`ConnectorError` takes a keyword `kind`, one of `access_denied`, `not_found`, `precondition_failed`, `conflict`, `wrong_region`, `pointer_invalid`, `transient`, `credentials`, `rejected` and `unexpected` (`decoy_engine.errors.ConnectorErrorKind`, default `unexpected`). Only `transient` is a `TransientError`; every other kind is a `PermanentError`. S3 and GCS errors no longer carry SDK text, and `__cause__` and `__context__` are empty. GCS maps 412 and 409 to `precondition_failed` and `conflict`.

An S3 code outside the documented tables and below HTTP 500 is now a `PermanentError` that the engine does not retry. The throttling and timeout codes botocore's standard retry mode retries (`Throttling`, `RequestLimitExceeded`, `PriorRequestNotComplete` and the rest) and HTTP 429 and 509 stay `TransientError`. `PreconditionFailed`, `ConditionalRequestConflict` and `PermanentRedirect` were retried before. The profiler's S3 failures are `TransientError` or `PermanentError` instead of `RuntimeError`.

The S3 client is built in one place, with an explicit `total_max_attempts: 2` (the same two requests the old `max_attempts: 1` made). A `single_request` client uses `total_max_attempts: 1` for conditional writes. `S3Config.region` defaults to `None`, so botocore resolves the region from the environment or profile instead of using `us-east-1`.

### Added (`lookup` generate type, GEN-TYPES E3, 2026-11-12)

`type: lookup` draws each row's value from a list kept in a file or shipped with the engine. Give
exactly one of `file` (a `.csv` or `.parquet` path) and `codeset` (one of the shipped code sets:
`hcpcs`, `icd10`, `mcc`, `ndc`). `value_column` names the column that holds the values (the first
column for a file, `code` for a code set) and `weight_column` names an optional column of weights.
CSV cells are read as exact text, so `NA`, `null` and `007` stay as written; Parquet keeps string,
integer, float and bool values. The draw is the same weighted `random.Random(...).choices` call
`categorical` makes, `null_probability` and `output_type` apply as on other types, and `unique` is
refused. A `lookup` column is resident only: a streamed run declines it, and a pinned compile
refuses it (`pinned_lookup_unsupported`).

The file is read once at compile time and its bytes are stored in the plan under `generation.lookups`
with a sha256, like a statistical snapshot. A run never reopens the path, so moving or deleting the
file after compile changes nothing, and the seed hashes the file's content digest instead of its path.
A saved plan re-checks every stored digest and re-runs the lookup checks on load; a plan that lacks a
configured lookup, or whose bytes were edited, is refused. Code sets are versioned with the engine.

New reasons, all in the `plan` namespace and `since` unreleased: `plan/lookup_not_pinned`,
`plan/lookup_pinned_digest_mismatch`, `plan/lookup_file_unreadable`,
`plan/lookup_file_format_unsupported`, `plan/lookup_file_empty`, `plan/lookup_file_too_large`,
`plan/lookup_column_missing`, `plan/lookup_too_many_entries`, `plan/lookup_weight_invalid` and
`plan/pinned_lookup_unsupported`. A refusal names the table and column and
never a cell, a weight or a path. `FileRole.LOOKUP` is the role a lookup file is read under, and
`decoy_engine.profile.read_csv_bytes` is the one CSV reader for bytes already in memory.

### Added (memory-error reason, E-OOM, 2026-11-12)

`decoy/process_out_of_memory` is a new reason, pending release, retry class `environment_repair`. `reason_from_exception` returns it for a bare `MemoryError` in place of `decoy/unexpected_error`, and `CAPACITY_REASON_CODES` now holds it, so a caller that routes capacity failures sees it.

### Added (run-result progress collector, RESULT-E3a, 2026-11-12)

`decoy_engine.run_result` exports `RunResultCollector`, a progress sink that keeps per-table counters from the phase and rate events and returns them as `CollectedFacts` through `snapshot()`. Only the `mask` and `generate` phases, and rate samples, change per-table facts. A table-less `mask` error marks the whole run unless the route event names a per-table route (sequential or out-of-core). `resolve` and `publish` are timing only. It never raises from `on_event`. Nothing writes the `decoy-run-result/v1` document yet.

### Changed (declared-but-missing columns, CONFIG-EXPLICIT E2b-r, 2026-11-12)

The declaration gate refuses a column the config declares for a mask table that the source does
not have (`config/source_file.declared_column_missing`, registry unreleased), from the header, footer or
schema and before any data row is read. It covers every route the E2c and E2d gates cover.
`run` used to fail late on these configs with a bare `KeyError`.

### Changed (delivery plan covers cloud targets, CLI-CLOUD EC0, 2026-11-12)

`plan_delivery` now plans every declared table whose target type is `file`, `s3` or `gcs` (`DELIVERABLE_TARGET_TYPES`). A caller passes an outcome for each of those tables, and an outcome for an `s3` or `gcs` table no longer raises. A table without a target still has no delivery state. The mismatch message now reads "delivery outcomes do not match the deliverable tables".

### Fixed (staging writer capacity errors, SUB-RUN E2, 2026-11-12)

The shared staging writer now raises `out_of_core_temp_disk_exceeded` only when a scratch write fails with `ENOSPC` or `EDQUOT`, so a full scratch disk during declared-casting staging gives that code too; it is in `CAPACITY_EXCLUSIONS`, not the capacity set. Source read errors and other scratch errors keep their own types, and the writer closes the source batch producer itself when staging fails.

### Added (subset inside a pipeline run, SUB-RUN E2, 2026-11-12)

`run_pipeline` now applies a `subset:` block: it selects the referentially closed rows first, then masks and generates only those rows, on the in-memory, out-of-core, stream and native routes, from resident tables or lazy Parquet and CSV sources. A run used to refuse such a config with `config.subset_run_unsupported`; that code now marks the entries that cannot apply the block (the chunked entries, `compile_plan` called directly, `probe_peak_bytes`, a `source_loader` run). `run_pipeline` gains the keyword-only `subset_request` (`"config"` default, `"skip"`, or a `SubsetRequest`), 46 frozen parameters. `quality_metrics["subset"]` holds `applied`, `fingerprint`, per-table `source_rows`, `kept_rows` and `whole`, and `excluded_edges`; with `pipeline_config_hash` the fingerprint is the run identity. `decoy_engine.subset` adds `split_subset_config` and `SubsetSplit`, and `SubsetSelection` gains the opaque `materialization_check`. `run_pipeline_isolated` carries only `"config"` and `"skip"` for the keyword. A Parquet-only restriction on subset sources no longer applies to runs; the standalone `decoy subset` still needs Parquet paths.

### Changed (output parents and stage directories made by one creator, F22 a1a, 2026-11-11)

On Linux and macOS, every directory the engine creates on an output chain now comes from one creation core in `fileaccess`. Missing output parents and the `ensure_dir` target are made at their real names by `make_parent_dir_at`: permission bits are the born ones with the owner bits forced, so a new parent is still 0755 under umask 022 but 0700, not 0300, under umask 0477, and an inherited set-group-ID bit is kept. Stage directories and stage subdirectories (`create_dir`) are made by `make_stage_dir_at` and are exactly 0700 on both policies, so a first attempt under a umask that strips owner bits now publishes on the ambient policy too, and a stage in a set-group-ID parent no longer carries the bit. The ambient policy creates each missing parent under an open descriptor of the directory above it; a parent left unopenable by a crash during its creation under such a umask is refused on retry with the errno only, and nothing is bound (named limit L1u in `docs/publication.md`). Directory-creation failures on the ambient output chain carry the errno only, no path. Windows keeps its plain path calls.

### Fixed (multi-parent out-of-core join keeps a shared parent relation, OOC-REL-UNLINK, 2026-11-12)

On the out-of-core route, a parent whose key feeds both a multi-parent child and another child (a later table, another column of the same child, or a second multi-parent group) no longer fails with `FileNotFoundError`. Edges from the same parent columns share one relation file, and the multi-parent merge deleted it while those edges still needed it. The merge now deletes a member file only when no remaining edge uses it; the runner's teardown removes the rest at the end of the run, on success and on failure.

### Changed (capacity reason-code set, RESULT-E-CAP, 2026-11-12)

The set holds seven codes. `decoy_engine.errors.CAPACITY_EXCLUSIONS` maps every other registered memory, budget, capacity or OOM code to the reason it is not a capacity verdict, including the two full-frame OOM-risk refusals. A test walks the registry so a new such code must join one of the two.

### Added (run-result table projection, RESULT-E2a, 2026-11-12)

`decoy_engine.run_result` exports `project_tables`, `ProjectedTables`, `CollectedFacts`, `DeliveryFacts` and `TableDelivery`. `project_tables` turns a pipeline config, the progress facts, the `ExecutionResult` and the delivery facts into one value-free entry per declared table: outcome, `rows_out` with the source that gave it, row-error count and delivery state, plus the run's `delivery` summary. Nothing writes the `decoy-run-result/v1` document yet; the builder follows.

### Changed (pre-scan key type families, POSTSCAN-STREAM PS-2b0, 2026-11-12)

Pre-scan now measures relationship keys that differ only in integer width (`int32` against `int64`,
signed against unsigned) or string encoding (`string`, `large_string`, dictionary of strings), and
reports exact counts instead of `key_type_mismatch`. Floats, decimals, dates, timestamps and integer
against string stay a mismatch. `decoy_engine.profiling.keys_comparable` answers the same question
from the schemas alone.

### Added (delivery reason codes, DELIV-E1b, 2026-11-12)

Four reasons in the `decoy` namespace, all pending release: `decoy/delivery_withheld` and `decoy/delivery_dependent_dropped` (decisions), `decoy/delivery_pointer_moved` (failure, retry the operation) and `decoy/delivery_rolled_back` (warning). Each `TableDelivery` from `plan_delivery` now has a `code`: the failure cause for a failed table, `decoy/delivery_withheld` or `decoy/delivery_dependent_dropped` for a withheld or dropped one, and `None` for a delivered one.
`plan_delivery` raises `PipelineConfigError` for an outcome that is not a failure reason code.

### Added (declared key checks and five post-scan reason codes, POSTSCAN-STREAM PS-2a, 2026-11-12)

`decoy_engine.verification.postmask` gains `check_keys`, which checks every declared relationship
key on a run's output against the same facts over its inputs, and `keys_report`, which turns the
results into a value-free list in which each reason code is a `{"namespace", "code"}` mapping. A key blocks only on what the run introduced. A child key shared by
several relationships is checked once against the union of its parents. New reason codes, all
`post_scan`: `post_scan/primary_key_duplicates_introduced`, `post_scan/primary_key_nulls_introduced`,
`post_scan/foreign_key_orphans_introduced`, `post_scan/key_column_missing` and `post_scan/key_type_mismatch`. `decoy_engine.profiling` also
exports `passes_through`, the one rule that says whether a scan failure reaches the caller
unchanged; pre-scan and the key checks both use it. Nothing calls the checks yet.

### Changed (generated relationship parent keys, POSTSCAN-STREAM PS-3, 2026-11-12)

A relationship whose parent table is generated is refused with `plan/relationship_parent_not_unique` unless the parent key is provably unique: `row_count` of at most one, a `sequence` with a non-zero `step`, `unique: true`, or a `unique_together` entry that equals the declared key columns. `decoy validate` and `decoy run` refuse alike, before any read. The message names the table and key columns and carries no values.

### Added (engine sample request, SAMPLE SE1, 2026-11-12)

`decoy_engine.subset` gains `sample_request(config, *, rows, root=None, use_config_subset=True,
display_rows=0)`, which returns a `SubsetRequest` that picks the first `rows` rows of every
child-free table and closes upward over the retained edges, so a sample keeps every foreign key.
An explicit `root` walks both ways in its own component. It also exports `SampleSpec`,
`SAMPLE_ROWS_MIN`, `SAMPLE_ROWS_MAX` and `sample_refusal_edge`, which names the first edge from a
generated parent to a masked child (a sample refuses that shape). `SubsetRequest` gains an optional
`sample`, `SubsetScope` gains `head`, `SeedSpec` gains `cap` and the `head` mode. `head` and
`cap` are set in code only: the `subset:` block in YAML still accepts `sample`, `filter` and
`keys`, and the config hash is unchanged. No reason code is added.

### Changed (reason registry stamped at release, REG-RELEASE E2, 2026-11-12)

New reason codes are declared `since=UNRELEASED` and named in the PR's changelog fragment as the
code span `` `namespace/code` ``; a PR no longer bumps `REGISTRY_VERSION` or writes a minor
fixture. `decoy_engine.reasons` exports `UNRELEASED` and `pending_summary_edits()`. A development
manifest may report `"since": "unreleased"`; an older consumer still reads an unknown identity as
`decoy.unknown_reason_from_future`, and no released manifest carries the text. A released reason
changes only by a first deprecation (`deprecated_in=UNRELEASED` with `replaced_by`) or a summary
correction listed in `PENDING_SUMMARY_EDITS`.

`scripts/release/stamp_release.py` now stamps the registry in the same transaction as the
changelog compile: next minor (and its `reason-manifest-v<m>.<n>-release-<version>.json` fixture)
for new identities, next patch for pending edits alone, otherwise no change, and it rebuilds the
consumer contract and recaptures the release pin. `--registry-minor` may only restate the
automatic minor. `reason-registry-release.json` moves to format 2: one SHA-256 per manifest field
of every released identity, read strictly. `reason_release_pin.py --release-ready`, now run by
`release_checks.sh`, refuses a tag while anything is pending. `registry_renumber.py --check`
rejects a numeric registry bump or minor fixture, and `--to-unreleased` converts an in-flight
identity-addition branch.

### Added (protected scratch arena, F25 S1a, 2026-11-12)

`decoy_engine.fileaccess` exports `ScratchArena`, an A-4 `StageDir` over engine scratch, and the frozen, value-free `QuotaReport` and `CleanupReport`. `ScratchArena.open()` makes a fresh arena in the system temp directory (or, under the ambient policy, a fresh child of `under=`) through the protected directory allocator, marks it, holds a shared `flock` on it and registers it as a live issued root. Directories are 0700 and files 0600 under any umask, 0777 included, and anything else is refused with `ProtectedDirUnsafe`. `local_path()` is its only path release, and `reclaim()` reports a failed removal as `RETAINED`. No engine route uses the arena yet. Library failures while writing into an arena through the adapters raise `FileAccessReadError("engine.scratch")` under every policy, the ambient one included, where a path write raised the library's own error and text; resource-errno and memory failures keep their class.

### Changed (created columns and supplied-source profiling, CONFIG-EXPLICIT E2b-r1, 2026-11-12)

`profile_source` takes `supplied_sources`. A supplied table with no descriptor is profiled from the
supplied table, so `run_pipeline` plans every table it masks; a same-name descriptor keeps
profiling its own file. Execution routes build the declaration capability through one choke point that carries a
rule for columns the config creates itself (`derived`, `derived_aggregate`, `grouped_series`,
`windowed_date`, `group_key` and a `derive` transform), read from `SURFACE_DECLARATIONS`. The
native `group_key` batch loop no longer selects its target column, so it runs when the source
lacks the target. No reason code and no new refusal.

### Added (exact column facts, POSTSCAN-STREAM PS-5, 2026-11-12)

`decoy_engine.profiling.column_distinct` counts the distinct non-null values of one column read as
Arrow batches. The post-scan column suite gains `column_facts`, which computes identity counts,
`bytes_identical`, distinct counts and detector rates over batches and equals the whole-table
pandas values for any batch layout. Nothing reads these facts yet.

#### Changed (POSTSCAN-STREAM PS-5, 2026-11-12)

On the streaming column suite, residual-PII digit detectors (zip, NPI and the like) can now report
on integer columns that hold nulls. Such a column is read as whole numbers ("10005") instead of
floats ("10005.0").

### Added (delivery config and plan_delivery, DELIV-E1a, 2026-11-12)

A pipeline config accepts `delivery: {mode: strict | best_effort}`, default `strict`, left out of the dump and the config hash while it is the default. `decoy_engine.delivery.plan_delivery(config, outcomes)` returns the delivery state of each table: under `strict` any failed table withholds the others, under `best_effort` each failed table drops itself and every table that depends on it, through `relationships` and through generate `reference` columns.

### Changed (evidence project binding, LIB, 2026-11-12)

The local record library's `evidence` payload (`cli-local-1`) accepts the two optional keys `decoy run` writes inside a project with a `decoy.yaml` marker: `path_base` (only `"project"`) and `project_manifest` (path text or `null`). They come as a pair. A manifest without them stores and exports unchanged, and `project_manifest` is reduced to a file name in a default export like `pipeline_path`. No registry code is added. The record reader refuses a half pair, a null `path_base` and any base other than `"project"`.

### Added (typed subset requests and one input seam, SUB-RUN E1, 2026-11-12)

`decoy_engine.subset` gains `select_subset(request, inputs, *, config, file_access=None)`, which picks the subset rows of resident Arrow tables or
lazy sources (`LazySource`, including CSV) and returns a `SubsetSelection`. It samples with the seed `global_settings.seed` resolves to in
`config`, so no caller passes seed bytes. The release also adds `SubsetRequest`,
`SubsetScope`, `scope_for` and `subset_request_from_config`. `run_subset_preflight` also accepts
`pa.Table` and `LazySource` values. A table no seed reaches passes through whole. Keys keep their
real types, so a text CSV key against an integer Parquet key is still refused with
`subset.subset_relationship_type_mismatch`. `plan_subset`, `run_subset` and the `decoy subset`
output are unchanged: standalone subsetting still refuses a relationship that touches a
generate table, and no reason code is added.

### Added (key facts and batch inputs, POSTSCAN-STREAM PS-1, 2026-11-12)

`decoy_engine.profiling.key_facts` counts parent rows, null-key rows, duplicate excess and per-child
orphans over `KeyBatches`, the same counts the pre-scan relationship check reports. The lazy Parquet
and CSV sources take a `columns` argument on `open_batches` that narrows the batches and leaves the
file facts whole.

### Added (required-check verifier, CI-E2b, 2026-11-12)

`scripts/dev/required_checks.py` prints the check names of the merge tier, says whether a pull request head has every required job green on its first attempt, and says whether last night's scheduled runs on main are fresh and green. It reads the required list from the main tip, so a branch cannot edit its own list.

### Added (`LabelAllocator` and the support no-network sentry, F32 E1, 2026-11-12)

`decoy_engine.support` gains `LabelAllocator`, which hands out the ordinal `Label` values (`t1`,
`t1.c2`, `n3`) for the tables, columns and nodes of one bundle build, so a bundle never carries a
real name. A new sentry, `tests/sentry/test_support_no_network.py`, fails if the package imports a
network module. Nothing builds or sends a bundle yet.

### Added (`decoy_engine.support` bundle types, F32 E1, 2026-11-12)

A new `decoy_engine.support` package holds the closed types of a support bundle: the structure of a
run (versions, limits, routes, timings, coded errors, topology) with no cell value, name, path or
free text. Table, column and node names are `Label` ordinals, versions are checked `Version`
strings, and reasons are the engine's `reasons.ReasonRef` and must be registered. A test walks every type
reachable from `SupportBundle` and fails on any free `str` field. The package reads `execution`,
`profile` and `reasons`; nothing in the engine imports it. Nothing builds or sends a bundle yet.

### Added (canary scan entry point, F34-E3, 2026-11-12)

`decoy_engine.verification.canary.scan_canary_artifacts` scans the batches of up to 64
artifacts for supplied canaries and returns a `CanarySpanReport` of counts, reasons and
per-column findings. Invalid input gives a `REJECTED` report. Row and text budgets,
a column cap and the artifact cap surface as `canary_resource_limit`. `MAX_SCANNED_ARTIFACTS`
is exported beside it.

### Fixed (FPE fallback reason codes, QA-FPE, 2026-11-11)

The `fpe` strategy reported two failures under codes the reason registry did not hold:
`fpe_unencryptable_value` (a value that cannot be encrypted without leaking cleartext or losing the
round trip) and `fpe_checksum_unsupported` (an unsupported checksum scheme, or a value whose length
the scheme refuses). Consumers saw them as `decoy.unregistered_reason`. Both are now registered as
`runtime` reasons (`since` 1.24.0) and the handler emits the registry symbols. The reason sentry also
checks the fallback of a code table's `.get(key, default)`, so a literal default fails the build.

### Changed (classifier stack in the base install, SCAN-ML M2, 2026-11-11)

`scikit-learn==1.7.2` and `lightgbm==4.6.0` moved from the `ml` extra to the base dependencies, so
every install can run the bundled lgbm-v1 field classifier. The pins are unchanged. On macOS
LightGBM needs `brew install libomp`; without it `classifier_status()` reports the `import` cause
and nothing raises. The certified DP closure changed with the install set, so
`_CERTIFIED_STACKS` gains two rows (engine dev profile and the CLI runtime closure). Older rows
stay. NOTICE is regenerated, and CI gains a `base-install` job that runs the classifier from a
no-extras install.

### Changed (declaration gate on the chunked entries, CONFIG-EXPLICIT E2d, 2026-11-11)

`run_mask_pipeline_chunked`, `run_mask_chunked` and `run_native_or_oracle_chunked` refuse an
undeclared table or column (`source_file.undeclared_table`, `source_file.undeclared_column`) before
any chunk is profiled, compiled or masked. `run_mask_pipeline_chunked` takes the required keyword
`source_schema` and checks it before it touches `chunks`. The native entries check the config at
entry and the first chunk's columns right after it is read; later chunks are checked before each
masks. No registry code is added.

### Changed (CI runs every lane on pull requests and nightly, CI-E2a, 2026-11-12)

Profile lanes (packaging, ml, ner, dp-certified, determinism), the native companion build and the docs build now run on every pull request, and those plus testflight, the DP dependency matrix and the security audit run nightly on main. The determinism harness has its own `determinism` job and leaves the default test run. A sentry checks that every pytest marker and workflow has an automatic lane or a reasoned entry in `ci/unlaned.toml`. The unused substrate matrix workflow is deleted.

### Changed (lazy conditionals and the `if` call in derived expressions, GEN-TYPES E4, 2026-11-11)

`derived` expressions accept `if(condition, value, other)`, the call form of the ternary
`value if condition else other`. Conditionals now evaluate lazily: `ternary`, `if(...)`,
`case_when`, `or` and `and` run only the branch they choose, so `if(a == 0, 0, 100 // a)` yields 0
for `a == 0` instead of failing. A row that evaluated before gives the same value; a row that
failed only because of an unchosen branch now evaluates. Mask-side `derived` and `case_when` share
the evaluator and change the same way. A missing column inside an unchosen branch is still refused
before any row runs. No registry code is added.

### Changed (gate tree proof: skip a main gate already run on the same tree, CI, 2026-11-11)

`gate-selfhosted.yml` takes a `mode` input on manual dispatch: `baseline` (the default, impact-selected tests) or `full` (the whole suite, as a main push runs it). Gate jobs are named `gate <shard>/2 <mode>`. A new hosted `tree-proof` job runs on each push to main and skips the main gate only when the pushed tree hash equals the head tree of a recent green owner dispatch of the gate in `full` mode with both shards passed. Any other case, or a failed lookup, runs the main gate as before. The rule lives in `scripts/dev/gate_tree_proof.py`.

### Changed (F22 publication plan narrowed to the V1 scope, F22, 2026-11-11)

Plan only, no code change. `docs/plans/2026-10-30-f22-publication-replan.md` revision 11 states
the V1 publication guarantee: all of a unit or none of it, durable when it reports `published`,
a different result refused, and a retry of a committed operation returns `already_committed`.
Dead-stage reclaim and the rename-based parent creation move to V2 (named limits L1u and L2).
The Windows arm (slice w1) is built after the V1 build, with the isolated-route refusal moved
from c2 to w1. Nine engine slices make up the V1 build.

### Added (engine import-layer contract, LAYOUT E3, 2026-11-11)

`.importlinter` declares the engine's layer tiers, and `tests/sentry/layout/test_import_layers.py`
holds the code to them. Every exemption names one exact leaf-to-leaf import, so an upward import
through a package facade fails. The check runs in its own `.venv-layers` through
`scripts/dev/gates.sh --steps layers` and a `layers-gate` CI job, and `import-linter` lives in a
separate `layers` extra, so the certified profile is unchanged. `decoy_engine.__version__` now
comes from `release.py` and is re-exported by the package root, with the same value.

### Changed (generate option catalog and schema list plan-checked keys, GEN-STRICT, 2026-11-11)

`generate_option_catalog()` lists `derived_aggregate`'s `op` and `column` as required, and the new
`GenerateTypeOptions.required_at_plan` names the required keys that plan compile checks instead of
config parse. The registry holds them as `TypeOptions.plan_required`, so the catalog, the closed
column schema and the `docs/strategies.md` table test read one list. Config parse is unchanged: a
missing `op` or `column` is still refused at plan compile with `derived_aggregate_op_missing` or
`derived_aggregate_column_missing`. The column schema also allows `pooled` only on `faker`
columns (other types may carry `pooled: null`), matching what config parse accepts.

### Added (`output_type` on generate columns, GEN-TYPES E2, 2026-11-11)

A generate column can say how its values are printed with `output_type: int`, `decimal(n)` (n from 0
to 18), `date` or `bool`. The option compiles to a declared-casting descriptor, so a column emits
`int64`, `decimal128(38, n)`, `date32` or `bool` on the resident, streamed and pinned routes alike.
`decimal(n)` rounds half-even on the decimal value of the generated number; `int` refuses a fraction
instead of rounding it (use `decimal(0)`). Which types accept which output type is the table
`OUTPUT_TYPE_KINDS` in `decoy_engine.config`; `generate_option_catalog()` lists the option per
type. `date` takes the date part of ISO datetime text, so faker datetime providers work. A `unique`
categorical or faker column refuses `output_type` (`generate_unique_conflict`), because the cast can
merge values the uniqueness check kept apart. Same-table readers (`derived`, `formula`) keep
reading the generator's own values, and adding `output_type` to a column does not change the values
it draws.

`declared_casting` gains the `boolean/text/v1` format (generation only; declared source columns gain
no boolean type), `round_to_scale`, `generated_value_spec` and `arrow_type_for_spec`. A value that
cannot be cast fails the run with `runtime.output_type_cast_failed`, naming the table, column and
target type but never the value. `config.generate_output_type_unsupported` refuses an output type
the column type cannot carry, and a fixed-width target whose layout carries a column typed
`decimal(n)`, `date` or `bool` (its writer prints text and numbers only). New reasons:
`config.generate_output_type_unsupported`, `runtime.output_type_cast_failed` and
`runtime.declared_boolean_invalid` (all `since` 1.23.0).

### Fixed (bound iterators run in one private context, F06-CRASH, 2026-11-11)

A bound iterator (`bind_iterator`) now runs every step, including a close from the garbage collector, in one private context copied when it was bound. This stops a worker crash on CPython 3.10 when the collector finalized a bound iterator inside another `ContextVar.set`. ContextVar values the consumer sets after binding are no longer seen by the iterator, and values the iterator sets no longer reach the consumer. Advancing one from inside its own generator, or from two threads at once, raises `RuntimeError` instead of `ValueError`.

### Changed (CONFIG-EXPLICIT E2c: declaration gate on profile, run and isolated run, 2026-11-10)

`profile_source`, `run_pipeline` and `run_pipeline_isolated` refuse a source column the config does not
declare (`source_file.undeclared_column`) and a source with no `tables` entry (`source_file.undeclared_table`)
before any data row is read, staged, profiled or masked. The check reads headers, footers and schemas, and
covers supplied tables and loader tables. `run_pipeline` gains `source_loader_schemas`, required with a
`source_loader` and refused without one. `profile_source` gains the keyword-only `declared`. A config that
relied on the unconfigured-column `warn` pass-through now lists those columns as `passthrough`. No registry
code is added. `estimate_job`, `estimate_job_capacity` and the physical snapshot profile through
`profile_source`, so they refuse the same undeclared columns.

## [0.22.0] - 2026-11-10

### Breaking for consumers

- a generate column that names an unknown faker type or locale, passes a keyword its provider does not take, mixes category types, reads a column that is not ready yet, or has a formula with an unknown name now fails at `decoy validate` and `decoy run`.

### Added (constant and parametric distribution generate types, GEN-TYPES E1, 2026-11-10)

Two new generate column types need no source file.

`type: constant` with `value:` gives every row that value (a string, integer, float or bool).

`type: distribution` with `family: uniform` and `low`, `high` draws uniform values in that range.
Only `uniform` ships: the other families (normal, exponential, lognormal, beta, poisson, zipf) are
refused until a portable sampler lands, because numpy's versions are not bit-identical across
arm64 and x86. The family takes exactly its own keys and refuses any other. Optional `min` and `max` clip the draw. Output depends only on the seed and the
column, and is the same on the resident, streamed and pinned routes. Both types accept
`null_probability`.

`generate_option_catalog()` entries gain `required_when`, which lists the keys a chosen family (or
a `weighted` reference) requires. The capability matrix now lists `constant` and no longer calls
`distribution` a legacy entry.

### Added (fitted fan-out reference docs, QA-FK-FANOUT D, 2026-11-10)

`docs/strategies.md` documents `distribution: fitted` for `reference` generate columns: the
`fanout` block that `decoy fit --fanout` and `fanout_columns=` write, how children are allocated to
parents and assigned, and every refusal code. CODEMAP names the fan-out module and its one lazy
`quality` to `generation` call.

### Added (public joint cell cap, GEN-COND-CAP, 2026-11-10)

`decoy_engine.quality.MAX_CONTINGENCY_TOP_K` (1000), the largest `contingency_top_k` a snapshot accepts, is now public so callers can name the bound without keeping their own copy.

### Changed (generate columns are checked per type at validate, GEN-STRICT E2, 2026-11-10)

`run_config_only_checks` and `compile_plan` now call one check, `check_generate_columns`, in place of the five separate reference checks. It refuses a faker type or locale Faker does not know, `faker_kwargs` the provider does not accept, categories Arrow cannot type, a `derived` expression that reads a later column, a transform option its own parser rejects (for example `group_by` equal to `order_by`), and weights whose length differs from a `sequence` parent's row count. A formula must list every sibling column it reads in `references`, may not use an unknown name or the `{a}` form, and may not read itself or a later formula that has `references`. Each refusal names the table, column and option, with a registered code, and never echoes a submitted value. The messages of the five existing reference checks are now fixed text as well.

A `statistical` column whose `condition_on` names a later column already failed before this change; it now reports `generate_column_forward_reference` instead of `statistical_condition_column_unavailable`. A faker column with no `locale` is checked at plan time against every Faker locale and again, with the platform's `instance_default_locale`, when generation starts.

A `formula` that uses syntax the runtime evaluator cannot run (lambda, walrus, set comprehension, a call through a non-name) is now refused at validate and compile with `generate_formula_invalid`; it used to compile and generate a column of nulls. The check reads the evaluator's own node table (`decoy_engine.expressions.formula_is_evaluable`).

### Fixed (profile every row at near the old speed, row 24f follow-up, 2026-11-10)

`profile_columns` on a full frame is back to seconds at 1M rows x 8 columns (it took minutes after the
CLI began profiling every row). Detectors match each distinct value once and weight by count, so
the match rate, sample misses and format pattern are the same as matching every cell. The date probe
judges the parse rate on the first 200 non-null values and coerces the full series only for date
columns. K-anonymity factorizes each candidate column once, the sentinel scan judges distinct values,
and the casing and alphabet samples convert only the rows they read. Profile output is unchanged
except k-anonymity, which now also covers category-dtype and mixed-object columns that the old
groupby got wrong or skipped: a category column with unused categories used to give k=0 and now
gives k=1, and mixed-object combos the old groupby skipped are now reported.

## [0.21.0] - 2026-11-10

### Breaking for consumers

- `contingency_top_k` accepts only an int from 1 to 1000; 0, a negative number, `True` and a larger value now raise
  `DistributionSnapshotError`. A cap above the default is also refused in a plain snapshot when a joint column is
  numeric, datetime, freetext, empty or `high_cardinality` (`quality.contingency_top_k_kind_unsupported`).

### Added (condition_on fallback warning, GEN-COND-CAP E1b, 2026-11-10)

Generation now raises `warning.generation_condition_parent_unseen` (registry 1.22.0) once per
conditional `statistical` column per run when some rows have a `condition_on` parent with no fitted
combination, and so draw from the column's overall counts. The record reaches `on_warning` and
`ExecutionResult.warnings` with `table`, `column`, `condition_on`, `rows`, `rows_null_parent`,
`rows_total`, `parent_values` (a count of distinct parent values, stopping at 1000) and `parent_values_capped`; it carries no cell value.
Generated bytes do not change.

### Added (route summary, RUN-STREAM E3, 2026-11-10)

`route_summary(quality_metrics)` returns a frozen `RouteSummary` with the route, its reason code
and text, the input and output modes, the configured thread and memory caps, and the values the
route applied: the native thread clamp, the distinct DuckDB threads and memory limits, and the
native status (`admitted`, `not_installed` or `declined: <code>`). A configured cap is never
reported as applied; a route that opened no DuckDB connection or native kernel reports nothing
applied. Missing blocks give `route="unknown"`. The caller passes the cap source labels, since it
chose the caps. It is exported from `decoy_engine`.

The out-of-core route's `quality_metrics["resources"]["out_of_core"]` block also carries
`memory_cap_bytes`, the budget the run was given, whenever the block is written.

### Changed (config-relative paths, generation warnings and order, GEN-CLI E1, 2026-11-10)

`compile_plan`, `run_config_only_checks`, `run_pipeline`, `run_pipeline_isolated`, `validate_plan`,
`compile_pinned_plan`, `compile_pinned_plan_with_generation`, `estimate_job`,
`estimate_job_capacity` and `capture_physical_plan_inputs` take a new keyword, `base_dir`. A
relative `snapshot_file` is read from that folder, a relative `quarantine.output_path` is
written there (a `quarantine_path` argument still wins and is used as given), and the capacity
estimators resolve `column_names_file` the way they already resolved `path`. With no `base_dir`
nothing changes: a relative path still means the working directory, or the root under a strict
file-access policy. Through `run_pipeline_isolated`, `base_dir` must be an absolute `str`. The
config dict is never rewritten, so `pipeline_config_hash`, plan bytes and every output byte are the
same from any folder. `decoy_engine.fileaccess.config_relative(locator, base_dir)` is the one join,
and replaces the private copy in `execution/capacity.py`. An unreadable relative snapshot now names
the path it tried and the rule.

The generation fidelity gate now hands a structured `QualityWarning`
(`warning.generation_fidelity_below_threshold`) to the new `on_warning` keyword on the four
`generate_tables*` entries, and the pipeline routes fold it into `ExecutionResult.warnings`. The
log line stays. The gate also warns when any one comparable column scores below
`fidelity_warn_threshold`, not only the table's overall score, so a single broken column no longer
hides in a high average. The default 0.8, the key and its bounds are unchanged. `detail` carries
`trigger` (`overall` or `column`) and `below_columns`. A second code,
`warning.seed_ignored_with_master_key`, is registered for hosts to raise (registry 1.22.0).

`decoy_engine.generation.generation_order(config)` returns each generate table with its parents,
parents first, and both generation routes build tables in that order. Ties follow table declaration
order, then first-reference order, so the order no longer depends on `PYTHONHASHSEED`. Per-table
bytes do not change. For a table with two or more parents the order of the returned tables, and so
of written targets, may differ from a run on an earlier build; the order was never part of the
byte contract. A `reference_table` that is not a generate table now raises the same `ValueError` on
both routes.

`decoy_engine.config.generate_option_catalog()` and `GenerateTypeOptions` list each generate
type's required, optional and common option names. The root `decoy_engine` namespace is unchanged.

### Changed (fitted number columns keep their shape, GEN-NUM-SHAPE, 2026-11-10)

A fit now stores a quantile grid (`stats.quantile_grid`) for each number column with at least
100 values and more than 30 distinct values, and statistical generation samples from it instead
of ten equal-width bins. One extreme value no longer spreads generated rows across the whole
range, and skewed columns keep their median. Every interval and tail has at least 10 source rows,
and generated numbers stay between the 10th smallest and 10th largest source value. This applies
to columns that get a grid or exact values; a column under 100 rows keeps the earlier histogram
behavior, which can emit values anywhere in the source range. An interior
grid knot can equal a source value held by fewer than 10 rows, as today's plain value-bearing
snapshot quantiles and bin edges already can. A redacted fit withholds the grid.

A number column with 30 or fewer distinct values stores those values (`stats.exact_values`),
leaving out any value held by fewer than 10 rows, and generation emits them at their source
shares. No extra flag is needed: every stored value is held by at least 10 source rows.

Snapshots fitted by earlier versions have neither key and generate exactly as before; re-fit to
get the new shape. A redacted fit drops both keys for sensitive columns.

### Changed (condition_on joint cap bounds and fit warning, GEN-COND-CAP E1, 2026-11-10)

`contingency_top_k` on `compute_distribution_snapshot` and `distribution_snapshot_document` now
accepts only an int from 1 to `MAX_CONTINGENCY_TOP_K` (1000) and raises `DistributionSnapshotError`
with the new `quality.contingency_top_k_invalid` otherwise. Before, 0 kept no cells and a negative
number sliced from the end, and `True` was accepted as 1; a caller passing `True` must pass 1. No
known caller passes the keyword, and the default (25) writes the same bytes as before.

A cap above the default is refused in a plain snapshot (`include_values=False`) when a joint column
is numeric, datetime, freetext, empty or `high_cardinality`, with the new
`quality.contingency_top_k_kind_unsupported`: the extra cells would hold raw values. Plain
categorical pairs keep every combination up to the cap, and `include_values=True` is not refused.

`decoy_engine.snapshot_joint_warnings(doc, contingency_top_k=...)` is new. It returns one
`QualityWarning` (`warning.fit_joint_cells_truncated`) per joint whose cap dropped combinations,
with `columns`, `cell_count`, `cells_kept`, `cap_dropped`, `policy_dropped` and `other_count`, and
skips joints whose values the writer withheld. It carries names and counts only (registry 1.22.0).

## [0.20.0] - 2026-11-10

### Breaking for consumers

- Numeric fidelity scores drop for skewed or drifted columns (FID-RANGE); re-check
  `fidelity_warn_threshold` and policy floors.
- A csv file source must set `has_header` (CONFIG-EXPLICIT E1). Without it validation fails with
  `source_file.has_header_required`; add `has_header: true` to keep the old read. A headerless source can
  name its columns in a one-record header file with `column_names_file`. A csv dump always carries
  `has_header`, so the physical plan hash moves for those configs. `resolve_csv_dialect` and
  `build_profile_source` are now file-access entry points. Registry 1.15.0 adds three reasons (see
  `docs/reasons.md`).
- A generate column accepts only the option keys its `type` reads. A config whose unknown or
  malformed option ran before because the generator ignored it is now refused with a
  `config.generate_*` code; deleting such a key changes that column's seed and generated output.
- A pipeline with `global_settings.dp` refuses a `type: reference` column with
  `distribution: fitted` (`dp_generate_fitted_fanout_unsupported`). Use `distribution: random` under DP.
- A generate run that keeps its output in memory is refused with `generation_budget_exceeded` when
  the output cannot fit the detected memory ceiling, instead of running until the host kills it.
- A source table with duplicate field names is refused with
  `TransformError(code="duplicate_source_field_names")` at every public entry, instead of an
  uncoded `KeyError`/`ValueError` or a silent out-of-core success.
- The local protected quarantine arena goes through the allocator: on POSIX an empty arena with a
  permissive mode is tightened to 0700 and accepted; one that already holds files is still refused
  (`arena_unsafe`).
- Generated numeric columns (an unformatted `sequence`, a faker provider that returns an int or a
  float) are typed int64/float64 instead of string, and Parquet output has numeric columns. A
  consumer that reads them as text sees a type change; convert with `generated_table_to_pandas`,
  or nullable integer columns print as `1.0`.
- A caller-named `temp_dir`, `staging_dir` or spill directory that already exists must be a real
  directory you own with no group or other access. One that holds files, is a symlink or is owned by
  another user is refused with `runtime.scratch_unsafe` (an empty open one is tightened to 0700). A
  caller-named `staging_dir` is now created without parents, so its parent directory must exist.

### Changed (numeric fidelity scale, FID-RANGE, 2026-11-10)

Numeric column similarity now divides the quantile error by the source interquartile range
(p75 - p25) instead of the source min-to-max range, so one extreme value no longer hides a wrong
shape. When that range is 0 it uses p95 - p05, then max - min. A constant column scores 1 when the
output quantiles match it and 0 otherwise. The old 1.0 floor is gone, so scores no longer depend
on the column's units. The report shape and method name do not change.

### Changed (generated numeric columns are typed, GEN-NUMERIC-TYPING, 2026-11-10)

Generated numeric columns are now typed int64/float64 instead of string: an unformatted `sequence`
and a faker provider that returns an int or float (pyint, pyfloat and similar). `derived`
arithmetic and `grouped_series` ordering now work on numbers. Cell text is unchanged for non-null
values; Parquet output has numeric columns. Formatted sequences (prefix, suffix, pad) and other
faker providers stay string. A column stays string when its values cannot be proven to fit int64
(a sequence whose last value overflows, an unbounded or oversized faker int provider), when a
custom provider overrides its name, or when any reader of it needs text: formula references,
aggregate input, group labels, window anchors, statistical conditioning, a `derived` expression
that uses it with `+`, `==` or `in` against strings, or a relationship whose paired column is not
generated with the same type.

An engine release containing this change must ship together with the CLI switch from
`table.to_pandas()` to `generated_table_to_pandas`, or nullable integer columns print as `1.0`.

#### Added: `generated_table_to_pandas`

`decoy_engine.generated_table_to_pandas(table)` converts a generated Arrow table to pandas with
nullable integer dtypes, so a nullable numeric column writes `1` and not `1.0`.

### Added (record library, engine side, LIB-L1a, 2026-11-10)

`decoy_engine.records` holds the envelope the CLI's local record library and the platform importer share: `build`,
`encode` and `decode` for `decoy-record/v1`, one canonical JSON form and content-addressed ids, a kind registry
(`evidence`, `run-result`, `sample-run/v1`, `scan-set`; `publication` and `checkpoint` reserved), the
`decoy-library-export/v1` codec and the `decoy-job-log/v1` header and reader. A record of an unknown kind or a later
major decodes to an opaque record or `RecordNeedsNewer` instead of an error. Seven reasons join the registry at
1.20.0: `runtime.record_invalid`, `runtime.record_corrupt`, `runtime.record_kind_reserved`,
`warning.library_write_failed`, `warning.job_log_write_failed`, `warning.library_degraded` and
`warning.library_delete_skipped`.

### Added (fitted reference snapshot checks, QA-FK-FANOUT E2a, 2026-11-09)

A `reference` column with `distribution: fitted` now has its `snapshot_file` read once and pinned
into the Plan, like a `statistical` column. Compile, `run_config_only_checks` and `plan_from_yaml`
refuse a fitted column with no `snapshot_file`, an unreadable snapshot, a snapshot with no fan-out
for the source column (including every DP snapshot), an invalid fan-out block, or `weights`,
`min_per_parent` or `max_per_parent` set. A loaded Plan whose manifest dropped the fitted snapshot
raises `plan.statistical_snapshot_not_pinned`. Messages name fields only, never a stored value. One
wrapper, `check_generate_snapshot_columns`, now runs the statistical and fitted checks at all three
sites.

### Added (fitted reference fan-out execution, FK-FANOUT E2b, 2026-11-10)

A `reference` generate column with `distribution: fitted` and a `snapshot_file` made with a fan-out block gives
each parent a child count drawn from the fitted degree histogram, instead of independent uniform picks. The
snapshot is read once at compile and pinned, so deleting or editing the file after compile changes nothing, and
seed derivation and the null mask never reopen it. The column takes the whole-table route. A `fitted` column
with no pinned fan-out stops with `reference_fanout_missing`, and child rows against an empty parent pool stop
with `reference_parent_pool_empty`. Other distributions generate the same cells as before.

### Added (host CPU probe, DuckDB thread cap and conservative budget, RUN-STREAM E1b, 2026-11-09)

`decoy_engine.detect_usable_cpus(*, fs_root=None, affinity=None)` is the platform's cgroup-aware core
count moved into the engine: the tightest quota on the cgroup path (v1 or v2), capped by CPU affinity,
or `os.cpu_count()` where the OS has no affinity call (macOS). A limit file that is present but
unreadable raises `ExecutionError` with the new `runtime.cpu_detection_failed` (registry 1.21.0).
`decoy_engine.resolve_conservative_ooc_budget_bytes()` returns 25% of the effective memory ceiling
through `resolve_budget(None)`; `resolve_ooc_memory_limit(None)` keeps its ceiling-minus-reserve default
for every other caller.

`run_pipeline(out_of_core_threads=...)` caps the DuckDB threads of the out-of-core route. The cap is bound
per run and read where each connection opens, so every nested connection gets
`max(1, min(cap or usable CPUs, memory_limit // 2 GiB))` threads. DuckDB thread sizing now uses usable
CPUs instead of `os.cpu_count()`. If the CPU limit cannot be read, a given cap is used in place of the CPU
term (so `out_of_core_threads` works around the failure); without a cap the error is raised. The connection settings actually applied are returned in
`quality_metrics["resources"]["out_of_core"]` (`thread_cap`, `applied`). The auto-chunk lane stamp gains
`native_thread_clamp` (`requested`, `applied`). `applied` is the native companion's own answer
(new `resolve_native_threads`, the resolver every kernel call uses), or None when the companion
or that symbol is absent. The cgroup membership, mountinfo parsing and mount-root translation the CPU probe and the memory
budget both need now live in one module, `execution/pipeline/_cgroup.py`. The memory budget finds its
cgroup directory through mountinfo like the CPU probe, so a mount that exposes only a subtree (a
container's cgroup namespace) is read at the right directory instead of falling back to host RAM.

### Added (CONFIG-EXPLICIT E2a: declared-columns module, registry 1.19.0, 2026-11-08)

`decoy_engine` exports `source_columns`, `declared_columns`, `check_columns_declared`,
`DeclarationRequest`, `PreparedDeclaredSources` and `prepare_declared_sources`: the pre-read
boundary that checks every source column is listed in the config. Registry 1.19.0 adds
`source_file.undeclared_column` and `source_file.undeclared_table`. No route calls the boundary
yet, so run behavior is unchanged.

### Added (`unique` and `unique_together` generate options, GEN-UNIQUE E2, 2026-11-09)

`unique: true` on a `sequence`, `categorical`, `faker` or `reference` generate column draws values with no
repeats, and `unique_together: [[a, b]]` on a table does the same for a pair of `reference` columns. Rows that
need more distinct values than exist stop the run with `uniqueness_impossible`, which names the table, column
and counts but never a value. List and dict categories, parent keys and provider outputs are compared by
equality, so they dedup instead of failing. Unique columns decline the window and pinned routes, and their
seen set counts toward the memory floor. A config without these keys generates the same cells as before.

### Added (`execution_mode="stream"`, RUN-STREAM E1a, 2026-11-09)

`run_pipeline(execution_mode="stream")` means "must stream". It runs as `auto` with one extra
requirement, and a job no streaming route can take is refused with the new
`runtime.streaming_unavailable` (registry 1.18.0) before any source passed in `sources` is read.
The size threshold does not apply, so a table of any size, empty included, takes the chunked lane. A
table needs a lazy source and a streaming sink. Parquet output keeps one row group per chunk, split at
pyarrow's 1,048,576-row writer cap, the grouping `ParquetWriter.write_table` gives each chunk of a
`--chunked` run; the 256 MiB early cut stays an `auto` rule. A job with FK edges runs as one lane unit
per table when every mask table passes the complete chunked compatibility gate. If the gate rejects it,
the job takes the out-of-core route only when that route accepts the job and the FK dtype hazard is
clear, and is refused otherwise. `auto` routing, its threshold and its row-group rules are unchanged.
An empty source under `stream` writes an empty file with the source schema, as base `--chunked` does; the resident run types the empty columns differently (plan G6).

### Changed (fidelity scores null-rate drift, GEN-FIT-SHAPE E3, 2026-11-09)

Each `quality-fidelity/v1` column entry gains `value_similarity` (the score as before) and
`missing_value_similarity` (`1 - |source null rate - output null rate|`, `null` when either side has no
rows). `similarity` is the value score times the missing score, so a column that lost its nulls no longer
scores 1.000; when the rates match, `similarity` is exactly the old number. `empty` and `kind_mismatch`
entries stay out of the aggregate but report the missing score. If either snapshot carries a `dp` block the
missing score is reported and not applied, because a DP null count is noise. The null fraction itself is now
the public `decoy_engine.quality.snapshot_null_fraction`, the one place that count and zero-row rule live.

### Changed (generate uniqueness groundwork, GEN-UNIQUE E1, 2026-11-09)

No generated-cell changes. Groundwork for `unique` generate columns: the config-time checks (`config/_generate_unique.py`),
`unique_set_bytes`, `parent_keys` and `pool_opted_out` land unwired, and `unique_capacity_ok` takes a
`null_reusable` flag. The masking pool's `uniqueness_impossible` refusal now comes from the shared
`raise_uniqueness_impossible` builder, so its message names counts only and its wording changed; the code is
the same. A golden test pins generated cells, Plan config and seed fingerprints for configs without the new keys.

### Changed (fitted generation keeps nulls, blanks, precision and resolution, GEN-FIT-SHAPE E2, 2026-11-09)

A `type: statistical` column whose snapshot carries a `cell_format` block (every `decoy fit` after E1)
now reproduces the source shape. Generated nulls follow the source null rate unless the column sets
`null_probability`, which then owns the nulls (`0` included). A freetext column keeps its blank fraction
and never emits an empty string otherwise. Numbers are rounded to the source decimal places, and a whole
number column comes out as `int`. Datetimes are floored to the source resolution; day resolution emits
`datetime.date` (Parquet `date32`). An all-null source column (kind `empty`) generates all nulls instead of
being refused. A fitted column's Arrow type now comes from its spec, so an all-null window keeps it.
`generate_rows` also stops failing on a column of `null` type when it meters bytes. A snapshot without
the block, every DP snapshot included, generates byte-identical output. The malformed-block refusal is
`plan.statistical_cell_format_invalid`. The `gen.statistical_per_row` draw-site entry is re-pinned: the
fitted path adds a blank draw and a null draw after the value draw.

### Added (fitted cell format in snapshots, GEN-FIT-SHAPE E1, 2026-11-09)

`compute_distribution_snapshot(..., cell_format=True)` adds an optional `cell_format` block to each
column of a `distribution-snapshot/v1`: `decimal_places` for numeric columns, `resolution` for datetime
columns and `blank_count` for freetext columns (categorical and empty columns carry `{}`). The block holds
counts and fixed names only, never a cell, so the redacted fit writes it for sensitive columns too, after
the redactor nulls any member it does not recognise. `distribution_snapshot_document` (`decoy fit`) now
passes the keyword, so new fits carry the block. The keyword defaults to `False`: a call without it, and
every snapshot written before this, is byte-identical. Generation does not read the block yet.

### Added (reason codes for generate uniqueness, 2026-11-09)

Registry 1.17.0 adds four identities for GEN-UNIQUE: `config.generate_unique_conflict`,
`config.generate_unique_domain_too_small`, `config.generate_unique_unsupported` and
`plan.pinned_unique_pair_unsupported`. Nothing raises them yet; the checks land with GEN-UNIQUE E1 and E2.
Existing identities keep their numbers.

### Added (reason code for fitted cell format, 2026-11-09)

Registry 1.16.0 adds one `plan` identity, `statistical_cell_format_invalid`, for a malformed `cell_format`
block in a statistical column's snapshot entry. Nothing raises it yet; the decoder lands with GEN-FIT-SHAPE E2.
Existing identities keep their numbers.

### Changed (generate-column options are validated, registry 1.13.0)

A generate column now accepts only the option keys its `type` reads, and checks their static
values when the config is parsed. An unknown key (`weigths`) is refused with
`config.generate_option_unknown` at `tables[0].generate_columns[0].weigths`; a wrong type, an out of
range value, bad weights (negative, non-finite, zero total, or a count that differs from the
categories), an unparsable formula, or a distribution outside `random`, `weighted` and `sequential`
gets its own `config.generate_*` code. All problems on a column are reported together, and none of
the messages quote a submitted value. Two generate columns with one name in a table are refused with
`config.generate_column_duplicate`. A missing required key is now pydantic's `missing` at the key,
and `pooled` on a non-faker column is reported as `config.generate_option_unknown`. The old
`ConfigRuleError` texts for these are gone.

Pre-GA hard change: a config that carried an unknown or malformed option, and ran because the
generators ignored it, is now refused. A valid config dumps, hashes and generates byte for byte as
before. Because unknown keys were part of the column fingerprint, deleting a now-refused stray key
from a column changes that column's seed and generated output. The JSON schema for a generate
column is closed per type, so editors and `decoy schema` flag a typo-shaped key. The faker
locale, provider and kwargs names, category typing and sibling references are plan checks and
land separately.
### Added (reason codes for reference fan-out, 2026-11-09)

Registry 1.14.0 adds six reason identities for fitted reference fan-out: `plan` gets
`dp_generate_fitted_fanout_unsupported`, `reference_fanout_conflict`, `reference_fanout_invalid`,
`reference_fanout_missing` and `reference_parent_pool_empty`, and `quality` gets `fanout_column_unknown`.
Existing identities keep their numbers.

A pipeline with `global_settings.dp` now refuses a `type: reference` column set to `distribution: fitted`
with `dp_generate_fitted_fanout_unsupported`, because the exact source degree histogram must not reach DP
output. The check reads only the config. It runs in `compile_plan`, `run_config_only_checks` and the load
of a serialized Plan, before any snapshot is read or decoded, so a missing, unreadable or malformed
snapshot cannot replace it with a file, digest or JSON error. Use `distribution: random` under DP.

### Added (pipeline `name:` and `is_valid_pipeline_name`, registry 1.12.0)

`PipelineConfig` accepts an optional top-level `name:`. It is a strict string: a non-string, or a
string that fails the name rule, is refused with `config.pipeline_name_invalid`. The error message and the
`PipelineConfigError` from `parse_pipeline_config` carry no submitted text; pydantic's own
`errors()` list still holds it under `input`. A config without `name:` dumps and hashes byte-for-byte as before; the
field is left out of the dump while unset. `name` is also left out of `Plan.pipeline_config_hash`,
so renaming a pipeline does not change it. `decoy_engine.is_valid_pipeline_name(value)` is the one
rule: 1 to 64 characters from `[A-Za-z0-9_.-]`, starting with a letter or digit, not ending in a
dot, and not a Windows device name (`CON`, `PRN`, `AUX`, `NUL`, `COM1` to `COM9`, `LPT1` to `LPT9`,
any case, any extension). `COM0` and `LPT0` are allowed. The CLI uses it for folder names and
file stems, so there is no second copy of the pattern.

### Added (run_pipeline quarantine_path)

`run_pipeline(..., quarantine_path=None)` takes the path the quarantine JSONL is written to and uses it
in place of `quarantine.output_path` for that run. The value must be a `str` or `None`; anything else
(a bool included) raises `ExecutionError` with code `invalid_execution_knob` before any source is
read. The plan and its config hash are built from the config as given, then the routes see a copy with
only that path replaced, so the hash and the caller's dict do not change. It has no effect when the
config has no `quarantine` block. The call signature gains one keyword-only parameter.

### Added (profile_relationships_from_config)

`decoy_engine.profile.profile_relationships_from_config(relationships_config)` returns the config's
`relationships:` block as a tuple of profile-layer `Relationship` objects, one per child, without
profiling a source. It replaces the private `_build_relationships`, which is removed. An unequal
composite column count, or an empty column list, raises `ValueError` from `Relationship`. `profile_source` uses it.

### Changed (library NullHandler on the engine logger)

Importing `decoy_engine` attaches one `logging.NullHandler` to the `decoy_engine` logger, so engine
warnings no longer reach stderr through Python's last-resort handler. Reconfiguring the logger keeps
that handler (exactly one), and closes and replaces only the handlers the engine itself created from
an earlier config. Handlers the host program attached to the `decoy_engine` logger are left in place, except extra `NullHandler`s, which are deduplicated to one.

### Changed (no default engine log file)

The engine logger no longer writes `logs/decoy_engine.log` into the current folder when the logging
config has no `file`. Console output is unchanged. A caller that wants a file passes `file`, as before.

### Added (generation capacity floor, 2026-11-09)

A generate run that keeps its output in memory is now refused when the output cannot fit, instead of
running until the host kills it. `run_generation` and `estimate_job_capacity` share one lower bound,
`generation_floor_bytes`: each column is priced from its declared Arrow type (fixed-width types at
their bit width, variable-width types at one int32 offset per row), or at 8 bytes per row when the
plan runs the legacy whole-table path. The bound is compared with the whole detected memory ceiling
(cgroup limit, else host RAM), never the 25% planning budget, so a run that fits is not refused.
`run_generation` raises `GenerationBudgetExceeded` (`generation_budget_exceeded`) before any provider
runs; the message holds byte counts and the table name only. It is skipped when `budget_bytes` is
set (the ledger refuses first), when an eligible plan streams to a bounded sink, and when memory
cannot be detected. `estimate_job_capacity` returns `INSUFFICIENT` with the same code and integer
`needed_bytes` and `available_bytes` for a config with generate tables, before any source is
profiled, against its `budget_bytes` override when given (validated and raised to the route
minimum exactly as the run does); `UNKNOWN` when memory cannot be detected. Repeated generate-column
names are priced once, as the legacy path keeps one column per name.
`decoy_engine.errors.CAPACITY_REASON_CODES` lists the three codes a capacity check can report.

### Added (fit snapshots withhold sensitive values, 2026-11-08)

`decoy_engine` and `decoy_engine.profiling` export `distribution_snapshot_document(df, *, include_values=False,
joint_columns=None, profile_row_cap=None, ...)`, the snapshot to write to disk. It is
`compute_distribution_snapshot` (which stays raw for in-memory callers) with every value-sensitive
column's cell values removed, using the same sensitivity rule as `profile_document`. A sensitive
categorical column gets an empty `top_values` and its whole count in `other_count`; a joint that
names one gets an empty `cells`; a numeric column gets one bin whose two edges sit outside every
source cell (or the fixed bin `-1.5` to `1.5` when the range is too wide to pad) and no `mean`,
`std` or quantiles; a datetime column keeps its `year_bins` with `min` and `max` moved to the year
before the first and after the last, held within years 1 to 9999. The document gains `value_policy`
(`flagged-redacted/v1`, or `raw` with `include_values=True`) and `redacted_columns`, two optional
top-level keys that `distribution-snapshot/v1` readers ignore.

Generation reads that marker. A `type: statistical` column that would sample categories from a
redacted source column, or use one as `condition_on`, now fails at validate and at load with the new
`plan` reason `statistical_snapshot_values_redacted` (registry 1.11.0). The message says to use a
faker or pattern generator, or to re-fit with `--include-values` and set `allow_real_categories:
true`. A `raw` snapshot is not refused here but still needs that opt-in, a snapshot with a missing,
unknown or ill-typed marker is refused for categorical and conditional columns, and a snapshot with
no marker (written before this change) loads as before. Numeric and datetime columns of a redacted
snapshot still generate; the fidelity gate reports a redacted numeric column as not comparable
(`no_quantiles`).

### Added (check a DP fit request without data, 2026-11-08)

`decoy_engine.quality.check_dp_fit_request(column_schema, *, epsilon, delta, numeric_bins=10)` runs the
checks `fit_dp_snapshot` makes before it reads a row: the epsilon, delta and bin count, the column schema,
the derived bin edges, then the proof-stack gate. It raises the same typed error the fit would, in the
same order, so a malformed request keeps its own code on an uncertified host and a valid one raises
`dp_platform_uncertified` or `dp_stack_uncertified` without any data. `fit_dp_snapshot` calls the same
private preparation, so behavior and error codes of the fit do not change.

### Fixed (generated columns with identical settings no longer repeat each other)

Generated columns with identical settings used to get identical values in every row, with or
without a master key: two `first_name` columns, two `date_between` columns, two categoricals with
the same categories, and statistical columns fitted from independent source columns (correlation
near 0.9 instead of near 0). The per-column draw stream now derives from the job seed (or master
key and label), the strategy config, and the column identity (table name plus column name).
Adding a column or growing `row_count` still leaves the other columns unchanged.

Output changes for existing seeds and keys. This is accepted before GA and there is no opt-in to
the old seeding. Renaming a column or moving it to another table now changes its values. The
`_legacy_column_name_seed` column option is removed. Grouped-series, windowed-date and group-key
columns derive their namespace from the same table and column identity, so a column of the same
name in two tables no longer shares a stream.

### Changed (stage creators restore owner bits; ownership check reads the effective user)

Directory and private-file stages made through `RootedFileAccess` outputs now restore the owner
bits a restrictive umask stripped: a stage directory is 0700 and a private stage file is 0600 under
any umask, 0777 included, where such a stage was born unusable before. Public stage modes still
follow the umask. The protected-directory ownership check (`runtime.scratch_unsafe`) now compares
the directory owner with the effective user id instead of the real user id; the engine does not
run set-uid, so the two agree.

### Added (value redaction for saved scan documents, 2026-11-08)

`decoy_engine` and `decoy_engine.profiling` export `profile_document`, `redact_profile_dict` and
`is_value_sensitive`. `profile_document(profile)` is `ColumnProfile.to_dict()` with the cell values
of every value-sensitive column removed: `min_value`, `max_value`, `mean_value`, `date_min`,
`date_max`, `mode_value` and the distribution `min`, `max` and `mean` become `null`,
`sample_invalid` and detector `sample_misses` become `[]`, and top-value text, distribution labels
and sentinel value and note text become `"[redacted]"`, so counts, rates and array lengths are kept.
A column is value-sensitive when any detector fired, its `pii_score` is at least 0.6, or it is
near-unique; a loaded document with a missing or ill-typed input counts as sensitive. The document
gains `value_policy` (`flagged-redacted/v1`, or `raw` with `include_values=True`) and
`redacted_columns`. `redact_profile_dict` applies the same rules to a loaded document and ignores
any marker it already carries. `to_dict()` is unchanged and still returns the raw form. Every field
reachable from `ColumnProfile` must be classified in `profiling/_value_redaction.py`; a sentry fails
on a new unclassified field.

### Changed (row directories use the protected allocator)

The out-of-core spill root and its subdirectories, the isolated-run work root, and the Postgres
snapshot spill directory now come from `protected_scratch_dir` / `open_protected_dir`. A
caller-named `temp_dir`, `staging_dir` or spill directory that already exists must be a real
directory you own with no group or other access: an empty open one is tightened to 0700, one that
holds files, a symlink or a foreign-owned one is refused with `runtime.scratch_unsafe`. A caller-named
`staging_dir` is created with `open_protected_dir(create=True)`, so its parent must exist.
### Added (SCAN-MULTI S1a: `scan_sources` and `scan-set/v1`, 2026-11-08)

`scan_sources(sources, *, tables=None, sample_rows=10_000, strategy="head", file_access=None)`
scans many declared tables in one call, one table in memory at a time, and returns a `ScanSet`.
`scan_set_to_dict(scan, detail=False)` writes the value-free `scan-set/v1` document, defined once
by `ScanSetCore` (`ScanSetCoreRead` ignores unknown fields). The core holds counts, rates, type
labels, detector ids and column names. Names come from the producer's header text, and a header
the guard flags as data is written as `c0..cn`; a misdeclared header the guard cannot detect is
the stated limit. `detail=True` adds each table's `ColumnProfile` dict and can hold cell values.
An invalid source descriptor is a `PipelineConfigError`; a failed read is a `ScanSourceError`
(`runtime.scan_source_failed`); coded engine errors pass through. For a CSV with
`has_header: true` the scan flags a first row that looks like data
(`warning.scan_header_suspect`); for a local CSV scanned with `head` or `full` it counts values
with a leading zero per column. Two new `warning` reasons (`scan_header_suspect`,
`scan_key_type_mismatch`), one `runtime` reason (`scan_source_failed`, the fixed identity of
`ScanSourceError`) and one `config` reason (`endpoint_url_invalid`, the refusal of a bad S3
`endpoint_url`), registry 1.10.0. `S3Source.endpoint_url` accepts only an http or https URL with a
host and refuses userinfo, a query, a fragment and their percent-encoded forms. `read_csv_source`,
`resolve_csv_dialect` and `CsvDialect` are also exported from `decoy_engine.profile`.

### Added (SCAN-MULTI S1b: declared-relationship integrity facts, 2026-11-08)

`scan_sources` takes `relationships` (declared `RelationshipConfig` dicts), `integrity=True` and
`spill_dir=None`. For each declared relationship it returns `RelationshipFacts`: parent rows,
parent rows with a null key part, parent duplicate excess over complete keys, and per child the
rows, null-key rows, orphan rows and distinct orphan keys. A null child key is not an orphan.
Only key columns are read, from local files, and the anti-join runs in DuckDB under a memory limit
with its spill in a `protected_scratch_dir` directory removed on every exit. CSV keys are read as
text; a parent and child key type difference gives `key_type_mismatch`, a
`warning.scan_key_type_mismatch` and no counts; a relationship that names a cloud table is
`skipped_cloud`. No key value is ever returned. `read_csv_source` gains the keyword-only `columns`
projection (returned in the order given); `connect_duckdb` is exported from `decoy_engine.execution`.

### Fixed (QA row 24d: shuffle determinism, 2026-11-08)

`shuffle` without `deterministic: true` drew from an unseeded generator, so two runs with the
same config, seed and mask secret gave different output. That mode is the default, so plain
`strategy: shuffle` (as in the GDPR template) did not repeat. It now draws from the mask key
with the job seed and the table and column names bound in, and repeats across processes. Its
output changes once. The multi-table split no longer holds a table whole because of it.
Without a mask secret the mask key is the job seed, so anyone with the config and the output
can recompute the permutation and undo it, as with every keyed strategy; set a secret
(required at GA) when that matters.

### Changed (value-free config errors, converter, 2026-11-08)

- `decoy_engine.parse_pipeline_config(raw)` is the one route from a mapping to a `PipelineConfig`.
  A failure raises `PipelineConfigError` with `problems`, a tuple of `ConfigProblem(code, location,
  text)`. `location` keeps config keys, source, table and column names and list indexes
  (`tables[0].name`); `text` comes from a fixed table keyed by Pydantic error type. The submitted
  value, the discriminator tag echo and a plain `ValueError` message never appear. `validate_config`
  and `override_sources` use the same route.
- `PipelineConfigError` no longer sets `__cause__` (its docstring said it did): the Pydantic error
  holds the submitted values. It gains `problems`; the unused `validation_error=` argument is gone.
- Validator text is shown only for the new `ConfigRuleError` (name-only or fixed messages). The
  config rule validators (tables, columns, sources, targets, subset, fixed-width layout,
  quarantine) now raise it, so `validate_config` names the broken rule again (for example the CSV
  dialect). The quarantine trigger message no longer echoes the submitted trigger. A registered
  `PydanticCustomError` code shows the reason's summary.
- `validate_config` reports a YAML syntax error as `could not parse YAML: invalid syntax at line N,
  column M` (was `Failed to parse YAML: <PyYAML text>`, which echoed the offending line).
  `decoy_engine.safe_output.yaml_error_text` holds that text.
- New public names: `parse_pipeline_config`, `ConfigProblem`, `ConfigRuleError`.

### Fixed (class sweep B1: end anchors and facade imports, 2026-11-08)

Sixteen internal `re` patterns ended with `$`, which also matches before a trailing newline;
they now end with `\Z`. This covers the Postgres snapshot identifier and type patterns, the
secret-provider version patterns, the NPI checksum, the DuckDB memory limit, the Arrow dtype
labels, the ISO-date sentinel and the column-name hint patterns. A value with a trailing newline
no longer matches. `decoy_engine.reasons` also exports `COUNT_KEYS`, `MAX_COUNTS` and
`is_count`, so progress, safe-output and telemetry code reads the public facades.

### Added (init wizard E3: keyed columns of a config, 2026-11-08)

`decoy_engine` and `decoy_engine.secret_providers` export `keyed_columns_for_config` and
`KeyedColumn`. They list each config column that needs the mask secret as table, column and
strategy, in config order, skipping generate tables. `secret_requirements_for_config` now walks the
config through the same private walk, so the two cannot disagree; its result is unchanged. A
composite parent key still needs the secret and is not listed. The `GlobalSettings` docstring no
longer claims a `job_seed` fallback for a keyed plan without a secret.

### Fixed (slice 0 item 3: derived expression visibility, 2026-11-01)

- A `derived` expression now sees exactly the columns it references, read by real column
  name. Before, the row context came from pandas `itertuples()._asdict()`, which renames a
  column whose name is not an identifier or starts with an underscore to `_<position>`: an
  expression `_1 + 0` could read an undeclared column at position 1, and a declared `_total`
  could not be read at all.
- A per-row `derived` failure no longer echoes the cell value: the text is the output
  column, the row index and a fixed reason word, with nothing chained. In mask execution it is
  `ExecutionError(code="derived_evaluation_failed")`; a reference missing from the frame is
  refused once before any row with `derived_ref_missing` (two new `runtime` reasons, registry
  1.9.0).
- A source table with duplicate field names (caller Arrow tables, `LazySource` footers,
  `source_loader` tables, non-CSV declared descriptors, chunks from any iterator) is refused
  with `TransformError(code="duplicate_source_field_names")` at the earliest point of every
  public entry, before routing, profiling and any pandas conversion, instead of an uncoded
  `KeyError`/`ValueError` or a silent out-of-core success. `run_pipeline_isolated()` refuses
  in the child, so config-only refusals win as in process; a duplicate table that Parquet
  cannot serialize still fails at serialization. The message names the table and a count,
  no longer the duplicated names.

### Fixed (value-free FK key and pandas-ingest attribution errors, 2026-11-02)

Four `ExecutionError` messages quoted a key or a source cell, and a normal `PandasExecutionAdapter`
or `run_pipeline` job reached each one. Each message now names the table and column only:

- `fk_nullable_int_array` (`out_of_core_fk_key_dtype_unsupported`): a resolved FK key above the
  UInt64 range or below the Int64 range (e.g. a categorical parent result) used to be printed, and a
  uint64 orphan beside a negative resolved key used to append pandas' text (`Python integer ... out of
  bounds for uint64`). The message is now `FK output column <table>.<column>: a resolved key exceeds
  the UInt64 range` / `is below the Int64 range` / `cannot share one lossless nullable UInt64 array`,
  raised with no cause or context. The function takes keyword-only `table` and `column`.
- `to_pandas_fk_safe`: the ingestion backstop no longer appends the Arrow error or the Arrow type.
- `full_frame_value_unrepresentable` and `chunked_passthrough_value_unrepresentable` no longer append
  the pandas/Arrow conversion error (`Value 3001 has non-zero nanoseconds`, `year 12921 is out of
  range`). The full-frame error's chain is suppressed; the chunked error keeps the conversion error as
  its `__cause__` for diagnosis.

### Fixed (value-free discovery, subset-seed and derived-expression errors, 2026-11-01)

Several public error texts forwarded library or engine text that can quote a source cell, and that
text reaches API responses and job logs through `str(exc)`. Each one now carries a fixed message per
failure class and no cause or context chain:

- `run_discovery_sql`: `DiscoverySqlError` no longer includes DuckDB's text (a failed cast quoted the
  string, e.g. an SSN). Its message is one of `SQL_CONVERSION_FAILED` (conversion, out of range,
  invalid input), `SQL_NOT_EXECUTABLE` (parser, binder, catalog) or `SQL_FAILED`, under both the
  ambient and strict policies. An execution error at the fetch step under the ambient policy used to
  escape as a raw `duckdb.Error`; it is now a `DiscoverySqlError`, as at the execute step. A
  statement DuckDB cannot parse used to raise a raw `ParserException` from the statement-kind check;
  it is now `DiscoverySqlError(SQL_NOT_EXECUTABLE)`. Memory and policy failures under a strict policy
  still keep their class.
- `select_seed_rows` (`SubsetConfigError`): `subset_seed_key_type` names the table, the key column
  and its type instead of quoting Polars' text with the mismatched keys, and neither an explicit-key
  nor a filter-literal refusal chains the conversion error as its cause or context. `subset_seed_key_uncanonicalizable` names
  the key column and a reason chosen by reason code (float, timezone-naive datetime).
- `_canonicalize_source` (`GenerationError`, `float_canonicalization_unsupported`,
  `timezone_naive_datetime`) no longer formats the value with `!r`.
- Derived expressions: a row-evaluation failure gives the column and row with a closed-set reason
  instead of the evaluator's text, and the `slice()` argument error names the argument's type, not
  its value.

### Added (SCAN-ML M1: optional ML detector config, status and loading, 2026-11-07)

`pre_scan.detectors` and `post_scan.detectors` choose between `regex` (always on), the lgbm
`classifier` and spaCy `ner`; `post_scan` also gains `ner_model`, `ner_findings` (`warn` or `fail`)
and `dismissed`. A field equal to its default stays out of the dump, so existing configs keep their
dump and hashes. `decoy_engine` exports `ModelRef`, `ModelStatus`, `classifier_status`,
`ner_status`, `load_detectors`, `ModelUnavailableError`, `PreScanConfig` and `Dismissal`.
`load_detectors` loads every requested model strictly and raises `ModelUnavailableError` rather than
return a regex-only set. `ensure_ner_available` now checks the model name, accepts only an installed
model distribution (a module such as `os` is refused and never imported), and refuses a model built
for another spaCy minor (`provider.ner_model_incompatible`), at validate time instead of at load.
`ModelPackLoadError` carries a `cause`. `detection/_ner_rate.py` holds the shared NER cell sample
and rate. NER scores free-text columns only (median of 3 or more whitespace tokens per sampled
cell) and flags a column at a 0.211 share of cells. A plan check that re-wraps a registered config
or provider refusal now reaches consumers as that reason instead of `decoy.unregistered_reason`; a
code registered in the raising family's own namespace keeps that family's record. Registry 1.8.0
adds seven reasons (see `docs/reasons.md`). Nothing runs a model yet: the pre-scan, post-scan and
route changes are later slices.

### Added (protected directories)

`decoy_engine.protected_scratch_dir` and `open_protected_dir` are the one allocator for directories that
hold Decoy's own rows. Directories are owner-only from creation, an existing directory is reused only when
it is a real directory owned by the caller with no group or other access, and a failure never falls back.
Two reasons join the registry at 1.7.0: `runtime.scratch_unsafe` and `runtime.scratch_acl_failed`.

Behavior change: the local protected quarantine arena goes through the allocator. On POSIX an empty arena
with a permissive mode is now tightened to 0700 and accepted. A permissive arena that already holds files is
still refused (`arena_unsafe`).

### Added (strategy catalog)

`decoy_engine.strategy_catalog()` returns one `StrategyInfo` row per scalar strategy, sorted by name, with its
`StrategyOption` list. Each row says whether a namespace is required, whether the strategy is join-safe
(`hash` and `fpe`), whether it is offered at the wizard's `edit` prompt, and where each option lives in a column
entry (`column`, `provider_config` or `provider_config.ner`). `StrategyInfo` and `StrategyOption` are exported too.

## [0.19.0] - 2026-11-07

### Breaking for consumers (since v0.18.0)

- `run_pipeline`, `run_pipeline_isolated`, `run_mask_pipeline_chunked`, `run_mask_chunked`, `run_native_or_oracle_chunked` and `compile_plan` now refuse a config with `subset:` set (`config.subset_run_unsupported`, registry 1.6.0) instead of masking the full sources; run `run_subset` first.
- `PLAN_VERSION` is 3 (was 2). A plan this engine writes carries `version: 3`, which a 0.18.0 engine cannot load; this engine still loads a version-2 plan. For a config that does not use declared casting, the version line is the only change.
- Reason registry `1.2.0` -> `1.6.0` (893 -> 1006 identities). Consumers that enumerate or map reason codes take the new identities; none was removed or renamed.
- A headerless CSV refusal starts with its code and names the source table, not the file: `source_file.column_count_mismatch: source customers line 3 has 4 fields but column_names declares 3`. A consumer that prints the code apart from the message shows it twice; one that matched the old text must match the code.
- A `column_names` that is not a list or tuple of strings is refused by `CsvDialect` and `resolve_csv_dialect`. The `FileSource`, `S3Source` and `GCSSource` validation errors and `validate_config` no longer carry the submitted value or the chained pydantic error.
- Subset explicit keys and filters refuse a lossy cast with the coded `subset_seed_key_type` instead of selecting the wrong rows, and a non-finite `Decimal` bound (NaN, sNaN, Infinity) is refused on every operator. A caller that passed such a key or bound and got rows back now gets a refusal.
- GCS errors have new text and, for some failures, new classes. Every connector call and every GCS profile read (`GcsParquetSource`, `GcsCsvSource`) now ends in a `TransientError` or `PermanentError` with fixed text (for example `GCS bucket or object not found`, `GCS permission denied`, `GCS transient network or service error`); the SDK message, bucket and object name no longer appear. `google.auth` transport and timeout errors map to `TransientError` (they were `PermanentError`), other `google.auth` errors map to `PermanentError("GCS credentials unavailable or invalid")`, and a profile read that raised a raw `google.api_core` or `requests` exception now raises one of those two. A consumer that caught the Google exception types or matched the old `GCS not found: ...` text must catch `ConnectorError` subclasses instead.

### Added (F34: the canary span check types, 2026-11-02)

`decoy_engine.verification.canary` is public: `CanarySpanReport` and its finding, status and completion types, the
closed enums, `CanaryVerdictPolicy` with `derive_status` and `compose_reasons` over a generated 32-row
`POLICY_TABLE`, and three fixed exceptions that carry no message (`CanarySpanReportInvalid`, `CanaryPolicyInputError`
and the artifact read failure). Twelve canary reasons are registered (registry 1.3.0, each `since="1.3.0"`).
`CanarySpanReport` does not yet cross-check its status against its own counts; the report builder must do that.
Canary span text is normalized for comparison, and Arrow cells render by type with strings compared through the
binary view, so equal values compare equal across readers.

### Added (F31: `decoy_engine.safe_output`, 2026-11-03)

`SafeEvent` holds only exact, bounded fields (a registry reason, a closed exception label, an approved step name,
closed counts and flags) so an event carries no exception text and no cell value. `safe_error_type` labels an
exception by exact type, and `phase.error_result` now takes its `error_type` from that table. The widening of the
label domain is additive.

### Added (F30: `decoy_engine.telemetry`, 2026-11-03)

`SpanRecorder` pairs phase events into `SpanRecord`s under the closed `decoy-telemetry/v1` vocabulary
(`TELEMETRY_SCHEMA`, `SPAN_NAMES`, `ATTRIBUTE_KEYS`, `RESOURCE_KEYS`). Phase names are closed, reasons are
registry-checked and error labels are exact-type safe labels; no value, path or message reaches a span attribute.
The engine imports no OpenTelemetry package. The caller owns the SDK, the exporter and the flush.

### Added (reason registry 1.5.0: platform and safe_output namespaces, 2026-11-04)

The `platform` namespace (69 identities) and the `safe_output` namespace (`invalid`, `legacy_withheld`) join the
registry, 71 identities in all, for the safe-output boundary. Summaries carry no value, path or expression.

### Security (isolated-run payload, 2026-11-04)

`run_pipeline_isolated` writes its payload through the output-transaction API with a private label, so the file is
mode `0600` from creation on both the ambient and the strict file-access paths. Errors from that write are
value-free.

### Fixed (NER extra, 2026-11-06)

The `[ner]` extra declares `click>=8.1,<9`, which spaCy imports and nothing else installs any more, so a fresh
`ner` install failed at `import spacy`. The model wheel is pinned by URL and sha256 (`NER_MODEL_WHEELS`) and the user
docs install it from that pin instead of `spacy download`.

### Added (RESULT E1: the run-result model, 2026-11-06)

`decoy_engine.RunResult` and `RunResultRead` define the frozen `decoy-run-result/v1` document (one record per
`decoy run`), `RUN_RESULT_SCHEMA` names its tag, and `derive_outcome` is the one place that turns a failure
category, delivery state and blocking check into a run status and exit code, using the caller's exit map.
`pipeline_config_hash` exports the compiler's semantic config hash. `ReasonRecord.parse_payload` is now the one
reason wire-compatibility parser; `from_payload` delegates to it, and it also returns the registry version the
writer stamped. No registry change.

### Security (locked dependencies, 2026-11-06)

`uv.lock` moves eight packages to the lowest release that clears their advisories, so the `security.yml`
audit finds nothing on CPython 3.10, 3.11 and 3.12: anyio 4.14.1 to 4.14.2 (PYSEC-2026-4023, -4024, -4025),
certifi 2026.6.17 to 2026.10.18 (PYSEC-2026-4320), cryptography 49.0.0 to 50.0.0 (PYSEC-2026-3552),
pyasn1 0.6.3 to 0.6.5 (PYSEC-2026-3455, -3456, -3457), setuptools 82.0.1 to 84.1.0 (PYSEC-2026-3447,
GHSA-xmj3-9gf7-h52w), soupsieve 2.8.4 to 2.9 (PYSEC-2026-4170, -4171), urllib3 2.7.0 to 2.8.0
(PYSEC-2026-4175, -4176, -4177) and werkzeug 3.1.8 to 3.1.9 (PYSEC-2026-4312). `pyproject.toml` ranges do not
change. `_CERTIFIED_STACKS` gains one 3.10.20 row for the new lock profile and keeps every released row.
Operators who route S3 or GCS through an HTTPS proxy: urllib3 2.8 takes proxy TLS settings only from
`proxy_ssl_context`, and destination client certificates no longer apply to a forwarding proxy.

### Added (F06: declared parsing, casting and quarantine, 2026-10-29)

A column can now declare `logical_type`, `parse_format`, `sentinel_to_null`, `error_policy` (`fail`, `null`,
`quarantine`) and `output_format`. The engine owns one versioned contract (`decoy_engine.contracts.declared_casting`,
catalog version 1) and one casting boundary (`decoy_engine.declared_casting`): exact strings, strict integers,
exact `Decimal` (precision 1..38, no float, no rounding, a pinned `decimal` context), restricted dates
(`%Y %m %d`, no locale), explicit currency, ASCII overpunch, EBCDIC zoned decimal and COMP-3. Sentinels become
null before parsing and are counted apart from source nulls; counts and every failure are value-free and use
registered F29 reasons (`registry_version` 1.4.0, 29 new identities, after F34's 1.3.0). Fixed-width layouts gain
`exact_record_width` (default off) so an over-length record is a framing error.
`run_pipeline(quarantine_runtime=...)` takes a protected-quarantine runtime; the local reference sink writes
Fernet-encrypted, `0700`/`0600`, finite-retention artifacts and the run returns a portable
`ExecutionResult.quarantine_access` token. `PLAN_VERSION` is now 3 (the only YAML change for configs that do not
use the feature is the version line; a version-2 plan still loads). Declared columns run on the full-frame,
chunked, sequential, out-of-core, mixed and unified-slice routes through one batch-shaped casting kernel; a route
that lacks a needed capability refuses before reading the source (`declared_cast_route_unsupported`) and `auto`
routing never selects it. CSV readers keep declared columns as exact lexemes (no inference, no default NA
conversion). The quarantine seal is the last failure-capable step of a run, a sealed artifact is discarded if the
run then fails, retrieval tokens are bound to the run (`QuarantineAccessContext(owner, run_id)`), protected records
carry full F29 `ReasonRecord`s, and the raw row reopens with its Decimal / date / datetime types intact.
A failed discard after the seal is reported as the registered `protected_quarantine_cleanup_failed` with the
artifact's recovery identity, and a declared job that falls back to a less bounded route lists the refusal under
`quality_metrics["execution"]["declared_route_refusals"]`. The out-of-core typed staging copy is named by
the engine (`s0000.typed.parquet`, never the table name) inside an engine-made per-run root, and is read back
through a scratch reader, so it runs under a strict file-access policy. The local quarantine store retries short
writes and is ambient-only (`arena_needs_ambient_policy` under a strict policy). See
`docs/declared-casting.md` and `docs/security/protected-quarantine.md`.

### Added (CLI-DIALECT: one public CSV source reader, 2026-11-06)

`decoy_engine.read_csv_source(path, dialect, *, table, dtype=None, nrows=None, chunksize=None,
file_access=None, field_key="source.path")` reads a CSV source under its declared dialect. `CsvDialect`
(`has_header`, `column_names`, `delimiter`) and `resolve_csv_dialect(descriptor)` turn a source descriptor into
that dialect, with the schema defaults. With the default dialect and `dtype=str` the frame equals
`pd.read_csv(path, dtype=str)`. A headerless file is width-checked first; `chunksize` runs that check at the call
and returns an iterator bound to the call's file-access policy. `CsvFileSource` (profile, validate, compile)
reads through the same code, so there is one copy of the scan. The dialect rules (header against names, blank and
duplicate names, delimiter shape) now live in one place, `config/_csv_dialect.py`, used by `FileSource` and
`CsvDialect`. Their delimiter texts no longer echo the submitted value, and a `column_names` that is not a list
or tuple of strings is refused (`CsvDialect` and `resolve_csv_dialect`). `resolve_csv_dialect` takes the defaults
from `CsvDialect`. Under a strict file-access policy a headerless parser disagreement is the coded refusal, not a
read error, and `nrows=0` returns the empty frame with the declared columns without reading the file. `FileSource`, `S3Source` and `GCSSource` hide submitted values in their validation errors, and `validate_config` no longer chains the pydantic error (it carried the submitted descriptor).

### Changed (CLI-DIALECT: headerless CSV refusal messages, 2026-11-06)

A headerless CSV refusal (wrong field count, no data rows, NUL byte, lone CR, parser disagreement) now starts
with its code and names the source table instead of the file name: `source_file.column_count_mismatch: source
customers line 3 has 4 fields but column_names declares 3`. Consumers that print the code separately from the
message (for example the CLI's `decoy preflight` check JSON and the platform's error rendering) show the code twice.

## [0.18.0] - 2026-11-01

Pre-GA release (`RELEASE_PHASE = "pre-ga"`): the minor bump carries breaking changes with no shims. It is
0.17.0 plus the A-4 file-access policy reconciled with F13 secret admission, the typed out-of-core temporal
FK seam, the SBOM error-handling fixes, the exact-integer categorical CDF builder, and the generated NOTICE
with its license gate and the SDV citation fixes.

### Breaking for consumers (since v0.17.0)

- A `file:` mask secret (`global_settings.mask_secret_ref: file:<path>`, or `keyprovider.key_provider_from_ref
  ("file:...")`) must be owner-only. Any group or other permission bit (0640, 0644, 0444, 0660 ...) refuses it
  with `runtime.secret_file_permissions_unsafe`, checked with `fstat` on the descriptor that is read; no bypass
  setting. The mode is checked before the length, so a short secret at 0644 is refused for its mode, not as
  `weak_mask_secret`. Deployed secret mounts and test fixtures that write a secret file under the default
  umask must `chmod 0600` (or 0400) it. Windows ACLs are not inspected.
- `env:` and `file:` secrets are never cached, whatever the `SecretCachePolicy` TTL.
- Reason registry `1.1.0` -> `1.2.0` (891 -> 893 identities). New: `runtime.secret_file_permissions_unsafe`,
  `decoy.file_access_denied` (the identity of `FileAccessDenied`). A consumer that pins the registry version or
  the identity count, or maps reason codes to its own messages, must add both.
- `keyprovider.key_provider_from_ref(ref, *, key_version=None, file_access=None)`: `file_access=` is new and
  the function is a file-access entry point (`key_version=None` is unchanged since 0.17.0).
- `quarantine.write_jsonl_staged` returns the staged `OutputTxn` (was the final `Path`); the caller publishes it.
  `publish_staged_jsonl` and `discard_staged_jsonl` take that `OutputTxn` as `staged_path` (was a `Path`).
- A bare `joint_mask.reference` name must be a shipped reference table. Any other bare name (a path, `../x`,
  an absolute path) now fails with `FileNotFoundError` (config validation: `joint_mask_reference_not_found`)
  and reads no file; 0.17.0 joined it onto the data directory and read it. Migration: reference a customer
  table as `customer:<path>`.
- A shipped code-set corpus name (`provider_config.code_set` with `corpus_source` unset or `shipped`) must be a
  registered corpus. Any other name (`icd10.parquet`, `../x`, an absolute stem) now fails with
  `PlanCompileError` `code_set_corpus_not_found`; 0.17.0 joined it onto the corpora directory and loaded that
  file. Migration: `corpus_source: "customer:<path>"`.
- `run_discovery_sql` runs on a locked DuckDB connection with external access off: SQL that reads a file
  through a DuckDB function (`read_text`, `read_blob`, `glob`, ...) now fails with `DiscoverySqlError`
  ("SQL execution failed: Permission Error ..."); 0.17.0 read the file. Multiple statements were already
  refused in 0.17.0. Migration: pass each file as an entry of `tables=` and query it by name.
- 42 file-reading or file-writing entry points (`decoy_engine.fileaccess.ENTRY_POINTS`, `run_pipeline`
  included) take a keyword-only `file_access=None`. Additive with no policy installed; under an installed
  policy an explicit `file_access=` must be that policy or narrower, else `FileAccessUnavailable`.
- Out-of-core temporal FK columns publish the resolved unit of their key (were always `timestamp[us]`); a key
  outside the resolved type is refused with `out_of_core_fk_key_dtype_unsupported`.
- Weighted categorical masking (`strategy: categorical` with `weights`) moves masked output: the CDF
  thresholds are now rounded half up over exact integers instead of floored from a float running sum. On the
  seeded 20,000-vector corpus (`tests/unit/execution/_cdf_oracle.py`) at least one threshold moves in about 99%
  of weight vectors, every moved threshold by at most one slot, so a row changes category with probability
  about 5e-5. `[1, 1, 1]` gives `[333333, 666667, 1000000]` (was `[333333, 666666, 1000000]`). Output is now
  identical on 3.10, 3.11 and 3.12. Weight vectors that built before and are now refused: a weight under one
  slot after rounding (`[1.0, 2e-6, 1.0]`), a total above the largest double (`[1e308, 1e308]`), and `bool`,
  `str`, `Decimal`, `Fraction` or subclass weights, refused with `StrategyError`
  (`categorical_weights_nonpositive`) on the resident, out-of-core and chunked routes alike (the native
  operator declines them, so the run takes the refusing route); NaN or infinite weights raise that
  `StrategyError` instead of a bare `ValueError`. Migration: write weights as plain numbers.
- `ProviderSpec.seed`, `ValuePool.seed`, `SeedEnvelope.job_seed`, `StrategyContext.job_seed`/`mask_key` and
  `ShadowContext.job_seed`/`mask_key` are `repr=False`: they no longer appear in `repr()` output.
- No public module or exported symbol was removed or renamed (`CodeSetConfig` moved to a private module and is
  still importable from `decoy_engine.transforms.code_set`).
- DP: certified rows are added for 0.18.0 (`31ecf945...`, engine dev/CI profile; `b643894d...`, the
  decoy-cli runtime profile). The CLI's `requirements-certified.txt` header fingerprint moves to `b643894d...`;
  a CLI install of 0.18.0 cannot run a certified fit until it does. The 0.17.0 rows (`5a76ea92...`,
  `a7b40d54...`) stay certified, so a DP snapshot fit under 0.17.0 still compiles.

The generated `NOTICE`, the license gate and the SDV citation fixes are not breaking: no runtime code,
dependency or public symbol changes.

### Changed (release R-b, 2026-11-01)

`pyproject.toml`, `decoy_engine.__version__`, the `uv.lock` root entry and the proof-manifest stamp move to
0.18.0, and a DP certified row is added for each profile (reverting only the engine version to 0.17.0 reproduces
the 0.17.0 rows exactly; those rows stay in the certified set). The reason release pin (`tests/fixtures/f29/reason-registry-release.json`) is re-captured at
registry 1.2.0 (893 identities: 884 `since` 1.0.0, 7 `since` 1.1.0, 2 `since` 1.2.0). The Phase F FR0
manifest is re-frozen for engine minor `0.18` (envelope digests only; every golden table digest is
unchanged).

### Fixed (categorical CDF: exact integer builder, 2026-11-01)

The weighted categorical CDF summed weights with the builtin `sum()`, which CPython 3.12 made
compensated, so about 2.3% of weight vectors got thresholds one slot apart on 3.12 versus 3.10/3.11 and
masked output depended on the interpreter. `_build_cdf` now converts each weight to its exact dyadic
rational and computes `(2 * C_i * RES + T) // (2 * T)` (round half up) over exact integers. Plan:
`docs/plans/2026-10-31-categorical-cdf-exact-arithmetic.md` on branch `plan/cdf-exact-arithmetic` (f89f4ab7), not on main.

- Output: versus 3.10 output, at least one threshold moves in about 99% of weight vectors, each by at most
  one slot (a row changes category with probability about 5e-5); `[1, 1, 1]` becomes
  `[333333, 666667, 1000000]` (was `[333333, 666666, 1000000]`). `[1.0, 2e-6, 1.0]` is now refused as below
  resolution (0.999999 of a slot); `[1e308, 1e308]` is refused as an overflowing total.
- Weights must be `int`, a numpy integer, `float` or numpy `float16/32/64`, by exact type: `bool`, `str`,
  `None`, `Decimal`, `Fraction` and subclasses are refused. NaN and infinity raise `StrategyError`
  (`categorical_weights_nonpositive`) instead of a bare `ValueError`. Refusals run as whole-vector passes
  (type, non-finite, negative, total, resolution) and their messages carry the index only, no value.

### Changed (licensing: generated NOTICE, license gate, SDV citations, 2026-11-01)

- `NOTICE` (shipped in the wheel) is generated from `uv.lock` by `scripts/dev/licenses_write.sh`: name,
  version, license and scope (`[runtime]` or `[extra: ...]`) for all 103 pins that installing the engine or
  a runtime extra can pull in, plus the named exceptions (`paramiko` LGPL-2.1 and `tqdm` MPL-2.0 AND MIT,
  optional only; `certifi` MPL-2.0; `python-stdnum` LGPL-2.0-or-later; numpy's SPDX expression). The
  licensor name is a marked owner placeholder. Policy: `docs/license-policy.md`.
- `tests/sentry/test_license_policy.py` and the `licenses` step of `scripts/dev/gates.sh` fail on a stale or
  hand-edited `NOTICE`, a license outside the policy, or `NOTICE` disagreeing with installed metadata.
- SDV citations no longer call SDV MIT: SDV is BUSL-1.1. The engine cites the HMA1 and PAR methods (papers
  named) and uses no SDV code; `tests/sentry/test_sdv_import_sentry.py` fails on an SDV or sdmetrics import
  and on a citation labelling SDV permissive.


### Fixed (out-of-core: typed temporal FK seam, release R-b, 2026-11-01)

The out-of-core FK join rebuilt every child FK value from Python scalars by type inference, so a
`timestamp[ns]` key was published as `timestamp[us]` (nanosecond keys collapsed), and its join token was
tagged by Python class, so one instant read at two units (`ns` on one side, `s|ms|us` on the other) missed
itself and published false orphans. Plan: `docs/plans/2026-10-31-slice0-ooc-fk-typed-seam.md`.

- Join tokens encode a tz-naive instant as exact epoch nanoseconds: equal instants match across units.
- Each FK component has one fixed Arrow type from the schemas: tz-naive timestamps unify to the finest unit
  among the policy's candidates; under `orphan_policy: fail` the masked-parent type alone. Every output array
  (matched, orphan, REMAP input, zero-row table) is built at that type through one function
  (`out_of_core/_join.fk_output_array`): exact, or the registered `out_of_core_fk_key_dtype_unsupported`
  refusal for an instant outside the type's range or finer than its unit. Out-of-core temporal FK columns now
  publish the resolved unit (were `timestamp[us]`).
- The router no longer diverts a tz-naive unit promotion over an identity parent key (passthrough or no
  seed): every published value is a child instant or a parent instant equal to one, so it is in range.
- Error text: a refused FK key, and a failed FK chunk cast, carry no key value, cause or context.
- Resource exhaustion (`MemoryError`, including `pyarrow.ArrowMemoryError`) propagates through the seam
  unchanged instead of being reported as an unsupported key type.

### Changed (BREAKING, pre-GA: the file-access policy meets F13 secret admission, 2026-11-01)

- A `file:` mask secret is read through the installed file-access policy (`FileRole.SECRET` at
  `global_settings.mask_secret_ref`) and must be owner-only: group or other permission bits refuse
  it with the new `runtime.secret_file_permissions_unsafe`, checked with `fstat` on the descriptor
  the bytes are read from. Windows ACLs are not inspected. No bypass setting.
- Under a strict policy, `FileAccessDenied`, `FileAccessUnavailable`, `MemoryError` and
  `ENOMEM`/`ENOSPC`/`EDQUOT` from that read keep their class across the admission boundary, as fresh
  value-free instances; every other failure is still a `MaskSecretError`.
- `env:` and `file:` secrets are never cached, even with a positive `SecretCachePolicy` TTL.
- Admission errors no longer inherit an exception the caller was handling as `__context__`.
- `keyprovider.key_provider_from_ref` takes `file_access=` and is a file-access entry point.
- `FileAccessDenied` has the registry identity `decoy.file_access_denied`. With
  `runtime.secret_file_permissions_unsafe` the registry has 893 identities; `REGISTRY_VERSION` 1.2.0.
- A strict-policy table sink's abort records cleanup `attempted` (was `unknown`).
- New `fileaccess.reset_for_tests()` for host test isolation (instead of `fileaccess._entry`).
- Under an installed policy, an explicit `file_access=` (and the `scope`/`capture` argument) must be
  that same policy or narrower than an installed ambient one; any other raises
  `FileAccessUnavailable`. Policy-resolution refusals carry no `__cause__`/`__context__`.
- No `entry_point` wrapper frame, nor `key_provider_from_ref`'s or `parse_ref`'s, keeps a caller
  argument (ref, path, value) in its locals on a failing call.
- `write_fixed_width` under a strict policy names `target.path` in its errors, never the path
  (ambient text unchanged). File outputs published by replace fsync their directory again
  (best effort, ambient and strict), as main's fixed-width writer did.
- `secret_providers.parse_ref` refuses with no cause or context, even inside a caller's handler.
- `build_profile_source` names "the value at <position>" instead of a malformed `path`, `layout`,
  `format` or `type` value under a strict policy (ambient text unchanged). `plan_from_yaml` refuses
  a corrupted embedded snapshot or an unpinned `snapshot_file` with its manifest position only,
  under every policy, and no longer chains the JSON decoder error.
- No public entry keeps secret material (raw secret, mask key, derived key) in its frame locals on
  a failure: `vault.load_vault`, `vault_writer_for_config`, `VaultWriter`,
  `assert_vault_writer_keyed`, `unmask_pipeline`, `run_fk_out_of_core`, `run_sequential`
  (`StrategyContext` no longer renders `mask_key`), `make_key_resolver`, `require_mask_key`,
  `resolve_mask_key`, `SecretKeyProvider`, `derive`/`derive_index`/`derive_value`,
  `REQUIREMENTS[*].prepare`, `SecretBuffer`, `secret_providers.vault.client_from_env` (which held
  the environment mapping, `VAULT_TOKEN` included). Paths, refs and configs in entry frames are not
  covered yet (F31).

### Changed (BREAKING, pre-GA: file-access coverage after the main merge, 2026-10-29)

`write_fixed_width`, `estimate_job`, `compile_pinned_plan`, `compile_pinned_plan_with_generation`,
`execute_pinned`, `generate_rows`, `io.iter_parquet_chunks` and `io.iter_csv_chunks` are file-access
entry points: each takes a keyword-only `file_access=` and installs it for the call. The fixed-width
write goes through a policy-issued `OutputDir` (staged, then published), and the bounded readers open
their source through the policy. `postgres_snapshot.snapshot_tables_to_parquet` refuses any policy but
the ambient one. `LazySource.iter_batches` and `to_table` take an optional `columns=` projection, which
replaces the two direct Parquet opens in the out-of-core null guard and the mixed route.

### Added (the `FileAccess` policy, built 2026-10-07, first released in 0.18.0)

New public package `decoy_engine.fileaccess`. Every file the engine opens, stats, lists, creates,
renames or deletes on behalf of a config value or a caller now goes through one `FileAccess` policy
or a capability it issued (an open file handle, a directory capability, an output transaction), so a
host that serves several users can decide which files an engine call may touch without keeping a list
of config fields. Entry points (`run_pipeline`, `run_mask_pipeline_chunked`, `run_mask_chunked`,
`profile_source`, `compile_plan`, `load_table`, `load_corpus`, `run_subset`, `run_discovery_sql`,
`unmask_pipeline`, `load_vault`, `vault_writer_for_config`, and the rest of
`decoy_engine.fileaccess.ENTRY_POINTS`) take a keyword-only `file_access=`. Policies ship for the
ambient CLI behavior (`LocalFileAccess`), deny-by-default rooted access confined with
`openat2(RESOLVE_BENEATH | RESOLVE_NO_SYMLINKS)` (`RootedFileAccess`), and pre-opened descriptors
(`PreopenedFileAccess`). A process that must never fall back to ambient access calls
`fileaccess.forbid_ambient()` once at startup. `ParquetTransactionalSink`, `LazySource`,
`VaultWriter`, `load_vault` and `unmask_pipeline` also accept the capability objects directly. A
denial is one `FileAccessDenied` whose message is `file access denied: <config position>`, with no
path, basename or file content; a library failure on a file the policy allowed (corrupt Parquet, bad
YAML) is a separate `FileAccessReadError` with the same hygiene, and memory and disk-quota errors keep
their class. Contract: `docs/security/file-access-policy.md`.

With no policy argument the engine behaves as before: paths, symlinks, error text, output names, the
default log file, accepted and rejected table names and the table sink's publish and failure
semantics are unchanged. A new sentry fails CI if any engine code reaches a file-system call outside
an adapter, a capability module or a reviewed registry entry.

### Changed (BREAKING, pre-GA: bare reference names and discovery SQL, built 2026-10-07, first released in 0.18.0)

Two behavior changes, both closing a read of an arbitrary host file.

- A bare `joint_mask.reference` name must be one of the shipped reference tables. A name that is not
  shipped, including `../../x` and an absolute path, raises the same `FileNotFoundError` as before
  (validation reports `joint_mask_reference_not_found`) and never reads a file. Before, the loader
  joined any bare name onto its data directory. `customer:<path>` is unchanged and is the only path
  form.
- `run_discovery_sql` runs on a locked in-memory DuckDB connection with external access off and
  accepts exactly one `SELECT` over the tables it is given. `read_text`, `read_blob`, `glob`,
  `FROM '<path>'`, `COPY`, `ATTACH`, `INSTALL`, `LOAD` and `SET` can no longer reach a file, write
  one or turn this off. Tables are registered as Arrow datasets, so projections and predicates still
  push down.

Smaller changes under the same program: the three unused helpers `get_file_size`, `is_path_exists`
and `create_directory_for_file` in `internal/fs.py` are removed; `quarantine.write_jsonl_staged`
returns an opaque stage (publish it with `publish_staged_jsonl`, discard it with
`discard_staged_jsonl`) instead of a path; `ParquetTransactionalSink` and the hold-back spill create
their stages through the policy, with the same directory names, publish semantics and error behavior;
a vault write to a path keeps writing in place, as before (a strict policy's `OutputDir` gets an exclusive create instead); subset output is staged and
published with one rename instead of being written in place. Under a policy other than the ambient
one, `run_pipeline_isolated` (when it would spawn a child or is given a `staging_dir` or `output_dir`)
and `run_fk_out_of_core` with a caller-named `temp_dir` raise `FileAccessUnavailable` before any I/O.

### Changed (BREAKING, pre-GA: strict error boundary and scratch names, built 2026-10-08, first released in 0.18.0)

- A shipped corpus name resolves only if it is a registry key, through a registry-owned path,
  before any file-system call. Any other name (`../x`, an absolute stem, `icd10.parquet`) raises
  `code_set_corpus_not_found` with one fixed message that echoes neither the name nor a path. Before,
  the name was joined onto the corpora directory, so an absolute stem could load an arbitrary
  Parquet file as a "shipped" corpus.
- Under a policy other than the ambient one, no engine error or log line names a file locator or the
  descriptor path (`/proc/self/fd/<n>`) a library was handed: snapshot, corpus, model-pack,
  name-hint, discovery, lockfile, custom-provider and quarantine diagnostics name the config position
  instead. A secret file that fails to decode, validate or parse raises a fresh error built from the
  config position, with no cause or context, even when the caller is already handling another error.
  Text from the content of a file the principal may read can still appear.
- Under such a policy every handler that translates, stores or swallows a file error re-raises the
  policy errors, `MemoryError` (including Arrow's), DuckDB's out-of-memory error, `ENOMEM`, `ENOSPC`
  and `EDQUOT` unchanged, so OOM classification and disk-quota handling still see them.
- Scratch files the engine derives from a table, column or edge name (the out-of-core `joins/`,
  `relations/` and `staged/` trees and relation files, the native pool-quality spool, the isolated
  route's input copies) are now named by opaque per-run ids. A name holding `/` or `..`, or an absolute
  name, can no longer place a scratch file outside the scratch directory. Output table files are
  unchanged.

## [0.17.0] - 2026-11-01

Pre-GA release (`RELEASE_PHASE = "pre-ga"`): the minor bump carries breaking changes with no shims.
Everything since v0.16.0 is below; the 0.14.2 to 0.16.0 sections are reconstructed from their tags.

### Breaking for consumers (since v0.16.0)

- Pipeline config: `version: 2` is required (`version: 1` is rejected). `run_storm: true` is gone; use
  `post_scan: {integrity: true}`. `PipelineConfig.run_storm` -> `PipelineConfig.post_scan` (`PostScanConfig`).
- Wire names: `quality_metrics["storm_postmask"]` -> `quality_metrics["post_scan_integrity"]`; report schema
  `storm-post-mask/v1` -> `post-scan-integrity/v2`; profiler event `storm.scan` -> `pre_scan.profile`; route
  reason `run_storm_requested` -> `post_scan_integrity_requested`; resident reason `run_storm` ->
  `post_scan_integrity` (the old two stay resolvable as registry tombstones only).
- `PostMaskReport.residual_pii` / `.fk_preservation` / `.policy_validation` are tuples (were lists);
  `PostValidationRunner.run` returns its summary and no longer writes `quality_metrics`.
- Keyed masking needs an admitted secret in every release phase (the `job_seed` fallback is removed):
  `keyed_strategy_requires_secret`.
- `decoy_engine.keyprovider`: `resolve_key_provider` and `resolve_mask_secret_ref` removed (use
  `decoy_engine.secret_providers.admit_mask_key`); `resolve_mask_key` lost `mask_secret_ref`;
  `key_provider_from_ref` returns `KeyProvider` and its `key_version` defaults to `None` (was `"v1"`); the
  incidental `keyprovider.is_pre_ga` re-export is gone (use `decoy_engine.is_pre_ga`). An unknown secret ref
  scheme is `secret_provider_unknown` (was `bad_secret_ref`).
- `when:` grammar: `type` is a reserved name on every Python.
- DP: the certified rows are re-pinned for 0.17.0; the CLI's `requirements-certified.txt` header fingerprint
  moves to `a7b40d54...`.

### Changed (release R-a: one version source, release pins, 2026-11-01)

`pyproject.toml` `[project].version` is the single source of the engine version. `decoy_engine.__version__`,
the `uv.lock` root entry, the installed metadata, the newest dated section of this file and the
`docs/proof-manifest.json` stamp (its generator used to read this file's newest heading) are held to it by
`tests/unit/test_version_agreement.py`; `scripts/release/cut-release.sh` (dry run by default, `APPLY=1` to tag)
reads the tag name from it and refuses any branch but `main`, a dirty tree, an unexpected head, or an existing
tag. Releases are now cut from `main` itself. The 0.8.0 to 0.16.0 tags were version stamps off `main`, so `main`
kept reporting 0.7.0 and the DP certified rows were never re-pinned for them: a certified `fit_dp_snapshot`
could not complete on any of those tagged installs. Both certified rows are re-pinned for 0.17.0
(`5a76ea92...`, the engine dev/CI profile; `a7b40d54...`, the decoy-cli runtime profile, which the CLI repo's
`requirements-certified.txt` header must also record), and the Phase F FR0 manifest is re-frozen for engine
minor `0.17` (envelope digests only; every golden table digest is unchanged).

The reason registry ships at `registry_version` 1.1.0 (891 identities). The seven F13 `runtime.secret_*`
identities now declare `since` 1.1.0, the registry version that introduced them (they said 1.0.0).
`tests/fixtures/f29/reason-registry-release.json` pins the shipped catalog (digest and per-`since` counts):
any change at 1.1.0, or a new identity claiming an already-released `since`, now fails
`tests/unit/test_reason_release_pin.py`.

### Added (R1-c: CycloneDX SBOM generator, 2026-10-31)

`scripts/release/sbom.sh` writes a reproducible CycloneDX 1.6 SBOM of the wheel's base runtime closure from `uv.lock` (tool environment pinned, hash-enforced and wheel-only from `scripts/release/sbom-tool-requirements.txt`, run isolated with `python -I`, `uv --no-config`, no ambient `UV_*` settings and CPython 3.12 only; lock hashes; no timestamp or serial; public-index runtime closure only, keyed by name, version and source; well-formed hashed pins only, with the generated components checked against the pins). Not signed or published. Docs: `docs/sbom.md`.

### Changed (pre-GA: `type` is a reserved `when` name; main-health fixes, 2026-10-31)

`type` is added to the frozen `RESERVED_NAMES` of the `when` grammar (it is a Python 3.12 soft keyword).
It is listed on every interpreter, so validation does not depend on the running Python. A `when:`
predicate that references a column named `type` now fails validation with `when_outside_closed_grammar`
on 3.10, 3.11 and 3.12 alike (before, it was accepted). Pre-GA hard change with no shim; after GA a
further addition to this list would break existing configs.

### Added (F13: secret-provider contract and preflight, engine slices, 2026-10-30)

New `decoy_engine.secret_providers`: the versioned `secret-provider/v1` contract (`describe` / `resolve`
/ `preflight`), per-algorithm validation (`decoy-mask-root-v1`, `fernet-v1`, `hmac-sha256-v1`, `aes-gcm-v1`;
no universal 32-byte rule), a redacted `SecretBuffer`, a thread-safe bounded cache (off by default, 60 s
maximum, `min(ttl, provider_expiry - 5 s)`, 128 entries, expired entries and single-flight locks pruned on
access, entries scoped to the provider instance, the admitting registry and every field of the
provider's immutable `ResolveContext`, the same object `resolve(ref, context)` reads with),
`env:`/`file:` providers with explicit `?encoding=`, and an
optional HashiCorp Vault KV v2 adapter (`pip install decoy-engine[hashicorp-vault]`, `hvac==2.4.0`,
exact-version references, TLS verification mandatory; the provider is immutable and copies the
client's address, namespace, token and TLS settings at construction). The keyed-mask secret is now admitted from
configuration BEFORE `profile_source`, before a chunk iterator is touched (`run_mask_chunked`,
`run_mask_pipeline_chunked`) and before unmask / vault-writer reads. Seven registered `runtime` reasons
(`secret_provider_unknown`, `secret_provider_unavailable`, `secret_access_denied`,
`secret_version_unavailable`, `secret_expired`, `secret_lease_unsupported`, `secret_material_invalid`);
`REGISTRY_VERSION` 1.1.0. Admission failures are rebuilt from their registered code (provider-supplied
messages are dropped) and raised without the failing frames' traceback; the boundary covers every
`BaseException` except `KeyboardInterrupt` and `SystemExit`. Docs:
`docs/security/secret-providers.md`.

### Removed (pre-GA hard delete, F13)

- The keyed `job_seed` fallback: keyed work with no admitted secret fails with
  `keyed_strategy_requires_secret` in every release phase. `SeedKeyProvider` remains importable but is never
  a secret. Removed from `decoy_engine.keyprovider`: `resolve_mask_secret_ref`, `resolve_key_provider`
  (use `secret_providers.admit_mask_key`); `resolve_mask_key` no longer takes `mask_secret_ref`;
  `key_provider_from_ref` is now a wrapper over the admission choke point. An unknown ref scheme is
  `secret_provider_unknown` (was `bad_secret_ref`). Test and bench keyed fixtures were migrated to a
  shared throwaway secret and their pinned literals re-captured.

### Changed (BREAKING, pre-GA: STORM removed; Pre-scan / Transform / Post-scan reframe, 2026-10-29)

STORM is no longer a concept in the engine. Decoy is a data-manipulation compiler pipeline with three
phases: Pre-scan (`pre_scan`: profile / detect), Transform (`transform`: mask / generate) and Post-scan
(`post_scan`: verify / leak / fidelity). Hard rename, no aliases or dual reads:

- Pipeline config `version: 2` is required (`version: 1` is rejected). `run_storm: true` is replaced by
  `post_scan: {integrity: true}` (default `false`; the integrity suite stays report-only). Unknown keys fail.
- `quality_metrics["storm_postmask"]` -> `quality_metrics["post_scan_integrity"]`; schema
  `storm-post-mask/v1` -> `post-scan-integrity/v2`; event `storm.scan` -> `pre_scan.profile`; routing reason
  `run_storm_requested` -> `post_scan_integrity_requested`; resident reason `run_storm` -> `post_scan_integrity`.
- New `decoy_engine.reasons` (`decoy-reasons/v1`, the shared reason registry) and `decoy_engine.phase`
  (`phase-result/v1`, `phase-event/v1`, deeply immutable, one safe serializer).
- `PostMaskReport` findings are tuples; `PostValidationRunner.run` returns its summary and no longer writes
  `quality_metrics` itself; a crashed post-validation scan records `{"error_type": ...}` instead of `repr(exc)`.
- Merge note (2026-10-30): the two `decoy_engine.reasons` registries landed in the same window are one
  registry. The phase identities (`pre_scan`, `post_scan` namespaces; `route.post_scan_integrity_requested`,
  `route.post_scan_integrity`) are F29 catalog entries, `ReasonRef` / `require_known` / `get_reason` /
  `REASONS` / `REGISTRY_SCHEMA` resolve against that catalog, and the F29 `route.run_storm_requested`
  identity and the v0.16.0 resident reason `route.run_storm` stay resolvable as deprecated tombstones
  (`replaced_by` `route.post_scan_integrity_requested` / `route.post_scan_integrity`); the chunked output
  sink's resident decisions are registry identities; the manifest pin is regenerated (pre-GA).

### Added (F29: stable machine-readable errors and progress, engine slices, 2026-10-29)

New public `decoy_engine.reasons`: one engine-owned, versioned registry of reason codes (`registry_version`
1.0.0; 868 identities across 12 namespaces when F29 landed, 884 across 14 after the STORM close-out merge below, 891 across 14 after the F13 merge (the seven `runtime` secret-provider identities, registry 1.1.0; the pinned manifest stays the 884-entry append-only baseline), of which 841 are the frozen baseline and 2 are tombstones) with a fixed safe summary, kind, phase rules and, per phase,
a severity, outcome category and retry class (`never`, `configuration_repair`, `environment_repair`,
`retry_operation`, `restart_attempt`, `unknown`). Every producer now references a registry symbol whose
value is the legacy wire string, so existing `.code` values, `CODES` attributes and exception
constructors are unchanged byte for byte; `tests/sentry/test_reason_registry.py` fails on an ad-hoc code
(literal, aliased constructor, positional, f-string, helper return, class constant, payload dict, code
table or a new module). Codes are append-only; a pinned manifest rejects a deleted identity or a changed
retry or outcome.

`reason_from_exception(exc, phase=, context=)` returns a safe `ReasonRecord` (identity, phase, severity,
retry class, outcome and a closed, bounded context; no message, class name, cause or path), trusting an
exception's `.code` only for a registered engine class. `reasons_from_report` adapts a verification report.
`IsolatedRunResult.reason` carries the record across the worker boundary and the parent re-derives its
semantics from its own registry. Engine sinks report publication evidence (`not_published`, `published`,
`partial`, `unknown`) and truthful cleanup state; a quarantine sidecar failing after the tables committed
is `publication_partial` with no replay advice. A typed `ENOSPC`/`EDQUOT` at a publication boundary is
`storage_capacity_exhausted` (`environment_repair`); a generic `OSError` is not.

`decoy_engine.progress` events are versioned. `event_to_dict` is version 1, a strict additive superset of
the version 0 keys that `event_to_legacy_dict` keeps emitting; new fields (`sequence`, `phase`,
`object_ref`, byte counters with a `byte_basis`, `reason`, `retry`, `checkpoint`, `publication`) are
keyword-only so positional constructors are unchanged. New `RetryEvent` and `CheckpointEvent` are reported
only by the owner of a schedule or of a durable checkpoint (the governor reports route attempts); the
engine has no checkpoint store and invents no retry. Warning and route codes and error class names pass an
allowlist before they reach an event.

Behaviour changes to note: the isolated-run safe summary now re-emits a governor route marker only from an
engine `ConfigError`, never from the text of an arbitrary exception (the markers are `ConfigError` messages
authored by route selection; foreign text must not steer a reroute). `IsolatedRunResult` gains a `reason`
field before `memory_evidence`, which stays last. See [Reason codes and progress events](docs/reasons.md).
Consumer slices (CLI exits, platform persistence) are separate work and are not part of this change.

## [0.16.0] - 2026-10-29

Version stamp `5da40c2c` over main `2a44723f`, cut off main. Section reconstructed from the tag.

### Changed (BREAKING, pre-GA: `TokenVaultWriter.put` returns the authoritative token, 2026-10-29)

`TokenVaultWriter.put(namespace, plaintext, token)` now returns `str`: the token the vault actually
stored, which may differ from the proposed `token` when a concurrent writer committed the same
`(namespace, plaintext)` first. The `tokenize` strategy emits that return value instead of its own
proposal, so a published token always has a reverse mapping. A writer that returns `None`, an empty
string or a non-`str` fails the run closed (`tokenize_vault_error`). Writers must be updated to return
the stored token; there is no compatibility shim. Ships in the next engine minor.

## [0.15.1] - 2026-10-26

Version stamp `fd51be10`, cut off main. Section reconstructed from the tag; the DI1 entry existed only there.

### Added (DI1: datetime and free-text goodness-of-fit measurement, 2026-10-26)

Report-only generation-output goodness-of-fit (GOF) measurement now covers datetime and free-text
columns. Datetime runs a KS-complement on the yearly ECDF; free-text runs it on the string-length
histogram. Both reuse the existing `ks_complement_binned` statistic, so no new statistical primitive
is introduced. The values are reported as additive `extra_metrics`: they are not folded into any
per-section similarity score or the overall score, and they make no distribution-preserving,
differential-privacy, or utility claim. An absent histogram reports `comparable: false` with a coded
reason rather than a fabricated statistic.

### Added (parity E2a: shared bounded reader + progress stream, 2026-10-26)

New public `decoy_engine.io` package (`bounded_reader`, `csv_framer`): the memory-bounded chunked
source reader plus CSV record framer, promoted so the CLI and platform chunk a source identically.
The reader takes a local path and a `ChunkBudget` only; credentials, pricing and fingerprints stay
with the caller. Chunk sizing is priced by the physical Arrow buffer bytes (offset spans including
null-slot payloads, the terminal offset, validity, large_* widths); extension-wrapped Arrow columns
are priced by their underlying storage, or rejected with `UnsupportedColumnType` when they cannot be
bounded (extension-over-dictionary, nested, run-end-encoded, union, and view storages), so an owned
chunk can never exceed the caller's declared byte budget. New public `decoy_engine.progress` package:
a value-free run-event stream (`ProgressSink`, `PhaseEvent`, `RateSample`, `RouteEvent`,
`WarningEvent`, `TerminalEvent`) via `run_pipeline(progress=, progress_interval_s=)`; observation
only, output bytes are identical with or without a sink. `run_storm: true` now runs in-run (it
declines to the full-frame finalize branch on the chunked and mixed routes instead of being dropped).

### Removed (pre-GA hard deletes, 2026-10-26)

The inert execution knobs `substrate`, `max_workers`, and `fallback_to_pandas`, and the stub
`decoy_engine.license` (`LicenseVerifier`) and `decoy_engine.schema` (`SchemaInspector`) packages,
are removed (pre-GA hard delete; no consumer in the CLI or platform). `DECOY_SUBSTRATE` stays
pandas-only.

### Added (parity E2a: shared bounded reader, 2026-10-24)

`decoy_engine.io` is the bounded source reader both the CLI and the platform now
share, promoted verbatim from the platform's `api/jobs/native_reader.py` +
`csv_record_framer.py` so a source is chunked the same way in both products.
`csv_framer` frames CSV logical records by bytes before any parser sees them;
`bounded_reader` cuts Parquet and CSV into owned Arrow chunks within a
`ChunkBudget` (decoded-input bytes plus a per-row output allowance per chunk, a
row cap, a per-row byte cap, the Parquet batch size). Established patterns cited
in the module docstring: Arrow's row-group/batch reading with `read_dictionary`,
Spark's `maxPartitionBytes`, Hadoop record framing. Credentials, pricing and
fingerprints stay with the caller; the reader takes a local path and a budget
only. `PANDAS_DEFAULT_NA_VALUES` pins the CSV null set to pandas' default so the
chunked and full-frame CSV reads agree byte-for-byte. Coded failures
`RowExceedsMaxRowBytes`, `CsvRecordExceedsMaxRowBytes`, `CsvMalformed`,
`UnsupportedColumnType` carry identifiers and positions, never row data. Per-row
byte accounting is conservative (over-estimating, never under) so a chunk can
never exceed the budget: large_string/large_binary are priced at their 8-byte
offset (not 4), and a type whose per-row size is not fixed by its schema (a nested
list/struct/map, a string/binary view) is rejected with `UnsupportedColumnType`
before any chunk is yielded rather than priced at a flat guess.

### Added (parity E1: progress contract, 2026-10-24)

`decoy_engine.progress` is the engine's value-free run-event stream for callers'
monitors (pattern: dbt's structured events; binding: the thread-local channel the
timing collector already uses). `run_pipeline(progress=<ProgressSink>,
progress_interval_s=1.0)` emits `PhaseEvent`s (resolve; `mask` per table on the
sequential and out-of-core routes and once on the full-frame step; `generate` per
table; finalize is covered by the terminal event), one `RouteEvent` (layer-1 route
and lane), `RateSample`s (rows done and rows/s per table, at most once per interval
plus a final sample, from the chunked dispatcher, the out-of-core batch stream and
generation batches), `WarningEvent`s and a `TerminalEvent` (ok / error with the
exception class name). Any other entry point reports to the same sink when called
inside `with decoy_engine.progress.use_progress(sink):`. Events carry table and
column names and counts only, never cell values, expression text or `str(exc)`.
Observation only: output bytes are identical with or without a sink, a raising sink
is counted and reported once at the terminal event, and `run_pipeline_isolated`
refuses a sink (it cannot cross the process boundary). `StructuredEventsSink`
adapts events onto the optional `StructuredEvents` logger surface so a logger such
as the platform's `JobLogger` receives `step` / `throughput_sample` calls unchanged.
Four over-600-LOC route modules grew by their emit lines (census updated).

### Fixed (parity E3b: `run_storm: true` was inert, 2026-10-24)

`PipelineConfig.run_storm` was accepted by the schema but nothing in the
execution spine honoured it. `run_pipeline` now runs the STORM post-mask
integrity checks (`storm.postmask.run_storm_post_mask`) over every mask table on
the full-frame finalize branch and stamps the report under
`quality_metrics["storm_postmask"]`. Report-only: findings never fail the run and
output bytes are unchanged. Like `post_validation`, an opted-in job is declined
from the sequential, out-of-core, mixed and unified-slice routes
(`run_storm_requested`) so the whole output is resident when the checks run. The
chunked full-frame route's streamed output mode now declines run_storm too
(`decide_output_mode` reason `run_storm`): a streamed run leaves `result.outputs`
empty, so a `run_storm: true` job on a chunked sink route had silently produced no
report; it now stays resident (masked values are chunk-invariant, so the resident
chunked output is STORM-correct).

### Removed (parity E3a: caller-chosen substrate and no-op adapter knobs, 2026-10-24)

`run_pipeline` no longer accepts `substrate`, `max_workers` or `fallback_to_pandas`;
`select_execution_adapter` takes only `fpe_chunk_count`; `resolve_substrate`,
`VALID_SUBSTRATES` and the `DECOY_SUBSTRATE` environment variable are gone. Pandas is
the only adapter (the parity oracle); which compute backend runs a strategy is decided
by the routing layers and the native operator registry (see
`docs/execution-backends.md`), never by the caller. The `execution_adapter` evidence
block, stamped only when `fpe_chunk_count` is non-default, drops its
`requested_substrate`, `max_workers` and `fallback_to_pandas` keys. The never-implemented
`SchemaInspector` and always-free `LicenseVerifier` stubs are deleted from the public API.
Pre-GA hard delete: a caller passing a removed kwarg gets a `TypeError`.

## [0.15.0] - 2026-10-26

Version stamp `ec3fc5c4` over main `e3abfdf7`, cut off main. Section reconstructed from the tag.

### Added (B-6: tokenization write-seam, 2026-10-26)

A `tokenize` strategy writes a deterministic surrogate token for each source
value and records the plaintext-to-token mapping in a caller-supplied vault, so
the mapping can be reversed later by an authorized reader. `run_pipeline` grows
a keyword-only `token_vault_writer` parameter (default `None`, additive, recorded
in the compatibility contract section 3.4): the platform passes the vault through
it. A tokenize job runs full-frame only, so supplying the writer forces the
full-frame route and disables auto-chunk; the bounded routes do not thread the
writer and a bounded route with a vault fails closed with `tokenize_requires_vault`.
The token is derived from the mask key, the column namespace, and the
NFC-normalized source string (the same canonicalization as `mask.hash`'s string
branch), and the same string is stored as the vault plaintext, so round-trip and
determinism hold. tokenize accepts only string or object dtype columns and fails
closed on any other dtype with `tokenize_requires_string_dtype`; it also requires
a namespace (`tokenize_requires_namespace`).

The token is always derived from the secret mask key, never the public job seed:
tokenize is an always-keyed strategy, so at GA a tokenize job with no resolved
secret fails closed with `keyed_strategy_requires_secret` rather than minting
seed-derived, dictionary-attackable tokens. The `TokenVaultWriter` seam is scoped
by namespace: `lookup_existing(namespace, plaintext)` and
`put(namespace, plaintext, token)` take the column namespace, so the same plaintext
under two namespaces is two distinct vault entries with two distinct tokens and the
namespaces cannot be linked through a shared token. A vault callback that raises is
translated to a coded, run-aborting `tokenize_vault_error` whose message carries
neither the source value nor the token, with the original exception chain
suppressed, so a vault error that echoes the value cannot leak the plaintext
through the pipeline's exception. The run aborts with no output table and no
partial sink commit.

## [0.14.2] - 2026-10-25

Version stamp `ec9be3fc` over main `b2749ab1`, cut off main. Section reconstructed from the tag; the `### Fixed` entry existed only there.

### Fixed

- Subset single-table over-budget now returns a typed structured error instead of a
  `max()`-on-empty crash when a table has no edges (#312).

### Changed (Phase D / Dmp: multi-parent FK admitted on the out-of-core route, 2026-10-24)

A child FK column tuple that references several parent tables (the polymorphic
association) now runs on the out-of-core route; `out_of_core_multi_parent_child_unsupported`
is gone (pre-GA hard delete). The route merges the parents' key relations into one
first-hit-wins relation in relationship order (the order the full-frame and sequential routes
already resolve in) and joins the child once, so the output, warnings and FAIL code match the
full-frame oracle exactly (`tests/parity/test_phase_d_dmp_multi_parent_ooc.py`). The one
shape the route refuses is parents whose masked key types differ (for example an integer and
a float key), which fails closed with `out_of_core_fk_key_dtype_unsupported` before any
output; run such a job with `execution_mode="sequential"`. The compile-time
`orphan_policy_conflict` rule is unchanged, and the out-of-core merge re-checks it under the same
code, so a relationship graph that bypassed the planner with conflicting per-edge policies fails
closed before any output instead of resolving under the first edge's policy.

### Changed (Phase D / Dcomp-OOC: composite FK on the out-of-core route, 2026-10-24)

The out-of-core FK route's `orphan_fk_violation` error (orphan policy `fail` with a genuine
orphan) now carries the same message as the full-frame and sequential routes ("N orphan
row(s) in <child>.<columns> reference no parent key in <parent>.<columns>
(orphan_policy=fail)."); the code is unchanged, and every route (full-frame, sequential, both
out-of-core lanes, the mixed generate-parent bridge) now builds it through the one producer
`_fk_resolve.orphan_fk_violation_error`. A composite FK chain (a composite child
used as a parent key) is declined out-of-core with the new code
`out_of_core_composite_fk_chain_unsupported` instead of `out_of_core_parent_seed_missing`;
the job runs on the sequential route as before. Composite FK groups out-of-core are now
pinned strictly against the oracle (`tests/parity/test_phase_d_dcomp_composite_ooc*.py`);
the pre-existing route-level differences they surfaced are recorded in
`tests/parity/SEMANTIC_DIFFERENCES.md` (Dcomp-OOC section).

### Added (§CSV-PARAMS: declare headerless and non-comma delimited sources, 2026-10-23)

`FileSource` (format `csv`) grows three optional delimited-dialect fields:
`has_header` (default `true`), `column_names` (a list, for headerless files), and
`delimiter` (default `","`). A headerless file is read by setting
`has_header: false` and supplying `column_names` (the names mask rules key on);
`delimiter: "\t"` reads a TSV, `"|"` a pipe-delimited file. The profiler
(`scan` / STORM) honours all three, so a headerless file profiles under its
supplied names rather than pandas' positional `0,1,2...`. Additive and
hash-neutral: the three fields default to today's behaviour (a comma file with a
header row) and are omitted from the config dump at their defaults, so an
existing `format: csv` source validates, serializes, and fingerprints exactly as
before. The fields are csv-only; setting any on a `parquet` / `fixed_width`
source is a validation error, as is `has_header: false` without `column_names`
(including an empty list), `column_names` with a header, blank or duplicate
`column_names`, or a delimiter that is not a single printable character or a tab
(a line terminator or other control character, including NUL, is rejected at
config so the reader never meets a delimiter it cannot tokenize). The reader
additionally validates every consumed record's field count against `column_names`
with the stdlib `csv` parser, configured to agree with the pandas read it guards
(BOM stripped, no field-size cap, and the same blank-line rule, so a valid file is
never falsely rejected): a short/ragged row, an over-wide row, or an empty file
fails closed with a coded `PipelineValidationError`
(`source_file.column_count_mismatch`) naming the path, line and counts but never
a cell value, instead of pandas silently padding or shifting columns. Two byte classes that the
`csv` parser and pandas tokenize differently (so no sanitize step could keep the
two in agreement) are rejected outright before tokenizing, each with its own coded
error: a NUL byte (`source_file.nul_byte` -- not valid in a text delimited file;
pandas keeps it, so a NUL before a quote makes the quote literal), and a lone CR
(`source_file.lone_cr` -- a carriage return not part of a CRLF pair, i.e. an
old-Mac line ending or a CR inside a record, which the two readers treat as a row
boundary differently and so can shift a value into the wrong column without
changing the frame width). Only LF and CRLF line endings are supported. Because NUL and lone CR are rejected,
the scan and pandas agree on line boundaries for every admitted file; a residual
within-line disagreement (an unterminated quote the stdlib `csv` parser tolerates
but pandas rejects) is caught by the pandas read as a coded error
(`EmptyDataError`/`ParserError`, or the `frame.shape[1]` backstop), so no frame or
misaligned value escapes. Documented limitation: a line whose sole
field is quoted-empty, quoted-whitespace (`" "`, `"\t"`), or a bare/quoted
non-breaking space is treated as blank by the scan and not width-checked; pandas
pads it to a blank-equivalent row whose only non-NaN value is that single
whitespace field in its correct leading column (the rest NaN). This is accepted
because such a line carries no real field-aligned data, so no real value misaligns
and no cell leaks. Reuses the reserved `CODES.SOURCE_FILE_*` semantics
(no_header_columns, column_names_with_header, bad_delimiter, csv_param_on_non_csv)
and adds `column_count_mismatch`, `nul_byte`, and `lone_cr`.

## [0.14.1] - 2026-10-23

Adds the pinned-compile generation bundle over 0.14.0 (one new change, #302).

### Added
- `compile_pinned_plan_with_generation(config, reference_date=None) -> PinnedCompilation`
  returns the `PinnedPlan` and the `GenerationPlan` it was built from in a single compile,
  so window admission (`classify_window_from_generation_plan`) and execution
  (`execute_pinned`) cannot disagree. `compile_pinned_plan` is now a thin wrapper over it and
  is byte-for-byte unchanged.

## [0.14.0] - 2026-10-23

GEN-API Slice 1c engine foundations plus the fixed-width OUTPUT writer. Carries
every change on main since 0.13.0 (itemised below).

### Added
- Fixed-width OUTPUT writer (`write_fixed_width`), the fail-closed inverse of the
  reader: it stages to a temp file and atomically publishes, rejects any
  non-round-trippable value, and never names a cell value in an error.
- A `GenerationPlan`-based admission entry (`classify_window_from_generation_plan`)
  and the pinned-admission generation bridge, so a caller can admit a compiled
  generation plan without passing a full masking `Plan`.
- A digest-covered `reference_date` on `GlobalSettings`, letting a generation job
  pin its clock anchor inside the approved config; an unset value is omitted from
  the config dump, so existing configs hash unchanged.

### Fixed
- A `when:`-gated string-output mask is rejected on a numeric column; distribution
  nested-GOF unavailability now propagates; the unified-route evidence helper
  signature was corrected.

### Fixed (§PANDAS-RANGE-ERROR: coded error when the full-frame pandas oracle meets an unrepresentable value, 2026-10-22)

The full-frame pandas route converts every source column to pandas up front, so a
column holding a value pandas cannot represent — a date beyond year 9999, a
sub-microsecond `time64[ns]` — used to crash there with an uncoded exception
(`ValueError: year N is out of range`, `pyarrow.ArrowInvalid: ... non-zero
nanoseconds`) that named no column. `run_full_frame_route` now attributes the
failure to its source column and raises a coded
`ExecutionError(code="full_frame_value_unrepresentable")` naming the table and
column, and noting that the default native (Rust) route keeps columns in Arrow and
does not hit this limit. Error-path only: a run whose values all fit pandas is
byte-identical to before, and the bounded routes (chunked carry / out-of-core)
keep their own existing coded attributions. No up-front scan — the column is
identified only after the conversion fails.

### Fixed (§VAULT-PASSTHROUGH: reject `vault: true` on a passthrough column, 2026-10-22)

`vault: true` on a `strategy: passthrough` column used to pass compile and then
crash at vault-write time: a passthrough value is never masked, so the vault
would map a value to itself (no reversal capability), and the entry build
(`to_pylist` over the source values) raises on far dates and the `-2^63` marker
and silently truncates `time64[ns]`. The plan compiler now rejects it at
PLAN/COMPILE time with a clear coded `PlanCompileError`
(`vault_strategy_unmasked`) naming the table/column, alongside the existing
`vault_requires_cryptography` / `vault_requires_namespace` /
`vault_strategy_reversible` (fpe) vault guards. Config-only, so it runs in both
compile branches and in `run_config_only_checks`.

### Fixed (§WHEN-NUMERIC: reject a `when:`-gated string-output mask on a numeric column, 2026-10-22)

A `when:` row gate combined with a string-output strategy on an integer, float
or decimal column used to crash mid-run: matched rows became strings while
unmatched rows kept their numbers, and one Arrow column cannot hold both, so the
pandas route raised a raw `pyarrow.ArrowInvalid` at reconstruction. The class is now
closed at one of two points. Statically-typed string-output strategies fail closed at
plan-compile with a coded `PlanCompileError`
(`when_string_output_on_numeric_unsupported`) naming the table/column/strategy:
`truncate`, `redact` with a string replacement, `fpe`, `categorical` with string
categories, `text_redact` (unless its token is non-string), `text_mask` and `code_set`. Which strategies emit a string is read from the engine's own output
typing (`masked_output_type`), not a second list. Anything that cannot be typed at
compile (`faker`, whose provider return type is only known by running it; `bucket_perturb`,
whose output is data-dependent because values pass through when the date format does not
parse them; `bucketize` range labels; any other pandas-only string emitter) is caught at execution by one guard
in the `when:` gate wrapper, which raises `gated_string_output_on_numeric_unsupported`
before the write when string output would be mixed into a numeric column with a gate
that leaves rows unmasked. A gate that selects every non-null row turns the column
uniformly to strings, still works, and now casts the target to object explicitly instead
of relying on pandas' deprecated implicit upcast. Valid configs are unaffected: a numeric `redact_with`,
numeric categorical categories, a non-numeric source column, an FK-child column,
and whole-column masking (no `when:`) all still run, and `hash` keeps its own
existing coded guards (`gated_hash_on_integer_unsupported` /
`float_canonicalization_unsupported`).
Profile-dependent, so it is recorded in `checks_skipped` under `no_profile=True`.

### Confirmed closed (§MEM-EST-DTYPES: byte-estimate routing on category/tz columns, 2026-10-22)

Added an explicit end-to-end regression (a categorical/dictionary column and a
tz-aware timestamp column together, masked through `run_pipeline` with
byte-estimate routing on, matching routing off) confirming the byte-estimate
router no longer crashes on these dtypes (hardened earlier by the Arrow-type
classifier: a dictionary column is unpriceable and routes bounded; a tz-aware
timestamp prices as `datetime64[ns]`). No production change.

### Fixed (Distribution-integrity: nested-GOF unavailability now propagates, 2026-10-22)

The quality report no longer silently overclaims goodness-of-fit coverage. A
column's nested GOF metric (`marginal.columns[*].extra_metrics.ks_complement` /
`chi_cramers_v`) can be incomparable even when the column's PRIMARY similarity is
comparable — for example a constant or fully-disjoint categorical whose
chi-square has no identifiable support, or a numeric column with no histogram.
Previously only the primary `comparable` flag fed the report, so that GOF
unavailability produced no omission and no warning, and a reader could not tell a
reported GOF metric from a missing one. `quality.report` now emits a
`gof_unavailable` warning (`{source: "fidelity", code: "gof_unavailable", detail:
{column, metric, reason}}`) for each incomparable nested GOF metric, independent
of the primary score (a column can be score-comparable, so not an omission, and
GOF-unavailable here). Additive and deterministic: `omissions` is unchanged, no
existing report digest changes, and warning ordering stays byte-stable.

### Added (Fixed-width OUTPUT writer, 2026-10-22)

New public `decoy_engine.write_fixed_width(frame, layout, path)`: the inverse of
`read_fixed_width`. It materializes a pandas DataFrame to a newline-delimited
fixed-width file per a `FixedWidthLayout` such that `read_fixed_width` reads back
the exact frame. Inversion is verified against the reader's own per-column decode
(a field is accepted only when the reader reads it back unchanged), so the
writer fails closed on any value that would not round-trip exactly: overflow,
a string whose strip-side edge is the pad character, an integer whose trailing
digits the pad-strip would remove, null/NaN, a type mismatch, an embedded
newline, or a non-UTF-8-encodable character. Publication is failure-safe: records
are written to a temp file and `os.replace`d into place only on full success, so
a fail-closed failure mid-frame leaves the canonical path untouched. Errors are
PII-safe (position + column + length, never the cell value; no cause/context
chain), mirroring `FixedWidthParseError`. `FileTarget` now accepts
`format="fixed_width"` with a required `layout` (mirroring `FileSource`); cloud
targets (`S3Target`/`GCSTarget`) still reject fixed-width output. New
`FixedWidthWriteError`. The engine does not itself write output targets; CLI and
platform wiring to call this primitive are separate follow-up slices.

## [0.13.0] - 2026-10-22

### Added (GEN-API Slice 1b-E: pinned deterministic generation + plan fingerprint)

New `decoy_engine.generation.pinned` module: `compile_pinned_plan(config, reference_date)` and
`execute_pinned(plan, seed)`. Pinned execution is a pure function of (plan, seed, runtime identity):
the seed is required (there is no external `derive_key`), `determinism: fresh` is refused, `windowed_date`
anchors resolve `now`/`today` against the plan's `reference_date`, statistical specs carry a pinned
snapshot digest that threads through null injection, tables run in a deterministic topological order over
sorted names, the runtime identity (engine, numpy, pandas, pyarrow, python, tz) is checked before the
seed-independent canonical plan fingerprint is trusted, and a pinned `pandas.option_context` keeps ambient
settings from moving the generated bytes. A pinnable-type allowlist admits the pure column types plus
statistical (with a pinned digest), `windowed_date`, and grouped / group_key; faker and formula are refused
in this mode. One recursive scan refuses live `${var/env/storm}` tokens across the whole decoded config and
plan at both compile and execute, and a snapshot-content guard scans decoded external snapshot JSON before
any validator, so no error path can echo a live token or a secret. Ordinary (non-pinned) generation is
byte-identical to before: the null-injection snapshot-digest fold is gated to pinned mode only. Underlies
binding a platform Generation API key to a reproducible job.

## [0.12.0] - 2026-10-22

### Added (GEN-API Slice 0: windowed generation primitive)

New `decoy_engine.generation.window` module: `generate_rows(plan, *, table, offset, count, seed,
budget_bytes, deadline_s)` produces a random-access `[offset, offset+count)` row window for a Class-A
(seekable, reproducible) generation plan, byte-identical to the equivalent slice of a full
`generate_tables` run, plus `classify_window` / the `_window_admission` admission model that refuses
ungenerable configs (formula, non-finite/overflow numeric edges, tz-aware or out-of-range datetimes,
non-monotonic/oversize freetext) before generation. Hardens the shared statistical sampler against
zero-weight / subnormal histograms (no-op on normal specs). Underlies the platform Generation API.

## [0.11.0] - 2026-10-21

### Added
- `decoy_engine.connectors.postgres_snapshot`: a read-only, structured-selection
  Postgres-to-Parquet snapshot primitive over DuckDB's postgres scanner (DB-input
  Slice 0, #291). One ATTACH + one transaction for multi-table snapshot consistency,
  atomic publish, identifier-safe (no raw SQL), offline extension load, DSN never
  persisted, preserve-or-reject type fidelity. Unused by the engine itself; the
  platform wires it as a managed database source.

### Changed (STORM taxonomy rename: engine half, 2026-10-22)

Pre-GA hard rename (no shims) retiring the prototype name `storm` as an internal
package. `src/decoy_engine/storm/` is split by concern into three packages:
`decoy_engine.detection` (detectors, patterns, validators, NER, domains,
name-hints, detection types), `decoy_engine.profiling` (the column profiler,
classification, distributions, sentinels, recommendations, model_pack, features,
eval, profile types) and `decoy_engine.verification` (the post-mask pass).

Public symbol renames (top-level re-exports updated): `run_storm` ->
`profile_columns`, `StormProfile` -> `ColumnProfile`, `run_storm_post_mask` ->
`run_post_mask`, `StormPostMaskReport` -> `PostMaskReport`; `DetectorMatch`,
`FieldStats`, `SentinelFlag` and the exception classes keep their names at new
import paths. The engine-internal `storm_profiles_to_snapshot` ->
`profiles_to_snapshot`.

Behavior, output, algorithms are unchanged. `storm` is retained as a product
label on every user-facing / wire / persisted / telemetry surface: the
`run_storm` config field, the `"storm-post-mask/v1"` schema string VALUE, the
`"storm.scan"` event, `storm_run_group_id`, and the `/storm/...` routes are all
unchanged. Two guard sentries enforce the rename (no `decoy_engine.storm`
import; no leftover renamed-away symbol name). This is the engine half of a
three-repo coordinated change; the decoy-platform and decoy CLI consumer
migrations (and the CI-pin sequencing) are separate PRs. Plan:
docs/plans/2026-10-09-storm-split-taxonomy.md.

### Added (DuckDB Postgres snapshot input primitive, 2026-10-20)

New `decoy_engine.connectors.postgres_snapshot` module: a read-only snapshot-to-Parquet
materialization primitive over DuckDB's `postgres` scanner. `snapshot_tables_to_parquet(config,
selections, dest_dir)` takes one read-only ATTACH and one transaction across all selected relations,
exporting each as an enumerated-column `COPY ... ORDER BY ... TO parquet` with atomic publish (the
staged directory is renamed into place only after every relation succeeds; all staged and spill
files are removed on any failure, timeout, or cancellation). Structured selection only (schema,
table, and an explicit column list, validated and quoted as identifiers); there is no raw-SQL path.
The engine never persists the DSN (`SecretStr`, runtime only), and coded, redacted errors never
carry the DSN, a value, or raw exception text. Rejects case-colliding source identifiers,
non-standard array lower bounds, and value or type classes the scanner would silently degrade. Loads
the pinned `postgres` extension from a bundled directory offline (no network install). The engine
itself does not call it; the platform wires it in as a managed database source in a later slice.

## [0.10.0] - 2026-10-20

Observability release for the platform pickup: engine main `bd40efd4` (OBS-2 merged). Adds the four additive, leak-safe job-log evidence fields (unified-slice per-column attribution, structured route-decline codes, per-strategy branch counts, and the bounded value-free row-error summary), on top of the OBS-1 job narrative (from 0.9.0), with the OBS-1b log/error leak scrub added in this release. Companion abi-3 unchanged (`decoy_engine_native` 0.1.0; no native code change). Version label only; no masking/generation/determinism change versus main.

### Added (OBS-2: job-log completeness evidence, 2026-10-19)

Four additive, leak-safe diagnostic fields at the engine boundary so a consumer can report a
complete job log. None changes masked or generated output, row order, dtypes, schema metadata,
determinism, or any accepted-job result; every new field carries closed codes, counts, positions,
and schema identifiers only, never a cell value, expression, raw exception, provider string, or the
row-error reason text.

- Each unified-slice node entry under `quality_metrics["unified_slice_activation"]["nodes"]` now
  carries `table`, `columns`, and `strategy`, read from the plan node, so a consumer attributes a
  masking step to its columns without splitting the composite `node_id`.
- `quality_metrics["chunked_route"]` (and `chunked_route_by_table`) gains `decline_records`: a list
  of `{code, table, column, table_wide}` emitted at each routing-decision source, where `code` is a
  member of the closed `RouteDeclineCode` vocabulary. It replaces the per-column attribution that was
  only recoverable by parsing the free-text `reroute_reason`, which is unchanged.
- The same payload gains `strategy_branch_calls`: table-level per-strategy branch-activation counts.
  The per-column `calls` field keeps its own meaning.
- A bounded, value-free `RowErrorSummary` (counts per column by trigger, a capped sample of
  positions, an exact observed total, and a completeness state) rides `RowErrorsFailedError` and
  `ValidatorFailedError`, and appears on completed runs as `quality_metrics["row_error_summary"]`
  (or `row_error_summary_by_table`). `RowErrorsFailedError.records` keeps its existing meaning.

### Changed (OBS-1b: log and error leak scrub, 2026-10-19)

Exception messages and child output no longer reach logs or the job's visible error. The storm
scan, `_log_stats` and custom-provider loaders log the exception type only, the geo
generalizer no longer logs a restricted zip3 prefix, and `storm.scan`'s `emit_step` carries the
type name. `IsolatedRunResult.error` is now a safe summary built from the return code, signal, a
stable reason (`no_result_envelope`, `memory_marker_in_stderr`, `memory_shaped_signal`), memory
figures and the route-ineligibility markers the governor matches, for every producer: child
stderr and stdout, the worker envelope, the in-process path and both commit-failure branches. It
no longer includes the stderr or stdout tail, the exception message or the output path. Routing
and classification are unchanged. The leak sentry now covers `emit_step(error_msg=)`, the
`error=` field, the worker envelope and the error-text builders, follows assignments, flags the
exact names `z3`, `z5`, `zip3`, `zip5`, `zipcode` and `prefix`, and runs with no allowlist
entries for the sites fixed here.

### Added (F-audit: no-legacy generation compute audit, 2026-10-19)

Phase F closes with an audit of where generation computes. It changes no engine behavior; the
new tests and their matrix live under `tests/parity/` (`_f_audit_matrix.py`,
`test_phase_f_audit_*.py`). Generation has no compiled path by design, because the Rust selection
slice (FR3) was shelved after it measured slower than vectorized RNG. The audit proves that instead:
every generator kind runs on the backend its dispatch predicates classify it for (admitted plans on
the core, the rest on the legacy whole-table generator for a named reason), resident and bounded
streaming give the same values over different batch partitions, and generation never enters the
deterministic pool-index derivation that leads to the compiled kernel. The generate -> mask -> sink
mixed route is checked from the generate side and across the hand-off. Producer outputs for
`sequence`, sequential `reference` and `windowed_date` are now witnessed at their real compute
boundary, and a witness no longer grants a label over an empty or all-null comparison.

### Added (F4a: lower-tier generation capacity evidence, 2026-10-18)

An opt-in benchmark (`tests/perf/test_f4a_gen_capacity.py`, `-m benchmark`) now measures
generation and a mixed generate-then-mask job at 1M and 10M rows. Each run is supervised from
outside the worker, so peak RSS comes from `wait4` and not from the process under test. It checks
the peak against a ceiling declared before the 10M run, checks that pure-generation RSS stays flat
from 1M to 10M (the mixed job grows about 1.71x, bounded and under its ceiling, because it keeps the
child and resolved FK keys resident), checks that a rerun commits identical content, and records
which backend produced each generated column. The committed results and the declared ceilings are in
`docs/records/2026-10-18-f4a-gen-capacity.md`. The 100M tier and the platform evidence transport
are separate slices. Measured: pure generation holds a flat peak (211 MB at 1M, 227 MB at 10M);
the mixed job stays under its ceiling but grows 1.71x from 1M to 10M (841 to 1436 MB) because
the FK carrier holds child keys resident. No engine behavior changes.

### Changed (windowed_date admitted to unified generation, strict anchor contract, 2026-10-18)

`windowed_date` is now admitted into the unified generation core; it was declined before.
The anchor must be a strict, absolute, timezone-naive ISO date (`YYYY-MM-DD`) or ISO
datetime. String anchors, `date32`, and timezone-naive `timestamp` anchors are accepted.
`now`, `today`, timezone-bearing, ambiguous, partial, and non-ASCII forms are rejected. A
genuine null anchor propagates to a null output and consumes no draw. A non-null anchor
that fails the grammar, parses to NaT (including `""` and `"NaT"`), falls outside the
supported range `[1700-01-01, 2200-12-31]`, or overflows raises `WindowedDateError`
(fail closed). The change lives in the shared `apply_windowed_date`, so the windowed_date
mask strategy inherits the same stricter contract. A timezone-aware anchor, a non-ISO
string anchor, or a date outside `[1700, 2200]` that previously masked now fails closed
with `WindowedDateError`, and a null anchor now yields null instead of raising. This is a
pre-GA, fail-closed behavior change on the mask path.

### Changed (generation re-baselined to one route-independent core, 2026-10-18)

Resident and streamed generation now run a single core (`generation/_streamed.py`),
so a job produces the same data whether it streams to a sink or stays in memory. This
replaces the earlier requirement that streamed generation match today's bytes exactly.
The guarantee is now reproducibility (the same seed, config, and engine minor version
give identical bytes) and route-independence, with the generation golden re-frozen to
the accelerated output. The only observable output change: an all-null column and a
zero-row table generated through the unified core now declare an Arrow `string` type
instead of the previously inferred `null` type. Every generated value is unchanged, so
`SEED_PROTOCOL_VERSION` is not bumped. A zero-row generated table in a mixed
generate-then-mask job matches the full-frame oracle.

### Added (bounded, reserve-before-allocate generation, 2026-10-18)

`generate_tables_streamed(plan, *, sink, budget_bytes=None, ...)` generates an eligible
plan in bounded batches into a transactional sink; `generate_tables` runs the same core
into memory. A run-scoped budget ledger reserves memory before each stage allocates, so
a column with no defensible memory bound is refused with `GenerationUnboundedError`
before any provider runs, and a job that would exceed the ceiling raises
`GenerationBudgetExceeded` instead of allocating past it. Eligible families: sequence,
categorical, built-in faker, null_mask, and reference without cardinality repair.

### Changed (Arrow-native write-back for string FK keys in the mixed route, 2026-10-18)

The mixed generate+mask route resolved foreign keys with pyarrow but then wrote the result
back through a full Python list and a pandas round trip. For string keys the resolved column
is now typed in Arrow directly (null array when empty or all null, otherwise `string`), with
no Python list and no pandas. Output is byte-identical to the full-frame oracle. Integer keys
keep the existing write-back. At 10M rows (2M parent, 8M child, 1% orphans) the external peak
RSS fell from 2009 MB (baseline) and 1906 MB (Arrow resolve with a Python-list write-back) to
about 1419 MB.

### Changed (date-of-birth generation is seed-stable, 2026-10-18)

`person_dob`, the formula helper `date_of_birth`, and `faker_type: date_of_birth` columns now compute the age window against a fixed
anchor date (2026-10-16) instead of today's date. The same seed gives the same dates on every
calendar day. Before this, the generated and masked dates of birth moved each day with Faker's
clock. The draw still uses Faker's own `date_time_ad`, so the date distribution is unchanged.

The anchor equals the date the F0 oracle was recorded on, so the output matches the F0 oracle
and the composite_person masking output recorded before the change. Not covered: the Mimesis
`person_dob` backend.

### Added (mixed generate+mask jobs mask on the Rust routes, 2026-10-17)

Under `execution_mode="auto"` (the default), a job that generates some tables and masks others
now runs its mask tables on the bounded chunked Rust routes. Generation is unchanged and stays
held in memory. The output is byte-identical to the full-frame mixed path, and all tables
publish in one transaction. Before this, any generated table sent the whole job to the
full-frame pandas path.

Jobs the route does not admit still run full-frame with the same output. These are fpe,
text_mask, top_code, geo_generalize, and nested columns; composite foreign keys; the
out-of-core mask driver; and generated output that holds nulls, NaN, or nested values. The
route is on by default. Its kill switch is `MIXED_ROUTE_ENABLED` in
`decoy_engine/execution/_mixed_static.py`.

## [0.9.0] - 2026-10-16

Phase D release for the platform pickup: engine main `1a180f2e`. Carries the Rust out-of-core FK kernels (D1-D4 + the reorder parent-size guard), GAP9 native-thread honoring on the sequential + out-of-core routes, the out-of-core null-bearing-int ingest guard, and consistent hashing of integer columns that contain nulls. Companion abi-3. Version label only; no engine behavior change versus main.

### Fixed (hash over integer columns with nulls is consistent across routes, 2026-10-16)

Hashing an integer column that holds a null was rejected with `null_bearing_int_unsupported`
on the full-frame, sequential, and chunked routes, and the out-of-core FK route did not check
for it at all, so it masked the column while the others refused. Ungated `hash` over such a
column now runs on every route and gives the same tokens on each (full-frame, sequential with
and without the companion, native chunked, out-of-core, unified slice). The keys come from the
exact integers recorded at ingest, so a `uint64` maximum and an `int64` minimum hash exactly.
A null stays null. `truncate` and `categorical` over an integer column with nulls remain
rejected.

Conditional (`when:`) hashing of an integer column is not supported yet. It is now rejected
with `gated_hash_on_integer_unsupported` before the affected table masks, where it previously
failed late with a type error. The out-of-core route rejects any `when:` predicate with
`out_of_core_when_predicate_unsupported`, so the new code is raised on the other routes.

The out-of-core FK route now runs the null-bearing-integer guard for `truncate` and
`categorical`, matching the other routes.

### Changed (native FF1 for text_mask spans, 2026-10-15)

`text_mask` now uses the existing Rust FF1 kernel for eligible `ssn`, `us_phone`, and
`us_zip` ZIP+4 spans on the unified, chunked, and sequential routes. The kernel preserves
separators and produces the same bytes as the Python oracle, with the same detector-specific
key and tweak. ZIP5, checksum detectors (`pan` and `npi`), and non-ASCII cells keep the Python
path. Within an eligible cell, each declined span runs through Python once in span order.
Warnings, sub-floor notice counts, and errors remain unchanged.

An absent companion or a kernel exception sends the affected spans to the Python oracle.
The existing native redact/passthrough path remains available. This change adds no Rust code
and does not change the out-of-core route.

### Changed (text_mask reuses one thread-local Faker for span synthesis, 2026-10-10)

`text_mask` synthetic spans (the `faker` strategy) now draw from a single thread-local `Faker`
instance, re-seeded per span, instead of constructing a fresh `Faker()` on every span. Output is
byte-identical: `seed_instance` resets the generator before each draw, so a reused instance
reproduces a fresh one char-for-char across every reachable method (`name`, `first_name`,
`last_name`, `address`, `city`) and the `name()` fallback. Constructing the instance was the
dominant per-span cost (roughly 8-10x the reused draw), so the faker path and the realistic mixed
masking cell get materially faster with no change to masked values, keying, or raw-value isolation.
The instance is thread-local so concurrent caller threads never share a generator across a
reseed-then-draw sequence.

### Fixed (chunked native route reports fail-closed errors and warnings in work order, 2026-10-10)

The chunked native masking loop now visits plan-node columns in canonical work order (the
`_runner.order_work` order the pandas oracle uses, which for a native-admitted table is the sorted
column name) instead of source-schema order. Two effects are now byte-identical to the oracle when
schema order and work order differ: a fail-closed strategy (a `text_mask` sub-floor span with no
policy, or an `fpe` per-row failure) raises for the same first column the oracle names, and the
per-chunk operator warnings (`fpe` residual-risk and `text_mask` sub-floor) are emitted as one
work-ordered stream ahead of the projection warnings, rather than grouped by strategy after them.
The output table keeps source-schema column order unchanged; only the raise and warning order
moved. This also corrects the same latent ordering divergence on the `fpe` native route.

### Changed (text_mask admitted to the native routes as ARROW_PYTHON, 2026-10-10)

A `text_mask` column now runs on the chunked and unified native routes as an `ARROW_PYTHON`
operator, so it no longer forces its whole table onto the pandas oracle; the siblings stay native.
The native wrapper reproduces the shipped `TextMaskHandler` per cell (no Rust kernel; the Rust
deterministic-span kernel is C6b-ii), so output, warnings and errors are byte-identical to the
oracle: it keys its fpe/faker/date_shift spans off the resolved mask key, the handler's one
aggregate `text_mask_sub_floor_span_handled` warning is built outside the per-cell mask and rides
`ExecutionResult.warnings` (per column on the unified route, per chunk on the chunked route) and
never the output, and a fail-closed sub-floor span (an fpe span below the FF1 domain floor, or a
failed checksum, with no `sub_floor_span` policy) raises the same `StrategyError(code=
"fpe_unencryptable_domain", strategy="text_mask")` the handler raises. Per-cell throughput is
unchanged; the win is the table no longer leaving the native route. Only a truthy `ner` config
declines to the oracle (it loads a spaCy model); a non-string token and a non-list `detectors`
are normalized exactly as the oracle does and stay native. On the chunked route the output is
pinned to `pa.string()` on every chunk; a `large_string` source declines to the oracle (and is
masked there), a numeric or dictionary source keeps the existing
`chunked_text_mask_source_dtype_unsupported` rejection, and a later null-typed chunk is rejected,
not cast. `text_mask` with a `when:` predicate stays on the oracle on both routes, as before.

### Changed (format-preserving encryption on the native routes, 2026-10-10)

An `fpe` column now runs on the chunked and unified native routes through a compiled Rust FF1
kernel, instead of falling to the pandas oracle. Output, per-row errors, the fail-closed kill,
the residual-risk warnings and the route metrics are identical to the oracle: the kernel is
byte-matched to `transforms/_ff1.py`, the first per-row failure raises the same `StrategyError`
code the shipped handler raises, and the two residual-risk warnings
(`fpe_partial_plaintext_disclosure`, `fpe_join_group_active`) stay computed in Python at the
oracle's invocation scope and ride `ExecutionResult.warnings`, never the output, so determinism
fingerprints do not move. Checksum modes (`checksum` set) stay on the Python path by design and
decline to the oracle with a coded reason; a missing or ABI-incompatible companion declines the
whole table. A non-string, dictionary-encoded or `large_string` source declines to the oracle.
The companion ABI moved to `decoy-native-abi-3` (the FF1 entry point), and
`native_companion_status()` / `KernelAvailability` now also probe the FPE kernel.

### Changed (deterministic Faker over numeric sources on the native routes, 2026-10-09)

Deterministic Faker (and the `allow_collisions: true` alias) over a `bool`, signed-integer or
unsigned-integer source now runs the native routes, output byte-identical to the pandas oracle.
The draw keys from the source value, so admission is conservative: on the chunked route a column
admits only from a stream whose schema is guaranteed (resident slices or fixed-schema reconstructed
batches) and whose schema metadata is in a closed allowlist (metadata absent, or plain pyarrow
`b"pandas"` metadata with an identity column mapping whose per-column `pandas_type` and `numpy_type`
match the physical type). Any other shape, and any ordinary table iterable, declines to the oracle
with `faker_conversion_schema_not_guaranteed` or `faker_conversion_metadata_not_allowlisted`, so the
output is unchanged there. The unified full-frame route admits the same families for a single-table
job whose pandas round trip is value-identical (including a pandas nullable `Int64`/`UInt64` column),
which the conservative chunked allowlist still declines; the asymmetry is intentional and safe.
Float and temporal sources are not admitted (deterministic keying cannot encode a float, and the
Arrow `-2**63` timestamp sentinel is a pandas `NaT` hazard).

Pre-GA output-type change (option A): an admitted deterministic-Faker column over bool/int/uint
whose output is empty or entirely null is now Arrow `string` on every route, where pandas inferred
`double` (empty) or `null` (all-null) before. The string-output provider makes `string` the honest
type, and value-bearing output was already `string`. Only the empty/all-null case changes, and only
for a column that newly admits; every other column is unchanged. Under ROUTE-OUTPUT-CONTRACT the
full-frame and unified routes carry pandas string metadata on that column while the chunked route
carries none, as for the other pinned strategies.

### Changed (internal: faster text_redact on ASCII-dominant free text, 2026-10-09)

The native `text_redact` operator now runs its eight lookaround-free detectors (email, us_phone,
pan, iban, ipv4, icd10, npi, url) in the compiled companion for cells in the ASCII-safe domain
(every code point below 0x80 and none in 0x1c-0x1f), where the engines' character-class semantics
provably coincide. The three lookaround detectors (ssn, us_zip, street_address) and every cell
outside that domain (non-ASCII, a 0x1c-0x1f separator, a lone surrogate, a non-string) stay on the
Python path, so output is byte-identical to before on every input. With no companion, or an older
or catalog-skewed one, the whole column runs the Python path unchanged. This is an internal
throughput change for large ASCII-dominant free-text columns; configuration, output and the golden
snapshots are unchanged.

### Fixed (bucket_perturb date_format that destroyed dates, 2026-10-07)

A `bucket_perturb` column whose `date_format` has no date directive, such as `ISO8601`,
`mixed` or `foo`, used to replace every date that parsed with the format text itself. The job
succeeded and the column held `mixed` in every row. It now fails before any masking or output write
with `bucket_perturb_date_format_unsupported`, naming the column and asking for a concrete pattern
such as `%Y-%m-%d`. The check runs in `compile_plan` and `run_config_only_checks`, covers a
`nested` bucket_perturb child, and is repeated in the handler and both out-of-core paths for
configs that skip compile. The native route declines the same formats.

A format that has a date directive is accepted: `%Y`, `%d/%m/%Y`, `%Y-%m-%dT%H:%M:%S%z` and
`100%% %Y` all still run and give the same output. Time, fractional-second and timezone directives
still write midnight, zero or nothing, because the strategy perturbs the calendar date. An unknown
directive such as `%Q` now fails up front as a coded error instead of a bare `ValueError` during
the run. Leaving `date_format` unset still autodetects.

### Changed (auto-chunk keeps a `when:` table chunked for more reference types, 2026-10-07)

A large job whose `when:` predicate reads float, timestamp, date32, date64 or large string
columns now auto-chunks instead of running whole-frame, as does one that reads an integer or
bool column with a known zero null count (Parquet footer or resident table). The `when`
selection and every masked column equal the whole-frame run. Passthrough columns, including the
columns the predicate reads, follow the auto-chunk output contract and equal the source column
exactly, so these jobs now show its visible differences from a whole-frame run: a NaN float
stays NaN (whole-frame writes null), and `large_string` and `date64` keep their type
(whole-frame writes `string` and `date32`). A reference that is an integer or bool with nulls, has no null-count
statistic, or is a dictionary, decimal, nested, time or duration column still runs whole-frame,
and the target must still be a string. An explicit chunked run is unchanged.

### Breaking (pre-GA): every `when:` predicate must be in the closed grammar, 2026-10-07

A `when:` outside the closed grammar was already refused when a config loaded through
`PipelineConfig`. A config that reached the engine as a raw dict, a hand-built or deserialized
`Plan`, or a direct engine call skipped that check, and its predicate ran through pandas
`DataFrame.eval`. All of those callers now meet the same rule.

- `compile_plan` and `run_config_only_checks` raise `PlanCompileError` with code
  `when_outside_closed_grammar` and path `tables.<table>.columns.<column>.when`. The same code
  covers a `when` that is not a string; the old behavior dropped it and ran the column ungated.
  A blank or whitespace-only string still means no gate.
- A compiled `Plan` is checked again before any handler, provider or sink runs:
  `PandasExecutionAdapter.run`, `run_single` and `run_sequential`, `generate_tables`, and
  `plan_from_yaml` (so a stored plan fails when it loads). The error is
  `ValidationError` with the same code, naming the table and column. A bad predicate on a later
  table can no longer surface after an earlier table was written.
- `_eval_predicate` checks the grammar before it calls pandas, for callers that never had a
  `Plan`, and raises `StrategyError` with the same code.
- Error messages and exception chains no longer carry the predicate. A predicate can embed data
  values (`ssn == '123-45-6789'`), and pandas and Lark errors quote it, so the evaluator's two
  messages, `parse_when` and the pandas boundary now name the column and strategy only, and
  tracebacks show no cause.

Migration from the pandas forms that used to work:

| Was | Use | Note |
|---|---|---|
| `x.notnull()` | `x >= ''` on a string column, `x < 0 or x >= 0` on a numeric column | The grammar has no general null test. These select the non-null rows on numpy-backed and on pandas nullable dtypes (`string`, `string[pyarrow]`, `Int64`, `Float64`). They do not work on other types (dates, booleans, nested). |
| `x.isna()` | `not (x >= '')` on a string column, `not (x < 0 or x >= 0)` on a numeric column, only when the column has a numpy dtype (object strings, `float64`) | There is no grammar equivalent when the column has a pandas nullable dtype. NOT of a missing result is missing, so on `string`, `string[pyarrow]`, `Int64` and `Float64` these select zero rows and the column is left unmasked. Pandas-written Parquet restores those dtypes. Drop the gate, or wait for the null-test grammar extension (tracked separately). |
| `x.isin(['a', 'b'])` | `x in ['a', 'b']` | |
| `x.between(1, 5)` | `x >= 1 and x <= 5` | |
| `0 < p < 3` | `p > 0 and p < 3` | Chained comparisons are refused. |
| `~(x == 1)`, `a & b`, `a \| b` | `not (x == 1)`, `a and b`, `a or b` | |
| `flag` (a bare boolean column) | `flag == True` | |
| `age > 17 + 1` | `age > 18` | Fold the arithmetic into the literal. |
| `s == b'x'`, `s == f'{y}'` | `s == 'x'` | Bytes and f-string literals are refused. The bytes form never equals a string, so the two are not the same predicate. |
| `` `my col` > 4 `` | rename the column to `my_col`, then `my_col > 4` | Names are ASCII letters, digits and `_`. |
| `a != b` (two columns) | no equivalent | Compare each column with a literal, or drop the gate. |
| `s.str.startswith('A')`, `len(s) > 3`, `@limit` | no equivalent | Enumerate the values with `in [...]`, or drop the gate. |

### Changed (positional `categorical` and REUSE `faker` under `when:` run natively, 2026-10-08)

A non-deterministic `categorical` or a non-deterministic REUSE `faker` under `when:`, over a
string source with string predicate references, now runs on the native routes (unified full-frame
and native chunked) instead of the pandas oracle. The output is unchanged: every covered column is
byte-identical to the d-1 oracle, because the native routes key each selected row on the same
full-table position. Two shapes still run on the oracle: `windowed_date` under `when:` (no native
kernel yet), and a numeric-source faker under `when:`. The unified route falls back to the
full-frame oracle (same bytes) for a numeric-source faker or a non-string predicate reference; the
chunked route rejects a non-string target or reference with
`chunked_categorical_nondeterministic_when_not_supported` /
`chunked_faker_nondeterministic_when_not_supported`, because its per-chunk predicate evaluation
could otherwise select different rows than the whole frame. Columns with no `when:` are unchanged.

### Changed (pre-GA output: positional draws under `when:` key on the full-table row, 2026-10-08)

A `when:` predicate on a non-deterministic `categorical`, a REUSE `faker`, or a `windowed_date`
column now keys each selected row's draw on its full-table row number, not on its position within
the selected subset. A selected row therefore gets the same value it would in an ungated run, so
changing the predicate (or adding rows elsewhere) no longer shifts the output of rows whose own
values did not change. This is a pre-GA output change for these three strategies under `when:`;
columns with no `when:` are byte-identical to before. Nested children (keyed on the leaf position)
and the order-dependent stream strategies (`shuffle`, Faker UNIQUE/MATCH/SCALE, `joint_mask`) are
unchanged. (C8-iii-d-2 then moved the string-source `categorical` and REUSE `faker` cases onto the
native routes with identical bytes; see the entry above. `windowed_date` under `when:` still runs
on the oracle.)

### Changed (`when:` runs natively for text_redact, bucket_perturb and date_shift, 2026-10-07)

A `text_redact`, `bucket_perturb` or `date_shift` column with a `when:` predicate now runs on the
native chunked and unified routes, with output, row errors, warnings and metrics equal to the
pandas run. The existing config limits still apply: no NER for `text_redact`, an explicit
strftime `date_format` for the two date strategies, no `group_by` for `date_shift`. A
`date_shift` value that fails to parse in a selected row is a `format_error` row error at its
position in the chunk (chunked route) or table (unified route); an unselected row never errors.
On the explicit chunked route, a `bucket_perturb` column with a closed-grammar `when:` and an
explicit format no longer raises `chunked_bucket_perturb_when_not_supported`; other
`bucket_perturb` plus `when:` columns still do.

### Fixed (`bucket_perturb` with `date_format: mixed` or `ISO8601`, 2026-10-07)

These pandas format names are no longer run natively. Native execution raised a `ValueError` on
values whose UTC offsets differ (for example `+01:00` and `+02:00`), and the result depended on how
the rows split into chunks or batches. Such jobs now run on the pandas route instead, and their
output is the same as before (jobs that ran natively, with ordinary dates, one UTC offset, or
all-null or empty input, produce byte-identical output).

Superseded the same day: both values (and every other format with no date directive) are now
rejected before the job runs; see "bucket_perturb date_format that destroyed dates"
above. The native decline remains as a second line behind that check.

### Added (memory evidence on capped isolated runs, 2026-10-07)

`run_pipeline_isolated` with `mem_cap_bytes` now samples the child's `VmData` (or `VmSize` for
`rlimit_kind="as"`) every 50 ms while it waits and returns the result as
`IsolatedRunResult.memory_evidence`: sample count, last and peak size, the age of the last sample,
why sampling stopped, and a `suspected_memory_pressure` flag. `to_dict()` returns JSON primitives.

The flag is a suspicion, not a verdict. It is set only when the child died without a result
envelope and its last sample, taken within 250 ms of the driver seeing it exit, was within
max(64 MiB, 10% of the cap), bounded to half the cap, of the cap. A timeout never sets it. A native
allocator that gets NULL back at the cap and segfaults is still classified `crashed`; the evidence
is what tells it apart from an unrelated crash. Outcomes, return codes and every existing error
text are unchanged, except that an abnormal-exit error with samples gains a trailing
`; memory: last X MiB, peak Y MiB of Z MiB (kind)` (sizes only). Uncapped and in-process runs carry
no evidence.

### Fixed (deterministic Faker over integer columns with nulls, 2026-10-07)

A deterministic `faker` column over an integer column that holds at least one null no longer
fails the job with `float_canonicalization_unsupported`. Each non-null value now maps to the same
fake value it gets in a column with no nulls, including values past 2**53 and unsigned 64-bit
values, and nulls stay null. This holds on the whole-frame, sequential and chunked routes, so a
chunked run no longer depends on which chunks happen to contain a null.

Jobs that worked before produce the same output. A `when:` gate that selects every non-null value
works with any provider. With a string-output provider, a gate that leaves a non-null number
unselected still fails at output conversion, as a partially gated type-changing column already
did. A float source column still raises `float_canonicalization_unsupported`.

A `when:` gate whose predicate evaluates to a missing value (a nullable boolean) now remaps row
errors to the right rows instead of raising on the missing value.

### Changed (positional Faker runs natively over numeric and boolean sources, 2026-10-07)

A non-deterministic `reuse` Faker column over an integer, unsigned integer, boolean or
floating-point source now runs on both native routes. It ran natively only over string sources
before, and a numeric source sent the table to the pandas path. Output is unchanged: the same
values, types, `b"pandas"` metadata, warnings and row errors. Which rows count as null comes from
pandas' own conversion of the source chunk, so a float NaN is null or a value exactly as it is on
the pandas path, under NumPy, nullable and Arrow-extension dtypes alike. On the full-frame route
the existing round-trip check still declines a default-conversion integer with nulls and a float
holding NaN. Deterministic Faker over a non-string source, and every temporal, decimal, binary,
nested, float16, null-typed and dictionary source, still run on the pandas path.

### Fixed (isolated-run memory failures after the job returns, 2026-10-07)

An isolated run that hit its memory cap while staging outputs or row errors, or in the worker's
outer handler, was reported as `crashed`. Both now report `oom_killed`, as a failure inside the
job already did. The stored error text for an Arrow `Wrapping <value> failed` message now has the
cell value replaced by `<value>` before the 500-character cut, so a raw cell value no longer lands
in the run result. Which messages count as memory failures is unchanged, and every existing
fallback still runs. Other exception messages are not scrubbed.

### Fixed (internal: FPE reference kernel handles empty strings like the strategy, 2026-10-07)

The pure-Python FPE reference kernel used as the native contract oracle now keeps a non-null `""` as `""` on encrypt and decrypt, with no row error and no residual-risk warning input, matching the strategy and unmask. No shipped output changes.

### Changed (`when:` runs on the unified full-frame route, 2026-10-07)

A single-table full-frame job whose `when:` columns are all `hash`, `redact`, `truncate` or
deterministic `categorical` over a `string` column now takes the unified lane instead of the
pandas path. Output is unchanged: the same values, types, `b"pandas"` metadata, warnings, row
errors and metrics. The row mask comes from the pandas run's own predicate call, evaluated once on
the same frame, so the selection matches for any column type the lane accepts. Rows a predicate
does not select keep their source value and the column keeps its pandas dtype. A predicate that
reads a column an earlier node masks, one outside the closed grammar, a column the source lacks,
or a table with two column names that pandas' expression resolver maps to one name still runs on
the pandas path. A predicate that raises declines the table before any node runs, so the job
raises the pandas run's error. A node whose predicate selects no row reports an idle kernel in
the activation evidence. The shadow and mixed harnesses still do not run `when:` columns.

On both native routes the masked kernel now runs only on the rows a predicate selects and scatters
their outputs back into place, so its cost follows selectivity. Before, it ran over every row.
Every binding now carries its column's predicate, so a `when:` column that reaches execution
without a row mask fails closed whatever its strategy. At very low selectivity on a small table,
the lane's fixed conversion cost can still make it slightly slower than the pandas path.

### Changed (position-keyed categorical and Faker run on the unified route, 2026-10-06)

The seeded non-deterministic `categorical` and the non-deterministic `reuse` `faker` now run on
the unified full-frame route. Single-table full-frame jobs with these columns used to fall back
to the pandas path, and now take the unified lane with identical output: the same values, order,
types, metadata, warnings and row errors. Each batch draws by the row's position in the whole
table, so a table split into several batches gives the same result as one pass. The categorical
keeps its secret-derived key and the Faker keeps the job seed, as on the pandas path.

The same conditions as before decide who qualifies. A column needs a `string` source, no `when:`
and no vault, and its table must be in no FK relationship. A categorical needs a namespace,
explicit `string` categories without `from_profile` and weights the CDF can build. A Faker needs
an explicit `pool_size` and an allowlisted provider (`person_first_name`, `person_last_name`), and
cannot be `unique` or a `match_source_cardinality`/`scale_source_cardinality` mode. Anything else
keeps running on the pandas path. A zero-row table now completes on the lane and reports
`arrow_python` for the position-keyed node, as an idle chunked column does. Out-of-core, the
multi-table split and the config-only eligibility report are unchanged.

### Added (public `when:` field with a closed grammar; native `when` on the chunked route, 2026-10-06)

`ColumnConfig` now has an optional `when` field, so a validated config can mask only the rows a
predicate selects. The predicate must fit a closed grammar: a comparison of one column and one
literal (`==`, `!=`, `<`, `<=`, `>`, `>=`, either order), `in` or `not in` over a non-empty literal
list, and `and`, `or`, `not` and parentheses. Literals are int64 integers, finite floats, `True`,
`False` and quoted strings with no backslash, quote or control character. Arithmetic, calls,
attributes, subscripts, `@` references, comparing two columns, chained comparisons, `None` and
empty lists are refused, as are names pandas would not read as a column (the numexpr function
names, `inf`, `nan`, `index` and the Python keywords). A refusal is a pydantic validation error
of type `when_outside_closed_grammar` at `tables.<i>.columns.<j>.when`. A blank value means no
condition.

Validation restricts the text, and nothing else about evaluation changed: the pandas oracle still
evaluates a validated predicate with `DataFrame.eval` (numexpr, empty scopes), and a raw dict
passed to `run_pipeline` is not re-validated.

On the chunked route, `when:` now runs natively for `hash`, `redact`, `truncate` and
deterministic `categorical` columns over a string source. The row mask is not a second
implementation: each chunk's referenced columns go through the oracle's own pandas conversion and
the oracle's own predicate function, so the selection equals the pandas run for any column type.
Only the masking kernel runs natively, over every row, and the masked value replaces the source
value only where the predicate is true. A chunk where the predicate selects no row makes no kernel
call and is reported as idle. A predicate that reads a column an earlier work node masks, a target
that is not a string, a predicate outside the grammar and every other strategy keep running on the
pandas leg, with the reasons `when_predicate_reads_masked_column`, `when_predicate_not_native` and
`when_predicate_outside_native_subset`. The auto-chunk planner now keeps such a table chunked when
the column is native-admitted and every column its predicate reads is a string; any other `when:`
table still runs whole-frame. The unified full-frame route and out-of-core still decline `when:`.

Documented output type: a native-admitted `when:` column is `string` on every chunk, on both
chunked legs. A whole-frame column that is empty or entirely null keeps Arrow `null`, as before.

### Security (engine log lines stop carrying expression text and data values, 2026-10-06)

- **Fallback warnings.** The numexpr-fallback warnings for `when:` predicates
  (`execution/_when_gate.py`) and table transforms (`execution/_transforms.py`) logged the full
  expression, so a predicate such as `email == 'bob@example.com'` wrote a literal value into server
  logs. They now name only where the expression came from: the `when` column and strategy, or the
  transform op (`filter`, `derive '<column>'`).
- **date_shift.** The legacy `DateShiftStrategy` logged up to 20 unparseable source values. It now
  logs a count and the column name.
- **Formula errors.** Formula generation logged one warning per failing row with the exception text,
  which can quote cell values. It now logs one line per column with a count and the exception type
  names. When a formula fails because it references an undefined name or function (simpleeval's
  `NameNotDefined` / `FunctionNotDefined`), that line also lists the names, which are config, not data.

- **More log sites.**
  - The distribution datetime sampler no longer logs unparseable snapshot bounds.
  - The disguise loader logs validation-error locations and types instead of the full pydantic
    error, whose input echo can hold config literals.
  - The legacy date_shift key-derivation failure logs the exception type only.

Scope: these are the log sites found in a 2026-10-06 sweep. One known site is deferred to the
post-Phase F observability program: `geo_generalize` logs a 3-digit zip prefix at DEBUG level.
Error messages raised to the caller are unchanged: they go to the user who wrote the config, not to
the server log.

### Changed (non-deterministic Faker runs on the chunked route, 2026-10-06)

A non-deterministic `reuse` Faker column no longer forces a large job onto the whole-frame path.
The chunked route, including the auto-chunked `run_pipeline` path and the per-table runs of a
multi-table split, now runs it with the same draw the whole-frame run makes: row `g` picks
`pool.values[derive_index(job_seed, selection_namespace, encode_int(g), pool.size)]`, with `g` the
row's global position. Chunk size, thread count and where a chunk starts do not change the output,
and values equal the whole-frame run row for row.

Which columns qualify is narrow on purpose. The column needs an explicit `pool_size` (top level or
in `provider_config`) and one of the string-output providers `person_first_name` or
`person_last_name`. The namespace stays optional. A non-deterministic Faker column with another
provider, with no `pool_size`, or in the `unique`, `match_source_cardinality` or
`scale_source_cardinality` mode keeps running whole-frame, and a veto now says which condition is
unmet and no longer calls the draw "deferred". A string source runs on the compiled path. Any
other source type runs the chunked oracle leg with the same draw, so auto-chunking never turns a
job that completes whole-frame into an error.

A column that qualifies and carries `when:` is rejected on the chunked route with
`chunked_faker_nondeterministic_when_not_supported`. The oracle numbers only the rows a `when:`
selects, so a chunk's global offset cannot reproduce that numbering. Remove the `when:` or run
the job without auto-chunking.

Documented output type: an admitted column is `string` on every chunk, on both legs, with or
without the compiled companion. The one exception is a column that is empty or entirely null
across the whole table. The chunked route yields `string` for it and the whole-frame route keeps
the type pandas infers, the same route-dependent difference other pinned columns carry. Values do
not change.

New failure for a rare setup: a custom provider registered under `person_first_name` or
`person_last_name` whose pool holds non-string values now fails with
`chunked_faker_nondeterministic_pool_not_string`, before any chunk is written, on both legs of the
chunked dispatcher (the default). The legacy lane (`run_pipeline(chunked_dispatcher_enabled=False)`)
does not run this check; there such a job can fail later with `chunked_schema_mismatch`. Such a job ran whole-frame before. Disable auto-chunking for it or register the provider
under a different name. Pre-GA, so no migration path is provided.

The unified full-frame route and out-of-core still decline this column. Opening the unified route
for the position-keyed Faker and categorical columns is a separate slice, C5b-iii.

### Changed (text_redact runs on both native routes, 2026-10-06)

A table with a plain `text_redact` column no longer falls back to pandas for every column in it.
The unified full-frame route and the chunked native route now run `text_redact` as an
`arrow_python` operator, so the hash, faker, categorical and other native columns beside it keep
their native path. The text_redact column itself is not faster: it runs the same per-cell span
detection and splice as the pandas handler (`iter_spans` and `_splice` are called, not copied),
so its values are identical and its own speed is unchanged. Route evidence reports it as
`arrow_python` with no compiled-kernel claim.

These configs stay on pandas, each with its own reason code on the eligibility report:
`ner` (`text_redact_ner_not_native`), a `token` that is not a string
(`text_redact_token_not_string`), and a `detectors` value that is neither null, a list nor a
tuple (`text_redact_detectors_malformed`). The last two leave the source column unchanged in the
pandas handler, so they are not admitted. A non-string source column (chunked route:
`text_redact_source_type_not_string`) and a `when:` predicate also stay on pandas. An empty
`detectors` list still means every detector.

Documented chunked output type: an admitted text_redact column is `string` on every chunk of the
chunked route, with or without the compiled companion. A zero-row or all-null chunk of such a
column was not `string` before (`null` on `run_mask_chunked`); both are `string` now, including
when another column sends the table to the oracle chunked leg. Before this change the chunk types
of one column could mix (`string`, then `null`); now they are consistent.
The unified full-frame route still gives Arrow `null` for an entirely empty or all-null column,
the same route-dependent difference redact and truncate already carry. Values do not change.

### Changed (one kernel step per native operator, shared by both routes, 2026-10-06)

Internal refactor, no behavior change. The unified full-frame route and the chunked route each
assembled their own arguments for the nine native operators' kernels, so every default, coercion
and namespace rule was written twice. Both now resolve an operator's parameters once, through
one resolver (`execution/native/_operator_params.py`), and call one kernel step
(`execution/native/_operator_step.py::run_kernel_step`) that returns the output, whether a
compiled kernel ran, and any date_shift format-error positions. `ExecutionBinding` carries one
`params` object in place of its eleven per-operator fields. Each route adapter keeps what is
genuinely its own: evidence flags, the missing-companion decline, row-error shaping, the
bucket_perturb null cast and the group_key sibling feed. Routing decisions, reason codes, output
bytes and types, evidence and error positions are unchanged. `sample_faker_array` and
`_resolve_truncate_keep` moved into the two new modules; `_dispatch` still re-exports the latter.

### Changed (engine exception roots all inherit `DecoyError`, 2026-10-06)

`DecoyError` is documented as the base class of every engine exception, but 25 exception
roots inherited `Exception` (or `ValueError`/`RuntimeError`) directly, so `except DecoyError`
missed most runtime failures. Every family root now inherits `DecoyError`; subclasses follow.
`PipelineConfigError`, `ModelPackLoadError` and `Ff1Error` keep `ValueError` as a second parent,
and `DrawSiteProtocolError` keeps `RuntimeError`, so existing `except ValueError` and
`except RuntimeError` handlers still work. `PoolCapacityError` is reparented on its own and is
still not a `GenerationError`. Constructors, attributes and messages are unchanged. The shadow
lane carriers `ShadowDifference` and `PoolBuildFailed` and the private `_InfeasibleAtEpsQError`
stay outside `DecoyError` on purpose. A new sentry fails when an engine-defined exception class
lands outside `DecoyError` without an allowlist entry.

Also in this slice (no behavior change): `date_shift` derives its per-row offsets in one batched
`DeriveContext` call and avoids per-row `iloc` for usable output cells (unusable cells keep
the original lookup so their scalar types, and the column dtype, are unchanged), byte- and
dtype-identical to the old path; every CI job now has `timeout-minutes`; the CI ruff pin
matches the `[lint]` extra (0.15.22); stale comments and docs naming removed modules were fixed.

### Changed (one descriptor per native masking operator, 2026-10-06)

Internal refactor, no behavior change. The shared facts about each of the nine native slice
operators (operator id, planned backend, compiled kernel, unified resident types, full-frame
assembly shape, Faker provider allowlist) now live in one frozen `OperatorSpec` registry,
`execution/_operator_registry.py`, a leaf module (stdlib and pyarrow only). The seventeen
hand-written parallel tables that restated them, across admission, evidence, the physical
bindings and the native route, are one-line derivations over it and keep their names, types and
values (pinned by a literal snapshot test taken before the refactor). The backend vocabulary
(`RUST_COMPANION` and the rest) moved into the registry; `_chunked_evidence` re-exports it.
Adding an operator now means one registry entry plus its kernel call and route-specific gates.

Also: the three identical string-only chunked source-type gates (categorical, bucket_perturb,
date_shift) are one `string_source_type_rejection` with byte-identical reason codes. The unused
`phase3_c1_eligibility` predicate, `Phase3Eligibility` and their tests are removed
(`native_route_eligibility` is unchanged); `C1_PROVIDER_ALLOWLIST` is now read from the Faker
descriptor. A new guard test fails loudly, with migration steps, if the forced-oracle test
stand-in (numeric-category categorical) ever becomes native-admissible.

### Changed (non-deterministic reuse Faker is position-keyed on the job seed, 2026-10-05)

OUTPUT BREAK, pre-GA, owner-approved. Every `faker` column with `deterministic: false` and
`cardinality_mode: reuse` (the default) changes output once. It used to draw all its row
indices from one `numpy` stream seeded only by `job_seed`, so two non-deterministic Faker
columns with the same pool size drew the same indices, and two columns with the same provider,
locale and config (and no namespace) came out identical row for row. Row `g` now takes
`pool.values[derive_index(job_seed, selection_namespace, encode_int(g), pool_size)]`, where `g`
is the row's ordinal in the frame the handler receives (the physical row for a plain table,
the match ordinal under `when:`, the synthetic-frame ordinal under FK orphan remapping, the
flattened leaf ordinal for a nested child). `selection_namespace` is the configured
`namespace`, else a default built from the table and column names, so columns without a
namespace no longer share a stream. Columns that share an explicit namespace still do. The
same job seed and input give the same output, as before, and the draw still ignores the
source value. The key is `job_seed`, not `mask_key`.

Speed: the new draw is a keyed hash per row instead of one vectorized random-number call. With
the compiled companion it costs about 0.9 s per million rows (was 0.27 s). Without the
companion it runs on the pure-Python reference: about 3 s per million rows (was 0.25 s),
roughly 12x slower. The Python reference index kernel now derives its per-column HKDF key and
absorbs the fixed HMAC prefix once per call instead of once per row (byte-identical; it was
about 10 s per million rows before that change), which also speeds up deterministic Faker,
categorical and every other caller of the reference index kernel.

The value pool is built exactly as before and the selection namespace never reaches the build,
so pool contents are unchanged. Non-deterministic `unique`, `match_source_cardinality` and
`scale_source_cardinality` keep their whole-column draw, deterministic Faker is unchanged, and
generation (including composites) is byte-identical. A non-deterministic reuse column with no
namespace now needs the table name from the execution context; a caller that dispatches a
handler without setting it gets `faker_positional_table_unknown`. Every engine dispatch path
sets it. The draw-site metadata gains `mask.faker_nondeterministic` (seeded, partitionable by
row ordinal); the earlier public text that said this mode "differs run to run" or draws from
an unseeded generator was wrong and is corrected. No routing outcome changed: the chunked,
out-of-core, native and unified routes still decline the column, with truthful reasons, and
the multi-table split still treats its table as whole while siblings dispatch.

### Added (route evidence on the unified slice, 2026-10-05)

Each node entry under `quality_metrics["unified_slice_activation"]["nodes"]` now carries three more
keys next to `operator`, `executed` and `compiled_kernel_executed`: `planned_backend`,
`executed_backend` and `calls`. They use the chunked route's vocabulary (`rust_companion`,
`rust_pool_select`, `arrow_python`), and `calls` is the number of batches the operator ran.
Per-column elapsed time stays in `ExecutionResult.timings` only, as on the chunked route, so
`quality_metrics` remains deterministic; the lane now checks there is exactly one timing record
per admitted node.
Outputs, warnings, errors and row errors are unchanged.

A node planned for a compiled kernel that made no compiled call reports `arrow_python`. That
covers a `bucket_perturb` or `date_shift` column with no parseable value, and a `group_key`
column on an empty table. Hash, Faker and categorical always call their kernel and keep their
planned backend, empty input included.

### Fixed (route evidence on the unified slice, 2026-10-05)

`compiled_kernel_executed` for `bucket_perturb` and `date_shift` was always `True` on the unified
slice, even when no compiled call ran. It now reflects the calls made. The flag also now stays
`True` once any batch ran a compiled call; `group_key` used to be overwritten by each batch, so a
populated batch followed by an empty one reported `False`.

### Added (pooled Faker on the unified slice, 2026-10-05)

A deterministic, reuse-mode `faker` column (`person_first_name` or `person_last_name`, explicit
`namespace` and `pool_size`, `string` source, no `when` or `vault`, table outside any
relationship) now runs on the single-table unified slice instead of declining the whole table
to the pandas full-frame route. Output is byte-and-type-identical to the pandas route. Every
other Faker shape keeps declining as before, including `large_string` sources.

The job now owns one pool cache that the unified slice and the pandas route share, so a
Faker provider's code runs at most once per job even when the unified slice hands the table to
the pandas route. A rebound provider that yields non-string values reroutes to the pandas
route after one build. A provider failure or a pool larger than the cache budget raises the
same error the pandas route raises (same type, code, message and cause chain), after one
invocation, with no reroute.

On the unified slice, columns now run in the pandas route's order (sorted by column name)
instead of config order, so providers with state, and the error raised when two columns
fail, match the pandas route whatever order the config lists the columns in. Output
columns keep the source order.

### Fixed (unified slice ignored `native_threads`, 2026-10-05)

`run_pipeline` now forwards its `native_threads` value into the unified slice. Before, every
compiled unified-slice operator ran with the default of one thread regardless of the grant.
Output does not depend on the thread count.

### Added (seeded non-deterministic categorical on the native chunked route, 2026-10-04)

A non-deterministic `categorical` column with a namespace, explicit string categories (no
`from_profile`) and buildable weights now runs on the native chunked route instead of failing
chunked preflight. Each non-null row is drawn from its global position (`base_row_offset` plus
the local index), so output is byte-identical to the oracle chunked route and the whole-frame
run at any chunk size. An incomplete config still fails with
`categorical_nondeterministic_not_chunk_safe` and never reaches the oracle. A column whose
source is not `string` (int64, float64, large_string, dictionary, or an all-null source)
runs the chunked oracle route with the same seeded draw instead of failing, exactly as a
deterministic categorical does, so an auto-chunked job never errors where the whole-frame
run succeeds. A null-typed first chunk followed by a typed one keeps the existing
`chunked_leading_null_type` error that every chunked strategy shares. A seeded categorical
with `when:` is rejected on the chunked route with
`chunked_categorical_nondeterministic_when_not_supported`. Multi-table split and out-of-core
still decline the column.

### Changed (non-deterministic categorical is seeded and reproducible, 2026-10-04)

A `categorical` column that is not deterministic used to draw from a generator with no seed,
so two runs of one job differed. It now draws for each non-null row at ordinal `g` with
`derive_index(mask_key, namespace, encode_int(g), ...)` (weighted configs go through the same
CDF as the deterministic mode), so the same job seed and input give the same output. `g` is
the ordinal within the frame the handler receives: the physical row for a plain table, the
match ordinal under `when:`, and the synthetic-frame ordinal under FK orphan remapping. The
draw ignores the source value, so equal values do not map to equal categories. A namespace is
now required in this mode and a missing one fails with `categorical_requires_namespace`.
Because the weighted path now shares the deterministic mode's CDF, it also shares its weight
validation: a positive weight that rounds below the CDF resolution is rejected with
`categorical_weight_below_resolution` (previously such sub-resolution weights were accepted).
The draw-site metadata for `mask.categorical_nondeterministic` is now seeded and
partitionable. No routing outcome changed: multi-table split, out-of-core, the native
operator and the chunked route still decline it, now with "position-keyed implementation
deferred" reasons, and the chunked error code is unchanged.

### Added (LazySource batch input on the auto-chunk lane, 2026-10-03)

`run_pipeline` now accepts a `LazySource` for a routed auto-chunk table, so a caller that
passes `LazySource(path)` for each table plus a `TransactionalSink` gets a job whose input and
output working sets are both bounded by the chunk size, not by the table. Routing reads each
lazy table's Parquet footer once and judges it with the same gates as a resident table; a
gated column with no footer null count declines auto-chunk with
`lazy_source_null_count_unavailable`. When the output streams, the table is read as record
batches re-cut to the exact chunk boundaries a resident table would be sliced at, so the result
equals the resident run chunk for chunk; otherwise it is materialized once, before the lane.
New error codes: `lazy_source_changed`, `lazy_source_row_count_mismatch` and
`hold_back_spill_unavailable`. `quality_metrics["auto_chunk"]["input"]` records how each routed
table was read, and `execution.loaded_fully_in_memory` is `False` when every source of a
streamed run was read lazily. `LazySource.open_batches` now returns an `OpenedLazyBatches`
owner and gains `pre_buffer`, `buffer_size` and `use_threads` keywords; `footer_facts()` is new.
The isolated worker loads every job's sources lazily.

### Changed (the schema hold-back spills beside the output, 2026-10-03)

A streamed run's schema hold-back used to spill to `TMPDIR`. It now spills to the sink's
`spill_parent` (`ParquetTransactionalSink` exposes its target's parent, creating it on the
first spill), on the output's filesystem. A streaming sink without `spill_parent` that needs
to spill fails with `hold_back_spill_unavailable`. The per-chunk evidence of a streamed run is
now folded into running totals instead of one entry per chunk.

### Changed (group_key runs on the native chunked route, 2026-10-05)

A `group_key` column no longer sends its table to the pandas oracle on the chunked route
(`run_mask_chunked`, the auto-chunk dispatcher lane) when the native leg can match the oracle
exactly. The compiled raw-hex kernel keys each row on its `group_by` sibling, chunk by chunk,
byte-identical to the oracle chunked leg. The native leg takes a sibling of Arrow type `string`,
`int64` or `bool` that no other node masks. That domain is the one where the oracle's per-call
cache (keyed by the raw value) cannot collide, which is what makes the result independent of
chunk boundaries. Everything else stays on the oracle leg, reproducibly and without failing:
a wider sibling (`int32`, `uint64`, `large_string`, dictionary, date, timestamp)
reroutes with `fallback_policy_not_native:<column>:python_only` (the static plan rejects it
from the real first-chunk type; the group_key-specific `group_key_sibling_type_not_native` is a
defense-in-depth code surfaced only for an exotic/union sibling the static plan cannot classify;
a sibling absent from the first chunk is reported earlier by the coverage gate as
`missing_configured_columns`), a masked sibling with
`group_key_masked_sibling_not_native_chunked_route`, a self-anchor with
`group_key_self_anchor_not_native_chunked_route`, and a missing or broken raw-hex kernel
with `raw_hex_extension_unavailable`. Float and decimal siblings, `when:` and FK-key edges keep
their existing rejections.

The chunked veto set (`CHUNKED_ROUTE_VETOED_STRATEGIES`) is now empty. A later null-typed
sibling chunk keys its nulls from the source chunk, as the oracle does (`"None"`), not from the
chunk cast to the first chunk's type. A non-string `prefix` is `str()`-normalized on every route.

Output type is pinned to `string` on both chunked legs when the native config is admissible,
with or without the companion. The whole-frame route still resolves an empty column to
`double` at assembly, an accepted route-dependent difference under ROUTE-OUTPUT-CONTRACT; there
is no all-null case because the key is never null. `native_group_key` takes an optional
`derive_calls` list, and the full-frame operator now reports `compiled_kernel_executed` only
when the kernel derived at least one row (an empty column loads the kernel but derives nothing).

### Changed (date_shift runs on the native chunked route, 2026-10-05)

A `date_shift` column no longer runs on the pandas oracle for a native-admissible config on
the chunked route (`run_mask_chunked`, the auto-chunk dispatcher lane). With an explicit
non-empty `date_format` (no `%z` or `%Z`), a namespace, no `group_by`, no `when:`, integer
day bounds and a `string` source, the compiled index kernel shifts it chunk by chunk,
byte-identical to the oracle. A `large_string` or other non-string source, an autodetected
format, `group_by`, `when:` and FK-key edges keep their existing paths and codes. With the
index companion missing the table reroutes to the oracle (`index_extension_unavailable`).

Output type is now pinned to `string` on both chunked legs, with or without the companion.
The whole-frame route still resolves the type at assembly, so two route-dependent
differences are accepted under ROUTE-OUTPUT-CONTRACT: a zero-row column is `double`
whole-frame and `string` chunked, and an all-null column is `null` whole-frame and `string`
chunked. Shifted values are unchanged on every route.

A non-null value that does not parse under the format still fails the job closed with
`RowErrorsFailedError`, now on the native leg too. The records are identical to the oracle
chunked leg's, including `row_index`, which is relative to the failing chunk (neither leg
adds `base_row_offset`), and the failing chunk is recorded in `chunk_result_sink` before the
error is raised.

Route evidence follows the bucket_perturb rule: a chunk with no parseable value runs no
compiled kernel and reports `arrow_python`, and `compiled_kernel_executed` stays `False`
for a column that never ran one.

### Changed (bucket_perturb runs on the native chunked route, 2026-10-04)

A `bucket_perturb` column no longer sends its whole table to the pandas oracle on the chunked
route (`run_mask_chunked`, the auto-chunk dispatcher lane). When the column is
native-admissible (an explicit non-empty `date_format` without `%z` or `%Z`, a valid `bucket`,
a namespace, no `when:`, and a `string` source), the compiled index kernel masks it chunk by
chunk, byte-identical to the oracle, and its siblings stay native too. Each chunk's route
evidence reports the column's planned backend as `rust_companion`. With the index companion
missing the table reroutes to the oracle (`index_extension_unavailable`).

A `large_string` source declines to the oracle (`bucket_perturb_source_type_not_string`).
Autodetected formats, timezone directives, invalid buckets, `when:` and FK-key edges keep
their existing codes and paths.

Output type is unchanged and still content-dependent, matching the oracle chunked route: a
zero-row or all-null chunk is Arrow `null`, any chunk with a non-null value (an all-unparseable
one included) is `string`, and the joined column is `string` when any chunk contains a
non-null value, otherwise it remains `null`. It is deliberately not pinned to `string` the
way categorical is.

Route evidence is now honest about work done. A chunk with no parseable row runs no compiled
kernel, so `compiled_kernel_executed` stays `False` for a column that never ran one, and its
`executed_backend` is `arrow_python` rather than `rust_companion`. A column reports
`rust_companion` as soon as one chunk ran the kernel, whatever the chunk order, on both the
resident and the streamed aggregation.

The chunked native route now applies the per-chunk bucket_perturb source gate the oracle
route already applied, so a later null-typed or non-string chunk raises
`chunked_bucket_perturb_source_dtype_unsupported` on both routes.

### Changed (deterministic categorical runs on the native chunked route, 2026-10-04)

A deterministic `categorical` column no longer sends its whole table to the pandas oracle
on the chunked route (`run_mask_chunked`, the auto-chunk dispatcher lane). When the column
is native-admissible (`deterministic: true` or `allow_collisions: true`, a namespace,
explicit non-empty all-string categories, weights the CDF can build, and a `string` source
column), the compiled index kernel masks it chunk by chunk, byte-identical to the oracle,
and its siblings stay native too. Each chunk's route evidence reports the column's backend
as `rust_companion`, with `kernel_calls["categorical"]` equal to the chunk count. With the
index companion missing the table reroutes to the oracle (`index_extension_unavailable`).

A categorical column the native operator cannot run still masks on the oracle with its
previous values and types: numeric categories, a non-string source (including
`large_string` and dictionary), or unbuildable weights.

Output type (pre-GA, route-dependent): on both chunked legs a native-admissible
categorical column is now always `string`. Before, an all-null chunk came back `null` and
an empty one `double`, so the column's type depended on chunk boundaries. The full-frame
route still resolves the type at assembly (an all-null column stays `null`), so one job
that splits across routes can show both shapes. Recorded under ROUTE-OUTPUT-CONTRACT in
`docs/compatibility-contract.md`.

New error code: a non-deterministic categorical column in a chunked job now fails at
preflight with `categorical_nondeterministic_not_chunk_safe` (before: the generic
`chunked_strategy_conditions_unmet`). `allow_collisions: true` now counts as deterministic
in that check. A categorical column without a namespace, with `from_profile`, or without
explicit categories keeps `chunked_strategy_conditions_unmet`.

### Added (the auto-chunk lane streams its output into a `TransactionalSink`, 2026-10-02)

`run_pipeline` gains the keyword-only knob `stream_chunked_output: bool = True`. When the
caller passes a `TransactionalSink` as `sink`, a routed auto-chunk job (and a B7 split in
which every table is dispatched) no longer gathers and joins its whole output. The masked
chunks stream into `sink.write_batches` one Parquet row group at a time (at most 1,048,576
rows or 256 MiB), `sink.commit()` runs once as the last action and any failure calls
`sink.abort()` once, so nothing is visible until the single commit. The result then has
`outputs == {}` and `quality_metrics["execution"]["outputs_streamed"]` true, the same shape
the sequential and out-of-core routes already return with a sink. With
`ParquetTransactionalSink` the published file is byte-identical to `pq.write_table` of the
resident table. Callers that pass no sink, pass `stream_chunked_output=False`, or run with
validators, quarantine, `fidelity_report` or `post_validation` keep the resident outputs.
Every routed run records `quality_metrics["auto_chunk"]["output"]` with the mode and, when
resident, the reason. Input stays resident; bounding it is a later slice.

## [0.8.0rc1] - 2026-10-03

Release candidate for the platform B3 pickup: engine main `02dc2827` (B1, B2, B7, B8) with the version label changed and nothing else. B6a is not included.

### Changed (independent multi-table jobs dispatch qualifying tables per table, 2026-10-02)

A `run_pipeline` job with several mask tables used to run as one full-frame pandas call
whatever the tables' sizes. When the tables are independent, each table now takes the route
it would take alone: a table that would auto-chunk as a single-table job (same planner gate,
same `auto_chunk_threshold_rows`) masks on the chunked dispatcher, one table at a time in
`tables:` config order, and every other table runs in one full-frame adapter call, as before.
Independent means the job has no FK edge and no `relationships` block. Masked values are
unchanged. A job stays whole, with output, `quality_metrics`, warnings, timings and errors
identical to the previous behavior, when any of these holds: quarantine is enabled, a vault
writer is passed, validators are configured, a mask column is a `shuffle` with no seed or a
non-deterministic `categorical` (whose positional split is deferred), or a `nested` over
either, the
substrate is not pandas, a generate table is present, `auto_chunk=False`, or
`chunked_dispatcher_enabled=False`.

The output shape of a split job is per table. A dispatched table carries exactly what the
same table gets as a single-table auto-chunk job (passthrough columns are the source column,
string-output columns are `string`, no schema metadata). A table left in the full-frame
group keeps today's shape, pandas schema metadata included. One result can therefore hold
both shapes. Converging them is roadmap item ROUTE-OUTPUT-CONTRACT.

Two declared differences from the full-frame call. A dispatched table that reports a row
error raises `RowErrorsFailedError` at once with its first failing chunk's records, where the
full-frame call raised one error carrying every table's records. When two independent tables
would both fail, the failure reported first can name a different table (config order among
dispatched tables, then the group).

New `run_pipeline` argument `multi_table_dispatch_enabled` (bool, default `True`; a non-bool
raises `ExecutionError(code="invalid_execution_knob")` before profiling) is the kill switch:
`False` restores the single full-frame call. A split call stamps
`quality_metrics["auto_chunk"]` with `mode: chunked`, the dispatcher's `lane`, `lane_reason`
and `native_threads`, and a `tables` list (one entry per mask table: `table`, `dispatched`,
`source_rows`, `chunk_count`, `reason`, plus the lane keys for a dispatched table). It also
adds `quality_metrics["chunked_route_by_table"]`, the per-table backend evidence. The
platform's route label reads `auto_chunk.mode`, so a split call labels as chunked; read
`auto_chunk.tables` for the per-table split.

### Security (composite providers leaked cleartext through `run_mask_chunked`, 2026-10-02)

A pre-existing silent-cleartext leak on main: `check_chunked_compatibility` classified columns by
strategy string while dispatch classifies by provider, so a composite provider on `redact`, `hash`
or `passthrough` was admitted by `run_mask_chunked`, which then returned the composite's other
bundle columns (for example `last_name` and `email`) as source values. `run_mask_pipeline_chunked`
admitted the same jobs and returned generated values with chunk-boundary variance for a
non-deterministic `hash`.

- `check_chunked_compatibility` now refuses any column whose provider is a composite under the run's
  registry with `strategy_not_chunk_safe`, whatever its strategy string. It takes a required
  `registry` keyword (both chunked entries and the `run_pipeline` planner pass the registry they
  dispatch with; only the public `run_*` entry points default to the default registry). A composite-provider `run_pipeline` job routes
  full-frame, which handles composites.
- Defense in depth: a column some handler writes is never a carry or schema-rule passthrough
  column (`handler_written_columns`, used by `passthrough_columns` and `build_schema_rule`).
- `column_access`, `read_set`, `plan_carry`, `passthrough_columns` and `build_schema_rule` take the
  resolved registry; a composite entry's `when:` predicate names count as read. `ColumnAccess`
  separates `reads_unknown` (an unparsable `when:` or expression: every passthrough column goes
  through pandas as a read but is still returned exactly as the source holds it) from
  `writes_unknown` (an undeclared strategy or malformed bundle: nothing is carried or restored).
  A stored-index field is refused only on a positive reference, and a stored-index change between
  chunks is `native_chunk_schema_drift` on `run_mask_pipeline_chunked` as well.

### Changed (stored pandas index fields in the chunked entries, 2026-10-02)

A source from `pa.Table.from_pandas` with a non-range index (or `preserve_index=True`) holds a stored
index field that its pandas metadata lists in `index_columns`. Both routes of `run_mask_chunked` now
drop it from every yielded chunk, as the oracle route always did; it is neither a covered nor an
unconfigured column, so the `uncovered_columns:[...]` reroute reason no longer names it. A config that
names it (a configured column, a sibling reference or a `when:` reference) raises
`TransformError(code="config_references_stored_index")` before profiling, on `run_mask_chunked` and
`run_mask_pipeline_chunked`. A stored-index change between chunks raises
`native_chunk_schema_drift` on both routes.

### Changed (native admission of unconfigured passthrough columns, 2026-10-02)

`run_mask_chunked` no longer sends a whole table to the oracle route because the source has
columns the config does not cover. Under the resolved `unconfigured_column_policy` `warn`
(explicit, or the unset pre-GA default) such a table runs on the native route when every
configured column is natively admitted: each unconfigured column is carried as the source
column, and each chunk's `ExecutionResult.warnings` holds the same
`undeclared_output_columns` warning the oracle route emits (the native route calls
`enforce_output_projection` itself). Under `error` the routing and the
`undeclared_output_columns` refusal are unchanged, and a configured column missing from the
source still reroutes with the same reason. `plan_native_route` gains the keyword
`unconfigured_policy`; without it (and in `run_native_or_oracle_chunked`) the veto stays.
A new reroute reason `unconfigured_set_mismatch:<oracle set>:<native set>` guards the case
where the oracle's definition of "unconfigured" and the native route's ever disagree.

- A configured `dense_union`, `sparse_union` or `run_end_encoded<string_view>` passthrough
  column no longer raises `ArrowNotImplementedError` from `run_mask_chunked`: admission builds
  its resident table from the hash columns only, so the column runs natively and comes back as
  the source column.
- The scan that finds passthrough columns pandas reads is now a union of per-surface
  declarations (`execution/_column_access.py`) instead of a walk over every string in the
  config. A passthrough column whose name equals a string literal, a strategy name, a provider
  or a namespace is carried on both routes, so the native-completes, oracle-raises divergence
  for such a column is gone. Predicates contribute identifiers and backtick references only;
  `group_by`, `order_by`, `anchor`, `reference_column`, `coherent_with`, `derived`
  expression references, `derived_aggregate` `column`, `joint_mask` `key_by` and `columns` and
  a `nested` child's fields each name their column. Every column a composite generator writes
  (the canonical outputs of a fixed composite, every `bundle[*].column` of `composite_custom`)
  is excluded from the passthrough candidates altogether, so it is never a carry or
  schema-rule passthrough column and never reported as read, and neither
  `CarryPlan.reattach` nor `normalize_chunk` can put a source value back over a generated one. This replaces the over-approximation described under "`run_mask_chunked`:
  carried passthrough columns never enter pandas" below. Guard tests G1 to G6 in
  `tests/native/test_column_access_surfaces.py` fail when a strategy, composite provider,
  dispatch branch or frame-setup helper has no declaration.
- The `run_mask_chunked` docstring sentence "or the source has columns the config does not
  cover" now reads "or, under the `error` unconfigured-column policy, the source has columns
  the config does not cover".

### Changed (auto-chunk runs on the chunked dispatcher: a pre-GA output-contract change, 2026-10-01)

`run_pipeline`'s auto-chunk route (large single-table mask jobs; the same jobs, the same
threshold and chunk size as before) now masks through `run_mask_chunked`, the chunked
dispatcher, instead of the pandas oracle. B1 picks the native or the oracle route once per
table before the first chunk and records why. Masked values are unchanged. The output
shape changes, as an owner-approved pre-GA cutover (the compatibility contract is not yet
binding; `RELEASE_PHASE` is pre-GA):

- Passthrough columns, configured or unconfigured, are the source column exactly: type,
  values, field nullability and field metadata. The pandas round trip no longer applies
  (`large_string` stays `large_string`, `time32` and `time64[ns]` stay as they are, `date64`
  keeps sub-day milliseconds, a non-nullable field stays non-nullable).
- Hash, truncate and string-redact columns are always `string`, also when every chunk is
  all-null (they came back as `null` before).
- A native Faker column with a string-valued provider over an all-null source is `string`
  when the compiled companion runs it and may be `null` otherwise. This is the one output
  type that depends on companion availability.
- The output carries no schema metadata (no `b"pandas"` key).
- A stored pandas index column stays absent from the output, as before.
- The full-frame and unified-slice routes still return the pandas shape, so crossing
  `auto_chunk_threshold_rows` can change those types. Converging the routes is roadmap
  item ROUTE-OUTPUT-CONTRACT.

`run_pipeline(..., chunked_dispatcher_enabled=False)` restores the previous lane and its
output shape. New `run_pipeline` arguments: `native_threads` (int, 1 to 1024, default 1;
the kernel thread budget of the dispatcher lane, changes no output byte) and
`chunked_dispatcher_enabled` (bool, default `True`). An invalid `native_threads` raises
`ExecutionError(code="invalid_execution_knob")` before profiling.
`quality_metrics["auto_chunk"]` gains `lane` (`dispatcher` or `legacy_oracle`),
`lane_reason` (`null`, or `dispatcher_disabled`) and `native_threads` on routed runs, and
routed results gain `quality_metrics["chunked_route"]` (`native_admitted`,
`reroute_reason`, `pandas_read_passthrough` and, per configured column, the planned and
executed backend and the chunk count). A non-routed call is unchanged.

### Fixed (byte-estimate routing priced columns by pandas label, crashing on non-string object types, 2026-10-01)

With the default `use_byte_estimate_routing=True`, `run_pipeline` raised
`AttributeError: 'datetime.date' object has no attribute 'encode'` for any mask
table with a date column, at any row count. The same job ran with the flag off.
The full-frame byte estimate decided a column's width class from the pandas dtype
label and treated every label outside the numpy fixed-width set as a string,
sampling it. Dates, times, tz timestamps, non-ns durations, decimals, binary,
`float16`, `uuid`, dictionaries of string or binary, and a bool with nulls all
reached the string sampler or the "unrecognized dtype" error.

- New `execution/_mem_estimate_arrow.py` classifies a column by its Arrow type.
  Each column is a fixed per-cell cost, a sampled string or binary width, or
  UNPRICEABLE, which routes bounded. Costs are the resident pandas form, so a
  `date32` is 40 bytes a row (not its 4-byte storage width), a time 48, a decimal 112.
- Estimates only rise. Nullability no longer comes from the profile sample, which
  missed nulls past its 10,000-row window: a resident column uses its own
  `null_count`, and a Parquet-backed table uses footer statistics
  (`LazySource.column_null_counts()`) or the field's `nullable` flag. An int8,
  int16, int32, unsigned or bool column with a null now prices at 8 bytes, as pandas
  holds it. A resident run-end-encoded or extension column prices as nullable.
  Every dictionary column is UNPRICEABLE on the resident, prepared and lazy paths
  (pandas decodes it to a Categorical that can cost more than its values, so it is
  bounded rather than priced), as is any run-end-encoded string or binary column. A
  column that a pandas-written schema's `pandas` metadata marks as a nullable
  extension dtype (`Int*`, `UInt*`, `Float*`, `boolean`, `string`) prices as nullable
  on the resident and lazy paths even when it holds no null. With no Arrow type, the
  pandas labels `Int8`..`UInt32`, `int8`..`uint32`, `bool` and `boolean` price at 8
  bytes.
- A job that fit full_frame only because a sample missed late nulls, or because a
  date was priced at its storage width, can now route bounded. Output is unchanged.
- `sample_average_string_bytes` is vectorized (no per-value Python loop over a
  resident column) and raises `TypeError` naming the type for a column that is not
  a string or binary; string estimates are unchanged.

## [0.7.0] - 2026-10-01

### Added (`run_mask_chunked`: the chunked dispatcher as a public entry point, 2026-10-01)

`decoy_engine.run_mask_chunked(config, chunks, *, table, engine_version, registry=None, adapter=None, vault_writer=None, chunk_result_sink=None, key_provider=None, base_row_offset=0, native_threads=1, route_evidence_sink=None, pool_cache=None)`
masks one table chunk by chunk, on the compiled native kernels when the whole
table admits and on the pandas oracle otherwise. It accepts everything
`run_mask_pipeline_chunked` accepts plus `native_threads`, an evidence sink and
a shared `PoolCache`. Nothing in production calls it yet; `run_mask_pipeline_chunked`
keeps its behavior and signature.

- Validation runs first on every call, for both routes: `check_chunked_compatibility`
  and the oracle's eager checks (now one shared `_oracle_preflight`, in the new
  `execution/_chunked_oracle.py`), so a config is rejected with the same code
  before any chunk is yielded, including for a zero-chunk call.
- A column with a nonblank `when:` predicate, or an `adapter` other than `None`
  or the pandas adapter, sends the whole table to the oracle (reasons
  `when_predicate_not_native:<column>` and `adapter_requested`). The native
  kernels mask every row, so they cannot honor a predicate.
- Output types are stable per call. Hash, truncate and redact (string
  `redact_with`, no `when:`) columns are always `string`, converted with Arrow's
  checked cast; a value that cannot convert without loss raises
  `ExecutionError(code="chunked_schema_mismatch")`. Passthrough columns, configured
  or unconfigured, are the source column itself, which also keeps nullable
  integers above 2^53 exact. Yielded chunks carry no pandas schema metadata.
  Columns of strategies that only run on the oracle keep the oracle's per-chunk types.
- `vault_writer`, `chunk_result_sink` and `base_row_offset` behave the same on
  both routes. The sink gets one `ExecutionResult` per chunk with per-column
  `timings`; the native route takes them from the kernel timer it already runs
  (no RSS sampling).
- `ExecutionResult.quality_metrics["chunked_route"]` records, per column, the
  planned and executed backend (`rust_companion`, `rust_pool_select`,
  `arrow_python`, `pandas_oracle`), call count and elapsed time, as JSON-safe
  data. `aggregate_chunked_route_evidence(results)` (in
  `execution/native/_chunked_entry.py`) sums it across chunks. The existing
  `NativeRouteEvidence` is unchanged.
- `native_threads` must be an `int` in `1..=1024` (the compiled kernels' ceiling);
  otherwise `ExecutionError(code="invalid_native_threads")`, raised at call time.
  Output bytes do not depend on it.
- Admission uses the first chunk's real Arrow types and each Faker provider's
  output type: a hash column the compiled kernel does not take (dictionary,
  date32, decimal128) or a Faker provider outside the C1 allowlist sends the
  table to the oracle with a coded reason. Both routes run the same per-chunk
  ingest guards (`run_chunk_ingest_guards`, including the null-bearing-integer
  check), so truncate or hash over an integer column that gains a null in a later
  chunk raises `null_bearing_int_unsupported` on both.
- One source-drift contract: a column whose Arrow type changes after the first
  chunk raises `native_chunk_schema_drift` on both routes, except an all-null
  `null`-typed chunk, which is masked as the source produced it and then brought
  to the first chunk's type. A column that is
  `null`-typed in the first chunk and typed in a later one raises
  `ExecutionError(code="chunked_leading_null_type")` on both routes (a stream's
  type is fixed by its first chunk).
- Values equal the oracle's except for one stated exception: a carried passthrough
  column is the source column itself and never goes through pandas, so values the
  oracle's round trip rounds or refuses are returned exactly (see "carried
  passthrough columns never enter pandas" below).
- Faker admission resolves each pool once from the caller's registry before the
  route is committed. A provider whose non-null output is not string-compatible
  (for example a caller registry that rebinds `person_first_name` to a
  date-returning adapter) sends the table to the oracle with reason
  `faker_provider_output_not_string:<column>:<provider>`.
- No guard suppression. Every chunk is first checked against the first chunk's
  schema (drift or a leading `null`-typed column raises); the oracle route then
  hands the adapter the chunk exactly as the source produced it, so the adapter
  that runs (stock, a subclass, or a custom adapter that delegates to the stock
  one) runs the ingest guards itself, once, on the same chunk the public oracle
  sees. No private argument is passed to any adapter. The native route runs
  `run_chunk_ingest_guards` on the raw chunk and only then casts `null`-typed
  columns for its kernels. A later `null`-typed passthrough column is brought to
  the first chunk's type by the output schema rule, after masking.
- A Faker pool's cache identity now includes the provider binding (the adapter
  class and object the registry resolves). A `PoolCache` reused after
  `person_first_name` is rebound to another adapter no longer returns the old
  binding's pool on either route; the pool seed, and so the values, do not
  depend on the binding.
- `run_mask_chunked(config, chunks, *, table, engine_version, ...)`: `config` and
  `chunks` are positional-or-keyword, the rest keyword-only.

### Changed (`run_mask_chunked`: carried passthrough columns never enter pandas, 2026-10-01)

On `run_mask_chunked` only; `run_mask_pipeline_chunked` and
`run_native_or_oracle_chunked` behave exactly as before. A passthrough column is
unchanged by definition, so when the adapter is `None` or exactly
`PandasExecutionAdapter` the profile and the adapter see it as an all-null
placeholder and the output takes the source column itself, on both routes and in
every chunk, chunk 0 included. Where the oracle's pandas round trip refuses or
alters a passthrough value, this entry now returns the exact source value:

- a nullable integer above 2^53 (the oracle rounds it) and a null-bearing FK
  passthrough key above 2^53 (the oracle refuses it; the FK guard here covers
  only keys a `when:` predicate or sibling reference reads);
- `time64[ns]` values that are not whole microseconds, `date32` and `date64`
  values outside years 1 to 9999, `time32` and `time64` values outside one day;
- dictionary columns whose values hold a null, a duplicate or a float NaN, and
  dictionaries with `uint64` indices;
- `-2^63` in a timestamp or duration column (the oracle yields it as null), at
  every unit, under pandas 2.3.3 with pyarrow 24.0.0 and 25.0.1;
- list, struct and map columns (the oracle's first-chunk profile refuses them).

The profile of a carried column is computed from Arrow (`arrow_column_profile`),
field for field equal to pandas', so the compiled plan, the HC-7 free-text
advisory and the route decision do not change.

Two limits. A passthrough column that a `when:` predicate or a sibling-reading
strategy reads (a `group_by`, an `anchor`, any string value another column's
entry holds) still goes through pandas and behaves as on the oracle, except that
a value pandas refuses in it raises the new
`ExecutionError(code="chunked_passthrough_value_unrepresentable")`, naming the
table, column and chunk index, with the oracle's exception as `__cause__`. With a
custom or subclass adapter nothing is carried, so every passthrough column behaves
exactly as on the oracle, raw exceptions included. The scan that finds read columns
used to over-approximate (a column named `redact` next to a `redact` column was read);
it now collects only real references, see the 2026-10-02 entry above.

Each chunk's `quality_metrics["chunked_route"]` gains `pandas_read_passthrough`, the
sorted list of passthrough columns that still go through pandas.
`aggregate_chunked_route_evidence` carries it and raises
`ExecutionError(code="chunked_route_evidence_inconsistent")` when chunks disagree.
A chunk that fails on a row error is appended to `chunk_result_sink` with the real
carried columns, not placeholders.

### Changed (chunked dispatcher: drift error and physical adapter, 2026-10-01)

- `NativeChunkSchemaDriftError` is now an `ExecutionError` as well as a
  `DecoyError`, with `code="native_chunk_schema_drift"`, a `.message` that names
  the table, chunk index and detail, and `str()` equal to that message.
  `run_native_or_oracle_chunked` keeps its other behavior, apart from the new
  `when:` veto and real-type admission in `plan_native_route`. It now shares the
  one native chunk loop with `run_mask_chunked`, so it also runs the oracle's
  eager preflight and the per-chunk ingest guards. `plan_native_route` detects the
  pandas adapter by exact type, so a subclass that overrides `run` takes the
  oracle route. `aggregate_chunked_route_evidence` raises
  `chunked_route_evidence_mixed_tables` for results from more than one table.
- `run_native_or_oracle_chunked` now accepts a later null-typed chunk, which it
  refused before this slice. With `enforce_schema_rule=False` its native route
  yields the cast type for that chunk and its oracle route yields `null`. Its
  callers are tests only.
- The Faker pool cache identity now includes the provider binding. A caller that
  builds a fresh adapter instance per job while sharing a process-wide `PoolCache`
  rebuilds that pool per job: correct, with a lower hit rate.
- On `run_mask_chunked`, a first-chunk ingest-guard refusal now raises at the
  first `next()` on both routes (the native route used to raise at call time), and
  a later null-typed passthrough chunk keeps the first chunk's field metadata and
  nullability on both routes.
- `NativeOrOracleChunkedAdapter` (physical seam, still unconnected to production)
  now forwards to `run_mask_chunked` and passes the new parameters through unchanged.

### Changed (D9/GP1 bench harnesses: absolute peak-RSS ceiling replaces the ratio gate, 2026-09-30)

Dev/bench tooling only (`scripts/`), not the PyPI distribution; no package
behavior changes. The peak-memory ratio bar was dropped: a Rust arm that is
much faster but uses more memory should not fail certification just for
that. Both harnesses' `harness_version` moves `1.0.0` -> `2.0.0`.

`scripts/bench-unified-slice/bench_compare.py` (D9): the RSS gate now
compares the on-arm's peak against a declared `--max-peak-rss-mb` ceiling
(MiB, inclusive, Linux `ru_maxrss` only) instead of a ratio against the
off-arm's peak. `gates["rss"]` is `null` when no ceiling is declared,
`true`/`false` when one is. New result keys `memory_gate_declared` and
`max_peak_rss_mb`; `d9_certified` now also requires a declared, met ceiling,
not just the cert-shape sample sizes. `--require-cert` without a declared
ceiling is refused before any measurement.

`scripts/bench-generation-pool/bench_compare_gen.py` (GP1): the `--max-rss-ratio`
and `--max-rss-delta-kb` flags, and their matching result keys, are removed.
The RSS gate is the same absolute `--max-peak-rss-mb` ceiling, checked
against the pooled arm's own peak; no default, so an undeclared ceiling
withholds any recommendation, same as an exceeded one. `rss_ratio` and
`rss_delta_kb` stay on each cell as information. GP1 gains no cert concept.

Both harnesses now refuse to run on a non-Linux platform (`ru_maxrss`'s units
are not portable). See `docs/plans/2026-09-30-retire-d9-rss-ratio.md`.

### Added (public fixed-width reader, 2026-09-30)

`read_fixed_width` (plus its `FixedWidthParseError`) is now exported from
`decoy_engine.__all__` (the same objects as the private
`profile._fixed_width_reader` module). Callers reading a `format: fixed_width`
`FileSource` can now depend on this versioned public surface instead of the
private module (A5a, engine program Phase A).

The reader was hardened before becoming public, which changes behavior:
- Errors about bad data carry no file content: a bad cast, a short record, an
  undecodable line and a malformed layout dict are raised without chaining the
  reader's own internal exception (a caller that calls the reader while handling
  another exception will still see that one as context, as Python always does),
  the first three from a frame that holds no file data, with the path escaped
  onto one line.
  Failures that are not about the data (a disk error mid-read, running out of
  memory) are out of scope; see `docs/security/error-reporting-and-data-exposure.md`,
  which also tells operators to keep local-variable capture off in error trackers.
- A malformed layout dict raises `ConfigError` instead of pydantic's
  `ValidationError`; an undecodable line raises `FixedWidthParseError` naming
  its exact line instead of `UnicodeDecodeError`.
- The file is read in binary one line at a time, so `max_records` decodes
  or examines no byte past the capped record. Records end at `\n` (a trailing `\r` is
  stripped); a file that uses a bare `\r` as its line ending is no longer
  split on it.
- `max_records` rejects `bool`, non-int and negative values; `0` reads nothing.
- `path` accepts `os.PathLike[str]`; a non-`str` path raises `TypeError` and a
  path containing NUL raises `ValueError`.

### Changed (engine-owned table transforms, 2026-09-30)

**Breaking (pre-GA API):** `run_pipeline` now applies a mask table's `transforms` (filter, sort,
limit, dedupe, derive, drop_column). Previously only the platform did, so the same config gave
different output by caller. `decoy_engine.apply_table_transforms(config, table_name, table)` is the
new public helper for callers that use the plan-level APIs (`PandasExecutionAdapter.run`,
`run_sequential`, `run_fk_out_of_core`), which take prepared inputs and never see transforms.

The behavior applies only to tables with transforms. Source columns keep their exact Arrow type,
nullability, field metadata and values, and every nullable integer column on a transform-bearing
table is exact instead of rounded through float64. That can change filter, stable-sort, dedupe and
derive results relative to the old platform rounding: a `derive` at an integer-width boundary wraps
as that integer type does (`int8` 127 + 1 is -128, where the float64 path gave 128), and a filter or
dedupe beyond 2^53 keeps rows the rounding path merged. The new `duplicate_source_field_names` and
`config_references_stored_index` errors apply only to transform-bearing tables. Tables without
transforms keep their current rounding, stored-index and duplicate-name behavior (tracked as roadmap
§EXACT-INT and §INDEX-FIELDS). `to_pandas_fk_safe` is unchanged.

Routing and memory: a transform-bearing job is never auto-chunked and never routed to
out-of-core. Resident transform-bearing tables are transformed once, before routing, so the byte
estimate and the probe price the transformed tables (derived columns included, dropped ones gone)
and a small job that declares a vault writer, validators, `post_validation`, `fidelity_report` or a
cross-table cycle runs full-frame as it did before. The probe child receives the prepared tables.
Memory lifetime: preparing every resident transform-bearing table up front holds the prepared
tables next to the raw tables the caller already owns; the engine drops its own reference to each
raw table once its prepared table exists, and under sequential the prepared tables stay until the
route consumes them (the platform already held every raw table and transformed them up front).

Known limit: a transform-bearing table supplied as a `LazySource` (Parquet) or only through
`source_loader` cannot be priced or probed without reading it. Under `auto`, a relationship job
(including a generate+mask one) with such a mask table is never admitted to full-frame, whatever
`use_byte_estimate_routing` says: it takes the sequential route when eligible and is otherwise
rejected with `fk_full_frame_oom_risk_rejected`, before any resident table is transformed. A
generate+mask job is never sequential-eligible, so it needs `execution_mode="full_frame"`, which
is the operator override (use it or `isolate=False` when the isolated worker, which reads
relationship sources lazily, is the cause). A
resident `pa.Table` in `sources` wins over `source_loader` for transform-bearing tables on every
route. The platform always passes resident sources, so platform jobs are unaffected.

The direct chunked entry points, the native-or-oracle dispatcher and explicit
`execution_mode="out_of_core"` raise `per_table_transforms_present` instead of dropping the ops.
Under `auto`, telemetry gains `out_of_core_declined` when transforms are why out-of-core was
skipped. `TableConfig.transforms` accepts at most 32 ops. Sorting or deduping on a nested
(list, struct, map) column raises `sort_unsupported_type` or `dedupe_unsupported_type`. Compile-time
checks that read the source profile (for example `null_bearing_int_unsupported`) still run on the
raw source, so a filter cannot clear them (roadmap §XFORM-PROFILE).

### Changed (cloud connectors now opt-in, 2026-09-25)

**Breaking (pre-GA API):** `boto3` and `google-cloud-storage` moved from base
dependencies to the new `cloud` extra (`pip install decoy-engine[cloud]`). A
self-hosted single-org install writing to local disk never needed them; the S3/GCS
connector imports are lazy (function-scoped), so a plain install still imports and
runs cleanly against local sources/targets. `gcs` now points at `cloud` instead of
being a no-op alias. Bumped to 0.6.0 so `decoy-cli`'s `decoy-engine>=0.6.0` floor can
guarantee the extra exists.

### Removed (Polars masking adapter, 2026-09-21)

**Breaking (pre-GA API):** removed the dormant Polars MASKING adapter. `"polars"` was a
value-parity-with-pandas opt-in that measured no faster for the per-value keyed-crypto
masking workload, so it was reverted to dormant and is now deleted. `VALID_SUBSTRATES`
is `("pandas",)`: `run_pipeline(..., substrate="polars")` and `DECOY_SUBSTRATE=polars`
now raise `ExecutionError(code="invalid_substrate")`. Gone: `execution/polars/` (the
adapter + its strategy ports), the `polars_native` planner mode, the polars when-gate
variant, and the polars reason-code translation. No masking behavior change: pandas was
always the masking output, so results stay byte-identical (test-flight fingerprints
unchanged). The `max_workers` / `fallback_to_pandas` knobs are kept as accepted no-ops,
and the generic non-pandas substrate guards are kept as fail-closed defence for a future
substrate. `subset/` still uses the polars LIBRARY directly for FK-closure joins, and the
`polars>=1.0,<2.0` runtime dependency is unchanged. The V2 baseline benchmark harness
(whose only correctness dimension was pandas==polars parity) is retired; its historical
baseline is preserved as a dated validation record. Pre-GA policy is hard delete.

### Removed (Task 4.7: delete the superseded native routing lane, 2026-09-20)

**Breaking (pre-GA API):** removed the standalone single-pass streaming native lane,
now that the unified-slice coordinator owns the production single-table masking path.
Gone: the `native_route_enabled` kwarg on `run_pipeline` (and any caller forwarding
it through `run_pipeline_isolated`'s `**kwargs`; it always defaulted `False` and was
never enabled in production), the
`ExecutionResult.native_route` field, and the internal `_native_route*` /
`physical.drivers._native_stream` modules + `DriverId.NATIVE_STREAM`. No production
behavior changes: the lane was dead code (the flag was never `True`), and single-table
non-FK passthrough/redact/truncate jobs already ran the legacy pandas full-frame oracle,
which is unchanged. The compiled deterministic-Faker kernel package (`execution/native/`)
is untouched. Pre-GA policy is hard delete, not deprecate.

One observable side effect: removing `native_route_enabled` from the physical plan's
hash inputs shifts the internal `plan_hash` (surfaced in `quality_metrics`) by a
one-time constant. It remains a well-formed per-run identity; nothing compares it across
the change boundary.

### Changed (unified-slice route activation, 2026-09-20)

`run_pipeline`'s `unified_slice_enabled` now defaults to `True` (was `False`): the
Task 4.5 unified-slice lane is the production default. This is a behavioral change
for any caller of an admissible shape (a single non-FK Parquet mask table on the
four native scalar strategies, pandas substrate, full-frame route, exact schema) --
such a job now runs the faster physical-plan + coordinator lane and returns
byte-identical outputs plus one added provenance key,
`quality_metrics["unified_slice_activation"]`. Every non-admissible shape falls
through to the unchanged legacy route; the conservative admission predicate, not the
flag, is the safety gate. Pass `unified_slice_enabled=False` to force the legacy
oracle route.

Admission was also widened so a job carrying an inert `TransactionalSink` is no
longer declined: on the full-frame route the sink is never consumed (its fate is
decided by route), so the platform isolated-worker -- which always attaches a
`ParquetTransactionalSink` -- now reaches the certified lane with no platform-side
change. Streaming/out-of-core jobs (the only routes that write a sink) are unchanged.

### Added (GP2: pool-based faker generation, 2026-09-17)

`type: faker` generate columns now auto-pool for a closed allowlist of exact-semantic
types (`first_name`, `last_name`, `name`, `prefix`, `suffix`, `city`, `state`, `country`,
`job`, `company`) once a table's row count reaches 50,000 rows: instead of reseeding Faker
per row, the engine builds a bounded value pool once and vector-samples from it, matching
the throughput masking's `faker` strategy already gets from pooling. The threshold is a
conservative placeholder set past the measured crossover (pool-build cost is dominated by
a fixed ~10k-call pool size, not row count, so pooling below roughly 25k-30k rows measured
SLOWER than the per-row loop); a follow-up GP1 probe run refines it toward the true
crossover. Everything else -- non-allowlisted types, below-threshold tables, a
custom-overridden or locale-unavailable provider name -- keeps the unchanged per-row path.

New per-column YAML key: `pooled: false` opts a column out of auto-pooling and keeps the
exact pre-GP2 per-row bytes; `pooled: true` is accepted but is not a forcing knob (an
ineligible type stays per-row regardless). Omitting the key auto-pools when eligible.

Determinism: pool build and pool selection are two INDEPENDENT draw sites
(`gen.faker_pool_build`, `gen.faker_pool_selection`), both keyed off the column's own
`GenDeriveContext` root via disjoint HMAC label domains -- rename-invariant (R3.10) and
independent across columns, cross-process reproducible, non-partitionable (generation is
full-frame). A pooled column's output is a deliberate, one-time byte break from V1 parity
for that column; everything that doesn't pool stays byte-identical to pre-GP2 output and
seed root (the new `pooled` field is excluded from the seed fingerprint).

### Added (Task 4.6 slice 3: out-of-core FK route parity through the unified coordinator, 2026-09-16)

The physical-plan shadow coordinator gains an OUT_OF_CORE dispatch branch: when a compiled
plan's mask tables are driven uniformly by `DriverId.OUT_OF_CORE` (a pure-mask FK job routed
large), `ShadowCoordinator.run` dispatches the whole relationship-JOB through the existing Task
4.2 `OutOfCoreAdapter`, which delegates to `run_fk_out_of_core`, instead of running its per-node
scalar/chunked loop. The FK machinery stays single-owner in `execution/_runner.py` and
`execution/out_of_core/`; nothing is reimplemented in the coordinator. A plan whose driver set
mixes `OUT_OF_CORE` with any other masking driver, or pairs it with a synthesis stage, is
rejected rather than partially dispatched. `ShadowContext` gains three optional runtime-only
carriers the dispatch needs (`plan`, `relationship_graph`, `key_provider`) -- all default to
`None`, so every existing scalar/chunked/faker construction is unchanged; `mask_key` and
`key_provider` are both excluded from the dataclass repr. `ShadowRunResult` gains
`driver_invocation: SeamContext | None`, recording which driver/scope/table-set the dispatch
went through.

Dormant by design: no production allowlist changes, no default flip -- this is a SHADOW-only
parity proof that the coordinator can faithfully dispatch and adapt an out-of-core FK job,
producing output cell-for-cell equal to the pandas full_frame oracle across single-edge, chain,
and fan-out FK shapes, plus a keyed-hash payload case that regresses if `key_provider` forwarding
is ever dropped. Coordinator ownership of the OOC route at activation is a later, separately-gated
step. Covered by the new `tests/physical/test_shadow_ooc_fk.py`, plus updates to
`test_shadow_diff_catalog.py` (three new coded differences: `mixed-driver-unsupported`,
`ooc-dispatch-missing-dependency`, `ooc-fk-parity-diff`) and
`test_shadow_no_secret_serialization.py` (the `ShadowContext` repr redaction guarantee).

### Added (Task 4.6 slice 1: deterministic-faker shadow operator, 2026-09-16)

The physical-plan shadow coordinator (Task 4.4's four scalar operators) gains a fifth admitted
operator, `native_faker_select`: a deterministic-reuse `person_first_name`/`person_last_name`
faker column, single-table and non-FK, now proves cell-for-cell parity against the pandas oracle
under the shadow coordinator, on the same shadow-only (never-publishes) contract the four scalar
operators already use. `PoolBinding` (`provider` + `plan_pool_size`, no locale or secret material)
joins `KeyBinding` on `ExecutionBinding`; the compiled index kernel loads once per shadow run and
each faker node's pool builds once per identity, backed by a fresh run-scoped `PoolCache`, never
the module-global default. `_sample_faker_chunk` is promoted to the shared `sample_faker_array`
helper so the native production route and the new shadow operator run the identical selection
code -- no change to native production output.

Dormant by design: no production allowlist changes, no default flip. The unified-slice publish
lane (`_unified_slice.py`) still declines any table carrying a faker column, exactly as before;
activating faker on that lane is a later, separately-gated slice. Covered by
`tests/physical/test_shadow_corpus.py`, `test_shadow_bindings.py`, `test_shadow_faker_lifecycle.py`,
`test_shadow_no_secret_serialization.py`, and `tests/native/test_sample_faker_array.py`.

### Added (D9 statistical bench harness, 2026-09-15)

`scripts/bench-unified-slice/bench_compare.py`: the Task 4.5 FOLLOWUP-BENCH-D9
statistical comparison driver, required before Task 4.6 activates the
unified-slice lane for a real caller. Dev/bench tooling only -- ships in the
repo, not in the PyPI distribution, and changes no package behavior. Runs the
frozen `bench_worker_unified.py` off/on at the same revision across the
10k/100k/1M tiers, alternating arm order per rep, and gates on a paired-ratio
median/p95, a seeded bootstrap CI, and peak-RSS evidence (fail-closed if any
evidence is missing). **The peak-RSS gate described here was a ratio against
the pandas arm's peak; retired 2026-09-30 for an absolute `--max-peak-rss-mb`
ceiling -- see the Unreleased entry above.** A `run_ok`/`d9_certified` split
keeps a tiny smoke run
honestly labelled (never a false `D9 PASSED`); `d9_certified` stays false until
the real offline 10k/100k/1M sweep is run on a bench node and passes. The old
cross-revision "flag-off vs main" baseline is descoped (decided 2026-09-15): see
`scripts/bench-unified-slice/README.md` for that limitation and the full
requirement list. Covered by `tests/physical/test_bench_compare_harness.py`.

### Added (public native-companion probe, 2026-09-13)

`decoy_engine.native_companion_status()` reports whether the optional `decoy-engine-native`
compiled companion is usable, without loading a kernel or raising. It returns a frozen
`NativeCompanionStatus` (`present`, `ok`, `abi_expected`, `abi_actual`, `version`, `reason`,
`cause`) with `reason` one of `present-ok` / `absent` / `abi-mismatch` / `kat-corrupt` /
`load-error`. It checks both the crypto and index kernels, so a companion where only one
loads is reported `ok=False`, never `present-ok`. `cause` is populated on every failure: a
real loader exception where one exists, or a synthesized `NativeCompanionCheckError`
otherwise, so a caller can `raise RuntimeError(...) from status.cause` for a fail-closed
startup gate. Platform code should depend on this public probe rather than the private
`execution.native._crypto_ext` / `_index_ext` loaders.

### Changed (FPE cipher: NIST SP 800-38G FF1 replaces the home-rolled Feistel construction, 2026-09-11)

Cryptographic contract change (Task 5.2, DE-01 resolution). The `fpe` strategy's cipher, and the
`fpe`-branch text-mask spans (ZIP, SSN, phone, PAN), now run NIST SP 800-38G FF1 (AES-256) in
place of the earlier 8-round HMAC-SHA256 Feistel permutation. `SEED_PROTOCOL_VERSION` moves 6 -> 7
(pre-GA hard cutover; every deterministic output changes, not only `fpe` columns). See
[docs/security/de-01-ff1-adoption.md](docs/security/de-01-ff1-adoption.md) for the conformance
claim, key/tweak model, and documented leakage.

- **`cryptography` is now a base runtime dependency**, not the optional `[vault]` extra (FF1
  needs AES unconditionally); `[vault]` is kept as a no-op compatibility alias.
- **FF1's minimum admissible domain (`radix ** length >= 1,000,000`) is enforced fail-closed.** A
  value whose in-charset body falls short raises `FpeUnencryptableError`
  (`fpe.unencryptable_domain`) instead of masking under an undefined-security domain.
- **New required config field for text-mask columns that can produce sub-floor spans:**
  `sub_floor_span: "redact" | "synthetic"`. There is no default; an unset policy on a column whose
  detector can produce a sub-floor match (e.g. a bare 5-digit ZIP) fails the plan check.
- **FPE reversal always reports `reversed_unverified`**, including when a secret is supplied. FF1
  is unauthenticated: a wrong key produces a plausible wrong plaintext, not a decryption failure,
  so the engine never claims a verified reversal for it.
- Custom FPE alphabets are restricted to printable ASCII (`0x21`-`0x7E`).
- The legacy `FPEStrategy` class and its Feistel internals are deleted; nothing in this repo
  still runs the retired construction.

### Changed (out-of-core preflight recalibration: build-floor advisory, fan-in hard end-to-end, 2026-09-08)

Public contract change: `CapacityVerdict.FIT` no longer means "clears the
out-of-core-FK build-floor budget" -- it means "no hard impossibility
detected." The build-floor completion-cap probe (`build_floor_probe`) showed
the prior flat `190 B/row` model was over-rejecting jobs that would have
completed; the model is recalibrated to `120 B/row` and its refusal is now
advisory, not a hard fail.

- **`predict_ooc_build_floor_bytes`'s per-row constant drops from 190 to
  120 bytes/row**, calibrated against measured DuckDB completion caps
  (`_memory_estimate.py`'s `_BUILD_FLOOR_BYTES_PER_ROW`) rather than the
  retired pre-Phase-4 `arg_max` operator's resident-blowup anchor. This is
  a completion-cap-domain claim (typical int64-ish key widths), not an
  unconditional lower bound at every key width.
- **`evaluate_capacity` no longer refuses a job on a build-floor
  prediction.** A table whose predicted relation-build floor exceeds its
  build cap now returns `FIT` with `warned=True` and a recommended
  host/cgroup ceiling, and the job proceeds; it never returns
  `INSUFFICIENT` for this case anymore. `INSUFFICIENT` is now reached ONLY
  through the fan-in guards (a co-live DuckDB instance split that cannot
  fit even a 1 MB `memory_limit` under the budget) -- unchanged from
  before, and now made hard END-TO-END: fan-in checks run before the
  unresolved-parent-rows / undetectable-budget `UNKNOWN` returns whenever a
  usable budget exists, and a fan-in error discovered while the pipeline
  route resolves its memory budget (`run_out_of_core_route`) now
  propagates instead of being swallowed as "detection failed."
- **`enforce_ooc_memory_preflight` now raises only for a fan-in
  impossibility.** The build-floor case it used to hard-fail on is logged
  as a warning instead; callers that assumed a build-floor
  `out_of_core_insufficient_memory` refusal from THIS engine version
  should treat that outcome as advisory going forward (an older engine
  still on the pre-recalibration gate can still raise it).
- Companion change in the `decoy` CLI (`fix/ooc-preflight-advisory-
  rendering`): `decoy preflight` renders `FIT && warned` as a warning
  (`status: "warn"`) instead of a silent pass, and a propagated fan-in
  error now reliably exits `EXIT_CAPACITY` instead of surfacing as a raw
  traceback.
- No shape classifier, no row/width expansion to `CapacityInputs`, no
  change to the FK drivers, the split-dedup, the route policy, or the
  reserve/budget-resolution arithmetic (only the fan-in error's
  propagation is narrowed). The resident path's whole-output accumulation
  stays unpriced, as before; this advisory is relation-build-only and
  excludes resident inputs, accumulated outputs, and ingestion peak.

### Added (Q3 slice 1: single-pass streaming native lane for passthrough/redact/truncate on utf8 string columns, 2026-09-04)

The native columnar execution kernel was proven byte-identical to the pandas oracle but had no production entry point. This slice routes single-table non-FK pure-mask jobs on the three pure-kernel strategies (`passthrough`, `redact`, `truncate`) through a dedicated single-pass streaming lane that never materializes the source. Memory claim holds only for `LazySource` inputs and exact `pa.utf8()` string columns; every other shape (FK-bearing jobs, multi-table, validators/fidelity-reports/quarantine, non-string columns, non-`LazySource` sources, `vault: true`) reroutes to the pandas oracle cleanly before any output. Enablement is a validated runtime option defaulting OFF; flipping the default and adding `hash`, `faker`, and the wider type surface are later slices.

- **`native_route_enabled: bool = False`** (new `run_pipeline` kwarg): toggles the native lane on; passed `False` defaults to the existing oracle path; a stringy `"false"` value raises at validation time (fail-early like all other routing knobs).
- **`_native_route.py` (new module):** Static admission gate (`static_candidacy`), single-batch dynamic admission (`peek_and_admit`), route-selection entry point (`maybe_run_native_route`), and ledger/report dataclasses (`NativeStaticCandidacy`, `NativeBatchAdmission`, `NativeRouteLedger`, `NativeRouteReport`). The static gate runs before any source is touched, proving eligibility from config, plan, and routing signals; the dynamic gate opens the source exactly once, taking its first batch as both schema evidence and the first chunk of the single masking pass.
- **`_native_route_exec.py` (new module):** Production execution entry point (`try_native_route`) and stream-processing helpers (`_mask_one_batch`, `_validate_ledger`, `_run_native_streaming`, `_masked_batches`, `_execution_envelope`, `_execution_adapter_stamp`, `_resolve_truncate_keep`, `_resolve_strategy_cfg`). The lane branches after layer-1 FK routing and before source materialization, streams the source in 50k-row batches (`_NATIVE_BATCH_ROWS_DEFAULT`), masks each batch column-by-column via the Python kernel (`native._kernels_scalar`), emits to a transactional sink (streaming `ParquetTransactionalSink` for memory-bounded output or resident return for in-memory), validates the ledger post-pass, and atomically commits; any mid-stream error (kernel failure, schema drift, ledger violation, commit failure) raises and discards the staged artifact. First-batch admission is the only scope check because the three admitted strategies on `utf8` columns produce output types independent of null state: `passthrough` yields `utf8`, and `redact`/`truncate` always yield `string`; a zero-row source reroutes to the oracle before any output (the oracle types `redact`/`truncate` as `double` there, creating a type mismatch).
- **Mutation grading (94.22%, 766 killed of 813 mutants):** Ledger recorded at `docs/quality/mutation-ledgers/execution_native_route.md`. Four real-logic gaps closed by new direct unit tests (`test_native_route_units.py`): `maybe_run_native_route`'s admission gate (3 mutants killed via `and`-to-`or` detection and kwargs identity pinning), `_mask_one_batch`'s per-column peak-RSS accumulation (1 mutant killed via min vs max delta), `try_native_route`'s default parameter values (3 mutants killed via literal-value pinning), and malformed-admission detection (1 mutant killed by injecting half-populated admission). Of 47 residual survivors, 31 are non-contract diagnostic prose (message strings only; callers key off error codes) and 16 are genuine equivalents (indistinguishable from the real code). Zero test gaps remain on the contract surface.
- No engine version bump: this is additive-only (new module exports, new `run_pipeline` kwarg, new dataclasses), and the engine's surface compatibility contract carries the old behavior as the default.

### Added (Q3 slice 2: widen the native lane to integer, boolean, and timestamp columns, 2026-09-05)

Slice 1 admitted only `utf8` columns because their output type never depends on null state. This slice extends the native lane to integer, boolean, and timestamp by adding a bounded-memory preflight that resolves each column's global null state, and a source-snapshot identity digest that ensures the preflight verdict still holds when execution reads the source a second time. Memory bounds and byte-physical parity to the pandas oracle remain; the default-off posture is unchanged.

- **`_native_route_preflight.py` (new module):** Global column state classification (`run_preflight`), a four-state resolver (empty / no-null / partial-null / all-null), and the normative physical-parity admission matrix (`ADMISSION_MATRIX`) that decides admit-vs-reroute per `(strategy, type, state)` cell. Pre-source-read validation gates the schema against schema drift on the second (execution) read.
- **`_native_route_digest.py` (new module):** Source-snapshot identity codec (versioned, domain-separated BLAKE2b digest) that canonicalizes the logical stream per column (field name, Arrow type token with timestamp unit and integer width, total rows, then validity and values canonicalized across batch boundaries) so a digest mismatch before commit aborts cleanly without output.
- Admission matrix resolves column type and null-state combinations to either byte+physical-identical (Admit) or reroute-to-oracle cells, validated via probe on pandas 2.3.3 / PyArrow 24.0.0. Partial-null boolean passthrough is exact (not drift); `NaT` does not alter timestamp type; empty columns preserve type.
- Integer covers all signed/unsigned widths; timestamp covers all units, tz-aware and tz-naive.
- No engine version bump: additive widening (new modules, new preflight discipline), backward-compatible routing surface.

### Added (Task 4.5: unified-slice production-readiness lane, 2026-09-15)

The execution-consolidation program's physical-plan compiler (Tasks 4.2-4.4) was proven correct but disconnected. Task 4.5 gates a single production entry: a default-OFF per-run flag that routes bounded non-FK single-table masks on already-resident Parquet sources through the physical plan and coordinator, returning an ExecutionResult byte-identical to the pandas path. Caller activation (Task 4.6) is deferred. The lane proves the plan + coordinator on a conservative total-allowlist over resident-type domain, then reconstructs output to match pandas metadata by construction.

- **`execution/_unified_slice.py` (new module):** Routing entry point and orchestrator. Diverts inside `run_pipeline` after layer-2 FK routing, runs 4.3 physical plan against 4.4 coordinator, returns ExecutionResult. Fail-closed on admission failure (reroutes to pandas oracle).
- **`execution/_unified_slice_admission.py` (new module):** D3 conservative total allowlist over resident-type domain (D1 strategy eligibility check). Validates substrate, source residency, strategy support, profile alignment.
- **`execution/physical/_live_inputs.py` (new module):** Constructs PhysicalPlanInputs from `run_pipeline`'s already-computed profile + plan facts (no re-profiling, no re-planning). Caller builds activation overlay (_activation.py) from live inputs, then coordinator consumes it.
- **`execution/physical/_activation.py` (new module):** Frozen production-readiness activation overlay (`UnifiedSliceActivation`, `AdmittedNode`). Captures the coordinator's pre-execution decision set over admitted nodes.
- **`unified_slice_enabled: bool = False`** (new `run_pipeline` kwarg): toggles the unified-slice lane on; default OFF.
- Output parity: byte-identical to pandas oracle by construction. Schema metadata (the b"pandas" dtype/nullability/index info) is attached by the same `from_pandas(preserve_index=False)` conversion the legacy route uses, not hand-reconstructed, so it matches by construction.
- No engine version bump: engine-ready (new modules), caller activation deferred (Task 4.6). Pre-GA hard-delete caveat: the lane's default-OFF posture carries forward; caller-facing default is a later decision.

### Added (Phase 4 engine-efficiency bundle: bounded-parent split-dedup, auto-routed reorder driver, Polars-hash parity, cascade safety tightening, and out-of-core module decomposition, 2026-09-04 to 2026-09-06)

Phase 4 is a six-slice efficiency and correctness initiative: five user-facing slices plus one hygiene slice. All slices are independently reviewed, landed on `feat/native-phase3`, and held pending merge signoff. Phase-4 slices are byte-parity-preserving against the pinned pandas oracle for all masking output.

- **Task 4 - bounded-parent split-dedup:** Out-of-core FK relation staging now enforces cardinality ceiling on parent keys via early split-dedup (`_relation.py`). Bounded-parent dedup ensures the parent key relation stays within single-batch memory, closing a pathological-schema DoS where a single parent table with 100M+ distinct child keys could blow relation-staging memory. Fallback policy: if de-duping exceeds 2x single-batch memory, the relation skips dedup and accepts unbounded residency (rare schema, logged for observability).
- **Task 6 + Task 7 - auto-routed reorder driver:** The out-of-core route now auto-selects between the fast-path `_batch_join` route (small-parent, no spill) and the new `_stream_driver` reorder route (large-parent, external-sort-stabilized contiguity) per-table. Selection by parent-key row count via `_route_policy.decide_route` with default threshold 2,000,000 rows (configurable via `out_of_core_reorder_threshold_rows`). The reorder route uses `_external_sort.py` (stable two-file spill) and `_stream_join.py` (streaming-join core, decomposed from oversized `_runner.py`), routing both high-fan-in multi-parent and single-parent large-relation tables to bounded RSS. Task 7 wired the decision live in `_runner.py`'s per-table loop.
- **Polars-hash byte-parity (Phase 4 slice 3):** Polars hash strategy now routes through the shared Arrow kernel (`hash_array` in `kernel/`) instead of Polars-native hash, closing a cross-adapter divergence where Polars Series.to_list() truncates datetime to microseconds while pandas to_arrow() preserves nanoseconds, causing timestamp[ns] keys to hash differently. Parity matrix: byte-identical for string/int/bool/date32/IANA-tz-timestamp/positive-decimal on both adapters; exotic dtypes remain a pre-existing adapter-ingestion divergence (cascade safety refuses them as FK keys). 19-case parity test matrix plus NaN/None handling and tz-robustness. Mutation grading: 40 killed, 0 unresolved on changed path.
- **Cascade safety tightening (Phase 4 slice 4):** Chunked-execution FK self-mask gate narrowed from a permissive list to hash-only plus predicate 12 (exact cross-adapter-safe dtype set, two-stage declared+real guard). Closes two fail-open holes: undeclared-dtype hash key bypass and composite-component parent misclassification. Some previously-admitted non-hash exotic-dtype FK self-masks now fail closed with clear error pointing at `run_pipeline` or `run_sequential` config.
- **HIGH-1 - out-of-core module decomposition (Phase 4 slice 5):** Split oversized `_runner.py` and `_external_sort.py` to meet the module-size sentry. `_stream_join.py` (streaming-join core), `_stream_join_cursors.py` (multi-parent cursor tracking), and route-policy modules split out. Branch CI now passes the sentry; no new exports or public-API change.
- No engine version bump: all slices are correctness/efficiency refinements, output byte-identical to prior art (matching pinned pandas oracle), and the routing default (sequential for FK; chunked auto-routing for non-FK) is unchanged. Pre-GA hard-delete caveat: Task 7's live reorder routing is built but held pre-GA; it may be refined or deferred post-release based on production telemetry.

### Added (OOM checker v1: a pure capacity evaluator + an estimate-only entrypoint for the out-of-core-FK memory gate, 2026-07-24)

The out-of-core-FK route's memory-capacity gate (`enforce_ooc_memory_
preflight`) has always run mid-execution, on real derived inputs, and
raised before any DuckDB work starts. There was no way to ask the same
question BEFORE a run -- the CLI's new `decoy preflight` capacity check
needed exactly that, without duplicating the gate's floor/cap math (and
risking the two answers drifting apart over time).

- **`evaluate_capacity(inputs: CapacityInputs, budget_bytes) -> CapacityEstimate`**
  (`execution/out_of_core/_capacity_eval.py`): the floor/cap loop
  `enforce_ooc_memory_preflight` used to run inline, extracted into a pure
  function both the mid-run gate and the new estimate-only entrypoint call
  on the same typed inputs. Returns a tri-plus-one verdict (`FIT` /
  `INSUFFICIENT` / `UNKNOWN` / `NOT_APPLICABLE`) instead of raising;
  `enforce_ooc_memory_preflight` is now a thin shim that raises only on
  `INSUFFICIENT`. Every existing test in this module passes unchanged
  (same codes, same message text, same `MemoryPreflight` shape).
- **`estimate_job_capacity(config_dump, base_dir, *, budget_bytes=None)`**
  (new module `execution/capacity.py`, re-exported from `decoy_engine.
  execution` and `decoy_engine`): derives the SAME routing decision, parent
  table rows, and fan-in counts `run_pipeline` would, without dispatching
  to a runner. Parquet/fixed_width row counts come from footer metadata
  only (never a full-frame read); a source whose row count is only an
  estimate (CSV) makes the whole verdict `UNKNOWN` rather than gating a
  refusal on a guess. Returns `NOT_APPLICABLE` for a job that would not
  take the out-of-core-FK route at all (no relationships, an incompatible
  shape, or a job the engine would reject before read). A small,
  out-of-core-COMPATIBLE job below the row-count threshold is NOT assumed
  applicable: because a real run's byte-estimate routing can send it
  out-of-core regardless of size, its verdict downgrades to `UNKNOWN` (never
  a false `NOT_APPLICABLE`) unless it prices cleanly there.
- No engine version bump, no lock regeneration: this is additive-only
  (new module, new dataclasses/enum, a re-export), and the CLI's floor
  stays `decoy-engine>=0.5.0`. An older CLI capability-detects the new
  entrypoint via `hasattr` and degrades gracefully when it is absent.

### Added (DPS Scope B: per-column OpenDP marginal differential privacy for `generate`, numeric and categorical, 2026-07-22)

Supersedes the prior unreleased Option A entry outright (pre-GA hard
delete, no compatibility shim): `apply_dp_noise` and the Polars-compositor
design it depended on are both gone. Decoy's `mode: generate` output can
now carry an honest, approximate `(epsilon, delta)`-DP guarantee over
per-column NUMERIC AND CATEGORICAL marginals, certified by OpenDP and
composed by Google's `dp_accounting`, when the consumed snapshot was
produced by `fit_dp_snapshot` and the compiling Plan reproduces its
verification receipt from the pinned artifact bytes.

- **New core dependencies: `opendp==0.15.1` and `dp-accounting==0.6.0`.**
  Each column's privacy loss is certified by OpenDP's own privacy map
  (`Measurement.map`, `contrib` feature only); the fit-wide loss is composed
  by `dp_accounting`'s PLD composition over those certificates. Neither
  `opendp[polars]` nor `opendp.extras.polars` is used or permitted: a
  dependency spike found `opendp[polars]` pins a Polars version incompatible
  with Decoy's `polars>=1,<2` range, so the OpenDP-native Polars
  `Context` compositor was evaluated and rejected; Decoy's release
  scheduling is enforced by `OpenDpReleaseSession`, the sole OpenDP call
  site, instead.
- **Numeric and categorical marginal support.** Numeric columns release a
  fixed-bin-count histogram over a caller-declared domain
  (`make_find_bin >> then_count_by_categories >> then_laplace`);
  categorical columns release a thresholded top-label set plus a
  non-null total (`make_count_by >> then_laplace_threshold` and
  `make_count >> then_laplace`). The prior Option A categorical rejection
  is lifted; categorical DP is supported end to end.
- **Breaking `fit_dp_snapshot` contract.** `categorical_columns` and
  `numeric_domains` are now required, explicit, public declarations (never
  inferred from dtype or cardinality), and `delta` is required and
  rejected at zero even for a numeric-only fit (uniformity over a
  marginally stronger pure-epsilon claim). `apply_dp_noise` is deleted, not
  deprecated.
- **Plan-only `generate_tables`.** `generate_tables` accepts only a
  compiled `Plan`; a raw configuration mapping raises `TypeError`. Every
  snapshot a compiled Plan references is read exactly once at compile
  time, embedded verbatim (bytes + SHA-256 digest, 16 MiB cap per
  artifact, HC-5 precedent) into a new `GenerationPlan` payload, and never
  reopened by generation or the fidelity gate.
- **Plan schema version bump (1 -> 2) for the pinned `GenerationPlan`
  payload.** A pre-bump serialized Plan loads for reporting/diagnostics
  but raises the moment generation is requested from it (no migration; the
  engine is pre-GA). `plan_from_yaml` revalidates every embedded snapshot
  digest and recomputes the `dp_verification` receipt from the pinned
  bytes rather than trusting the serialized receipt.
- **Release-ID budget identity.** A DP artifact's privacy-ledger identity is
  its `release_id` (minted at fit time, never derived from content,
  timestamps, or paths), not its content digest. The same release ID
  referenced by many columns is charged once; distinct release IDs always
  compose by basic sequential composition; a release ID reused with a
  DIFFERENT digest is rejected as a conflicting artifact
  (`dp_release_id_conflict`).
- **Joint and conditional DP remain unsupported.** `condition_on` under a
  `dp`-declared pipeline is rejected (`dp_joint_unsupported`); the
  protected release scope is single-column marginals only.
  Joint-distribution DP (PrivBayes/MST/AIM-style mechanisms) is a
  separate, larger, not-yet-built effort. CLI and platform wiring for the
  new fit-time contract are tracked as follow-up issues in their own
  repos, not built here.

See `docs/what-we-cannot-prove.md` for the full claim wording and every
documented limit.

### Added (DPS-CODEC: declared typed carriers replace pandas-storage-driven DP normalization, 2026-07-23)

Replaces `fit_dp_snapshot`'s `categorical_columns`/`numeric_domains`
declaration with a `column_schema` of per-column declared typed carriers
(`number`, `text`, `flag`), each released through a total, boxing-invariant
codec (`quality/carriers.py`) rather than the retired `quality/dp_normalize.py`
pandas value-level stringification. A `text` column releases only genuine
`str` cells; a `flag` column releases the canonical `true`/`false` tokens
through a boolean-domain measurement, so a boolean column's release no longer
depends on whether pandas has stored it as booleans, integers, or floats. The
pandas-to-carrier adapter is certified as a stability-1 transformation under
an exact-locked-version proof-stack gate (one certified platform: Linux,
x86-64, CPython, glibc), and the fit refuses to release on any other platform
or library set rather than proceed under an unverified proof. The artifact
version bumps `dps-marginal/v2` -> `dps-marginal/v3`; generation decodes a
`flag` column's release to genuine Python `bool`, not a string. Engine-side
only: CLI and platform wiring for the new `column_schema` contract is
pre-GA/not yet built, so this is not yet a claim about any shipped surface
outside the engine's own fit/verify/generate path.

### Added (TX-1: activate + document `text_redact` NER, 2026-07-20)

The `text_redact` `ner` option (spaCy person-name/location detection) was
already fully implemented and tested end to end but had no activation guide
or demo. Adds `docs/guides/free-text-ner.md` (install, config surface,
determinism/version-pin behavior, entity coverage), `examples/ner_redaction_demo.py`
(a runnable end-to-end demo), a `Pattern:` methodology citation for
`storm/ner.py` (spaCy NER, `en_core_web_sm`), and a real-model smoke test
(`tests/unit/execution/test_text_redact.py`, gated on the `ner` extra being
installed). No behavior change: `ner` remains opt-in and off by default.
`text_mask` NER wiring (synthesizing detected entities instead of redacting
them) is a separate follow-up (TX-2), not covered here.

### Added (HC-1 slice 1: code_set corpus provenance + scale infrastructure, 2026-07-17)

Ships the provenance and scale plumbing for the healthcare code sets; the full
public-domain corpora themselves (the real-data ETL) are HC-1 slice 2. See
`docs/backlog/hc-1-codeset-slice2-and-hardening-tail.md`.

- **Corpus provenance is surfaced as evidence, never config.** Each `code_set`
  corpus carries a provenance stamp (`source`, `source_version`,
  `effective_date`, `license`, `is_seed`, metadata format version) embedded in
  its Parquet key/value metadata. `CodeSetHandler` stamps one
  identifiers-and-counts-only entry per `(table, column)` into
  `ExecutionResult.quality_metrics['code_set_corpora']` across the pandas,
  sequential, and out-of-core routes -- **never raw codes**. Provenance is a
  runtime observation, so it is deliberately NOT written into the plan YAML.
- **Fail-closed provenance validation.** A SHIPPED corpus with missing,
  incomplete, or identity-mismatched provenance is job-fatal; a shipped corpus
  with an absent/garbled `is_seed` or a stale metadata format version is now
  also job-fatal (a build artifact whose seed status is unknown must not
  masquerade as a full corpus). A CUSTOMER corpus may omit provenance entirely
  (warn), but a half-filled stamp is rejected.
- **O(1) chapter lookup + bounded corpus caching.** `chapter_preserve` now uses
  a memoized `code -> chapter` index instead of an O(n) per-value scan. Shipped
  corpora cache on resolved path; customer corpora cache on
  `(path, mtime, ctime, size)` in a bounded LRU so a same-path file replacement
  invalidates automatically.
- **Masking and evidence cannot diverge on a mid-job corpus swap.** One resolved
  corpus record is pinned per `(table, column)` for the life of a job and
  threaded into both the evidence stamp and every per-value mask -- including
  the second invocation an FK parent under `orphan_policy=REMAP` triggers via
  the orphan-remap closure -- so real values, remapped orphans, and the evidence
  all report the same corpus version.

### Added (HC-3(a): entity/patient-anchored date_shift, 2026-07-17)

- **`date_shift` gains an optional `group_by` config.** When it names an entity
  column (e.g. `patient_id`), every date sharing that entity value shifts by ONE
  consistent keyed offset instead of a per-value offset, so intra-entity
  intervals (admission -> discharge length-of-stay, medication schedules)
  survive de-identification. This is the HIPAA Safe Harbor per-patient
  consistent-shift technique. `group_by` is `None` by default, and the digest
  input is then byte-identical to prior behavior.
- **Fail-closed safe envelope.** `date_shift` + `group_by` is rejected at
  plan-compile for a missing/non-string ref, a `nested` child, a `when` gate,
  and any FK-participating column (entity anchoring would break referential
  integrity and orphan remap). At runtime the anchor is read from a pre-mask
  snapshot (never the live, maskable frame) whose index must row-align with the
  frame being masked; a mismatch fails closed (`date_shift_group_anchor_snapshot_misaligned`)
  rather than silently mis-anchoring. numpy scalar anchors are normalized to
  Python so the offset is byte-stable across chunk boundaries and substrates.

### Added (HC-2: user-updatable code sets, engine pieces, 2026-07-17)

Engine-side pieces for user-updatable `code_set` corpora; the CLI
(`decoy codesets list/add/verify`) and platform upload flow that consume
these are separate, sibling-repo changes.

- **`verify_corpus(path)` standalone verification primitive.** Runs the exact
  same schema and provenance checks the load path runs, without running a
  masking job, and returns a frozen `CorpusVerifyReport`
  (`ok`, `path`, `row_count`, `provenance` summary, `problems`) instead of
  raising -- the single validation source of truth a future CLI
  `codesets verify`/`add` command or a platform upload check calls into.
  Provenance in the report is counts and identifiers only, never raw codes.
- **`corpus_source_version` fail-closed load-time pin.** A new optional
  `CodeSetConfig` field: when set, the loaded corpus's embedded
  `source_version` must match it exactly, or the load fails closed
  (`code_set_corpus_version_mismatch`) -- for both shipped and customer
  corpora. Distinct from the corpus metadata FORMAT version
  (`corpus_version` / `CORPUS_METADATA_VERSION`). Unset: unchanged, unpinned
  behavior.
- **Reserved licensed corpus names are upload-only.** `RESERVED_LICENSED_NAMES`
  (`cpt`, `apr_drg` -- AMA-licensed and proprietary-grouper code sets the
  engine must never ship) now hard-refuses `corpus_source: shipped` (or
  absent) at config-validation time (`code_set_reserved_licensed_name`); the
  only legal path is `corpus_source: customer:<path>` to an operator-supplied,
  separately-licensed copy.
- **Generic, corpus-agnostic schema invariants.** Every corpus's `code` column
  must be non-null, non-empty, and unique
  (`code_set_corpus_null_code`, `code_set_corpus_empty_code`,
  `code_set_corpus_duplicate_codes`); a present `chapter` column must be
  populated for every row (`code_set_corpus_incoherent_chapter`). One shared
  checker enforces this on both the load path and `verify_corpus`.
  Code-system-specific regexes and a mandatory `description` column are
  deferred to HC-1 slice 2, when the real full corpora land.

### Added (HC-5: high-cardinality categorical fidelity, engine pieces, 2026-07-17)

Engine-side pieces so a structured high-cardinality categorical column (e.g. an
ICD-10 diagnosis-code column with thousands of distinct values) keeps its real
vocabulary and learned frequency instead of being silently collapsed. The single
`decoy fit` call-site that passes the column list and surfaces the warnings is a
separate CLI change (see `docs/backlog/hc-5-cli-fit-wiring.md`).

- **Per-column `high_cardinality: true` opt-in** on a `type: statistical` generate
  column. When set (and paired with `allow_real_categories: true`) it forces the
  column categorical, bypassing the >30-distinct reclassification to length-only
  freetext, and retains the FULL observed vocabulary (`other_count` is 0) rather
  than the default top-K collapse. Threaded through `compute_distribution_snapshot`
  as `high_cardinality_columns`. No auto-detection: the operator declares it.
- **Fit-time categorical-retention warn-gate.** A pure scorer +
  logger wrapper (`quality/_retention_gate.py`) mirroring the existing fidelity
  gate: warns (never raises, never mutates, never changes bytes) when a column is
  silently reclassified to freetext by the cardinality cliff or when top-K/joint
  tail-collapse drops mass below `global_settings.categorical_retention_warn_threshold`
  (default 0.8; 0.0 disables).
- **Fail-closed safety limits.** A high_cardinality column may retain at most
  100,000 distinct values and 16 MiB of combined UTF-8 label bytes; exceeding
  either is a typed fit error, not silent truncation. Non-string source dtype,
  ambiguous string coercion (categories that merge or split under `str()`), and
  unencodable labels are likewise typed fit errors.
- **All shipped defaults unchanged.** Omitting `high_cardinality` is byte-identical
  to prior versions: the golden distribution-snapshot baseline is untouched and the
  new warn-threshold default is excluded from the `pipeline_config_hash` so existing
  plans keep the same hash.

### Added (HC-6: mask-side substring/slice + n-arg concat, 2026-07-17)

Closes the composite-ID parity gap so expressions like `last4(firstname)` work on
the MASK path, not just generate-side. The change is confined to the `derived`
strategy's closed Lark grammar (`expressions/grammar.lark` + `_lark_parser.py`),
the single evaluator shared by derived-mask and derived-generate, so the new
primitives land on both paths with no branch. The `formula`/simpleeval surface is
untouched.

- **New `slice(s, start[, end])` primitive** with Python-native slice semantics:
  0-indexed, half-open `[start, end)`, negative-index-from-end, and graceful
  out-of-range clamp (matching the existing `truncate` string-subspan model). Covers
  every composite-ID case (`slice(firstname, -4)` = last 4, `slice(x, 0, 4)` = first
  4, `slice(x, 2, 5)` = middle). Deliberately NOT a second SQL-style 1-indexed
  `substr` (dual index conventions in one grammar is a footgun); additive later if
  wanted.
- **`concat` is now n-arg** (`concat(a, b, c, ...)`, was exactly 2), keeping the
  per-item `str()` coercion.
- **Integer-only indices, fail-closed.** `start`/`end` must be `int`; `bool` (an int
  subclass), `float`, `str`, and a `None` literal are each rejected with a typed
  `ValidationError` surfaced by `apply_derived`. A `None` index does NOT fall through
  to `subject[None:]` (which would return the whole value): the 2-arg "end omitted"
  form is distinguished from an explicit `None` by argument count, so an omitted end
  slices-to-end while `slice(x, None)` / `slice(x, 1, None)` are rejected. This closed
  a silent full-value-passthrough hole found by the two-model gate.
- **No new strategy name and all defaults unchanged.** Pure functions, no RNG,
  byte-stable; bracket-subscript syntax (`col[0:4]`) remains a parse error.

### Added (HC-7: clinical free-text advisory, warn-only, 2026-07-18)

A compile-time advisory that warns when a `clinical_notes` / `claim_description`-style
long free-text column is left UNMASKED (explicit `strategy: passthrough`), so an
operator gets a visible signal it likely carries unstructured PHI and should use
`text_mask`. The engine still NEVER auto-assigns a strategy: `strategy` is a required
user field and this is a visibility signal only (it names the column and recommends
`text_mask`; the operator decides). Mirrors the existing fidelity / retention warn-gates.

- **Name-hint + measured length/distinctness heuristic.** A column is flagged only when
  it is a passthrough string column with at least one non-null value AND measured
  evidence does not rule it out. Two INDEPENDENT hard suppression gates: a KNOWN-short
  average length (code-shaped) OR a KNOWN-low distinctness (categorical/templated) each
  suppress on their own. LENGTH is the load-bearing discriminator so a high-cardinality
  ICD-10 *code* column (short, high-distinct; HC-5) is never mistaken for prose. Past
  both gates, a long + highly-distinct column warns; otherwise the free-text column-name
  hint (snake_case and camelCase) is the tiebreaker when a signal is unmeasurable.
- **Strictly warn-only.** Pure scorer + logger wrapper: never raises, never mutates the
  plan/config, never changes output bytes, never auto-assigns a strategy. The advisory is
  logged (operator-visible) and folded into `PlanCompileResult.warnings` (structured).
- **New tunable, hash-stable knobs.** `global_settings.freetext_advisory_min_avg_length`
  (default 40.0) and `freetext_advisory_min_distinctness` (default 0.5); a `min_avg_length
  <= 0` sentinel disables the advisory. Both are excluded from `pipeline_config_hash`, and
  the new `ColumnProfile.avg_length` / `max_length` are excluded from `profile_hash`, so
  existing plans and golden hashes are unchanged.

## [0.4.0] - 2026-07-15

### Fixed

- **BREAKING (chunked FK): decimal FK keys are now scale-aware (DE-10).** In the chunked self-masking route, a foreign-key column declared as a bare `decimal`/`numeric` (no scale) can no longer preserve referential integrity, because a decimal's canonical masked bytes depend on its declared scale (`str(1.0)` for `decimal128(2, 1)` and `str(1.00)` for `decimal128(3, 2)` canonicalize differently). Such a declaration now resolves to an unprovable-family sentinel and is rejected fail-closed with `chunked_fk_declared_dtype_mismatch` (or `chunked_fk_child_key_dtype_unprovable` for an un-scaled child key), rather than silently emitting keys that no longer join. Fix: declare the scale on both sides of the FK, e.g. `decimal(10, 2)`. Other masking routes (full-frame, sequential, out-of-core) were unaffected because they join through a real parent-key map instead of re-deriving the child's masked value. (PR #74)
- **Chunked masking: empty-input fail-closed gate.** A zero-chunk source returned before the GA `require_mask_key` gate, so a keyed masking job with no rows and a missing/invalid mask secret produced empty output instead of being rejected at GA. The secret gate now runs before the empty-input short-circuit.
- **Mask secret file: invalid UTF-8 now classified.** A `mask_secret_ref: file:/PATH` pointing at a non-UTF-8 file raised an uncaught `UnicodeDecodeError`; it is now a typed `MaskSecretError(code="bad_secret_ref")` (a usage error, not a crash).

### Security (DE-02: KeyProvider -- keyed masking rekeys off a real secret, fail-closed at GA, 2026-07-14)

Demotes the 8-byte `job_seed` from doubling as the confidentiality key to a
**generation-reproducibility seed only**, and moves the key role for the entire
keyed re-identification surface onto a new `KeyProvider` (opaque >=32-byte secret
-> `HKDF-SHA256` mask root, RFC 5869). Every keyed masking derivation now draws
from a `mask_key` fed at one substituted IKM slot. **No-secret behavior is
byte-identical to before** (`mask_key == job_seed`, 8 bytes), so the golden gate
stays 53/53 with 5/5 fingerprints and `SEED_PROTOCOL_VERSION` is unchanged; a
real secret rekeys the whole surface at once and a rotated `key_version` re-keys
it deterministically.

- **New public API** (`decoy_engine.keyprovider`, re-exported from the package):
  `KeyProvider` Protocol, `SecretKeyProvider` (managed >=32-byte secret),
  `SeedKeyProvider` (no-secret / pre-GA), and the typed gate errors
  `MaskSecretError`, `KeyedStrategyRequiresSecret`, `MissingMaskSecret`,
  `WeakMaskSecret`.
- **Secret source is a reference, never the raw secret.** A new
  `global_settings.mask_secret_ref` resolves two ref kinds -- `env:NAME` and
  `file:/PATH` -- decoding hex OR base64 to raw bytes. The raw secret is never
  serialized into the plan, logged, or stamped into the manifest. The platform
  can also inject bytes directly via `run_pipeline(key_provider=...)`; no cloud
  SDK or tenancy concept is added to the engine.
- **Fail-closed gate keyed on `is_pre_ga()`** (presence + >=32-byte length,
  provenance-blind): pre-GA a keyed plan with no secret falls back to `job_seed`
  (byte-identical); at GA it hard-errors with `KeyedStrategyRequiresSecret`. A
  supplied secret shorter than 32 bytes always raises `WeakMaskSecret`.
- **Rekeyed surface** (`mask_key` in `StrategyContext` + the standalone
  `vault`/`unmask` key params): `fpe`, `hash`, `date_shift`, `shuffle`,
  `bucket_perturb`, deterministic `categorical` / `faker` / composite,
  `text_mask`, `grouped_series`, `windowed_date`, `group_key`, across the pandas,
  polars-native, out-of-core, sequential, and chunked routes, plus the token
  `vault` (Fernet key) and `unmask` (reverse FPE key). `determinism.derive()` and
  `ProviderSpec.seed` now accept an 8-byte (`job_seed`) OR 32-byte (`mask_key`)
  IKM; the 8-byte path is unchanged.
- **`code_set` + `joint_mask` rekeyed off the secret.** Both previously selected
  via a fixed PUBLIC salt (`code_set` `HMAC(decoy.code_set.keyed_access.v1, ...)`;
  `joint_mask` via `ReferenceTable.keyed_row`'s
  `decoy.reference_tables.keyed_access.v1`), so their remap was globally reversible
  independent of any secret. The HMAC key now derives from the run secret
  (`derive(mask_key, namespace, salt)`), so both change under a secret. This is a
  reviewed determinism change (§9): the no-secret output of the two testflight
  golden jobs that use them (`a_healthcare_claims`, `b_retail_m2m`) moved and their
  cross-process fingerprints were regenerated; the other three golden jobs are
  byte-identical.
- **Fail-closed gate hardened.** The gate now checks the RESOLVED key length, not
  just provider presence: an 8-byte `SeedKeyProvider` / empty custom provider is
  rejected at GA (`WeakMaskSecret`/`KeyedStrategyRequiresSecret`). Keyed-strategy
  classification recurses into `nested` children (`nested(strategy=hash)` is
  gated). The gate runs at the execution CHOKE POINT (every adapter, the
  out-of-core runner, the chunked entry) so no public masking entry point can run
  keyed masking off `job_seed` at GA. The token vault's Fernet key must match the
  resolved mask key, and `unmask` runs the same gate (GA requires the secret; an
  unauthenticated fpe reversal under the job_seed fallback reports
  `status="reversed_unverified"`). A `vault: true` column is itself keyed surface
  (it persists reversible plaintext PII), so any vault-bearing plan -- even
  `redact` + `vault: true` -- requires a secret at GA regardless of masking
  strategy or entry point, and the shared vault-writer-key guard
  (`vault.assert_vault_writer_keyed`) fires on both `run_pipeline` and
  `run_mask_pipeline_chunked` so no entry point can encrypt the vault under a key
  that differs from the resolved secret. Secret material is redacted from provider
  `repr` and `mask_secret_ref` errors.
  Fixed the `text_mask.py` "32-byte HMAC key" docstring (the key is 8 or 32 bytes).
- **Migration (pre-GA hard cutover):** any `job_seed`-keyed vault sidecar or
  masked output produced to date is regenerated fresh under a secret at GA. There
  is no dual-read / legacy-key path.

### Security (DE-01 cluster-C: fail-closed FPE -- silent PII-in-the-clear and non-round-trip paths closed, 2026-07-14)

Closes three silent-failure paths in the format-preserving-encryption (`fpe`)
mask strategy that could emit **raw PII in the clear** or produce **undetectable
non-round-trip corruption**. All three now **fail closed** at the source (a typed
`FpeUnencryptableError` / `FpeChecksumError`) so the job dies before any unsafe
output is written. Fixed once in the shared value-level functions
(`transforms/fpe.py`); **both** masking routes -- the full-frame handler
(`_strategies/_fpe.py`) and the out-of-core path (`out_of_core/_mask_group_b.py`)
-- translate the value-level error into the identical
`StrategyError(code="fpe_unencryptable_value" | "fpe_checksum_unsupported")` at
the execution boundary, so a consumer keying on `StrategyError.code` sees the
same fail-closed event regardless of route. `unmask` inherits the same
value-level fail-closed behavior.

- **All-out-of-charset value now fails closed (`FpeUnencryptableError`).** A
  value with zero in-charset characters (e.g. a fully non-ASCII name, or an
  out-of-charset orphan key) was routed to a one-way covering hash whose output
  looked in-charset but could not be inverted, so a column sold as reversible
  silently did not round-trip (verified `'---' -> '092' -> '858'`). There is
  nothing to format-preserving-encrypt, so the engine raises instead of emitting
  a non-invertible value. The covering-hash fallback (fix #42) is removed.
- **`preserve_separators=false` with any out-of-charset character now fails
  closed.** The executed V2 path returned the whole value **unchanged** (a
  silent cleartext no-op with no warning); it now raises `FpeUnencryptableError`.
- **Too-short checksum values now fail closed (`FpeChecksumError`).** `npi < 10`,
  `isbn13 < 13`, and `vin < 17` previously `return`ed the value **unchanged**;
  they now raise rather than leak an unmasked identifier.
- **Corrected product language.** Docstrings/docs that described the construction
  as the "NIST SP 800-38G FF1 key model" now state honestly that it is a
  home-rolled 8-round HMAC-SHA256 Feistel (single-key/varying-tweak model), NOT
  NIST FF1 (`execution/_strategies/_fpe.py`, `unmask.py`, `determinism/_derive.py`,
  `execution/out_of_core/_mask_group_b.py`, `docs/determinism.md`). An audited FF1
  is a documented fast-follow.
- **Checksum length is validated for every scheme, every length.**
  A checksum-mode value (`npi`/`isbn13`/`ean13`/`vin`/
  `gtin`/`luhn`) outside the scheme's valid length now raises `FpeChecksumError`
  ->  `StrategyError(fpe_checksum_unsupported)`. Closes two gaps: a length-0/1
  value used to skip the dispatch guard and permute to itself (bypassing the
  check), and an over-length value used to leak its surplus source character raw
  (separator-preserve) or truncate it (`preserve_separators=false`). NPI/ISBN-13/
  EAN-13/VIN are exact-length; GTIN is 8/12/13/14; Luhn keeps a floor. The
  in-charset reinsertion is now length-guarded (strict zip). Empty strings and
  nulls are PRESERVED (the engine convention: a missing value has no PII and
  nothing to permute, the same no-op nulls get via `na_mask`) -- only a
  NON-empty value of an invalid length fails closed, so nullable checksum
  columns keep working.
- **`unmask` forwards the checksum scheme to the inverse (pre-existing
  since 2026-06-12).** A checksum-mode fpe column previously unmasked with the
  plain inverse (the `checksum` key was not forwarded), returning deterministic
  WRONG plaintext while still reporting `reversed`. The scheme is now forwarded,
  so a valid-checksum source recovers byte-exact; the per-column report carries a
  `checksum=<scheme>` caveat (the check digit is recomputed, not stored, exactly
  like the existing Luhn caveat).
- **Known limitation (documented, not fixed): pre-fix covering-hash artifacts.**
  Masked outputs written before this fix, for an all-out-of-charset value,
  contain an in-charset covering-hash token that `unmask` cannot tell from a real
  ciphertext and will "reverse" to a fabricated value. Detection needs an
  authenticated artifact envelope (folded into the structured-FPE fast-follow);
  pre-GA there are no such artifacts under a compatibility guarantee -- regenerate
  under the fixed engine. See `docs/discussions/2026-07-14-de01-vault-token-for-fpe.md`.
- **New structured `QualityWarning`s (via `ExecutionResult.warnings`, never
  stdout, so masked-output fingerprints are unaffected):**
  - `fpe_sub_minimum_domain` -- values whose in-charset domain
    (`radix ** length`) is below the ~1,000,000 FF1 minimum. No fix is available
    pre-FF1; this axis does not leak cleartext, it records weaker small-domain
    strength.
  - `fpe_partial_plaintext_disclosure` -- **KNOWN LIMITATION, not closed this
    sprint.** A value with in-charset content plus an out-of-charset data-bearing
    format prefix (e.g. `M` in `M000001`) still keeps that prefix in the clear;
    the disclosure is now surfaced structurally. Full coverage needs the
    structured-FPE/FF1 fast-follow with `vault_token` (design recorded in
    `docs/discussions/2026-07-14-de01-vault-token-for-fpe.md`). The declared
    per-field `on_unencryptable` knob is deferred to that sprint (always
    fail-closed `error` today; no single-value config field added).
- **Golden test-flight baseline (§9 reviewed-determinism change):** two jobs'
  fingerprints are **intentionally regenerated** because their output legitimately
  changed under the fix -- `c_hr_selfref` (its all-out-of-charset orphan key
  `EMP-ORPHAN` reverted to the in-charset `emp99999`, which now round-trips) and
  `e_hostile_edge_cases` (its all-CJK `kana_name` values romanized so they
  FPE-permute instead of hitting the removed covering hash). The other three job
  fingerprints (`a_healthcare_claims`, `b_retail_m2m`, `d_longitudinal_visits`)
  are **unchanged**: their partial-prefix ID columns keep the current
  preserve-the-prefix output and only gained a warning. Gate stays 53/53.

### Added (DE-03: fail-closed output projection -- undeclared columns no longer silently emit raw, 2026-07-13)

Closes a silent raw-passthrough defect: a source column with no declared
strategy, or a whole table with an empty/absent `columns:` block, previously
reached masked output **in the clear with no warning** (a PII leak). Output
projection now runs at every emission route before its point of no return, so
only columns the plan declares as legitimate output (a work node, an explicit
`strategy: passthrough`, or -- for generate tables -- their `generate_columns`)
may appear.

- **New setting `global_settings.unconfigured_column_policy: "warn" | "error"`.**
  When unset the default couples to release phase: `warn` while pre-GA (the
  column still passes through but now carries a structured
  `undeclared_output_columns` `QualityWarning`), `error` at GA (a hard
  `ExecutionError` -- fail closed binds automatically at the flip, no manual
  toggle to forget). An explicit setting overrides in both directions.
- **Enforced on all five routes:** full-frame pandas, native polars,
  sequential, out-of-core, and chunked (per-chunk). The isolated/governed
  subprocess path inherits it. Generate-echo tables are exempt by table kind
  and cannot smuggle an undeclared mask column (schema forbids a table
  declaring both `columns` and `generate_columns`).
- **Sibling compile check:** a declared `faker` column with no `provider` now
  fails at compile with `PlanCompileError(faker_requires_provider)` instead of
  being silently dropped.
- Warnings travel the structured `ExecutionResult.warnings` channel only (no
  stdout/stderr contamination). Golden test-flight fingerprints unchanged --
  well-formed configs are unaffected under both the warn and error defaults.

### Fixed (DE-11 residual #1: nested pool_size null crash + deterministic MATCH/SCALE over-rejection, 2026-07-15)

Closes a class of nested-null `pool_size` crashes plus a deterministic
over-rejection surfaced by adversarial re-review of the pool-capacity work.

- **Nested `provider_config: {pool_size: null}` no longer crashes at runtime,
  on any pool-build route.** A validated config dumps an unset `pool_size` as
  an explicit null, which can reach a runtime pool builder through either
  `ColumnSeed.provider_config` or `ProviderSpec.extra`. `dict.get(k, default)`
  only substitutes the default for an ABSENT key, so a key present with value
  `None` returned `None` and `int(None)` raised `TypeError` after the column
  had already passed compile. Both runtime readers -- the faker strategy
  handler (`execution/_strategies/_faker.py`) and the public `PoolAdapter`
  (`generation/pool/_pool_adapter.py`) -- now resolve the size through one
  shared helper (`generation/pool/_runtime_pool_size.resolve_runtime_pool_size`)
  that coalesces both absent-key and explicit-null to the default pool size,
  so no current or future runtime reader can drift (the runtime analog of how
  `plan._pool_size.resolve_pool_size` is the single compile-time source of
  truth). The default constant is unified on one value (10,000).
- **Deterministic `match_source_cardinality` / `scale_source_cardinality`
  columns are no longer wrongly rejected at compile.** The runtime sampler
  (`generation/pool/_sampler.py`) has always bypassed pool-capacity
  requirements entirely for deterministic columns (`derive_index` selects via
  modulo, so it never needs `pool_size >= source distinct`), but
  `check_pool_capacity_pre_flight`'s soft-mode branch did not consult
  `deterministic` and hard-rejected (under `on_pool_exhaustion='fail'`) a
  config the runtime would have accepted -- e.g. 2 source-distinct values
  with `pool_size: 1`. The preflight now skips the capacity check for
  deterministic soft-mode columns, mirroring the runtime bypass exactly.
  Non-deterministic MATCH/SCALE columns are unaffected: the capacity check
  still rejects them under the same conditions as before.

### Fixed (DE-11: pool_size + scale resolved once at compile, no more silent runtime defaults, 2026-07-13)

Closes a HIGH from the 2026-07-12 adversarial review: `pool_size` and `scale`
were validated at compile as top-level `ColumnConfig` fields but then dropped
before runtime, so a job that compiled cleanly silently ran with the
hardcoded defaults (pool 10,000, scale 2.0) instead of its declared values. A
`pool_size: 5` job produced 1,795 distinct values pre-fix; post-fix it
produces at most 5.

- **Resolve-once at compile, typed field.** `pool_size` / `scale` are now
  typed fields on `ColumnSeed` (`plan/_types.py`), resolved a single time at
  the envelope drop site (`plan/_seed_envelope.py`) -- top-level wins,
  `provider_config` is the fallback -- instead of being re-derived (or
  silently dropped) at each runtime consumer.
- **Reject-on-contradiction (fail closed).** Both locations set and
  disagreeing now raises `PlanCompileError(pool_size_location_conflict)` at
  compile; equal values are legal.
- **Round-trips through `plan/_serialize.py`** (omit-when-None, `is not None`
  checks so `0`/`0.0` survive serialization instead of being treated as
  falsy-missing).
- **Runtime consumers read the typed field:** `execution/_strategies/_faker.py`
  and `execution/_chunked.py` (removes the `cfg["pool_size"]` KeyError drift
  site; `scale` now actually reaches `PoolSampler.sample()`). Chunked
  admission is extended to cover top-level-only `pool_size` declarations.
- Golden test-flight baseline unchanged (53/53, fingerprints 5/5 match
  golden) -- this is a config-plumbing correctness fix, not a masking-output
  change, so the pigeonhole regression test proves output changes only where
  a job actually declared a non-default `pool_size`/`scale`.

### Changed (TB-5: OOM auto-router enabled by DEFAULT + byte-based reject contract migration, 2026-07-13)

Flips the OOM-avoidance auto-router to **default-ON** and migrates the
reject-before-read contract from a row-count basis to a byte-vs-budget basis
(OOM-avoidance routing redesign §B3 / §9). This changes DEFAULT engine behavior
(approved): a relationship-bearing pure-mask job now routes on COMPUTED
BYTES vs. the resolved cgroup/slot budget, not fixed row-count thresholds.
Output is unaffected -- every route is byte-output-equivalent by design (golden
test-flight fingerprints unchanged).

- **Four knobs flipped to default-ON, each still forceable OFF for rollback:**
  `run_pipeline`'s `use_byte_estimate_routing` and `use_probe_routing`
  (`_pipeline.py` / `_pipeline_routing.py`) and `run_job_with_governor`'s
  `use_runtime_governor` (`_governor.py`) now default `True`. Per-job process
  ISOLATION was already default-on (`run_pipeline_isolated(isolate=True)`; the
  governor forbids `isolate=False`), so the engine-side `isolated_execution`
  primitive needed no flip -- the platform-side `isolated_execution_enabled`
  gate is a decoy-platform change (see below). Rollback: pass the corresponding
  flag `False` to restore the exact pre-TB-5 behavior.
- **Byte-based reject (contract migration).** For an in-scope job the
  reject-before-read fires when the byte estimate does not confirm full_frame
  fits the budget within margin AND no bounded route applies. The reject CODE
  is unchanged (`fk_full_frame_oom_risk_rejected`) -- only its basis moved from
  row count to bytes -- so the SC5 cross-repo surface keeps the same constant.
  The **irreducible ineligible+too-big reject class is preserved** (a job that
  fits NO route -- e.g. a cyclic FK graph or `fidelity_report`-disqualified
  sequential that also busts the byte budget -- still rejects with a clear
  code). The row-count thresholds (`FULL_FRAME_REJECT_ROWS_DEFAULT` /
  `OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT`) and the row-count reject remain LIVE for
  the rollback path (`use_byte_estimate_routing=False`) and for out-of-scope
  generate+mask FK jobs (byte estimation cannot price generated column widths).
- **Reject/routing tests migrated.** The row-count reject/routing tests are
  pinned to the rollback flag (they still prove the deprecated row-count
  mechanism works); byte-based DEFAULT routing + reject is asserted directly:
  `test_byte_estimate_routing.py` (incl. a new WIDTH-change test -- same rows,
  wider schema, fixed budget -> route flips to a bounded path, §9 acceptance),
  and `test_out_of_core_routing_parity.py` (byte-based out_of_core dispatch +
  full-frame parity, and the byte-over-budget irreducible reject).
- **#74 sequential-basis contract.** TB-5 does NOT wire the live drift/telemetry
  loop (it stays platform-owned; #74 is DEFERRED to that wiring). The standing
  basis contract is added anyway: `_mem_estimate.estimator_basis_bytes` +
  `route_slope` are now the single source of truth for the per-byte BASIS the
  estimator multiplies (`estimate_peak_bytes` derives its prediction from them),
  and for the SEQUENTIAL route that basis is the WORKING SET (two largest tables
  + FK dedup), NOT total raw bytes. The telemetry emission builders
  (`telemetry_record_from_isolated_run` / `_from_governor_trip`) now assert the
  `raw_bytes` they record matches `estimator_basis_bytes` for the run's route --
  REQUIRED for a sequential record -- so a future caller can never silently
  divide `observed_slope` by total raw bytes (which under-states the sequential
  slope, the OOM-unsafe direction).
- **Platform admission (decoy-platform, NOT changed here).** To match this
  default, `api/jobs/admission.py` must size its admission decision off the same
  byte estimate + resolved budget (not row counts), and the platform must enable
  `isolated_execution_enabled` so the engine's default per-job isolation holds
  under `queue_worker`. Until then, engine and platform can disagree on which
  jobs admit; the engine rollback flags are the interim escape hatch.

Frozen-surface note (compatibility-contract §3.4): `run_pipeline` is a public
re-export from `decoy_engine/__init__.py`, so its default values are on the
frozen surface. The change is output-PRESERVING (a memory-routing default, not
an output-affecting one, §4.1) and the engine is pre-GA (`is_pre_ga()` True), so
the surface is not yet binding -- but the PR carries the §9 pre-flight checklist
per the compatibility-contract process. Design:
`docs/plans/2026-07-10-oom-avoidance-routing-redesign.md` §B3/§9;
`docs/plans/2026-07-12-track-b-completion-program.md` TB-5.

### Changed (TB-5 precondition: fixed INTERCEPT term for the OOM estimator, 2026-07-13)

Closes the small-basis under-prediction flagged on TB-4 (issue
#72), a prerequisite for the TB-5 flag flip. TB-4 pinned MEASURED per-route
slopes but modeled **through-origin** (`predicted = basis * slope`), which omits
the fixed baseline RSS (interpreter + pyarrow + DuckDB) and so UNDER-predicts
SMALL-basis jobs -- the OOM-unsafe direction (e.g. `numeric_fk` full_frame @500k
predicted 767 MB vs a real 858 MB peak, -11%). `_mem_estimate.py` now predicts
**`intercept + basis * slope`**:

- **Fixed intercept added, pinned PER ROUTE from the committed TB-4 two-point
  fit** (`intercept = peak - slope*basis`): `K_INTERCEPT_BYTES = 200 MiB` for the
  in-core routes (full_frame, sequential; measured ~197 / ~172 MB) and
  `K_OUT_OF_CORE_INTERCEPT_BYTES = 450 MiB` (measured ~447 MB). out_of_core's
  floor is ~2.3x larger -- it runs DuckDB + a budget-bounded buffer, not just the
  interpreter baseline -- so a single shared intercept would either under-predict
  out_of_core (unsafe) or over-inflate the in-core routes.
- **The slopes are UNCHANGED** (still 4.0 / 1.5 / 4.0; each already exceeds its
  measured two-point slope), so `intercept + basis*slope` is >= the old
  `basis*slope` at every size: it RAISES the small-basis floor without lowering
  any prediction. The `K_*_COLD_START` constants were **renamed to
  `K_FULL_FRAME_SLOPE` / `K_OUT_OF_CORE_SLOPE` / `K_SEQUENTIAL_SLOPE`** (they are
  pure slopes now, not combined intercept+slope multipliers).
- **Acceptance** (`tests/unit/execution/test_mem_calibration.py`): fail-pre /
  pass-post on the canonical point (through-origin 767 < 858; intercept model
  976 >= 858), and predicted >= observed at BOTH the small AND large measured
  points for EVERY route (all 16 TB-4 sweep points), with the slopes still within
  `K_CALIBRATION_ERROR_BAND` above the measured worst-case slope.

Flags stay default-OFF (`use_byte_estimate_routing` default False, unchanged);
this is a values/model change behind the flag-gated estimate path, no live
routing change. Golden test-flight (53/53 + fingerprint 5/5) unchanged -- the
model feeds the routing estimate only, so determinism is unaffected. Design:
`docs/plans/2026-07-10-oom-avoidance-routing-redesign.md` §13.2.

### Fixed (TB-5 precondition: intercept-aware drift detector, 2026-07-13)

Makes the B5 drift detector consistent with the intercept the estimator now
adds (issue #73), a prerequisite for TB-5 wiring the drift loop. After #72 the
estimator predicts `intercept + basis*slope`, but `recalibrate_k`
(`_mem_telemetry.py`) still computed `observed_k = actual_peak_bytes /
raw_bytes` -- a **through-origin point ratio** -- and compared it against
`current_k`, a pure `K_<route>_SLOPE`. Because the estimate now has an
intercept, that point ratio is STRUCTURALLY inflated at small basis
(`numeric_fk` full_frame @500k: 858/191.7 = 4.48 > the 4.0 slope even though the
job FITS the model), so the detector would spuriously fire a raise on every
small job and ratchet the slope upward on nothing.

- **`recalibrate_k` now aggregates an INTERCEPT-REMOVED slope**,
  `MemoryTelemetryRecord.observed_slope = max(0, (actual_peak_bytes - route
  intercept) / raw_bytes)`, and compares that against the pinned slope --
  slope-vs-slope, same units. The subtracted intercept is the SAME per-route
  value the estimator adds, read through a new `route_intercept_bytes`
  accessor in `_mem_estimate.py` so the two can never desync. The
  max-aggregation, floor (`_K_FLOOR_DEFAULT`, already in slope units), and
  asymmetric raise/lower gates are all unchanged and now dimensionally
  consistent. `observed_k` is retained as a diagnostic only.
- **Acceptance** (`tests/unit/execution/test_mem_telemetry.py`): a small-basis
  job that fits `intercept + basis*slope` does NOT trigger a raise (fail-pre:
  its point ratio 4.48 > 4.0 slope would have; pass-post: its intercept-removed
  slope 3.43 < 4.0 does not, and a pool of 50 such jobs never ratchets the
  slope up); a GENUINE slope drift (peak growing faster per byte than the
  pinned slope, intercept-removed, beyond `K_CALIBRATION_ERROR_BAND`) STILL
  triggers a raise -- the detector is not neutered. Route-awareness is pinned
  (out_of_core removes its own larger 450 MiB intercept).

Flags stay default-OFF; the drift loop is unwired/platform-owned, so this is a
values/logic fix behind it -- no default flag flipped, no live routing change.
Golden test-flight (53/53 + fingerprint 5/5) unchanged -- telemetry/drift is off
the determinism path. Design:
`docs/plans/2026-07-10-oom-avoidance-routing-redesign.md` §3.4 / §13.

### Changed (TB-4: calibration + telemetry -- MEASURED k_path constants, 2026-07-13)

The OOM-avoidance estimator's per-route peak-RSS multipliers
(`_mem_estimate.py`) are now **measured**, replacing the unmeasured cold-start
placeholders (design §13). New manual/gated harness `scripts/tb4_calibration.py`
runs each route in a fresh `run_pipeline_isolated` child (Sprint 1a isolation,
so `peak_rss_mb` is that job's own attributable VmHWM) and fits a **two-point
slope** `k = d(peak) / d(basis)` across two row scales per (schema class, route),
cancelling the fixed interpreter/pyarrow/DuckDB intercept. Peak is confirmed
**linear in bytes** (the `basis * k` model's shape holds). Measured max slope
per route drove the re-pin:

- **`K_FULL_FRAME_COLD_START` 3.0 -> 4.0.** Measured max slope 3.45 (numeric FK)
  showed the prior 3.0 UNDER-predicts -- an OOM-unsafe direction. 4.0 covers
  every sampled shape conservatively (+16% over the worst slope).
- **`K_SEQUENTIAL_COLD_START` 1.5 -> 4.0.** Measured max slope 3.28 (numeric FK)
  showed 1.5 badly under-predicts (OOM-unsafe). 4.0 covers it (+22%).
- **`K_OUT_OF_CORE_COLD_START` 2.0 -> 1.5.** Measured max slope 0.95 (< 1.0)
  CONFIRMS out_of_core is budget-bounded (peak grows sub-linearly with raw
  bytes). Tightened from the unmeasured 2.0; the runtime budget + governor
  (TB-1/TB-2/TB-3) remain out_of_core's real bound, not this estimate.
- New `K_CALIBRATION_ERROR_BAND = 0.30` (also `fits`'s default asymmetric
  margin) covers run-to-run variance + unsampled-shape headroom. The
  **recalibration trigger** (drift via B5 telemetry / dependency change / new
  schema class) is documented in the `_mem_estimate.py` module.

Flags stay default-OFF (they flip at TB-5); this changes estimate values only,
not routing behavior, until the byte-estimate routing flag is enabled. Raw
measurements: `docs/plans/2026-07-13-tb4-calibration-results.md`;
acceptance test: `tests/unit/execution/test_mem_calibration.py` (old placeholder
diverges / new fits). Golden test-flight (53/53 + fingerprint 5/5) unchanged --
calibration constants do not affect output determinism.

### Added (TB-3: local cgroup-capped validation of the OOM-avoidance router, 2026-07-13)

The confidence gate before enabling Track B flags (TB-5) and before paying for
GCP (TB-6). Where TB-2 proved reroute-to-completion under the governor's
*in-process* RSS monitor, TB-3 re-proves the same three properties the
routing-redesign's §9 acceptance requires under a **real kernel `memory.max`
cgroup v2 cap** on the devbox (pve2 LXC, 8 GB RAM), with zero VM spend. New
manual/gated harness `scripts/tb3_cgroup_validation.py` runs each engine job
inside a transient `sudo systemd-run` service under a hard cap
(`MemoryMax`/`MemorySwapMax=0`/`OOMPolicy=continue`) and aggregates a JSON
verdict. Measured proofs (scale: 750,000 rows/table, parent -> child FK,
pure-mask; ~726 MB resident; cap 2400 MB): **(1) route-by-bytes width test** --
at 200,000 rows held constant against a 500 MB budget, a narrow schema routes
`full_frame` and a wide schema (more bytes/row) routes `out_of_core`, so the
decision keys off computed bytes-vs-budget, not row count; **(2)
reroute-to-completion under the cap** -- `full_frame` (free peak ~3.2 GB,
observed 3177-3266 MB across 3 runs, ~±90 MB run-to-run variance) is
kernel-OOM-killed under the 2400 MB cap while the governor trips it
(`trip_kind=self_oom`, a real kernel kill) and reroutes to a completed,
FK-consistent `out_of_core` run (peak 746 MB) under that same cap; **(3) path
parity** -- `full_frame` and `out_of_core` outputs are byte-identical (matching
content hashes). Cap enforcement is proven to bite first (a 256 MB allocation
under a 64 MB cap is OOM-killed). Results writeup:
`docs/plans/2026-07-13-tb3-cgroup-validation-results.md`. No default flag
flipped; the governor flag is enabled only within the validation run.

### Added (TB-2: runtime-governor reroute-to-completion proof, 2026-07-13)

The 50M benchmark's governor phase (B6) proved *containment* (a route over
budget gets a clean `SIGKILL` + honest diagnostic, never a wedge) but never
*reroute-to-completion* (nothing rerouted to a route that actually finished).
Root-caused and closed: (1) the foundational cause was TB-1's `#56` (already
fixed on `main` before this entry -- the production out-of-core route was not
actually memory-bounded, so no budget let it complete); (2) B6's benchmark
budget was never recalibrated against that fix and sat below every route's
real need. Measured on this box: with TB-1 landed, the existing reroute
LADDER in `execution/_governor.py` needed no code change -- calibrating a
real budget window for a genuinely out-of-core-eligible job (200,000
rows/table, parent -> child FK, pure-mask hash/redact/truncate strategies)
makes `run_job_with_governor` reroute a genuinely-tripped `full_frame` run
all the way to a completed, FK-consistent `out_of_core` run. New
`tests/perf/test_governor_reroute_completion.py` is the calibrated,
real-subprocess (no mocking) acceptance test: `tripped=true,
route!=full_frame, completed=true, fk_internal_consistency=ok`. Built so it
fails on a governor that only contains (the exact B6 shape) and passes only
on genuine reroute-to-completion -- verified against a deliberately
too-tight budget, which reproduces the B6 "exhausted" outcome the fixed
window must not hit. `execution/_governor.py`'s module docstring gained a
short TB-2 status note pointing at the new test; no behavioral change to the
module. Track B machinery (the runtime governor, byte-estimate/probe
routing) stays flag-gated default-OFF; this sprint does not flip any
default.

### Fixed (TB-2 remediation: 1 HIGH/1 MEDIUM/2 LOW on the reroute-to-completion proof above, 2026-07-13)

The entry directly above shipped `_BUDGET_MB=380` (kill line ~353 MB)
calibrated only against out-of-core's peak; full_frame's own true peak was
never measured (unobservable -- it was always killed first), leaving only
~23 MB of margin above out-of-core with no verified ceiling below. Since the
`perf` marker runs in the default regression gate (`pyproject.toml`) on
shared, perf-noisy `ubuntu-latest` GitHub runners, that thin, one-sided
margin risked cross-env memory drift flipping out-of-core into a governor
kill -- a flaky RED, never a false-green, but still capable of blocking
unrelated PRs. **HIGH, fixed:** measured full_frame's TRUE peak by running it
UNBUDGETED (428.3-465.4 MB over 8 runs, 428.3 MB a rare low tail) and
out-of-core's peak under its forwarded budget across a sweep (317.5-335.8 MB
over 21 runs), then recentered the window at `_BUDGET_MB=415` (kill line
~386.0 MB) -- ~50 MB margin above out-of-core's worst observed peak and
~42 MB below full_frame's worst-case (low-tail) true peak, balanced on both
sides instead of the old one-sided 23 MB. Added a `_skip_if_noisy_host`
fail-safe: if the SAME real run shows
full_frame never tripped, the ladder exhausted, or out-of-core completed
within 40 MB of the kill line, the test `pytest.skip`s with a full
diagnostic instead of asserting -- a noisy host now SKIPS, not flakes RED.
Also added an explicit `final_route == "out_of_core"` assertion, checked
against the requested route explicitly (not merely `!= "full_frame"`) --
though this is a reference-host guarantee, not a universal catch:
`_skip_if_noisy_host` runs BEFORE it and already SKIPs (never fails RED) on
the same conditions this assertion would otherwise catch -- ladder
exhaustion, a sequential fallback, or a completed-but-thin-margin
out-of-core run. On a noisy CI runner those conditions produce a diagnostic
SKIP, fail-safe and never a false pass, not a caught assertion failure; the
strict assertions below the skip-guard are the reference-host guarantee,
backed independently by `test_governor.py`'s `TestRealSubprocessIntegration`
(a real kill+reroute end to end) and the out-of-core route's own memory
sentinel. **MEDIUM,
fixed:** corrected the self-contradictory calibration numbers in both the
test's module docstring and `execution/_governor.py`'s TB-2 status note
(the old "~330-380 MB" out-of-core figure straddled the 353 MB kill line,
and the "~450-460 MB" full_frame figure was an unverified assumption) --
both now cite the measured ranges above and name the reference host
(`devbox`: pve2 LXC, 4 vCPU / 8 GB RAM, Linux 6.17.2-1-pve, Python 3.10.20).
**LOW, fixed:** `_assert_fk_internal_consistency` now also asserts every
masked `parent.id` differs from its pre-mask source value, so an
identity/no-op copy (which would still satisfy the pre-existing
`child_pids == parent_ids` check) can no longer pass as proof that masking
ran. **LOW, no action:** a `governor_kill` trip proves the supervisor issued
a `SIGKILL`, not delivery -- immaterial here since the rung always waits on
the child, documented with a comment rather than a behavior change. No
`_governor.py` logic changed; docstring/calibration only.

### Fixed (DE-10 reland: two BLOCKER silent-FK-corruption regressions in the rework below, 2026-07-13)

DE-10's rework (the entry immediately below) merged, then was REVERTED the same day when a corrected check found it had introduced two NEW silent-corruption paths of its own -- worse than the HIGH it closed, because both fire on the mainline routes rather than an edge-case magnitude. This entry documents the reland: the rework's actual fixes are intact (see below), plus these two BLOCKERs and four smaller findings, fixed here.

**BLOCKER 1 -- pandas label-aligned FK assignment (`_fk_keys.py::to_pandas_fk_safe`)**: the rework's ingestion fix did `df = table.to_pandas(); df[col] = table.column(col).to_pandas(types_mapper=...)`. `df` carries whatever pandas index the Arrow table's pandas metadata restores (e.g. a real parquet file's original row labels); the replacement `Series` always gets a fresh default `RangeIndex`. `df[col] = series` aligns by LABEL, not position -- for any table whose index was not already `[0, 1, 2, ...]` (a duplicate, shuffled, or otherwise non-default index -- the default for a pandas-written parquet file, since `preserve_index` defaults to True) this silently NULLED, SWAPPED, or DUPLICATED FK/PK values on the mainline full_frame + sequential routes, reproduced with `t = pa.Table.from_pandas(pd.DataFrame({"k": [1, 2]}, index=[10, 20])); to_pandas_fk_safe(t, {"k"})["k"].tolist() == [<NA>, <NA>]`. Fixed by assigning the pandas `ExtensionArray` (`series.array`, which carries no index and so is always positional) instead of the `Series` itself.

**BLOCKER 2 -- chunked passthrough guard protected child keys only, not parent keys (`_chunked_fk.py::fk_passthrough_columns_for_table`)**: collected only `relationships[].children[]` columns, so a chunked-route table playing the PARENT role in a relationship (still processed through the same unprotected `table.to_pandas()` ingestion as any other chunked table) had its `passthrough` key column completely unguarded -- reproduced as `input [1, None, 9007199254740993] -> output [1.0, None, 9007199254740992.0]`. The rework's CHANGELOG entry below claiming this gap was "now CLOSED" was FALSE for the parent side; only the child side was ever closed. Fixed by making the column collector symmetric with `_fk_keys.fk_columns_for_table` (parent AND child columns), consistent with how the full-frame/sequential ingestion guard already protects both.

**MEDIUM -- all-null resolved FK child column always retyped to `Int64`** (`_pandas_adapter.py::_resolve_fk_node`): an all-null resolved FK write-back column (every row null/cascaded) has no integer value to lose precision on, so forcing it through `fk_nullable_int_array`'s `Int64` default retyped a null-bearing string/uint32/etc. source column to `Int64` in the output for no correctness reason. Now preserves the column's own pre-resolution dtype for the all-null case (falling back to `Int64` only if that dtype cannot itself hold an all-null column).

**MEDIUM -- chunked passthrough guard over-rejected a native-Polars run** (`_chunked.py::run_mask_pipeline_chunked`): the guard ran unconditionally regardless of `adapter`, but a `PolarsExecutionAdapter` running a table fully polars-native (verified in-tree: `execution/polars/_polars_adapter.py`, reachable via `run_mask_pipeline_chunked(..., adapter=PolarsExecutionAdapter())`) never touches pandas and preserves nullable `int64` losslessly -- a false-positive fail-closed reject. New `_chunked_adapter_gate.chunked_adapter_touches_pandas_ingestion()` (extracted from `_chunked_fk.py` to stay under the module-size cap) gates the guard: always on for the pandas adapter (default), on for a Polars adapter that will itself fall back to the pandas oracle for this table's declared strategies (mirrors `PolarsExecutionAdapter._is_fully_polars_native`), off only when the table is provably fully polars-native.

**MEDIUM -- chunked FK dtype gate unreachable through the validated config API**: `config/_tables.py::ColumnConfig` declared `extra="forbid"` with no `dtype` field, so `_chunked_fk.gate_fk_child_edges`'s condition (f) dtype-family check (which reads `col_entry.get("dtype")`) could only ever be exercised by a hand-built raw dict bypassing Pydantic validation -- exactly what its own unit tests did. `PipelineConfig.model_validate(...).model_dump()`, the production path per `run_mask_pipeline_chunked`'s own docstring, rejected any config that set `dtype` (`extra_forbidden`) and hit the "unprovable" rejection unconditionally on any that omitted it. Fixed by declaring `dtype: str | None = None` on `ColumnConfig`, making the gate (and its documented `dtype`-driven admission path) reachable in production, not just in tests.

**LOW -- out-of-core `mask_child_fk` leaked an uncoded `OverflowError`** (`out_of_core/_join.py::_append_output_batch`): a matched `uint64` value in `[2**63, 2**64)` sharing a result batch with a signed-range value makes `pa.array()`'s inference raise a raw `OverflowError` rather than `ArrowInvalid`; the existing `except` clause only caught the latter. Added `OverflowError` to the same coded-rejection wrap.

**LOW -- `lossless_fk_int_values`'s `pd.isna` call was not defensive against a compound value**: made defensive (falls through to the "not int-pure" bucket instead of crashing) even though no reachable scalar FK key component hits this path today.

**Golden gate**: `scripts/test_flight.py` -- see verification section of this reland's PR/commit for the pass count and fingerprint status.

New/extended tests: `tests/unit/execution/test_de10_fk_lossless_typing.py` and `tests/unit/execution/test_de10_chunked_fk_passthrough.py` gained real, metadata-carrying (non-default-index) fixtures reproducing both BLOCKERs pre-fix and proving them fixed post-fix, plus the MEDIUM/LOW coverage above.

### Fixed (DE-10 rework: route-dependent silent FK key corruption, HIGH, 2026-07-13)

An FK integer key beyond `2**53` was silently ROUNDED on the pandas-backed routes (full-frame, sequential, chunked) while the out-of-core route already failed closed on the same shape -- the execution route changed the correctness of key data, and this divergence had been recorded as an accepted, deliberately-out-of-scope gap (`tests/parity/SEMANTIC_DIFFERENCES.md`, "Pandas FK oracle is NOT authoritative for an int key past float precision", SC2 CF3). A 100M-row FK job (where large surrogate keys live) could silently corrupt referential integrity on one route but not another.

**Root cause**: pandas has no lossless numpy representation for an integer column containing a null. Two sites fell back to float64 (NaN for the null), which cannot exactly hold an integer beyond `2**53`: (1) ingestion -- `pa.Table.to_pandas()` on an Arrow int64+null column (`_pandas_adapter.py::run`, `_sequential.py::run_sequential`); (2) FK write-back -- a raw Python-list column assignment mixing `None` with resolved integer keys (`_pandas_adapter.py::_resolve_fk_node`). The out-of-core route never touches pandas for its relational data (Arrow arrays ride through as-is), so it does not have this failure mode by construction, and already rejected the one shape it truly cannot resolve (`ExecutionError(code="out_of_core_fk_key_dtype_unsupported")`).

**Fix**: one shared lossless-typing contract in `src/decoy_engine/execution/_fk_keys.py` (already the single module both the pandas and out-of-core routes import for FK key semantics), called by every pandas-backed route:
- `to_pandas_fk_safe()` + `fk_columns_for_table()`: at ingestion, every relationship-edge parent/child key column routes through pyarrow's `types_mapper` hook instead of the float64-on-null default -- mapped to EACH Arrow integer type's OWN same-width, same-signedness nullable pandas dtype (`int8`->`Int8`, ..., `uint64`->`UInt64`), not a single blanket signed `Int64`. A blanket `Int64` cast (the initial cut of this fix, caught in re-review) has two failure modes of its own: it silently WIDENS a narrower key (e.g. an `int32` auto-increment PK) to `int64` in the output, a schema change; and it cannot hold an unsigned key in `[2**63, 2**64)` (unsigned snowflake/bigserial IDs) at all, raising an uncoded `pyarrow.lib.ArrowInvalid` -- a route-dependent crash divergence of the exact kind this contract exists to close. The per-type mapper preserves width and the full unsigned range; a genuine cast failure now re-raises as the shared `FK_KEY_DTYPE_UNSUPPORTED_CODE` instead of an uncoded pyarrow exception. Every non-FK column is unaffected -- this is a targeted fix for FK referential-integrity data, not a blanket dtype policy change.
- `lossless_fk_int_values()` + `fk_nullable_int_array()`: at FK write-back, classifies a resolved output column by each value's own type (matching the out-of-core route's matched/orphan split, not `fk_key_value`'s join-key folding), then builds a nullable `Int64` array (the prior, unchanged default) or `UInt64` when a value exceeds `Int64`'s range (so a preserved unsigned key >= `2**63` round-trips instead of raising an uncoded `OverflowError`), or raises the SAME `FK_KEY_DTYPE_UNSUPPORTED_CODE` the out-of-core route already raises for a genuinely unresolvable shape (a literal float value sharing a column with an integer beyond `2**53`, or a value outside even `UInt64`'s range). Write-back does not attempt to reproduce a narrower width than `Int64`/`UInt64`: it is rebuilding a RESOLVED (masked/remapped/preserved) value, which has no single "original width" to reproduce the way ingestion reproduces the source column's own Arrow type.
- `out_of_core/_join.py` and `out_of_core/_batch_join.py` now import that same `FK_KEY_DTYPE_UNSUPPORTED_CODE` constant instead of a duplicated string literal, so "the same typed error" is enforced by construction, not convention.

**MEDIUM #4 (chunked/self-masking `passthrough` FK gap), now CLOSED** *(CORRECTION, 2026-07-13 reland: this was false -- "now CLOSED" only ever covered the CHILD side; the PARENT side was a live BLOCKER until the reland entry above. Left verbatim below as the historical record of what this commit believed at the time; see the reland entry above for the actual fix.)*: `run_mask_pipeline_chunked` reuses `PandasExecutionAdapter.run()` per chunk with an intentionally EMPTY `RelationshipGraph` (self-masking has no parent-map join), so `to_pandas_fk_safe`'s ingestion protection -- keyed off that runtime graph -- covers NOTHING on this route. This is silent-rounding-safe for every OTHER chunk-safe strategy (hash, fpe, redact, truncate, text_redact, date_shift, bucketize) because they all re-DERIVE their output value from the source rather than preserving it (contrary to this changelog entry's earlier draft, which incorrectly stated this as the reason the gap was out of scope) -- but `passthrough` IS chunk-safe-admitted and DOES preserve the raw key verbatim, so a null-bearing `passthrough` FK column carrying a value beyond `2**53` was reachable by the same silent-rounding bug this HIGH otherwise closes. Closed with a targeted runtime guard, `_chunked_fk.fk_passthrough_columns_for_table()` + `reject_lossy_chunked_fk_passthrough()`: rejects (same coded error) only when a chunked-admitted `passthrough` FK column is null-bearing AND actually carries a value beyond `2**53` -- not a blanket null-bearing-int reject, which would also catch legitimate small-int passthrough jobs.

**Golden gate**: `scripts/test_flight.py` 53/53 pass; fingerprints unchanged, 5/5. No existing FK/parity fixture carries a key beyond `2**53`, so the fingerprint corpus is unaffected either way. With the per-type mapper, output WIDTH is now preserved for a narrow-int FK key (previously widened to `int64` under the initial blanket-`Int64` cut) -- so this fix does not change an existing job's output bytes for a *reason stronger* than "no fixture is large enough to notice": a job whose FK key was already `int64` (or non-FK-typed) is genuinely byte-identical, and a narrow-int-FK job is now also unaffected (it would NOT have been, under the initial blanket-cast cut this replaces).

New tests: `tests/unit/execution/test_de10_fk_lossless_typing.py` (parametrized across full_frame/sequential/out_of_core: exact survival beside a null, route parity, and the fail-closed mix all raise the identical code; plus new cases for an unsigned key >= `2**63` beside a null -- pinning that the pre-fix blanket-`Int64` cast crashed UNCODED on the pandas routes -- and a narrow `int32` key column, pinning that it widened to `int64` pre-fix and stays `int32` post-fix) and `tests/unit/execution/test_de10_chunked_fk_passthrough.py` (the chunked `passthrough` gap: raises the coded error post-fix instead of silently rounding). Updated `tests/parity/test_out_of_core_fk_parity.py::test_matched_float_and_int_orphan_beyond_precision_fails_closed` to assert the pandas oracle now raises the same code instead of silently rounding (was previously pinning the bug this fix closes).

### Added (TB-1 out-of-core input/output streaming, 2026-07-12)

Production out-of-core path now streams input and output, closing the 2x memory overhead gap measured in the adversarial review (DE-09 and DE-15). The isolated worker (child process) wraps source paths as `LazySource` handles for relationship-bearing jobs, bypassing eager materialization before route admission (finding #56 input residency gap). The route handler passes `ParquetTransactionalSink` (all-or-nothing Parquet write, committed via atomic directory rename) to `run_pipeline` on every route; sequential/out_of_core routes stream bounded batches through it; full_frame never touches it. **Output is byte-for-byte identical: golden-gate fingerprints 5/5 match baseline.** Single-table (non-relationship) input residency remains unbounded and is a documented roadmap follow-up (`docs/relationships-memory-scaling.md` section 2, Option 1 scope).

### Fixed (SC7b lazy-path route admission with bounded OOM prevention, 2026-07-09)

SC7a made profiling itself bounded by reading only cheap metadata + a sample, but the SC2 size gates (`out_of_core_threshold_rows`, `full_frame_reject_rows`) remained blind on the lazy-path input shape (`sources={}`, `source_loader` set), where `largest_mask_table_rows()` returned None and never fired the reject-before-read or out-of-core reroute that protect bounded-memory jobs. This commit wires the bounded `TableProfile.row_count` into the route-admission decision so lazy-path FK jobs get the same OOM-prevention gates as resident-path jobs.

**New `largest_mask_table_rows_from_profile()` helper** (`src/decoy_engine/execution/_pipeline_routing_signals.py`): recovers row count from SC7a's `TableProfile.row_count` when resident sources are not available. Reconciles per-table (not a single scalar max): each mask table sources its row-count from the resident `caller_sources[name].num_rows` if resident, else its profile `row_count` (with that table's `row_count_exact` flag). The largest-table signal is the max across tables. This per-table reconciliation closes the H1 correctness gap in mixed partial-residency shapes (small resident parent + large lazy child via `source_loader`), where the old rule would let the huge lazy table hide behind the tiny resident one and re-open the F2 OOM hole.

**Per-table size-signal routing**: `out_of_core_routing_signals` now returns a 4-tuple including `largest_table_rows_exact` (bool). In `decide_execution_route`, an ESTIMATED (CSV) table at/above `full_frame_reject_rows` raises the distinct `fk_full_frame_oom_risk_rejected_estimated` code with the message "convert to Parquet or set execution_mode", guiding operators toward an exact count. An estimated OOC-eligible table still reroutes to streaming with a warning. Exact Parquet/fixed_width counts route with the unqualified `fk_full_frame_oom_risk_rejected` code.

**Resident vs. profile count reconciliation**: for a RESIDENT table whose exact profile count disagrees with its resident row count, the build emits a `RuntimeWarning` naming the table and routes on the resident count (authoritative for that run, since callers may legitimately pass pre-filtered/transformed resident sources). No hard assert (a supported shape, not a bug).

**Instrumentation**: the decision + reason land in `ExecutionResult.quality_metrics["execution"]` as before (SC2's telemetry unchanged in surface).

**New module**: extracted the size and admission signal helpers into `src/decoy_engine/execution/_pipeline_routing_signals.py` (re-exported from `_pipeline_routing`) to hold the 600-LOC orchestration cap.

**Note: SC7b makes lazy-path jobs get the same reject-before-read gate as resident-path, but `run_pipeline()` is not yet provably bounded-memory end-to-end.** SC7c (end-to-end memory-cap proof via the public `run_pipeline()` surface) has not landed. Profiling touches only cheap metadata and a bounded sample on the lazy path now, and route admission fires before `source_loader` is called, but the overall memory profile of `run_pipeline` awaits SC7c's sentinel proofs.

### Fixed (SC7a consultant-findings remediation, 2026-07-09)

External architecture review (`docs/engine-consultant-findings-2026-07-09.md`, committed at commit `02b18cc` on `main`) identified nine findings (F1-F9). This commit addresses F8 and F4; F1/F2 are the subject of ongoing design work; F3/F5-F9 are logged as backlog.

**F8: Stale mypy overrides for removed V1 modules.** The S9.5 V1 bulk-delete commit removed `src/decoy_engine/graph` and thirteen other V1 modules (`connectors`, `generators`, `internal`, `masker`, `plan`, `transforms` subtrees), but `pyproject.toml`'s `[[tool.mypy.overrides]]` accumulated 21 dangling entries for these removed modules. Dangling overrides resolve silently under mypy, so the allowlist appeared to provide live strict coverage when it was dead config. Every removed entry was spot-checked via `git log --diff-filter=D` to confirm the module's deletion before removal from `pyproject.toml`. New sentry test `tests/sentry/test_mypy_override_targets.py` parses `pyproject.toml` and fails CI if any override module does not resolve to a real file on disk, preventing recurrence.

**F4: Public stub exports lack a GA-phase gate.** `SchemaInspector` (raises `NotImplementedError`) and `LicenseVerifier` (hardcoded free-tier dict) are exported from `decoy_engine.__all__` as intentional pre-GA stubs, but nothing prevented `RELEASE_PHASE` from flipping to `"ga"` while these remained top-level public, which would ship silently-fake behavior at launch. New sentry test `tests/sentry/test_ga_stub_exports.py` directly re-derives each stub's exact current fake behavior (`SchemaInspector() -> NotImplementedError`, `LicenseVerifier.verify() -> {tier: free, features: [], expires_at: None}`) and asserts both behaviors are gone once `is_pre_ga()` flips to False (a correction to an earlier dict-driven version requires the test to check actual runtime behavior, not a configuration dict that could be emptied without fixing anything).

**F1/F2: Bounded-memory profiling design approved, build pending.** `run_pipeline()` profiles sources before making the execution route decision, so a large job can OOM during profiling before reaching the bounded-memory out-of-core route. Design doc `docs/plans/2026-07-09-consultant-f1-f2-bounded-profiling.md` proposes introducing lazy profiling abstractions and rejecting large jobs before eager source reads. GATE-F approval is in place; build (SC7a/b/c) is separate work on a different track.

### Added (SC7a bounded-profiling core, 2026-07-09)

Consultant-2026-07-09 F1 identifies a critical gap: `run_pipeline()` eagerly materializes every declared source into a full pandas DataFrame during profiling before the execution route (full-frame, sequential, or out-of-core) is even decided, so a large job can OOM during profiling *before* reaching the bounded-memory routes the SC0-SC6 program built. This commit makes profiling itself bounded-memory (SC7a of a 3-sprint program; SC7b wires the profile's row-count into route admission, SC7c validates end-to-end `run_pipeline()` boundedness).

**New `ProfileSource` protocol** (`src/decoy_engine/profile/_readers.py`): separates the three things profiling needs from the full-frame load they are entangled in today. Four methods: `row_count()` (returns exact count for Parquet/fixed_width via cheap metadata, flags CSV estimates), `schema()` (footer/header read), `sample_frame(n)` (bounded read of up to n rows), `to_frame()` (full eager read for small-job opt-out). Implementations:

- **File/Parquet:** `row_count()` via `pyarrow.parquet.read_metadata().num_rows` (footer only, exact), `schema()` via footer, `sample_frame(n)` via `ParquetFile.iter_batches` (bounded batch streaming).
- **File/fixed_width:** `row_count()` via `filesize // record_length` from the declared layout (O(1), exact), `schema()` from `FixedWidthLayout`, `sample_frame(n)` via layout-based byte slicing.
- **File/CSV:** `row_count()` via `stat().st_size // mean_row_bytes` (O(1) byte estimate, flagged non-exact), `schema()` from header + sampled dtypes, `sample_frame(n)` via `pd.read_csv(nrows=n)`.
- **S3/GCS equivalents:** Parquet footer and row groups fetched via ranged byte reads (never whole-object download); CSV estimates via `head_object`/`blob.size`.

`LazySource` (previously internal to the out-of-core runner) is **promoted** to the shared profile location as the Parquet-file `ProfileSource` implementation. The out-of-core runner now imports from the new home (`src/decoy_engine/profile/_readers.py`), eliminating duplication risk between the two lazy readers.

**`profile_source()` now defaults to bounded residency.** New kwarg `residency="bounded"` (default): for each descriptor, build its `ProfileSource`, read `row_count()` (cheap) and `schema()`, then feed `sample_frame(sample_rows=10_000)` (bounded, default 10k-row sample) to `walk_dataframe`. The `TableProfile.row_count` is set from `row_count().value` (the *true total*, exact or estimated per source type), not `len(sample_frame)`; `distinct_count` and `null_count` remain sample-derived, so the quality profile is unchanged in *meaning* from the existing sampled default. The new additive `TableProfile.row_count_exact: bool` field (excluded from `profile_hash` since it is provenance, not data shape) lets downstream code tell an exact Parquet/fixed_width count from a CSV estimate.

`residency="full"` (explicit opt-out) preserves the historical path (`to_frame()` per source) for callers that need whole-column statistics on a source small enough to hold. `sample_rows=None` + `residency="bounded"` (a contradictory request) degrades to a bounded scan with a `UserWarning` (`warnings.warn`, the same mechanism `profile_source` already uses for its seed warning) rather than OOMing on a large source.

**Profiling no longer eagerly materializes large sources.** Parquet profiling of a 50M-row source (the current benchmark target) now reads only the footer + a 10k-row batch sample, never calls `pd.read_parquet` on the whole file, and stays bounded-memory. A monkeypatch test (`tests/unit/profile/test_bounded_profiling.py`) proves Parquet paths never call full-frame reads on the profiling path.

**`out_of_core/_source.py` is now a pure re-export shim.** The module re-exports `LazySource` from the new shared home; the out-of-core execution path is **entirely unmodified** (verified: this is the same code path the live 50M-row GCP benchmark validation run exercises, and it is untouched).

**Note: SC7a makes profiling bounded, not `run_pipeline()` end-to-end.** SC7b (wiring the profile's row-count into the route-admission decision) and SC7c (end-to-end `run_pipeline()` memory-cap proof) have not landed. The "reject before read" gate (`fk_full_frame_oom_risk_rejected`) still fires after profiling completes; once SC7b lands, it will fire after profiling touches only cheap metadata and a bounded sample. `run_pipeline()` is not yet provably bounded-memory on the whole stack.

### Added (SC4 Group (c) out-of-core strategies, 2026-07-09)

Out-of-core FK route now admits Group (c) payload strategies with proven byte-parity:
- **`text_mask`** unconditionally (per-value HMAC-SHA256 keyed span masking, RFC 2104).
- **`code_set`** conditionally (mask mode only, without `chapter_preserve`; gen mode threads a global row index the streaming kernel lacks).
- **`bucket_perturb`** conditionally (explicit `date_format` only; whole-column format auto-detection does not chunk).

Four Group (c) strategies are documented fail-closed routing MISSes: `geo_generalize` (thresholds on whole-dataset k-anonymity counts), `formula` and `derived` (output type not analytically determinable from plan), `nested` (requires full pandas child-strategy dispatch per batch, an architectural port beyond dispatch-widening).

All ported strategies reuse the SAME primitive as the full-frame oracle handlers (HMAC-SHA256 span masking for `text_mask`, HMAC-SHA256-keyed modular selection for `code_set`, HKDF-SHA256 keyed offset for `bucket_perturb`), so output is byte-identical, not merely similar. Byte-parity verified against full-frame oracle across all supported config shapes. New module: `src/decoy_engine/execution/out_of_core/_mask_group_c.py` (split out of `_mask.py` to hold the ~600 LOC orchestration cap).

**Bug fix: Fixed stale `SUPPORTED_STRATEGIES` public export.** The constant (re-exported as `OUT_OF_CORE_SUPPORTED_STRATEGIES` at `decoy_engine.execution`) was hardcoded to the narrow FK-parent-key set (`_INITIAL_SUPPORTED_STRATEGIES`) and never widened as SC3/SC4 landed, silently understating what's admitted to decoy-platform's cross-repo query surface. Now correctly tracks `_SUPPORTED_WORK_STRATEGIES` (the full payload-admitted set) with corrected docstrings distinguishing it from the separately-gated parent-key surface at `_check_edge`. This fix closes the SC4 remediation commit.

### Added (SC3 Group (b) out-of-core strategies, 2026-07-09)

Out-of-core FK route now admits Group (b) payload strategies with proven byte-parity: `fpe`, `text_redact`, and `categorical` (deterministic mode only). Three strategies are documented fail-closed routing MISSes: `faker` (needs registry-backed value pool + cross-batch pool cache), `bucketize` and `date_shift` (record per-value format errors that full-frame quarantines via D8 but the out-of-core route has no row-error/quarantine channel).

Each ported strategy reuses the exact primitive the full-frame handler cites (HMAC-SHA256 permutation for `fpe`, PII detectors + `_splice` for `text_redact`, deterministic category pool sampling for `categorical`), ensuring byte-identical output. New module: `src/decoy_engine/execution/out_of_core/_mask_group_b.py` (split from `_mask.py` for orchestration cap compliance).

Scope: Group (b) strategies admitted for masked (payload) columns only; FK parent-key surface remains `hash/redact/truncate/passthrough`. Tests: new parity and routing suites (`test_out_of_core_group_b_parity.py`, `test_out_of_core_group_b_routing.py`). Carry-forward resolved: M1 (lazy-source loader, fully tested).

### Changed (S3 engine-efficiencies x S2 routing reconciliation, 2026-07-06)

Landed `feat/engine-efficiencies` (P0-P5 below) onto the integration branch
alongside the already-merged S2 FK-sequential routing. The two routing
layers compose in a fixed order inside `run_pipeline`, now split into
`execution/_pipeline_routing.py` to hold the 600-LOC orchestration cap:
S2's relationship routing (sequential vs. full_frame) decides first; S3's
auto-chunk routing (chunked vs. full_frame) only applies on jobs that did
not take the sequential early return, and independently excludes any
relationship-bearing job via the planner's own FK-edge gate, so the two
layers never overlap. Two silent-knob-ignoring gaps were closed as part of
the reconciliation: (1) an explicit non-`"pandas"` `substrate` (or
`DECOY_SUBSTRATE=polars`) now disqualifies sequential eligibility,
falling through to full_frame so `select_execution_adapter` is what
actually honors the request (previously the sequential path silently
always ran pandas regardless of a caller's `substrate="polars"` ask); (2)
`fpe_chunk_count` is now threaded into the sequential route's
`PandasExecutionAdapter` (previously silently reverted to its class
default). `explain_plan=True` also now surfaces a classification on the
sequential route (previously it silently stamped nothing for exactly the
relationship-route-deferred jobs where that surface is most informative).

### Changed (S2 FK-sequential default routing in run_pipeline, 2026-07-05)

`run_pipeline` now routes relationship-bearing pure-mask jobs (those with
`relationships`, no `generate_columns`, no validators/fidelity_report/vault_writer)
through the bounded-memory `run_sequential` path by default. Non-FK and mixed
generate+mask jobs take the full-frame path unchanged. Output is byte-identical;
the only difference is peak memory.

- **Default routing: `execution_mode="auto"`** (new kwarg in `run_pipeline`).
  Eligible pure-mask FK jobs route to `run_sequential` + `ParquetTransactionalSink`;
  all others route to full-frame. Disqualifiers are captured in telemetry as a
  stable `route_reason` token: `no_relationships`, `generate_plus_mask`,
  `validators_present`, `fidelity_report_requested`, `vault_writer_requested`.
  When `validators` or `fidelity_report` are present, the job takes full-frame and
  skips `run_sequential` entirely, since the sequential path cannot satisfy the
  post-mask compute requirements (all outputs must be resident at once). This
  exclusion also keeps the sequential path's row-error enforcement (Part 2 below)
  as the sole owner, with no double-processing.

- **Explicit overrides.** `execution_mode="full_frame"` forces full-frame regardless
  of eligibility. `execution_mode="sequential"` forces sequential and raises
  `ConfigError` (with the `route_reason` as context) if the job is not eligible,
  or if the FK table graph has a mutual cross-table cycle that cannot be ordered
  (see Fixed section below).

- **Transparent parameters.** `sink` and `source_loader` kwargs are passed through
  to `run_sequential` when the sequential route is taken. The default (neither
  supplied) routes to sequential-in-memory with byte-identical output; no existing
  caller breaks. The empty-outputs streamed path is only reachable when a `sink`
  is explicitly supplied.

- **Honest memory telemetry.** A new `quality_metrics["execution"]` dict records:
  `execution_mode` ("sequential" or "full_frame"), `route_reason` (the disqualifier
  or override used), `eviction` (per-table vs none), `outputs_streamed` (true only
  when a sink was provided), and `loaded_fully_in_memory` (false only when a lazy
  `source_loader` was supplied and no resident `sources` dict was provided).

### Added (S2 row-error draining on run_sequential, 2026-07-05)

`run_sequential` closes the S1 MEDIUM-2 precondition: it now drains strategy
errors (`format_error`, `mask_error`) from each masked table and
enforces the same fail-loud/quarantine rule as `run_pipeline` on the full-frame
path. This guarantees that the bounded-memory path (which is now the default for
eligible FK jobs, see Changed section above) delivers the same safety as full-frame.

- **Per-node drain, per-table fail-loud.** Row errors are drained and folded into
  a per-table index immediately after each node dispatch (inside the table's
  mask-node loop). This is critical for self-referential FK handling (see Fixed
  section below): a child node that references the same table must see the parent
  node's errors before it resolves the FK, which happens in the very next loop
  iteration. The fail-loud classification stays per-table (after all nodes of that
  table have dispatched), so any uncovered error raises `RowErrorsFailedError`
  before the table is written to the sink or evicted. A failing table therefore
  never publishes a leaked value; the exception propagates to `abort()` if using
  a transactional sink.

- **Quarantine-aware FK resolution (EXCLUDE-then-CASCADE).** A parent-key row that
  produced a `format_error` or `mask_error` must never leak its raw key value
  through a child FK, even though FK resolution reads from the full pre-filter
  parent frame. Row-errored parent-key rows are excluded from the parent key-map
  via a per-table error index (`key_error_rows`), and child rows that reference an
  excluded key are automatically cascade-quarantined (marked with a synthetic
  `RowError` on their own table's subsequent dispatch). Cascaded child errors
  drain and classify on the child table's own per-table drain, so they follow the
  same fail-loud/quarantine rule without separate code. This holds across
  self-referential, multi-hop, and composite-key chains.

- **Single quarantine JSONL write.** Unlike full-frame (which can write the JSONL
  incrementally), the sequential path writes one JSONL after every table has
  dispatched, avoiding truncation (`"w"` mode) and clobbering earlier tables'
  entries. The quarantine JSONL is durable only on a successful run (no uncovered
  errors); a fail-loud run publishes nothing.

- **Optional quarantine routing via `quarantine_config` kwarg** (default None).
  When `run_sequential(..., quarantine_config=...)` is supplied, covered rows
  (those whose `trigger` matches an enabled quarantine trigger) are filtered
  from that table's Arrow output before write and written to the quarantine JSONL.
  Uncovered rows raise `RowErrorsFailedError` before the write.

- **`ExecutionResult.row_errors` and `quality_metrics["row_errors"]`** now carry
  drained records on the sequential path (same surface as full-frame). No row-error
  records are silently dropped.

### Added (S4 fixed-width file format support, 2026-07-06)

Fixed-width file parsing is now a first-class `v2.FileSource.format`, alongside
`"csv"` and `"parquet"`. Records are sliced by `(start, width)` column-spec with
full control over padding and casting, fail-closed and PII-safe (see below).

- **Format identifier: `format="fixed_width"`** in `FileSource`.

- **Column-spec via `FixedWidthLayout`** (`config._fixed_width.py`). Each column declares:
  `name`, 0-based `start` byte offset, `width` in bytes, `type` (str/int/float), `pad`
  character, and `align` (left/right). Record width is the maximum `start + width` across
  all columns. Over-long records are tolerated (trailing bytes ignored); under-length
  records raise `FixedWidthParseError` (row-width mismatch).

- **PII-safe error reporting.** No cell values appear in exceptions or tracebacks,
  even on bad casts. `FixedWidthParseError` messages disclose only the file path,
  1-based line number, column name, and the caster's type name. The caught
  `ValueError`/`TypeError` (which embeds the raw value) is not chained as
  `__cause__` or `__context__`, and the exception's context chain is explicitly
  cleared, so raw values are never surfaced via `logging.exception` or inspection.

- **Zero-padded numeric handling.** An int/float column that strips to an empty
  string is retried against the raw (unstripped) slice, so a genuine zero-padded
  numeric (e.g., `pad="0"`, `align="right"`, raw `"0000"`) parses to `0` rather
  than failing. An honestly-blank numeric field (pure whitespace or pad characters
  with no digits) still raises a cast error. Whitespace is never silently coerced
  to zero.

- **Parser: `profile._fixed_width_reader.read_fixed_width`** Parses a file into a
  pandas DataFrame per layout spec. Blank lines (zero characters after newline strip)
  are skipped. All other non-blank lines must meet the record width or raise.

### Added (SC1 out-of-core FK execution, 2026-07-07)

Opt-in bounded-batch out-of-core DuckDB FK route (`run_fk_out_of_core`) enables
masking of multi-table FK jobs where no single table fits in memory. Batches stream
through a deterministic kernel, spilling intermediate state to local disk, and
reconstruct final outputs without ever materializing a full table. The route is
capability-gated on DuckDB, strictly opt-in (not auto-routed), and does not change
`run_pipeline` behavior. Byte-identical output to in-memory execution.

- **Opt-in entrypoint: `decoy_engine.execution.out_of_core.run_fk_out_of_core`**.
  Sibling to `run_sequential` (S2 in-memory bounded route), not reached by
  `run_pipeline`. Accepts resident `pa.Table` sources or lazy `LazySource` readers
  (file-backed, avoids whole-file loads). Signature mirrors `run_sequential`
  (compatible `TransactionalSink` + `source_loader` support).

- **Bounded-batch execution.** Configurable `batch_rows` parameter streams tables
  through the masking kernel in fixed-size record batches. Each batch is
  independently rewritten (non-FK columns masked, FK columns resolved from
  staged parent-key relations) then appended to the output sink. No row limit
  is enforced beyond available temp disk (configurable `temp_disk_budget_bytes`,
  `memory_limit` knobs).

- **Backend-neutral deterministic kernel** (`src/decoy_engine/kernel/`). Shared
  Arrow-native scalar masking logic (hash, redact, truncate, passthrough) with
  no backend coupling. Called by both out-of-core batch logic and the chunked-FK
  gate (S3). Exports: `hash_array`, `redact_array`, `truncate_array`,
  `passthrough_array`, `canonicalize_derive_source`, `encode_int`.

- **Chunked-FK self-masking gate** (`src/decoy_engine/execution/_chunked_fk.py`).
  Validates FK job eligibility for chunked/batched execution. Strategy slice
  (hash, fpe, redact, truncate, text_redact, date_shift, bucketize, passthrough)
  are chunk-safe (value-keyed output independent of row position or batch
  boundary). Gate enforces namespace requirements (hash, fpe, date_shift) at
  compile time, raising a typed error if the plan declares no namespace.
  Re-exported symbol: `CHUNK_SAFE_STRATEGIES`.

- **Additive `write_batches` verb on `TransactionalSink`** (four-method protocol
  now; see relations-out-of-core-sprints.md for the design). Streaming
  counterpart to `write(table, data)` for out-of-core batch append: accepts one
  masked table as an iterable of Arrow `RecordBatch` objects (never materializes
  a full table) plus a shared schema. Called by `run_fk_out_of_core` and
  `run_mask_pipeline_chunked` (S3). The transactional commit/abort contract
  (all-or-nothing durability) applies to `write_batches` the same as `write`.

- **Staged parent-key relations.** Out-of-core joins cache post-rewrite parent
  keys as a narrow Parquet copy (staging directory) during the rewrite pass.
  Each downstream child FK resolves from the staged copy (rather than
  re-reading+re-masking the raw source), ensuring the join sees the final
  published key value (critical for intra-table self-referential FK handling
  and overlapping-edge shared columns, where a later edge's rewrite would
  produce a value a re-mask of the raw stream cannot reproduce).

### Fixed (S2 round-3 FK-topology leak remediation, 2026-07-05)

- **Self-referential FK raw-key leak on the sequential path (BLOCKER).** A
  table that is its own FK parent (e.g. `employees.id` referenced by
  `employees.manager_id`) leaked the raw errored key into the child column on
  the default `execution_mode="auto"` sequential path, because
  `run_sequential` drained and folded row errors into the key-error index
  once PER TABLE, after the whole table's mask-node loop, so an intra-table
  FK-child node resolved before its own parent-key node's error was folded.
  Fixed by moving the drain + fold to PER NODE, inside the loop, mirroring
  full-frame `run()`. Full-frame and sequential now both close the
  self-referential case (the table empties: the failing parent row and its
  cascaded referrer are both quarantined) and are row-equivalent.
- **Cross-table FK cycle routing regression (functional, non-leak).** A
  mutual cross-table FK cycle (A references B, B references A) ran under
  full-frame before this program but, under the S2 `auto` router, was routed
  to `run_sequential`, which cannot order a cross-table cycle and raised
  `relationship_cycle`. Added `_has_cross_table_fk_cycle`; `auto` now falls
  back to full-frame for a cyclic table graph (`route_reason =
  "cross_table_cycle"`), restoring pre-S2 behavior. An explicit
  `execution_mode="sequential"` request on a cyclic graph now raises a clear
  `ConfigError` instead of the raw `relationship_cycle` error. A self-ref
  table (one table, not a cross-table cycle) is unaffected and still routes
  to `sequential` under `auto`.

**Accepted limitation (when-gated duplicate parent key), documented not
enforced.** When a `when` gate leaves a parent FK-key row unmasked AND that
same raw key value also appears on a different parent row that row-errored, a
child referencing that key value resolves (via the identity-map contract,
FK-resolution precedence 1) to the raw value carried by the when-gate-unmasked
parent row. This is NOT a quarantine escape: the raw value is present in the
child ONLY because the user's `when` gate deliberately left that duplicate
parent row unmasked, so it is ALREADY present in the parent output. Net-new
exposure is NIL. Enforcing "cascade even on a when-gated duplicate" would
break referential integrity: the child would point to null/quarantine while
the parent row survives with the raw key, producing a dangling reference for
a row the user intentionally chose to leave unmasked. The identity-map
contract (an unmasked parent key maps to itself, and children mirror it) is
the correct behavior; this case is documented and pinned by test, not
enforced. See `docs/relationships-memory-scaling.md` and
`docs/backlog/s2-fk-leak-remediation-r3-guide.md` section 5.

### Added (FK-RI transactional sink, 2026-06-30)

- **`TransactionalSink` protocol and `ParquetTransactionalSink` reference
  implementation** (`src/decoy_engine/execution/_transactional_sink.py`).
  Gives `run_sequential` (Option 2 FK-RI memory-scaling) an all-or-nothing
  output guarantee. Both are now exported from `decoy_engine.execution`.

  Three-method protocol (`write` / `commit` / `abort`):

  - `write(table, data)`: stages one masked Arrow table, called in
    FK-topological order by `run_sequential`.
  - `commit()`: publishes all staged tables; called once on a successful run.
  - `abort()`: discards all staged tables; called on any exception during the
    run. Must be best-effort and must not raise, so the original run exception
    always propagates.

  `ParquetTransactionalSink` file-based implementation:

  - Each `write()` call serializes the masked table as a Parquet file into a
    private staging directory (prefix `_decoy_stage_`) that is a sibling of
    the target directory, guaranteeing they share a filesystem.
  - `commit()` publishes the entire staging directory via a single
    `os.replace` call (POSIX rename(2)): either every Parquet file appears at
    the target path at once or nothing is published. This is a
    visibility-atomicity guarantee per POSIX.1-2008, not an fsync durability
    guarantee.
  - If `commit()` is called with no prior `write()` calls (nothing was staged),
    an empty target directory is created directly without a rename.
  - If the target directory already exists and is non-empty, `os.replace`
    raises `OSError` and commit fails closed; nothing is published and the
    staging directory remains intact for a subsequent `abort()`.
  - `abort()` removes the staging directory before any data reaches the target.
    If cleanup fails, the error is suppressed so the original run exception
    propagates unmasked.

  Back-compat: a plain `Callable[[str, pa.Table], None]` passed as the
  `run_sequential` sink is wrapped transparently by `_CallableSinkAdapter`,
  which preserves the pre-existing non-transactional contract (partial output
  on abort is documented and pinned by test).

  **Platform wiring is deferred.** `run_sequential` with a
  `ParquetTransactionalSink` is the safe path for job-runner use, but
  automatically routing production FK jobs through `run_sequential` is a
  platform job-runner change and is not part of this commit.

  Design doc: `docs/relationships-memory-scaling.md` sections 2 and 6.1.
### Fixed (Sprint 13 / coercion-13 S3, 2026-07-03, engine version 0.2.0)

Fail-closed fix for a live PII leak plus its same-class siblings (PO
GATE-1 Q4, coercion-13 sprint 13, root-caused by the Sprint F capability
registry's execution-verified audit).

- **`truncate` no longer silently passes the source value through on a bad
  config** (finding 0.4, CONFIRMED live on `main`). `TruncateHandler.run`
  (`execution/_strategies/_truncate.py`) and its polars twin
  (`execution/polars/_strategies/_truncate.py`) had three silent
  passthrough exits: a non-int/sub-1 `length`, an unrecognized `keep`,
  and an invalid `mask_char`. Each now raises `StrategyError` (codes
  `truncate_length_invalid`, `truncate_keep_invalid`,
  `truncate_mask_char_invalid`). A new plan-compile check,
  `check_truncate_config` (`plan/_checks_truncate.py`, compile-check
  ownership table row 22), rejects the same shapes before a run starts,
  and runs in `run_config_only_checks` too. BEHAVIOR CHANGE: a truncate
  column with an invalid `length`/`keep`/`mask_char` now fails the
  pipeline instead of emitting the unmasked source value. The valid
  config path is byte-identical (nulls preserved, head/tail, mask_char).
- **`bucketize` no longer silently passes the source column through on an
  unresolvable width** (GATE-1 Q4 sibling). `_resolve_width` returning
  `None` (an unknown/unresolved `preset`, or a missing/non-numeric/
  non-positive `width`) now makes `BucketizeStrategyHandler.run` raise
  `StrategyError(code="bucketize_width_unresolvable")` instead of
  passing the column through. New compile check
  `check_bucketize_config` (`plan/_checks_bucketize.py`, row 23).
- **`categorical` (mask) no longer silently corrupts output when
  `categories` is a string** (GATE-1 Q4 sibling). `list(cfg["categories"])`
  iterated the characters of a plain-string `categories` value, replacing
  the column with resampled single characters instead of the intended
  category set. Both `CategoricalStrategyHandler.run`
  (`execution/_strategies/_categorical.py`) and its polars twin now raise
  `StrategyError(code="categorical_categories_not_list")`. New compile
  check `check_categorical_categories` (`plan/_checks_categorical.py`,
  row 24; also rejects missing/empty categories as
  `categorical_categories_missing`). `from_profile: true` columns are
  exempt (the authoring layer resolves categories before the engine sees
  the config).
- **`joint_mask` investigated and found already safe**: the guide's
  concern that `tuple(cfg["columns"])` iterates characters when
  `columns` is a string does not reach a silent leak in practice --
  `validate_joint_mask_config` already checks each element against the
  reference table's real (multi-character) column names, so a string
  value fails loud (`joint_mask_column_not_in_reference`) on its first
  character before any row is masked. No new check added; a regression
  test locks the existing behavior in place
  (`tests/unit/transforms/test_joint_mask.py::test_string_columns_already_rejected`).
- **Engine version bumped 0.1.0 -> 0.2.0** so `decoy-platform` can pin a
  floor and guarantee `truncate` is only surfaced against a fail-closed
  engine (GATE-1 Q1).

### Added / Changed (Sprint 2 engine honesty pack, 2026-07-04)

Engine bumped to 0.3.0. Closes several silent-leak paths the validator and
quarantine framework (SP-05) did not yet cover, and adds five new post-mask
validators. Established methodology cited throughout: Delphix/Informatica
masking-verification pre/post comparisons, Great Expectations column
assertions, dbt relationship/aggregation tests, and the Spark
`badRecordsPath` / pandas `on_bad_lines` side-channel bad-row pattern.

- **`leak_check` validator**: compares masked output values against their
  source values per column and flags residual source values above a
  threshold. Fail-closed (no warn tier): a column tier catches a strategy
  that had NO effect at all (`identical_ratio == 1.0`); a cell tier (default
  `max_identical_ratio = 0.02`, TRANSFORMATIVE strategies only) catches
  partial per-row leaks and makes them quarantinable under the existing
  `validation_fail` trigger. `passthrough`, FK-child, and `when:`-gated
  columns are excluded by construction; a `params.exempt` knob covers
  legitimate coincidences the operator wants to allow. Requires the pipeline's
  pre-mask source tables; a leak_check scoped at a table with no source
  raises rather than silently skipping.
- **Four sibling validators** (`p5-j-validators-extended`): `regex_match`
  (whole-cell pattern match), `column_in_set` (allowed-value membership),
  `parent_window_respected` (child date within its parent's declared window;
  pairs with `windowed_date`), and `reconciliation_holds` (parent aggregate
  reconciles with child rows under an absolute tolerance; pairs with
  `derived_aggregate`). The validator registry grows from 6 to 11 entries.
- **`ValidatorEntry.params`**: a free-form per-validator config dict,
  additive alongside the existing `columns` field. Each validator validates
  its own `params` at run time.
- **Per-row strategy-error channel** (`execution/_row_errors.py`): a new
  `RowError` / `RowErrorRecord` side channel, threaded through
  `StrategyContext` and drained by both the pandas and polars execution
  adapters after every node dispatch. `ExecutionResult.row_errors` carries
  the table-attributed records; `quality_metrics["row_errors"]` persists
  per-table/column/trigger counts (no cell values) to the evidence manifest.
- **BEHAVIOR CHANGE (pre-GA hard cutover, no flag):** `bucketize` and
  `date_shift` columns with a non-null cell that fails numeric/date coercion
  used to silently keep the ORIGINAL source value in the masked output
  (discovery 0.1, the sibling of the #13 bucketize/truncate/categorical
  fix). They now record a `format_error` row error instead. A `code_set`
  `chapter_preserve` value that cannot be masked (input chapter absent from
  the corpus, or a sole-member chapter bucket) now records a `mask_error`
  row error instead of killing the whole job with no row attribution.
  **On the full-frame `run_pipeline` path the job now either fails loud by
  default (`RowErrorsFailedError`, naming counts by table/column/trigger, no
  cell values) or, when quarantine is enabled with the matching trigger, the
  offending rows are removed into the quarantine JSONL and the job succeeds.
  On the chunked/streaming path (`run_mask_pipeline_chunked`), which has no
  quarantine machinery, the job fails CLOSED: any chunk with a row error
  raises `RowErrorsFailedError`. Either way, the previous silent
  keep-the-source-value behavior is gone on these paths.**
  
  **Note: `run_sequential` (the bounded-memory FK path from PR #29) does NOT
  yet drain or surface row errors.** FK jobs routed through `run_sequential`
  silently pass through rows that would otherwise quarantine or fail. Closing
  this gap (wiring row-error draining into `run_sequential`) is a precondition
  of Sprint S2, which makes `run_sequential` the default path for eligible FK
  jobs.
- **Quarantine generalized to row errors** (`quarantine.apply_quarantine`):
  now accepts an optional `row_errors` tuple alongside the `ValidationReport`
  and builds one normalized worklist so a row that fails both a validator
  and a strategy row error is deduplicated exactly once. Existing
  `validation_fail`-only callers (the default `row_errors=()`) get
  byte-identical behavior. `quarantine.triggers` now accepts `format_error`
  and `mask_error` in addition to `validation_fail`.
- **`fpe` degenerate-charset compile check** (`check_fpe_charset_config`,
  `PlanCompileError` code `fpe_charset_degenerate`): a resolved fpe charset
  with fewer than 2 distinct characters used to silently pass the whole
  column through unmasked (the last known #13-class whole-column
  passthrough, discovery 0.1). Rejected at compile time; `FpeStrategyHandler`
  also raises `StrategyError` on the same shape as an execution-time
  backstop.
- **Public faker-provider accessor** (follow-up #11):
  `decoy_engine.list_generate_faker_providers(locale=None) -> tuple[str, ...]`,
  the sorted, flat, authoritative list of generate-kind Faker provider names
  (reflection + the existing denylist + registered custom providers). Closes
  the acceptance gap behind the platform's hand-maintained `GEN_FAKER`
  catalog; platform/web consumption is separate follow-up work in the
  platform lane.
- `validate()` (the validator-framework entry point) gained an additive,
  keyword-only `sources` parameter carrying the pipeline's pre-mask source
  tables, threaded from `run_pipeline`'s `caller_sources`. All pre-existing
  validators accept and ignore it.

### Added (Sprint G FK-aware subsetting core, 2026-07-03)

- **FK-aware row subsetting** (`src/decoy_engine/subset/`, 11 modules; Sprint
  G SS1-SS5). Pulls a referentially-intact slice of a multi-table Parquet
  dataset: select a seed (deterministic sample, filter predicate, or explicit
  key list) from one or more root tables, then close the seed over the
  declared `relationships` graph so every surviving child row has a
  surviving parent, and every parent a surviving child needs is pulled in
  too ("2% of `customers`, plus every `order`/`order_item` that belongs to
  them, nothing orphaned"). Narrow public surface: `run_subset_preflight`,
  `plan_subset` (dry-run/estimate), `run_subset` (materialize), plus the
  config adapters `relationships_from_config` / `subset_inputs_from_config`
  and the frozen dataclass types, all under `decoy_engine.subset`. Not
  re-exported from the top-level `decoy_engine` package this sprint; SS6's
  CLI will import the subpackage directly.

  - **SS1 preflight** (`_preflight.py`): fail-closed FK-validity pre-check
    over the declared `relationships` and the actual Parquet schemas/key
    columns, before any row is selected. Reuses
    `validation/post/_checks/_fk_validity.py`'s per-edge classification
    semantics (null keys neither match nor orphan; a non-null child key
    absent from the parent key set is a source orphan) via a schema/key-only
    anti-join adapter, since `run_fk_validity` itself needs a compiled `Plan`
    and masked outputs that do not exist yet at this stage. Fails on:
    non-Parquet source ("convert to Parquet for subsetting"), column-type
    mismatch (a float FK key is rejected outright), a half-declared
    composite key, and a dangling/reserved target column.
  - **SS2 seed selection** (`_seed.py`): `sample` (deterministic bottom-k
    HMAC-digest selection over the job seed, chosen over
    `pl.DataFrame.sample(seed=...)` for cross-polars-version stability),
    `filter` (a structured, AND-ed predicate; no string-eval surface), or
    `keys` (an explicit key list), over one or more root tables.
  - **SS3 closure engine** (`_closure.py`), the novel core of the sprint: a
    downward (cascade) + upward (parent-completeness) fixpoint walk over the
    declared FK edges, run to a monotone no-growth exit. Pattern: semi-naive
    Datalog fixpoint evaluation / Kleene-Knaster-Tarski monotone fixpoint
    over a finite powerset lattice (graph reachability closure); termination
    follows from monotonicity, not from the schema being acyclic, so a
    self-reference or a mutual cycle terminates the same way an acyclic
    schema does. An independent `verify_closure` no-orphan re-check runs
    after the fixpoint in both `plan_subset` (dry-run) and `run_subset`.
  - **SS4 fan-out policy + dry-run** (`_policy.py`): per-edge traversal
    direction (`both`/`downward`/`upward`/`none`; disabling upward traversal
    on an edge requires an explicit `allow_dangling=True`, since it can
    orphan a child FK); a fan-out budget that is both a total-output-row cap
    AND a per-table cap expressed as a multiple of the global seed row
    total. A budget breach hard-fails BEFORE any materialization and never
    truncates, since truncating a surviving set would re-introduce the exact
    orphans the feature exists to prevent. `plan_subset` is a first-class
    dry-run: it returns the exact projected per-table row counts with no
    write and no read of any non-key column.
  - **SS5 materialization + manifest** (`_materialize.py`, `_manifest.py`):
    semi-joins each source Parquet to its surviving row-index set and writes
    one filtered Parquet per table (row-index filtering, not a re-derived
    key join, so the dry-run estimate and the materialized counts are equal
    by construction). Writes a `subset-manifest.json` evidence artifact
    (counts, edges traversed and their direction, budget outcome, preflight
    summary) with NO raw key values and NO raw filter-predicate literals: a
    `filter`-mode seed keeps its predicate's `column` and `op` in the
    manifest, but the literal value is replaced with a `value_redacted`
    boolean (MEDIUM-1: the first cut of `_seed_spec_public`
    wrote the raw predicate value, e.g. a `filter email ==
    "victim@example.com"` seed, straight into the shareable manifest).
  - **`subset:` on `PipelineConfig`** (`config/_subset.py`): additive,
    optional (`None` by default; unset means unchanged full-source masking
    behavior). Enforces subset-then-mask ordering structurally: there is no
    config syntax for the reverse order, and pointing a subset job's sources
    at the same config's mask targets is a validation-time error.

  **Scope for this build:** Parquet input only (a non-Parquet source is a
  validation-time and preflight-time reject, not a degraded full-load
  fallback); file/batch sources only (DB sources are deferred, not
  designed-for); manual `relationships` declaration only (no automatic
  FK/schema inference for subsetting); polymorphic FKs are unsupported (no
  clean `PlanRelationship` representation for a column whose parent table
  varies row to row). Built against the current full-frame FK execution
  path; `_materialize.py` marks where the `_sequential.py` per-table
  eviction plug-in point (once `feat/fk-ri-memory-scaling` merges) would
  compose in, but that path is not built here. A `decoy subset` CLI (SS6)
  and a platform UI (SS7) are follow-ons in other repos, not shipped in this
  engine sprint.

### Added (engine-efficiencies P0-P5, 2026-07-01)

Cross-cutting job-performance work on `feat/engine-efficiencies`
(`docs/job-performance-sprints.md`). Scope is `run_pipeline` mask-kind
execution only; the FK memory-scaling and out-of-core stacks live on their
own branches and are not part of this batch.

- **`run_pipeline` adapter-selection routing** (P1/P4,
  `src/decoy_engine/execution/_pipeline.py`,
  `src/decoy_engine/execution/_substrate.py`). Mask-kind work now routes
  through `select_execution_adapter()` at the public entrypoint via four new
  keyword-only knobs: `substrate` (default `"pandas"`; `"polars"` opts a
  scalar no-FK job into the Polars-native route, FK/composite work still
  falls back to the pandas oracle; `None` defers to the `DECOY_SUBSTRATE`
  env var), `fpe_chunk_count` (default 4), `max_workers` (default 4,
  polars-adapter only), and `fallback_to_pandas` (default `True`,
  polars-adapter only). The default call with no knobs supplied is
  byte-identical to the pre-P1 hardcoded pandas path. All four knobs are
  validated fail-closed before any profiling or plan compilation: an unknown
  substrate raises `ExecutionError(code="invalid_substrate")`, a bad count or
  bool knob raises `code="invalid_execution_knob"`. `require_bool` and
  `require_positive_int` are now public in `execution/_substrate.py`. When
  any knob is non-default, the resolved adapter identity and every knob
  value are stamped under `quality_metrics["execution_adapter"]`; the
  all-default path stamps nothing, so golden and compat-corpus fixtures stay
  byte-identical.

- **Auto-chunk routing for eligible single-table mask jobs** (P3,
  `src/decoy_engine/execution/_pipeline.py`,
  `src/decoy_engine/execution/_chunked.py`). `run_pipeline` gained
  `auto_chunk` (default `True`), `chunk_size_rows` (default 50,000), and
  `auto_chunk_threshold_rows` (default 100,000). When `auto_chunk` is on and
  the job is a single mask table with only chunk-safe value-keyed scalar
  strategies, no FK edges, no generate tables, pandas substrate, and a
  source at or above the threshold, the mask stage streams through
  `run_mask_pipeline_chunked` in `chunk_size_rows`-row slices instead of one
  full-frame adapter call. This is a memory win only, never a semantic
  change: output is byte-identical to the full-frame path, enforced by
  fail-closed eligibility (date_shift requires an explicit `date_format`,
  bucketize requires a null-free numeric source, `when`-bearing/composite/
  join-group-fpe/generate/relationship/non-pandas/below-threshold jobs all
  fall back to full-frame) plus a strict chunk concatenation that raises
  `code="chunked_schema_mismatch"` on any per-chunk schema disagreement
  instead of silently promoting it away. A routed run, or any run with a
  non-default auto-chunk knob, stamps `quality_metrics["auto_chunk"]`; the
  all-default non-routed path stamps nothing. `auto_chunk=False` is the kill
  switch back to the full-frame path.

- **Observe-only execution-mode planner** (P2,
  `src/decoy_engine/execution/_planner.py`: `classify_job`,
  `ExecutionPlan`). Classifies a job into one of `polars_native`, `chunked`,
  `sequential_relationship`, `out_of_core_relationship`, or
  `pandas_fallback`, recording why every faster mode was rejected (the
  `sequential_relationship`/`out_of_core_relationship` modes can only be
  detected as FK-edge candidates on this branch; the FK stack that would
  resolve them lives elsewhere). Surfaced via `run_pipeline(explain_plan=True)`
  into `quality_metrics["execution_plan"]`; default `False` stamps nothing.
  The planner does not route execution on its own; the one exception is the
  `chunked` mode, which `run_pipeline`'s `auto_chunk` knob routes as
  described above, using the same classification the explain surface
  reports so the two can never disagree.

- **Opt-in job-level performance gates** (P0,
  `tests/perf/test_job_performance_gates.py`). Benchmarks scalar, faker-
  heavy, FPE-heavy, and text-redaction-heavy jobs plus the P3 auto-chunk
  memory route at the `run_pipeline` public entrypoint, each timing
  assertion paired with a determinism (byte-identical output) and masking-
  sanity check. Test-only; gated behind `pytest.mark.benchmark`, which is
  excluded from the default test run (`addopts = "-m 'not benchmark and
  not testflight'"`).

- **Faker/provider pool parallel-readiness** (P5,
  `src/decoy_engine/providers_v2/_faker_adapter.py`,
  `src/decoy_engine/generation/synthesize.py`,
  `src/decoy_engine/generation/pool/_cache.py`). Removes the shared
  mutable Faker/RNG state and the lock that serialized it: seeded batch
  builds now construct a fresh `Faker` instance per call
  (`_faker_adapter.py`) instead of reseeding a shared one, and the
  no-locale default instance used by unseeded generation is cached
  thread-local rather than process-global (`synthesize.py`), removing the
  `_FAKER_CALL_LOCK` critical section. `PoolCache.get`/`put`/`stats`/`clear`
  are now internally locked so concurrent pool builds can share one cache
  without corrupting LRU order or the bytes-accounting total; the lock
  wraps only the cache bookkeeping, never a pool build. Output is unchanged:
  a fresh Faker instance seeded the same way produces the same sequence as
  a reseeded shared one, so existing faker output snapshots are unaffected.

### Added (SP-10 derived strategy, 2026-06-28)

- **`derived` mask and generate strategy** (`src/decoy_engine/transforms/derived.py`,
  `src/decoy_engine/execution/_strategies/_derived.py`, SP-10 / P5.S.derived).
  Registered in `SCALAR_HANDLERS`; technique class `pseudonymisation`;
  `distribution_behavior: mixed`. Also wired as a generate type in
  `generation/synthesize.py` (`_derived_generate`). Computes a column value
  from other columns in the same row via the SP-06 Lark closed-grammar
  evaluator. Deterministic by construction: same row context, same output, no
  RNG involved. Works in mask mode (`strategy: derived`, params under
  `provider_config:`) and generate mode (`type: derived`, params at the top
  level of the column config).

  Config surface:

  - `expression` (str, required): a closed-grammar expression. Column references
    are bare identifiers. Permitted forms: arithmetic (`+`, `-`, `*`, `/`, `//`),
    comparison (`==`, `!=`, `<`, `>`, `<=`, `>=`, `in`), logical (`and`, `or`,
    `not`), string (`concat(a, b)`), date (`days_between(start, end)`), ternary
    (`value if condition else other`), and literals. Anything outside the grammar
    raises `ValidationError` at config-parse time.
  - `bounds` (dict, optional): `{min: float, max: float}`. Clips numeric output
    after evaluation; non-numeric results pass through unchanged.
    `min > max` raises `PlanCompileError(derived_bounds_inverted)` at
    config-parse.
  - `null_propagation` (str, default `explicit_null`): `explicit_null` outputs
    `None` when any referenced column is `None`/`NaN`; `sentinel` replaces
    `None`/`NaN` with `""` before evaluation; `default` replaces with `0`.

  Validation timing:

  - Expression syntax: `compile_expr` at config-parse time (closed grammar;
    `ValidationError` before any row data is touched).
  - Column-ref existence: `check_derived_column_refs` in `plan/_checks.py` at
    plan-compile time. Raises `PlanCompileError(derived_missing_column_ref)`.
  - Cyclic references (direct and transitive, via DFS): same check, same
    timing. Raises `PlanCompileError(derived_cyclic_ref)`.

  Row-level evaluation errors (for example `ZeroDivisionError`, `TypeError`)
  fail the job with a diagnosable message naming the column and row index.
  No row is silently skipped.

  **Security.** The SP-06 Lark grammar is the sole security boundary: no
  `eval()`, `exec()`, or `__import__` on this path. A column value that looks
  like an expression string is treated as data and is never re-evaluated.

  **Carry-forwards (SP-10b, not yet built):** `case_when`, `derived_aggregate`,
  `grouped_series`, `windowed_date`; FK extensions (`cardinality`,
  `composite_depth`, `null_m2m`); layer-2/3 features (`conditioned_on`,
  `group_key`, `reconciliation_pass`). Forward-reference detection at
  plan-compile time (a derived column in generate mode that references a
  sibling declared later currently fails at evaluation time, not plan-compile).

### Added (SP-11 HIPAA pack tightening, 2026-06-28)

- **HIPAA Safe Harbor pack tightened posture** (`src/decoy_engine/disguises/hipaa.yaml`,
  SP-11). Three previously-weak field rules replaced with strategies that meet the
  45 CFR 164.514(b)(2) Safe Harbor standard by construction:

  - **NPI (National Provider Identifier):** `fpe` strategy now carries
    `checksum: npi`. Masked NPIs are valid by construction per the CMS NPPES
    check-digit spec (Luhn applied to prefix 80840 + 9-digit body). Masked
    values pass downstream NPI validators; deterministic so provider-level FK
    joins survive masking.

  - **ICD-10-CM diagnosis codes:** `code_set: icd10` with `chapter_preserve: true`
    replaces the prior `truncate(3)` strategy. Output is always a real CMS FY2024
    ICD-10-CM code in the same chapter as the input. A cardiovascular I-code masks
    to another I-code; a respiratory J-code stays in J. The HMAC-keyed selection
    is deterministic so provider-level analytics survive masking.

  - **ZIP / us_zip:** `geo_generalize` with `cascade: [zip5, zip3, state, suppress]`
    and `k_threshold: 20000` replaces the prior `truncate(3)` strategy. Implements
    the HIPAA Safe Harbor cascade (45 CFR 164.514(b)(2)(i)(B)): ZIP3 prefixes with
    population below 20,000 (HHS restricted list) cascade to state or suppress.
    Default `k_threshold: 20000` matches the Safe Harbor population floor.

  Pack `version` bumped to `2026-06-28`. CLI compliance templates that pin the pack
  version via a drift guard must be regenerated (SP-16/SP-19 lane).

  **Honest coverage limits (not auto-applied by this pack):**
  - Address columns use `faker: street_address` for standalone columns. For datasets
    where address, city, zip, and state appear together, use `joint_mask:
    us_zip5_city_state` in the recipe YAML; `joint_mask` requires a dataset-specific
    `key_by` column and cannot be set pack-wide.
  - Free-text columns (clinical notes, claim descriptions, etc.) have no registered
    STORM detector; configure `text_mask` manually in the recipe YAML.
  - HCPCS and NDC columns have no registered STORM detectors; configure
    `code_set: hcpcs` or `code_set: ndc` manually in the recipe YAML.
  - LOINC code_set corpus is not shipped (SP-09 carry-forward).
  - No strategy in this pack provides differential-privacy-grade guarantees (M11
    absent). `k-anonymity` (geo_generalize) and FPE are pseudonymisation techniques.

### Added (SP-09 code_set strategy, 2026-06-28)

- **`code_set` mask strategy** (`src/decoy_engine/transforms/code_set.py`,
  `src/decoy_engine/execution/_strategies/_code_set.py`, SP-09 /
  P5.S.code_set.1/2/3-corpus_source). Registered in `SCALAR_HANDLERS`;
  technique class `anonymisation`; `distribution_behavior: coarsens`. Replaces
  a code column value with a different code drawn from a named corpus (ICD-10,
  HCPCS, NDC, MCC, or a customer-supplied file). Output is always a real corpus
  code and always differs from the input.

  Config surface (`strategy: code_set` on a column; parameters under
  `provider_config:`):

  - `code_set` (str, required): corpus name. Shipped: `icd10`, `hcpcs`, `ndc`,
    `mcc`. Customer corpora: any name with `corpus_source: customer:<path>`.
  - `chapter_preserve` (bool, default `false`): restrict candidates to the same
    chapter bucket as the input. For ICD-10 the chapter is the first letter.
  - `corpus_source` (str, default `shipped`): `shipped` or
    `customer:<absolute_path>`. A customer corpus must have a `code` column
    (string) and, when `chapter_preserve: true`, a `chapter` column.

  Two modes:

  - **MASK mode** (default): `HMAC-SHA256(salt, input) % candidate_count` over
    the full corpus sorted ascending by `code` (RFC 2104). Candidate set
    excludes the input code, so output is never equal to input
    (domain-exclusion idiom, same primitive as `fpe` and `joint_mask`). Same
    input, same job_seed, same corpus version always produce the same output.
  - **GEN mode**: `derive_index` keyed on column namespace and row index
    (HKDF+HMAC, SEED_PROTOCOL_VERSION-covered). Two columns with different
    namespaces sharing the same job_seed produce decorrelated output sequences.
    Needs a namespace on the column.

  `chapter_preserve` fail-closed behavior (both raise `PlanCompileError`,
  execution-time, pre-mutation, before any data is changed):

  - Input's chapter absent from corpus (`code_set_chapter_absent`): no
    cross-chapter fallback; falling back would silently return a code from a
    different chapter.
  - Chapter bucket has only the input code (`code_set_sole_member_bucket`): no
    valid alternative exists; returning the input would violate output != input.

  Shipped corpora (in `src/decoy_engine/codesets/`):

  | Name | Rows | Source | License |
  |---|---|---|---|
  | `icd10` | 65 | CMS ICD-10-CM | US public domain |
  | `hcpcs` | 32 | CMS HCPCS | US public domain |
  | `ndc` | 38 | FDA NDC | US public domain |
  | `mcc` | 62 | ISO 18245 | See NOTICE |

  The `chapter` column in `ndc.parquet` is a Decoy-defined therapeutic bucket
  (A/B/C/D). NDC has no native chapter structure; this column is not a source
  attribute.

  **Cross-version keyed-access caveat.** MASK mode selects at position
  `HMAC(...) % candidate_count` over the code-sorted corpus. Deterministic
  within a corpus version. NOT stable if corpus row count changes (rows added
  or removed remap the modular index). Inherited from the SP-06 corpus-sort
  pattern.

  **Carry-forwards (not yet built):** additional shipped corpora LOINC, CIP,
  NUCC, UPC/EAN; CPT and MedDRA bring-your-own-corpus workflow documentation;
  an out-of-corpus-input `QualityWarning` signal (out-of-corpus inputs are
  currently silently remapped to a real code). HIPAA-pack wiring shipped in SP-11.

### Added (SP-08 joint_mask + geo_generalize, 2026-06-28)

- **`joint_mask` mask strategy** (`src/decoy_engine/transforms/joint_mask.py`,
  `src/decoy_engine/execution/_strategies/_joint_mask.py`, SP-08 /
  P5.S.joint_mask.1). Compound reference-tuple masking: replaces a set of
  logically coupled columns (for example `zip`, `city`, `state`) with a
  consistent tuple drawn from a reference table. Consistency holds because the
  output is a real reference-table row, never assembled field-by-field; no
  per-column replacement can produce a city/state pair that does not exist in
  the source data.

  Config surface (`strategy: joint_mask` on a column; parameters under
  `provider_config:`):

  - `columns` (list, required): target output column names. Every name must
    appear in the reference table (the `id` column is excluded).
  - `reference` (str, required): name of the shipped or customer-provided
    reference table. Ships with `us_zip5_city_state` and
    `vehicle_make_model_year`.
  - `key_by` (str, required): source column whose value drives HMAC-keyed row
    selection in mask mode. Not used in gen mode.
  - `mode` (str, default `mask`): `mask` (HMAC-keyed) or `gen` (seeded
    random).

  Two modes:

  - **MASK mode**: calls `ReferenceTable.keyed_row(str(key_by_value))`, which
    selects a row by reducing `HMAC-SHA256(job_seed, key_value)` modulo
    `row_count` over the `id`-sorted row order (RFC 2104). Same key value and
    seed always select the same row. Null `key_by` values fall back to a
    seeded random row.
  - **GEN mode**: draws row indices from `numpy.default_rng` seeded from the
    job seed, independently of source column values. Deterministic for the same
    seed and DataFrame length.

  Config validation runs at execution time, before any data is mutated
  (fail-closed). Raises `PlanCompileError` on missing `columns`, missing
  `key_by`, unknown `reference`, or a column name absent from the reference
  table. Error codes: `joint_mask_columns_missing`, `joint_mask_key_by_missing`,
  `joint_mask_reference_missing`, `joint_mask_reference_not_found`,
  `joint_mask_reference_invalid`, `joint_mask_column_not_in_reference`.

  **Cross-version keyed-access caveat (inherited from SP-06
  `ReferenceTable.keyed_row`).** `keyed_row` selects at position
  `HMAC(...) % row_count` in the `id`-sorted table. Deterministic within a
  single table version. NOT stable if `row_count` changes (rows added or
  removed): a given `key_by` value will select a different row after a
  row-count change. Do not assume cross-version key stability for `joint_mask`
  outputs.

- **`geo_generalize` mask strategy** (`src/decoy_engine/transforms/geo_generalize.py`,
  `src/decoy_engine/execution/_strategies/_geo_generalize.py`, SP-08 /
  P5.S.geo_generalize.1). HIPAA Safe Harbor geographic generalization for ZIP
  columns (45 CFR 164.514(b)(2)). For each row, attempts cascade levels in
  order until one satisfies the k-threshold; if no level does, the value is
  suppressed.

  Config surface (`strategy: geo_generalize`; parameters under
  `provider_config:`):

  - `type` (str, required): `zip` is the only supported type in SP-08.
    The lat/lng to H3 path requires the `h3` dependency and is deferred to
    SP-08b.
  - `cascade` (list, required): ordered list of generalization levels to
    attempt. Must include `suppress` as a terminator. Supported levels for
    `type: zip`: `zip5`, `zip3`, `state`, `suppress`.
  - `k_threshold` (int, default `20000`): minimum in-dataset record count for
    a generalization level to be retained. The default matches the HIPAA Safe
    Harbor population threshold for geographic units per
    45 CFR 164.514(b)(2)(i)(B).

  Cascade logic (applied to each row):

  - `zip5`: retain the full 5-digit ZIP when at least `k_threshold` records in
    the dataset share it.
  - `zip3`: generalize to the 3-digit prefix, but skip entirely for any prefix
    in the HHS-restricted list. The restricted list is the regulatory lever:
    it covers every geographic unit with population below 20,000 per the
    Census-based determination (45 CFR 164.514(b)(2)(i)(B)). The canonical 17
    restricted 3-digit prefixes ship as
    `reference_tables/data/us_zip3_population.parquet`, loaded via
    `load_table("us_zip3_population")`.
  - `state`: generalize to the 2-letter state abbreviation derived from the
    ZIP5 via the `us_zip5_city_state` reference table. Retained when at least
    `k_threshold` records in the dataset share the same state.
  - `suppress`: emit an empty string (`""`). Terminates the cascade.
    `suppress` must appear as the final level; omitting it raises
    `PlanCompileError(geo_generalize_missing_suppress)`.

  In-dataset counts (ZIP5, ZIP3, state) are computed once before the cascade
  loop. The restricted-ZIP3 check uses the shipped HHS list, not the
  in-dataset count: a restricted prefix is skipped regardless of how many
  records share it.

  Cascade decisions are recorded in a frozen `CascadeEvidence`
  dataclass (a `decisions` tuple, one label for each input row: `zip5`, `zip3`, `state`,
  or `suppressed`). Evidence is surfaced in `ExecutionResult.warnings` under
  `code="geo_generalize_cascade"` when at least one row was generalized past
  `zip5`, providing an auditable record of what happened to each row.

  Config validation runs at execution time, pre-mutation, fail-closed. Raises
  `PlanCompileError` on unsupported `type`, empty `cascade`, or missing
  `suppress`. Error codes: `geo_generalize_unsupported_type`,
  `geo_generalize_invalid_cascade`, `geo_generalize_missing_suppress`.

- **`us_zip3_population.parquet`** added to
  `src/decoy_engine/reference_tables/data/`. Loaded by `geo_generalize` via
  `load_table("us_zip3_population")`. Contains the 17 HHS-restricted 3-digit
  ZIP prefixes (geographic units with population below 20,000 per
  45 CFR 164.514(b)(2)(i)(B)). Schema: `id` (int64) + `zip3` (str), following
  the SP-06 schema convention.

**SP-08b carry-forwards (not yet built):**

- `geo_generalize` lat/lng to H3 generalization (requires the `h3` dependency).
- Additional `joint_mask` reference tables: NDC drug codes, MCC merchant
  category codes, and customer-provided reference path.
- D5 distribution-preserving strategies: entity-scoped `date_shift` and
  `bucket_perturb`.
- HIPAA-pack default wiring: automatic `geo_generalize` on ZIP columns shipped in SP-11.

### Added (SP-07 text_mask strategy, 2026-06-28)

- **`text_mask` mask strategy** (`src/decoy_engine/transforms/text_mask.py`,
  `src/decoy_engine/execution/_strategies/_text_mask.py`, SP-07 /
  P5.S.text_mask.1/2/3). Span-level PII masking for free-text columns: scans
  each cell with the STORM detector library (`iter_spans`) and masks only the
  PII-bearing spans, leaving surrounding prose intact. Registered in
  `SCALAR_HANDLERS` and available in all V2 mask pipelines. STORM is the single
  source of truth: any detector added to `_SPAN_DETECTORS` is automatically
  available to `text_mask` in the same release without a separate wiring step.

  Config surface (`provider_config:` keys):

  - `detectors` (list or null): detector IDs to run; null or absent runs all
    built-in span detectors. Unknown IDs are skipped silently.
  - `per_detector_strategy` (dict): per-detector strategy overrides. Keys are
    detector IDs; values are `fpe`, `faker`, `date_shift`, `redact`, or
    `passthrough`. Unspecified detectors fall back to `DETECTOR_DEFAULTS`.
  - `unmatched_span_policy` (str, default `redact`): controls text in each cell
    that no detector matched. See policy detail below.
  - `token` (str, default `[REDACTED]`): replacement token for the `redact`
    unmatched policy and for per-span `redact` strategy dispatch.
  - `min_days` / `max_days` (int, defaults -365 / 365): date-shift offset range
    for spans dispatched to the `date_shift` strategy.

  **TIER-1 vs TIER-2 detector reachability.** The `DETECTOR_DEFAULTS` table
  holds entries for 26 detector IDs, divided into two tiers based on whether
  `iter_spans` can reach them under the built-in path:

  - TIER 1 (11, fire automatically via `iter_spans`): `email`, `ssn`,
    `us_phone`, `us_zip`, `pan`, `iban`, `ipv4`, `icd10`, `npi`, `url`,
    `street_address`. These 11 detectors produce spans on every `mask_cell`
    call under the built-in path.
  - TIER 2 (15, NER/custom-only, NOT reached by the built-in path):
    `person_name`, `first_name`, `last_name`, `address`, `iso_date`, `us_date`,
    `eu_date`, `fax_number`, `cvv`, `mrn`, `health_plan_id`, `license_num`,
    `vehicle_id`, `device_id`, `biometric_id`. `iter_spans` never emits spans
    with TIER-2 IDs because name-hint-only regexes are intentionally excluded
    from `_SPAN_DETECTORS`. TIER-2 defaults in `DETECTOR_DEFAULTS` are active
    only when spans are injected via the `extra_spans=` parameter on `mask_cell`
    (for example, NER spans from `storm.ner.iter_ner_spans`).

  Under the built-in path alone, person names, free-text addresses, and dates
  are NOT masked, regardless of any `per_detector_strategy` settings for TIER-2
  detector IDs.

  **`unmatched_span_policy` and the passthrough leak caveat.** Text not covered
  by any detected span is controlled by this policy:

  - `redact` (default, safe): replace unmatched text with `token`. Treats all
    unmatched content as potentially undetected PII. Under this policy, TIER-2
    values (names, dates) that the built-in detectors miss are tokenized rather
    than leaking.
  - `passthrough` (operator opt-in, risk): pass unmatched text through unchanged.
    The engine emits a WARNING per cell stating that only the 11 TIER-1 detectors
    ran and that names, addresses, and dates not supplied via `extra_spans=` ride
    through in the clear. Use only when surrounding prose is known safe.
  - `replace_with_token`: replace unmatched text with the fixed sentinel
    `[UNMATCHED]`, distinguishable from per-span redaction tokens.

  **Cross-cell determinism.** Each matched span is keyed by
  `HMAC-SHA256(job_seed, matched_text)` (RFC 2104). The key depends only on the
  matched value, not on surrounding cell text, column name, or row index. The
  same SSN in two different cells always produces the same masked SSN.

  **Raw-value isolation.** `matched_text` is consumed only to derive HMAC key
  material and drive the strategy. It is never written to logs or evidence. A
  sentry test enforces this invariant.

  **Overlap resolution.** When two detected spans overlap, the leftmost span
  wins; ties on start position resolve to the longer match
  (leftmost-then-longest). An earlier spec draft described this as
  "longer-match-wins", which is imprecise: the primary sort key is start
  position, not span length.

  **Carry-forwards (not yet in SP-07).** Automatic NER wiring via a `ner:`
  config key on the column (intended to drive `storm.ner.iter_ner_spans` into
  the `extra_spans=` path to reach TIER-2 name/date spans) is designed in
  `storm/ner.py` but not yet wired into the column handler. Deferred to
  SP-16/SP-19. The `extra_spans=` injection path on `mask_cell` is available
  today for callers that supply spans directly. HIPAA-pack default wiring is
  SP-11. The `decoy text-mask explain` CLI subcommand is deferred to
  SP-16/SP-19.

### Added (SP-06 expression parser + reference tables, 2026-06-28)

- **Closed-vocabulary expression parser** (`src/decoy_engine/expressions/`,
  SP-06 / P5.INFRA.2). The `expressions.py` module is promoted to a package.
  The existing `safe_eval` / `BASE_GLOBALS` / `MASK_GLOBALS` / `make_mask_globals`
  API moves to `_safe_eval.py` and is re-exported without change; all callers on
  the `formula` strategy path are unaffected.

  A new Lark-backed closed-grammar parser ships in `_lark_parser.py` and
  `grammar.lark` (Pattern: Lark EBNF parser generator, lark-parser/lark, MIT).
  This is the expression evaluator that will power the `derived`, `case_when`,
  and `derived_aggregate` strategies (SP-10, not yet built).

  Public API:
  - `compile_expr(expr_string) -> CompiledExpression`: parses and validates once
    per column at pipeline-compile time. Raises `ValidationError` for any
    expression outside the closed set.
  - `evaluate(compiled, row_context) -> value`: evaluates a compiled
    expression against one row's values. `CompiledExpression` is immutable
    and safe to share across threads.

  Permitted operator set (the grammar is the complete and only security
  boundary):

  - Arithmetic: `+ - * / //`
  - Comparison: `== != < > <= >= in`
  - Logical: `and or not`
  - String: `concat(a, b)` (exactly two arguments)
  - Date: `days_between(start, end)` (returns integer days; accepts
    `datetime.date` or ISO-8601 strings)
  - Ternary: `value if condition else other`
  - Literals: integers, floats, double-quoted strings, `True`, `False`, `None`
  - Column references: bare identifiers (no dots, no dunders)

  Anything outside that set, including function calls other than `concat` and
  `days_between`, attribute access (`.`), subscript syntax (`[]`), `import`,
  and dunder identifiers, raises `ValidationError` at compile time before any
  row data is touched. There is no `eval()`, `exec()`, or dynamic code
  execution on this path.

  Two safety bounds are applied before the parser is invoked:
  - Maximum expression length: 4096 characters.
  - Maximum parenthesis nesting depth: 50 levels.
  String literal escape sequences are validated at compile time. Single-quoted
  strings are not in the grammar; use double quotes.

- **Reference-table loader** (`src/decoy_engine/reference_tables/`,
  SP-06 / P5.INFRA.3). A new package that loads static Parquet datasets for
  use by the `code_set` and `joint_mask` strategies (SP-08/09, not yet built).

  Public API:
  - `load_table(name, path=None) -> ReferenceTable`: loads a shipped table by
    name or a customer-provided Parquet at an explicit path. Raises
    `FileNotFoundError` when no shipped table exists for `name` and no `path`
    is given; raises `ValueError` when the file is unreadable or lacks the
    required `id` column.
  - `ReferenceTable.row(index) -> dict`: random access by zero-based row index.
  - `ReferenceTable.keyed_row(key_value) -> dict`: HMAC-SHA256-keyed
    deterministic row selection (see cross-version caveat below).
  - `ReferenceTable.row_count`: total rows.
  - `ReferenceTable.column_names`: column names in load order.

  Schema convention: every table must have an `id` column of type `int64`;
  enforced at load and raises `ValueError` otherwise. Rows are sorted ascending
  by `id` at load time. Domain columns follow (for example `zip`, `city`,
  `state` for the US ZIP table). Shipped tables carry `decoy_table_version`
  Parquet file-level metadata.

  Two public-domain tables ship in `data/`:
  - `us_zip5_city_state` v1.0: US 5-digit ZIP codes with city and state
    (USPS/Census ACS source; minimal 50-row foundation slice).
  - `vehicle_make_model_year` v1.0: vehicle make, model, and year
    (NHTSA vPIC source; minimal 50-row foundation slice).

  Customer-provided pathway: pass a Parquet file path as `load_table(name,
  path=Path(...))`. The file must follow the schema convention (`id` int64
  column plus domain columns). A version mismatch between the file's
  `decoy_table_version` metadata and the engine's expected version is logged as
  a WARNING; the table is still used.

  Keyed-access semantics and cross-version caveat: `keyed_row` reduces an
  HMAC-SHA256 digest of the key value modulo `row_count` to select a position
  in the `id`-sorted row order. Access is deterministic within a single table
  version. Adding or removing rows changes `row_count` and remaps the modular
  index; a given `key_value` will select a different row in a table with a
  different row count. Cross-version key stability is NOT guaranteed. This
  constraint must be revisited before `joint_mask` and `code_set` (SP-08/09)
  make cross-version stability assumptions.

### Added (SP-05 validator framework + quarantine_rows, 2026-06-27)

- **Job-level validator framework** (`src/decoy_engine/validators/`, SP-05 /
  P5.INFRA.4). A new top-level `validators:` block in the pipeline config
  declares which validators run after all column passes complete. Six built-in
  validators ship: `luhn`, `npi`, `iban`, `vin` (all delegate to
  `checksums.validate` from SP-04), `fk_intact` (every non-null child FK value
  resolves to a parent PK), and `no_orphan_children` (every child row has a
  non-null FK value). The two FK validators implement the parent-first DAG
  pattern of the SDV HMA1 method (Patki et al., IEEE DSAA 2016; method only, no
  SDV code is used: SDV is BUSL-1.1). `validate(outputs, config)` is the single
  entry point; it returns a frozen `ValidationReport` and never mutates output.
  The `ValidationReport` and per-finding `ValidatorFinding` are persisted to the
  evidence manifest under `quality_metrics["validation"]["validators"]`.
  Fail-closed by default: any validator failure raises `ValidatorFailedError`
  (exported from `decoy_engine.errors`) and fails the job. A warn-only override
  is deferred to a later sprint.

- **`quarantine_rows` config block** (`src/decoy_engine/quarantine.py`, SP-05 /
  P5.B). A new top-level `quarantine:` block accepts `enabled`, `output_path`,
  and `triggers`. When enabled with the `validation_fail` trigger, rows that fail
  validation are written to a JSONL file at `output_path` (one JSON object per
  distinct quarantined row, with `_quarantine_trigger`, `_quarantine_reason`, and
  `_source_table` metadata fields) and removed from the main output. The job
  continues and completes successfully. Deduplication: a row failing multiple
  validators appears once in the JSONL file; `total_quarantined` counts distinct
  rows removed, while `counts_by_trigger` tallies per finding and may sum higher.
  Quarantine state is persisted to the evidence manifest under
  `quality_metrics["quarantine"]` as a `QuarantineSummary`.

  Three fail-closed guards prevent silent data loss:

  1. `enabled: true` with an empty or whitespace `output_path` raises at config
     validation (caught by Pydantic `QuarantineConfig`) and again as a backstop
     in `apply_quarantine` for callers that bypass Pydantic. There is no silent
     row-drop.
  2. An unwired trigger (`format_error` or `mask_error`) raises at config
     validation. These are reserved names for future wiring; using one now would
     appear to quarantine rows but do nothing, a silent no-op. Rejected up front.
  3. A misconfigured FK validator (missing parent table or unknown parent column
     in the `relationships:` block) raises at `validate()` call time rather than
     mass-flagging every row.

  `format_error` and `mask_error` are reserved trigger names. They are not wired
  in SP-05 and will be rejected at config validation if used.

### Added (BF1 distribution-fidelity surfacing, 2026-06-26)

- **Opt-in fidelity report on the run path** (BF1, engine slice). The
  already-built `decoy_engine.quality` metrics
  (`compute_quality_report` -> diagnostic + value-identity fidelity +
  shape fidelity) are now wired into `run_pipeline` behind a new
  default-OFF kwarg `fidelity_report: bool = False`, with an optional
  `now_iso` passthrough for deterministic `generated_at` stamping. When
  ON, a per-mask-table `quality-report/v1` block is attached under
  `ExecutionResult.quality_metrics["fidelity_reports"]` (the free-form
  dict already plumbed to the platform manifest). It is REPORT-ONLY: a
  low fidelity score never fails the job. First slice is mask-kind
  tables, marginal-only (no joint columns); generate-kind tables are
  skipped. SECURITY: only the assembled, aggregate-only report is
  emitted (column names + kinds + scores); the intermediate
  distribution snapshots that carry category labels / raw values are
  consumed but never attached, pinned by a guard test. Default-OFF
  leaves the hot path byte-for-byte unchanged, so golden / compat-corpus
  fixtures do not move; no persisted-format or seed-protocol bump.
### Added (internal module hygiene, 2026-06-26)

- **`decoy_engine.identifiers` sub-import namespace** (F9). The identifier
  families (Ein/Mrn/Ndc/Npi/Ssn adapters, domains, and validators, plus
  `IdentifierError`/`IdentifierFormatError`) are now addressable via a focused
  module: `from decoy_engine.identifiers import EinValidator`. The top-level
  `decoy_engine` package keeps all 21 symbols as module bindings for backward
  compatibility, but they are no longer part of `decoy_engine.__all__`; the
  canonical import path is `decoy_engine.identifiers`. `BundlePool`,
  `PoolCache`, `CompositeAddress`, and `composite_city_state_zip` are similarly
  removed from `__all__` while keeping their top-level bindings.

### Changed (internal module splits, 2026-06-26)

No behavior or API change. Modules that exceeded the 600-LOC orchestration cap
were decomposed into private helpers. All external import paths are preserved.

- **`generators/columns.py`** (1333 LOC) split into `_distribution.py`
  (distribution-snapshot sampler methods, F11a) and `_formula.py` (formula
  column evaluation methods, F11a); both are private mixins folded into
  `ColumnGenerator` via multiple inheritance.
- **`storm/detectors.py`** (1356 LOC) split: regex catalog extracted to
  `_patterns.py` and detector validation helpers extracted to `_validators.py`
  (F11b).
- **`storm/profiler.py`** (999 LOC) split: column-shape classification helpers
  extracted to `_classification.py` and distribution-snapshot builders extracted
  to `_distributions.py` (F11c).
- **`plan/_compile.py`** (845 LOC) split: seed-envelope builder extracted to
  `_seed_envelope.py` and relationship/namespace graph builders extracted to
  `_graph.py` (F11d). `_compile.py` now sits below the 600-LOC cap and its
  allowlist entry has been removed.
- **`generation/synthesize.py`**: the one type-only function-body import
  (`collections.abc.Iterator`) hoisted to a `TYPE_CHECKING` block (F12). All
  other deferred imports in that module are real runtime imports and were left
  in place.

### Added (BF3 generation completeness, 2026-06-26)

- **Cross-column `formula` references in v2 generation**. A generate
  `formula` column carrying `references: [...]` (e.g. an `email` column
  built from `first_name`/`last_name` siblings) is now computed instead
  of returning all-null placeholders plus a "not yet supported"
  UserWarning. `generate_tables` runs a single declared-order in-memory
  post-pass (`_fill_referenced_formula_columns`) after every sibling
  column is finalized, delegating to the existing
  `ColumnGenerator.fill_referenced_formula_column`. It reuses the same v6
  per-row family derivation as the inline formula path, so there is NO
  `SEED_PROTOCOL_VERSION` / persisted-format change. `null_probability`
  applies to the computed values; a reference to a missing column logs a
  warning and yields nulls. LIMITATION: the post-pass is a single
  declared-order pass -- a referenced formula that reads a
  LATER-declared referenced formula sees that sibling's null placeholder
  (no multi-pass dependency resolver).

### Added (capability gaps, 2026-06-12)

- **Chunked mask execution** (WS4). New public API
  `run_mask_pipeline_chunked(config, chunks, *, table, engine_version)`
  streams one table through the engine chunk-by-chunk for inputs too
  large for memory. The contract is byte parity with a full-frame run,
  honest because chunked mode only admits VALUE-KEYED strategies (hash,
  fpe, redact, truncate, text_redact, date_shift, bucketize,
  passthrough -- each output cell a pure function of its input cell +
  config + seed). `check_chunked_compatibility` rejects shuffle,
  composite/nested, faker/categorical (pool state; deferred),
  relationship configs, and generate tables with typed codes. The plan
  compiles once from a first-chunk profile; every chunk runs the
  standard pandas adapter, so parity holds by construction.

- **Multi-parent FK support** (WS5). A child column-tuple may now declare
  FK relationships to multiple parent tables (polymorphic/shared-domain
  keys). The child resolves through each parent's source->masked map in
  DECLARED CONFIG ORDER, first hit wins; a row is an orphan only when
  absent from every parent map. Per-edge orphan policies on a shared
  child tuple must agree (new error `orphan_policy_conflict`).
  BEHAVIOR CHANGE: the S2-era `multi_parent_fk_unsupported` rejection is
  gone -- configs it used to reject now compile and run.

- **NER-backed text_redact** (WS2). New opt-in `ner` key on text_redact's
  provider_config (`ner: true` or `ner: {model: ..., entities: [...]}`)
  detects person names and locations via spaCy NER -- the two categories
  the regex span catalog deliberately cannot cover -- and merges those
  spans into the same leftmost-longest overlap resolution as the regex
  detectors (`iter_spans` gains an additive `extra_spans` kwarg). New
  optional extra `decoy-engine[ner]`; the model installs separately via
  `python -m spacy download en_core_web_sm`. New compile check row 13
  (`text_redact_ner_available`) rejects an ner-enabled config when spacy
  or the model is missing on this host (checks_passed grows 12 -> 13).
  Off by default; the no-ner path is byte-identical to before.

- **`statistical` generate type** (WS3). Samples synthetic columns from a
  `distribution-snapshot/v1` artifact (the existing quality/snapshot
  schema is the fitted model): histogram inverse-CDF for numeric
  (Devroye), weighted top-k for categorical with
  `other_mode: redistribute|emit`, year-bin sampling for datetime, and
  `condition_on` declared-pair conditional sampling from the snapshot's
  joint contingency tables (synthpop-style). Categorical columns require
  the explicit `allow_real_categories: true` disclosure opt-in (snapshot
  top_values carry real source values; DP is out of scope for v1).
  Per-row seeded (chunk-safe), pure-Python sampling (bit-stable).
  New compile check `statistical_columns` (row 12) validates config +
  artifact at validate time; `checks_passed` grows 11 -> 12.

- **`decoy_engine.unmask_pipeline` detokenization API** (WS1): inverts
  fpe columns of a masked output under the same config; per-column
  reversibility report. See the fpe re-keying entry under Changed.

- **Mimesis backend adoption completed** (closes the S7 evaluation that was
  built but never run). With the `mimesis` extra installed, five person
  providers (`person_name`, `person_first_name`, `person_last_name`,
  `person_full_name`, `person_email`) now bind to MimesisAdapter, 17-55x
  faster than Faker with checks 1-6 parity green. Without the extra,
  behavior is byte-identical to before. The other 6 candidates were
  rejected with evidence (speed or length/distribution parity); see
  `docs/mimesis-adoption-2026-06-12.md`. The extra is now pinned
  `mimesis>=19.0,<20` (evaluated on 19.1.0), and a seeded CI tripwire
  re-runs gating parity for adopted providers.

### Fixed (audit remediation, 2026-06-12)

Findings from the 2026-06-11 full-codebase audit. Behavior changes are
called out explicitly.

- **STORM residual-PII oracle is now source-aware** (audit C1, Critical;
  + H6). A column whose mask silently failed (output positionally
  identical to source) previously reported `severity='info'` on
  faker/formula/categorical/reference/date_shift strategies (a real
  leak shipped green). Detector-flagged columns are now compared
  positionally against the source frames and severity escalates to
  `fail` (substitution strategies at >=50% identity, value-reuse
  strategies at full identity, unconfigured columns at >=50% on a
  high-confidence hit). BEHAVIOR CHANGE: pipelines with partially-failed
  masks or verbatim-preserved unconfigured PII columns now exit 4 at
  `decoy storm integrity`. Shuffle's detector-hit baseline moved
  warning -> info (expected outcome) with a full-identity fail backstop.
  `ResidualPIIFinding` gains additive `source_identity_rate` +
  `source_compared` fields (schema stays `storm-post-mask/v1`).
- **text_redact null preservation** (audit H1): `pd.NA`/`pd.NaT` no
  longer leak into output as the literal strings `'<NA>'`/`'NaT'`.
- **composite_custom slot mapping** (audit H2): non-alphabetical bundle
  declarations no longer write every generated value into the wrong
  column on the pool/sampler path. Duplicate bundle column names are
  rejected (`composite_custom_duplicate_columns`). First composite
  pandas<->polars parity coverage added.
- **Pool build race** (audit H3): concurrent cache misses on the same
  deterministic identity now build exactly once (per-identity locks);
  divergent pool instances can no longer break determinism under the
  platform's async runner.
- **New compile check row 11, `non_poolable_provider_with_pool_backend`**
  (audit H5): `strategy: faker` on a poolable=False provider (e.g.
  `uuid`) is rejected at plan compile instead of crashing at run.
  BEHAVIOR CHANGE: `checks_passed` grows 10 -> 11 (no-profile 7 -> 8);
  consumers asserting the exact check set must update.
- **New public API `run_config_only_checks(config)`**: the profile-free
  compile-check subset for config-only callers (`decoy validate`).
- **Disguises carry a required dated `version`** (product rule: a
  disguise is the canonical legal artifact for its regulation; derived
  templates pin the version). All 8 bundles stamped `2026-06-12`.
  BEHAVIOR CHANGE: third-party disguise YAMLs without `version` no
  longer load.
- **HIPAA Safe-Harbor item Q is now honestly covered** (audit M2):
  biometric_id name hints gained photo/face terms (photo, photo_url,
  face_id, headshot, ...) so photo path/URL columns route to redact;
  the disguise states explicitly that image FILE CONTENT is out of
  scope. Stale header comments that disagreed with the disguise's own
  field_rules were corrected.
- **Relationship graph dedupes duplicate edges** (audit M1): indegree
  and parents_of/children_of bookkeeping no longer inflate when a
  relationship is declared twice.
- **Stable dtype labels across pandas majors** (audit M5/BL-2): pandas-3
  default-inference labels (`str`, `datetime64[us]`) normalize to their
  historical values (`object`, `datetime64[ns]`) in ColumnProfile and
  distribution snapshots, so USER-HELD snapshot baseline digests minted
  under pandas 2.x remain valid. pandas is now capped `>=1.5.0,<4`.
- **numexpr fallback surfaced** (audit L1): the silent numexpr -> python
  engine fallback on extension-array dtypes is logged through the
  engine logger instead of an unmonitored RuntimeWarning.
- **Capability matrix lists all 34 providers** (audit M3/BL-9): the
  generator walks the live registry instead of the Faker-only _CATALOG.
- New Hypothesis property suite `tests/property/test_mask_invariants.py`
  (9 properties x 400 examples) pinning null-preservation, determinism,
  namespace isolation, and per-strategy structural invariants.

### Fixed (remediation batch 1, 2026-06-26)

Targeted correctness and hardening fixes from the F-series findings register
(`docs/remediation-source.md`). Behavior changes are called out explicitly.

- **Typed `MaskKeyDerivationError` for FPE and date-shift key failures** (F15).
  `transforms/fpe.py` and `transforms/date_shift.py` previously raised a bare
  `RuntimeError` when the per-column key derivation failed, which escaped an
  upstream `except DecoyError` handler. Both now raise
  `MaskKeyDerivationError(DecoyError, code="mask.key_derivation_failed")`, so
  the failure is catchable at the engine boundary like every other typed engine
  error. The `.strategy` attribute names the originating strategy (`"fpe"` or
  `"date_shift"`). `MaskKeyDerivationError` is exported from
  `decoy_engine.errors`. BEHAVIOR CHANGE: callers catching bare `RuntimeError`
  on these paths must update to `DecoyError` or `MaskKeyDerivationError`.

- **Deterministic shuffle binds the column name into its derivation source**
  (F4). Before this fix, two shuffle columns sharing a namespace derived their
  permutation from `derive(job_seed, namespace, b"")`, so both received the
  same permutation and permuted in lockstep. That re-links values across columns
  that masking is meant to decouple: a privacy regression. The source is now
  `derive(job_seed, namespace, column_name.encode("utf-8"))`, so each column
  draws a distinct permutation. BEHAVIOR CHANGE: deterministic-shuffle output
  shifts for all columns. This fix bundles into the upcoming
  `SEED_PROTOCOL_VERSION` v6 bump (not yet bumped); do not assume v6 has landed.

- **`vault: true` fails at compile when `cryptography` is not installed**
  (F14a). A vaulted column without the `vault` extra (`cryptography` package)
  previously reached vault-write time hours into a run before failing. The plan
  compiler now rejects it immediately with
  `PlanCompileError(code="vault_requires_cryptography")`. Install the extra with
  `pip install 'decoy-engine[vault]'`. BEHAVIOR CHANGE: configs with
  `vault: true` that previously ran until vault-write now fail at compile.

- **NER model version mismatch raises at run time** (F14b). When
  `text_redact` is configured with `ner: true`, the spaCy model version is
  stamped into the plan at compile time. If the installed model version differs
  at run time, the engine now raises
  `StrategyError(code="ner_model_version_mismatch")` before any redaction
  runs, rather than silently producing different redactions for the same config
  and seed. Pin the model version or recompile the plan after a model update.
  Plans compiled before this version have no stamped version and skip the guard.

### Security / Changed (vault hardening F13, 2026-06-26)

- **Vault format bumped to `decoy-vault/v2`; per-chunk streaming encryption**
  (F13). BEHAVIOR CHANGE: vault files written by this engine use the new
  `decoy-vault/v2` format (magic `DCYVAULT2\n`) and are not readable by any
  prior engine version. v1 vault files are not readable by this engine. This is
  a pre-GA hard cutover: no vaults exist in the wild, so no migration is
  required at this point. The forever-readable rule begins at the first
  in-the-wild v2 vault.

  Format change: the file now contains an unencrypted JSON header (`format`,
  `seed_protocol_version`, `ambiguous_dropped`, `chunk_rows`, `chunk_count`)
  followed by a sequence of length-prefixed Fernet tokens, one per bounded
  chunk of up to 65 536 sorted entries.

  Privacy fix: `VaultWriter.write` now serializes and encrypts one bounded
  chunk at a time (F13). The previous implementation serialized the entire
  source-value table into a single Parquet buffer before encrypting it. That
  created a window where the full plaintext source-value table sat in heap
  as one unencrypted blob. The new path drops each chunk's plaintext
  immediately after encrypting it; the full-table plaintext blob is never
  materialized.

- **New typed error `vault_protocol_version_mismatch`** (F13). `load_vault`
  reads the unencrypted v2 header before any decryption attempt. If the
  header's `seed_protocol_version` does not match the running
  `SEED_PROTOCOL_VERSION`, it raises
  `VaultError(code="vault_protocol_version_mismatch")` with a message naming
  both versions. Previously a cross-version vault would surface as an opaque
  `vault_key_mismatch` (because the protocol version byte is mixed into the
  derived vault key). The new code is distinct from `vault_key_mismatch` (wrong
  seed, correct version). Cross-version unmask remains unsupported; F13 makes
  the error diagnosable. `unmask_pipeline` surfaces this code in its per-column
  error list alongside the existing vault error codes.

- **Single shared seed validator** (F5). `plan/_seed.py` is a new internal
  module containing `_normalize_job_seed` and `_normalize_job_seed_int`. The
  pipeline profile path (`execution/_pipeline.py`), the plan compiler
  (`plan/_compile.py`), and generation (`generation/synthesize.py`) all route
  through it. Previously the profile path accepted a bool seed
  (`isinstance(True, int)` is True in Python), so `seed: true` in YAML would
  seed `random.Random(True) == random.Random(1)` on the profile path while
  later being rejected by the compiler, producing a non-deterministic profile.
  Now rejected uniformly across all paths. BEHAVIOR CHANGE: a non-numeric seed
  passed to the public `generate_tables` now raises `PlanCompileError`
  (code `seed_not_numeric`) instead of `ValueError`; callers catching
  `ValueError` on that path must update to `PlanCompileError` or `DecoyError`.
  BEHAVIOR CHANGE: a config with no `seed` (or `seed: null`) now defaults to
  `0` on the profile path too, so seedless profiling is deterministic and the
  former "called without a seed" warning no longer fires; callers that relied
  on seedless runs drawing fresh entropy must set an explicit random seed.

- **Shared-state RNG removed from bare `MASK_GLOBALS`** (F16a). The three RNG
  bindings (`randint`, `choice`, `random`) are no longer present in the base
  `MASK_GLOBALS` scope. They were bound to the module-global `random._random`
  instance, so two formula strategies in the same job shared process-global
  random state: column B's output depended on column A's execution order and
  was non-deterministic across runs. The only supported RNG path is
  `make_mask_globals(rng)`, which binds a per-formula isolated
  `random.Random(formula_seed)`. BEHAVIOR CHANGE: a formula that calls
  `randint`, `choice`, or `random` against the bare scope now raises
  `InvalidExpression` (undefined name) instead of silently reading shared state.

### Fixed (generation determinism v6 rewrite, 2026-06-26)

Resolves findings F2 and F3 from `docs/remediation-source.md`. References the
F4 shuffle fix (shipped earlier on its own branch) that also rides the v6 bump.

- **`SEED_PROTOCOL_VERSION` bumped 5 to 6** (F2/F3). BEHAVIOR CHANGE: all
  synthetic-generation output and all masked output shift at v6. This is a
  pre-GA hard cutover; no plans or vaults exist in the wild, so no migration is
  required at this point. A v5 vault over a synthetic column cannot be unmasked
  under v6 (the regenerated seed diverges). The explicit cross-version vault
  protocol guard (error on mismatch instead of silently returning wrong values)
  is deferred to the vault-hardening work (F13); see
  `docs/compatibility-contract.md`.

- **Generate-path seed widened from 32 bits to 256 bits** (F2). The legacy
  `synthetic_column_seed` helper truncated every HKDF-derived key to 4 bytes
  (`int.from_bytes(b[:4], "big")`), leaving a 32-bit keyspace. The replacement
  `GenDeriveContext` (`generators/derivation.py`) resolves a full 32-byte
  column root via `derive_key("gen:" + fingerprint)`, consuming all 256 bits.
  `GenDeriveContext` is the public replacement; `synthetic_column_seed` is
  removed.

- **Per-row `seed + i` arithmetic replaced with per-family HMAC derivation**
  (F3). The old `column_seed + i` per-row loop meant column A (base `S`) and
  column B (base `S+1`) produced row-shift-identical seed sequences. The new
  `row_int(family, i)` method on `GenDeriveContext` derives each row's integer
  via a version-mixed HMAC keyed to the column root and RNG family, so adjacent
  columns never share seeds under any row shift.

- **Three RNG families now draw from disjoint sub-keys** (F3). `py`
  (`random.Random`), `np` (`numpy.random.default_rng`), and `faker`
  (`Faker.seed_instance`) each receive a distinct family key derived from the
  column root. Before v6, all three were seeded from the same truncated integer.

- **Generation mixes the protocol version byte into its HMAC** (F2/F3). The
  new `_gen_hmac` helper in `generators/derivation.py` mirrors the mask-path
  envelope in `determinism/_derive.py`: both mix `SEED_PROTOCOL_VERSION` into
  the HMAC input. The protocol version is now the single compatibility knob
  across both determinism roots; a bump re-keys both masked output and
  synthetic-generation output together.

- **V2 null-injection path unified to V1 numpy-vectorized mask** (F2/F3).
  `generation/synthesize.py` (`_apply_null_probability`) previously used a
  per-row Python `random.Random` reseed loop, which converged to the correct
  null fraction but did not produce the same null pattern as V1 (which uses
  `numpy.random.default_rng(column_seed).random(n) < null_prob`). Both engines
  now use the same numpy vectorized draw seeded from `GenDeriveContext.base_int
  ("np")`, so null-probability columns are byte-identical across the two
  generation engines.

- **New tests** (F6): subprocess byte-identity gate for `generate_tables`
  (`tests/unit/generation/test_synthesize_determinism.py`), cross-column seed
  independence tests, and a full `GenDeriveContext` contract suite
  (`tests/unit/generators/test_gen_derive_context.py`).

### Added

- **Generated engine capability matrix** (`docs/capability-matrix.md`, emitted by
  `scripts/gen_capability_matrix.py`). Reads the live registries (mask + generate
  strategies, synthetic providers, connectors + capabilities, STORM detectors,
  disguises) and writes a correct-by-construction reference. A `tests/sentry/
  test_capability_matrix.py` drift guard fails CI when a registry changes without
  the matrix being regenerated, so a new capability cannot ship without its docs.

### Added (F1 compatibility-corpus expansion, 2026-06-26)

- **`distribution-snapshot/v1` added to the cross-version compatibility corpus**
  (F1). The corpus (`tests/integration/compat_corpus/`) previously covered only
  `decoy-vault/v2`. It now also freezes a synthetic `distribution-snapshot/v1`
  artifact and verifies it through the real `load_spec` reader (numeric,
  categorical, and conditioned-joint branches) on every CI run. A schema-version
  tamper bite-test confirms the guard fires for this artifact kind. Every
  corpus artifact now stamps `seed_protocol_version`. Corpus version bumped to 2.

### Added (BF4 post-mask tests, 2026-06-26)

- **TDD synthetic fixture test suites for post-mask check runners** (BF4).
  Two pure-engine test modules exercise the behavioral contracts of the
  residual-PII scanner and FK-preservation checker, both shipped as part of
  Reframe-A. `tests/unit/storm/test_bf4_residual_pii.py` (12 test scenarios,
  374 LOC) covers failed-hash detection (S1), successful masking (S2),
  unconfigured PII columns (S3), redact failures (S4), multi-column mixtures
  (S5), non-PII columns (S6), and a security invariant asserting that report
  findings never leak raw cell values. `tests/unit/storm/test_bf4_fk_preservation.py`
  (15 test scenarios, 417 LOC) validates consistent masking (F1), orphan
  detection on inconsistent hashing (F2), null FK handling (F3), multi-child
  independence (F4), namespace routing (F5), composite FK tuples (F6), missing-
  parent error gracefully handled (F7), and the security invariant that findings
  carry no raw key material.

### Changed

- **Repository visibility flipped to public** (2026-06-02). Aligns
  with the OSS launch plan (memory: `OSS CLI launch` PO lock
  2026-06-01: "publish free Apache-2.0 decoy-cli + decoy-engine on
  PyPI"). Trigger for the flip: the `release-smoke.yml` workflow in
  the sibling `decoy` CLI repo needs to clone the engine from
  `git+https://github.com/louiskeep/decoy-engine@main` during the
  pre-publish window; cross-repo `git clone` of a private repo from
  inside a public-workflow runner fails with `could not read Username`
  (no TTY for the auth prompt). Making the engine public unblocks
  the cross-repo clone without introducing a PAT secret.
- Pre-flip pre-flight (working-tree only, 2026-06-02): LICENSE +
  NOTICE present and correct (Apache-2.0); no tracked secrets
  (AKIA*, sk_live_, password=, api_key=, private_key=); no tracked
  .env / credentials files; fixture CSVs are faker-generated
  synthetic data; logs are gitignored. Git history was not scanned
  for redacted secrets; if any historical leak surfaces post-flip,
  `git filter-repo` + force-push + immediate credential rotation is
  the recovery path.

### Added

- OSS.3 packaging metadata: PyPI Trove classifiers (Python 3.10/3.11/3.12,
  Apache-2.0 license, Topic taxonomy), keywords (data-masking,
  synthetic-data, faker, mimesis, pandas, polars, etc.), and the
  `[project.urls]` block (Homepage, Repository, Documentation, Issues,
  Changelog) surfaced on the PyPI sidebar.
- This `CHANGELOG.md` itself.

### Added (BF2 field-recognition harness, 2026-06-26)

Groundwork for a future ML column classifier (ML2+, gated and not built
here). Both additions are off the public run path and are intentionally
NOT re-exported from `decoy_engine.__init__`.

- **Regex-detector baseline harness + labeled fixtures** (`storm/eval/`,
  BF2/ML0). Five deterministic synthetic datasets with per-column
  ground-truth labels: `hipaa` (mrn, icd10, npi, health_plan_id),
  `pci` (pan, cvv, iban), `account_order` (account_id, order_id),
  `claim` (claim_id, service_date, amount), and `cryptic_header` (real
  PII under opaque column names). Identifier values (PAN, NPI, IBAN) are
  constructed with their real checksums so the structural detectors
  actually fire; the checksum-digit generators in `fixtures.py` are
  independent of `storm/detectors.py` to avoid "cheating" by sharing
  code under test. `run_baseline()` runs the registered detector set over
  all fixtures and returns a `HarnessReport` with per-field-type recall,
  precision, review-burden, and false-negative lists. Pinned
  misses at overall recall 0.8462 (11 of 13 PII columns): name-hint-gated
  health detectors (mrn, health_plan_id) miss entirely under opaque
  headers; content detectors (ssn, email, pan) stay header-agnostic and
  fire correctly; account_id is a confirmed false positive (the mrn
  detector claims generic account/acct identifiers by design). Read-only
  over the detector set; no run-path change.

- **Deterministic column feature builder** (`storm/features/`, BF2/ML1).
  `build_column_features(series, col_name)` produces a `ColumnFeatures`
  artifact: header tokens, inferred dtype, null/distinct/unique rates,
  char-class fractions, stdlib Shannon entropy (raw and normalized),
  per-detector regex weak signals (including checksum-gated rates for pan,
  iban, ipv4, icd10, npi), standalone checksum pass rates (no regex gate),
  and a `ShapeSignature` (dominant value mask, length stats). Reuses the
  profiler's four coarse classifiers (alphabet, casing, value-set-size,
  numeric-range) and the detector regex constants and validators so a
  detector change flows through automatically. Deterministic: content
  features sample `iloc[:200]` (matching the profiler's head-sample
  convention, never a random draw). `ColumnFeatures` is a separate
  artifact from `StormProfile`/`FieldStats` by design so it never
  crosses the persisted-format compatibility boundary.

### Added (ML-foundation measurement substrate, 2026-06-27)

Measurement gates for a future ML column classifier (ML2.2+). Scaffolding
is off the public run path and intentionally NOT re-exported from
`decoy_engine.__init__`.

- **Extended harness with F2, confusion matrix, and aggregate metrics**
  (`storm/eval/harness.py`, ML0/§A.1, §A.7). `run_baseline()` now
  computes per-type precision, recall, and F2 (β=2, recall-weighted per
  Presidio SpanEvaluator conventions). Aggregate metrics: macro-F2,
  weighted-F2 (corpus-prevalence weighted), balanced_accuracy (macro-average
  recall), entity-type confusion matrix (truth rows x predicted columns),
  and enumerated FP/FN lists identifying which columns false-positive or
  false-negative. This is the foundational evidence artifact proving where
  the regex detectors miss. The baseline report is frozen at
  `docs/v2/ml/baseline-report.json` with a regression-test gate
  (`tests/snapshots/test_ml_baseline_golden.py`).

- **StratifiedGroupKFold split scaffolding** (`storm/eval/split.py`,
  ML0/§A.3). Held-out split utility guarded against data leakage: group
  = the unique PII value string, so the same value cannot appear in both
  train and test. Prevents a future model memorising strings instead of
  learning column-shape patterns. `make_split_inputs()` converts labeled
  fixtures to `(X, y, groups)` for sklearn's `StratifiedGroupKFold`.
  Requires the optional `[ml]` extra (`pip install 'decoy-engine[ml]'`,
  pins scikit-learn >= 1.4, < 3). The regex baseline has no training phase
  and does not use this utility; it is scaffolding for ML2.2.

- **Confidence bands and per-column latency benchmark** (`storm/eval/bands.py`,
  ML0/§A.4). Three operational confidence bands for STORM field-recognition
  suggestions: high (precision >= 0.95), review (0.70 <= precision < 0.95),
  low (precision < 0.70). Thresholds calibrate to the regex baseline
  precision (not probabilistic model outputs; calibration deferred to ML2.2).
  Includes per-column latency micro-benchmark (target: < 50ms dev-tier budget).

- **Privacy test for baseline artifact** (`tests/privacy/`,
  test_no_raw_values_in_baseline_report.py, ML0/§B.4). Asserts no raw PII
  cell values in the frozen baseline report or feature dicts, a guard
  against accidental training-data leakage into version-controlled artifacts.

### Added (ML3 field classification and provenance, 2026-06-27)

Production column-type classification and manifest integrity features built
on the ML1/ML2 foundation. Gated by the `[ml]` optional extra; off by default.

- **ML3.1: `classify_fields()` public function** (`storm/model_pack/classify.py`).
  Entry point for LightGBM-backed field-type classification: loads the model pack
  via `ModelPackLoader`, builds ML1 aggregate column features, and returns per-
  column predictions with calibrated confidence scores and operational confidence
  bands (high/review/low). Output contains metadata only; no raw cell values are
  included (privacy invariant per ml-benchmarking-and-privacy.md §B.4). Returns
  `None` (never raises) when ML is disabled (`DECOY_ML_DISABLED=1`) or the pack
  is missing/corrupt, so callers can fall back to the deterministic regex baseline.
  Deterministic: given the same `DataFrame` and pack, always returns identical
  results. The platform's HTTP classify-fields endpoint and review UI consume this
  function (ML3.3, frontend lane).

- **ML3.2: HMAC-SHA256 provenance signing** (`storm/model_pack/provenance.py`).
  New functions `sign_manifest()` and `verify_manifest()` bind manifest integrity:
  canonical-JSON payload (all fields except `manifest_hmac` itself) is signed with
  HMAC-SHA256, binding the weights file hash, eval report hash, feature schema
  version, and pack identity. Uses stdlib `hmac` + `hashlib` (established keyed-hash
  primitive used throughout the engine). The `ModelPackLoader` enforces signature
  verification when a signing key is configured via `DECOY_PACK_SIGNING_KEY` env
  var (hex-encoded 32 bytes): unsigned packs rejected, tampered manifests detected
  via constant-time comparison. Without a key, packs are accepted with a warning
  (forward compatibility for development/testing). Production signing-key source is
  escalated (see Sprint C hand-off); key management not configured in this module.

### Added (SP-01 perf guard coverage, 2026-06-27)

- **PERF.BASE.3 guard coverage restored for the V2 baseline** (`tests/perf/`,
  SP-01). The guard suite deleted in b9b73e1 (when the engine became V2-only)
  is restored against the V2 substrate. `test_baseline_schema.py` (6 tests)
  pins `meta.schema_version`, the `["pandas", "polars"]` substrates
  declaration, 11-strategy x {small, medium} coverage, all required top-level
  and substrate timing fields, and the p95 >= p50 sanity invariant against
  `tests/perf_fixtures/engine-v2-baseline.json`.
  `test_baseline_reproducibility.py` (2 tests) runs a subprocess dual-run on
  mid-band cells (date_shift, hash) and asserts the polars p50 values land
  within 3x of each other: a harness-sanity check that a broken or
  non-deterministic benchmark script surfaces in CI. The 3x bound is
  deliberately loose and is NOT the regression gate. The throughput regression
  gate is `scripts/compare_baselines.py`, which flags any cell more than 5%
  slower than the committed baseline JSON. `docs/v2/perf/engine-v2-baseline-report.md`
  is the accompanying baseline report (human-readable table of checks and caveats).
  These tests run under `pytest -m "not benchmark"` (the `perf` marker is not
  excluded from the CI regression gate).

### Added (SP-04 checksums + FPE valid-by-construction, 2026-06-27)

- **`decoy_engine.checksums` check-digit registry** (SP-04 / P5.INFRA.1).
  New module `src/decoy_engine/checksums.py` exposes a uniform pair of
  functions for seven structured-identifier schemes:
  `validate(scheme, value) -> bool` and `calc_check_digit(scheme, body) -> str`.
  Schemes and backing implementations: `luhn` (python-stdnum 2.2, Luhn 1954),
  `npi` (hand-rolled per CMS NPPES check-digit spec; enforces the 1/2
  leading-digit NPPES allocation rule), `iban` (python-stdnum 2.2 stdnum.iban,
  ISO 13616 / ISO 7064 mod-97), `vin` (hand-rolled per NHTSA 49 CFR Part 565 /
  ISO 3779), `isbn13` (python-stdnum 2.2 stdnum.isbn via GS1 EAN algorithm),
  `ean13` (python-stdnum 2.2 stdnum.ean), `gtin` (python-stdnum 2.2 stdnum.ean;
  covers all four GTIN lengths 8/12/13/14). `python-stdnum >= 2.2` is now a core
  dependency declared in `pyproject.toml`.

- **FPE `checksum:` parameter: valid-by-construction masked identifiers**
  (SP-04 / P5.INFRA.1). `transforms/fpe.py` and
  `execution/_strategies/_fpe.py` accept a new `checksum: <scheme>` config key.
  After the Feistel permutation rewrites the value body, the engine recomputes
  the check digit in place. The masked value is valid for the named scheme by
  construction, in both the forward (mask) and inverse (unmask) directions.
  Determinism is preserved: the same input, key, and scheme always produce the
  same output. `checksum:` takes priority over `validate_luhn:` when both are set.

  Schemes valid-by-construction in FPE mode: `luhn`, `npi`, `vin`, `isbn13`,
  `ean13`, `gtin`. Scheme-specific constraints applied at permutation time:
  NPI output pins the 1/2 NPPES leading digit; VIN constrains the permutation
  to the VIN alphabet (A-Z excluding I/O/Q, plus digits 0-9); ISBN-13 pins
  the 978/979 GS1 prefix.

  Three fail-closed behaviors (no silent passthrough of unmasked data):

  1. `iban` in FPE mode: `checksum: iban` raises
     `PlanCompileError(fpe_checksum_iban_unsupported)` at plan-compile and
     `FpeChecksumError` at runtime. Per-country BBAN structure enforced by
     `stdnum.iban.validate` cannot be satisfied by a format-preservation
     permutation. `checksums.validate("iban", ...)` and
     `checksums.calc_check_digit("iban", ...)` still work for validation-only
     use cases; only FPE checksum mode is unsupported for IBAN.

  2. Unknown scheme: a `checksum` value not in the known-scheme set (for example
     a typo) raises `PlanCompileError(fpe_checksum_unknown_scheme)` at compile.
     There is no silent fallback to plain FPE.

  3. Incompatible charset: a column whose configured charset cannot represent
     the scheme's required alphabet (for example `checksum: vin` with a
     digits-only charset, missing the letter characters VIN requires) raises
     `PlanCompileError(fpe_checksum_charset_incompatible)` at compile. This
     prevents a silent no-op where values would pass through unmasked because
     they fail the per-scheme minimum-body-length guard at runtime.

  `FpeChecksumError` (new typed error) is exported from `decoy_engine.errors`.

## [0.1.0] - 2026-06-02

The first publishable cut of the engine. Not yet pushed to the real
PyPI index; first publish lands with OSS.7.

### Added

- **FC-1 (mixed mask + generate)**: a single PipelineConfig can now
  declare both mask-kind tables (with `columns:`) and generate-kind
  tables (with `generate_columns:`) in one config. The top-level
  `mode:` discriminator is gone; per-table kind is inferred from
  `columns` vs `generate_columns` presence. The new
  `decoy_engine.run_pipeline` entry sequences generate -> merge ->
  mask in one call and returns an `ExecutionResult` whose
  `table_kinds: dict[str, "mask" | "generate"]` carries the per-table
  classification for manifest stamping.
- **FC-2 (self-FK end-to-end verification)**: golden fixture
  `tests/fixtures/golden/self_fk/` (50-row employees table with
  manager_id self-FK + 5 root nodes + 1 orphan) plus 4 e2e cells +
  1 invariant cell + the degenerate-case `parent_col == child_col`
  cycle-rejection pin. No engine source code change; the verification
  doc's trace proved correct.
- `classify_table_kinds(config)` top-level export: returns
  `{table_name: "mask" | "generate"}` for every table in the config.
  Used by the platform's preview helper to slice mask sources + cap
  generate row_counts independently.

### Fixed (from QA review docs/qa/review-2026-06-02-fc1-mixed-mode-engine.md)

- Finding 1 (HIGH): `_topo_sort` in `generation/synthesize.py` used
  recursive Python DFS. Reference chains >~1000 generate tables hit
  the default recursion limit and crashed with `RecursionError`.
  Replaced with iterative DFS that uses an explicit (node, parent
  iterator) work stack.
- Finding 2 (HIGH): the validator at
  `config/_pipeline.py::_reference_graph_valid` admitted a
  generate-child -> mask-parent reference (the engine docstring said
  runtime resolution was V2.1), but `synthesize.py::generate_tables`
  raised a plain `ValueError` on this case at runtime, which the
  platform's typed-exception handler did not catch -> the job hung
  in `running` forever. Post-fix the validator rejects at submit time
  with a "deferred to V2.1" message.

[Unreleased]: https://github.com/decoy-data/decoy-engine/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/decoy-data/decoy-engine/compare/v0.1.0...v0.4.0
[0.1.0]: https://github.com/decoy-data/decoy-engine/releases/tag/v0.1.0
