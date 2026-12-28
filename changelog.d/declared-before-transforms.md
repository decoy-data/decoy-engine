Breaking: a `filter`, `derive` or `sort` transform reads a column by its declared `logical_type`, no longer as text

### Changed (declared types in transforms, DECLARED-VIEW, 2026-12-28)

With `logical_type: integer` on a CSV column, `age >= 18`, `age * 2` and `sort` by `age` work on the number. With `logical_type: date`, `day >= '2024-01-31'` works. The table keeps its text until the declared cast, so `dedupe` does not change. The cast counts and stores the rows that are left after the transforms, as before; a `filter`, or a `sort` with a `limit`, can now leave other rows. A column with no declared type does not change.

What to edit in a config that declares a type and transforms the same column:

- `code == '007'` on a declared number is refused. Remove the quotes, or leave `logical_type` out to compare the text.
- `age != 'n/a'` is refused. Declare `n/a` in `sentinel_to_null` and filter with `age == age`. This removes each row without a value, not only those with `n/a`. To keep the empty ones, filter on a text copy of the column.
- `'x' + code` is refused. Join a text copy of the column. A text copy is a second column of the source without a `logical_type`.
- A comparison of the column with a text column is refused. Declare both with the same type, or compare a text copy.
- A cell that is a sentinel is empty for the transform: `status == 'NA'` no longer finds it.
- `sort` puts 9 before 10, so a `limit` after it can keep other rows.
- A cell that does not parse stops the run at the first transform that reads it when `error_policy` is `fail`. A text filter could remove the row before.
