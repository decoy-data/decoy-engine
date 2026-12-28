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
