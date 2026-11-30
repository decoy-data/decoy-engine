### Added (Numeric source admission code, BTN-A1, 2026-11-29)

A new route decline code, `route/source_type_not_numeric`, names a `bucketize` or `top_code` column whose source type the native numeric path does not take. Nothing routes to the native path yet, so no run changes. The check that proves pandas metadata keeps a column as it is now takes the target type set, and Faker admission is unchanged.
