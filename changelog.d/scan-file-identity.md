### Fixed (one file for the reads of a scan, SCAN-FILE-IDENTITY, 2026-12-28)

A scan reads a local CSV or Parquet file more than once and pairs the reads row by row. A file
replaced or edited in between is now refused with `runtime.lazy_source_changed`, also when the new
file has the same number of rows. A scan of an unchanged file gives the same result as before.
