### Changed (table transforms in chunks, TABLE-OPS-CHUNKED, 2027-01-01)

An `auto` run of one table with `filter`, `derive`, `drop_column`, `limit` or `dedupe` on named
columns now streams when the same job without transforms would. A column that no transform names
is treated as in that job without transforms. A file written by pandas with a stored index keeps
the whole table in memory when a column could be left out, and so does every job that is not
admitted; `quality_metrics["table_ops"]` says which.
