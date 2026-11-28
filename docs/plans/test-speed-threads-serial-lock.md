# TEST-SPEED: library thread caps per worker, and a host lock for the serial pass

Status: plan
Date: 2026-11-28
Author: Opus planner
Roadmap row: TEST-SPEED (slices `TEST-SPEED--threads`, `TEST-SPEED--serial-lock`)
Repos: decoy-engine (both slices); one deploy step in `~/bin/vm-run` on the devbox (not in a repo)
Risk: R1 (test tooling only, no product code, no frozen surface)
Rules consulted: dev-rules 00-universal.md, risk-and-exceptions.md, development-loop.md (PLAN), testing.md (Test depth, escalation triggers), proportionality.md, cross-cutting-concerns.md; orchestrator-loop.md "Review scope and round cap"; engine CODEMAP "Dev tooling" row
Anchors: testing review items 1 and 3 (CLI branch `origin/claude/lucid-wozniak-a7ej7e`, `docs/handoffs/2026-11-28-testing-setup-review.md`); vault `handoffs/2026-11-28-testing-review-answers.md`; known problem `tester-slots-bottleneck` (x57)

## Why

Tester slots are the named bottleneck. On the Dell, `vm-run` runs 6 slots of 4 xdist workers, 24
test processes on 26 hardware threads. Each process then starts its own Polars, Rayon, Arrow and
BLAS pools sized to the whole host, so the box runs several hundred busy threads. The load average
sits at 13 to 15 (measured 2026-11-28). Wall-clock suffers and timing tests flake.

The serial pass (tests marked `serial`, which assert on wall-clock, memory or CPU ratios) needs a
quiet host. Today two slots can run their serial passes at the same moment, so those tests compete.

Guarantee: S1 removes library pool oversubscription in the parallel pass; S2 makes serial passes
on one host run one at a time. Exception to S1: the native masking pool builds its own Rayon pool
with an explicit `.num_threads(...)` from the host budget (`decoy-engine-native/src/threads.rs`),
so `RAYON_NUM_THREADS` caps only Rayon's global pool, not that one. Non-goals: making a serial
pass alone on the host against parallel passes, DuckDB pool sizing, the native masking pool size,
core pinning (all in the V2 list).

## Behavior

S1 `TEST-SPEED--threads`:

1. `scripts/dev/_gate_workers.py` gains one function, `lib_thread_env(nproc, workers, host_slots,
   environ)`. It returns the env for the parallel pass: each knob in the allowlist `LIB_THREAD_KNOBS`
   = (`POLARS_MAX_THREADS`, `RAYON_NUM_THREADS`, `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`,
   `MKL_NUM_THREADS`) set to `per = clamp(nproc // (workers * host_slots), 1, 2)`.
   `OMP_NUM_THREADS` also sizes the Arrow CPU pool (Arrow reads it for its default capacity).
2. A knob that the caller already set keeps the caller's value. The rule never overrides.
3. `host_slots` comes from `GATES_HOST_SLOTS` (a positive integer, default 1). A bad value is a
   usage error, exit 64, the same as a bad `GATES_WORKERS`.
4. `_gates_report.py --lib-env` prints one `KEY=VALUE` line per knob plus a reason line.
   `gates.sh` reads it once next to the workers line and prefixes the parallel pass command in
   `split_pytest_cmds` with `env KEY=VALUE ...`. The serial pass and a one-worker run get no caps:
   they run alone and some serial tests measure parallel speedup.
5. The EVIDENCE header gains a `lib-threads:` line (value and reason). It is not part of the run
   mode, so a stored baseline still compares.
6. Deploy step (devbox, after merge): `~/bin/vm-run` exports `GATES_HOST_SLOTS=<slot count of the
   node>` on the remote side (Dell 6, decoy-test-6 5, others 2). Edit a copy and `mv` it into
   place, because running jobs read the script.

