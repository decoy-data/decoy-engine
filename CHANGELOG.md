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

### Added

- a strategy entry of an evidence record may say whether its rule has a condition (`conditional`). A record without it reads as before.

## [0.28.38] - 2027-01-01

### Breaking for consumers

- a link whose two columns do not declare the same `output_format`, or where only one declares one, is refused when the plan is compiled (`declared_type_strategy_incompatible`).
- a column that is empty in every row and redacted with a number has the number's type (`int64` or `float64`) in a Parquet file of a streamed linked job; a resident run gives `null`.
- with `post_scan.integrity` on, a date column with an `output_format`, or a number such as `007`, that a mask wrote back as the source spelled it stops the run on the sequential, full-frame and collected mixed routes. A run with a `source_loader` is checked on the sequential route only on a host that can write the check's scratch copy; on Windows it is deferred.
- `profile_columns` with `sample_strategy="head"` and a row cap reads the first rows, so its results can change.
- `decoy_engine.verification.passthrough_columns`, the check before a run and `unmask` treat a column with a composite provider as replaced, whatever its `strategy` says.
- the check of an aggregate's input types asks the provider registry of the caller, so a rebound provider can remove a compile refusal that the default registry gave.
- the warning `text_mask_sub_floor_span_handled` carries `spans.<detector>` keys in its detail besides `by_detector`.

### Changed (output_format on the two ends of a link, LINKED-DATE, 2027-01-01)

A relationship whose parent and child column do not declare the same `output_format`, or where only
one of them declares one, is refused at compile with `declared_type_strategy_incompatible`. The
error names the child column and, as its reference, the parent table and column. Give both columns
the same `output_format`, or give neither one. A job whose two ends write the key the same way
joins as before.

### Fixed (post-scan output check judges each table once, GATE-PER-TABLE, 2027-01-01)

With `post_scan.integrity` on, the sequential route (collected and with a sink), the resident
full-frame route and the collected mixed route now judge each table while the run holds what it
masked, and build the report from those results. A collected sequential or full-frame run
copies no source table to disk and reads none again at the end; a collected mixed run casts its
resident source once more to compare. The unified slice, out of core, the chunked and
split full-frame routes and the other staged sinks keep the earlier check, and the key check keeps
its private scratch copy of key columns. A run the check blocks seals no quarantine file on any
route. A mask table with no result or no source ends the run with a named reason. A date column with an
`output_format`, or a number such as `007`, that a mask wrote back as the source spelled it stops
the run on these routes, in memory and with a sink. A chunked run that keeps
its output in memory for the fidelity report keeps the source spelling for that check. A survivor
among covered cells is reported with its share of them. A mask table supplied by a `source_loader` is
judged on the sequential route with a sink too, on a host that can write the scratch copy the check
needs (not Windows); elsewhere the run is reported as deferred.

### Fixed (output formats in the output check, OUTPUT-COMPARE, 2027-01-01)

With post-scan integrity on, a column that declares an `output_format` is compared value against
value, so a value left as it was is found however it is written.

### Added (rows set aside per table, HEALTH-ENGINE, 2027-01-01)

`QuarantineSummary.rows_by_table` gives the distinct rows removed from each table, and
`quality_metrics["quarantine"]` holds it. A caller no longer has to count them again.

The recorded output of a full-frame run with a quarantine file gains only this one field.

### Fixed (faults found in a code review, HEALTH-ENGINE, 2027-01-01)

- `bucketize` with `declared_integer_output: null` on a column declared as a whole number compiles;
  it stopped with a Python error. An explicit `declared_integer_output: false` now gives the plan
  one option pair, as the serialized plan already did; the output type, values and route do not
  change.
- The count of short spans that `text_mask` handled is the same in chunks as in one run. The
  `text_mask_sub_floor_span_handled` warning also carries one integer `spans.<detector>` count for
  each detector that handled a span.
- A starter reads `source.age` in a `when` as the column `age`, as a run does. A column that a
  `when` compares only with text keeps its text read after a review; a column that it compares
  with a number stays a number.
- `profile_columns` with `sample_strategy="head"` and a row cap reads the first rows. It took random
  rows, so its results can change.
- The check of an aggregate's input types asks the provider registry of the caller for the columns a
  provider writes, as the planner does. A rebound provider can remove a compile refusal that the
  default registry gave.

### Fixed (e-mail search on long text, EMAIL-LINEAR, 2027-01-01)

`text_redact`, `text_mask` and every other search for e-mail addresses take time in line with the
length of a cell. The hits do not change.

`decoy_engine.detection` has three new functions: `contains_email(text)`, `contains_iban(text)` and
`count_holding_rows(array)`, which counts the rows of a text column (a view or a dictionary of text too) that hold each kind.
The warning codes `warning/unmasked_email_found`, `warning/unmasked_iban_found` and
`warning/unmasked_check_incomplete` are registered; no release gives these warnings yet.

