Breaking: a CSV source that cannot be read raises `PipelineValidationError` with a `source_file.*` code; callers that matched `chunked_passthrough_value_unrepresentable`, an `EmptyDataError` or a parser error for these must match the new codes.

### Changed (typed reasons for a CSV source that cannot be read, CSV-FAULT-REASONS, 2026-12-30)

A CSV source that cannot be read now gives a typed reason and the table (`PipelineValidationError.table`, as the name policy shows it; empty for a cloud source that has no table):

- `config/source_file.empty`: the file holds no data. A headerless file with no rows gives this too; it gave `source_file.column_count_mismatch`.
- `config/source_file.not_utf8`: the file is not UTF-8 text.
- `config/source_file.damaged_compressed`: a compressed file is damaged or cut short, or an archive holds more than one file.
- `config/source_file.unterminated_quote`: a quoted field has no closing quote. A headerless file gave `source_file.column_count_mismatch`.

The same reasons come from local reads, the cloud CSV readers, the capacity estimate and a run. `scan_sources` sets `table` on every `PipelineValidationError` it passes on. A NUL byte, a lone carriage return and a row with too many fields keep their codes. A row with too few fields is still accepted.
