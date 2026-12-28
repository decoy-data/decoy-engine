Breaking: a value that a mask strategy cannot use is refused at plan compile (`plan/strategy_option_value_invalid`, or the option's own reason) for `k_threshold`, `cascade`, `type`, `validate_luhn`, `preserve_separators`, `from_end`, `chapter_preserve`, `code_set`, `mode`, `bucket`, `weights`, `reference`, `key_by` and `locale`: write numbers and booleans without quotes and correct the value

### Changed (wrong option values are refused before a run, OPTION-VALUES, 2026-12-28)

`decoy validate`, `compile_plan` and `run_pipeline` check the values of these options, on a column and
on a `nested` child:

- `geo_generalize`: `type`, `cascade`, and `k_threshold`, a whole number of 2 or more. `suppress` is
  the last level of a `cascade` and is in it once.
- `fpe`: `validate_luhn` and `preserve_separators`. Without a `checksum`, `validate_luhn: true` needs a
  charset of digits only.
- `truncate`: `from_end`.
- `code_set`: `code_set`, `chapter_preserve` and `mode`.
- `bucket_perturb`: `bucket`.
- `categorical`: `weights`, one number for each category. The message names the rule that the list breaks.
- `joint_mask`: `columns` that are given, `reference`, and `key_by`, which in mode `mask` names a column
  that the table declares.
- `faker`: `locale`, one that the provider has.

The message names the strategy, the option and the valid values, and the path names the table and the
column. The value that was written is not repeated. A value without a reason code of its own gets
`plan/strategy_option_value_invalid`. A number or boolean in quotes is text and is
refused. A required option is also reported when the column has no `provider_config`, and a null
`provider_config` is an empty one. The output of an
accepted config does not change. `docs/strategies.md` has a table of the valid values.
