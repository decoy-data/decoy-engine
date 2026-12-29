### Changed (faster determinism check, DETERMINISM-SPEED, 2026-12-29)

- The check that pooled Faker values stay the same takes about half the time. Its worker process bypasses the initializers of four packages (`decoy_engine`, `.config`, `.generation` and `.generators`). Two helpers of `decoy_engine.generation.pool` now import their config functions when they are called. `import decoy_engine` loads what it loaded before, and no output changes.
