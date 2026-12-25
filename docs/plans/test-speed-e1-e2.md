# TEST-SPEED E1-E2: build the proof manifest once, run each auto-chunk cell once

Status: record
Date: 2026-11-28
Author: planner
Roadmap row: TEST-SPEED (slice `TEST-SPEED--E1-E2`, one PR)
Repo: decoy-engine (tests only)
Risk: R1 (two test modules, no `src/` change, no frozen surface, no shared fixture or test config)
Rules consulted: dev-rules README.md (routing), 00-universal.md, risk-and-exceptions.md,
development-loop.md (PLAN), testing.md (Test depth, escalation triggers, test strength),
proportionality.md, performance.md; vault orchestrator-loop.md "Review scope and round cap";
engine CODEMAP "Where Things Go" `tests/` row
Anchors: vault `testing/TEST-REDUCTION-REPORT-2026-11-28.md` candidates E1 and E2;
`handoffs/2026-11-28-testing-review-answers.md` (adopted as slice `E1-E2`); known problem
`tester-slots-bottleneck` (x57)
Sibling: `docs/plans/test-speed-threads-serial-lock.md` on `plan/test-speed` (slices `threads` and
`serial-lock`). No overlap: that plan changes `scripts/dev/` and `gates.sh`. This plan changes two
test modules and nothing else. No file is shared, so the three slices build in any order.

## Why

Tester time is the bottleneck. Two test files repeat expensive work and assert nothing extra by it.

- E1: `tests/sentry/test_proof_manifest.py` calls `gen.build()` in each of its 8 tests. Each build
  runs real pipelines (66 to 74 s on the Dell). The file costs about 6.4 min on the saved baseline,
  on every full run, sentry lane and t1 that selects it.
- E2: `tests/unit/execution/test_auto_chunk_output_delta.py::test_cell_matches_record_and_differences_are_guarantee_3`
  is parametrized by 539 cells x 2 routes. Each call runs `matrix.run_cell`, which runs every lane
  on both routes. With the companion present, each cell runs twice for the same result: about
  14 min on the companion-present CI job (`native-companion.yml` runs `tests/unit/execution`). On
  the nodes the native param skips before `run_cell`, so the nodes see no saving and no change.

Guarantee: the same tests, with the same ids, check the same assertions against a result built by
the same code from the same inputs. Only the number of builds and cell runs goes down.

Non-goals: no test removed, merged or renamed; no cut to any matrix (E3 to E8 stay owner calls); no
cache on disk or across processes; no change to `_auto_chunk_matrix.run_cell` or to its four other
importers; no new module in `tests/unit/execution/` (the folder is already crowded).

## Behavior

### E1: one build per module

1. The build runs inside the first test that needs it, never in a module-scoped fixture. A
   module-scoped fixture `_built` returns only an empty holder dict. The function-scoped fixture
   `manifest` calls `_build_once(holder)`: if the holder is empty, it loads the generator, records
   `_safe_text._strict_active()` in the holder, calls `gen.build()` and stores `(gen, manifest)`.
   `_build_once` is the only place in the module that calls `build(`.
   Why function scope: pytest sets up autouse fixtures before the other fixtures of the same scope.
   So the one build runs after the function-scoped autouse fixtures in `tests/conftest.py`
   (`_safe_text_strict`, `_file_access_latch_reset`, `_default_throwaway_secret`), exactly as each
   build does today. A SafeText refusal during the build still raises. A module-scoped build would
   run before them, and a refusal would only log a warning.
2. `manifest` returns `copy.deepcopy` of the built manifest for each test.
   No test sees another test's change, and the value types are the same as today. A JSON round trip
   is not used: it would turn a tuple into a list and could pass an `isinstance(..., list)` check
   that fails today.
3. A function-scoped fixture `gen` returns the loaded module, for the two tests that read
   `_capability_matrix_module()` and `WAIVED_MASK_STRATEGIES`.
4. The 8 tests keep their names and assertions. Each takes `manifest` (and `gen` where it needs it)
   instead of `_load_generator().build()`.
