Breaking: a value-keyed masking `faker` pick never delivers the row's own source value, so self-picked output changes once and three new refusals can stop a run

### Changed (no own value, NO-OWN-VALUE S2, 2026-12-23)

A value-keyed masking `faker` pick (pooled providers in modes `reuse`, `unique`, `match_source_cardinality` and `scale_source_cardinality`, `random_choice` and `random_int_range` in `reuse`, and nested children) never delivers the row's own source value. A value whose keyed pick is its own value gets a second keyed pick over the other values, under the namespace plus `/computed:own-value`. Other values keep their output in `reuse`. In `unique` and `match_source_cardinality` a changed claim can move another value.

Three refusals now have producers. `own_value_no_alternative`: the replacement set holds fewer than two distinct values. `own_value_forced_swap`: the set holds two values and the source holds one of them. `own_value_comparison_unproven`: the key and the leak checks disagree about a small set. On the whole-frame and pandas routes the error names the table and column. On the native route it names neither. No error quotes a value.

The pool byte budgets now count each masking pool's own-value index. A pool that fitted before can now exceed its budget even when no row draws its own value. It then refuses with `pool_exceeds_cache_budget` (pool cache) or `out_of_core_faker_pool_budget_exceeded` (out-of-core).

Composite members follow in a later change. `SEED_PROTOCOL_VERSION` does not change. Before reverting the engine, expect self-picked values to move back once.
