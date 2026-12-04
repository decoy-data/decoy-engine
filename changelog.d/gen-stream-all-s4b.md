### Added (generation route in the run record, GEN-STREAM-ALL S4b, 2026-12-04)

A run that generates tables now records `quality_metrics["generation_route"]`. It holds the route
(`streamed`, `resident` or `legacy`) and, for a `legacy` route, one entry per declining column with
its table, column and registered `gen_legacy_*` code. It holds no value and no summary text.
`generate_tables` takes an optional `on_route` callback that receives the same route.
