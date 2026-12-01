### Changed (Provider columns stream, GEN-STREAM-ALL S2b, 2026-11-30)

A `provider` column that draws from a pool or through a keyed identifier now generates through the streamed core. A plan with such a column can run to a bounded sink, and the output bytes equal the earlier whole-table draw for the same seed. A provider on the seeded batch path and a provider in a composite group keep the whole-table route. A byte budget still refuses a provider column, because its value width has no declared bound.
