# Benchmarks

Status: current

Measured speed and memory, kept from the plans and records that produced them. Each line names the date, the machine and the engine state of its run. The numbers are measurements, not promises. They change with the engine, the machine and the data. Measure again before you quote one.

A run on a loaded or shared machine says so. The machines are: a cloud instance (GCP n2-standard-8 unless named), a Linux test machine under WSL2, an Apple M4 test machine, and a shared four-core development machine.

- 2026-10-16, GCP: 100M-row relational masking, 41 masked columns all on the compiled Rust path, peak memory 8.0 GB against an 8 GB budget, about 42 min. It was 29-30 GB before the spill-reader fix (engine #272). 2026-10: mixed generate+mask at 100M rows peaked at 7.86 GB (1M to 10M local runs grew about 1.7x); pure generation held about 227 MB at 10M rows.

- 2026-10-14: a RAM-fitting foreign-key mask job on the bounded sequential route ran 5.8x to 6.4x faster than the full-frame route with about 2x less memory (50k to 500k rows per table); full-frame ran out of memory by about 1M rows per table. 2026-10-14/15 native steps: text redaction on the out-of-core route 2.3x (15.9 s vs 36.1 s at 1M rows), sequential-route hash step 6.6x (14.6 s vs 95.9 s, 5M-row parent plus FK child).

- Mask-only 100M rows (frozen W2 workload), 8 threads: median 429.9 s, peak RSS about 447 MB. Keyed hash kernel: 1,280 s baseline, 299.7 s single thread, 94.8 s at 8 threads (about 13.5x). Faker pool index selection about 105k to 1.37M rows/s (about 13x). 2026-09-18 unified-lane cert, peak RSS vs legacy 1.025x (10k), 1.071x (100k), 1.121x (1M), wall about 3x to 4.3x faster (1M: 9.6 s vs 41.2 s).

- Pooled Faker generation about 2.2M rows/s against 10k to 23k rows/s per-row (about 124x at 1M rows); the masking kernel ran 267k rows/s. 183 certified pool pairs (135 for 29 new types). GCP streaming curve on the engine at that date: 100M rows at 8 GB, 200M at 16 GB, 400M at 24 GB peak; batched NER about 5x on text masking. At the date of these runs the out-of-core route did not carry Faker payloads; the deterministic reuse case runs there now.

- W2 (10 columns, 3 keyed hash) on the pandas full-frame oracle, 12 GiB development machine, 2026-08-29: 1M rows 50.7 s, 1,617 MB peak RSS, 70,730 rows/s per hash column; 4M rows 177.3 s, 4,937 MB, 81,701 rows/s. 16M rows not run: extrapolated about 683 s and about 18.2 GB RSS, which does not fit a 12 GiB box. (Raw 1x and 4x results stay in scripts/native-baseline/results_1x.json and results_4x.json.)

- F06 declared casting probe (`scripts/f06_perf_probe.py --rows 200000`), 4-CPU Linux box, 2026-10-30: per-cell kernels in cells/s: integer 967k, date 846k, overpunch 460k, decimal 426k, COMP-3 284k, currency 182k; batch memory 14.0 MiB per 100k rows x 2 columns; issue-heavy input 359k cells/s; streamed quarantine 16.5k rows/s. Casting two declared columns adds about 0.9 s per 100k rows on the full-frame route. The budgets are the `BUDGET` dict in the probe script.

- W2 native streaming, GCP n2-standard-8 (4 physical cores + HT), 2026-09-09, one thread, mask-only sink: 1M rows 16.45 s, 344 MB; 4M 64.39 s, 358 MB; 100M 1,571.77 s, 463 MB, about 234k rows/s per hash column (hash is about 81% of wall). Same host, pandas oracle: 1M 44.53 s, 1,417 MB; 4M 177.63 s, 4,951 MB. C1 faker: native 3M rows 178.15 s, 381 MB; oracle 3M 354.02 s. At that date native faker ran only about 107k rows/s, because pool selection still called Python `derive_index` per row. 100M is one cold run (no variance bound). Raw files are in decoy-platform `docs/product/release-1-validation-runs/2026-09-09-tb6-50m/`.

- Unified slice vs legacy lane, GCE n2-standard-8, 2026-09-30, run 20260930T191045Z-tb6-50m, absolute peak-RSS ceiling 6656 MiB, certified: 10,000 rows 0.146 s vs 0.433 s; 100,000 rows 0.989 s vs 4.088 s; 1,000,000 rows 9.52 s vs 41.09 s (ratio 0.233), peak RSS 1,686 MiB vs 1,451 MiB. Unified is 3.0x to 4.3x faster.

- Generation capacity, 4 cores / 12 GB, 2026-10-18. Pure generation: 1M rows 15.0k rows/s, peak 211 MB; 10M rows 13.9k rows/s, peak 226 MB (flat). Mixed generate-then-mask: 1M child 59k rows/s, peak 841 MB; 10M child 154k rows/s, peak 1435 MB (job memory about 0.07 MB per 1k child rows; about 7 GB at 100M child is a linear extrapolation, not measured). The 100M tier was not run (decided 2026-10-18).

- text_redact native kernel with all 11 detectors, 200,000 rows x 10 reps, ASCII-dominant clinical text (95% of cells take the native path), shared cloud container, 2026-10-22: 1.72x faster than the 8-detector kernel (7.15 s vs 12.30 s, about 28k rows/s single thread), 3.94x vs full Python; lookaround-only selection 2.87x; all-non-ASCII text 1.03x (no regression). Widening the native path beyond ASCII cells was not attempted (decided 2026-10-22).

- Canary scan, one string column, 100,000 rows x 2,700 bytes (270 MB text), no match, default budget, an Apple M4 test machine, CPython 3.10, 2026-11-12: 33.6 s. Short-cell case (100,000 rows) is under 1 s. Slow for an interactive request; lower the default budget before the surface is frozen (decided 2026-11-12).

- windowed_date batching (S1), a Linux test machine under WSL2 (loaded), 1M `orders` + 100k `people`, 1024 MB budget, 2026-11-19: generation 9,355 to 29,074 rows/s (3.1x, median of 3), peak RSS unchanged (about 245 MB), output digest identical. Share of generation time spent in windowed_date fell from 85.6% to 67.7%.

- windowed_date offsets from the index kernel (S2), 200,000 rows, 2026-11-20: 4.7 to 13.1 us/row without the native companion (a Linux test machine under WSL2) and 0.5 to 0.7 us/row with it (an Apple M4 test machine). End to end, 1M orders + 100k people: 30,105 to 87,797 rows/s (2.9x, the Linux test machine, no companion), 153,433 to 333,651 rows/s (2.2x, Mac, no companion). The 4x target was not met; windowed_date is still 28 to 32% of generation time. No end-to-end figure with the companion exists.

- Same 1,000,000-row hash-only job, development machine, 2026-09-30: native full-frame route (auto_chunk off) 3.35 s; default routing, which auto-chunks above 100,000 rows, 10.79 s (about 3x slower, pandas-only chunk path at that date).

- 100M-row mask, GCP n2-standard-8, 8 threads, median of 3 runs, 2026-09-10: wall 429.9 s, peak RSS 447 MB, hash kernel 94.8 s (13.5x over the 1280 s single-thread hash baseline: 4.3x kernel work, about 3.2x threads). The 13.5x is the hash kernel only; redact and truncate still ran the old per-row Python loop (about 142 s and 173 s) and dominated. The run called the compiled chunked-native dispatch directly (execution/native run_native_or_oracle_chunked) on a Parquet file, which run_pipeline, the CLI and the platform did not call at that date. A later one-thread run of the same lane (2026-09-21, 100M rows) took redact 3.3 s and truncate 5.1 s. The 8-thread run was not repeated on later code. Do not quote 430 s or 13.5x as a whole-job speedup.

- Value-keyed `faker` vs position draw (`deterministic: false`), chunked native route, pool_size 10000, providers person_first_name and person_last_name, a Linux test machine (Intel i9-10940X, under WSL2, no SHA extensions, cores 8 to 15, shared), Python 3.12 with native companion, 2026-12-11, median of 10 runs after one warm-up (6 for `wide`):
  - 2M rows, 2 `faker` columns, repeated values (50,000 and 5,000 distinct): position 1.659 s, keyed 1.953 s (+18 percent). Peak RSS 452 and 454 MB.
  - 2M rows, 2 `faker` columns, every value distinct: position 1.870 s, keyed 2.970 s (+59 percent). Peak RSS 725 and 732 MB.
  - 20,000 rows, 20 `faker` columns of one provider, full-frame route: position 5.180 s, keyed 2.509 s (-52 percent). Peak RSS 296 and 287 MB.

- The goal was a keyed draw at most 15 percent slower than the position draw. It is met for 20 wide columns and missed for all-distinct values (+59 percent), where the cost is HMAC-SHA256 over each value, about 0.5 microseconds per value on one thread. This CPU has no SHA extensions, so hardware with them (Intel from Ice Lake, AMD Zen, Apple silicon) was not measured and may be faster. The repeated-value case (+18 percent) is within run-to-run noise on a loaded node. (decided 2026-12-11)

- `decoy run` mask (hash email, redact ssn and street), 16M rows, Parquet in and out, pandas path, no native companion, a Linux test machine (under WSL2, 26 threads), 2026-12-08, engine 0.28.13: 273 s median, 3.20 GB peak memory. CSV in and out: 630 s, 3.10 GB.
`decoy run` same job, an Apple M4 test machine (10 cores, 16 GB), no native companion, 2026-12-08, engine 0.28.13: Parquet 77 s, 3.70 GB; CSV 143 s, 3.84 GB. Every run from 1M rows up streamed.
FK chain of 3 tables, 1M rows each, 16 columns, the Linux test machine 5820, 2026-12-08, engine 0.28.13: sequential route 145 s and 2.97 GB; out-of-core route 130 s, 1.27 GB and 0.36 GB temp disk; FK parity ok.

- `decoy run` mask (hash email, redact ssn and street), 16M rows, Parquet in and out, an Apple M4 test machine (10 cores, 16 GB), 2026-12-09, engine 0.28.14: 9.8 s and 3.57 GB with the native companion; 72.1 s and 3.72 GB without (7.4 times). 10M rows: 6.5 s against 45.3 s.
Same job, CSV in and out, 16M rows: 74.0 s with the companion, 137.8 s without (1.9 times).
Same job, Parquet 16M rows with the companion: `--threads 1` 14.6 s, `--threads 8` 9.8 s. Without the companion threads gave no gain.

- FK mask, full_frame route, 3 tables x 16 columns, 32 GB GCP node, 2026-07-10: peak RSS 4.4 GB at 1M rows/table, 8.5 GB at 2M, 16.6 GB at 4M, 24.8 GB at 6M, out of memory at 8M (about 4.1 GB per 1M rows).

- Out-of-core FK join, DuckDB global ORDER BY on row number, 200M rows at an 8 GB memory cap: peak RSS about 21 GB (GCP VM, 2026-07-22). This is why order restore uses the engine's own bounded external sorter.

- Out-of-core FK join, unordered DuckDB join probe: peak RSS 187, 190, 196 MB at 1M, 3M, 5M child rows (slope 2 to 5 MB per 1M rows); the pre-fix O(child) build sloped 41 to 126 MB per 1M (2026-07-22).

- 100M rows, 3 keyed-hash columns plus redact, truncate, passthrough (W2 workload), n2-standard-8, 2026-09-09, before the cached-key and parallel kernel work: 1,571.77 s wall, peak RSS 463 MB (hash 1,280.11 s, redact 124.5 s, truncate 155.5 s, passthrough 0.3 s).

- Same workload after the kernel work, n2-standard-8, 2026-09-10, 3 runs per setting, median wall: 1 thread 639.5 s (hash 299.7 s), 2 threads 487.4 s (158.4 s), 4 threads 437.7 s (108.0 s), 8 threads 429.9 s (94.8 s); peak RSS 447 MB.

- Deterministic Faker pool selection, compiled index kernel vs Python sampler, one thread, development machine, 2026-09-11: 1M rows 105,076 to 1,368,726 rows/s (13.0x); 3M rows 102,406 to 1,368,819 rows/s (13.4x); total wall 60.9 to 13.1 s (1M) and 179.7 to 31.8 s (3M); RSS 340 to 334 MB.

- date_shift, native unified slice vs pandas oracle, one string date column, 5% nulls, %Y-%m-%d, shared 4-core development machine under load, 2026-09-26: 40k rows 0.25 s vs 1.13 s (4.5x, 15 runs); 1M rows 4.21 s vs 22.03 s (5.2x, 7 runs). The box was busy, so absolute times are inflated; a clean re-run on the reference host is still owed.

- redact and truncate, 10M string rows, 5% nulls, serial native kernel vs a 4-thread slice fan-out prototype, same box, 2026-09-26, median of 5: redact 0.24 s vs 0.33 s; truncate (head) 0.30 s vs 0.21 s; truncate (mask_char) 2.86 s vs 1.80 s.

- Redact and truncate get no thread fan-out (decided 2026-09-26). The Arrow kernels are already fast, redact gets slower with threads, and plain truncate saves about 0.1 s per 10M rows. The older 142 s / 173 s at 100M figures came from a run before the Arrow vectorization (2026-09-11) and are void. Only truncate with mask_char (about 29 s at 100M, serial) would gain; vectorize its mask path instead of adding threads.

- Out-of-core FK route, 3-table chain, 100M rows in total (about 33M per table), one thread, n2-standard-8: about 80 minutes of masking, about 20,000 rows/s (earlier run, before 2026-10-15; run date not in the plan).

- Earlier batch FK route, 200M rows: an 8 GB instance fails safe with a clean abort, a 16 GB instance completes, peak RSS about 6.95 GB, about 22 GB spill, about 2.7 hours (earlier run; date and host not in the plan).

- Declared bars (2026-10-15): 10M rows, masking under 600 s; 100M rows, completes with peak RSS at most 6,656 MiB (6.5 GiB) on the n2-standard-8 reference host, FK parity on every edge, bounded spill, no time bar; 200M rows, completes under a declared ceiling (7 GiB proposed on a 16 GB instance).

- The out-of-core reorder lane is checked only at moderate scale (a test crosses the 2M parent-key threshold). It has not been completed at 100M or 200M rows end to end. An attempted 100M-row reorder run was killed; it led to the parent-size guard in `execution/out_of_core/_reorder_budget.py` and is not a measurement. The CLI release gates use extrapolation from 1M and 10M runs.