5. `test_proof_manifest_is_up_to_date` serializes its own copy with the same
   `json.dumps(..., indent=2, sort_keys=False) + "\n"` and compares it to the committed file.
6. If `build()` raises, nothing is stored. The `manifest` fixture errors, and the next test builds
   again and errors again. No test can pass on a failed build.

Why this cannot serve a stale result: `build()` depends on the engine code, the generator script,
the registries and the committed inputs it reads. All are fixed for the life of one pytest process.
The fixture is in memory only and dies with the module. Under `--dist loadfile` (gates.sh, ci.yml,
native-companion.yml) the module runs on one worker, so there is one build per run.

### E2: run each cell once per key

1. A small class `CellMemo` in `test_auto_chunk_output_delta.py`, built around a runner function
   (`matrix.run_cell` in the module fixture, a counting fake in its own tests). `CellMemo.get(cell, monkeypatch, tmp_path)`
   returns `(src, lanes)`.
2. `get(cell, monkeypatch, tmp_path)` takes the calling test's own `monkeypatch` and `tmp_path`.
   On a miss it calls `runner(cell, monkeypatch, str(tmp_path / "src.parquet"))`, the same call the
   test makes today. Every miss therefore starts from the caller's fresh, empty `tmp_path`: no
   earlier `src.parquet` can exist when `make_cfg()` checks `Path(path).is_file()` before
   validation. The memo owns no directory and no patch object.
3. `CellMemo.key(cell)` holds everything the result depends on that can change inside one process:
   - the cell id (source table and column config);
   - `os.environ` as a sorted tuple of items, minus one name, `PYTEST_CURRENT_TEST` (pytest rewrites
     it for each test; test C9 proves `src/` never reads it). Any other env difference is a miss;
   - the companion import state, read live at each call, not from the import-time constant
     `support.COMPANION_PRESENT`: `"missing"` when `"decoy_engine_native"` is not in `sys.modules`,
     `"blocked"` when the entry is `None`, else `("module", id(module))`. Missing and blocked are
     different states (with the companion installed, the first imports it and the second refuses),
     so they never share a key.
   The source path is not in the key. It is always a fresh, empty directory with the same file name,
   and the checked-in fixture, recorded in another directory, already pins that the lane records do
   not depend on the directory. The code version is not in the key: the memo never outlives the
   process (no disk, no `cacheprovider`), and code does not change inside a process.
   Fixtures the test requests, autouse ones included (for example `_default_throwaway_secret`), are
   the same fixture code for both route params of one test, so they are equal inputs by
   construction. The memo belongs to the one test function in this module.
4. One entry only. A hit needs the same key as the last call. Pytest runs the two route params of a
   cell next to each other (the `route` parametrize is the outer decorator, so it varies fastest),
   so each pair hits and memory holds one cell.
5. A runner exception is never stored. `get` raises it, and the next call with the same key runs the
   runner again and raises again. Both params report the failure, as today.
6. A hit returns fresh copies of the lane record dicts (`copy.deepcopy` of each record). Arrow tables
   are immutable and are shared.
7. The test calls `memo.get(cell, monkeypatch, tmp_path)` in place of
   `matrix.run_cell(cell, monkeypatch, str(tmp_path / "src.parquet"))`. A miss runs inside the test,
   after its function-scoped autouse fixtures, as today. The route skip stays first,
   so a skipped native param never touches the memo. `_maybe_record` keeps calling
   `matrix.record_cell` directly: record mode is not memoized.

Why reuse checks the same thing: today the `route=native` call and the `route=oracle` call each run
every lane on both routes, and both compare every non-live lane to the fixture. The route param only
picks which dispatcher lane the guarantee-3 checks read. So both calls already need the same
`(src, lanes)`. The memo builds it once.

## Failure handling

