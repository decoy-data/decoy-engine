### Added (`parts` on a Parquet file source, SRC-PREFIX-E2, 2026-12-28)

A Parquet file source takes `parts`, a file-name pattern: `path` then names a folder, and the matching files are masked as one table, in name order. A part added, removed, replaced or renamed between the profile and the end of the run is refused with `runtime.lazy_source_changed`. Without the key, config dumps, plan hashes and outputs do not change. It adds the reason codes `config/source_file.parts_pattern_invalid` and `config/source_file.parts_format_unsupported`. Standalone subsetting refuses a source with `parts`. `ParquetFileSource.from_lazy` returns the supplied source's own reader, so it can return a CSV or fixed-width reader.

`read_as_text` works with `parts`: each part gives its whole numbers as text, so parts that store an ID in different integer types agree.

#### Changed (a replaced Parquet source file is refused, SRC-PREFIX-E2, 2026-12-28)

One `LazySource` reads one file: make a new one after the file was rewritten. Its first facts read (`footer_facts`, `schema`, `num_rows`, `column_null_counts`) pins the file, and every later read of another file, or of one changed since, is refused with `runtime.lazy_source_changed`, also when rows, schema and null counts are the same.
