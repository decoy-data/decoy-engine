### Added (Accept a deliberate testflight value change, NATIVE-THREADS-DEFAULT S2t, 2026-12-06)

`scripts/test_flight.py --update-fingerprints --accept-data-change JOB` records a moved data-only
digest for the named job. Every other job must still match. A name that is not a recorded job, or a
job whose digest did not move, is refused. `--job` with `--update-fingerprints` is now refused.
