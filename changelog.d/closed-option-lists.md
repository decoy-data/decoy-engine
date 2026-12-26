Breaking: a `provider_config` or `strategy_config` key that the column's mask strategy does not read is refused at plan compile (`plan/strategy_option_unknown`): remove the key or correct its spelling

### Changed (unknown strategy options are refused, CLOSED-OPTIONS, 2026-12-26)

A misspelled option of a mask strategy did nothing and gave no warning on `hash`, `redact`,
`passthrough` and most other strategies. Each strategy and each `nested` child now takes only the
options it reads. A `faker` column also takes the options of its provider. The rule also covers the
items of a `composite_custom` bundle and the `bounds` of a `derived` column. `decoy validate`,
`compile_plan` and `run_pipeline` refuse any other key with
`plan/strategy_option_unknown` before any value is masked. The message lists the
options the strategy takes and suggests the closest one.

The options of a provider that you registered or rebound yourself are not checked; `run_config_only_checks` takes an optional `registry` to know them. The output of an
accepted config does not change. `docs/strategies.md` lists the options.
