Breaking: `unique` and `match_source_cardinality` faker output and `categorical` masking output change once

### Changed (breaking, faker modes, categorical, post-validation; MASK-VALUE-KEYED S2, 2026-12-16)

A masking `faker` rule is value-keyed in every cardinality mode, and `categorical` masking always draws from the source value and the mask key. `unique` and `match_source_cardinality` give each distinct source value its own pool value and refuse with `uniqueness_impossible` only when the pool has fewer distinct values than the column. `deterministic: false` on a masking `faker` rule is refused with `faker_requires_value_key`. `categorical` accepts floats and naive timestamps, and `from_profile: true` on it is refused. Post-validation judges `unique` and `match_source_cardinality` on the delivered rows only. Output of these rules changes once; no switch restores the old bytes.
