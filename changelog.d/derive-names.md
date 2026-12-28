### Fixed (functions in a listed `derive`, DERIVE-NAMES, 2026-12-28)

- A `derive` column listed under `columns` runs when its expression calls a function or uses a word operator: `abs(age)`, `age in [7, 9]`, `age > 3 and ok`. Validation accepted it, and the run stopped with `source_file.declared_column_missing`.
- A column may carry the name of a function, such as `abs`: `abs(abs)` calls the function on the column.
- An error about two types names the column, not the function.
