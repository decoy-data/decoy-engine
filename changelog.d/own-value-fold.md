Breaking: a `faker` or composite value now differs from its row's source in more than letter case or spacing, so the output of the rows concerned changes: mask related tables again together

### Changed (a masked value differs in more than letter case, OWN-VALUE-FOLD, 2026-12-27)

A `faker` or composite value differs from its row's source in more than letter case and outer or
repeated spaces: `RIVERA` and `Rivera` are one value. This holds for pooled `faker` providers,
`random_choice`, nested `faker` children and composite members. A first keyed pick that is the
source under this comparison takes the second keyed pick. In `reuse` mode every other row keeps its
value. In `unique` and `match_source_cardinality` another value can move with a changed pick. A
two-value set over one of its values, in any letter case, is refused (`own_value_forced_swap`).
Each pool's own-value index counts toward the pool byte budgets.
