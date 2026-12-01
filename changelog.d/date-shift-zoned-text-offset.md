### Fixed (Date shift zoned text offsets, DATE-SHIFT-FORMAT S1, 2026-12-01)

`date_shift` no longer fails with an `AttributeError` on a text column whose `%Z` or `%z` cells carry two or more zones or UTC offsets. The failure hit every route.