| Case | Result |
|---|---|
| `build()` raises (E1) | nothing stored; each test builds again and errors, none pass |
| SafeText refusal during the build (E1) | raises, because the build runs under the test's strict mode |
| a test changes its `manifest` (E1) | other tests and the committed-file check have their own copy |
| runner raises for a cell (E2) | not stored; both params run it and both fail |
| env changes between the two params (E2) | key differs; the runner runs again |
| companion missing, blocked or a different module between params (E2) | key differs; the runner runs again |
| a miss after an earlier run of the same cell (E2) | runs in the caller's fresh `tmp_path`; no old `src.parquet` |
| params not adjacent (other order, other worker) (E2) | one-entry miss; the runner runs again (slower, never wrong) |
| a test changes a lane record (E2) | the next hit gets a fresh copy |

## Acceptance tests (red first)

Red first: each new test must fail by assertion on a stub, never by `ImportError`, `TypeError` or a
fixture error. Record each failing id and its assertion line.

- E2 stub 1, "never hits" (`get` calls the runner every time): C1 must fail.
- E2 stub 2, "always hits" (`key` returns a constant, `get` stores the first outcome including an
  exception, and returns stored records without a copy): C2, C3, C4, C5, C6 and C7 must fail.
- E1: write G1, G2 and G3 before the rewrite. G1 and G2 fail on today's module (8 `build(` calls, no
  `manifest` fixture). G3 must fail on a stub `_build_once` that records `False` in the holder.

E1, in `tests/sentry/test_proof_manifest.py` (the 8 existing tests stay, by name):

| # | Test | Asserts |
|---|---|---|
| G1 | `test_build_is_called_only_in_the_module_fixture` | AST scan of this file: exactly one call whose attribute is `build`, inside `_build_once` |
| G3 | `test_build_ran_under_strict_safe_text` | the holder's recorded `_strict_active()` value is `True` |
| G2 | `test_each_test_gets_its_own_copy` | `manifest == built`, `manifest is not built`, `manifest["hero"] is not built["hero"]`, `manifest["capabilities"] is not built["capabilities"]` |

E2, in `tests/unit/execution/test_auto_chunk_output_delta.py`. A fake runner counts calls and returns
a small `(table, {"legacy": ({"mode": "chunked"}, table)})`. No engine run, so these run on every node
without the companion:

| # | Test | Asserts |
|---|---|---|
| C1 | `test_memo_same_key_runs_once` | two `get("a")`: one runner call, equal results |
| C2 | `test_memo_other_cell_misses` | `get("a")`, `get("b")`: two calls |
| C3 | `test_memo_env_change_misses` | `get("a")`, `monkeypatch.setenv("DECOY_X", "1")`, `get("a")`: two calls |
| C4 | `test_memo_missing_and_blocked_companion_differ` | `monkeypatch.delitem(sys.modules, "decoy_engine_native", raising=False)`, `get("a")`, then `monkeypatch.setitem(sys.modules, "decoy_engine_native", None)`, `get("a")`: two calls; then a stand-in module object, `get("a")`: three calls |
| C5 | `test_memo_does_not_store_a_failure` | runner raises once, then returns: first `get` raises, second calls the runner again |
| C6 | `test_memo_holds_one_entry` | `get("a")`, `get("b")`, `get("a")`: three calls |
| C7 | `test_memo_returns_record_copies` | change a record from the first `get`; the second `get` returns the original |
| C8 | `test_memo_miss_uses_the_callers_fresh_dir` | `get("a", mp, dir1)`, `get("b", mp, dir2)`, `get("a", mp, dir3)`: the third runner call gets `dir3/src.parquet`, and that file did not exist when the runner started (the fake runner records `is_file()` on entry, then writes the file) |
| C9 | `test_pytest_current_test_is_not_read_by_the_engine` | no file under `src/` contains `PYTEST_CURRENT_TEST` (the reason the one env name is left out of the key) |

## Choke point and guard

- E1: `_build_once` is the only `build(` call in the module. Guard G1; mutation M2. The copy rule:
  guard G2; mutation M1. The build runs under the test's autouse fixtures: guard G3; mutation M11.
- E2: `CellMemo.key` is the one place that decides a hit, and `get` is the one place that stores.
  Guards C2, C3, C4 (one per key part), C5 (no stored failure), C7 (no shared records), C8 (fresh
  directory on every miss). Each has its
  own mutation below.

## Mutations (required: the memo must not hide a failure or serve a stale result)

