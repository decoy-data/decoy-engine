Breaking: `run_mask_chunked` default `native_threads` changes from `1` to `None` (the usable cores); pass `native_threads=1` to keep one thread

### Changed (Chunked entry uses the usable cores, NATIVE-THREADS-DEFAULT S1, 2026-12-02)

`run_mask_chunked` with no `native_threads` now resolves the count the way `run_pipeline` does: the usable cores from CPU affinity and cgroup quota, capped at 1024, or 1 when the host limit cannot be read (this includes a denied CPU-affinity probe, which used to escape as a raw OS error). Before, it ran the native kernels on one thread. An explicit value is kept and checked as before. Masked output is byte-identical at every thread count for a fixed seed.
