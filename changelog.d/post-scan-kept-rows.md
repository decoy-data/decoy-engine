### Fixed (rows kept on purpose pass the post-scan, POST-SCAN-KEPT, 2026-12-28)

- With `post_scan.integrity`, a run is no longer withheld for rows the config keeps: rows outside a rule's `when:` condition, and a child key whose parent key is kept (`passthrough`, orphans kept by `preserve` or `warn`, or parent rows outside the parent's `when:`).
- Each such column gets a `warning` with the number of kept rows. A detector hit in those rows is a `warning` too and does not block.
- The rows a rule replaces are checked as before: one that still holds its source value is judged as in a column with no kept rows.
- A column that another rule also writes, a table with `transforms` and the tables below it in a key chain, and a key that is not text, an integer or a date (where rows have to be matched) are checked in full, as before.
