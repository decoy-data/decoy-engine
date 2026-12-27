Breaking: masked values of every keyed strategy except `hash` change once; an `fpe` column is reversed by the build that masked it.

### Changed (one key root per masking strategy, KEY-LABEL-SEPARATION, 2026-12-26)

Each of `faker`, `categorical`, `shuffle`, `date_shift`, `formula`, `fpe`, `text_mask`, `tokenize`,
`code_set`, `joint_mask`, `bucket_perturb`, `grouped_series`, `windowed_date`, `group_key` and a
multi-column group derives from its own root,
`HKDF-SHA256(mask_key, "mask-strategy/<name>/v1")`, also inside `nested`. `hash` tokens, vault files
and vault-backed reversal are unchanged. `categorical` with `deterministic: false` changes once too; a
`faker` position draw is unchanged.
Breaking: a `categorical` column needs a mask secret on every entry point
(`keyed_strategy_requires_secret`). To join old and new rows,
mask the source again with this build, parents and children together. Reverse an `fpe` column with
the build that masked it, before upgrading.
No config change is needed, and an existing mask secret stays in use. A caller that ran
`categorical` without a mask secret must supply one.

The namespace `vault` and a namespace that holds `/computed:` are reserved for the engine on every
path a config writes a namespace: `plan/namespace_reserved` or
`computed_draw_namespace_reserved` at compile, `runtime/namespace_reserved` at run. The support
probe digest changes with `fpe` and `faker`.
