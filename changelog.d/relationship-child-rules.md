Breaking: `run_config_only_checks`, `compile_plan` and `run_pipeline` refuse a relationship child key column that names a masking strategy when its parent key can stay unmasked, a masked member of a composite child key that the same table reads as a parent key, and a `remap` or `fail` relationship that an unmasked orphan can pass

### Changed (relationship child keys are checked against the parent key, FK-CHILD-STRATEGY, 2026-12-26)

A relationship child key column takes the value of its parent key column, and its own strategy does not run. A config where the child names a masking strategy and the parent key is `passthrough`, generated, unlisted or behind a `when` is now refused at plan compile. So is one where the parent key uses a strategy that can return a source value (`truncate` or `shuffle`, for example) and the child does not repeat it. Mask the parent key, or write `from_parent` on the child.

A `remap` or `fail` relationship below a `preserve` or `warn` one is refused when the child is declared masked, because the orphan kept above stays unmasked below. `remap` under a `shuffle` parent key is refused when the child is declared masked. Relationships that share a masked column of a composite child key need policies that agree: `preserve` with `warn`, or `fail` with `remap`.

A relationship that reads a masked member of a composite child key, in the same table or in tables that reference each other, is refused: the run could read the member before it was masked. A tenant id on both sides of a self-reference is an example. Leave that column unmasked.

The full-frame and sequential routes refuse a job where two composite child keys of one table share a masked column, before a table is masked. The out-of-core route runs these jobs. With `auto`, the job runs when `auto` picks out-of-core and is refused when it picks another route. The two routes also refuse a job where another rule, such as a `joint_mask` group or a composite provider, writes a masked column of a composite child key. The full-frame route also refuses, with the same code, a job whose order reads a masked member of a composite child key before that key is written.

Accepted configs keep their output. Reasons: new `plan/relationship_child_rule_mismatch`, `plan/relationship_key_order_unsupported` and `plan/relationship_orphan_policy_unmasked`.
