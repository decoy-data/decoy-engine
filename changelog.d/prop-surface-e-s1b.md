Breaking: `run_pipeline` loses the keywords `progress_interval_s`, `secret_registry` and `secret_cache_policy`; `ExecutionContext` loses `resolve_connector`, `captured_outputs`, `pool_resolver`, `column_relationships` and `export()`, so its positional parameters `derive_key`, `pipeline_derive_key` and `instance_default_locale` move up; `emit_fidelity` and `emit_quarantine` are removed; the `StructuredEvents` methods `fidelity` and `quarantine` are removed and its `step` loses `node_id`; `emit_step` loses `node_id`

### Removed (unused run and context surface, PROP-SURFACE E-S1b, 2026-11-30)

No caller used these names. Progress samples keep the 1.0 second default. The keyed-mask secret is admitted through the process registry with the cache disabled, so `SecretCachePolicy` has no per-run setter; `admit_mask_key` still takes both. `ExecutionContext` keeps `logger`, `derive_key`, `pipeline_derive_key` and `instance_default_locale`.

The structured-event helpers now share one dispatcher. A sink that raises is still swallowed, and now logs its exception class name at DEBUG. A sink `step()` that raises `TypeError` is called once, not retried with fewer keywords.
