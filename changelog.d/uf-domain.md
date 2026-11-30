### Changed (the unified slice takes passthrough columns of any Arrow type, UF-DOMAIN S2, 2026-11-26)

The unified slice now converts only the columns a rule changes or reads to pandas. A passthrough
column that nothing reads (no `group_by` sibling, `when:` or `derived` read, or `joint_mask`
`key_by`) stays in the source table and is written from it, so a `decimal`, a nullable `int64` or
a `timestamp` column that no rule touches no longer sends the whole table to the full-frame
route. Columns the lane converts keep the round-trip check and the per-strategy type check.
The output bytes are the ones the previous change already wrote for untouched columns; only more
tables now reach this route. A source with a stored `pandas` index or a null-typed column keeps
the full-frame route.
