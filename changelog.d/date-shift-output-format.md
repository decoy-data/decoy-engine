### Fixed (date_shift on a declared date with an output format, DATE-TYPED, 2026-12-31)

A declared date column with `date_shift` and an `output_format` now stays a date up to the output,
where the format writes it once. Before, a clean cell was refused as `declared_date_invalid` on
every route. A column without `output_format` writes the same text as before.
