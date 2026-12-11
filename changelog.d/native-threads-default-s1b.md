### Changed (Native kernels use the usable cores, NATIVE-THREADS-DEFAULT S1b, 2026-12-06)

The default native thread knee of 4 is removed. A kernel call runs on the requested count, cut to the host's cores, and to `DECOY_NATIVE_MASK_THREAD_KNEE` only when that variable is set. A batch splits into one range per 16,384 rows at most, so small batches stay on one thread. Inside `run_pipeline`, the run's count now also reaches the index draws behind faker, pool and windowed_date columns, and the FF1 worker pool, which used the machine's core count and ignored CPU quota and affinity. Masked output is byte-identical at every thread count for a fixed seed.

Governed and isolated memory-capped runs pass one thread, so their FF1 worker pool now has 1 worker.
