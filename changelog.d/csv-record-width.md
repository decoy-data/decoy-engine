Breaking: `read_csv_source`, `scan_sources` and `run_pipeline` refuse a CSV file with a header when a record has more fields than the header; name every field in the header or remove the extra ones

### Changed (a CSV record with more fields than the header is refused, CSV-RECORD-WIDTH, 2026-12-28)

A value of a CSV file is always read under the header name at its position. A record with more fields
than the header has no certain names, so scan, init, fit and run stop with
`source_file.column_count_mismatch` before any output. The text gives the table, the record, its line
and both numbers of fields, and no cell.

- A delimiter at the end of the records counts as one more field. If the header has it too, the widths
  agree and the file is read as before, with one unnamed column.
- A record with fewer fields is read as before, with empty last columns.
- The rule is the same for local, compressed and cloud files, whole or in chunks, and for lookup files.
- `docs/recipes.md` shows how to find the cause and repair such a file.
