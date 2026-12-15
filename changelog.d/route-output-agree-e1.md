### Changed (one route plan for explain and the route event, ROA-E1, 2026-12-14)

The engine now builds one route plan from the routing decision before it dispatches the job. The explain block, the `route` progress event and a new `route_plan` entry in the run metrics all read that plan.

The explain block (`explain_plan=True`) now holds `route`, `route_reason`, `lane`, `chunk_class`, `chunk_class_reason` and `rejections`. The old `mode` and `reason` keys are gone. They held the chunk classifier's answer, so a sequential job showed `pandas_fallback` as its mode. That answer is now `chunk_class`, and `route` is the route the engine planned before dispatch. Later changes appear as transitions (E2).

The `route` progress event now reports `chunked` as its lane for the single-table lane, a streamed run and a multi-table split that dispatches at least one table. Otherwise the lane is empty. It no longer carries a chunk class such as `pandas_fallback`.

Every run now adds `route_plan` to its quality metrics: job type, planned route, reason code, lane and the list of later route changes. The run record maps a route to its `execution_mode` through one shared table.

`run_result` now reports the observed route even when `--chunked` was requested.
