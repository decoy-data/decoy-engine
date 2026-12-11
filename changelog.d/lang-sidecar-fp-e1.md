### Added (compiled pipeline fingerprint in run evidence, LANG-SIDECAR FP-E1, 2026-12-10)

The `cli-local-1` evidence payload accepts the optional `compiled_pipeline_fingerprint`: 64 lowercase hex digits, the SHA-256 of the YAML a `.decoy` pipeline compiles to. A manifest without it reads as before. A value in any other form is refused. A reader from before this change refuses the key, so the CLI writes it only after it pins this release. `Hex64` is now exported from `decoy_engine.run_result`.
