### Added (memory notice, MEM-NOTICE, 2026-12-31)

A job that holds its data and may need more memory than there is sends one notice,
`route/memory_may_not_fit`, before it reads a whole table. It runs as before. The notice carries the
estimated need, the limit and whether the limit is a container's. `quality_metrics["memory_notice"]`
holds the same figures and `explain_pipeline` returns them in `RoutePlan.memory`. It replaces the
`fk_sequential_fit_unverified` warning of the sequential route.
