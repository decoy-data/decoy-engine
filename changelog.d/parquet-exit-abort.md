### Fixed (in-memory Parquet reads no longer abort at exit, PARQUET-EXIT-ABORT, 2026-12-15)

Opening a vault, for example with `decoy report vault`, could still crash the process at exit about once in 200 runs under load. In-memory Parquet is now read through one helper that uses Arrow-owned memory and no worker threads.
