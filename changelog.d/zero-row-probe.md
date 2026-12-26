### Fixed (a job over empty tables, ZERO-ROW, 2026-12-26)

- A job whose tables hold no rows no longer fails with `target_rows must be positive`; it runs and
  writes empty outputs.
