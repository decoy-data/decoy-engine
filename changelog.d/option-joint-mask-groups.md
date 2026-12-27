Breaking: `run_config_only_checks`, `compile_plan` and `run_pipeline` require a `joint_mask` column to list itself in `provider_config.columns` and every listed column to be declared in the table, and refuse a `joint_mask` group on a foreign key child when nothing else masks a listed column, and `joint_mask` as a nested child

### Changed (joint_mask column list rule, OPTION-VALUE-RULES-B, 2026-12-25)

`provider_config.columns` of a `joint_mask` column is a list of distinct, non-empty column names that holds the declaring column, and every name is a declared column of the same table. A `joint_mask` column that is a foreign key child takes its values from the parent and does not write the other listed columns, so each of them needs a strategy of its own (with no `when`) or another group. `joint_mask` is refused as a `nested` child strategy. All of this is checked at plan compile; the handler checks the list and the nested child again.

Reasons: new `plan/joint_mask_columns_invalid` and `plan/joint_mask_unsupported_in_nested`.
