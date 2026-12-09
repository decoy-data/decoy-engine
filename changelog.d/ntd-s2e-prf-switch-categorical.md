Breaking: positional mode (`deterministic: false`, the default) of the `categorical` strategy draws each pick from the positional PRF. The masked values of positional categorical columns, uniform and weighted, change for every seed; re-mask them

### Changed (Positional categorical draws use the positional PRF, NATIVE-THREADS-DEFAULT S2e, 2026-12-09)

Each row's pick is AES-256 of its site code and full-table row number under a key derived from
`mask_key` and the column namespace, on the oracle and on every native route alike. Deterministic
categorical columns keep their values, and so do all other sites that still draw through the hash
kernel. Positional columns are not joinable, so no join breaks.
