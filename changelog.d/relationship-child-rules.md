Breaking: `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse a relationship child key column that names a masking strategy when its parent key can stay unmasked, and a `remap` or `fail` relationship that an unmasked orphan can pass

### Changed (relationship child keys are checked against the parent key, FK-CHILD-STRATEGY, 2026-12-26)

A relationship child key column takes the value of its parent key column, and its own strategy does not run. A config where the child names a masking strategy and the parent key is `passthrough`, generated, unlisted or behind a `when` is now refused at plan compile. So is one where the parent key uses a strategy that can return a source value (`truncate` or `shuffle`, for example) and the child does not repeat it. Mask the parent key, or write `from_parent` on the child.

A `remap` or `fail` relationship below a `preserve` or `warn` one is refused when the child is declared masked, because the orphan kept above stays unmasked below. `remap` under a `shuffle` parent key is refused when the child is declared masked.

### Fixed (a relationship waits for the key that writes its parent column, FK-CHILD-STRATEGY, 2026-12-26)

A relationship whose parent key is one member of a composite child key, or the same members in another order, could read that key before it was masked. The run was stopped by the key check, or published the source key when that check was deferred. It now waits for the composite key.

Configs that ran correctly keep their output. Reasons: new `plan/relationship_child_rule_mismatch` and `plan/relationship_orphan_policy_unmasked`.
