### Changed (pre-read memory check for linked jobs, MEMLIMIT-REFUSE M4, 2026-12-18)

A linked job that `decoy run` would read whole for the sequential route is now refused before the read when its Parquet footers already prove it cannot fit. The refusal uses the same code and the same exit as before: `runtime/fk_sequential_capacity_exceeded`, exit 5. A CSV with no cached row count, and any table the caller already holds, add nothing to this check. Routes, plan hashes and output bytes do not change.
