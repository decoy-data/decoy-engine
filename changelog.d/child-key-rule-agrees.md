Breaking: `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse a foreign key child column that declares another rule than its masked parent key, `passthrough`, or a `when` of its own: write `from_parent` with no `when`, or the rule of the parent key

### Changed (a child key declares the rule of its parent key, CHILD-KEY-RULE, 2026-12-28)

A foreign key child column holds the masked values of its parent key, whatever rule it declares. `decoy validate` and `decoy run` now stop a config where the two rules differ, before any data is read, with the new reason `plan/relationship_child_rule_differs`. The message says why: a key and its child must hold the same masked values.

- Another strategy, provider, option, draw setting or namespace on the child is refused. So are `passthrough` under a masked parent key and a `when` on the child.
- To fix it, write `strategy: from_parent` with no `when` on the child, or give the child the rule of the parent key. Do not delete the column from the table: a file column that is not listed is refused.
- A child that writes out a default the parent key omits, or the other way round, has the same rule and runs. A relationship with a `.decoy` link already uses `from_parent`.
- In a chain, each child is compared with the key at the top. A child of two parents is compared with both, so when their rules differ only `from_parent` fits.
- A key in the middle of a chain may keep a rule of its own when the relationship below it uses `orphan_policy: remap`, because that rule masks the orphans of the table below.

The output of a config that is accepted does not change.
