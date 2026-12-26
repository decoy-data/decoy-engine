Breaking: `run_config_only_checks` and `compile_plan` refuse a single-form nested faker child with no provider or with two different providers

### Fixed (a single-form nested faker child takes `strategy_config.provider`, NESTED-PROVIDER, 2026-12-26)

A `nested` column in the single form accepts `provider` in `strategy_config` for a `faker` child, and writes what the same child writes as a rule. The provider may be on the column, in `strategy_config`, or the same in both.

Refused at plan: no provider in either place (`faker_requires_provider`); two different providers (`plan/nested_provider_differs`); a `strategy_config.provider` that is not a non-blank string (`nested_rule_provider_invalid`).
