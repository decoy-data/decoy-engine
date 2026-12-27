### Changed (`decoy init` hashes a column named like a key, INIT-STARTERS, 2026-12-27)

- A column whose name ends in `id`, `key`, `uuid` or `guid`, with no detector match, is now written as `hash` instead of `redact`. This applies to CSV and Parquet files where the column is stored as text or a whole number. Two files that you scan one at a time now give the same token for the same key, so their rows still join when both use the same mask secret, the same namespace and the same stored type.
- The note says `key by its name, hash keeps equal values equal`. A hashed column shows which rows share a value, so check the line and change it to `redact` if the column is not a key.
