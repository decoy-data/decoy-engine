Breaking: `CompositeCoherenceReport`, `ConfigRuleError`, `DistinctCount`, `FkValidityReport`, `NullCount`, `PlanCheckError`, `PlanValidationResult`, `PostValidationRunner`, `QualitySummary`, `ValidationError`, `check_columns_declared`, `declared_columns`, `is_value_sensitive`, `reasons_from_report`, `redact_profile_dict`, `source_columns`, `validate_config` and `validate_plan` are no longer importable from `decoy_engine`; import them from their home modules (`decoy_engine.errors`, `decoy_engine.plan.validate`, `decoy_engine.profile`, `decoy_engine.profiling`, `decoy_engine.reason_adapter`, `decoy_engine.validation`, `decoy_engine.validation.post`)

### Removed (scan, plan, validation and error root re-exports, PROP-SURFACE-W6, 2026-12-05)

The 18 names above leave the `decoy_engine` root. The objects and behavior are unchanged at their home modules. The CLI
and platform repins retarget their root imports (the platform tests import `validate_config` from the root). `PipelineValidationError`, `ConfigProblem` and `profile_document` stay at the root.
