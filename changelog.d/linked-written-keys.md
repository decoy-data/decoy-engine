### Added (linked jobs stream to a sink that asks, LINKED-WRITTEN-KEYS, 2027-01-01)

A sink that sets `gate_checks_written_keys = True` can receive a linked, pure masking job as it is
written: the engine keeps only the declared key columns and checks them before the commit, with the
same verdict and report as a resident run. `written_keys_admitted` says whether a job qualifies. In
Parquet output a column that is empty in every row is now `string` where it was `null`. A full disk
while the keys are kept fails the run and publishes nothing.
