Breaking: a `monotone_walk` over an integer group with a float or unsigned `order_by`, and a `group_key` over a float `group_by` with whole numbers, give new values: mask tables that share these keys again together

### Fixed (whole numbers as group values, GROUP-NUMBERS, 2026-12-28)

- `grouped_series` takes each group value from its own column, so two integer ids above 2^53 are two
  groups for every `order_by` type, and a `monotone_walk` is the same for an integer, float or
  unsigned `order_by`.
- `group_key` writes a whole float below 2^53 as an integer: `101.0`, `101` and the text `101` get one
  key. Other floats keep their key.
