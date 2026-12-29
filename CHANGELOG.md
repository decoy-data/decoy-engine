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

## [0.28.24] - 2026-12-27

### Breaking for consumers

- masked values change once. To join old and new data, mask both with one release: keep the source, and mask it again with 0.28.24, parents and children together. Check the old config with `decoy validate` first, because this release refuses more options (see below). Every keyed strategy except `hash` now has a key root of its own: `faker` (not a position draw, `deterministic: false`), `categorical`, `shuffle`, `date_shift`, `bucket_perturb`, `windowed_date`, `formula`, `fpe`, `text_mask`, `tokenize`, `code_set`, `joint_mask`, `grouped_series`, `group_key` and multi-column groups. `date_shift`, `bucket_perturb` and the date spans of `text_mask` also no longer draw the source's own day, and a ZIP column of `geo_generalize` holds more empty cells (see below). `hash` tokens do not change. The promise that a release keeps masked values starts with 1.0; until then the changelog names each change
- reverse an `fpe` column with the release that masked it. On a file masked with 0.28.23, `unmask_pipeline` of 0.28.24 can return wrong values with the status `reversed_unverified` and no error. Unmask such files before you upgrade, or keep 0.28.23 with the config and the mask secret. 0.28.23 reverses a column by the rule the column itself declares, so its answer is right only when that rule made every value: not behind a `when:`, and for a foreign key child only when the child declares `fpe` with the parent key's namespace and options and has the parent column's name or its `fpe_join_group`. For any other child, take the values from the source: the masked files do not prove which parent a row had. A column with `vault: true` still comes back from the vault file that 0.28.23 wrote, with the same config and secret; a value that the vault does not hold, or holds for two sources, stays masked
- a `categorical` column needs a mask secret on every entry point; a run without one is refused with `keyed_strategy_requires_secret`
- the namespace `vault` and a namespace that holds `/computed:` are refused (`plan/namespace_reserved`, `computed_draw_namespace_reserved` or `runtime/namespace_reserved`): choose another namespace
- a `provider_config` or `strategy_config` key that the column's mask strategy does not read is refused at plan compile (`plan/strategy_option_unknown`): remove the key or correct its spelling. A `pool_size` that is not an integer is refused too (`plan/pool_size_not_integer`)
- `run_config_only_checks`, `compile_plan`, `run_pipeline` and `run_mask_chunked` refuse an unknown key or a wrong value in the options of `text_redact`, an unknown key or a wrong `ner`, `unmatched_span_policy` or `sub_floor_span` in those of `text_mask`, and an unknown key in a `nested` `provider_config`
- `run_config_only_checks`, `compile_plan`, `run_pipeline` and `run_mask_chunked` require `date_shift`, `text_mask` and `windowed_date` day bounds to be exact integers of at most 36,500 days; `jitter_days` starts at 1. `date_shift` and `text_mask` refuse the window `min_days: 0, max_days: 0`, and `text_mask` swaps a pair written high first
- `run_config_only_checks`, `compile_plan`, `run_pipeline` and `run_mask_chunked` require a `date_shift` `date_format` to write a full date and a `bucket_perturb` `date_format` to be fine enough for its bucket, for every column type. Both refuse a week form that the parser refuses, such as `%Y-W%W`
- `run_config_only_checks`, `compile_plan` and `run_pipeline` require a `joint_mask` column to list itself in `provider_config.columns` and every listed column to be declared in the table, and refuse a `joint_mask` group on a foreign key child when nothing else masks a listed column, and `joint_mask` as a nested child
- `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse a relationship child key column that names a masking strategy when its parent key can stay unmasked, a masked member of a composite child key that the same table, or a table that leads back to it, reads as a parent key, and a `remap` or `fail` relationship that an unmasked orphan can pass. The full-frame and sequential routes refuse more jobs with composite child keys (`plan/relationship_key_order_unsupported`)
- `run_config_only_checks`, `compile_plan`, `run_pipeline`, `run_mask_chunked`, `run_mask_pipeline_chunked` and `estimate_job_capacity` refuse a config whose `tables`, `columns`, `generate_columns`, `transforms`, `relationships`, `children` or key `columns` is not a list
- a `geo_generalize` column with `type: zip` writes an empty cell for a value that is not a ZIP code of 5 or 9 digits, and no longer writes 112 more 3-digit prefixes: their rows take the next step of the cascade. The detail counts of `geo_generalize_cascade` change: they leave out cells that are blank or not a ZIP code, and rows at the first step of the configured cascade. The reference table `us_zip3_population` is version 2.0: it has a row for each prefix with a census count, not only for the restricted ones, and the new columns `population` and `small_2000`. Code that read its rows as the restricted list must change
- `unmask_pipeline` leaves a column masked when `fpe` made only some of its values, and reports it with the new status `not_reversed_mixed`. A foreign key child is settled by its parent key's rule, and a column that lost composite keys is `irreversible` where it was `untouched`. Read a status you do not know as not reversed, and read the `detail` and `UnmaskResult.warnings` too: a column with the status `reversed_unverified` can have rows whose key was lost. A table with `columns` that table validation refuses now raises `PipelineConfigError`
- a post-scan report holds more warnings. A detector match on a `passthrough` column is by default a `warning` where it was `info`, so `warning_count` rises and `pass_count` falls. With `post_scan.distribution`, a column whose non-null values were 90% distinct or more adds a `distinct_ratio` warning when a cutting strategy such as `truncate` lost more distinct values than there are quarantined rows. A tool that stops on any warning can stop now. The message of a finding about a kept column says what to do next
- `date_shift` with `group_by`: rows with the same empty or blank text as group value no longer share one shift. Each date in such a row shifts on its own, as with a null, and the new warning `warning/date_shift_group_value_empty` counts the rows. Put a real group value in rows that must move together
- two error types change. `run_mask_chunked` raises `ExecutionError` with `gated_string_output_on_numeric_unsupported` for a `truncate` rule with `when:` on a number column; it raised `PlanCompileError` with `when_string_output_on_numeric_unsupported`. A text cell with a lone surrogate under `faker` is refused with `cell_unreadable` also when the native companion is installed
- the starter config of `decoy init` picks other rules for some columns, and its results hold new words: the note kinds `values_only`, `name_key` and `schema_fit`, the `decided_by` word `name_key` and the `inferred_key` value `name`. A note can have one more part. Code that lists these words must add them. A config you already have does not change
- the disguises `hipaa` and `gdpr` have version 2026-12-27, and `hipaa` is named "HIPAA identifiers". A tool that compares a recorded version or name sees the change. A config made from the new `hipaa` starts its ZIP cascade at `zip3`

### Changed (`decoy init` hashes a column named like a key, INIT-STARTERS, 2026-12-27)

- A column whose name ends in the word `id`, `key`, `uuid` or `guid` is now written as `hash` instead of `redact` when no detector matched the column. This applies when source and target are CSV or Parquet and the column is stored as text or a whole number. A column that the optional model links to a kind without its own rule, or to a card security code, stays `redact`. Two files that you scan one at a time now give the same token for the same key, so their rows still join when both use the same mask secret, the same namespace and the same stored type.
- The note says `key by its name, hash keeps equal values equal`. A hashed column shows which rows share a value, so check the line and change it to `redact` if the column is not a key.

### Added (`decoy init` says which columns no longer fit, INIT-STARTERS, 2026-12-27)

- The note beside a column now says when the masked output may not fit the old column type, length or unique rule. Examples are "number becomes text, 64 characters" for a hashed number and "length can change, values can repeat" for a made-up email address. `init --json` gives the same facts as full sentences, and the legend at the top of the file explains the words.
- The new note kind is `schema_fit`. The note itself changes no rule.
- The legend line for a number that looks like a key now says what a join needs: `hash`, one namespace and the same stored type.

### Changed (truncate reads whole numbers with empty cells, TRUNCATE-EMPTY-NUMBERS, 2026-12-27)

A `truncate` rule runs on a column of whole numbers with empty cells, in pipelines and in the
`gdpr` and `pci` disguises. `truncate(3)` on `60601, 7, empty` gives `606, 7, empty`: each empty
cell stays empty and every other cell is read as the whole number. `categorical` refuses such a
column with `null_bearing_int_unsupported`. A `truncate` rule with `when:` on a number column is
refused, in chunked runs from the source schema, before the first chunk. For this case
`run_mask_chunked` now raises `ExecutionError` with `gated_string_output_on_numeric_unsupported`
instead of `PlanCompileError` with `when_string_output_on_numeric_unsupported`.

`truncate` cuts the text it gets, so the ZIP code `2134` stored as a number gives `213`. Use
`geo_generalize` for US ZIP codes.

### Changed (the ZIP text of the `gdpr` disguise, GDPR-ZIP-TEXT, 2026-12-27)

- The `gdpr` disguise has version 2026-12-27. The text of its ZIP rule says what the rule does: it keeps the first 3 digits, so a row shows an area and not an address, and small areas stay visible.
- The rules are the same. A tool that compares the version of the disguise with a recorded one sees the new date.

### Fixed (the release tool can certify the CLI bundle for DP fits, DP-BUNDLE-ROW, 2026-12-26)

`scripts/release/stamp_release.py` refused to add the first certified row for the Python 3.12.16
release bundle. It also computed that row without the native companion and the NER model, which the
bundle installs beside its lock, so the row could not match a real bundle. It now adds the first row
and covers both packages. The new required option `--cli-inputs` names the CLI's
`release_inputs.toml`, which pins them. This entry adds no certified row, and the check that refuses
an uncertified install is unchanged.

### Fixed (unmask reports lost and possibly masked keys, UNMASK-DETAILS, 2026-12-27)

`unmask_pipeline` counts the rows of a composite key that are null on every column it reports, also when nothing else masks the key or a vault settled the column. A column that lost such values is `irreversible` where it was `untouched`, and so is one that lost every row. A column that came back for its other rows keeps its status, with the number of lost rows in the detail. `UnmaskResult.warnings` names each of them.

A single-column foreign key that the config does not list is still left as it is. When a rule masked its parent key in another table, the report now says that the column may still hold the parent's masked value.

`with_stamped_mask_tables` copies a table before it validates it, so a `ColumnConfig` you pass in is not changed.

A text cell that cannot be encoded (a lone surrogate) under `faker` is refused with `cell_unreadable` with the native companion installed, as it is without it.

### Changed (post-scan warns about kept columns, POSTSCAN-KEPT, 2026-12-27)

With `post_scan.integrity: true`, a `passthrough` column that still matches a detector is now by default a
`warning` in the report, not `info`. The message says how to confirm the choice with a
`post_scan.dismissed` entry, which turns the finding back into `info`. When another
rule also writes the column, the message of a regex finding asks you to check the output. A finding
raised because too many values equal their source keeps its own severity and cannot be dismissed. A warning does not block a
run, and `post_scan.ner_findings: fail` does not fail a `passthrough` column. Exit codes and the
report tag do not change.

### Changed (a masked date is never the real date, DATE-NEVER-REAL, 2026-12-27)

`date_shift` never shifts by 0 days. A window that holds 0 uses its other days only, each with the
same chance: `-30` to `30` gives 60 possible shifts, `0` to `1` always gives `+1`. The rule holds for
`jitter_days`, `group_by`, `nested` children, date columns, zoned timestamps and the date spans of
`text_mask`, on every route. Three cells can still hold the source date: a date listed in
`preserve_values`, a row outside the `when:` of the column, and a date of a zone that skipped a whole
calendar day (`Pacific/Apia` skipped 2011-12-30), when the shift lands on that day.

`bucket_perturb` never draws the source's own day; `preserve_values` and rows outside the `when:` keep
theirs. The result stays in the same week, month or
quarter, and every other day of it has the same chance. With a format that does not write the full
date, such as `%Y-%m` in a `quarter` bucket, the text can still be the same.

To compare or join old and new masked dates, mask the source again with this build. The rules for day
bounds and date formats in this release can refuse an old config; correct it first.

`date_shift` `group_by` is now described in `docs/strategies.md`. A `group_by` that names no column of
the table is refused with a text that says what to do (`plan/date_shift_missing_group_by_ref`). A run
with rows that have no group value (null, empty or blank text) reports their number in the new warning
`warning/date_shift_group_value_empty`: a date in such a row shifts on its own. Before, rows
with the same blank text shared one shift.

### Changed (one key root per masking strategy, KEY-LABEL-SEPARATION, 2026-12-26)

Each of `faker`, `categorical`, `shuffle`, `date_shift`, `formula`, `fpe`, `text_mask`, `tokenize`,
`code_set`, `joint_mask`, `bucket_perturb`, `grouped_series`, `windowed_date`, `group_key` and a
multi-column group derives from its own root, HKDF-SHA256 of the mask key with the label
`mask-strategy/<name>/v1`, also inside `nested`. `hash` tokens, vault files and vault-backed reversal
are unchanged. `categorical` with `deterministic: false` changes once too; a `faker` position draw is
unchanged. To join old and new rows, mask the source again with this build, parents and children
together. Reverse an `fpe` column with the build that masked it.

An existing mask secret stays in use. A `categorical` column needs a mask secret on every entry point
(`keyed_strategy_requires_secret`), so a caller that ran it without one must supply one.

The namespace `vault` and a namespace that holds `/computed:` are reserved for the engine on every
path a config writes a namespace: `plan/namespace_reserved` or
`computed_draw_namespace_reserved` at compile, `runtime/namespace_reserved` at run. The support
probe digest changes with `fpe` and `faker`.

### Changed (the `hipaa` disguise, HIPAA-IDENTIFIERS, 2026-12-27)

- The `hipaa` disguise is now named "HIPAA identifiers" and has version 2026-12-27. Its texts say what the rules cover: 17 of the 18 identifier categories of 45 CFR 164.514(b)(2), A to Q, for the columns a scan recognises. It is not a Safe Harbor certification. Dates are shifted, not reduced to the year, and ages over 89 are not grouped. Review your data for additional identifiers listed in 45 CFR 164.514(b)(2).
- The ZIP rule starts at three digits: `cascade: [zip3, state, suppress]`. A config made from this version writes no full ZIP.
- The other rules, the triggers and the expected fields are the same. An existing `hipaa` config keeps the cascade it holds. To write no full ZIP, remove `zip5` from it. Such a config also gets the new ZIP behaviour of `geo_generalize` in this release, because that is a change of the engine. A tool that compares the version of the disguise with a recorded one sees the new date.

### Changed (ZIP cells and small areas in `geo_generalize`, GEO-ZIP-FORMS, 2026-12-27)

- A cell is read as a ZIP code only when it has 5 digits, 9 digits, or 5 and 4 digits with a hyphen or a space between them. Blanks around it are ignored, and a number is read as the whole number it holds. Any other cell that is not blank takes the last step of the cascade, `suppress`, and comes out empty. Examples are `2134`, `12` and `K1A 0B1`.
- The run says how many such cells a column has, in the new warning `warning/geo_generalize_zip_unreadable`. A ZIP that lost its leading zeros is one cause. It is not padded, because the value alone does not say which ZIP it was. Store ZIP codes as text, or pad them to 5 digits before the run.
- The population behind the 3-digit step now comes from the 2020 Census (Demographic and Housing Characteristics File, all ZCTAs with the same first three digits). Six prefixes with 20,000 people or fewer are new: 202, 204, 205, 369, 753 and 772. The 17 prefixes of the earlier list, from the 2000 Census, are still withheld. The `zip5` step counts rows only: it can keep a full ZIP that `k_threshold` rows share.
- A 3-digit prefix without a census count is withheld too. These are prefixes not in use, military mail, and the island areas 008 and 969.
- The warning `geo_generalize_cascade` counts only rows below the first step of the configured cascade. With `[zip3, state, suppress]`, a run in which every row keeps 3 digits gives no warning. A cell that is not a ZIP code counts in `geo_generalize_zip_unreadable` only, and a blank cell in neither.
- A `type: lat_lng` cell that holds `nan` or `inf` is not a coordinate: it comes out empty and counts in `rows_suppressed`, unless `suppress` is the first step of the cascade.
- A warning of a strategy inside `nested` now names the column that holds the JSON text, for every strategy.

### Changed (what `decoy init` now writes, INIT-STARTERS, 2026-12-27)

- A column that is recognised only by its values, with no hint in its name, is now written as `hash` when the usual starter for that kind cuts, merges or blanks values. An example is an order number that looks like a ZIP code. The same value gets the same token in one namespace, so a join holds, and the review note says why and how to change it. A column whose name hints its type keeps the suggestion it had. A column stored as a float or as a timestamp with no zone keeps it too, because `hash` cannot read those types.
- A card security code (CVV) that the scan detects is written as `redact`, with or without a hint in the column name. A column used as a join key still gets `hash`.
- A diagnosis code (ICD-10) column is now written as `hash`. When the column name says diagnosis, the note names `code_set` as the choice for output that still looks like a code.
- The ZIP note now gives the whole Safe Harbor rule: 3 digits only where the area has more than 20,000 people, else 000. `truncate` does not write 000.
- A run with `post_scan.distribution` now warns when a column whose non-null values are 90% distinct or more loses distinct values under a cutting strategy such as `truncate`, more than quarantined rows can explain. `redact` is not reported.

### Fixed (unmask returns the source value or says it did not, UNMASK-ORIGIN, 2026-12-27)

`unmask_pipeline` reverses a column only when the config proves how every non-null value in it was made. A foreign key child holds its parent key's values, so it is now reversed with the parent's name, namespace and settings. This covers chains, self-references, composite keys, `remap` orphans and a child declared `from_parent`, `passthrough` or a one-way strategy.

A column that fpe made only in part keeps its masked values: a column behind a `when:`, a child key under `orphan_policy: preserve` or `warn`, a chain where orphans got another rule, a child of parents with different rules, and a column that a `joint_mask` group also writes. Its status is `not_reversed_mixed`, the new `UnmaskColumnReport.cause` holds a fixed word, and the detail says what to do. The other columns of the table are still reversed, and a short value in a skipped row no longer stops the call.

A child of a parent key that a one-way strategy masked is `irreversible`, and an `fpe` child of an unmasked parent key is `untouched`; neither is decrypted. An unlisted column that is a member of a composite key follows its parent key. A composite key with one null part is masked to nulls in every part, so the report counts the rows whose key is null as not recoverable. `UnmaskResult.warnings` is new and holds one line per column with the status `not_reversed_mixed` or with lost keys; being irreversible alone adds no line.

`unmask_pipeline` fills in the same default namespaces the mask run used. A `faker`, `categorical` or drawing `formula` column with `vault: true` and no `namespace` was stored in the vault under its default name and could not be looked up; it now reverses, from an existing vault too. A table with `columns` that table validation refuses is now refused with `PipelineConfigError` before the vault is read. A numeric masked value that the vault does not hold no longer stops the call. The caller's config is not changed.

### Changed (unknown strategy options are refused, CLOSED-OPTIONS, 2026-12-26)

Each mask strategy and each `nested` child takes only the options it reads. A `faker` column also
takes the options of its provider. A composite provider does not take `pool_size` or `locale`,
because its draws use a fixed pool size and locale. The rule also covers the
items of a `composite_custom` bundle and the `bounds` of a `derived` column. `decoy validate`,
`compile_plan` and `run_pipeline` refuse any other key with
`plan/strategy_option_unknown` before any value is masked. The message lists the
options the strategy takes and suggests the closest one. A composite member takes the options of its
composite only. A `pool_size` that is not an integer is refused with `plan/pool_size_not_integer`.

The options of a provider that you registered or rebound yourself are not checked; `run_config_only_checks` takes an optional `registry` to know them. Unknown keys of `text_redact`, `text_mask` and `nested`
have their own codes (TEXT-REDACT-OPTIONS). `docs/strategies.md` lists the options.

### Changed (date formats write what the strategy moves, DATE-FORMAT-RULES, 2026-12-26)

The `date_format` of a `date_shift` column (and of a `date_shift` nested child) writes a full date: a year (`%Y`, `%y`, or `%G` with `%V` and a weekday) and a day of that year (`%j`, a month with `%d`, or a week number with a weekday), or `%x` or `%c`. `%Y-%m`, `%Y`, `%m-%d` and `%d` are refused.

The `date_format` of a `bucket_perturb` column is fine enough for its bucket. A `week` or `month` bucket needs a format that writes a day (`%d`, `%j`, a weekday, `%x`, `%c`), so `%Y-%m` is refused with both. A `quarter` bucket needs a format that writes a month or a day, so `%Y-%m` is accepted with it. A format that writes only a year (`%Y`) is refused with every bucket.

Both strategies refuse a week form the parser refuses: `%U` or `%W` without a year and one of `%a`, `%A`, `%w` (`%Y-W%W`, `%Y %U %u`), and, in a format without `%U` or `%W`, `%G` or `%V` outside the form `%G` with `%V` and a weekday (`%G-%m-%d`, `%G-W%V`, `%Y-W%V-%u`).

The rules hold for every column type. Reasons (existing): `plan/date_shift_date_format_unsupported` and `plan/bucket_perturb_date_format_unsupported` at plan compile; `runtime/date_shift_requires_date_format` and `runtime/bucket_perturb_invalid_config` from a handler reached without compile; `route/date_shift_requires_date_format` and `route/bucket_perturb_date_format_unsupported` at native admission.

### Changed (config containers are lists of mappings, OPTION-VALUE-RULES-C, 2026-12-25)

A config passed as a mapping holds lists (`list` or a subclass) for `tables`, a table's `columns`, `generate_columns` and `transforms`, `relationships`, a relationship's `children` and each key `columns`; table, column and relationship entries are mappings (`dict` or a subclass). A tuple, a set, an iterator, a string or a mapping in a list position is refused before the config is read; null means that the list is absent. `estimate_job` does not raise: for such a config it returns an estimate with route `unknown` that is not priceable. A config loaded from YAML or JSON, or dumped from `PipelineConfig`, already has this form.

Reason: new `plan/config_container_invalid`.

### Changed (day bounds are exact integers within 36,500 days, OPTION-VALUE-RULES-A, 2026-12-25)

`min_days`, `max_days` and `jitter_days` of `date_shift`, `min_days` and `max_days` of `text_mask`, and `min_days` and `max_days` of `windowed_date` accept an integer only. A boolean, a float (`1.0` included), a string and a null bound are refused at plan compile. A null `jitter_days` means that it is not set. A bound is at most 36,500 days from zero. `date_shift` and `text_mask` refuse the window `min_days: 0, max_days: 0`, and `jitter_days` is an integer from 1 to 36,500. `text_mask` reads its two bounds as `date_shift` does: a reversed pair is swapped. That is change class C (compatibility contract 4.7) for a `text_mask` config written high first. A `windowed_date` column that names itself as `anchor` refuses the window (0, 0).

Reasons: `plan/date_shift_window_invalid` (existing) for `date_shift` and `text_mask`; `plan/windowed_date_window_out_of_range` (existing) for a `windowed_date` bound past the limit; new `plan/windowed_date_days_not_int`, `plan/windowed_date_self_anchor_window_zero` and the route member `route/date_shift_window_zero`.

### Changed (joint_mask column list rule, OPTION-VALUE-RULES-B, 2026-12-25)

`provider_config.columns` of a `joint_mask` column is a list of distinct, non-empty column names that holds the declaring column, and every name is a declared column of the same table. A `joint_mask` column that is a foreign key child takes its values from the parent and does not write the other listed columns, so each of them needs a strategy of its own (with no `when`) or another group. `joint_mask` is refused as a `nested` child strategy. All of this is checked at plan compile; the handler checks the list and the nested child again.

Reasons: new `plan/joint_mask_columns_invalid` and `plan/joint_mask_unsupported_in_nested`.

### Changed (relationship child keys are checked against the parent key, FK-CHILD-STRATEGY, 2026-12-26)

A relationship child key column takes the value of its parent key column, and its own strategy does not run. A config where the child names a masking strategy and the parent key is `passthrough`, generated, unlisted or behind a `when` is now refused at plan compile. So is one where the parent key uses a strategy that can return a source value (`truncate` or `shuffle`, for example) and the child does not repeat it. Mask the parent key, or write `from_parent` on the child.

A `remap` or `fail` relationship below a `preserve` or `warn` one is refused when the child is declared masked, because the orphan kept above stays unmasked below. `remap` under a `shuffle` parent key is refused when the child is declared masked. Relationships that share a masked column of a composite child key need policies that agree: `preserve` with `warn`, or `fail` with `remap`.

A relationship that reads a masked member of a composite child key, in the same table or in tables that reference each other, is refused: the run could read the member before it was masked. A tenant id on both sides of a self-reference is an example. Leave that column unmasked.

The full-frame and sequential routes refuse a job where two composite child keys of one table share a masked column, before a table is masked. The out-of-core route runs these jobs. With `auto`, the job runs when `auto` picks out-of-core and is refused when it picks another route. The two routes also refuse a job where another rule, such as a `joint_mask` group or a composite provider, writes a masked column of a composite child key. The full-frame route also refuses, with the same code, a job whose order reads a masked member of a composite child key before that key is written.

Reasons: new `plan/relationship_child_rule_mismatch`, `plan/relationship_key_order_unsupported` and `plan/relationship_orphan_policy_unmasked`.

### Changed (text_redact and text_mask option values are validated at compile, TEXT-REDACT-OPTIONS, 2026-12-24)

`decoy validate` and `decoy run` refuse a `text_redact` column or nested child whose options hold a key the strategy does not read or a value the option does not accept, with `config/mask.text_redact_option_invalid`. The accepted values are: `token` a string; `label_token` `true` or `false`; `detectors` null or a list (in Python also a tuple) of built-in span detector ids; `ner` null, `true`, `false`, or a non-empty mapping with only `model` and `entities`. Types are exact, so `"false"`, `1`, a number for `token` and a string for `detectors` are refused. `text_mask` refuses a key it does not read and an `ner` option outside the same rule, or an `unmatched_span_policy` or `sub_floor_span` outside its choices, with `config/mask.text_mask_option_invalid`. A `nested` column refuses a key its reader does not read (`plan/nested_key_unknown`): a key other than `target`, `strategy`, `strategy_config`, `namespace` or `pool_size` on the single form, and any key but `pool_size` beside `rules`. A handler reached with such a config raises `runtime/text_option_invalid`. The route reasons `text_redact_token_not_string` and `text_redact_detectors_malformed` stay registered and are no longer produced.

## [0.28.23] - 2026-12-26

### Breaking for consumers

- a hand-written `RouteView` passed to `build_run_result` as `route` must add `compiled_kernel_ran`, `executed_backends` and `backend_mix`; a `route_summary(...)` result already has them
- the `route` block of a new `decoy-run-result/v1` document can hold three more keys: `compiled_kernel_ran`, `executed_backends` and `backend_mix`. A reader that refuses unknown keys refuses such a document; that includes `RunResult` of 0.28.22 and older and a saved copy of its JSON schema. Read documents with `RunResultRead`, which ignores keys it does not know, or allow the new keys
- a scan now counts more detector matches, so `pii_score` can rise and `pii_candidate` can become true. This covers every direct identifier it recognizes (card number, address, IBAN and the others listed under QA-SCAN-SCORE-1), URLs and medical record numbers at a lower weight, and a column with several matches, where the strongest match now counts and not the first one. A drift check against a baseline from an older engine can report `pii_bucket_increased` or `new_high_pii_field`, and `scan_baseline` with `on_drift: fail` then stops the run. Review the column, scan again and save a new baseline; if `scan_baseline.sha256` is set, change it to the SHA-256 of the new file in the same edit, or the run stops with `pre_scan.baseline_digest_mismatch`. `pre_scan` with `on_findings: fail` can refuse a run that passed before, when the pipeline leaves such a column unmasked: give the column a masking rule
- `DeliveryReceipt` has a third field, `superseded`, which is false unless the stage was opened with `names_later`. Code that unpacks `dataclasses.astuple(receipt)` into two names, or that accepts only the keys `state` and `cause` from `dataclasses.asdict(receipt)`, must allow it; reading the fields by name needs no change

### Added (Backend evidence in the run result, SYNTHEA-PRODSIM P0, 2026-12-26)

The `route` block of a `decoy-run-result/v1` document now says what ran. `compiled_kernel_ran` is `true` when the run recorded a compiled kernel call. `executed_backends` lists the backends that the slice, chunked and full-frame lanes recorded. `backend_mix` is `compiled`, `arrow`, `mixed`, `python`, `not_observed` or `null`. `build_run_result` copies all three from the route summary the caller passes. The fields hold fixed words only, and the write model refuses any other word.

The fields are optional under `/v1`. A run without a route summary has none of them, and a stored record from an older engine still reads and keeps its form. An empty `executed_backends` list and a `null` `backend_mix` are values of their own and stay in the document.

### Added (overlapping runs of one pipeline can all deliver, QA-RUN-PAR-1, 2026-12-26)

`DeliveryStage.open` takes an optional `names_later`, a function that says whether a pointer value
names a later run than this one: `True`, `False`, or `None` for a value that is no run id. With it, runs that overlap all deliver to their own run folder and
the pointer ends on the latest of them. A run that finds a later run there binds its folder, leaves
the pointer alone and returns a `DeliveryReceipt` with the new field `superseded` set to true.

Without `names_later` the pointer rule is as before: a pointer that moved since `open` refuses the run with
`delivery_pointer_moved`. An unreadable pointer, and a pointer that moved to something that is not a
run id, stay refused in both cases. The rule and its outcomes are in `docs/publication.md`, "Runs that
overlap".

### Fixed (a scan flags every direct identifier it recognizes, QA-SCAN-SCORE-1, 2026-12-26)

The scan recognized card numbers, street addresses, IBANs and other identifiers, but its PII score
counted only email, SSN, phone and name matches, plus ZIP codes and dates at a lower weight. A
column of valid card numbers scored at most 0.15 and was not a PII candidate, and the `pre_scan` check
before a run gave no finding when the pipeline left it unmasked.

Each built-in detector now states what a match identifies, and the score reads that:

- A person, account or device on its own: email, SSN, phone, fax, first, last and full name, address, card number, card security code, IBAN, NPI, health plan id, license number, vehicle id, device id, biometric id and IPv4 address. Every match makes the column a PII candidate.
- A person only together with other columns: ZIP code, date, medical record number and URL. A column where every value matches is a candidate; below that, it depends on the match rate and on how unique the values are. The medical record number is here because its column names include plain account and customer ids.

The scan still reports an ICD-10 match, and the match does not set the flag, as before: a diagnosis
code names no one, and plain keys such as `C001` have the same form. What the detectors match, the confidence they report and the rules `decoy init`
proposes do not change. The strongest match sets the score when several detectors match. A custom
detector with an id of its own still adds nothing for its match; a column with any match can still get
up to 0.15 for unique values.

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

[Unreleased]: https://github.com/decoy-data/decoy-engine/compare/v0.28.25...HEAD
