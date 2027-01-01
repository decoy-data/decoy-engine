### Added (which columns pass through, PASSTHROUGH-COLUMNS, 2027-01-01)

`decoy_engine.plan.column_access.passthrough_columns(config, table, columns)` says which of the
written columns of a table the run left as it read them: a `passthrough` rule or no rule. It leaves
out foreign key columns, columns another rule or a `derive` writes, and generated tables.
