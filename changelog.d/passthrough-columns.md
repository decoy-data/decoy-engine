### Added (which columns pass through, PASSTHROUGH-COLUMNS, 2027-01-01)

`decoy_engine.verification.passthrough_columns(config, table, columns)` says which of the written
columns of a table go out unmasked: a `passthrough` rule or no rule, a column that a `derive` makes
among them. A foreign key column counts when the key it copies goes out unmasked. It leaves out
a key that a masked parent key reaches, columns another rule writes, and generated tables.

A column with a composite provider is written by that provider, whatever its `strategy` says. The
check before a run and `unmask` now treat such a column as replaced instead of kept.
