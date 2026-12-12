### Changed (row-level leakage check compares own rows, LEAK-ROWLEVEL, 2026-12-12)

The leakage check compares each faker and date_shift cell with its own source cell. It no longer asks whether a masked value appears anywhere in the source column. A column with a `when` gate is reported as not checked (`when_gated`) and passes, as `leak_check_skip_when` does. A date_shift column's declared `preserve_values` rows are left out of the comparison. Every other column compares all its rows. A column the scan cannot read is reported as not checked and fails. It never passes unread.
