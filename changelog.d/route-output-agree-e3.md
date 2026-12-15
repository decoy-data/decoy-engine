### Added (explain_pipeline plans a run without running it, ROUTE-OUTPUT-AGREE E3, 2026-12-15)

`explain_pipeline` is a new experimental root export. It takes the parameters of `run_pipeline` and
returns the `RoutePlan` the run would start from. It plans through the same prelude and scopes as a
run and never starts an executor or writes output. For a route that depends on the sink, pass a
stand-in sink of the kind the run would pass; the engine never writes to it.
