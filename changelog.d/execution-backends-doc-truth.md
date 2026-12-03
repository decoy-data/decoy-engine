### Changed (execution backends doc matches the code, DOC-EXEC-BACKENDS-TRUTH, 2026-12-02)

`docs/execution-backends.md` now states the fpe checksum schemes that run natively, the
out-of-core `code_set` Arrow dict-map, the file formats the unified slice admits, the compiled
index kernel use on the full-frame path and in `windowed_date` generation, the chunked-lane
admission of operator-less strategies, and the full set of generation kinds. A comment in
`execution/_operator_registry.py` no longer says `bucketize` and `top_code` run natively.
