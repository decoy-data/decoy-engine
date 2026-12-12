### Changed (post_validation keeps the run on the full-frame route, LEAK-ROWLEVEL, 2026-12-12)

With `post_validation` on, the chunked lane and the multi-table split decline with `route/post_validation_requested`, and the job runs on the full-frame route. Only the full-frame handlers record the eligible rows the scan needs. Jobs that turn on post validation use more memory and run slower than chunked or split runs. A job too large for memory is refused with a clear reason.
