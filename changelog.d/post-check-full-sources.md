### Fixed (post-run leak scans see rows a declared-type quarantine dropped, POST-CHECK-FIX-B, 2026-12-12)

With `post_validation` on, the source-value leak scans now compare outputs with the source from before any quarantine drop. Before, a row dropped by a parse or format failure on another column left the scan, so its values could appear in other rows' output without a `source_value_leak` warning. The shuffle and categorical fixed-point count still reads the row-aligned source, so a dropped row no longer suppresses `value_reuse_fixed_point`.
