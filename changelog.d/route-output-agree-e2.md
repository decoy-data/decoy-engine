### Changed (route transitions, one label and executed backends, ROA-E2, 2026-12-15)

`route_plan.transitions` now records a late change of route. A mixed generate and mask job that declines after generation keeps its planned route `mixed` and gains one transition to `full_frame` with the code `mixed_runtime_declined`. A planned lane that was not taken, or a lane that ran without a plan, is recorded the same way. The planned fields are never rewritten.

`route_summary` gains `planned_route`, `planned_reason_code`, `lane`, `transitions`, `label`, `native_applicable` and `native_state`. The label is the route that ran plus the backend that ran, for example `chunked (native)` or `full_frame (python)`. The native fields read the executed backends, so `native_applicable` is true whenever the run recorded a backend.

A run on the pandas adapter now records `full_frame_backends` in its quality metrics, one entry per column that ran, read from what the adapter did: `rust_pool_select` when the compiled index kernel drew, `pandas_oracle` otherwise. A `when` that matched no row, an empty table and a passthrough column record nothing. The chunked kill-switch lane and the dispatcher's oracle fallback fold this evidence per chunk, so a chunked job that used the compiled index kernel reports `native`, and a column that ran in no chunk reports no executed backend. Such a run reports `backend_mix` `python` where it reported nothing before.

The run-result `native.state` values are now `native`, `arrow`, `python` and `mixed`. Documents that hold `pandas` or `unified_slice` still read.
