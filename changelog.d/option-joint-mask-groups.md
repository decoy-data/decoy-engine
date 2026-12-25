Breaking: `run_config_only_checks`, `compile_plan` and `run_pipeline` require a `joint_mask` column to list itself in `provider_config.columns` and every listed column to be declared in the table, and refuse `joint_mask` as a nested child

### Changed (joint_mask column list rule, OPTION-VALUE-RULES-B, 2026-12-25)

`provider_config.columns` of a `joint_mask` column is a list of distinct, non-empty column names that holds the declaring column, and every name is a declared column of the same table. `joint_mask` is refused as a `nested` child strategy. Both are checked at plan compile and again by the handler.

Reasons: new `plan/joint_mask_columns_invalid` and `plan/joint_mask_unsupported_in_nested`.
