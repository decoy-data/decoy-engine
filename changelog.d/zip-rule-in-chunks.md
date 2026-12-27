### Changed (a ZIP column runs in chunks, ZIP-CHUNKS, 2026-12-27)

- A `geo_generalize` column that keeps 3 digits or nothing no longer needs the whole file in memory. This holds for `type: zip` with `zip3` as the only step before `suppress` and a `k_threshold` of 20,000 or less. Such a job runs on the chunked route, on the out-of-core route for tables with a foreign key, and beside generated tables.
- The output and the numbers in the warnings are the same as in a run with the whole file. A run gives at most one warning of each kind per column. A ZIP column of a table without rows is text.
- Every other cascade or `k_threshold` keeps its present route.
