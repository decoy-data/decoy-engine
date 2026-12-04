Breaking: generated uuid4, random_int, random_element, text and paragraph columns, and provider uuid, random_int_range and random_choice columns, draw new values for the same seed

### Changed (generate side of the computed draws, GEN-NONFAKER-DRAWS S3, 2026-12-03)

A `faker_type` of `uuid4`, `random_int` or `random_element`, and a `provider` of `uuid`,
`random_int_range` or `random_choice`, now draw from one seeded word stream per column instead of
one Faker call per row. A value depends only on its row number, so batch layout does not change a
column. The same seed gives new values. Ranges, step, element sets, column types and the version 4
uuid layout are the same. A `faker_type` column keeps its type (int64 for `random_int` when numeric
typing applies, text otherwise). A `provider` column stays text.

`faker_type: text` and `paragraph` join the pooled types in every certified locale (en_US, en_GB,
fr_FR, de_DE, es_ES). They draw from a pool of 10,000 values and give new values for the same
seed. Join-key columns of these two types stay per row.

Arguments outside the contract (a `uuid4` with `cast_to`, float or bool bounds, weighted or mixed
`random_element`, a `unique` column, or a custom provider that claims the name) keep the per-row
path and their bytes.

Re-pin checklist: any stored output of these seven generate shapes made before this change.
