### Added (which columns pass through, PASSTHROUGH-COLUMNS, 2027-01-01)

`decoy_engine.verification.passthrough_columns(config, table, columns)` says which of the written
columns of a table go out unmasked: a `passthrough` rule or no rule, a column that a `derive` makes
among them. It leaves out foreign key columns, columns another rule writes, and generated tables.
