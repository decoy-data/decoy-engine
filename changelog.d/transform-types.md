Breaking: a `filter` transform that compares a column with a literal of another type is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (types in table transforms, TRANSFORM-TYPES, 2026-12-28)

- A `filter` that compares a text column with a number (`age >= 18` on a CSV), or a number column with quoted text, is refused with `plan/expression_literal_type_mismatch`. The error names the place, the column and the edit.
- A type that only the values show is refused with `runtime/expression_literal_type_mismatch`, before the table gives output.
- A `filter` or `derive` that calculates with a text column (`age * 2` on a CSV) is refused by validation. It stopped the run before.
- `derive` joins text columns: `first_name + ' ' + last_name`. A missing part gives a missing result.
- A `filter` compares a timestamp column as a `when:` does: exact in every unit, with one answer for a blank row. A text that names no fixed moment and a number are refused, and so is a time with an offset on a column with no time zone, or one with no offset on a column with one.
- A blank cell in a `filter` counts as in a `when:`: `!=`, `not in` and `not (...)` keep the row, in every storage form and also in a calculation or a comparison of two columns. In a column of a nullable type, such as an integer column with blanks, the row was dropped. A comparison in a `derive` gives True or False for such a row; it gave an empty cell.
- A list in a `filter` takes text, numbers, `True` and `False` only. `None`, and a column inside the list, are refused.
- A column that holds a dictionary compares by its values, not by the order of the dictionary.
- A `filter` that compares a `date` column with a quoted day is refused. Use a timestamp column, or a `when:`.
- A transform reads a CSV column as text, also when the column has a number `logical_type`.
