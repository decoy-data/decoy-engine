Breaking: a `derive` transform that compares a column with a literal of another type is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (types in a derive, DERIVE-TYPES, 2026-12-28)

- A `derive` follows the type rule of a `filter`. A comparison of a text column with a number (`age == 7` on a CSV), or of a number column with quoted text, is refused with `plan/expression_literal_type_mismatch`, or with the `runtime/` code when only the values show the type. The new column had the same answer in every row. Quote the number (`age == '7'`), or remove the quotes for a number column.
- `None` or a column in a list, a text that is no day beside a `date` column, and a text that names no fixed moment beside a timestamp column are refused too.
- A calculation is judged by the type of its result, in a `filter` too: `first_name + 'x' == 7` is refused.
- Validation judges a CSV column that the config does not list, and the run judges a column with no value by the type that the source gives it.
