### Changed (a date warning never prints a cell, DATE-PARSE-WARNINGS, 2026-12-27)

A scan, a starter config, a fit, a post-scan and a run read dates through one function that drops the
warnings of the date library, because their text holds the cell. Results do not change.
