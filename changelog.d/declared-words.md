Breaking: a word such as `NA`, `n/a` or `null` in a CSV column with a `logical_type` is text, no longer an empty cell; to keep it empty, list it in `sentinel_to_null`

### Changed (words for no value in declared columns, DECLARED-WORDS, 2026-12-29)

pandas reads 18 words as empty cells, among them `NA`, `N/A`, `n/a`, `null`, `NULL`, `None` and `nan`. A column with a declared `logical_type` no longer does. An empty field stays an empty cell, and a column without a `logical_type` does not change.

- In a number, date or currency column the word follows `error_policy`: `fail` (the default) stops the run, `null` empties the cell and counts it, `quarantine` stores the row.
- In a `string` column the word is kept or masked like any other text. The country code `NA` no longer disappears.

To get empty cells as before, list the words of your file:

```yaml
- name: age
  strategy: passthrough
  logical_type: integer
  parse_format: {id: integer/ascii/v1}
  sentinel_to_null: {id: sentinel/exact/v1, values: ["NA", "n/a"]}
```

The summaries of `runtime/declared_integer_invalid`, `runtime/declared_decimal_invalid`, `runtime/declared_date_invalid` and `runtime/declared_currency_invalid` say so, and `DeclaredCastValueError.column` names the column.

An empty field of a declared column is now null for every reader, also `iter_csv_chunks(lexeme_columns=...)` and the profile, which gave the text `""`. With `exact_text=True`, `read_csv_source` gives an empty cell for an empty field of a declared column and the text `""` for one of another column. `CsvDialect` has a new optional field, `lexeme_columns`. `resolve_csv_dialect` and `build_lazy_source` fill it from a descriptor of `declared_casting.profile_descriptors(config)`, and `run_pipeline` fills it for a lazy CSV source.
