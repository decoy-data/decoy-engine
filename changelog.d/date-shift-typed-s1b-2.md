### Added (Read a date past year 9999, DATE-SHIFT-TYPED S1b-2, 2026-12-01)

`arrow_to_frame`, `arrow_to_series` and `arrow_to_frame_pair` take `widen=True` for read-only callers. A `date32`, `date64` or nanosecond `time64` column that pandas cannot hold now converts to `datetime64[ms]` or `timedelta64[ns]` with its real values, and the new experimental `widened_columns(frame)` returns each such column with its Arrow type. A pair widens a column on both sides if either side needs it. Execution routes keep `widen=False` and still fail coded.

The fidelity report and the post-scan and post-mask checks now read such a column instead of failing. The profile readers do not widen yet and still fail coded. `FieldStats.source_arrow_type` records the original Arrow type of a widened column. A date inside a list, struct or dictionary is not widened and still fails closed with the same coded reasons. Sentinel and date-range profiling no longer call Python date conversion on a year-10000 date.
