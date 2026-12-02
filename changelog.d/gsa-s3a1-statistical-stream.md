### Changed (Statistical columns stream, GEN-STREAM-ALL S3a-1, 2026-12-01)

A `statistical` column that is fixed width (int, float, date or timestamp), has a fitted `cell_format`, has no `condition_on` and has no `null_probability` now generates through the streamed core. The output bytes equal the earlier whole-table draw for the same seed. The seed still comes from the pinned snapshot digest, so a file changed or deleted after compile changes nothing. Any other statistical column keeps the whole-table route, and so does a plan that holds an all-null `reference` to a statistical column.

The generation fidelity warning (`generation_fidelity_below_threshold`) gains the detail key `rows_scored`. On the streamed route the score covers the first 100,000 rows of each statistical column; the whole-table route still scores every row.

The capacity estimate for a config with a statistical column now adds the tables' floors, because the estimate cannot see the pinned specs. It can over-state memory for a plan that later takes the whole-table route.
