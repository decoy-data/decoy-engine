### Added (data-only fingerprint digest, FP-DATA-DIGEST, 2026-12-02)

Testflight fingerprints now record a data-only digest (cell values, no schema) beside the
combined digest. `--update-fingerprints` refuses to rewrite the golden file when a recorded
data digest no longer matches, so a re-record cannot hide a value change. No output change.

Integral floats and ints share one data-only encoding. A re-record is refused when a job failed or lacks a fresh digest.
