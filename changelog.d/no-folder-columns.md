### Fixed (Parquet columns come from the footer, NO-FOLDER-COLUMNS, 2026-12-26)

A Parquet file in a folder named like `dt=2026-01-01/` gives exactly the columns of its footer on every read. PyArrow and DuckDB no longer add a partition column from the folder name, or replace a column of the same name with it.
