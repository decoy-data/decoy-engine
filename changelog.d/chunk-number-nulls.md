### Changed (number columns with empty cells run in chunks, CHUNK-NUMBER-NULLS, 2026-12-29)

- A number column with empty cells under `top_code` or `bucketize` no longer keeps a table off the chunked and streamed routes. The output is the same as on the full-frame route.
