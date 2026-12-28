Breaking: `read_csv_source`, `scan_sources` and `run_pipeline` refuse a CSV file with a header when a record has more fields than the header; name every field in the header or remove the extra ones

### Changed (a CSV record with more fields than the header is refused, CSV-RECORD-WIDTH, 2026-12-28)

A value of a CSV file is always read under the header name at its position. A record with more fields
than the header has no certain names, so scan, init, fit and run stop with
`source_file.column_count_mismatch`. The text gives the table, the record, its line and both numbers of
fields ("at least N" when a quoted field is still open), and no cell. A sample is checked for the rows it
returns.

- A delimiter at the end of the records counts as one more field. If the header has it too, the widths
  agree and the file is read as before, with one unnamed column.
- A record with fewer fields is read as before, with empty last columns.
- The rule is the same for local, compressed and cloud files, whole or in chunks. A lookup file with such
  a record is refused with `lookup_file_unreadable`.
- A run with a transactional sink, as `decoy run` uses, publishes nothing. A plain callable `sink` keeps the
  tables it was given before the refusal, because it publishes table by table.
- `docs/recipes.md` shows how to find the cause and repair such a file.
