### Changed (a fitted number column keeps real values only with consent, FIT-REAL-NUMBERS, 2027-01-02)

A generated `statistical` number column whose snapshot holds `exact_values` (the observed numbers
of a column with few distinct values) now needs `allow_real_categories: true`, as a text label
does. Without it the config is refused at validate with `statistical_real_numbers_not_allowed`. A
`distribution` generator asks the same of a numeric snapshot with `exact_values`. A plain `decoy fit`
can keep exact values for an unflagged column (at most 30 distinct values, each on at least 10 rows);
what counts is whether the column holds a non-null `exact_values` block.
A column fitted as a quantile grid, and a column of a DP release, need nothing. The new
`snapshot_kept_value_columns(snapshot)` in `decoy_engine.generation.statistical` names the columns
that keep real values, labels or numbers, for a fit summary.
