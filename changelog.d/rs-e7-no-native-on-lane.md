### Changed (`unified_slice_enabled=False` reaches the chunked lane, RUN-STREAM E7, 2026-12-05)

`run_pipeline(unified_slice_enabled=False)` now turns native execution off for the chunked lane as well. The
strict stream and the auto-chunk lane send each table to the pandas oracle and record the new route reason
`route/native_off_requested` as the decline, so `compiled_kernel_ran` is False. Before, only the unified slice read the
flag and a chunked run kept its compiled kernels.

The oracle also converts every column on this path. A passthrough column the stock lane carries unread, such as a
`time64[ns]` value with a nanosecond part, now fails with the oracle's coded refusal, as base `--chunked` does with
`--no-native`.
