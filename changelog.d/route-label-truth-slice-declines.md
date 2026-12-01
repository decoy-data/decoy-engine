### Changed (Unified-slice decline record, ROUTE-LABEL-TRUTH 1b-ii-a, 2026-12-01)

When the unified slice is offered a table and does not run it, the first cause is now recorded under `quality_metrics["unified_slice_decline"]` as `{code, table, column, table_wide, strategy}`. The code is a registered `route` reason. The key is absent when the slice ran the table and when the slice was not offered. The table still runs on the pandas oracle as before, and output data does not change.

Breaking: `chunked_route.decline_records` name the kernel-less family code for shuffle, geo_generalize, formula and derived kinds, nested, joint_mask, tokenize and per-row faker columns, instead of `fallback_policy_not_native` or `no_native_kernel_or_pool`.

Breaking: `chunked_route.decline_records` name the config rule that kept a column off the native kernel (for example `date_shift_requires_namespace`) instead of `fallback_policy_not_native`. The `reroute_reason` text is unchanged.

New codes: `route/slice_quarantine_present`. The slice also reuses the existing `route` codes `non_pandas_substrate_requested`, `fidelity_report_requested`, `post_validation_requested`, `vault_writer_requested`, `post_scan_models_resident`, `fk_relationship`, and the declared-casting refusals.
