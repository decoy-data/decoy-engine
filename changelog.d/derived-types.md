Breaking: a `derived` expression that compares a column with a literal of another type is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (a `derived` comparison uses one type, DERIVED-TYPES, 2026-12-28)

- A `derived` expression (mask or generate) that compares a column with a literal of another type (`k == 7` on text, `k == "7"` on a number, `active == "yes"`, `k == None`, or any literal on a date column) is refused with `plan/expression_literal_type_mismatch` before anything is published.
- The type is that of the values the column holds when the expression runs; a masked column is judged by its masked values. Validation refuses it earlier where the config shows the type.
- What to change: put the number in double quotes, or make the column hold numbers (`logical_type` declares a CSV column as a number). For a number column, remove the quotes.
- The error is a `PlanCompileError` with `path` (the place of the expression) and `reference` (the compared column). Its text never shows the expression or a value.
- Columns of mixed or unknown type, computed operands, the blank test of a `null_propagation` mode and `formula` are not judged.
