Breaking: `AdapterError`, `CardinalityMode`, `CompositeAdapter`, `CompositeGenerator`, `PoolAdapter`, `PoolBuilder`, `PoolSampler`, `generate_tables`, `get_default_pool_cache`, `load_custom_providers`, `register_faker_list_provider`, `register_faker_provider`, `register_faker_provider_v2` and `unregister_faker_provider` are no longer importable from `decoy_engine`; import them from their home modules (`decoy_engine.providers`, `decoy_engine.providers_v2`, `decoy_engine.generation.pool`, `decoy_engine.generation.composite`, `decoy_engine.generation.synthesize`)

### Removed (provider and generation root re-exports, PROP-SURFACE-W4, 2026-12-05)

The 14 names above leave the `decoy_engine` root. The objects and behavior are unchanged at their home modules. The CLI
and platform repins retarget their root imports (the platform tests import `unregister_faker_provider` from the root). `atomic_swap_db_providers` and `list_generate_faker_providers` stay at the root.
