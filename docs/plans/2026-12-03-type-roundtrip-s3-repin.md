Status: plan

# TYPE-ROUNDTRIP S3: drop the unused `Given` variant, release, and repin the CLI

Owner: Cam. Author: Opus (planner). Date: 2026-12-03. Row: TYPE-ROUNDTRIP (group mask, 1.0). Slice: S3 of S0 to S3, the last slice. Risk: R1 (an engine deletion with no behavior change, then a CLI pin move that carries S1 and S2 to CLI users; no CLI code change expected). Plan review: none (the review cap is reached; Codex reviews the built code). Code gate: Codex.

Parent plans: the row plan TYPE-ROUNDTRIP rev 6 (dev-loop state `plans/TYPE-ROUNDTRIP.md`, section 5, row S3: "CLI repin to the engine release carrying S1 and S2"), the S1 slice plan `docs/plans/2026-12-03-type-roundtrip-s1.md` (engine PR #942) and the S2 slice plan `docs/plans/2026-12-03-type-roundtrip-s2-redact.md` (rev 3). Where this file differs from rev 6, this file wins for S3 (section 11).

Rules consulted: `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `profiles/local-operations.md`, `dependencies.md` (pins), `testing.md` (Test depth), `api-and-compatibility.md`, `workspace-and-vcs.md` (commit messages), the CLI `docs/roadmap/working-rules.md` rule 3 and 4 (one release and one CLI repin open at a time; the CLI repins once per release, cumulatively).

Anchors: engine paths with no prefix are under `src/decoy_engine/` in decoy-engine, read at the S1 head `7c9eca4be`. CLI paths start with `C:` and are read at CLI `origin/main` on 2026-12-03. Builders re-measure line numbers at their slice base.

Builders and testers: read `/home/cam/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md` first and fill its section 5 done-state list in the report. Never run pytest or Python on the devbox (.55); every test runs on a node through `vm-run`. Commits: Conventional Commits subject, 72 characters max, short, final line `cam`. Lint own edits (`ruff check`, `ruff format --check`, `mypy`) on a node before each commit.

## 1. Frame

Is there work left after S2? Yes, two small parts, and nothing else.

1. The CLI does not get S1 or S2 until it pins an engine release that carries them. The CLI pins `decoy-engine==0.28.6` today (`C:pyproject.toml:158`), and CLI PR #490 (open) moves it to 0.28.8. Neither release carries S1 (engine PR #942 is open, head `7c9eca4be`) or S2 (not built). The row's CLI column ("engine, CLI" in `C:docs/roadmap/groups/mask.md:28`) stays open until the CLI ships the fix.
2. `Given` has no writer. S1 declared `Given` for S2 (`exact_outputs.py:34-41`, docstring "nothing records one yet"; S1 plan line 126). S2 rev 3 fixes `redact` at the frame write and does not use the store (S2 plan section 9, Q2). S3 does not need `Given` either: it changes no engine behavior. A variant with no writer is dead code, and pre-GA code is deleted outright (engine `CLAUDE.md`, "Pre-GA = hard delete"). So S3 removes it.

What S3 does not need: no CLI code change. Evidence, from a grep of CLI `origin/main`:

- No CLI source passes or reads `redact_with` (`git grep redact_with -- src` is empty). The CLI hands the config to the engine.
- No CLI test or golden uses a non-string `redact_with` (`git grep -E "redact_with\W*[:=]\W*(-?[0-9]|true|false|null)"` is empty).
- Every CLI test that runs `shuffle` uses a string column in a CSV file: `C:tests/e2e/first_user/test_items_generate.py:95`, `C:tests/e2e/first_user/test_items_reports.py:85`, `C:tests/e2e/test_mask_secret_single_read.py:133`, `C:tests/unit/test_run_check_before_read.py:109`, and `C:tests/e2e/test_run_chunked.py:95` (asserts `strategy_not_chunk_safe`, which S1 does not change). A string column has no type drift, so these do not move.
- The parquet type goldens (`C:tests/e2e/fixtures/chunked_type_matrix.schema.txt`, `chunked_all_null_masked.schema.txt`, `chunked_parquet_digests.txt`) come from configs with `hash`, `fpe`, `truncate`, `categorical`, string `redact` and `passthrough` only (`C:tests/e2e/test_run_chunked_parquet.py:39-44,206,586-590`). S1 and S2 do not change those strategies.
- The bundled `gdpr` template shuffles `salary` (`C:src/decoy/templates/gdpr.decoy:22`); its e2e fixture holds strings `["50000", "60000", "70000"]` with no null (`C:tests/e2e/test_bundled_templates_e2e.py:70`), so the output does not move.

So the CLI part is the standard repin plus one new e2e file that proves the fix reaches `decoy run`.

## 2. Guarantee and non-goals

Guarantee G-S3. After S3, `decoy run` (plain and `--chunked`) gives the row's guarantees end to end:

- an ungated `shuffle` column on a parquet `int64` source with a null keeps `int64` and exact values (9007199254740993 stays 9007199254740993);
- an ungated `redact` with `redact_with: 0` gives `int64` with `0` and nulls in place, on a parquet and on a CSV target (`0`, not `0.0`), and a `--chunked` run whose chunks differ in nulls succeeds;
- a `derived` column computed from that redacted column reads `0` (`concat(c, "!")` gives `0!`).

Supporting guarantees:

- G-S3a. Removing `Given` changes no engine behavior: every S1 and S2 test passes unedited.
- G-S3b. The repin moves every pin location in one CLI change, and the certified-runtime fingerprint for the new engine release is a certified row in that release.

Non-goals:

- N1. No CLI source change. If a CLI test fails on the new engine for a reason outside this row, the builder fixes it in the repin PR only when the cause is an engine change in the release range and the fix is a test or doc update; anything else is a stop.
- N2. No platform repin. The platform is parked and stays on engine 0.18.0 (`C:pyproject.toml:155-157`).
- N3. No new engine behavior. Rev 6 V2-LOG items stay where they are (section 10).
- N4. No special release. S3 uses the next daily engine release that carries S1, S2 and the `Given` removal (working rule 4).

## 3. Behavior and failure modes

### 3.1 Behavior after S3

| Input through `decoy run` | Today (CLI on 0.28.6 or 0.28.8) | After S3 |
|---|---|---|
| `shuffle` on parquet `int64` `[9007199254740993, null, 1, 2]` | `double`, 9007199254740992.0 | `int64`, exact |
| `redact_with: 0` on parquet `int64` `[5, null, 7]`, parquet target | `double` `[0.0, null, 0.0]` | `int64` `[0, null, 0]` |
| same, CSV target | `0.0`, empty, `0.0` | `0`, empty, `0` |
| `redact_with: 0` on parquet `string` `["a", "b", null, "c"]`, `--chunked --chunk-size 2` | chunk types disagree (failure pinned at the base) | exit 0, `int64` `[0, 0, null, 0]`, equal to the plain run |
| `derived` `concat(c, "!")` after that redact | `0.0!` | `0!` |
| string `shuffle`, string `redact`, every other strategy | unchanged | unchanged |
| every engine change between 0.28.8 and the target release | not in the CLI | in the CLI (cumulative repin) |

### 3.2 Failure modes and their guards

| # | Failure mode | Class | Guard |
|---|---|---|---|
| F1 | The repin moves some pin locations and not others (a CI job or the smoke doc installs the old tag) | function break (install, CI) | one CLI change moves every location that PR #490 moves (section 4.3 list); the existing pin tests `C:tests/unit/test_pyproject_metadata.py`, `C:tests/unit/release/test_launch_pin_check.py`, `C:tests/unit/test_dev_bootstrap_gates.py:72` and `C:tests/unit/bench/test_release.py` fail on a mismatch; AT-S3-6 |
| F2 | The new engine release does not list the CLI's certified-runtime fingerprint, so `scripts/cert_smoke.py` refuses the install | function break (install) | the engine release PR adds the row to `quality/dp_certified_stacks.py` (the CLI runtime block, engine `origin/main` lines 52-57; precedent release 0.28.8, engine `d2e189dd9`); AT-S3-6 runs `C:scripts/cert_smoke.py` |
| F3 | The release is cut before S1, S2 or the `Given` removal merges, so the CLI pins a release without the fix | function break (the row stays open silently) | AT-S3-1 to AT-S3-5 fail on an engine without S1 and S2; the builder checks `git log v<target> --oneline` for the three merge commits before the repin |
| F4 | Another engine change in the release range breaks a CLI test | function break | the builder reads the engine CHANGELOG sections from 0.28.9 to the target and lists each CLI-visible line in the PR; T3 full suite on the repin head (a version pin is a full-suite trigger); N1 decides fix or stop |
| F5 | Removing `Given` changes when an output is dropped (the `named_reads` drop and `reads_unknown` drop filter on `Gather` today) | data loss (a stale exact output published) | with one variant, "drop the `Gather` outputs" and "drop every output" are the same set; S1 store tests run unedited: `test_a_later_node_naming_the_column_drops_the_output`, `test_a_later_node_with_unknown_reads_drops_every_output_of_the_table`, `test_a_later_node_reading_another_column_keeps_the_output` (`tests/unit/execution/work_order/test_exact_outputs.py:115,123,131`) |
| F6 | CLI PR #490 (repin to 0.28.8) is still open when S3 starts, giving two repins open at once | process (working rule 3) | S3b starts from CLI `main` after #490 merges; if #490 is still open, S3b waits (section 9, Q3) |
| F7 | The CSV target writes `0.0` although the Arrow output is `int64` | data loss (user-visible) | the CLI CSV target already writes exact integers from an `int64` column (`C:tests/e2e/test_run_chunked_parquet.py:439-446`, AT-C2); AT-S3-2 adds the redact case |
| F8 | Values in an error | leak | no new error path in either repo |

## 4. Design

### 4.1 Established solutions

The repin follows the CLI's own repin record: PR #432 (`7bb704f4`, 0.28.5), PR #462 (`a991c828`, 0.28.6) and open PR #490 (0.28.8) move the same set of files. The engine release follows the daily release train (working rule 4) and its release PR shape (engine `d2e189dd9`: version, `release.py`, changelog sections, `dp_certified_stacks.py` row, `uv.lock`, proof manifest). Nothing new is designed.

### 4.2 Two PRs

| Part | Repo | Content | Lands |
|---|---|---|---|
| S3a | engine | delete `Given` (4.4) | after S1 merges; before the target release (or inside S2's PR, section 9, Q1) |
| release | engine | the next daily release after S1, S2 and S3a merge, with the CLI certified-runtime row | by the release train |
| S3b | CLI | repin to that release (4.3), new e2e file (section 5), roadmap row closed | after the release and after CLI #490 |

### 4.3 S3b: the repin (CLI)

Move the pin from the version CLI `main` holds after #490 (0.28.8) to the target release, in every location #490 moves:

- `C:pyproject.toml` (the `decoy-engine==` pin and its comment block, `C:pyproject.toml:138-158`), `C:requirements-certified.txt` (engine line and fingerprint), `C:requirements-dev.lock`, `C:packaging_tools/locks/runtime-*.lock` (three files);
- `C:.github/workflows/ci.yml:327`, `C:.github/workflows/release-smoke.yml:88`;
- `C:packaging_tools/candidate.py:9`, `C:scripts/cert_smoke.py`, `C:scripts/dev/bootstrap.sh`, `C:scripts/dev/lock_version.sh`, `C:src/decoy/ci/rule_codes.py`;
- `C:README.md:220`, `C:LICENSING.md:6`, `C:docs/release/fresh-install-smoke.md:47,87,115`, `C:docs/guides/shape-and-privacy/README.md:10-13`, `C:docs/guides/shape-and-privacy/04-differential-privacy.md:88`;
- `C:CHANGELOG.md` (one entry: the pin, the fingerprint, and the user-visible lines of section 3.1), `C:docs/RECENTLY-SHIPPED.md`;
- the pin tests that name the version: `C:tests/unit/test_pyproject_metadata.py`, `C:tests/unit/release/test_launch_pin_check.py`, `C:tests/unit/bench/test_release.py`.

The builder starts from `git grep -n "0\.28\.8"` at the slice base (after #490) and moves every hit that names the current pin; a hit that names a historical version (for example "fixed in 0.28.6") stays.

Roadmap: `C:docs/roadmap/groups/mask.md:28` TYPE-ROUNDTRIP becomes CLOSED with the engine PRs (S0, S1, S2, S3a), the release, and the CLI PR; the counts line in `C:docs/ROADMAP.md:91` moves by one.

### 4.4 S3a: delete `Given` (engine)

In `execution/work_order/exact_outputs.py` (182 lines at `7c9eca4be`):

- delete `class Given` (lines 34-38) and the alias `ExactOutput = Gather | Given` (line 41); the store maps to `Gather` (line 104);
- `begin_node`: the named-reads loop (lines 117-119) pops the column's output without the `isinstance(..., Gather)` test;
- `_drop_gathers` (lines 164-166) drops every output of the table; it and the wildcard loop (lines 120-122) become one private helper `_drop_table(table)`;
- `take_arrow_columns` (line 154) drops the `isinstance(output, Gather)` test;
- `__all__` (line 182) drops `"Given"`; the module docstring keeps naming `shuffle` as the one writer.

No other engine file names `Given` (grep at `7c9eca4be`: `exact_outputs.py` lines 35, 41, 182 only; the other hits are the English word in docstrings). The S1 plan file keeps its text as a record. If S2's PR adds `writes_whole_column` to the same file, S3a rebases on it; the two edits do not overlap.

Size: about +4 / -16 source lines; no test edits.

### 4.5 Placement

| New file | Repo and directory | Layout rule | Sits beside |
|---|---|---|---|
| `test_type_roundtrip_e2e.py` | CLI `tests/e2e/` | e2e tests of `decoy run` live in `C:tests/e2e/` | `C:tests/e2e/test_run_chunked_parquet.py` (771 lines, so not extended) |

No new source module in either repo.

## 5. Acceptance tests

Each test fails before its slice unless marked "guard". For the CLI e2e cells the "before" run is the CLI at the S3b head with the previous engine (0.28.8) installed on the node (`uv pip install` of the `v0.28.8` tag into the test venv): every cell must fail there and pass on the target release. The builder records both runs in the PR.

| AT | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| AT-S3-1 shuffle exact (S1 through the CLI) | parquet source, `n` `int64` `[9007199254740993, null, 1, 2]`, `id` passthrough; `shuffle` on `n`; plain `decoy run`, parquet target | exit 0; `n` is `int64`; its present values, sorted, equal `[1, 2, 9007199254740993]`; one null | engine 0.28.8: `n` is `double` and 9007199254740993 is missing |
| AT-S3-2 redact literal type (S2) | parquet source, `c` `int64` `[5, null, 7]`; `redact` with `redact_with: 0`; plain run, once with a parquet target and once with a CSV target | parquet: `c` `int64` `[0, null, 0]`; CSV read with `dtype=str, keep_default_na=False`: `["0", "", "0"]` | engine 0.28.8: `double`, and `"0.0"` in the CSV |
| AT-S3-3 chunked redact (S2) | parquet source, `s` `string` `["a", "b", null, "c"]`; `redact_with: 0`; `decoy run --chunked --chunk-size 2`, and a plain run | both exit 0; `s` is `int64` `[0, 0, null, 0]` in both, and the two outputs are equal | engine 0.28.8: the chunked run fails, or its chunk types differ (the exact failure is pinned in the PR) |
| AT-S3-4 derived reads the redacted value (S2 rev 3) | AT-S3-2 source plus `d` `derived` `concat(c, "!")`, `null_propagation: explicit_null`; plain run, parquet target | `d` is `["0!", null, "0!"]` | engine 0.28.8: `["0.0!", null, "0.0!"]` |
| AT-S3-5 string cases unchanged (guard) | `shuffle` on a `string` column and string `redact` on a `string` column with a null; plain run | output types `string`; values as on 0.28.8 (pinned at the base) | a type or value change is a stop (it means an unplanned engine change) |
| AT-S3-6 the pin is whole (guard, F1, F2) | the existing pin tests (4.3 list) and `C:scripts/cert_smoke.py` on a clean `--no-dev` install (Python 3.10, as the certified profile records) | pass | leave one location (for example `release-smoke.yml`) on 0.28.8: `test_launch_pin_check.py` or the bootstrap gate fails; drop the certified row from the engine release: `cert_smoke.py` refuses |
| AT-S3a `Given` removal keeps the store (guard, F5) | engine `tests/unit/execution/work_order/test_exact_outputs.py` and every S1 and S2 test, unedited | pass | make `_drop_table` keep outputs on `reads_unknown`: `test_a_later_node_with_unknown_reads_drops_every_output_of_the_table` fails |

Placement: AT-S3-1 to AT-S3-5 in the new CLI file `C:tests/e2e/test_type_roundtrip_e2e.py` (about 130 lines), using the `runner`, `app` and config-writing style of `C:tests/e2e/test_run_chunked_parquet.py:348-388`. AT-S3-6 and AT-S3a are existing tests.

### 5.1 Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | no new error or log line in either repo | existing CLI value-free tests (`C:tests/e2e/test_run_chunked_parquet.py:694-761`) | n/a (no new path) |
| 2 | cleanup | `take_arrow_columns` still pops the table's outputs | S1 `test_at6c_take_arrow_columns_pops_the_tables_entries` (`test_exact_outputs.py:105`) | read without popping: that test fails |
| 3 | state | one variant; every drop rule acts on all outputs of the named scope | S1 tests at `test_exact_outputs.py:81-131` | AT-S3a mutation |
| 4 | route | the CLI plain and `--chunked` runs reach the engine routes S1 and S2 fixed | AT-S3-1 to AT-S3-4 | engine 0.28.8 |
| 5 | referential | N/A: S3 changes no key path; the engine S2 AT-21 covers a redacted FK parent | | |
| 6 | untrusted input | N/A: no new input; the CLI hands the config to the engine as before | | |
| 7 | toctou | N/A: no shared state added | | |
| 8 | weak tests | exact type and value assertions; the before-run on 0.28.8 must be red | AT-S3-1 to AT-S3-4 | engine 0.28.8 |
| 9 | refactor | `Given` removal keeps behavior | AT-S3a | AT-S3a mutation |
| 10 | frozen | engine version pin and certified fingerprint (CLI release surface); no CLI command, flag or exit code moves | AT-S3-6 | leave one pin location behind |

## Enumerations

### Routes

| Route | Reached from the CLI by | S3 cell |
|---|---|---|
| full frame | plain `decoy run` (`C:tests/e2e/test_run_chunked_parquet.py:416-418` shows the call) | AT-S3-1, AT-S3-2, AT-S3-4 |
| chunked oracle leg | `decoy run --chunked` (`C:tests/e2e/test_run_chunked_parquet.py:383-384`) | AT-S3-3 |
| sequential, out-of-core, native | not selected by these configs; covered by the engine S1 and S2 tests | none |

### Pin locations

Section 4.3. Source of the list: the file set of CLI PR #490 and PR #432 (`7bb704f4`), checked against `git grep -n "0\.28\.6"` on CLI `origin/main` (35 files, most of them historical mentions).

### Engine symbols removed

`Given`, `ExactOutput` (`exact_outputs.py:35,41`), `"Given"` in `__all__` (`exact_outputs.py:182`), `_drop_gathers` (renamed `_drop_table`, `exact_outputs.py:164`).

### FK shapes

N/A for S3: the CLI cells use FK-free configs. FK shapes under `redact` are covered in the engine by S2 AT-21 and AT-8r; `shuffle` is not run on FK keys (S1 plan, routes).

### Fields

- Engine: `Given` and `ExactOutput` removed (private); `_drop_gathers` renamed `_drop_table` (private).
- CLI: the `decoy-engine` pin and the certified fingerprint in `C:requirements-certified.txt`. No config, CLI flag or JSON field changes.

### Exit paths

- S3a: none new.
- S3b: `decoy run` exit codes unchanged; AT-S3-3 turns a failing chunked run into exit 0.

### Output surfaces

- Parquet and CSV targets of `decoy run` (AT-S3-1 to AT-S3-4).
- Install surface: the engine pin, the certified fingerprint, CI and smoke installs (AT-S3-6).

## Reuse inventory

- The CLI repin file set and pin tests (#432, #462, #490).
- The engine release PR shape and `dp_certified_stacks.py` certified rows.
- CLI e2e helpers and style in `C:tests/e2e/test_run_chunked_parquet.py`.
- The S1 store tests, unedited, as the guard for the `Given` removal.

## Frozen contracts

- Engine: `Given` and `ExactOutput` are private to `execution/work_order/` (S1 plan line 371); removing them moves no public symbol. No contract text names them.
- CLI: the engine pin and the certified-runtime fingerprint move, as in every repin. No command, flag, exit code, JSON shape or golden moves (AT-S3-5 guards the string cases).
- The output-type changes themselves are the S1 and S2 class D corrections, already in the engine contract; the CLI CHANGELOG entry repeats the user-visible lines.

## Slices

S3 is S3a (engine), the release, and S3b (CLI), in that order. Size: S3a about 20 changed source lines and no test lines; S3b about 60 changed lines across the pin locations (lock files excluded), about 130 test lines and about 15 doc lines. Test scope: S3a T0 and T1 (`tests/unit/execution/work_order/`, `tests/unit/execution/strategies/`, `tests/unit/execution/pipeline/`, `tests/parity/type_roundtrip/`), no full suite (no trigger: a private deletion with no test edit); if S3a rides in S2's PR, S2's T3 covers it. S3b T3: a dependency pin and lock change is a full-suite trigger; it diffs against the saved CLI main baseline.

## Pre-mortem

- The target release carries an engine change that moves a CLI golden. Trace it to the engine CHANGELOG line; update the golden with the reason only if the change is intended; else stop.
- The `derived` row-context change in S2 (`_row_cells`) changes a CLI `derived` output over a nullable integer column that was wrong before (no clip, a raised `slice`). The builder greps CLI tests for `derived` with `bounds` or `slice` on integer columns and lists every moved value in the PR with the S2 reason.
- CLI #490 merges with a different file set from the one listed here. Use #490's merged file set; the list in 4.3 is a starting point.
- The release train cuts a release with S1 but not S2. Do not repin for S3 on that release; wait for the release that carries both (F3).
- The node has no Python 3.10 for the certified smoke. Use the node the last repin used (#490's PR notes).

## 6. Files and size

| File | Change | Estimate |
|---|---|---|
| engine `execution/work_order/exact_outputs.py` | delete `Given`, `ExactOutput`; one `_drop_table` helper; drop two `isinstance` tests | +4 / -16 |
| CLI pin locations (4.3), lock files excluded | version and fingerprint | about +30 / -30 |
| CLI lock files (`requirements-dev.lock`, three runtime locks) | generated | not counted |
| `C:tests/e2e/test_type_roundtrip_e2e.py` (new) | AT-S3-1 to AT-S3-5 | +130 |
| `C:CHANGELOG.md`, `C:docs/RECENTLY-SHIPPED.md`, `C:docs/roadmap/groups/mask.md`, `C:docs/ROADMAP.md` | text | +15 |

Public names added: none. Public names removed: none.

Stop rule: S3a above 40 changed lines, or S3b above 250 inserted lines (`git diff --stat`, lock files excluded), stops and reports. Any CLI source change outside the pin locations is a stop (N1).

Build order: (A) S3a after S1 merges (or inside S2, Q1); (B) the engine release with the certified row; (C) S3b after CLI #490 merges: repin, the new e2e file run first on 0.28.8 (red) and then on the target (green), docs, T3.

## 7. Frozen surfaces, docs and test depth

- No public symbol or signature changes in either repo.
- Engine: no contract text change (S1 and S2 already carry the class D paragraphs). No changelog fragment for S3a beyond one internal line, or none if the repo's changelog rule skips internal deletions.
- CLI: one CHANGELOG entry with the pin, the fingerprint and the section 3.1 user-visible lines; RECENTLY-SHIPPED and the roadmap row as in 4.3.
- Test depth: S3a T0 per edit and T1 (section Slices). S3b T0 per edit, T1 (`C:tests/e2e/`, `C:tests/unit/release/`, `C:tests/unit/bench/`, `C:tests/unit/test_pyproject_metadata.py`, `C:tests/unit/test_dev_bootstrap_gates.py`), then T3 on the repin head against the saved CLI main baseline. Run the CLI gates with `--full` (`gates.sh` without it runs a selection only).

## 8. Owner questions

None. For visibility: the CLI starts writing exact integer types for shuffled and non-string-redacted columns, and a chunked run that failed now succeeds. Values derived from those columns change from `0.0` to `0`.

## 9. Open technical questions (recommended answer in each)

1. Where does the `Given` removal land? Recommended: inside S2's PR when S1 has merged before S2 is built (S2 already edits `exact_outputs.py` for `writes_whole_column`, and its T3 covers the file); otherwise as S3a, a separate small engine PR before the release. Either way it lands before the release the CLI pins.
2. Which release? Recommended: the first daily engine release that carries S1, S2 and the `Given` removal (working rule 4). No release cut for S3 alone.
3. CLI #490 is open (repin to 0.28.8). Recommended: S3b waits for #490 to merge and then repins from 0.28.8. If #490 is still open when the target release exists, fold its remaining work into one repin to the target release (rule 4: one cumulative repin) and close #490, with the owner of #490 told in the PR.
4. Should S3b test the sequential and out-of-core routes through the CLI? Recommended: no. The engine S1 and S2 tests cover them; the CLI cells prove that the pin carries the fix, and plain plus `--chunked` are the two routes a CLI user picks.
5. Close the row in S3b? Recommended: yes. S3b is the row's last part; the row moves to CLOSED with all PR numbers. The S1, S2 and S3 engine plan files move to the archive by `documentation.md` in a later engine docs PR, not in S3.

## 10. Follow-ups (outside S3)

- Rev 6 V2-LOG items, unchanged (row plan section 10), plus the S2 follow-ups (S2 plan section 10).
- Platform repin when the platform is unparked (N2).

## 11. Differences from row plan rev 6

- Rev 6 S3 was "CLI repin" only. S3 now also deletes `Given` (S3a), because S2 rev 3 did not use it.
- Rev 6 expected "no CLI code change". Confirmed by the grep in section 1. S3b adds one e2e file so the fix is proven through `decoy run`.
- Rev 6 named the platform repin checklist (compat, fences, FROZEN, `PIN_PREFIX`, Dockerfile `ARG`, catalog). Those locations are the platform's; the platform is parked (N2). The CLI repin moves the CLI's own set (4.3).
