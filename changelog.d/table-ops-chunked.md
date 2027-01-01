### Changed (table transforms in chunks, TABLE-OPS-CHUNKED, 2027-01-01)

An `auto` run of one table with `filter`, `derive`, `drop_column`, `limit` or `dedupe` on named
columns now streams when the same job without transforms would. A column that no transform names
is treated as in that job without transforms, and only in the rows that are kept. The memory notice
of a streamed run is priced from what that run holds, and `explain_pipeline` without a sink marks
the notice of such a job as provisional. A Parquet file whose pandas footer is more than a
plain record of its columns (a stored index, for example) keeps the whole table in memory, and so
does every job that is not admitted; `quality_metrics["table_ops"]` says which.
