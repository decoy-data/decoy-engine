### Changed (row-level leakage check compares own rows, LEAK-ROWLEVEL, 2026-12-12)

The leakage check compares each faker and date_shift cell with its own source cell. It no longer asks whether a masked value appears anywhere in the source column. A column with a `when` gate, an FK child column, or a column the scan cannot compare row by row keeps the earlier check: any source value that reappears in the output fails. A date_shift column's declared `preserve_values` rows are left out of the comparison. Every other column compares all its rows.
