### Changed (A typed date column shifts on the native unified slice, DATE-SHIFT-TYPED, 2026-12-04)

On the unified slice, `date_shift` on a `date32` source column now runs on the native kernel. It
needs no `date_format`. Output values and schema do not change: the column is still `date32`, and
the pandas metadata equals the pandas path. A `date64` column, a column with a `when:` predicate and
a column that declares its own parse format stay on the pandas path. The chunked route still runs a
typed column on the pandas path.
