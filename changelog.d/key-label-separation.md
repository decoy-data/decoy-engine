Breaking: masked values of `fpe`, `text_mask`, `tokenize`, `code_set`, `joint_mask`, `shuffle`, `date_shift`, `bucket_perturb`, `formula`, `grouped_series`, `windowed_date` and `categorical` change once; an `fpe` column is reversed by the build that masked it.

### Changed (one key root per masking strategy, KEY-LABEL-SEPARATION, 2026-12-26)

Each of `fpe`, `text_mask`, `tokenize`, `code_set`, `joint_mask`, `shuffle`, `date_shift`,
`bucket_perturb`, `formula`, `grouped_series`, `windowed_date` and `categorical` derives from its own
root, `HKDF-SHA256(mask_key, "mask-strategy/<name>/v1")`, also inside `nested`. `hash` tokens,
vault files and vault-backed reversal are unchanged, and position draws (`deterministic: false`)
are unchanged. To join old and new rows, mask the source again with this build, parents and
children together. Reverse an `fpe` column with the build that masked it, before upgrading. No
config or secret change is needed.

The namespace `vault` and a namespace that holds `/computed:` are reserved for the engine on every
path a config writes a namespace: `plan/namespace_reserved` or
`computed_draw_namespace_reserved` at compile, `runtime/namespace_reserved` at run. The support
probe digest changes with `fpe`.
