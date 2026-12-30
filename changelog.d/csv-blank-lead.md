### Fixed (cloud CSV row count and compressed reads, CSV-REASONS, 2026-12-30)

A cloud CSV that starts with blank lines counts its rows as the same file without them, and is
counted line by line when the first read reaches its end. A compressed source closes its unpacked
stream. A `compression` value that pandas does not know is no longer reported as a damaged archive.
