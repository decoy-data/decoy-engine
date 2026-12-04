### Changed (Typed date columns shift through one checked path, DATE-SHIFT-TYPED, 2026-12-04)

`date_shift` on a typed date column now reads `date32` cells without a per-cell loop and shifts
them with whole-day arithmetic in one place, keyed by the same canonical date text as before. The
output for a given seed and input is unchanged. Nulls, declared sentinel dates and invalid cells
keep their source value.
