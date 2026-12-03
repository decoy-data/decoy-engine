### Changed (date_shift preserve_values with group_by, DATE-RANGE-SENTINEL S2, 2026-12-02)

`date_shift` now accepts `preserve_values` together with `group_by`. A row that holds a declared date keeps it. The other rows of its group shift by the group offset, the same as a run without the preserved rows.

The reasons `plan/date_preserve_values_with_group_by_unsupported` and `runtime/date_preserve_values_with_group_by_unsupported` are deprecated with no replacement, because the refusal is gone. The pair runs on the pandas routes. The native routes still decline `group_by`.
