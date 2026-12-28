Breaking: a `derived` expression that compares a text column with a number, or a number column with quoted text, is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (a `derived` comparison uses one type, DERIVED-TYPES, 2026-12-28)

- A `derived` expression (mask or generate) that compares a text column with a number (`k == 7`, `k in [7]`, `k > 7`), or a number column with quoted text (`k == "7"`), is refused with `plan/when_literal_type_mismatch` before anything is published.
- The type is that of the values the column holds when the expression runs; a masked column is judged by its masked values. Validation refuses it earlier where the config shows the type.
- What to change: put the number in double quotes, or make the column hold numbers (`logical_type` declares a CSV column as a number). For a number column, remove the quotes.
- The error is a `PlanCompileError` with `path` (the place of the expression) and `reference` (the compared column). Its text never shows the expression or a value.
- Booleans, dates, columns of mixed types, computed operands, the blank test of a `null_propagation` mode and `formula` are not judged.
