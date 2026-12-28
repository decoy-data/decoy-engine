### Added (a scan without the row total, SCAN-COUNT-ROWS, 2026-12-28)

- `scan_sources` takes `count_rows` (default `True`). With `False` a `head` scan reads only its sample, and a longer table has no exact total. A table that fits in the sample has its exact total.
