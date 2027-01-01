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

## [0.28.35] - 2027-01-01

### Fixed (typed columns in the output check, TYPED-CHECK, 2027-01-01)

With post-scan integrity on, a typed column in a run that masks in chunks, or that also generates
tables, is compared by its declared type, as in a run that holds the whole table. A run that writes
to a sink and quarantines rows compares the rows it kept.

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

[Unreleased]: https://github.com/decoy-data/decoy-engine/compare/v0.28.35...HEAD
