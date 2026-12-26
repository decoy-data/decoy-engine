### Added (ip_prefix on the chunked lane, MASK-KEEP.3, 2026-12-26)

`ip_prefix` runs on the chunked lane: `auto_chunk`, the chunked entry points and
`execution_mode="stream"` write the same bytes as a whole-frame run at every chunk size. The
`ip_prefix_malformed_values` warning counts per chunk there.