Result on the Dell: 26 // (4 * 6) = 1 thread per pool per worker. On a host that runs one gate
alone (26 // 4 = 6, clamped): 2.

S2 `TEST-SPEED--serial-lock`:

1. New helper `scripts/dev/_serial_lock.py LOCK --out LOG -- CMD...` (stdlib only). It opens
   `LOCK`, polls `fcntl.flock(LOCK_EX | LOCK_NB)` every 5 s, and prints a heartbeat to its stderr
   every 60 s: `gates: serial pass waiting for <lock> (<n> s)`. On success it prints the wait time,
   points stdout and stderr at `LOG`, marks the lock fd inheritable and `execvp`s CMD. The child
   holds the lock until it exits.
2. `gates.sh` runs `cmd2` through the helper instead of the shell redirect (the one `cmd2` run line
   in `run_steps`). The launch is `"$BIN/python" "$ROOT/scripts/dev/_serial_lock.py" ...`, where
   `$ROOT` is the branch checkout that runs `gates.sh`, never `$tree`. A `--baseline` rerun of an
   origin/main tree that predates S2 therefore still finds the helper. The existing launcher guard
   (`_ALLOWED_PY_ARGS` in `tests/unit/scripts/test_gates_baseline_file.py`) gains exactly the entry
   `("$ROOT/scripts/dev/_serial_lock.py",)`. Its seeded checks that reject any other Python program
   stay as they are, plus one new seeded case: `"$BIN/python" "$tree/scripts/dev/_serial_lock.py"`
   is rejected. The heartbeat goes to the gates stderr stream that `vm-run` and the stall guard
   watch, so a long wait does not trip the 15 minute stall kill.
3. Lock path: `GATES_SERIAL_LOCK`, default `~/.cache/decoy-serial.lock`. This is a separate file
   from `~/.cache/pytest-one.lock`: the self-hosted gate workflow holds `pytest-one.lock` around
   the whole `gates.sh` run, so taking that same file inside would deadlock, and waiting on it
   would park every Dell slot behind every whole gate run. `GATES_SERIAL_LOCK=off` runs unlocked.
4. Wait bound: `GATES_SERIAL_LOCK_WAIT` seconds, default 5400. Past it the helper exits 75 with
   `gates: serial pass lock wait over <n> s: <lock>`, and `combine_rc` reports the step as crashed,
   not failed.
5. A platform without `fcntl` (Windows) runs unlocked and prints one line that says so.

## Failure handling

| Case | Result |
|---|---|
| `GATES_HOST_SLOTS` not a positive integer | exit 64, message names the value |
| `nproc` smaller than `workers * slots` | per-pool count is 1, never 0 |
| knob already set by the caller | caller value kept, reason line says "kept from env" |
| lock file cannot be opened | helper creates the parent dir; if that fails, exit 2 with the path (crash, not a silent unlocked run) |
| lock held past the wait bound | exit 75, step reported crashed |
| holder dies while we wait | kernel drops the flock; we acquire on the next poll |
| no `fcntl` | unlocked run, one notice line |
| CMD not found | exit 127, step reported crashed |

## Acceptance tests (red first)

Pure helper tests (A1 to A4, B1 to B5) go in a new subdirectory, `tests/unit/scripts/gate_host/`
(`test_lib_threads.py`, `test_serial_lock.py`), because `tests/unit/scripts/` already holds 28
direct modules. The tests that run a whole fake gate (A5, A6, A7, B6) extend the existing gate
modules named in the table. They run through `_gates_harness.py`, which drives a fake pytest. The
fake pytest gains one recorder: `FAKE_ENV_LOG`, a file it appends the five knob values to on each
call.

Harness isolation (both slices change `_gates_harness.run()` once):

- The child env starts from `os.environ` with every name in `LIB_THREAD_KNOBS` removed. These
  tests run inside a capped parallel gate, so without this the nested gate inherits the outer caps
  and A5 and A6 cannot tell the gate's prefix from the parent's. A case that tests the
  caller-wins rule passes the knob back in through `**extra`.
- `GATES_SERIAL_LOCK` defaults to a file in the case's own temp dir (beside the clone, under
  `tmp_path`), unless the case passes one. A nested fake gate then never waits on the host lock
  behind a real serial suite on the same node. B1 and B6 pass one shared path on purpose to the
  processes whose exclusion they check.
- A5 and A6 run under a parent env that already sets all five knobs to 7, to prove the strip.
  Mutation that must turn A5 red: drop the `env` prefix from the parallel pass command. Mutation
  that must turn A6 red: remove the knob strip from `run()` (A6 then records 7).

| # | Test | Asserts |
|---|---|---|
| A1 | `gate_host/test_lib_threads.py::test_lib_thread_env_divides_by_workers_and_slots` | 26 cpu, 4 workers, 6 slots gives 1; 26, 4, 1 gives 2; 3, 4, 6 gives 1 |
| A2 | `gate_host/test_lib_threads.py::test_lib_thread_env_keeps_caller_value` | `POLARS_MAX_THREADS=8` in environ stays 8 |
| A3 | `gate_host/test_lib_threads.py::test_lib_thread_env_is_the_allowlist` | returned keys equal `LIB_THREAD_KNOBS` exactly |
| A4 | `gate_host/test_lib_threads.py::test_bad_host_slots_exit_64` | `GATES_HOST_SLOTS=0` and `=x` exit 64 |
| A5 | `test_gates_parallel.py::test_parallel_pass_gets_thread_caps` | `GATES_WORKERS=2`: parallel call records caps, serial call records none |
| A6 | `test_gates_parallel.py::test_one_worker_run_gets_no_caps` | `GATES_WORKERS=1`: no caps recorded |
| A7 | `test_gates_baseline_file.py::test_lib_threads_line_does_not_change_run_mode` | a baseline written without the line compares clean |
| B1 | `gate_host/test_serial_lock.py::test_second_holder_waits_then_runs` | two helpers on one lock: the second starts after the first exits |
| B2 | `gate_host/test_serial_lock.py::test_heartbeat_while_waiting` | with a 1 s heartbeat override, stderr has a waiting line before the run |
| B3 | `gate_host/test_serial_lock.py::test_wait_bound_exits_75` | held lock, wait 1 s: exit 75 and the message |
| B4 | `gate_host/test_serial_lock.py::test_off_runs_unlocked` | `GATES_SERIAL_LOCK=off`: runs while another holder has the lock |
| B5 | `gate_host/test_serial_lock.py::test_child_output_goes_to_log` | CMD stdout and stderr land in `--out`, heartbeat does not |
| B6 | `test_gates_parallel.py::test_serial_pass_runs_under_lock` | fake serial pytest sees the lock held (probe with `LOCK_NB` fails) |

