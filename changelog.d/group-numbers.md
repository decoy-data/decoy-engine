Breaking: a `monotone_walk` over an integer group with a float or unsigned `order_by` (or an unsigned group with a signed `order_by`, also for small ids), and a `group_key` over a float `group_by` with whole numbers, give new values: mask tables that share these keys again together

### Fixed (whole numbers as group values, GROUP-NUMBERS, 2026-12-29)

- `grouped_series` takes each group value from its own column, so two integer ids above 2^53 are two
  groups for every `order_by` type, and a `monotone_walk` is the same for an integer, float or
  unsigned `order_by`. This changes the walk of an unsigned group beside a signed `order_by` too,
  also for small ids.
- A generated table keeps large ids apart when the group or order column has an empty cell.
- Rows of `grouped_series` with no group value are one group, whatever the column type.
- `group_key` writes a whole float below 2^53 as an integer: `101.0`, `101` and the text `101` get one
  key. Other floats keep their key.
