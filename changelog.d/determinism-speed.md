### Changed (faster determinism check, DETERMINISM-SPEED, 2026-12-29)

- The check that pooled Faker values stay the same takes less time: each of its processes imports only what a pool draw needs. `decoy_engine.generation.pool` now loads `decoy_engine.config` on first use. No output changes.
