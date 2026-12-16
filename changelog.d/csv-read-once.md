### Fixed (linked CSV parsed once, CSV-READ-ONCE, 2026-12-15)

For a linked job without a subset, the resident fallback no longer counts the rows of each CSV before it reads the file. Bounded admission was reading `num_rows` of every mask table only to drop the count, so each headered CSV was parsed twice before masking. It now parses once. Routes and refusal codes do not change.
