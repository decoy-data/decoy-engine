### Changed (a CSV scan reads numbers as the file writes them, SCAN-READS-TEXT, 2026-12-27)

`scan_sources` gives the detectors the text of the columns that hold numbers in a local CSV file, so
leading zeros and written decimals count. A float column whose non-empty cells are all written as whole
signed 64-bit numbers has the type `integer` and an exact count of different values in the scanned rows.

An integer column of a Parquet file is scanned as whole numbers, exactly, also when it holds a null.

The scan stops with `runtime/lazy_source_changed` when the rows it reads the second time do not match
the first. `profile_columns` takes the optional `text`, the columns as the source writes them.
