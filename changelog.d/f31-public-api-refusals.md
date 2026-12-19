### Fixed (public refusals no longer quote submitted values, F31-AUDIT--V1FIX-ENG, 2026-12-19)

- A failed `filter` or `derive` expression, or a `filter` that does not return booleans, now raises `TransformError` with the reason registry's fixed text and no expression. A literal such as an email or a URL password is never in the message, `args`, `__cause__` or `__context__`.
- `check_dp_fit_request` and `fit_dp_snapshot` refusals for `carrier`, `kind`, `epsilon`, `delta`, `numeric_bins`, number bounds and the epsilon budget ceiling name the column and the allowed choices. They no longer quote the rejected value.
- `CarrierError` now builds its message from the reason code, the column name and a fixed phrase. A negative `row_count`, or a validity, values or text length that does not match the declared count, is refused without the submitted number. An unreadable bound and a derive result that Arrow cannot convert no longer chain the underlying error.