Guard test (the choke point): A3, plus a check in `tests/sentry/tooling/` that parses `gates.sh`
and fails if any knob from `LIB_THREAD_KNOBS`, or any other `*_NUM_THREADS` / `*_MAX_THREADS`
name, appears outside the `--lib-env` read. Mutation that must turn it red: add
`export POLARS_MAX_THREADS=4` to `gates.sh`.

Proof on a real node (VERIFY, S1): T3 on the Dell against the saved main baseline, launched with
`GATES_HOST_SLOTS=6` on the remote command (`decoy-vm-t3` calls `gates.sh` directly, so it does not
get the `vm-run` export). Pass means: the same failing ids; a collected count higher than the
baseline by exactly the new test ids of S1, each one listed; EVIDENCE `lib-threads:` showing 1 per
knob; and a lower wall-clock than the baseline run.

## Choke point

- Thread caps: `_gate_workers.lib_thread_env` and its allowlist `LIB_THREAD_KNOBS`. `gates.sh`
  only applies what it prints.
- Serial lock: `_serial_lock.py`, called from the one place that runs `cmd2`. B6 fails if the
  `cmd2` line stops going through it.

## Placement

| New file | Directory | CODEMAP line | Sits beside |
|---|---|---|---|
| `_serial_lock.py` | `scripts/dev/` | "Dev tooling: `scripts/dev/`" | `_gate_workers.py` |
| `test_serial_lock.py` | `tests/unit/scripts/gate_host/` (new subdirectory) | "Dev tooling" tests | `test_gates_parallel.py` one level up |
| `test_lib_threads.py` | `tests/unit/scripts/gate_host/` | "Dev tooling" tests | the same |
| thread-knob check | `tests/sentry/tooling/` | "Sentry test: test-tooling rules" | existing tooling sentries |

No `src/` change. Sizes after the change: `_gate_workers.py` about 130 lines, `_serial_lock.py`
about 90, `gates.sh` about 700 (bash), `_gates_harness.py` about 245. New public names:
`lib_thread_env`, `LIB_THREAD_KNOBS`, and the three env inputs.

Design notes: none beyond the two helpers; no new structure expected to grow.

## Established solutions

Search run: how process-pool test runners and ML libraries avoid nested thread oversubscription,
and how shell tools serialize jobs on a host without `flock(1)`.

- scikit-learn and joblib cap inner library pools to `cpu_count // n_workers` with these same env
  knobs (joblib `inner_max_num_threads`, `threadpoolctl`). Polars documents `POLARS_MAX_THREADS`,
  Rayon documents `RAYON_NUM_THREADS`, Arrow sizes its CPU pool from `OMP_NUM_THREADS`. This plan
  follows joblib's rule.
- `threadpoolctl` itself is not needed: env vars set before process start cover every pool here,
  and the engine already uses the same env approach for isolated runs
  (`src/decoy_engine/execution/_isolated_common.py:159`).
- The lock is advisory `flock(2)` through Python `fcntl`, the same primitive as `flock(1)`, which
  macOS does not ship. Waiting with a heartbeat is what `~/bin/pytest-one` already does.

## Enumerations

### Exit paths

- `_gate_workers.py` / `_gates_report.py --lib-env`: 0 printed, 64 bad `GATES_HOST_SLOTS` (as
  `scripts/dev/_gate_workers.py:44` does for `GATES_WORKERS`).
- `_serial_lock.py`: child exit code passed through by `execvp`; 75 wait bound; 2 lock path error;
  127 CMD not found.
- `gates.sh` step result: `combine_rc` treats 75, 2 and 127 from the serial pass as a crash.

### Routes

N/A: no engine execution route changes; this is test tooling only.

### FK shapes

N/A: no data path changes, so no foreign-key shape is touched.

### Fields

