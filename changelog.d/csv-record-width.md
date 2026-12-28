Breaking: `read_csv_source`, `scan_sources` and `run_pipeline` refuse a CSV file with a header when a record has an extra field that holds something; quote a value that holds the delimiter, name every field in the header or remove the extra ones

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
