### Changed (one resolver for the deterministic flag, KEY-ONE E2, 2026-12-09)

The pre-validation secret walk now reads `deterministic` and `allow_collisions` through the new `resolve_deterministic` and `resolve_allow_collisions` in `contracts/value_keyed.py`, so a raw config and its validated form agree on which columns need the mask secret. The walk now reads a spelled flag such as `"false"` as false, the way the config model does; before, any non-empty string counted as true. Masked output, dumps and config hashes do not change.
