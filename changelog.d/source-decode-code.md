Breaking: a source that cannot be decoded raises `runtime/source_decode_failed`, not `runtime/chunked_passthrough_value_unrepresentable`.

### Fixed (one code for a source that cannot be decoded, SOURCE-DECODE, 2026-12-28)

A CSV source with bytes that are not UTF-8, or a damaged compressed stream, raises
`runtime/source_decode_failed` on every read path, chunked or not.
`runtime/chunked_passthrough_value_unrepresentable` keeps its meaning for a passthrough value that
pandas cannot represent on the chunked route.
