Breaking: `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse a foreign key child column of a masked parent key that is `passthrough`, has a `when` of its own or does not repeat the parent's rule as written: write `from_parent` with no `when`

### Changed (a child key declares the rule of its parent key, CHILD-KEY-RULE, 2026-12-28)

A foreign key child column holds the masked values of its parent key, so a config must not give the two different rules. `decoy validate` and `decoy run` refuse such a config with the new reason `plan/relationship_child_rule_differs`. The error names the child column and says why: a key and its child must hold the same masked values. A run refuses it at plan compile, before a table is masked.

- To fix it, write `strategy: from_parent` with no `when` on the child. Do not delete the column from the table: a file column that is not listed is refused.
- `passthrough` under a masked parent key is refused. It stays valid under a parent key that is not masked.
- A rule of its own is accepted on a child when it is the parent's rule as written: the same strategy, provider, options and other settings, with the same types, and the same namespace. A default that only one of the two writes is a difference. A child without a namespace has its parent's.
- In a chain, a child's rule has to match the rule at the top and, under `orphan_policy: remap`, the rule that masks the orphans. A child of two parents has to match both. When those rules differ, only `from_parent` fits.
- A key in the middle of a chain may keep a rule of its own when the relationship below it uses `orphan_policy: remap`, because that rule masks the orphans of the table below. It takes no `when`.
- A `.decoy` link already uses `from_parent`.

The output of a config that is accepted does not change.
