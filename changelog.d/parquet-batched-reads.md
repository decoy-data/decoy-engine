### Fixed (Parquet read in parts, KEY-STREAM, 2027-01-01)

A job that reads Parquet in parts no longer reads a column of every row group ahead of the first
part. With PyArrow 25 or later the key check of linked tables held each key column whole, so its
memory grew with the rows. One very large row group is still read at once, and the DuckDB scan of
a source still reads some batches ahead.
