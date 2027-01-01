### Added (memory notice, MEM-NOTICE, 2026-12-31)

A job that holds its data and may need more memory than there is sends one notice,
`route/memory_may_not_fit`, before it reads a whole table. It runs as before. The notice carries the
estimated need, the limit and whether the limit is a container's. `quality_metrics["memory_notice"]`
holds the same figures and `explain_pipeline` returns them in `RoutePlan.memory`. It replaces the
`fk_sequential_fit_unverified` warning of the sequential route.

A linked job with a key cycle, or with `fidelity_report` or `post_validation` on, is no longer refused
because an estimate does not fit. It runs and sends the notice. Proven bytes over the limit, a measured
probe peak far over it, a token vault, and a job with no price or no known memory limit still refuse.
