### Fixed (Error type names are safe to show, SAFE-ARROW-NAMES, 2026-12-01)

A pyarrow error in the scan set, the postmask key check or the post-scan gate is now reported by its safe class name. Before, these three places could report the raw exception type, which for a pyarrow error can carry text from the data. The list of pyarrow error classes now lives in one place, `_arrow_types.py`.
