Breaking: a `faker` or composite value now differs from its row's source in more than letter case or spacing, so the output of the rows concerned changes: mask related tables again together

### Changed (a masked value differs in more than letter case, OWN-VALUE-FOLD, 2026-12-27)

A `faker` or composite value differs from its row's source in more than letter case and outer or
repeated spaces: `RIVERA` and `Rivera` are one value. This holds for pooled `faker` providers,
`random_choice`, nested `faker` children and composite members. A first keyed pick that is the
source under this comparison takes the second keyed pick. In `reuse` mode every other row keeps its
value. In `unique` and `match_source_cardinality` another value can move with a changed pick. With
`keep: [state]`, a state in a spelling that only this comparison knows (for example with a dotless i)
now counts as that state, so its row draws from that state instead of the whole country. A
two-value set over one of its values, in any letter case, is refused (`own_value_forced_swap`).
Each pool's own-value index counts toward the pool byte budgets, and it is now larger: per slot of a
10,000-value pool, `lorem_text` goes from 417 to 604 bytes and `person_email` from 290 to 351, and
pools with few distinct values (first and last names, states) grow by under 5 bytes. A run close to
a pool budget can be refused (`pool_exceeds_cache_budget`,
`out_of_core_faker_pool_budget_exceeded`): lower `pool_size`, or mask fewer pooled columns in one
out-of-core run.
