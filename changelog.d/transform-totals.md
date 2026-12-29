### Changed (method calls over whole numbers in table transforms, TRANSFORM-TOTALS, 2026-12-29)

- A method call in a `derive` or `filter` (`v.sum()`, `v.cumsum()`, `v.prod()`, `v.abs()`, `v.mul(3)`) with a result past the `int64` range is refused with `derive_expression_error` or `filter_expression_error`.
- `index` in a calculation follows the rules of a whole-number column.
