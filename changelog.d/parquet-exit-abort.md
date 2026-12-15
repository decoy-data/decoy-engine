### Fixed (in-memory Parquet reads no longer abort at exit, PARQUET-EXIT-ABORT, 2026-12-15)

Opening a vault, for example with `decoy report vault`, could crash the process at exit after the output was complete. With six workers running at once, 55 of 3000 runs aborted (1.83%); after the change, 0 of 3000. In-memory Parquet, including a pinned lookup file, is now read through one helper that copies the bytes into Arrow-owned memory and turns off threaded column reads and prebuffering. A sentry test fails when engine code passes an in-memory source straight to a Parquet read call.
