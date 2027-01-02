Breaking: the `distribution` generator refuses a numeric snapshot that holds `exact_values` unless the column sets `allow_real_categories: true`

### Changed (the distribution generator asks for the same consent, FIT-REAL-NUMBERS, 2027-01-02)

The `distribution` generator now asks for `allow_real_categories: true` when the numeric snapshot
it samples holds a non-null `exact_values` block, whether its fields sit under `stats` or at the
top level, and refuses with `plan/statistical_real_numbers_not_allowed` otherwise. A snapshot with
only a histogram is generated as before.
