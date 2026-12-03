### Changed (post-mask sentinel exclusion, DATE-RANGE-SENTINEL S6, 2026-12-03)

The post-mask residual-PII check now leaves declared sentinel rows out of its source comparison. A `date_shift` or `bucket_perturb` column that lists a date in `preserve_values` keeps those rows unmasked on purpose. Before, a column made of such rows read as a mask that did not fire and graded `fail`. Now only the other rows count, so a real unchanged row still grades `fail`.

A residual-PII finding on such a column carries a new field, `declared_sentinel_rows`, the number of rows left out, and its message says so. A column that declares no sentinels has no such field, so existing reports keep their shape. A column with a `when` gate is not excluded. `windowed_date` columns are not excluded either: their derived cell holds the anchor's sentinel, never the source value.

Policy validation reads whole-column equality from the full columns, so a column that is unchanged only because every non-null row is a declared sentinel date grades `info`, not `fail`. A date column that holds only nulls matches no sentinel on either path.

Limit: a column with a `when` gate keeps every row comparable in the post-mask check. Its declared sentinel rows are therefore not excluded, and its check can grade `fail`.
