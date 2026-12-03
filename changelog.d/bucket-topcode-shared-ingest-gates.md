### Changed (Shared ingest gates for bucketize and top_code, BUCKET-TOPCODE-NATIVE S1g, 2026-12-03)

The F06 provider-config projection and the `top_code` column selection each have one definition now. Unified admission reads `top_code` columns as exact integers, the same set the plan route uses. Compiled plans are unchanged and no run changes.
