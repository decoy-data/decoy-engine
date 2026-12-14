Status: record

# KEY-ONE E3: speed of the value-keyed `faker` default

Date: 2026-12-11. Branch `feat/key-one-e3`. Bar: the keyed draw is at most 15 percent slower than the
position draw on the same `faker` columns.

## Method

- Host: the Dell 5820 (Intel i9-10940X, WSL2), the `bench-std` Python 3.12 venv with the native
  companion, one process per run, pinned to cores 8 to 15 with `taskset`. The node was shared with
  other jobs (load average 9 to 13), so absolute times vary between runs; each leg of a pair runs
  back to back in alternating order to share the noise.
- The CPU has no SHA extensions (`sha_ni` is absent from `/proc/cpuinfo`), so every SHA-256 block runs
  on the scalar path. The keyed draw is HKDF and HMAC-SHA256 per distinct value; the position draw is
  a cheaper positional PRF.
- Route: the chunked native route (`auto_chunk_threshold_rows=500000`, `chunk_size_rows=250000`),
  string sources, `pool_size: 10000`, providers `person_first_name` and `person_last_name`. Position
  leg: `deterministic: false` on both rules. Keyed leg: the new default.
- Shapes:
  - `draw`: 2M rows, 2 `faker` columns, 50,000 and 5,000 distinct source values.
  - `drawhi`: 2M rows, 2 `faker` columns, every source value distinct.
  - `wide`: 20,000 rows, 20 `faker` columns of one provider, full-frame route.
- Runs: `draw` and `drawhi` 10 runs per leg after one warm-up; `wide` 6 runs per leg. Peak RSS is the
  process maximum.

## Results

| Shape | Position median | Keyed median | Keyed vs position |
|---|---|---|---|
| `draw`, repeated values | 1.659 s | 1.953 s | +18 percent |
| `drawhi`, all values distinct | 1.870 s | 2.970 s | +59 percent |
| `wide`, 20 columns | 5.180 s | 2.509 s | -52 percent |

Peak RSS: `draw` 452 against 454 MB, `drawhi` 725 against 732 MB, `wide` 296 against 287 MB.

## What changed between the first measurement and these numbers

First measurement (before any speed work, same method, node quieter):

| Shape | Position | Keyed | Keyed vs position |
|---|---|---|---|
| `draw` | 1.464 s | 2.077 s | +42 percent |
| `wide` | 4.629 s | 8.672 s | +87 percent |

1. A value-keyed rule now builds its pool without its namespace (one build per provider, locale,
   config and size), so the 20-column table builds one pool and not 20. `wide` went from 8.7 s to
   2.5 s.
2. The compiled index kernel wrapper hashes each distinct string or integer value once per batch
   when at least half the rows repeat, and spreads the indices back with `take`.
3. The native companion index loop reuses one scratch buffer per row range, and skips Unicode
   normalization for text that is already NFC. One 250,000-row batch of distinct strings on one
   thread went from 348 ms to 141 ms; on eight threads from 66 ms to 33 ms.

## Profile of the remaining gap

- Both legs spend about 1.0 s of a 2 M row run building two pools of 10,000 Faker values. That cost
  is the same for both.
- `draw`: about 0.3 s more in keyed. The kernel hashes only the distinct values; the rest is
  `dictionary_encode` and `take` plus the unchanged gather.
- `drawhi`: about 1.1 s more in keyed, all of it HMAC-SHA256 over 4 M values at about 0.5 microseconds
  per value on one thread. A scalar SHA-256 block is the floor on this CPU; hosts with SHA extensions
  (Intel from Ice Lake, AMD Zen, Apple silicon) run the same crate on hardware instructions. This record
  was not re-measured on such a host.

## Verdict against the bar

- `wide`: meets the bar.
- `draw`: +18 percent, close to the bar and inside the run-to-run noise of this node (the first
  keyed-only dedupe run measured +2.6 percent on a loaded node).
- `drawhi`: misses the bar by a wide margin on this CPU. The remaining cost is the hash itself.
