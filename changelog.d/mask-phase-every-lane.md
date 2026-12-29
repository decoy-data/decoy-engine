### Fixed (masking phase reported on every lane, MASK-PHASE, 2026-12-29)

Progress events, telemetry spans and the run record now report the `mask` phase for jobs that the
compiled native package runs, which had no `mask` entry before. In a run that masks a chunked table
beside others, the entry for the tables masked together was missing; it is now there.
