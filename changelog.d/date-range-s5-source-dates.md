### Added (Checked source dates, DATE-RANGE-SENTINEL S5a-1a, 2026-11-30)

Two reason codes for the checked source read: `runtime/source_date_unrepresentable` and `runtime/source_date_type_unsupported`. No run route raises either yet. The checker `decoy_engine.io.check_source_dates` refuses a column that holds dates inside a container type. For a column a date strategy reads, it also refuses a date dictionary, pandas metadata that would change the column or cannot be read, and a `date64` with a time of day. The error names the table and the column, and no value.
