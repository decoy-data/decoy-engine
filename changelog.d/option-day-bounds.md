Breaking: `run_config_only_checks`, `compile_plan`, `run_pipeline` and `run_mask_chunked` require `date_shift`, `text_mask` and `windowed_date` day bounds to be exact integers of at most 36,500 days; `jitter_days` starts at 1

### Changed (day bounds are exact integers within 36,500 days, OPTION-VALUE-RULES-A, 2026-12-25)

`min_days`, `max_days` and `jitter_days` of `date_shift`, `min_days` and `max_days` of `text_mask`, and `min_days` and `max_days` of `windowed_date` accept an integer only. A boolean, a float (`1.0` included), a string and a null bound are refused at plan compile. A bound is at most 36,500 days from zero. `date_shift` and `text_mask` refuse the window `min_days: 0, max_days: 0`, and `jitter_days` is an integer from 1 to 36,500. `text_mask` reads its two bounds as `date_shift` does: a reversed pair is swapped. That is change class C (compatibility contract 4.7) for a `text_mask` config written high first. A `windowed_date` column that names itself as `anchor` refuses the window (0, 0).

Reasons: `plan/date_shift_window_invalid` (existing) for `date_shift` and `text_mask`; `plan/windowed_date_window_out_of_range` (existing) for a `windowed_date` bound past the limit; new `plan/windowed_date_days_not_int`, `plan/windowed_date_self_anchor_window_zero` and the route member `route/date_shift_window_zero`.
