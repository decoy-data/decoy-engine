Breaking: a generated `statistical` number column whose snapshot holds a non-null `exact_values` block needs `allow_real_categories: true` on the column, and a snapshot column whose `stats` is not an object is refused

### Changed (a fitted number column keeps real values only with consent, FIT-REAL-NUMBERS, 2027-01-02)

A generated `statistical` number column whose snapshot holds `exact_values` (the observed numbers
of a column with few distinct values) now needs `allow_real_categories: true`, as a text label
does. Without it the config is refused at validate with `plan/statistical_real_numbers_not_allowed`.
A column fitted as a quantile grid, and a column of a DP release, need nothing. A plain
`decoy fit` can keep exact values for an unflagged column (at most 30 distinct values, each on
at least 10 rows); what counts is whether the column holds a non-null `exact_values` block. A
missing or null `stats` means empty; any other shape that is not an object is refused with
`plan/statistical_snapshot_schema_mismatch`. The new `snapshot_kept_value_columns(snapshot)` in
`decoy_engine.generation.statistical` names the columns that keep real values (labels, numbers,
observed sentinel dates and joint cells), in the order of the snapshot, for a fit summary.
