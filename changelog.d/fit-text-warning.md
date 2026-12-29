### Fixed (no library warning from a snapshot with text, FIT-TEXT-WARNING, 2026-12-29)

`distribution_snapshot_document` with `detection_text` gives no pandas warning for a number column with an
empty cell. The result is the same.
