### Changed (A typed date column shifts on the native sequential route, DATE-SHIFT-TYPED, 2026-12-04)

On the sequential route, `date_shift` on a `date32` source column now runs on the native kernel. It
needs no `date_format`. The output for a given seed and input equals the pandas path. A column that
holds a cell that is not a date keeps that cell and reports one row error for it. A typed column
that is not `date32` (for example `date64`), or that has a `when:` predicate, stays on the pandas
path. The full-frame and chunked routes still run it on the pandas path.

New code: `route/date_shift_typed_type_not_native`.
