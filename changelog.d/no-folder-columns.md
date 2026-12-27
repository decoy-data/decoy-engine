Breaking: a Parquet source in a `key=value` folder such as `dt=2026-01-01` no longer delivers a column named after the folder

### Fixed (a folder name adds no column, NO-FOLDER-COLUMNS, 2026-12-27)

A Parquet source delivers the columns of its file; a folder name adds none. The rule holds for
every read of a source: run, profile and scan, on every route. A column of the file that has the
folder's key name keeps its own values. If you need the folder's value as a column, write it into
the file.
