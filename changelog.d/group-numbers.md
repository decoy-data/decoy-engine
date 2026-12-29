Breaking: a `monotone_walk` over float or missing group values, over an integer group with a float or unsigned `order_by` (or an unsigned group with a signed `order_by`), or generated over an integer group with an empty cell, and a `group_key` over a float `group_by` with whole numbers, give new values: mask tables that share these keys again together

### Fixed (whole numbers as group values, GROUP-NUMBERS, 2026-12-29)

- `grouped_series` takes each group value from its own column, so two integer ids above 2^53 are two
  groups for every `order_by` type, and a `monotone_walk` is the same for an integer, float or
  unsigned `order_by`. This changes the walk of an unsigned group beside a signed `order_by` too,
  also for small ids.
- A generated table keeps large ids apart when the group or order column has an empty cell. A
  generated `monotone_walk` over small ids changes once too when the group column has an empty cell.
- A `monotone_walk` takes the same text of a group value as `group_key` does, so a float group of
  101.0 walks like the integer 101. This changes the walks over float group values, masked and
  generated.
- Rows of `grouped_series` with no group value, NaN included, are one group. Their walk is new and
  is not the walk of the text `None`.
- `group_key` writes a whole float below 2^53 as an integer: `101.0`, `101` and the text `101` get one
  key. Other floats keep their key.
