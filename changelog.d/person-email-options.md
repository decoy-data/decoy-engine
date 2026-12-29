### Fixed (person_email honours its options with Mimesis, OPTION-VALUES, 2026-12-28)

With the `mimesis` extra, `person_email` now uses `domain` and `safe`: a column that sets one of them
draws its addresses with Faker. A column without them keeps its output.
