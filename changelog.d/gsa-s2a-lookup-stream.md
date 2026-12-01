### Changed (Lookup columns stream, GEN-STREAM-ALL S2a, 2026-11-30)

A `lookup` column now generates through the streamed core. A plan with a lookup column can run to a bounded sink, and the output bytes equal the earlier whole-table draw for the same seed and list. A byte budget still refuses a lookup column, because its value width has no declared bound.
