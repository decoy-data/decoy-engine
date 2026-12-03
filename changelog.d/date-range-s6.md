### Changed (post-mask sentinel exclusion, DATE-RANGE-SENTINEL S6, 2026-12-03)

The post-mask residual-PII check now leaves declared sentinel rows out of its source comparison. A `date_shift` or `bucket_perturb` column that lists a date in `preserve_values` keeps those rows unmasked on purpose. Before, a column made of such rows read as a mask that did not fire and graded `fail`. Now only the other rows count, so a real unchanged row still grades `fail`.

A residual-PII finding on such a column carries a new field, `declared_sentinel_rows`, the number of rows left out, and its message says so. A column that declares no sentinels has no such field, so existing reports keep their shape. A column with a `when` gate is not excluded. `windowed_date` columns are not excluded either: their derived cell holds the anchor's sentinel, never the source value.
