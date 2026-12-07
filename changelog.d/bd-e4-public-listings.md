### Added (Public listings of mask strategies, checksum schemes and validators, BD-E4, 2026-12-07)

`decoy_engine.execution.list_mask_strategies()`, `decoy_engine.checksums.list_schemes()` and
`decoy_engine.validators.list_validators()` return the registered names, sorted. A caller no
longer has to read a private registry to list them.
