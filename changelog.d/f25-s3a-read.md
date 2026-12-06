### Changed (isolated worker read, F25 S3a-read, 2026-12-05)

The isolated worker now reads an eager Parquet source through the file-access capability and the Arrow adapter, as it already did for Arrow IPC sources. `_isolated_worker.py` has no bare scratch read left and leaves the pending set of the scratch-native sentry. A lazy Parquet source is unchanged.
