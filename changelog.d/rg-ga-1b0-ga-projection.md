### Fixed (GA output projection for derive targets and stored index, RG-GA-1b0, 2026-12-12)

At GA, where `unconfigured_column_policy` defaults to `error`, two valid jobs were refused with `undeclared_output_columns`. A `derive` transform target that is not listed in `columns` now counts as a declared output when no later transform drops it. The sequential route no longer counts the stored pandas index as an output column, as the full-frame route already did. Both fixes are inactive before GA, where the default is `warn`.
