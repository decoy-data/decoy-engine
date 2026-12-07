### Added (Positional PRF reference in Python, NATIVE-THREADS-DEFAULT S2a, 2026-12-06)

`decoy_engine.determinism` gains `derive_positional_indices`, `PositionalPrfContext`,
`positional_prf_key` and `POSITIONAL_SITES`: a keyed index draw from a row number (AES-256 over
the site code and the position, keyed by HKDF-SHA256 from the root and namespace). A known-answer
file, `decoy-engine-native/vectors/positional_prf_kat.json`, pins it. No run calls it yet, and no
masked or generated output changes.