The builder runs each one on a node, records red, and reverts. Never on the devbox.

| # | Mutation | Must go red |
|---|---|---|
| M1 | E1: return the built manifest instead of a deep copy | G2 |
| M2 | E1: add `gen.build()` to `test_hero_has_input_output_and_audit_log` | G1 |
| M3 | E1: change one generator sample in a scratch copy (for example `SAMPLE_ROWS = 4` in `scripts/gen_proof_manifest.py`) | `test_proof_manifest_is_up_to_date`, as on today's module |
| M11 | E1: move the build into the module-scoped `_built` fixture (it then runs before `_safe_text_strict`) | G3 |
| M4 | E2: drop the env snapshot from the key | C3 |
| M5 | E2: key the companion as `sys.modules.get("decoy_engine_native")` (missing and blocked both give `None`) | C4 |
| M6 | E2: key on a constant instead of the cell | C2 (the path is not in the key, so nothing else tells A from B) |
| M7 | E2: store the exception and re-raise it from the memo | C5 |
| M8 | E2: return the stored records without a copy | C7 |
| M12 | E2: on a miss, reuse one memo-owned path per cell instead of the caller's `tmp_path` | C8 |
| M9 | E2 end to end, companion present: one-line change in the auto-chunk lane in `src/` (for example drop field nullability on the masked column). Run the delta file on this branch and on an `origin/main` worktree with the same change | the two failing-id sets are equal and not empty; both route params of each affected cell are red |
| M10 | E2 end to end, any venv: change one cell's oracle record in `auto_chunk_fixtures/output_delta.json`, on this branch and on `origin/main` | same failing ids on both |

M9 needs the companion. On the Dell use `/home/louis/decoy/venv-native-lock` (NODE-DIRECTORY: the
ordinary engine venvs have no companion, so the native params skip and the memo never hits).

## VERIFY

- T0: the two changed test modules.
- Same pass set: run both files on this head and on `origin/main` in the same venv (the
  companion-present venv for the delta file). Same collected count except the 12 added tests (G1
  to G3, C1 to C9), same ids, same outcomes. Record each file's wall-clock (performance.md: workload,
  baseline and result together).
- Expected: proof manifest file near 1/8 of its old time; delta file near half of its old time with
  the companion, unchanged without it.
- CI: compare the PR's `core-companion-present` job time to the last main run.
- Also T0: `tests/sentry/parallel/test_serial_resources.py` and `tests/sentry/test_module_size.py`.
  Two `test_proof_manifest.py` tests have rows in `tests/sentry/baselines/serial-resources.json`.
  If the scanner now reports a row as stale, drop that row (shrinking is allowed). Never add a row.
  If a new test is flagged, rename its local names so it no longer matches.
- T1 on the exact head (orchestrator). No T3: no escalation trigger applies (no shared fixture or
  test config, no tooling, no moved or deleted test).

## Placement

| File | Change | CODEMAP line | Size after |
|---|---|---|---|
| `tests/sentry/test_proof_manifest.py` | `_built` holder, `_build_once`, `manifest` and `gen` fixtures, 8 tests rewired, G1 to G3 | "Where Things Go" `tests/` row (`sentry/`) | about 200 lines |
| `tests/unit/execution/test_auto_chunk_output_delta.py` | `CellMemo`, module fixture, one call site, C1 to C9 | same row (`unit/`) | about 330 lines |

No new file. No `src/`, `scripts/` or workflow change. Slice total about 260 changed lines. New
names: `CellMemo` (module-private use), fixtures `_built`, `manifest`, `gen`, `_memo`. `CellMemo` is
not put in `_auto_chunk_matrix.py`: four other modules import that helper and keep calling `run_cell`
unmemoized.

Design notes: none beyond the one class. `CellMemo` serves one parametrized test, not the suite. If a
second test wants it, move it to `tests/` then, with a sentry that every memo key carries the env and
companion parts. Not now.

## Established solutions

Search run: pytest docs on fixture scope and fixture errors, `functools` memoization semantics,
build-cache keying (Bazel action keys, ccache), and in-repo test caches (`grep -rn functools.cache tests`).

