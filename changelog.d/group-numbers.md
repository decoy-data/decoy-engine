Breaking: a `monotone_walk`, masked or generated, gives new values for a group whose value text or group changes: a whole float below 2^53 (such as `101.0`, now written `101`), an integer that was read as a float (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell), and rows with no group value. A float such as `1.5` keeps its walk. A `group_key` over a float `group_by` writes a whole value below 2^53 as an integer (`101.0` is written `101`), so its key changes: mask tables that share these keys again together

### Fixed (whole numbers as group values, GROUP-NUMBERS, 2026-12-29)

- `grouped_series` takes each group value from its own column, so two integer ids above 2^53 are two
  groups for every `order_by` type, also in a generated table with an empty cell.
- A `monotone_walk` takes the same text of a group value as `group_key` does, so 101.0 walks like
  101. Rows with no group value, NaN included, are one group with a walk of its own.
- Walk values change once: a `monotone_walk`, masked or generated, gives new values for a group whose value text or group changes: a whole float below 2^53 (such as `101.0`, now written `101`), an integer that was read as a float (a float column, an unsigned column beside a numeric `order_by`, a signed column beside a float or unsigned `order_by`, or a generated integer column with an empty cell), and rows with no group value. A float such as `1.5` keeps its walk.
- `group_key` writes a whole float below 2^53 as an integer: `101.0`, `101` and the text `101` get one
  key. Other floats keep their key.
