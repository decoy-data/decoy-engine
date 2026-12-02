### Changed (The rest of statistical streams, GEN-STREAM-ALL S3a-2, 2026-12-02)

A `statistical` column with a fitted `cell_format` now generates through the streamed core for every spec kind (numeric, datetime, categorical and freetext), with or without a column `null_probability`. A categorical column with `condition_on` streams when its parent is an admitted column declared earlier in the same table. The output bytes equal the earlier whole-table draw for the same seed. The null mask still reads `snapshot_file` at run time, as the whole-table route does: a file replaced after compile changes the mask, and a deleted one fails the run before the first row is written.

The `generation_condition_parent_unseen` warning counts over all rows on the streamed route and keeps its text and detail. On a table with several conditioned columns, those records can come in a different order than the whole-table route gives them, but they still come before the fidelity record.

The fidelity sample is now priced by the widest text a column can draw, in the run-time preflight, the ledger reservation and the lifecycle estimate. The public estimate still cannot see the specs and is unchanged.
