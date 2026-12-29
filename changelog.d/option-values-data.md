Breaking: a value that would write wrong data is refused at plan compile (`plan/strategy_option_value_invalid`, or the option's own reason) for more strategy options and for the options of the built-in providers: write numbers and booleans without quotes, give lists as lists, and correct the value

### Changed (values that would write wrong data are refused, OPTION-VALUES, 2026-12-28)

`decoy validate`, `compile_plan` and `run_pipeline` check the values of these options, on a column and
on a `nested` child:

- `fpe`: `charset`, `checksum` and `fpe_join_group`. A `nested` child counts as a member of its join group.
- `truncate`: `length`. `hash`: `truncate`. `text_mask`: `token`.
- `code_set`: `corpus_source`, which is `shipped` or `customer:` and a path.
- `bucketize`: `format`, in any letter case, and `declared_integer_output`, which the engine sets.
- `date_shift`: `group_by`. `derived_aggregate`: `column`. `windowed_date`: `anchor`.
- `grouped_series`: `group_by`, `order_by`, `start`, `step` and `max_step`.
- `group_key`: `group_by`, `length` and `prefix`.
- `derived`: `expression` and `bounds`. A bound is a number or the text of a number, not a boolean,
  and `bounds` has no name but `min` and `max`.
  This also holds for a generated `derived` column.

The options of the built-in providers are checked too, on a `faker` column, a composite group and an
item of a `composite_custom` bundle. The tables "Option values" in `docs/strategies.md` give the valid
values, the defaults and what a null means. The output of an accepted config does not change.
