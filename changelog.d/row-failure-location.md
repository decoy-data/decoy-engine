### Fixed (a run that stops on a value names the table and column, ROW-FAILURE-LOCATION, 2026-12-28)

`RowErrorsFailedError`, `DeclaredCastValueError` and `StrategyError` carry `table` and `column`, and
their reason record carries `table.column` as `context.object_ref`. `RowErrorsFailedError` names the
first failing column in table and column order. A `StrategyError` carries them on the pandas
full-frame and sequential routes. A name that is not safe to print is left out, and no cell is added.
