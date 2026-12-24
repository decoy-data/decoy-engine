Breaking: `run_pipeline` and `explain_pipeline` no longer take `chunked_dispatcher_enabled`, `multi_table_dispatch_enabled`, `unified_slice_enabled`, `use_byte_estimate_routing`, `use_probe_routing` or `resident_fallback`; pass `tuning=RunTuning(...)` instead

### Removed (the six run_pipeline switch keywords, PRE-FREEZE E2c-2, 2026-12-23)

The six rollout switches are set only through `tuning=RunTuning(...)`, with the fields `chunked_dispatcher`, `multi_table_dispatch`, `unified_slice`, `byte_estimate_routing`, `probe_routing` and `resident_fallback`. An old keyword now raises `TypeError`, also through `run_pipeline_isolated`. `run_pipeline` and `explain_pipeline` each have 39 parameters.
