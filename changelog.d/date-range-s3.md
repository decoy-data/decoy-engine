### Changed (windowed_date preserve_values, DATE-RANGE-SENTINEL S3, 2026-12-03)

`windowed_date` now accepts `preserve_values`, a list of ISO dates that mark sentinel anchors. A row whose anchor is a declared date, such as `9999-12-31`, gets that same date as its derived cell, never the derived column's own source value. The row is kept, and the other rows draw the offsets they would have drawn anyway.

An anchor outside 1700-01-01 to 2200-12-31 that is not declared now fails with `runtime/date_outside_strategy_range`, the code `date_shift` and `bucket_perturb` use. The reason `runtime/windowed_date_anchor_out_of_range` is deprecated and replaced by it. The offset check keeps `runtime/windowed_date_offset_out_of_range`.

The kept rows are counted in `quality_metrics["date_preserve"]`. A declared day with a malformed clock is refused as an invalid anchor. `preserve_values` applies to masked `windowed_date` columns only, not to generated ones.

The generated output of `windowed_date` is unchanged for every input that has no out-of-range anchor. Only the error code and text of an out-of-range anchor changed.
