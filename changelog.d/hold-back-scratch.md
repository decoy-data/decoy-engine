Breaking: `ParquetTransactionalSink.spill_parent` is removed; a sink takes a hold-back spill through `open_spill_scratch`

### Changed (hold-back scratch, F25 G6-3, 2026-12-05)

A schema hold-back that spills to disk now goes into a scratch arena under the one scratch root (`TMPDIR`), not into a stage beside the output directory. `ParquetTransactionalSink` and the isolated child's staging sink each open that arena on their first spill and close it on commit or abort. A spill that would pass the scratch disk budget (0.9 of the free space at the scratch root) stops the run with `hold_back_spill_unavailable`, which names `TMPDIR`. The file-access policy no longer issues the hold-back, so a strict policy that names only the output directory does not see it. A custom sink supplies `open_spill_scratch` (a callable returning a `ScratchArena`) to take a spill; without it a spill refuses as before. Where the arena is unavailable (win32), a spill refuses with `FileAccessUnavailable`.
