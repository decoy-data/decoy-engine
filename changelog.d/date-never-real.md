Breaking: masked dates of `date_shift`, `bucket_perturb` and `text_mask` date spans change once

### Changed (a masked date is never the real date, DATE-NEVER-REAL, 2026-12-27)

`date_shift` never shifts by 0 days. A window that holds 0 uses its other days only, each with the
same chance: `-30` to `30` gives 60 possible shifts, `0` to `1` always gives `+1`. The rule holds for
`jitter_days`, `group_by`, `nested` children, date columns, zoned timestamps and the date spans of
`text_mask`, on every route. A `date_shift` window without 0 keeps its output.

`bucket_perturb` never writes the source's own day. The result stays in the same week, month or
quarter, and every other day of it has the same chance. With a format that does not write the full
date, such as `%Y-%m` in a `quarter` bucket, the text can still be the same.

To compare or join old and new masked dates, mask the source again with this build. No config change
is needed.

`date_shift` `group_by` is now described in `docs/strategies.md`. A `group_by` that names no column of
the table is refused with a text that says what to do (`plan/date_shift_missing_group_by_ref`). A run
with rows that have no group value (null, empty or blank) reports their number in the new warning
`warning/date_shift_group_value_empty`: a date in such a row shifts on its own.
