### Added (Safe text composes parts, counts and clips, F31-AE1b1, 2026-12-06)

`decoy_engine._safe_text` gains `SafeCount.item_count`, the `texts` and `counts` slots of
`SafeText.literal_template`, and `SafeText.clipped(limit)`. The names are internal and no existing
text or behavior changes. No engine function is listed as a count caller.
