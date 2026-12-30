### Fixed (names in config refusals, NAMES, 2026-12-30)

A config refusal shows a table, column or reference name only when it is a plain name, and
`<name>` otherwise, for example for a connection string. A plain name is shown as before.
A problem's location stops before a key that is not a plain name, at its parent (`sources`).
