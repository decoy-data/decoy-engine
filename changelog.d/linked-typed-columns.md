### Changed (linked jobs with declared types stream to a checking sink, LINKED-TYPED, 2027-01-01)

A linked job with a declared `string`, `integer` or `date` type on a column that is not a key, or a
`redact` column with a number as its replacement, now streams to a sink that asks for its written
keys to be checked. Before, such a job was kept on the resident path. The types, values, empty
cells and cast counts are those of the resident run. One difference: a column that is empty in
every row and redacted with a number has the number's type (`int64` or `float64`) in Parquet
where a resident run gives `null`.
