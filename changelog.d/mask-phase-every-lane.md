### Fixed (masking phase reported on every lane, MASK-PHASE, 2026-12-29)

Progress events, telemetry spans and the run record now report the `mask` phase for jobs that the
compiled native package runs, and for tables masked together beside a chunked one. Before, those
runs had no `mask` entry.
