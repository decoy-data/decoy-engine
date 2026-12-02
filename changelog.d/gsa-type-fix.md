Breaking: `arrow_table` requires the keyword `declared_types`, and `classify_plan` takes the keyword `numeric`.

### Changed (One Arrow type per generated column on every route, GSA-TYPE-FIX, 2026-12-01)

A generated column has the Arrow type its config declares on every route, not the type Arrow infers from the drawn values. Three cases change, on a plan that runs the whole-table route: a zero-row table, or a column whose values are all null, now has the declared type where it had `null`; and a `reference` to a column with `output_type: decimal(n)` now has `decimal128(38, n)` where it had the precision of its values. No value changes. The streamed, whole-table, windowed and pinned routes now give one schema for the same plan.