### Added (which columns pass through, PASSTHROUGH-COLUMNS, 2027-01-01)

`decoy_engine.verification.passthrough_columns(config, table, columns)` says which of the written
columns of a table go out unmasked: a `passthrough` rule or no rule, a column that a `derive` makes
among them. A foreign key column counts when the key it copies goes out unmasked. It leaves out
a key that a masked parent key reaches, columns another rule writes, and generated tables.

A column with a composite provider is written by that provider, whatever its `strategy` says. The
check before a run and `unmask` now treat such a column as replaced instead of kept.

### Changed (more linked jobs run with a notice, LINKED-NOTICE, 2027-01-01)

A linked job that no bounded route can run, and whose size estimate does not confirm that it fits,
is now held whole and says so with `route/memory_may_not_fit`. Before, it was refused: a token
vault job, transforms on a lazy table, a size that could not be priced, or an estimate over the
routing budget. The one refusal left for such a job is a single input table that the engine can
see, before reading it, is larger than the memory limit. A table already in memory, or one the
resident fallback has read whole, is not judged that way.

This applies when the engine can read every table itself, byte-estimate routing is on (the
default) and the memory limit of the machine is known. A job with a `source_loader`, with
`byte_estimate_routing=False` or with no known limit is refused as before. A job that ran before
is judged as before: a priced key cycle over lazy tables is still refused when its tables together
are over the limit. A vault job of a key cycle that the resident fallback reads whole now runs
with the notice, also when its tables together are over the limit. The `full_frame_reject_rows`
rule is unchanged.

### Changed (linked jobs with declared types stream to a checking sink, LINKED-TYPED, 2027-01-01)

A linked job with a declared `string`, `integer` or `date` type on a column that is not a key, or a
`redact` column with a number as its replacement, now streams to a sink that asks for its written
keys to be checked. Before, such a job was kept on the resident path. The types, values, empty
cells and cast counts are those of the resident run. One difference: a column that is empty in
every row and redacted with a number has the number's type (`int64` or `float64`) in Parquet
where a resident run gives `null`.

## [0.28.37] - 2027-01-01

### Breaking for consumers

- the engine needs `pandas` 2.3.3 or later (below 3), `polars` 1.44.2 or later (below 2), `pyarrow` 26.0.1 or later and `pydantic` 2.14.4 or later; upgrade an older one.
- a CSV record with fewer fields than the header is refused (`source_file.column_count_mismatch`).
- a CSV file that starts with two byte order marks is refused.

### Changed (library versions, LOCK-PARITY, 2027-01-01)

The engine needs pandas 2.3.3, polars 1.44.2, pyarrow 26.0.1 and pydantic 2.14.4 or later, the
versions it is tested with and the command line installs.
A config error of a type that pydantic 2.14 added now says what is wrong, not only that the value
is not valid.

### Changed (CSV rows with too few fields, CSV-SHORT, 2027-01-01)

A CSV with a header is refused when a record has fewer fields than the header. The message gives the
record, the line and both counts. Blank lines are skipped. To repair a file, put a missing cell back
where it belongs, and write the delimiters of empty cells at the end of a record
(`2,bob@example.test,`).

### Fixed (declared text on a categorical column, CAT-TEXT, 2026-12-31)

A categorical (dictionary) Parquet column of strings with a declared text type is read as text.
Before, the run refused it with `declared_cast_input_type_incompatible`.

### Fixed (date_shift on a declared date with an output format, DATE-TYPED, 2026-12-31)

A declared date column with `date_shift` and an `output_format` now stays a date up to the output,
where the format writes it once. Before, a clean cell was refused as `declared_date_invalid` on
every route. A column without `output_format` writes the same text as before.

What does not work yet:

- A linked date key where only one side has an `output_format`. With the format on the child only,
  the job is refused, or with `error_policy: null` the child key is emptied and counted in
  `quality_metrics["declared_casting"]`. With the format on the parent only, the job is refused.
- A sequential run with the integrity check can refuse a job whose dates are preserved.

### Changed (orphan counts and fixed-width errors, ORPHAN-COUNT, 2027-01-01)

A job with `orphan_policy: preserve` or `remap` that finds orphan rows now says so, as `warn`
does: one `orphan_fk` warning per relationship, with the count in `orphan_rows`. Its `note` says
that the rows keep their original key values (`preserve`) or that the parent column's rule was
applied to their keys (`remap`; a key the rule cannot mask is handled as a row error). The job is
not blocked and its output does not change. One entry point cannot count:
`run_mask_pipeline_chunked` masks a child without its parent's keys, so no warning from it does not
mean that there are no orphan rows.

A fixed-width line that cannot be read now has the reason code `runtime/fixed_width_parse_error`. The
error names the table, and carries `line`, `column`, `expected_length` and `found_length` where
they apply. The message says what to fix and does not hold the line's content.

## [0.28.36] - 2027-01-01

### Fixed (text lengths with empty cells, MEM-NOTICE, 2026-12-31)

