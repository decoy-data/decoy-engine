### Added (memory notice, MEM-NOTICE, 2026-12-31)

A job that holds its data and may need more memory than there is sends one notice,
`route/memory_may_not_fit`. The notice carries the estimated need, the limit and whether the limit is
a container's. `quality_metrics["memory_notice"]` holds the same figures, and `explain_pipeline`
returns them in `RoutePlan.memory` with `RoutePlan.memory_notice_due`. It replaces the
`fk_sequential_fit_unverified` warning of the sequential route.

A linked job with a key cycle, or with `fidelity_report` or `post_validation` on, that the byte
estimate cannot show to fit now runs and sends the notice. It was refused. It is still refused when
the input alone is over the memory limit (`runtime/fk_input_exceeds_memory`), when a measured peak is far over it, with a token vault, or
when there is no price or no known limit. Other routing rules are unchanged, so a vault job that fits
still takes its bounded route.

Known limits: `explain_pipeline` reads what it read before, which with the resident fallback includes the whole table. The notice can come after the pandas copy a resident transform makes. A mixed generate-and-mask job and a sequential job without a sink are not priced for the output they keep. The price counts characters where text takes more than one byte for each, and it may read a Parquet footer a second time.
