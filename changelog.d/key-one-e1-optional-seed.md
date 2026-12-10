Breaking: `starter_config` `seed` no longer defaults to 42; a starter config has no seed.

### Changed (seed is optional, KEY-ONE E1, 2026-12-09)

`global_settings.seed` is optional and means seed 0 when omitted. The new constant `DEFAULT_SEED` (0) in
`decoy_engine.contracts.job_seed` is read by the plan's seed validator and by `profile_source`. `profile_source` with no
`seed=` and no config seed now samples with seed 0 and no longer warns or reads OS entropy. `starter_config` takes
`seed: int | None = None` and writes a `seed` key only when one is passed. The frozen config schema drops `seed` from
`required`. Every config that was valid keeps its output.
