Breaking: a hand-written `RouteView` passed to `build_run_result` as `route` must add `compiled_kernel_ran`, `executed_backends` and `backend_mix`; a `route_summary(...)` result already has them

### Added (Backend evidence in the run result, SYNTHEA-PRODSIM P0, 2026-12-26)

The `route` block of a `decoy-run-result/v1` document now says what ran. `compiled_kernel_ran` is `true` when the run recorded a compiled kernel call. `executed_backends` lists the backends that the slice, chunked and full-frame lanes recorded. `backend_mix` is `compiled`, `arrow`, `mixed`, `python`, `not_observed` or `null`. `build_run_result` copies all three from the route summary the caller passes. The fields hold fixed words only, and the write model refuses any other word.

The fields are optional under `/v1`. A run without a route summary has none of them, and a stored record from an older engine still reads and keeps its form. An empty `executed_backends` list and a `null` `backend_mix` are values of their own and stay in the document.
