### Fixed (faults found in a code review, HEALTH-ENGINE, 2027-01-01)

- `bucketize` with `declared_integer_output: null` on a column declared as a whole number compiles;
  it stopped with a Python error.
- The count of short spans that `text_mask` handled is the same in chunks as in one run.
- A starter reads `source.age` in a `when` as the column `age`, as a run does.
- `profile_columns` with `sample_strategy="head"` and a row cap reads the first rows. It took random
  rows, so its results can change.

### Added (rows set aside per table, HEALTH-ENGINE, 2027-01-01)

`QuarantineSummary.rows_by_table` gives the distinct rows removed from each table, and
`quality_metrics["quarantine"]` holds it. A caller no longer has to count them again.
