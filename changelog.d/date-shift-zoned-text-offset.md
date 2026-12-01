### Fixed (DATE-SHIFT-FORMAT S1, 2026-12-01)

`date_shift` no longer fails with an `AttributeError` on a text column whose `%Z` or `%z` cells carry two or more zones or UTC offsets. The failure hit every route.

### Changed (DATE-SHIFT-FORMAT S1, 2026-12-01)

Breaking: a zoned text cell now keeps the UTC offset it was written with. Each cell shifts by its whole-day offset in that fixed offset and is written with `date_format` in that offset, so its output no longer depends on the other cells in its batch or chunk. A `%Z` column of one named zone whose cells span a DST change used to write `EDT` for a summer cell and now writes `UTC-04:00`, the text pandas already wrote for any batch with a single offset. A cell shifted across a DST change keeps its source offset.

Breaking: a text date cell that is exactly `now` or `today` used to be read as the current time. It is now a `format_error` row error and keeps its source value. This applies to `date_shift` and `bucket_perturb`. Out-of-core `bucket_perturb` has no row-error channel, so there the cell gives the existing coded job refusal.
