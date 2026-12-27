### Fixed (unmask reports lost and possibly masked keys, UNMASK-DETAILS, 2026-12-27)

`unmask_pipeline` counts the rows of a composite key that are null on every column it reports, also when nothing else masks the key or a vault settled the column. A column that lost such values is `irreversible`, not `untouched`, and `UnmaskResult.warnings` names it.

A foreign key column that the config does not list is still left as it is. When a rule masked its parent key, the report now says that the column may still hold the parent's masked value.

`with_stamped_mask_tables` copies a table before it validates it, so a `ColumnConfig` you pass in is not changed.

A text cell that cannot be encoded (a lone surrogate) under `faker` is refused with `cell_unreadable` with the native companion installed, as it is without it.
