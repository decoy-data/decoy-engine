Breaking: a `monotone_walk`, masked or generated, gives new values wherever its group value is a float or was read as one (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell) and for rows with no group value, and a `group_key` over a float `group_by` with whole numbers does too: mask tables that share these keys again together

### Fixed (whole numbers as group values, GROUP-NUMBERS, 2026-12-29)

- `grouped_series` takes each group value from its own column, so two integer ids above 2^53 are two
  groups for every `order_by` type, also in a generated table with an empty cell.
- A `monotone_walk` takes the same text of a group value as `group_key` does, so 101.0 walks like
  101. Rows with no group value, NaN included, are one group with a walk of its own.
- Walk values change once: a `monotone_walk`, masked or generated, gives new values wherever its group value is a float or was read as one (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell) and for rows with no group value.
- `group_key` writes a whole float below 2^53 as an integer: `101.0`, `101` and the text `101` get one
  key. Other floats keep their key.
