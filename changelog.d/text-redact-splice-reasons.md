### Added (Error codes for the text_redact Arrow splice, TEXT-REDACT-RUST-SPLICE, 2026-12-04)

The text_redact splice helper over the Arrow entry of the native extension raises a fixed engine
error when that entry fails after its capability probe. No job route calls the helper yet, so no
job behavior changes in this release.

New codes: `runtime/text_splice_unsupported_type`, `runtime/text_splice_catalog_mismatch`,
`runtime/text_splice_contract_mismatch`, `runtime/text_splice_unknown_detector` and
`runtime/text_splice_output_invalid`.
