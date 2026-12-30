### Fixed (where a generate column is refused, F07, 2026-12-30)

A config refusal about a generate column now ends with the table and column names. A name that
is not a plain name, such as a connection string, is left out. A `reference`
column that names a table or column the config does not have is refused at
`tables[i].generate_columns[j]`, where the refusal had no location.
