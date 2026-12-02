### Added (root exports for the file-access errors, 24zj W0e, 2026-12-01)

`decoy_engine` now also exports `FileAccessDenied` and `FileAccessUnavailable`, the two errors a caller catches when file access refuses a path or has no policy. Each is the same object as in `decoy_engine.fileaccess`, so `except` agrees on both paths. No name is removed or renamed.
