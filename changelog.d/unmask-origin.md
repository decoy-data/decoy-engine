Breaking: `unmask_pipeline` leaves a column masked when `fpe` made only some of its values, and reports it with the new status `not_reversed_mixed`

### Fixed (unmask returns the source value or says it did not, UNMASK-ORIGIN, 2026-12-27)

`unmask_pipeline` reverses a column only when the config proves how every non-null value in it was made. A foreign key child holds its parent key's values, so it is now reversed with the parent's name, namespace and settings. This covers chains, self-references, composite keys, `remap` orphans and a child declared `from_parent`, `passthrough` or a one-way strategy.

A column that fpe made only in part keeps its masked values: a column behind a `when:`, a child key under `orphan_policy: preserve` or `warn`, a chain where orphans got another rule, a child of parents with different rules, and a column that a `joint_mask` group also writes. Its status is `not_reversed_mixed`, the new `UnmaskColumnReport.cause` holds a fixed word, and the detail says what to do. The other columns of the table are still reversed, and a short value in a skipped row no longer stops the call.

A child of a parent key that a one-way strategy masked is `irreversible`, and a child of an unmasked parent key is `untouched`; neither is decrypted. A composite key with one null part is masked to nulls in every part, so the report counts the rows whose key is null as not recoverable. `UnmaskResult.warnings` is new and holds one line per column that was left or lost keys. No reason code, config key or masked output changes.

`unmask_pipeline` fills in the same default namespaces the mask run used. A `faker`, `categorical` or drawing `formula` column with `vault: true` and no `namespace` was stored in the vault under its default name and could not be looked up; it now reverses, from an existing vault too. A table with `columns` that table validation refuses is now refused with `PipelineConfigError` before the vault is read. A numeric masked value that the vault does not hold no longer stops the call. The caller's config is not changed.
