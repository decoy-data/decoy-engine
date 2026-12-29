### Changed (starter configs read whole-number keys as text, READ-AS-TEXT, 2026-12-29)

- `starter_config` adds each integer column of a Parquet file that it hashes to `read_as_text` of the source. The same ID then gets the same masked value in a Parquet file and in a CSV file, also in two separate runs with one secret.
- A key that is text in one file and an integer in a Parquet file is now one shared key, with one namespace.
- A review keeps the lines in step with the strategies: a column that is no longer `hash` loses its line, and a line that you wrote yourself stays.
- The note on the column says why the line is there and that a condition on it needs quotes. A decimal column gets no line, and its note says how to add one.
- A new starter gives such a column other masked values than an older starter. A config that you already have does not change. If you pass the table to `run_pipeline` yourself, pass the column as text.
