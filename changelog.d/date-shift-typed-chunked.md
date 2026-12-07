### Changed (`date_shift` on a `date32` column runs natively on the chunked route, DATE-SHIFT-TYPED T3b, 2026-12-06)

On the chunked routes, `date_shift` on a `date32` column with no `date_format` now runs on the native
operator, beside native and Python columns in the same table. Output values and chunk types equal the
pandas path. A `date64` column, a `when:` predicate and a column with a declared parse format keep
running on the pandas path.
