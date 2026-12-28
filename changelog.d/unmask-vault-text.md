### Changed (unmask says that vault values are text, UNMASK-TEXT, 2026-12-28)

- A column that `unmask_pipeline` restores from a vault is text, whatever type the source had. When every restored value reads as a number or a date, the report says so. Convert the column if you need the source type.