- EVIDENCE header line `lib-threads:` (new, read by no comparer).
- Env inputs: `GATES_HOST_SLOTS`, `GATES_SERIAL_LOCK`, `GATES_SERIAL_LOCK_WAIT`.
- Harness recorder `FAKE_ENV_LOG`, next to the env setup in `tests/unit/scripts/_gates_harness.py:33`.

### Output surfaces

- gates stderr: the heartbeat and the lock wait line.
- `$OUT/<label>-<step>-serial.log`: now written by the helper, same content as before.

Tests that read CPU counts and must stay green: `tests/unit/execution/test_out_of_core_duckdb.py:47`
(DuckDB reads no knob in the allowlist), `tests/native/test_gil_release.py:129` (marked `serial`,
so it runs uncapped).

## Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free logs | N/A: no data values reach any new message; messages carry counts and paths only | | |
| 2 | cleanup | lock fd closes when the child exits; kernel releases flock on death | test B1 | drop `set_inheritable`: B6 fails |
| 3 | state | N/A: no persisted state; the lock file is empty and advisory | | |
| 4 | route | N/A: no execution route changes | | |
| 5 | referential | N/A: no data relations touched | | |
| 6 | untrusted input | env values parsed as integers only; bad value exits 64 | test A4 | accept 0: A4 fails |
| 7 | toctou | flock acquire is atomic; no check-then-use on the lock | test B1 | replace flock with an exists-check: B1 fails |
| 8 | weak tests | fake pytest records real env, B6 probes the real lock | A5, B6 | skip the env prefix: A5 fails |
| 9 | refactor | N/A: additive; the `cmd2` run line changes only its launcher | | |
| 10 | frozen | N/A: no frozen surface or public engine API changes | | |

## Reuse inventory

- `_gate_workers.py` host probe (`sched_getaffinity`, macOS fallback) for `nproc`.
- `_gates_report.py` dispatch for `--workers`, reused for `--lib-env`.
- `combine_rc` in `gates.sh` for the serial pass result.
- `_gates_harness.py` fake pytest and `pytest_calls` recorder.

## Frozen contracts

None touched. The baseline run mode (`workers`, `dist`, `platform`, `order`) is unchanged, and no
cap, pin or baseline value is raised.

## Slices

| Slice | Content | Size | Tests |
|---|---|---|---|
| S1 `TEST-SPEED--threads` | `lib_thread_env`, `--lib-env`, `gates.sh` prefix and header line, harness recorder, guard, then the `vm-run` deploy edit | about 250 lines | A1 to A7, guard |
| S2 `TEST-SPEED--serial-lock` | `_serial_lock.py`, `gates.sh` launcher change | about 260 lines | B1 to B6 |

S2 does not depend on S1. Both touch `gates.sh` in different functions; build them one after the
other, never two writers in one worktree.

Test scope: T0, T1, plus T3 because the slices change test tooling and the shared harness (an
escalation trigger). One full suite per merge head, diffed against the saved main baseline. For S1
that run is also the proof run.

## Pre-mortem

- A test in the parallel pass asserts on a thread pool size: the T3 diff shows it as a new red.
  Fix: mark it `serial` (it measures the host) rather than widen the cap.
- The stall guard watches a log the heartbeat does not reach, so a long lock wait gets killed at
  15 minutes. VERIFY checks which stream `vm-run` tails before merge.
- Rayon's global pool at 1 thread makes an FPE parallel test slow enough to hit its timeout. It is
  still correct; move it to `serial` if it shows.
- Serial passes on six Dell slots now queue. If the queue adds more wall-clock than the flakes cost,
  the first day of S2 runs shows it, and `GATES_SERIAL_LOCK=off` is the rollback.

## V2 list (outside the V1 bar)

- Full "alone on the host": parallel passes take a shared lock and serial passes an exclusive one,
  with a turnstile so writers do not starve. Costs slot idle time; measure S2 first.
- DuckDB `threads` per test connection (no env knob; needs a conftest hook).
- Core pinning per slot and a higher worker cap (review item 2, owner gated; the Dell is WSL2).
- Windows serial lock (`msvcrt.locking`).
- B3 end to end: a held temp lock with a short wait through `gates.sh --baseline`, asserting the
  gate stays red when the serial command never starts (the helper-level B3 covers exit 75 today).
- The runner's 90-minute total limit can end a queued serial pass before the 5400 s wait bound.
- Native masking pool size per worker (needs an engine thread-budget knob, not an env var).

## Owner questions

None blocking. Choice recorded under standing approval: the lock is a new file, not
`pytest-one.lock` (deadlock with the gate workflow and whole-gate waits rule the shared file out).

## CHANGELOG

No fragment expected: test tooling only, no engine behavior change. If `check_fragment.py` asks for
one, add `changelog.d/test-speed-threads.md` with
`### Changed (gate thread caps, TEST-SPEED--threads, <date>)`.
