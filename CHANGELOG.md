# Changelog

All notable changes to the `decoy-engine` package land here. The engine
ships inside the signed `decoy` CLI bundle, not from PyPI.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Engine versions are independent of the CLI's version; each CLI release pins
the exact engine it was tested with (`decoy-engine==X.Y.Z`).

This file holds the newest 10 releases. The releases from 0.28.15 down to 0.1.0 are in
[docs-history-2026-12](https://github.com/decoy-data/decoy-engine/blob/docs-history-2026-12/CHANGELOG.md).
A release that leaves this file later is in the file at its release tag, such as
[v0.28.25](https://github.com/decoy-data/decoy-engine/blob/v0.28.25/CHANGELOG.md), as the notes stood
when that release came out. A correction made to a section after its release is not in that tag, so a
trim that drops a corrected section needs a new archive tag first.

## [Unreleased]

## [0.28.34] - 2026-12-31

### Breaking for consumers

- a `derived_aggregate` `sum`, `mean`, `min` or `max` over a column it cannot calculate with, text among them, is refused (`plan/derived_aggregate_needs_type`), as is a whole-number `sum` past the 64-bit range (`plan/derived_aggregate_total_out_of_range`).

### Fixed (aggregates need a column type, AGGREGATE-TYPES, 2026-12-31)

`sum` and `mean` of `derived_aggregate` take numbers, `min` and `max` also dates. Declare the source column `as integer`
or `as decimal`, for `min` and `max` also `as date`. `count` takes every column. New reason code:
`plan/derived_aggregate_needs_type`.

A generate aggregate over a number generator calculates with numbers: the `sum` of 1, 2, 3, 4 is 10, and its
column has a number type. The source column does not change.

On a generated column, `output_type: int` or `decimal(n)` makes an aggregate calculate with the numbers, also over text.
`min` and `max` take generated dates (`windowed_date`, or `output_type: date`), `sum` and `mean` refuse them.

A generate aggregate reads a column with an `output_type` as the job writes it.
A `sum` is exact over the whole numbers it reads; one past the 64-bit range is refused (`plan/derived_aggregate_total_out_of_range`).
Blank cells are left out of every aggregate, also in a date column or a dictionary column.

### Fixed (key check out of memory, KEY-CHECK-MEMORY, 2026-12-31)

A key check that runs out of memory blocks the run under its own reason,
`post_scan/check_out_of_memory`, in every post-scan mode, and publishes nothing. So does a failure to
get memory while counting the inputs. The message names memory, and names a larger memory budget
(`--max-memory`) only when the check had less than it can use. With post-scan integrity on, the file
of set-aside rows is written after the check has passed, under `warn` too.

Orphans are counted in parts, by a hash of the key, so the check needs less memory on a large linked
job. Counts do not change. One key that makes up most of a large child table, or a parent too large
for the check's limit, can still end in the memory reason.

## [0.28.33] - 2026-12-31

### Breaking for consumers

- `run_pipeline_isolated` with `mem_cap_bytes` on macOS refuses before a child starts.
- A run with a sink that writes declared columns in chunks returns those tables empty in `ExecutionResult.outputs`; read them from the sink.
- A `group_key` whose group column is empty in every row has the Arrow type `string` when written in chunks, and `null` when written as a whole table.

### Changed (declared text, whole-number and date columns write in chunks, STRING-STREAMS, 2026-12-31)

A job whose declared columns are all `string`, `integer` or `date`, with `error_policy` `fail` or
`null` and no `output_format`, is eligible to write its output in chunks, and does so when the sink
and the other routing conditions allow it. `execution_mode='stream'` accepts such a job. A job of
several unlinked tables writes them one by one when every table of the job is eligible; otherwise it
holds its tables in memory. In an `auto` run that splits such a job, the memory estimate can leave
out an input that is then read whole.

The values and counts of a finished run match a whole-table run. A bad value on a late row publishes
nothing. The partial counts of a run that stops on a bad value go up to that block, and with bad
values in several columns or tables either may be named.

### Fixed (memory probe on macOS, MAC-PROBE, 2026-12-31)

A hard memory cap on the isolated worker needs Linux. On macOS the sample probe runs without one and
returns a measured number, so it can admit or refuse a job. `run_pipeline_isolated` with
`mem_cap_bytes` refuses there with `runtime/isolated_memory_cap_unsupported`.

## [0.28.32] - 2026-12-31

### Breaking for consumers

- A column made by a `derive` transform from a column that the run changes or removes needs its own entry under `columns` (`plan/derived_column_needs_entry`).

### Added (entry for a new column, DERIVE-ENTRY, 2026-12-31)

A `derive` target needs its own entry under `columns` when it is made from a column that Decoy changes or removes. Give
it a rule, or `passthrough` to keep the values as made; a kept one gives the warning `derived_passthrough_of_hidden`.
`decoy_engine.verification.derived_target_notices(config)` returns those warnings without running the job.
New reason codes: `plan/derived_column_needs_entry`, `warning/derived_passthrough_of_hidden`.

## [0.28.31] - 2026-12-31

### Breaking for consumers

- a table, column, reference, namespace or layout name that holds `scheme://user:password@` with anything after it, also inside the name, is refused with `config/name_holds_password`, not only one that begins with it

### Changed (names that hold a password URL, NAMES-PW, 2026-12-31)

A name such as `source https://user:pw@host/x` is refused at every place where a name that
begins with such a URL was refused. Not refused: a name that ends at its only `@`. Inside a name
the URL ends at white space or at the quote that opened it. A URL with only white space or
`jdbc:` before it counts as at the start. A URL without a password, an e-mail address,
`user@host`, times and ratios are allowed. Rename the column or table.

`unmask` says that the vault dropped a key only for a column that has masked values left.

## [0.28.30] - 2026-12-31

### Breaking for consumers

- `unmask_pipeline` without `vault_origin` returns a value of a `hash` column only when the hash of its normal form is the masked cell.

### Fixed (unmask checks the hash before it restores, UNMASK-HASH-CHECK, 2026-12-31)

Without `vault_origin`, `unmask` now hashes each value from the vault again and returns it only
when the hash of its normal form is the masked cell. A cell that does not match stays masked and is
counted in `left_masked`; the column report says how many. Two spellings of one text have one
normal form. The check takes about 16 to 26 seconds for each million distinct values.

Without `vault_origin` two kinds of value stay masked: a child key that spells its parent's number
another way (`1.2` under `1.20`), and a timestamp with digits below a microsecond. Pass `"stated"`
when you know the vault belongs to the files.

### Changed (record inputs, refusal texts and one reason, SMALL-POINTS, 2026-12-31)

An input fingerprint of an evidence record can carry `format` and `layout`, as an output does. A
record without them reads and writes as before. A reader from before this change accepts such a
record and keeps the keys in its raw payload, but its default export withholds the record and its
writer refuses the keys.

A declared type that lacks `parse_format` or `logical_type` says which one to add, with an
example, and an unknown format id lists the ids that the setting takes. The advice for a type
mismatch names no engine file, and says that no column can be declared true/false.

`decoy/atomic_write_failed` is a registered reason. The engine does not raise
it.

## [0.28.29] - 2026-12-30

### Breaking for consumers

- a table, column, reference, namespace or layout name that begins `scheme://user:password@` with anything after it is now refused (`name_holds_password`); rename the column or table.
- `unmask_pipeline` with a vault needs `vault_origin="proven"` or `"stated"` for every vaulted column that a full-length `hash` alone did not make, and raises `runtime/vault_origin_unproven` without it
- the status `vault_reversed` is given only with `vault_origin="proven"`; code that matches it must also accept `vault_reversed_unverified`
- `collect_vault_entries` also yields entries whose original is `None`, for a masked value of a row without an original; code that reads each original as text must skip or keep them apart
- a CSV source that cannot be read raises `PipelineValidationError` with a `source_file.*` code; callers that matched `chunked_passthrough_value_unrepresentable`, `capacity_source_unprofilable`, a strict-policy `FileAccessReadError`, an `EmptyDataError` or a parser error for these must match the new codes.

### Changed (a name that holds a password is refused where it comes in, NAMES, 2026-12-30)

A validated or compiled config, source headers, names files, footers and supplied tables as a run
or a profile prepares them, profiled frames, scan and subset sources, review decisions and the
exact and DP fit refuse a name that itself begins `scheme://user:password@`, with
`config/name_holds_password` and a position, never the name. The config parsers report it as
`PipelineConfigError`. SQL discovery, policy expansion, unmask and standalone validators do not
check yet.

### Fixed (interrupted staging removal, SUBSET-STAGE, 2026-12-30)

An interrupt that arrives while a failed run removes its staging folder, in `subset` or any other
output staged as a folder, waits until the removal has ended. It is then raised even if the file
system refused the removal, with the run's own error behind it.

### Changed (unmask asks where a vault comes from, UNMASK-VAULT-ORIGIN, 2026-12-30)

A vault does not record which run wrote a file, so `unmask_pipeline` now takes what you know as
`vault_origin`. Pass `"proven"` when the run that wrote one `decoy-publication/v2` record also
collected the vault, and the record matches the bytes of the masked file, of the vault and of the
pipeline file and lists the file at the target path of its table. Pass `"stated"` when you only
know it; a vault filled by hand, or one `VaultWriter` that recorded several runs, is `"stated"`.
Without either, only columns come back that the config shows a full-length `hash` wrote in every
cell (no `when:`, passthrough parent key or kept orphans), and any other vaulted column that holds
a value is refused with `runtime/vault_origin_unproven` before anything is returned. That rule
assumes that the vault comes from this pipeline: another one that used the same secret and
namespace on data that already held these tokens can have recorded something else. The new status
`vault_reversed_unverified` marks values that are not proven, and each column report counts
`restored` and `left_masked` cells. A new vault drops a masked value that a row without an
original also received. The vault file format is unchanged.

A caller can pass `pipeline_sha256` to `DeliveryStage.open` or `PublicationRequest`. The
publication record then carries it as `decoy-publication/v2`, and an existing
record of the same result with another digest is a conflict. A different result keeps its outcome:
a conflict under the same operation id, an occupied target under another one, or a commit that is
not visible in an uncertain recovery. Without the digest
the record is `v1` as before.

Text comes back in one Unicode spelling per token: two spellings of one text, or two UTC offsets
of one instant, share a token.

### Fixed (cloud CSV row count and compressed reads, CSV-REASONS, 2026-12-30)

A cloud CSV that starts with blank lines counts its rows as the same file without them, and is
counted line by line when the first read reaches its end. A compressed source closes its unpacked
stream. A `compression` value that pandas does not know is no longer reported as a damaged archive.

### Changed (typed reasons for a CSV source that cannot be read, CSV-FAULT-REASONS, 2026-12-30)

A CSV source that cannot be read now gives a typed reason and the table (`PipelineValidationError.table`, as the name policy shows it; empty for a cloud source that has no table):

- `config/source_file.empty`: the file holds no data. A headerless file with no rows gives this too; it gave `source_file.column_count_mismatch`.
- `config/source_file.not_utf8`: the file is not UTF-8 text.
- `config/source_file.damaged_compressed`: a compressed file is damaged or cut short, or an archive holds more than one file.
- `config/source_file.unterminated_quote`: a quoted field has no closing quote. A headerless file gave `source_file.column_count_mismatch`.

The same reasons come from local reads, the cloud CSV readers, the capacity estimate and a run. `scan_sources` sets `table` on every `PipelineValidationError` it passes on. A NUL byte, a lone carriage return and a row with too many fields keep their codes. A row with too few fields is still accepted in a file with a header row.

### Fixed (names in scan, file and generation errors, NAMES, 2026-12-30)

The errors for a source that cannot be read, a denied or unreadable file, a fixed-width cast or
width fault, a snapshot's joint or high-cardinality refusal and a pool that runs out show a table
or column name only when it is a plain name, and `<name>` otherwise. A plain name is shown as
before. A name longer than 128 characters or with a character that does not print is shown as `<name>` too.
The fixed-width writer's missing, extra and duplicate column lists follow the same rule. A strict file handle's `display` hides such a name the same way, so reader messages that
print it do too. `ScanSourceError.table` holds the name as shown.

## [0.28.28] - 2026-12-30

### Changed (faster own-value check for text columns, OWN-VALUE-SPEED, 2026-12-30)

Masking a text column with `faker` is faster. The check that a masked value differs from the row's
own source value now runs in bulk for plain text, instead of one row at a time in Python. A
10-million-row job with six `faker` columns takes less than half the time. The masked values are
the same as before, byte for byte. Text with non-ASCII characters, number-like text, odd spacing
or control characters is still checked one row at a time.

### Fixed (names in config refusals, NAMES, 2026-12-30)

A config refusal shows a table, column or reference name only when it is a plain name, and
`<name>` or only its position otherwise. A plain name is shown as before.
A problem's location stops before a key that is not a plain name, at its parent (`sources`).

### Fixed (functions in a masked table's filter and derive, F04, 2026-12-30)

A `filter` or `derive` of a masked table has no `concat()`, `if()`, `case_when()`, `slice()` or
`days_between()`. Each is refused before the run, with a text that says what to write: join text with `+`, keep part of a text with the `truncate`
strategy, change only some rows with a rule's `when:`. None of them ran there before.
A refused expression of a `derived` column gives one error with a fixed text.

### Fixed (the column type that a scan shows, F14, 2026-12-30)

A saved scan showed `mixed` for a text column with an empty cell and for a Parquet decimal
column. It now shows `string`, `decimal` or `boolean`. Profiling, detection and `init` work as
before.

### Fixed (pre-run refusals say what to change, F09, 2026-12-30)

The texts for a CSV source without `has_header`, for a listed column that the source does not
have and for a `post_scan` setting that has no effect now say what to change. The refusal for a
missing column carries its place as the error's `path`.
The path gives, by list positions, where the config declares the column: its `columns` entry, a `drop_column`
transform or a relationship child.

### Fixed (where a generate column is refused, F07, 2026-12-30)

A config refusal about a generate column now ends with the table and column names. A name that
is not a plain name, such as a connection string, is left out. A `reference`
column that names a table or column the config does not have is refused at
`tables[i].generate_columns[j]`, where the refusal had no location.

### Fixed (single quotes in a generate column, F03, 2026-12-30)

A `derived` column's expression reads text in single quotes, such as
`concat(tier, '-', customer_id)`, as `when:` and `where` do. Single quotes hold the text as
written, with no quote and no backslash in it. Write such a text in double quotes.

## [0.28.27] - 2026-12-29

### Breaking for consumers

- a run with `pre_scan.on_findings: fail` can now stop on a decimal column of whole numbers that it passed before.

### Fixed (masking phase reported on every lane, MASK-PHASE, 2026-12-29)

Progress events, telemetry spans and the run record now report the `mask` phase for jobs that the
compiled native package runs, which had no `mask` entry before. In a run that masks a chunked table
beside others, the entry for the tables masked together was missing; it is now there.

### Changed (detectors read whole decimals, INIT-STARTERS, 2026-12-29)

A decimal column whose values are all whole numbers, such as an ID that a database exports as `321549876.00`, is now
judged like the whole-number column it is. Scan, `init` and the checks before and after a run can name it as an SSN,
phone number, card number or another kind. A column with any fraction is judged as before.

A column of whole amounts can be named too, in the same way the same column of integers is. A card number in a decimal
column gets `redact` from `init`, because `fpe` cannot read decimals. If only a model finds it and the column name gives
no hint, a column of different values gets `hash`.

To let a run pass, give the column a masking strategy, or confirm that it stays as it is. `decoy validate` prints the
entry for each finding. In YAML:

```
post_scan:
  dismissed:
    - {table: orders, column: amount, detector_id: us_zip, source: regex, strategy: passthrough}
```

`strategy: passthrough` is for a column that has a rule, also for the rows that a `when` leaves as they are. For a
column with no rule, leave `strategy` out. `detector_id` is the kind the check names.

### Fixed (init keeps a decimal key, INIT-STARTERS, 2026-12-29)

`decoy init` wrote `redact` for a key that a Parquet file stores as a decimal, so every key became one value. It now
writes `hash` where it does for an integer key: the column is named like a key, or every value is a whole number and the
values look unique. For a decimal with places, the second rule needs `init` to read the whole file. The masked keys stay
different and join between Parquet files that store them with the same number of decimal places. The note beside the
column says how a CSV file can join it.

A column that holds a kind that must be removed, such as a card security code, gets `redact` also when another table has
a column of the same name.

### Fixed (disguise summaries, DISGUISE-SUMMARIES, 2026-12-29)

- The summaries of the `ccpa`, `default`, `ferpa`, `gdpr`, `pc` and `sox` disguises say what their rules cover. `ccpa` replaces email addresses, US phone numbers and IPv4 addresses and hashes none of them. `ferpa` has no rule for grades. `gdpr` shortens ZIP codes and shifts dates. `sox` has no rule for pay amounts. The phone rules match US numbers. These six disguises are version `2026-12-29`. Their rules and your masked output are unchanged.

### Added (the kind of a type mismatch, TYPE-PROBLEM-KIND, 2026-12-29)

- `PlanCompileError` and `TransformError` have a new attribute, `problem`. For `when_literal_type_mismatch` and `expression_literal_type_mismatch` it is a string from the closed list `decoy_engine.reasons.TypeProblem`, for example `"text_with_number"`. For any other refusal it is `None`.
- `decoy_engine.reasons.type_problem_text(problem)` gives the fixed text of a kind: what is wrong and what to write. It holds no name and no value of yours. The text for quoted text beside a number column also says how to find a word such as `n/a`, the one for a timestamp says when to add an offset, and the one for `None` says how to find the rows without a value.
- A type mismatch that shows only when the transform runs now says what to write, as the check before the run does.
- `TypeProblem` and `type_problem_text` are experimental: they may change in a minor release.

### Changed (faster determinism check, DETERMINISM-SPEED, 2026-12-29)

- The check that pooled Faker values stay the same takes about half the time. Its worker process bypasses the initializers of four packages (`decoy_engine`, `.config`, `.generation` and `.generators`). Two helpers of `decoy_engine.generation.pool` now import their config functions when they are called. `import decoy_engine` loads what it loaded before, and no output changes.

## [0.28.26] - 2026-12-29

### Breaking for consumers

- an option on a later column of a composite group (`coherent_with`) now counts, so such a config can get new masked values once. Two different values for one option of a group are refused (`plan/composite_wiring_inconsistent`), and so is a foreign key between two groups with different options (`plan/relationship_child_rule_differs`): write one value, the same in both groups. A `keep` list stays on every masked member of an address group
- a word such as `NA`, `n/a` or `null` in a CSV column with a `logical_type` is text, no longer an empty cell; to keep it empty, list it in `sentinel_to_null`
- `run_pipeline_isolated` refuses a job that draws from a registered Faker function (`plan/isolated_function_not_carried`): call `run_pipeline`, pass `isolate=False`, or remove the function; the refusal also covers a function for an optional pool of `composite_person` that the job does not ask for, and a generated `faker` column of a type that only its own locale has
- a `monotone_walk`, masked or generated, gives new values for a group whose value text or group changes: a whole float below 2^53 (such as `101.0`, now written `101`), an integer that was read as a float (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell), and rows with no group value. A float such as `1.5` keeps its walk. A `group_key` over a float `group_by` writes a whole value below 2^53 as an integer (`101.0` is written `101`), so its key changes: mask tables that share these keys again together

### Fixed (every option of a composite group counts, GROUP-OPTIONS, 2026-12-29)

- An option of a composite group counts on whichever column of the group it stands. Before, only the
  options of the first column counted, and the others were ignored without a message. For example,
  `domain_pool: [corp.test]` on the `email` column of a `composite_name_email` group had no effect when
  `first_name` came first. Now the addresses end in `corp.test`.
- Such a config gets new masked values once. To keep the old values, remove the option that had no
  effect. A default value on a later column changes the plan hash and not the masked values.
- Two columns of one group that write one option with different values are refused, and the error names
  both columns. Write the option on one column, or the same value on both. A `keep` list is the exception: it stays on every masked member of an address group. A bundle of
  `composite_custom` is one option.
- Validation judges an option beside those of the whole group: an `email_format` that takes a character
  which a domain on another column does not have is refused before the run.
- A foreign key between two groups accepts equal options on different columns. Different options are
  refused also when they stand beside the key column.
- A group whose first column is part of a composite foreign key gets a new plan hash when that column
  has options that the next one lacks. Before, only the plan seed of `first_name` held its
  `domain_pool: [corp.test]`. After, the seed of `last_name` holds it too. A run of such a job is refused as before.
- The `composite_coherence` check of `post_validation` knows the `email_format` of the group. Before, it
  reported a right address as incoherent when the part before the `@` was not `first.last`, as with
  `{last}@{domain}`.

### Changed (words for no value in declared columns, DECLARED-WORDS, 2026-12-29)

pandas reads 18 words as empty cells, among them `NA`, `N/A`, `n/a`, `null`, `NULL`, `None` and `nan`. A column with a declared `logical_type` no longer does. An empty field stays an empty cell, and a column without a `logical_type` does not change.

- In a number, date or currency column the word follows `error_policy`: `fail` (the default) stops the run, `null` empties the cell and counts it, `quarantine` stores the row.
- In a `string` column the word is kept or masked like any other text. The country code `NA` no longer disappears.

To get empty cells as before, list the words of your file:

```yaml
- name: age
  strategy: passthrough
  logical_type: integer
  parse_format: {id: integer/ascii/v1}
  sentinel_to_null: {id: sentinel/exact/v1, values: ["NA", "n/a"]}
```

The summaries of `runtime/declared_integer_invalid`, `runtime/declared_decimal_invalid`, `runtime/declared_date_invalid` and `runtime/declared_currency_invalid` say so, and `DeclaredCastValueError.column` names the column.

An empty field of a declared column is now null for every reader, also `iter_csv_chunks(lexeme_columns=...)` and the profile, which gave the text `""`. With `exact_text=True`, `read_csv_source` gives an empty cell for an empty field of a declared column and the text `""` for one of another column. `CsvDialect` has a new optional field, `lexeme_columns`. `resolve_csv_dialect` and `build_lazy_source` fill it from a descriptor of `declared_casting.profile_descriptors(config)`, and `run_pipeline` fills it for a lazy CSV source.

### Changed (text_mask and a 5-digit ZIP, ZIP-DEFAULT, 2026-12-29)

- A `text_mask` column with no `sub_floor_span` now means `redact`. A run that met a 5-digit ZIP, or
  another value too short to encrypt or with a wrong check digit, stopped with
  `fpe_unencryptable_domain`; it now finishes, writes the token for that value and counts it in the
  `text_mask_sub_floor_span_handled` warning. Output of runs that finished before does not change,
  except as the next line says.
  `sub_floor_span: synthetic` and `per_detector_strategy` work as before for spans whose digits are
  all ASCII.
- A `text_mask` span that holds a digit which is not ASCII is now redacted and counted in the same
  warning, when its strategy is `fpe`, `faker` or `date_shift`.

### Fixed (an isolated run does not replace a registered function, ISOLATED-FUNCTIONS, 2026-12-29)

- `run_pipeline_isolated` refuses a job that draws from a function registered with
  `register_faker_provider_v2` or `register_faker_provider`, or from a word list of
  `load_custom_providers`. The child process does not have it. The error `plan/isolated_function_not_carried` names the column and the
  registered name.
- A job can also be refused although it would not draw from the function: when the function is for an
  optional pool of `composite_person` that the job does not ask for, or when a generated `faker` column
  has a type that only its own locale has.
- The memory probe does not measure such a job, and the notice of the run gives the reason.

### Security (an isolated run hands over the credentials that its job needs, CHILD-ENVIRONMENT, 2026-12-29)

- The child process of `run_pipeline_isolated` and of the memory probe gets a fixed list of environment
  variables: those of Python, the system libraries, the temporary folder, the locale and the engine.
- It gets a credential in four cases only: the variable that `mask_secret_ref: env:NAME` names, the
  variable that `credentials_ref: env:NAME` of a source names, `DECOY_PACK_SIGNING_KEY` when the
  post-scan uses the `classifier` detector, and the sign-in variables of a cloud source. An S3 source
  adds `AWS_*` and `BOTO_CONFIG`. A Google Cloud Storage source adds the variables that the Google
  client reads, `NETRC` among them. Both add the proxy and certificate settings, and a proxy address can hold a password.
- The type of a target adds nothing. The child still reads the whole job configuration.

### Fixed (no library warning from a snapshot with text, FIT-TEXT-WARNING, 2026-12-29)

`distribution_snapshot_document` with `detection_text` gives no pandas warning for a number column with an
empty cell. The result is the same.

### Changed (starter configs read whole-number keys as text, READ-AS-TEXT, 2026-12-29)

- `starter_config` adds each integer column of a Parquet file that it hashes to `read_as_text` of the source. The same ID then gets the same masked value in a Parquet file and in a CSV file. In two separate runs this needs the same namespace, the same `hash` settings, the same mask secret and the same spelling of the ID. A starter uses the column name as the namespace, so give name variants such as `cust_id` and `custId` one namespace.
- A key that is text in one file and an integer in a Parquet file is now one shared key, with one namespace.
- The keys of a declared relationship are decided together. If one of them must stay a number, such as a decimal, none gets the line, and the note says why.
- A review decides again from its final strategies. It changes only the lines that the starter wrote. A line that you wrote yourself stays as it is.
- A review adds no line for a column that a `when`, a transform or a subset names. The note says that the condition needs quotes first.
- A review keeps a shared key only while its columns have the same `hash` settings.
- The note on the column says why the line is there and that a condition on it needs quotes. A decimal column gets no line and needs none: `hash` reads its digits, so without decimal places it already has the token of the same ID stored as text.
- A new starter gives such a column other masked values than an older starter. A config that you already have does not change. If you pass the table to `run_pipeline` yourself, pass the column as text.
- `decoy_engine.plan.namespace_type_splits` names each number column and text column of two tables that share a namespace. It is the typed form of the plan warning `plan/namespace_key_types_differ`.

### Fixed (whole numbers as group values, GROUP-NUMBERS, 2026-12-29)

- `grouped_series` takes each group value from its own column, so two integer ids above 2^53 are two
  groups for every `order_by` type, also in a generated table with an empty cell.
- A `monotone_walk` takes the same text of a group value as `group_key` does, so 101.0 walks like
  101. Rows with no group value, NaN included, are one group with a walk of its own.
- Walk values change once: a `monotone_walk`, masked or generated, gives new values for a group whose value text or group changes: a whole float below 2^53 (such as `101.0`, now written `101`), an integer that was read as a float (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell), and rows with no group value. A float such as `1.5` keeps its walk.
- `group_key` writes a whole float below 2^53 as an integer: `101.0`, `101` and the text `101` get one
  key. Other floats keep their key.

## [0.28.25] - 2026-12-29

### Breaking for consumers

- A relationship whose two key columns can never hold an equal key, such as a number in a Parquet file and text in a CSV file, is refused with `plan/relationship_key_types_differ` by `run_config_only_checks`, `compile_plan` and `run_pipeline`. Edit: add `read_as_text: [cust_id]` to the Parquet source of the child, or give a generated `sequence` `output_type: int`.
- A `derive` or `filter` over whole numbers calculates in 64 bits and gives `int64` (`uint64` when the result is above the `int64` range), whatever the size of the source column. A result that fits neither type, a `//` or `%` by zero and a whole number to a negative power are refused with `derive_expression_error` or `filter_expression_error`. Edit: write `v ** -1.0` for a fraction, and expect an `int64` column.
- A `filter`, `derive` or `sort` transform reads a column by its declared `logical_type`, no longer as text. Edit, for a config that declares a type and transforms the same column: remove the quotes in `code == '007'`, or leave `logical_type` out to compare the text; declare `n/a` in `sentinel_to_null` instead of `age != 'n/a'`; join a text copy of the column instead of `'x' + code`; declare both columns with one type or compare a text copy. `sort` puts 9 before 10, so a `limit` after it can keep other rows.
- A `filter` or `derive` that compares a column with a literal of another type is refused with `plan/expression_literal_type_mismatch` (or the `runtime/` code when only the values show the type) by `run_config_only_checks`, `compile_plan` and `run_pipeline`. Edit: quote the number for a text column (`age == '7'`), remove the quotes for a number column, and write a day or a time of the column's own kind for a date or timestamp column.
- A `when:` that compares a text column with a number, or a number column with quoted text, is refused with `plan/when_literal_type_mismatch` by `run_config_only_checks`, `compile_plan` and `run_pipeline`. Edit: put the number in quotes for a CSV column (`code == '7'`), declare the column with `logical_type` to compare it by size, or remove the quotes for a number column.
- A `when:` that compares a text column with `True`, a boolean column with quoted text, a date or timestamp column with a text that is no day or time of its kind, or a time or binary column with any literal is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`. Edit: put quotes around `True` for a text column, none for a true/false column, write `YYYY-MM-DD` for a date, and give an offset for a timestamp with a time zone and none for one without.
- A value that a mask strategy cannot use, or that would write wrong data, is refused at plan compile (`plan/strategy_option_value_invalid`, or the option's own reason) for the options of `geo_generalize`, `fpe`, `truncate`, `hash`, `text_mask`, `code_set`, `bucket_perturb`, `bucketize`, `categorical`, `joint_mask`, `date_shift`, `derived_aggregate`, `windowed_date`, `grouped_series`, `group_key`, `derived` and the built-in providers. Edit: write numbers and booleans without quotes, give lists as lists, and correct the value that the error names.
- `read_csv_source`, `scan_sources` and `run_pipeline` refuse a CSV file with a header when a record has an extra field that holds something (`source_file.column_count_mismatch`). Edit: quote a value that holds the delimiter, name every field in the header, or remove the extra fields. Extra empty fields at the end of a record are dropped.
- A Parquet source delivers only the columns of its file; a `key=value` folder such as `dt=2026-01-01` adds none. Edit: if you need the folder's value as a column, write it into the file.
- A `faker` or composite value now differs from its row's source in more than letter case or spacing, so the output of the rows concerned changes. Edit: none in the config; mask related tables again together with this release if you join them with older output.
- `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse a foreign key child column of a masked parent key that is `passthrough`, has a `when` of its own or does not repeat the parent's rule as written (`plan/relationship_child_rule_differs`). Edit: write `from_parent`, or the rule of the parent key, with no `when`.
- `text_redact` and `text_mask` match an IBAN at its registry country's length, whatever stands around it, so stored output can change for affected cells. Edit: none in the config; mask the data again with this release if you compare it with older output.
- A `PreScanFinding` has six fields, not four. Edit: read `table`, `column`, `sources` and `partial` by name, not by position.
- A comparison on a column with empty cells counts an empty cell as a `when:` does, so `!=`, `not in` and `not (...)` keep the row. A `filter` can select rows that it skipped before, and a `derive` gives `True` or `False` where it gave an empty cell. Edit: to keep the old selection in a `filter` or `derive`, test for a value first: `age == age and age != 7`. A negated `when:` keeps such a row too; to leave the empty cells out, write two comparisons: `when: age < 7 or age > 7`.
- A list in a `filter` or `derive` takes text, numbers, `True` and `False` only. `None` and a column name inside the list are refused (`plan/expression_literal_type_mismatch`). Edit: write `x == y or x == z` for `x in [y, z]`, and leave `None` out.
- With the `mimesis` extra, a `person_email` column that sets `domain` or `safe` draws its addresses with Faker. Edit: remove those two options to keep the old provider and its output.
- A `random_choice` pool, a pooled `faker` provider or a composite member whose entries are one value in different letter case or spacing has fewer than two distinct values, and a run can refuse it with `own_value_no_alternative`. Edit: give three choices that differ in more than letter case and spacing, or two if neither occurs in the source.

### Fixed (composite bundles are judged before a run, SYNTHETIC-IDS, 2026-12-28)

- `decoy validate` refuses a `composite_custom` bundle that a run cannot draw: an unknown provider, a
  provider with no pool of values (such as `synthetic_mrn`, `synthetic_ndc` or `uuid`), a composite
  inside a bundle, more than 4 items, or an item without a `column` or `provider`.
- `decoy validate` refuses a `nested` column in the single form whose child is `faker` and that names no
  `provider`, and a `faker` child whose provider is a composite.
- The notes of a scan for SSN, MRN, NPI, IBAN and NDC columns name an `fpe` rule that validation
  accepts.

### Added (options of the CSV reader, CSV-READER-MODES, 2026-12-28)

`read_csv_source` takes two new options and a new form of `columns`:

- `exact_text=True` keeps every cell as the text it is, `NA` and an empty field too.
- `column_types={"zip": str, "day": date}` declares the types of some columns when the others are guessed
  (`dtype=None`, whole reads): text, or dates. A date column with a cell that is no date stays text.
  A name the file lacks is refused.
- `columns=n` parses the first n columns.

`read_csv_bytes` takes `dtype`, `exact_text` and `column_types` with the same result. A read without them gives the result it
gave before.

### Changed (memory that was not measured, MEMPROBE-124, 2026-12-28)

- A run over 20,000 rows or more that wanted to measure its memory and never could now carries one
  `warning/memory_not_measured` entry and a log line. Either the mask key was passed only as a
  `key_provider` object (name `global_settings.mask_secret_ref` to be measured), or the measuring
  process gave no number. A smaller job gets the log line only.
- No measuring process is started for a keyed job whose only key is a `key_provider` object. It could
  not have used that key.

### Fixed (a nested child writes a drawn date, SYNTHETIC-IDS, 2026-12-29)

A `nested` column whose child is `faker` with provider `person_dob` runs. JSON has no date type, so the
date is text in the form that a CSV holds: `2001-02-03`.

### Fixed (files written by a memory measurement, PROBE-PATHS-137, 2026-12-29)

- The memory measurement before a large job writes only into a folder of its own, which is removed
  when it ends. It never writes to the quarantine file or to any other output path of your config, and a
  quarantine file, output directory or staging directory passed to the measurement is not used.

### Changed (key types of a relationship, KEY-TYPES, 2026-12-28)

- The case you meet most: a generated `sequence` is text, and a Parquet child holds the ID as an integer. Add `read_as_text: [cust_id]` to the source of the child. To keep integers in both files, give the sequence `output_type: int` instead.
- A relationship whose two key columns can never hold an equal key is refused with `plan/relationship_key_types_differ`. An example is a customer ID that is a number in a Parquet file and text in a CSV file. Each column of a composite key is checked.
- `decoy validate` refuses it when it can see both types, also for a generated key whose type the config fixes. If only the data shows the type, as for a key that a transform derives, the run refuses before it masks the child table.
- `PandasExecutionAdapter.run`, `run_sequential` and the out-of-core runner check the tables they are given, whoever compiled the plan. A run with a `subset:` gives the same refusal as validation.
- The error names the column and the change that makes the keys match, for example `read_as_text` for a Parquet source.
- A column of unknown type or with only empty cells is not refused. Integers, decimals, floats and booleans still match each other.
- The compiled plan warns with `plan/namespace_key_types_differ` when a number column and a text column share a `namespace` and no relationship.

### Changed (whole numbers in table transforms, TRANSFORM-INTEGERS, 2026-12-28)

- A `derive` or `filter` expression calculates whole numbers in 64 bits, for every integer type of the source, with or without an empty cell.
- A result above the `int64` range is `uint64`. A result that fits neither type is refused with `derive_expression_error` or `filter_expression_error`.
- A column of whole numbers to a negative power (`v ** -1`) is refused. Use `v ** -1.0` for the fraction.
- `//` and `%` by zero are refused with the same codes. `//` rounds down, and `%` gives the remainder that belongs to it.
- What an operand holds decides, not how it is written: `v.fillna(0) + 1` and `v + True` follow the same rules.
- A comparison of a calculated whole number with a literal (`v + 1 == 9007199254740993`) is exact, as for a column.
- A dictionary-encoded whole-number column and a yes/no column may have empty cells in a calculation, a comparison or a copy.
- A number may stand before `//` (`7 // v`).
- A `derive` that only copies a column keeps its type.

### Changed (declared types in transforms, DECLARED-VIEW, 2026-12-28)

With `logical_type: integer` on a CSV column, `age >= 18`, `age * 2` and `sort` by `age` work on the number. With `logical_type: date`, `day >= '2024-01-31'` works. The table keeps its text until the declared cast, so `dedupe` does not change. The cast counts and stores the rows that are left after the transforms, as before; a `filter`, or a `sort` with a `limit`, can now leave other rows. A column with no declared type does not change.

What to edit in a config that declares a type and transforms the same column:

- `code == '007'` on a declared number is refused. Remove the quotes, or leave `logical_type` out to compare the text.
- `age != 'n/a'` is refused. Declare `n/a` in `sentinel_to_null` and filter with `age == age`. This removes each row without a value, not only those with `n/a`. To keep the empty ones, filter on a text copy of the column.
- `'x' + code` is refused. Join a text copy of the column. A text copy is a second column of the source without a `logical_type`.
- A comparison of the column with a text column is refused. Declare both with the same type, or compare a text copy.
- A cell that is a sentinel is empty for the transform: `status == 'NA'` no longer finds it.
- `sort` puts 9 before 10, so a `limit` after it can keep other rows.
- A cell that does not parse stops the run at the first transform that reads it when `error_policy` is `fail`. A text filter could remove the row before.

### Fixed (exact decimals and days in a condition, EXACT-DECIMALS, 2026-12-28)

- A decimal column compares with the number as it is written, in a `when:` and in a transform: `price == 1.10` finds 1.10. It found nothing. An integer column compares exactly with a number that has a fraction, in a transform as in a `when:`. A number whose exponent is written with ten digits or more is refused.
- A `filter` compares a `date` column with a quoted day.
- A `derive` that names one column copies it, also text and dates. It stopped the run.
- A text column beside a column of another type is refused in a transform. Every row had the same answer.

### Changed (values that would write wrong data are refused, OPTION-VALUES, 2026-12-28)

`decoy validate`, `compile_plan` and `run_pipeline` check the values of these options, on a column and
on a `nested` child:

- `fpe`: `charset`, `checksum` and `fpe_join_group`. A `nested` child counts as a member of its join group.
- `truncate`: `length`. `hash`: `truncate`. `text_mask`: `token`.
- `code_set`: `corpus_source`, which is `shipped` or `customer:` and a path.
- `bucketize`: `format`, in any letter case, and `declared_integer_output`, which the engine sets.
- `date_shift`: `group_by`. `derived_aggregate`: `column`. `windowed_date`: `anchor`.
- `grouped_series`: `group_by`, `order_by`, `start`, `step` and `max_step`.
- `group_key`: `group_by`, `length` and `prefix`.
- `derived`: `expression` and `bounds`. A bound is a number or the text of a number, not a boolean,
  and `bounds` has no name but `min` and `max`.
  This also holds for a generated `derived` column.

The options of the built-in providers are checked too, on a `faker` column, a composite group and an
item of a `composite_custom` bundle. The tables "Option values" in `docs/strategies.md` give the valid
values, the defaults and what a null means. The output of an accepted config does not change.

### Fixed (person_email honours its options with Mimesis, OPTION-VALUES, 2026-12-28)

With the `mimesis` extra, `person_email` now uses `domain` and `safe`: a column that sets one of them
draws its addresses with Faker. A column without them keeps its output.

### Fixed (rows kept on purpose pass the post-scan, POST-SCAN-KEPT, 2026-12-28)

- With `post_scan.integrity`, a run is no longer withheld for the rows outside a rule's `when:` condition, or for a child key whose whole key chain keeps every row (each parent `passthrough`, no `when:`, no replaced orphan).
- Such a column gets a `warning` with the number of kept rows, where its rows can be compared. A detector hit in those rows is a `warning` with the number of matches, and does not block.
- In a `when:` column of `hash`, `redact` or `tokenize`, one selected row that still holds a detected source value fails. So does one in a `text_redact` column where a listed detector matches.
- Every other child key is checked in full, as before. A run can still be withheld where a parent has a `when:` or orphans are kept under a replaced key; the finding names a parent with a `when:`.

### Added (read a whole-number column of a Parquet file as text, READ-AS-TEXT, 2026-12-28)

A Parquet source takes `read_as_text: [cust_id]`. Decoy then reads the column as the text of its
digits, so an ID that is a number in a Parquet file masks and joins like the same ID in a CSV file.
It works for a local file, S3 and Google Cloud Storage, on every route, and in a profile, a scan and
a subset. Large IDs keep every digit.

The column must be stored as an integer or as a decimal with scale 0. Another type is refused with
`config/source_file.read_as_text_unsupported` before a row is read. The column is text for every
rule and in the output, so a `when:` condition, a `filter` and a `derive` need quotes: `cust_id == '7'`.
Validation says so before a run, with the schema of the file and without it. With a `logical_type`
the column has that type. A table that you pass to `run_pipeline`
yourself must hold the column as text already.

`LazySource`, `SubsetSource` and `iter_parquet_chunks` take the same `read_as_text`. A config without
the setting keeps its output and its hashes.

### Changed (extra fields of a CSV record, CSV-RECORD-WIDTH, 2026-12-28)

A value of a CSV file is always read under the header name at its position.

- Extra fields at the end of a record that are all empty are dropped, one or more of them, in any record:
  `1,Ann,` and `1,Ann,,,` under `id,name` are read as `1,Ann`. Empty means nothing between the delimiters, or
  `""`. A blank is a value.
- An extra field that holds something has no name, so scan, init, fit and run stop with
  `source_file.column_count_mismatch`. The text gives the table, the record, its line and both numbers of
  fields ("at least N" when a quoted field is still open), and no cell. A head sample is checked for the
  rows it returns; a random sample checks the whole table.
- A record with fewer fields is read as before, with empty last columns.
- The rules are the same for local, compressed and cloud files, whole or in chunks. A lookup file with an
  extra field that holds something is refused with `lookup_file_unreadable`. A file without a header must
  have the declared number of fields in every record, as before.
- A run with a transactional sink, as `decoy run` uses, publishes nothing. A plain callable `sink` keeps the
  tables it was given before the refusal, because it publishes table by table.
- `docs/recipes.md` shows how to find the cause and repair such a file.

### Fixed (functions in a listed `derive`, DERIVE-NAMES, 2026-12-28)

- A `derive` column listed under `columns` runs when its expression calls a function or uses a word operator: `abs(age)`, `age in [7, 9]`, `age > 3 and ok`. Validation accepted it, and the run stopped with `source_file.declared_column_missing`.
- A column may carry the name of a function, such as `abs`: `abs(abs)` calls the function on the column.
- An error about two types names the column, not the function.

### Changed (types in a derive, DERIVE-TYPES, 2026-12-28)

- A `derive` follows the type rule of a `filter`. A comparison of a text column with a number (`age == 7` on a CSV), or of a number column with quoted text, is refused with `plan/expression_literal_type_mismatch`, or with the `runtime/` code when only the values show the type. The new column had the same answer in every row. Quote the number (`age == '7'`), or remove the quotes for a number column.
- `None` or a column in a list, a text that is no day beside a `date` column, and a text that names no fixed moment beside a timestamp column are refused too.
- A calculation is judged by the type of its result, in a `filter` too: `first_name + 'x' == 7` is refused.
- Validation judges a CSV column that the config does not list, and the run judges a column with no value by the type that the source gives it.

### Changed (types in table transforms, TRANSFORM-TYPES, 2026-12-28)

- A `filter` that compares a text column with a number (`age >= 18` on a CSV), or a number column with quoted text, is refused with `plan/expression_literal_type_mismatch`. The error names the place, the column and the edit.
- A type that only the values show is refused with `runtime/expression_literal_type_mismatch`, before the table gives output.
- A `filter` or `derive` that calculates with a text column (`age * 2` on a CSV) is refused by validation. It stopped the run before.
- `derive` joins text columns: `first_name + ' ' + last_name`. A missing part gives a missing result.
- A `filter` compares a timestamp column as a `when:` does: exact in every unit, with one answer for a blank row. A text that names no fixed moment and a number are refused, and so is a time with an offset on a column with no time zone, or one with no offset on a column with one.
- A blank cell in a `filter` counts as in a `when:`: `!=`, `not in` and `not (...)` keep the row, in every storage form and also in a calculation or a comparison of two columns. In a column of a nullable type, such as an integer column with blanks, the row was dropped. A comparison in a `derive` gives True or False for such a row; it gave an empty cell.
- A list in a `filter` takes text, numbers, `True` and `False` only. `None`, and a column inside the list, are refused.
- A column that holds a dictionary compares by its values, not by the order of the dictionary.

### Changed (dates and other types in a `when:`, WHEN-DATES, 2026-12-28)

- A `when:` on a `date` column takes a quoted day: `day >= '2024-01-31'`, `day in ['2024-01-30', '2024-01-31']`. It selects the rows of those days on every route.
- A day or time past the year 2262 compares exactly on date and timestamp columns, also in a list.
- Every other pair of types is refused. When the schema is known, that is before any output. In a stream of chunks, a type that first shows in a later chunk is refused at that chunk; the chunks before it are already delivered. The error says what to write: quotes around `True` for a text column, no quotes for a true/false column, `YYYY-MM-DD` for a date, an offset for a timestamp with a time zone and none for one without.
- A blank cell counts the same in every storage form of a column: `!=`, `not in` and `not (...)` select it. In a Parquet file written by pandas with nullable types (`string`, `boolean`, `Float64`), `not (...)` left the blank rows out.
- `now`, `today`, a time with no day (`10:00`) and a time with a zone name that is not known (`05:15 EST`) are refused on a timestamp column. Write the day, and the offset as numbers.
- An empty text (`seen == ''`) on a timestamp column is refused. It selected the blank rows.

### Changed (column names are read the same in every spelling, HINT-NAME-FORMS, 2026-12-28)

The scan now finds columns by name in camel case, with a hyphen, a dot or a space, as it does in
snake case: `PatientId`, `patientID`, `patient-id`, `patient.id` and `Patient Id` read as
`patient_id`, `FirstName` as `first_name` and `IPAddress` as `ip_address`. This holds for the
built-in detectors, the name hints you add to a scan and the hints of a custom detector. Each step
uses the hints it knows: the post-scan runs the built-in detectors with their own hints, not the
hints or custom detectors you gave to a scan. A name that matched before still matches.

A broad word hints in the same way: `ProductName` gets the same hint as `product_name`, and
`ProductPhotoID` the same as `product_photo_id`. A scan of tables with such names can report more
columns, and `starter_config` can choose another strategy for them.

### Fixed (a folder name adds no column, NO-FOLDER-COLUMNS, 2026-12-27)

A Parquet source delivers the columns of its file; a folder name adds none. The rule holds for
every read of a source: run, profile and scan, on every route. A column of the file that has the
folder's key name keeps its own values. If you need the folder's value as a column, write it into
the file.

### Changed (a masked value differs in more than letter case, OWN-VALUE-FOLD, 2026-12-27)

A `faker` or composite value differs from its row's source in more than letter case and outer or
repeated spaces: `RIVERA` and `Rivera` are one value. This holds for pooled `faker` providers,
`random_choice`, nested `faker` children and composite members. A first keyed pick that is the
source under this comparison takes the second keyed pick. In `reuse` mode every other row keeps its
value. In `unique` and `match_source_cardinality` another value can move with a changed pick. With
`keep: [state]`, a state in a spelling that only this comparison knows (for example with a dotless i)
now counts as that state, so its row draws from that state instead of the whole country. A
two-value set over one of its values, in any letter case, is refused (`own_value_forced_swap`).
Each pool's own-value index counts toward the pool byte budgets, and it is now larger: per slot of a
10,000-value pool, `lorem_text` goes from 417 to 604 bytes and `person_email` from 290 to 351, and
pools with few distinct values (first and last names, states) grow by under 5 bytes. A run close to
a pool budget can be refused (`pool_exceeds_cache_budget`,
`out_of_core_faker_pool_budget_exceeded`): lower `pool_size`, or mask fewer pooled columns in one
out-of-core run.

### Fixed (the scratch folder list needs no lock, SCRATCH-LOCK, 2026-12-28)

- The list of scratch folders needs no lock, so removing a dropped scratch folder never waits on one. The progress channel, `RunResultCollector` and `SpanRecorder` take no such lock when a dropped stream reports its last rows. Their numbers do not change.
- `SpanRecorder` takes a time that is too large for nanoseconds as zero. The progress channel no longer counts a failed sink for it.
- `ProgressSink` now says what it promises: each event has its own number, and events arrive in that order when no two are emitted at the same time. Events of two threads can overlap and arrive out of order, as before. So can an event that garbage collection emits while its thread emits another.
- A progress sink of your own can also be called from garbage collection. If it needs a lock, use `queue.SimpleQueue` or `threading.RLock`, not `threading.Lock` or `queue.Queue`.

### Changed (a child key declares the rule of its parent key, CHILD-KEY-RULE, 2026-12-28)

A foreign key child column holds the masked values of its parent key, so a config must not give the two different rules. `decoy validate` and `decoy run` refuse such a config with the new reason `plan/relationship_child_rule_differs`. The error names the child column and says why: a key and its child must hold the same masked values. A run refuses it at plan compile, before a table is masked.

- To fix it, write `strategy: from_parent` on the child, or give it the rule of the parent key. Neither takes a `when`. Do not delete the column from the table: a file column that is not listed is refused.
- `passthrough` under a masked parent key is refused. It stays valid under a parent key that is not masked.
- A rule of its own is accepted on a child when it is the parent's rule as written, after the column model filled its defaults: the same strategy, provider, options and other settings, with the same types, and the same namespace. `deterministic: false` equals leaving it out. A default inside `provider_config` that only one of the two writes is a difference. A child without a namespace has its parent's.
- In a chain, a child's rule has to match the rule at the top and, under `orphan_policy: remap`, the rule that masks the orphans. A child of two parents has to match both. When those rules differ, only `from_parent` fits.
- A key in the middle of a chain may keep a rule of its own when the relationship below it uses `orphan_policy: remap`, because that rule masks the orphans of the table below. It takes no `when`: keep the rule and remove the `when`.
- A `.decoy` link already uses `from_parent`.

The output of a config that is accepted does not change.

### Changed (an account or chart column of words is not a record number, MRN-DIGIT, 2026-12-28)

When the only hint in a column name is `account`, `acct` or `chart`, the `mrn` detector counts a
value only if it holds a digit. `account_status` with `active` and `lapsed`, `account_type` and
`chart_type` are no longer reported as medical record numbers: the check before a run does not name
them, and `starter_config` gives them `redact` with a note to review, not `hash`. In such a column,
values without a digit count against the 40% match rate.

A name that says identifier keeps the old rule, so codes made of letters alone are still found:
`mrn`, `patient_id`, `customer_id`, `employee_id`, `account_id`, `account_number`, `chart_number`
and the like, and each name hint you add for `mrn`. In a name that holds `account`, `acct` or
`chart` as a word, `-`, `.` and camel case count as `_`: `account-id` reads as `account_id`.

### Fixed (a number with a huge exponent counts as text, NUMBER-EXPONENT, 2026-12-27)

A CSV cell or a text cell with an exponent of ten or more significant digits counts as text that is no
number, as `1e400` does. An id of the same shape is text too.

- A CSV column with such a cell is read as text, all its cells. The other columns keep their types and
  values.
- `bucketize` reports the cell as a `format_error`, or reads it as 0 when the exponent is negative.
  `top_code` does the same in a pandas `string` column. In an object column it compares the exact
  number, so one above the cap gets `over_label`.
- New in `decoy_engine.profiling`: `long_exponent_mask`, for a program that calls `pandas.read_csv`
  itself.

### Changed (wrong option values are refused before a run, OPTION-VALUES, 2026-12-28)

`decoy validate`, `compile_plan` and `run_pipeline` check the values of these options, on a column and
on a `nested` child:

- `geo_generalize`: `type`, `cascade`, and `k_threshold`, a whole number of 2 or more. `suppress` is
  the last level of a `cascade` and is in it once.
- `fpe`: `validate_luhn` and `preserve_separators`. Without a `checksum`, `validate_luhn: true` needs a
  charset of digits only.
- `truncate`: `from_end`.
- `code_set`: `code_set`, `chapter_preserve` and `mode`.
- `bucket_perturb`: `bucket`.
- `categorical`: `weights`, one number for each category. The message names the rule that the list breaks.
- `joint_mask`: `columns` that are given, `reference`, and `key_by`, which in mode `mask` names a column
  that the table declares.
- `faker`: `locale`, one that the provider has.

The message names the strategy, the option and the valid values, and the path names the table and the
column. The value that was written is not repeated. A value without a reason code of its own gets
`plan/strategy_option_value_invalid`. A number or boolean in quotes is text and is
refused. A required option is also reported when the column has no `provider_config`, and a null
`provider_config` is an empty one. The output of an
accepted config does not change. `docs/strategies.md` has a table of the valid values.

### Changed (a `when:` compares values of one type, WHEN-TYPES, 2026-12-28)

- A `when:` that compares a text column with a number (`code == 7`), or a number column with quoted text (`age == '18'`), is refused by validation and by the run with `plan/when_literal_type_mismatch`, before any output. This holds for every comparison, `in`, `not in`, and each part of `and`, `or` and `not`.
- What to change: a CSV column is text, so put the number in quotes (`code == '7'`). To compare a CSV column by size, declare it as a number with `logical_type`. For a number column, remove the quotes.
- The error is a `PlanCompileError` with `path` (the place of the condition) and `reference` (the compared column, empty when its name is not safe to print). Its text never shows the condition or a value.
- `run_config_only_checks` takes an optional `sources`, the schemas a caller has read, and then checks the types of Parquet columns too.
- Text order (`code > 'M'`), quoted dates on a timestamp column, booleans, and the tests for a value (`code >= ''`, `age < 0 or age >= 0`) work as before.

### Fixed (IBAN spans in free text, IBAN-SPANS, 2026-12-27)

- The `iban` span detector matches a number of a registry country at that country's length, in either case, with at most 30 whitespace characters between two characters, whatever stands before or after it. A run of capitals, digits and whitespace that passes mod 97 for a country in the engine's own list also matches, at any IBAN length: the first four characters written together, then 11 to 34 such characters, 15 to 34 letters and digits in all. A number outside both is not matched. Spans that overlap are one span, and two numbers that only touch are two.
- A compiled companion built for an older detector catalog is not used for text detection; the Python path runs.

### Added (a check for unmasked sensitive columns before a run, PRE-RUN-CHECK, 2026-12-27)

`check_unmasked_columns` reads a config and a scan of its sources and names each sensitive column
that the run leaves as it is: table, column, what it looks like, the rule's strategy and whether
only some rows are masked. It holds no value from the data. A column passes only when the config shows that every detected
kind goes in every row. A rule that can leave a value readable, `bucketize`, `top_code` and
`shuffle` among them, is named, and so is a `derive` copy of a flagged column.

A `post_scan.dismissed` entry confirms a column for good, and no longer needs
`post_scan.integrity: true`. For a partial finding or a column with a rule, the entry names
`strategy: passthrough`.

### Changed (the licensor is named, LICENSOR-NAME, 2026-12-27)

- `LICENSE`, `NOTICE` and `TRADEMARKS.md` now name Cameron Keeperman as the licensor in place of a placeholder company name. The license terms do not change.
- The `LICENSE` in the source of `decoy-engine-native` changes too. Companion wheels that are already published keep the text they shipped with.

### Changed (native companion version 0.2.1, NATIVE-0-2-1, 2026-12-28)

- The native companion `decoy-engine-native` is now version 0.2.1. Its `LICENSE` names the licensor, and its `text_redact` kernel finds IBAN spans by the rule of the IBAN entry of this release (detector catalog version 4). No other kernel changes.
- The ABI stays `decoy-native-abi-5`, so this engine works with companion 0.2.0 and with 0.2.1. With 0.2.0 installed, the engine sees a different detector catalog and runs text detection in Python until you install 0.2.1. The result is the same and it is slower. Nothing else changes.

### Changed (a date warning never prints a cell, DATE-PARSE-WARNINGS, 2026-12-27)

A scan, a starter config, a fit, a post-scan and a run read dates through one function that drops the
warnings of the date library, because their text holds the cell. Results do not change.

### Added (a fit can detect on the text of the file, FIT-DETECTION-TEXT, 2026-12-27)

`distribution_snapshot_document` takes the optional `detection_text`: the same table with every cell as
text. The statistics read only `df`. A column is withheld when a detector knows its text or its typed
form; a number written with two or more decimals is an amount, and its text decides. The two frames hold the same columns and
rows, or the call raises a `ValueError`. See `docs/distribution-integrity/snapshot-and-fidelity.md`.

### Changed (detectors read whole numbers as digits, NUMBER-COLUMN-DETECTION, 2026-12-27)

The detectors read a whole number in a float column as its plain digits, without `.0`. A text cell
written as `123456789.0`, `1.23456789E+08` or `1.23456789E8` reads as its written digits; `1234567890.00` stays an
amount. The rule holds in a scan, a fit and the post-scan. `decoy fit` withholds a sensitive number
column also when a cell is empty.

Whole amounts in a float column can look like ZIP codes or phone numbers, as whole-number columns can.
A kind is reported when enough of the non-empty cells match it.

A floating-point Parquet column gets `redact` from `starter_config` when the usual strategy of its kind
cannot read decimals. The note says so: `found ssn, stored as decimal numbers` (note kind `stored_decimal`).

### Changed (a CSV scan reads numbers as the file writes them, SCAN-READS-TEXT, 2026-12-27)

`scan_sources` gives the detectors the text of the columns that hold numbers in a local CSV file, so
leading zeros and written decimals count. A float column whose non-empty cells are all written as whole
signed 64-bit numbers has the type `integer` and an exact count of different values in the scanned rows.

An integer column of a Parquet file is scanned as whole numbers, exactly, also when it holds a null.

The scan stops with `runtime/lazy_source_changed` when the rows it reads the second time do not match
the first. `profile_columns` takes the optional `text`, the columns as the source writes them.

### Changed (`decoy init` reads ZIP codes as ZIP codes, INIT-STARTERS, 2026-12-27)

- A ZIP column is now written as `geo_generalize(type: zip, cascade: [zip3, suppress])` instead of `truncate(length: 3)`. It keeps three digits or writes an empty cell.
- A cell comes out empty when it is not a 5 or 9 digit ZIP code, such as a number that lost its leading zero, or when its 3-digit area is withheld: 20,000 people or fewer in the 2000 or 2020 Census, or not known. The note beside the column says that a cell can come out empty, and the run counts the cells it could not read. Store ZIP codes as text with all their digits to keep them.

### Changed (a ZIP column runs in chunks, ZIP-CHUNKS, 2026-12-27)

- A `geo_generalize` column that keeps 3 digits or nothing no longer needs the whole file in memory. This holds for `type: zip` with no step but `zip3` before `suppress` and a `k_threshold` of 20,000 or less. Such a job runs on the chunked route, on the out-of-core route for tables with a foreign key, and beside generated tables.
- The output and the numbers in the warnings are the same as in a run with the whole file. A run gives at most one warning of each kind per column. A ZIP column of a table without rows is text.
- Every other cascade or `k_threshold` keeps its present route.

[Unreleased]: https://github.com/decoy-data/decoy-engine/compare/v0.28.34...HEAD
