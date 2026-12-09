Breaking: positional mode (`deterministic: false`, the default) of the `faker` strategy draws pool indices from the positional PRF, so the masked values of positional faker columns and of positional `random_int_range` and `random_choice` columns change for every seed; re-mask them

### Changed (Positional faker draws use the positional PRF, NATIVE-THREADS-DEFAULT S2d, 2026-12-07)

Positional mode is the default (`deterministic` defaults to `False`), so the faker output of most
configs changes. Each row's index is AES-256 of its site code and full-table row number under a key
derived from `job_seed` and the column namespace, on the oracle and on every native route alike.
Deterministic columns, categorical columns, the uuid draw and `windowed_date` keep their values.
Positional columns are not joinable, so no join breaks. The testflight golden fingerprints of the
columns that use the default are regenerated.
