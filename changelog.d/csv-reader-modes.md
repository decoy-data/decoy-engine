### Added (options of the CSV reader, CSV-READER-MODES, 2026-12-28)

`read_csv_source` takes two new options and a new form of `columns`:

- `exact_text=True` keeps every cell as the text it is, `NA` and an empty field too.
- `column_types={"zip": str, "day": date}` declares the types of some columns when the others are guessed
  (`dtype=None`, whole reads): text, or dates. A date column with a cell that is no date stays text.
  A name the file lacks, or a date column whose name occurs twice, is refused.
- `columns=n` parses the first n columns.

`read_csv_bytes` takes `dtype`, `exact_text` and `column_types` with the same result. A read without them gives the result it
gave before.
