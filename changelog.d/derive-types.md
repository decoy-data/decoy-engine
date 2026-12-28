Breaking: a `derive` transform that compares a column with a literal of another type is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (types in a derive, DERIVE-TYPES, 2026-12-28)

- A `derive` that compares a text column with a number (`age == 7` on a CSV), or a number column with quoted text, is refused with `plan/expression_literal_type_mismatch`. The new column had one value in every row.