- pytest: a higher-scoped fixture (`scope="module"`) is the documented way to share expensive setup
  across a module's tests. A fixture that raises is reported as an error for each test that uses it,
  never cached as a value. xdist `--dist loadfile` keeps one module on one worker.
- `functools.lru_cache` does not store exceptions; it is not used directly because the key needs the
  ambient env and companion state, the memo must own its path and monkeypatch, and a hit must return
  copied records.
- Bazel and ccache key a cached result on every input, including environment variables; the env
  snapshot follows that rule (superset, one proven-unused name left out).
- Repo precedent: `@functools.cache` reference runs in `tests/parity/test_ooc_temporal_ns_range.py:116`
  and `tests/parity/test_phase_d_dmp_multi_parent_ooc_real.py:50`, in-process only. This plan is
  stricter (env and companion in the key, one entry, copied records).

## Enumerations

- Exit paths: none new; a test passes, fails or errors as today.
- Routes: N/A, no engine execution route changes; the test still runs the `native` and `oracle` lanes.
- FK shapes: N/A, no data path changes.
- Fields: none new (no env input, no config key).
- Output surfaces: none (no logs, no reports).

## Class table

| Class | Topic | Closing structure | Test | Mutation |
|---|---|---|---|---|
| 1 | value-free logs | N/A: no new message | | |
| 2 | cleanup | a miss uses the caller's fresh `tmp_path` and `monkeypatch`, so pytest cleans up as today | C8 | M12 |
| 3 | state | in-process only, one entry, copies out; E1 build under the test's autouse fixtures | C6, C7, G2, G3 | M1, M8, M11 |
| 4 | route | N/A: no route change | | |
| 5 | referential | N/A | | |
| 6 | untrusted input | N/A: no external input | | |
| 7 | toctou | N/A: single-threaded test process | | |
| 8 | weak tests | same ids and assertions; end-to-end mutation against `origin/main` | M9, M10 | |
| 9 | refactor | call sites only; `run_cell` and its other importers untouched | VERIFY same pass set | |
| 10 | frozen | N/A: no frozen surface; no cap, pin or baseline raised | | |

## Pre-mortem

- The two params of a cell are not adjacent in some run (a plugin reorders tests): the memo misses
  and the file is as slow as today, never wrong. VERIFY's timing shows it.
- Engine global state warms between the first and second call today, so the second call was by
  accident a repeat-run check. That was never an assertion of this test; the nightly `determinism`
  job covers repeat runs. Recorded as Q1.
- A proof-manifest test needed a fresh module load (module constants read at import). None does
  today; G2 and the same-pass-set check would show a difference.

## V2 list (outside the V1 bar)

- E3 to E8 of the reduction report (matrix cuts): each needs a mutation check on the kept cells and
  a maintainer call.
- A shared test-memo helper with a key sentry, if a second user appears.
- Build the proof manifest once per CI run as an artifact the sentry lane and the proof page both read.

## Maintainer questions

None blocking. One choice taken under standing approval; the owner may overrule.

- Q1. Keep today's accidental "run every cell twice" on the companion-present job?
  - A. Drop it (memo). Halves the file time there. Repeat-run determinism stays with the nightly
    `determinism` job.
  - B. Keep it (no memo for this file). No saving; E2 leaves the slice.
  - C. Memo, plus one explicit repeat-run test on a small sample of cells.
  - Recommended and taken: A. The repeat was never an assertion here, and C adds a test for a
    property another job already covers.

## CHANGELOG

No fragment expected: tests only, no engine behavior change. If
`scripts/dev/check_fragment.py --base origin/main` asks for one, add `changelog.d/test-speed-e1-e2.md`
with `### Changed (test speed-ups, TEST-SPEED--E1-E2, <date>)`.

## Slices

| Slice | Content | Size | Tests |
|---|---|---|---|
| `TEST-SPEED--E1-E2` | E1 fixtures and guards; E2 `CellMemo`, its tests, the call-site change | about 260 lines | G1 to G3, C1 to C9, M1 to M12 |

Test scope: T0 per edit, T1 on the head. No T3 (no escalation trigger).
