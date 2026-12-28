### Fixed (rows kept on purpose pass the post-scan, POST-SCAN-KEPT, 2026-12-28)

- With `post_scan.integrity`, a run is no longer withheld for the rows outside a rule's `when:` condition, or for a child key whose whole key chain keeps every row (each parent `passthrough`, no `when:`, no replaced orphan).
- Such a column gets a `warning` with the number of kept rows, where its rows can be compared. A detector hit in those rows is a `warning` with the number of matches, and does not block.
- In a `when:` column of `hash`, `redact` or `tokenize`, one selected row that still holds a detected source value fails. So does one in a `text_redact` column where a listed detector matches.
- Every other child key is checked in full, as before. A run can still be withheld where a parent has a `when:` or orphans are kept under a replaced key; the finding names a parent with a `when:`.
