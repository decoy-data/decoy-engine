Breaking: a `filter`, `derive` or `sort` transform reads a column by its declared `logical_type`, no longer as text

### Changed (declared types in transforms, DECLARED-VIEW, 2026-12-28)

With `logical_type: integer` on a CSV column, `age >= 18`, `age * 2` and `sort` by `age` work on the number. With `logical_type: date`, `day >= '2024-01-31'` works. The table keeps its text until the declared cast, so `dedupe` does not change. A column with no declared type does not change.

What to edit in a config that declares a type and transforms the same column:

- `code == '007'` on a declared number is refused. Remove the quotes, or leave `logical_type` out to compare the text.
- `age != 'n/a'` is refused. Declare `n/a` in `sentinel_to_null` and filter with `age == age`.
- `'x' + code`, and a comparison of the column with a text column, are refused. Declare both columns with the same type.
- A cell that is a sentinel is empty for the transform: `status == 'NA'` no longer finds it.
- `sort` puts 9 before 10, so a `limit` after it can keep other rows.
- A cell that does not parse stops the run at the first transform that reads it when `error_policy` is `fail`. A text filter could remove the row before.

### Fixed (exact decimals and days in a condition, DECLARED-VIEW, 2026-12-28)

- A decimal column compares with the number as it is written, in a `when:` and in a transform: `price == 1.10` finds 1.10. It found nothing.
- A `filter` compares a `date` column with a quoted day.
- A `derive` that names one column copies it, also text and dates. It stopped the run.
- A text column beside a column of another type is refused in a transform. Every row had the same answer.