A text column with empty cells now has an average and longest length in the profile, measured over
the cells that have a value. The free-text advisory can therefore warn on a long text column with
empty cells, and stops warning on a short code column whose name only suggested free text.

A job that holds its data sends the memory notice even when a text width is unknown. A plan made
without a `sink` says its answer is provisional when a sink could change it
(`RoutePlan.memory_notice_provisional`).

### Added (memory notice, MEM-NOTICE, 2026-12-31)

A job that holds its data and may need more memory than there is sends one notice,
`route/memory_may_not_fit`. The notice carries the estimated need, the limit and whether the limit is
a container's. The event can carry a first figure: for a table with transforms it can be sent before
the route is known, and `quality_metrics["memory_notice"]` then records the figure of the route that
ran. `explain_pipeline` returns an estimate in `RoutePlan.memory` with
`RoutePlan.memory_notice_due`; the run can arrive at another figure. The notice replaces the
`fk_sequential_fit_unverified` warning of the sequential route.

A linked job with a key cycle, or with `fidelity_report` or `post_validation` on, that the byte
estimate cannot show to fit runs and sends the notice. It is refused when the input alone is over the
memory limit (`runtime/fk_input_exceeds_memory`), when a measured peak is far over it, with a token
vault, or when there is no price or no known limit. A vault job that fits takes its bounded route.

Known limits: `explain_pipeline` with the resident fallback reads the whole table. The notice can come after the pandas copy a resident transform makes. A mixed generate-and-mask job and a sequential job without a sink are not priced for the output they keep. The price counts characters where text takes more than one byte for each, and it may read a Parquet footer a second time.

### Added (linked jobs stream to a sink that asks, LINKED-WRITTEN-KEYS, 2027-01-01)

A sink that sets `gate_checks_written_keys = True` and has `write`, `write_batches`, `commit` and
`abort` can receive a linked, pure masking job as it is written: the engine keeps only the declared
key columns and checks them before the commit, with the same verdict and report as a resident run.
`written_keys_admitted` says whether a job qualifies. Through such a sink a column that is empty in
every row is `string` in Parquet output where a resident run gives `null`. A full disk while the
keys are kept fails the run and publishes nothing.

A strict run (`execution_mode="stream"`) with such a sink is refused with
`runtime/post_scan_integrity_sink_unreadable`, also for a job that otherwise qualifies. On the
sequential route `write` can receive a whole table; only the out_of_core route calls
`write_batches`. The four methods alone therefore do not bound memory.

Limits: a job with a declared column type does not qualify. On Windows a sequential linked run cannot
write the key files.

### Changed (table transforms in chunks, TABLE-OPS-CHUNKED, 2027-01-01)

An `auto` run of one table with `filter`, `derive`, `drop_column`, `limit` or `dedupe` on named
columns can run in chunks when the same job without transforms would: a lazy source and a
transactional sink. The columns the transforms name are still read whole. The output then goes to
the sink and is not in `result.outputs`, as for other jobs that stream. In one filter job over 4
million rows and 15 columns, run both ways, the peak was about 1.4 GiB in chunks and 8.5 GiB with the
whole table.

A column that no transform names is treated as in the job without transforms, and only in the rows
that are kept. Source dates are the exception: they are checked before rows are chosen, so a date
that cannot be represented fails the job also in a row that is dropped. A filter that keeps no row
runs as a whole table, as does every job that is not admitted, such as one with quarantine or with a
Parquet file whose pandas footer is more than a plain record of its columns (a stored index, for
example). A job that could have run in chunks (one table, a lazy source, a sink that takes batches)
has `quality_metrics["table_ops"]`, which says which way it ran and why. Other jobs do not have it.

The memory notice of a run in chunks is priced from what the transforms and one chunk hold, not from
the peak of the process. `explain_pipeline` says that such a job is decided from the data
(`probe_required`) and marks its notice as provisional.

### Fixed (Parquet read in parts, KEY-STREAM, 2027-01-01)

A job that reads Parquet in parts no longer reads a column of every row group ahead of the first
part. With PyArrow 25 or later the key check of linked tables held each key column whole, so its
memory grew with the rows. One very large row group is still read at once, and the DuckDB scan of
a source still reads some batches ahead.

Measured with linked tables through the command line on a Mac with PyArrow 26.0.1, peak memory in
MiB, this release without and with the batched reads: 4 million child rows, 1,351 and 1,072 (Parquet), 1,467 and 1,155 (CSV);
16 million child rows, 2,279 and 1,150 (Parquet), 2,211 and 1,248 (CSV). With a 1 GiB memory limit and 16
million child rows, over three runs: about 1,930 to 2,150 and 795 to 946 (Parquet), about 2,030 to 2,060
and 917 to 988 (CSV); a seventh run reached 1,028. Run time did not change beyond the spread between
runs.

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

[Unreleased]: https://github.com/decoy-data/decoy-engine/compare/v0.28.35...HEAD
