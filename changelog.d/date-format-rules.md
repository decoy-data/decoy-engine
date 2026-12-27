Breaking: `run_config_only_checks`, `compile_plan`, `run_pipeline` and `run_mask_chunked` require a `date_shift` `date_format` to write a full date and a `bucket_perturb` `date_format` to be fine enough for its bucket

### Changed (date formats write what the strategy moves, DATE-FORMAT-RULES, 2026-12-26)

The `date_format` of a `date_shift` column (and of a `date_shift` nested child) writes a full date: a year (`%Y`, `%y`, or `%G` with `%V` and a weekday) and a day of that year (`%j`, a month with `%d`, or a week number with a weekday), or `%x` or `%c`. `%Y-%m`, `%Y`, `%m-%d` and `%d` are refused.

The `date_format` of a `bucket_perturb` column is fine enough for its bucket. A `week` or `month` bucket needs a format that writes a day (`%d`, `%j`, a weekday, `%x`, `%c`), so `%Y-%m` is refused with both. A `quarter` bucket needs a format that writes a month or a day, so `%Y-%m` is accepted with it. A format that writes only a year (`%Y`) is refused with every bucket.

Both strategies refuse a week form the parser refuses: `%U` or `%W` without a year and one of `%a`, `%A`, `%w` (`%Y-W%W`, `%Y %U %u`), and, in a format without `%U` or `%W`, `%G` or `%V` outside the form `%G` with `%V` and a weekday (`%G-%m-%d`, `%G-W%V`, `%Y-W%V-%u`).

The rules hold for every column type. Reasons (existing): `plan/date_shift_date_format_unsupported` and `plan/bucket_perturb_date_format_unsupported` at plan compile; `runtime/date_shift_requires_date_format` and `runtime/bucket_perturb_invalid_config` from a handler reached without compile; `route/date_shift_requires_date_format` and `route/bucket_perturb_date_format_unsupported` at native admission.
