Breaking: a `derive` over whole numbers gives `int64` (or `uint64`) whatever the size of the source column

### Changed (whole numbers in table transforms, TRANSFORM-INTEGERS, 2026-12-28)

- A `derive` or `filter` expression calculates whole numbers in 64 bits, for every integer type of the source, with or without an empty cell.
- A result above the `int64` range is `uint64`. A result that fits neither type is refused with `derive_expression_error` or `filter_expression_error`.
- A column of whole numbers to a negative power (`v ** -1`) is refused. Use `v ** -1.0` for the fraction.
- `//` and `%` by zero are refused with the same codes. `//` rounds down, and `%` gives the remainder that belongs to it.
- What an operand holds decides, not how it is written: `v.fillna(0) + 1` and `v + True` follow the same rules.
- A comparison of a calculated whole number with a literal (`v + 1 == 9007199254740993`) is exact, as for a column.
- A dictionary-encoded whole-number column and a yes/no column may have empty cells in a calculation, a comparison or a copy.
- A number may stand before `//` (`7 // v`).
- A `derive` that only copies a column keeps its type.
