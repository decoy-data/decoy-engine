### Added (A public way to turn on the strict text checks, F31 AC0a, 2026-12-07)

`decoy_engine.safe_output` gains `strict_checks()` and `strict_checks_enabled()`. `strict_checks()` is
a context manager for tests: inside it a refused `SafeText` build raises `TypeError`, and on exit the
earlier state comes back, even after an exception. Production code never calls it and keeps
withholding and logging. The CLI registrar name changes from `decoy.cli._mint_callers` to
`decoy._safe_slots`; the engine's own mint list stays empty.
