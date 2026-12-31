Breaking: a column made by a `derive` transform from a column that the run changes or removes needs its own entry under `columns` (`plan/derived_column_needs_entry`).

### Added (entry for a new column, DERIVE-ENTRY, 2026-12-31)

A `derive` target needs its own entry under `columns` when it is made from a column that Decoy changes or removes. Give
it a rule, or `passthrough` to keep the values as made; a kept one gives the warning `derived_passthrough_of_hidden`.
`decoy_engine.verification.derived_target_notices(config)` returns those warnings without running the job.
New reason codes: `plan/derived_column_needs_entry`, `warning/derived_passthrough_of_hidden`.
