### Fixed (init keeps a decimal key, INIT-STARTERS, 2026-12-29)

`decoy init` wrote `redact` for a key that a Parquet file stores as a decimal, so every key became one value. It now
writes `hash` where it does for an integer key: the column is named like a key, or every value is a whole number and the
values look unique. The masked keys stay different and join between Parquet files that store them with the same number
of decimal places. To join such a key with a CSV file, declare the CSV column with `logical_type: decimal` and the same
scale; the note beside the column says so.
