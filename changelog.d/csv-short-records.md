Breaking: a CSV record with fewer fields than the header is refused (`source_file.column_count_mismatch`).

### Changed (CSV rows with too few fields, CSV-SHORT, 2027-01-01)

A CSV with a header is refused when a record has fewer fields than the header, as a record with too
many already is. The message gives the record, the line and both counts. Blank lines are skipped as
before. To repair a file, put a missing cell back where it belongs, and write the delimiters of empty
cells at the end of a record (`2,bob@example.test,`).
