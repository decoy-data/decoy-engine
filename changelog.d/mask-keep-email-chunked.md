### Added (email_mask on the chunked lane, MASK-KEEP.1, 2026-12-26)

`email_mask` runs on the chunked lane: `auto_chunk`, the chunked entry points and
`execution_mode="stream"` write the same bytes as a whole-frame run at every chunk size. The
`email_mask_malformed_values` warning counts per chunk there.
