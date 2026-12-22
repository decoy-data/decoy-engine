### Changed (pool byte budgets count the own-value index, NO-OWN-VALUE S2, 2026-12-21)

A masking `faker` pool now keeps an index of its values (its own-value set), built once when the pool enters a byte budget. Both budgets count it: the pool cache (`pool_exceeds_cache_budget`) and the out-of-core faker pool allowance (`out_of_core_faker_pool_budget_exceeded`). A run that sat close to either budget can now refuse where it ran before. The pre-build floor for the out-of-core pool is the larger of the build peak and the finished pool plus its index. No output changes: nothing reads the index yet.

Computed `random_choice` and `random_int_range` arguments are parsed once per distinct call (a memo of 256 specs) instead of once per batch.
