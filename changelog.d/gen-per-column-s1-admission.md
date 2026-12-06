### Added (per-column admission allowlist, GEN-PER-COLUMN S1, 2026-12-06)

`generation/stream/_column_plan.py` adds `plan_needs_legacy` and `plan_table_columns`. They decide which plans may stream some columns while a few simple declined columns are computed once per table. No run calls them yet, so no output changes.
