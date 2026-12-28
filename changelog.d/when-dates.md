Breaking: a `when:` that compares a text column with `True`, a boolean column with quoted text, a date or timestamp column with a text that is no day or time of its kind, or a time or binary column with any literal is refused by `run_config_only_checks`, `compile_plan` and `run_pipeline`

### Changed (dates and other types in a `when:`, WHEN-DATES, 2026-12-28)

- A `when:` on a `date` column takes a quoted day: `day >= '2024-01-31'`, `day in ['2024-01-30', '2024-01-31']`. It selects the rows of those days on every route.
- A day or time past the year 2262 compares exactly on date and timestamp columns, also in a list.
- Every other pair of types is refused. When the schema is known, that is before any output. In a stream of chunks, a type that first shows in a later chunk is refused at that chunk; the chunks before it are already delivered. The error says what to write: quotes around `True` for a text column, no quotes for a true/false column, `YYYY-MM-DD` for a date, an offset for a timestamp with a time zone and none for one without.
- A blank cell counts the same in every storage form of a column: `!=`, `not in` and `not (...)` select it. In a Parquet file written by pandas with nullable types (`string`, `boolean`, `Float64`), `not (...)` left the blank rows out.
- `now`, `today`, a time with no day (`10:00`) and a time with a zone name that is not known (`05:15 EST`) are refused on a timestamp column. Write the day, and the offset as numbers.
- An empty text (`seen == ''`) on a timestamp column is refused. It selected the blank rows.
