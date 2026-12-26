Breaking: `run_config_only_checks`, `compile_plan`, `run_pipeline` and `run_mask_chunked` refuse a `date_shift` or `bucket_perturb` `date_format` that states a date or time field twice

### Changed (a date format states each field once, DATE-FORMAT-REPEATS, 2026-12-26)

The `date_format` of a `date_shift` or `bucket_perturb` column (and of a nested child) states each of year, month, day, day of year, week, weekday, hour, minute, second, fraction and zone once, directly or through `%x`, `%c` or `%X`, and states the day by one route. `%Y %y %m %d`, `%Y %x`, `%Y %Y`, `%z %Z`, `%Y %j %m %d` and `%Y %U %w %m %d` are refused. `%%` is a literal and `%p` states no field.

The reasons are the existing date format codes of the two strategies.
