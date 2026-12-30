### Fixed (the column type that a scan shows, F14, 2026-12-30)

A saved scan showed `mixed` for a text column with an empty cell and for a Parquet decimal
column. It now shows `string`, `decimal` or `boolean`. Profiling, detection and `init` work as
before.
