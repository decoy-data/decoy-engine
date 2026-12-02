### Changed (Text results carry chunks, TEXT-REDACT-RUST-SPLICE S1t, 2026-12-02)

The routes that run text_redact and text_mask now carry a masked text column as several pieces when its bytes would not fit one 32-bit-offset array, instead of combining them. This covers the unified route's column assembly and admission check, the `when:` scatter on the chunked route, and the out-of-core drivers, which stage child keys and vault pairs once per stored piece. Masked bytes, labels and route evidence are unchanged.
