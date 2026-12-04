### Changed (faster weighted and sequential reference draws, GEN-VECTOR-STREAMS S3, 2026-12-04)

Performance: a `weighted` reference column draws each batch of keys with one `choices` call, not one call per row. The cumulative weights are built once per batch, so a large parent pool no longer slows every row. A `sequential` reference column indexes the parent keys in one pass. Seeded output is unchanged.
