### Fixed (Date range sentinel at the ingest door, DATE-RANGE-SENTINEL S5a-1c, 2026-12-02)

The source date check now bounds the lazy date scan read like the chunked route does. It also runs before dedup and quarantine can drop a row, so a date the strategy cannot compute stops the run instead of disappearing with the dropped row. Output for in-range dates is unchanged.
