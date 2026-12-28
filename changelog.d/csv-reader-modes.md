### Added (modes of the CSV reader, CSV-READER-MODES, 2026-12-28)

`read_csv_source` takes three modes and a new form of `columns`:

- `exact_text=True` keeps every cell as the text it is, `NA` and an empty field too.
- `text_columns` names the columns that stay text when the other types are guessed (`dtype=None`, whole
  reads).
- `date_columns` names the columns to parse as dates in such a read. A column with a cell that is no date
  stays text.
- `columns=n` parses the first n columns.

`read_csv_bytes` takes `dtype` and the same modes. A read without them gives the result it gave before.
