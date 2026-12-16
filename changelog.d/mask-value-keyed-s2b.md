### Added (one-to-one placement module, MASK-VALUE-KEYED S2b, 2026-12-14)

`generation/pool/_modes/_one_to_one.py` holds `place_one_to_one`, the keyed one-to-one placement that the `unique` and `match_source_cardinality` modes will use. Each distinct source value gets the pool slot `reuse` would give it, unless another value of the same column claimed that pool value first; then it takes the next free slot. It refuses with `uniqueness_impossible` only when the column has more distinct values than the pool. Nothing calls it yet, so no output changes.
