### Added (experimental `RunTuning` for the `run_pipeline` rollout switches, PRE-FREEZE E2a, 2026-12-13)

`decoy_engine.RunTuning` is a frozen options object with the six rollout switches: `chunked_dispatcher`, `multi_table_dispatch`, `unified_slice`, `byte_estimate_routing`, `probe_routing` and `resident_fallback`. `run_pipeline` takes it as the new keyword `tuning`. The six old keywords still work. Passing `tuning` together with an old keyword set away from its default raises `TypeError` and names the keyword. `RunTuning` is in the experimental tier.
