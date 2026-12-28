Breaking: a `derive` over whole numbers gives `int64` (or `uint64`) whatever the size of the source column

### Changed (whole numbers in table transforms, TRANSFORM-INTEGERS, 2026-12-28)

- A `derive` or `filter` expression calculates whole numbers in 64 bits, for every integer type of the source, with or without an empty cell.
- A result above the `int64` range is `uint64`. A result that fits neither type is refused with `derive_expression_error` or `filter_expression_error`.
- A whole number to a negative power (`v ** -1`) is refused in every case. Use `v ** -1.0` for the fraction.
- A number may stand before `//` (`7 // v`).
- A `derive` that only copies a column keeps its type.
