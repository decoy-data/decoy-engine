### Added (declared sentinel dates in fitted datetime columns, DATE-RANGE-SENTINEL S7, 2026-12-03)

A fit can now count chosen calendar dates exactly. `distribution_snapshot_document` and `compute_distribution_snapshot` take `preserve_values_by_column`, a mapping of column name to ISO dates. Each named date column gets `stats.sentinels`, one `{date, count}` entry per declared day (a zero included), and its `min`, `max` and `year_bins` leave those rows out. The option needs `include_values=True` because the dates are real values; a redacted fit refuses it before writing. A fit that uses it writes `distribution-snapshot/v2` with one-year ranges. A fit without it is byte for byte as before.

A `statistical` generate column names the same dates in `preserve_values`. A declared day comes out as itself at its observed rate, and no other row lands on it. Both fitted date generators do this: the statistical sampler, and the `distribution` strategy when it is given the whole fit as `snapshot_document`. The loader refuses, with no date or count in the message, a declaration that does not match the recorded days, a recorded day with no declaration, a malformed or inconsistent block, and a block in a snapshot that is not a raw release. A generated `windowed_date` column accepts `preserve_values` too, so a derived cell keeps its anchor's sentinel.

#### Changed (calendar-date columns and datetime bounds)

A column of plain `datetime.date` cells is now a datetime column in the fit and a date column in the profile. It was a categorical or a mixed column, and a `9999-12-31` cell was dropped by a nanosecond parse. The cell is now counted once (snapshot year bin 9999, profile decade 9990s). A column that mixes dates with other cells keeps its old kind.

A fitted datetime bound with more than microsecond precision, or with a UTC offset, is now refused with `plan/generation_unbounded_column` on plan compile, on `sample_column` and on window admission. Python 3.10 refused the first at compile and 3.11 drew a value below the fitted minimum; the second failed at the draw with an uncoded `TypeError`.

Snapshot format: `stats.sentinels` is an optional field inside `distribution-snapshot/v2`. Readers from before it read the ordinary bins and emit no sentinel.

Seeded output of a fitted date range from `snapshot_document` can change for the same seed, because a draw now picks its range once and is placed on the range's open instants. A fit with no declared dates keeps its draws.
