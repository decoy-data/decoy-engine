Breaking: a `when:` that compares a text column with a number, or a number column with quoted text, is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (a `when:` compares values of one type, WHEN-TYPES, 2026-12-28)

- A `when:` that compares a text column with a number (`code == 7`), or a number column with quoted text (`age == '18'`), is refused by validation and by the run with `plan/when_literal_type_mismatch`, before any output. This holds for every comparison, `in`, `not in`, and each part of `and`, `or` and `not`.
- What to change: a CSV column is text, so put the number in quotes (`code == '7'`). To compare a CSV column by size, declare it as a number with `logical_type`. For a number column, remove the quotes.
- The error is a `PlanCompileError` with `path` (the place of the condition) and `reference` (the compared column, empty when its name is not safe to print). Its text never shows the condition or a value.
- `run_config_only_checks` takes an optional `sources`, the schemas a caller has read, and then checks the types of Parquet columns too.
- Text order (`code > 'M'`), quoted dates on a timestamp column, booleans, and the tests for a value (`code >= ''`, `age < 0 or age >= 0`) work as before.
