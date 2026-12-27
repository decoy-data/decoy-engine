### Changed (a ZIP column runs in chunks, ZIP-CHUNKS, 2026-12-27)

- A `geo_generalize` column that keeps 3 digits or nothing no longer needs the whole file in memory. This holds for `type: zip` with `zip3` as the only step before `suppress` and a `k_threshold` of 20,000 or less. Such a job runs on the chunked route, on the out-of-core route for tables with a foreign key, and beside generated tables.
- The output and the numbers in the warnings are the same as in a run with the whole file. A run gives one warning per column.
- A cascade with `zip5`, `state` or a grid level, or a higher `k_threshold`, counts over the whole column. It runs as before.
