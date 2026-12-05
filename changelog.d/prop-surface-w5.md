Breaking: `RELEASE_PHASE`, `ReleasePhase`, `is_pre_ga`, `DeterminismError`, `Domain`, `IdentityDomain`, `derive`, `derive_index`, `derive_value`, `SeedKeyProvider`, `WeakMaskSecret`, `SecretCachePolicy`, `SecretProviderRegistry`, `SecretProvider`, `SecretDescriptor`, `SecretRef`, `SecretProviderError`, `KeyedColumn` and `keyed_columns_for_config` are no longer importable from `decoy_engine`; import them from `decoy_engine.release`, `decoy_engine.determinism`, `decoy_engine.keyprovider` or `decoy_engine.secret_providers`

### Removed (keys, determinism and release root re-exports, PROP-SURFACE-W5, 2026-12-05)

The 19 names above leave the `decoy_engine` root. The objects and behavior are unchanged at their home modules, and
`decoy_engine.release` keeps `RELEASE_PHASE` with the same value. `SEED_PROTOCOL_VERSION` and `register_secret_provider` stay at the root.

One CLI consumer imports a moved name from the root: `src/decoy/cli/project/_scan_scaffold.py` (lines 289 and 315) imports
`keyed_columns_for_config`. Slice C2 retargets both to `decoy_engine.secret_providers` with the CLI repin. The platform
reads `RELEASE_PHASE` in process and must read it from `decoy_engine.release` at repin.
