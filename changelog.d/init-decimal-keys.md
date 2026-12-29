### Fixed (init keeps a decimal key, INIT-STARTERS, 2026-12-29)

`decoy init` wrote `redact` for a key that a Parquet file stores as a decimal, so every key became one value. It now
writes `hash` where it does for an integer key: the column is named like a key, or every value is a whole number and the
values look unique. For a decimal with places, the second rule needs `init` to read the whole file. The masked keys stay
different and join between Parquet files that store them with the same number of decimal places. The note beside the
column says how a CSV file can join it.

A column that holds a kind that must be removed, such as a card security code, is no longer written as `hash` because
another table has a column of the same name.
