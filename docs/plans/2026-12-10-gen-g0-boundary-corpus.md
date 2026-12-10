Status: plan

# G0: the generation boundary corpus (GEN-BOUNDARY-CORPUS)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion), `reuse-first.md`, `proportionality.md`, `testing.md` (Test depth); engine `CODEMAP.md` ("Where Things Go"); catalog `docs/plans/2026-12-10-generate-speed-catalog.md` sections 3, 5, 9, 11 and 12.

Owner: Cam. Author: planner. Date: 2026-12-10. Risk: R1 (tests and one dev script, no `src/` change).

Bases. `main` is engine `origin/main` `6e5ff0e81`. `C0` is routing slice C0, branch `feat/routing-c0` at `a1b977c4b`, not merged yet. G0 builds on top of C0 and starts only after C0 merges. A path with no prefix is under `src/decoy_engine/`. A citation marked `C0:` was read on the C0 branch. Every other citation was read on `main`.

## 1. User goal

Each later generate speed slice must prove that it changes no output. Today that proof is an argument from reading code, and two reviews found such arguments wrong (catalog section 1). G0 records what generation gives a caller on main, one record per scenario. A later slice then proves sameness by running the shared boundary checker: the records do not change, or they change only inside the budget of that slice.

Guarantee: after G0, a change to any recorded digest, schema, row count, warning code, error code or route field fails the checker unless the budget of the slice allows that field. Non-goals: G0 ships no engine change, makes nothing faster, and does not prove sameness for a config that has no scenario.

## 2. What C0 gives and what G0 adds

There is one checker, one comparator and one budget format. G0 copies none of them.

| Part | C0 has it | G0 does |
|---|---|---|
| Checker | `C0: scripts/dev/check_boundary_diff.py` (190 lines). The rules are in `check` (`C0: scripts/dev/check_boundary_diff.py:75`) | registers a second baseline directory and a second pair of data files (section 5). No rule changes |
| Comparator | `assert_same_result` (`C0: tests/unit/execution/boundary/_compare.py:23`). A mapping is compared as it is (`C0: tests/unit/execution/boundary/_compare.py:19`) | calls it with generation records. No change |
| Budget format | `Entry` and the four kinds `evidence`, `lane`, `order`, `rebaseline` (`C0: tests/unit/execution/boundary/budgets.py:16`, `:19`) | imports `Entry`. Uses the kind `evidence` only. Adds no kind |
| Baseline write switch | `R3_WRITE_BASELINES=1` on a Linux node in the `uv.lock` environment (`C0: tests/unit/execution/boundary/test_boundary_corpus.py:3`, `:33`) | uses the same switch and the same rule |
| Digest | `ipc_bytes` plus sha256 (`tests/unit/generation/stream/_support.py:49`, `tests/unit/generation/stream/test_route_digests.py:341`) and `_refilled` for a table read back from a sink (`tests/unit/generation/stream/test_route_digests.py:293`) | imports both. Adds no digest function |
| Route evidence | the public route block: `on_route` (`generation/_plan_entry.py:229`), `result.route` (`tests/unit/generation/test_gen_stream_s4b_route_block.py:104`), `GenerationRoute.as_block` (`generation/stream/_route_report.py:54`) | records that block. No spy |

The catalog path `scripts/check_boundary_diff.py` is wrong. The real path is `scripts/dev/check_boundary_diff.py`, because root `scripts` is frozen at 26 modules (`tests/sentry/layout/test_package_fanout.py:42`). G0 corrects the three mentions in the catalog.

### 2.1 The generation record

One record per scenario, in a JSON baseline file:

```
"gen_r07_categorical": {
  "tables": {"t": {"rows": {"id": "<sha256>", "c": "<sha256>"},
                   "schema": [["id", "int64", true], ["c", "string", true]],
                   "row_count": 30}},
  "entries": {"generate_tables": {"route": {"route": "resident", "declines": []}},
              "generate_tables_streamed": {"route": {"route": "streamed", "declines": []},
                                           "layouts": [1, 7, 65536]}},
  "warnings": [],
  "error": null
}
```

- `tables.<t>.rows.<column>` is the sha256 of the IPC bytes of that one column. The digest is per column so that a column can be compared between two plans that put it on different routes.
- The keys `tables.<t>.rows` and `tables.<t>.schema` are the same keys C0 uses. So the C0 rule that no table body may change (`C0: scripts/dev/check_boundary_diff.py:30`, `:113`) covers generation records with no edit.
- `entries.<entry>.route` is the public route block. `execute_pinned` returns tables only (`generation/_pinned_execute.py:203-205`), so a pinned record holds the fixed route name `pinned`.
- `warnings` holds warning codes. `error` holds the exception type and its code, or null. No record holds a cell value or a message text.
- A scenario runs every entry and layout it lists. The test asserts that all of them give the same column digests. The record stores the digests once.

## 3. Scenarios

Each scenario builds its config from an existing builder where one exists: `cfg`, `table`, `seq_parent`, `ref` (`tests/unit/generation/unique/_gu_e2_support.py:19`, `:31`, `:64`, `:68`), `plan_of` (`tests/unit/generation/relational/_support.py:71`), the declared-type fixtures (`tests/unit/generation/test_declared_types_routes.py:56`), the lookup cases (`tests/unit/generation/stream/test_lookup_stream.py:40`) and the S0c fixtures (`tests/unit/generation/stream/test_route_digests.py:138`, `:205`).

Entries: `generate_tables` (`generation/_plan_entry.py:220`), `generate_tables_streamed` with a bounded sink (`generation/_plan_entry.py:301`, `:306`), `execute_pinned` (`generation/_pinned_execute.py:203`), and `run_pipeline` (`execution/_pipeline.py:117`).

Batch layouts 1, 7 and 65,536 apply to `generate_tables_streamed` only. It is the one public entry that takes `batch_rows` (`generation/_plan_entry.py:308`). The default is 65,536 (`generation/_streamed.py:85`). Layout 1 runs only on scenarios of 100 rows or fewer.

### 3.1 Group 1: one scenario per catalog row

The 48 rows of catalog section 2. Names are `gen_r<NN>_<slug>`. Each row gives up to three records:

| Record | Rows | What it pins |
|---|---|---|
| `gen_rNN_*` | all 48 | column digests, schema, row count, warnings, and the route block of both core entries. A row that declines the core records `legacy` and its decline codes |
| `gen_rNN_*_leg` | the 31 rows that run on the core today | the same column beside one `formula` column with `references`, which sends the plan to the legacy route (`tests/unit/generation/stream/test_route_digests.py:257-273`). This is the legacy copy of the draw, which GEN-ONE-DRAW needs |
| `gen_pin_rNN_*` | all 48 | pinned output for the 22 rows pinned mode runs. The refusal type and code for the 26 rows it refuses |

For each `_leg` pair, a test compares the column digest of the two records. They are equal, or the pair is in a reviewed list `KNOWN_ROUTE_DIFFERENCES` with a one-line reason. The comparison uses `assert_same_result` with the route field in `must_differ`.

### 3.2 Group 2: the cell families of catalog section 3

| # | Family | Scenarios | What it pins | Reuses |
|---|---|---|---|---|
| 1 | sequential unique reference | 1 | the first n parent keys in insertion order (`generation/_unique.py:127-128`) | `ref`, `seq_parent` |
| 2 | random unique reference, unique categorical | 2 sizes each | the CPython `sample` order (`generation/_unique.py:110`, `:129`) | `tests/unit/generation/stream/test_route_digests.py:87` |
| 3 | custom Faker provider with a counter | 1 | its values in row order on one process. The record is marked outside the reproducibility guarantee (`generation/_reproducibility.py:18-21`) | `_providers` (`tests/unit/generation/stream/test_route_digests.py:283`) |
| 4 | the six composites, every field | one per key of `COMPOSITES` (`generation/composite/_factory.py:108`) | the bytes each field takes. The list is derived from the registry, not typed in | composite test builders |
| 5 | pinned `windowed_date` with `now` and `today` | 1 | resolution against the reference date | `tests/unit/generation/test_pinned_generation.py:270` |
| 6 | pinned fitted reference, pinned statistical with no digest | 2 | the refusal type and code | `tests/unit/generation/test_pinned_generation.py:366`, `:421` |
| 7 | parent lookup: a null child key, and a matched parent with a null value | 2 | a null, and the refusal code. The third case, a key with no parent, stays the existing test (`tests/unit/generation/relational/test_routes.py:935`) | `tests/unit/generation/relational/test_routes.py:675`, `:847` |
| 8 | `date_between` on the core, clock free and clock frozen | 2 | free: route, schema and the exclusion mark, with no digest. Frozen: the values in row order | `tests/unit/generation/test_fr0_reproducibility.py:136`, `:159` |
| 9 | lookup with zero rows, lookup with `null_probability: 1` | 2 | the legacy route, the decline codes (`generation/_admission.py:431-434`) and the Arrow `null` type | `tests/unit/generation/stream/test_lookup_stream.py:203` |
| 10 | one held column, an all-held table, a held key read by a child, a statistical column beside a held column | 4 | route, decline codes, schema | S0c fixtures (`tests/unit/generation/stream/test_route_digests.py:135`, `:275`, `:254`, `:256`) |
| 11 | pooled Faker at 10, 10,000, 10,001 and 60,000 rows | 4 | the pool size rule (`generation/_faker_pool.py:114`), the build-order rule (`generation/_faker_pool.py:122`) and the 50,000-row floor (`generation/_faker_pool.py:101`) | `tests/unit/generation/stream/test_batch_invariance.py:19` |
| 12 | `formula` with `references` | 1 | the post-fill pass | `tests/unit/generation/stream/test_route_digests.py:257` |
| 13 | `determinism: fresh` with a fixed entropy root | 1 | the legacy digest under that root. The test patches `os.urandom` as seen by `generators/derivation.py:298` | none exists |
| 14 | declared `output_type`: a passing prefix, then the prefix plus one bad cell | 2 | the digest of the prefix, then the refusal code (`generation/kinds/_output_type.py:240`) | `tests/unit/generation/stream/test_route_digests.py:145` |
| 15 | `sequence` at the int64 edge, a masked string constant | 2 | the list path | `tests/unit/generation/stream/test_vector_streams.py:168`, `:210` |
| 16 | size and null edges | see 3.3 | batch edges and null slots | group 1 configs |

### 3.3 Edges

Edges are derived from the group 1 configs. They are not a full cross product.

- Row counts 0 and 1 for every row, at `null_probability` 0.
- `null_probability` 0.5 and 1 for every row, at the base row count of 30.
- Row counts 65,535, 65,536 and 65,537 for the 31 rows that run on the core today. A batch edge exists only there. For a row that declines the core, the tests-only PR that comes before its admitting slice adds these three sizes (catalog section 3: a missing scenario is added on main first).

### 3.4 `run_pipeline`

C0 already records a mixed job (`C0: tests/unit/execution/boundary/_scenarios.py:49`). The R3 baseline already records a generate and mask job (`tests/unit/execution/_r3_scenarios.py:314`). G0 adds one scenario, a generate-only job, to the C0 list `BOUNDARY_SUCCESS` (`C0: tests/unit/execution/boundary/_scenarios.py:76`) with its witness. It is a `run_pipeline` record, so it goes with the other `run_pipeline` records.

## 4. Files and placement

| File | Where | Why there, and what it sits beside |
|---|---|---|
| `_record.py` (build one record; about 120 lines) | `tests/unit/generation/boundary/` (new sub-package) | `tests/unit/generation/` holds 53 entries, and the catalog places the corpus in this sub-package. It sits beside `tests/unit/generation/stream/`, whose digest helpers it imports |
| `_rows.py` (group 1 as data; about 350), `_hostile.py` (group 2; about 300), `_edges.py` (about 80) | same | each stays under the 600-line goal (`tests/sentry/test_module_size.py:72`) |
| `budgets.py`, `allowed_diffs.py` | same | data files in the C0 format, one pair per corpus (section 5) |
| `test_gen_boundary_corpus.py`, `test_gen_boundary_rules.py` | same | the acceptance tests of section 6 |
| `gen_rows_baseline.json`, `gen_hostile_baseline.json`, `gen_edges_baseline.json` | same | names hold `baseline` and not `failure`, as the checker needs (`C0: scripts/dev/check_boundary_diff.py:67`, `:149`) |
| edit: `scripts/dev/check_boundary_diff.py` | in place | section 5. `scripts/dev` holds 22 modules on C0, under the cap of 25 (`tests/sentry/layout/test_package_fanout.py:25`). G0 adds no script |
| edit: `tests/unit/test_check_boundary_diff.py` | in place | new cases for section 5. No new module under `tests/unit/` |
| edit: `tests/unit/execution/boundary/_scenarios.py` and `boundary_success_baseline.json` | in place | the generate-only scenario of 3.4 |
| edit: `CODEMAP.md`, one row under "Where Things Go" (`CODEMAP.md:271`) | in place | a change to what generation returns is recorded in `tests/unit/generation/boundary/`. The guard is the checker. The map does not place this directory today, so this row is a map change |
| edit: the catalog, three path mentions | in place | section 2 |

Caps. The module size sentry and the fan-out sentry read `src/decoy_engine` and `scripts` only (`tests/sentry/test_module_size.py:64-68`, `tests/sentry/layout/test_package_fanout.py:49`). Test modules still follow the 600-line goal here. The physical-seam allowlist covers changed engine units (`tests/sentry/layout/test_scoped_changes.py:1`). G0 changes none, so it adds no row there.

## 5. The checker changes

All changes are in `scripts/dev/check_boundary_diff.py`. About 20 changed lines. The file stays near 200 lines.

1. `BOUNDARY_DIR` (`C0: scripts/dev/check_boundary_diff.py:24`) becomes a tuple of corpus packages: `tests/unit/execution/boundary` and `tests/unit/generation/boundary`.
2. `baseline_files` (`C0: scripts/dev/check_boundary_diff.py:147-151`) lists the baseline files of every corpus directory. Every run diffs every file of both corpora.
3. `_slice_entries` (`C0: scripts/dev/check_boundary_diff.py:160-166`) finds the corpus whose `budgets.BUDGETS` holds the slice id. It loads `ALLOWED` and the budget from that corpus. A slice id in both maps is an error.
4. `BUDGETS_PATH` (`C0: scripts/dev/check_boundary_diff.py:29`) becomes the budget file of every corpus. The rule "no budget edit beside a `src/` change" (`C0: scripts/dev/check_boundary_diff.py:86-87`) then covers both.

Not changed: `check`, `flatten`, `diff_paths`, `matches`, `Entry`, `KINDS` and `_compare.py`.

Choke point. The tuple of corpus packages is the one place a corpus is registered. The guard is a case in `tests/unit/test_check_boundary_diff.py` that expects both directories. The mutation that must turn it red: drop the generation directory from the tuple.

Why one pair of data files per corpus. Each slice replaces the full `ALLOWED` list (`C0: tests/unit/execution/boundary/allowed_diffs.py:12`). The checker fails on an entry with no diff (`C0: scripts/dev/check_boundary_diff.py:119-121`). With one shared list, the entries a routing slice left on main would fail the next generation slice, and the reverse. The format, the rules and the tool stay single.

Scenario names are matched across all files by name only (`C0: scripts/dev/check_boundary_diff.py:97-103`). Every generation scenario name starts with `gen_`. A test asserts that no name appears in two baseline files.

## 6. Acceptance tests and hostile corpus

Written before the scenarios. Items 1 to 7 are the list of catalog section 11.

1. Every scenario of section 3 exists and passes on main with no `src/` change. A coverage test derives the expected set: each of the 48 row ids once, each key of `COMPOSITES`, and each admitted kind as `tests/unit/generation/stream/test_route_digests.py:361` does.
2. Each scenario gives one set of column digests at every entry and layout it runs.
3. Seeded change, on a scratch branch: swap two draws in one stream and write the baselines again. The checker prints `diff-without-entry` and `never-allowed-table-diff` with the scenario name. The output goes in the PR report.
4. Seeded change, on a scratch branch: change one decline code. A route field differs and no digest differs. An in-memory case in `tests/unit/test_check_boundary_diff.py` shows the same on a generation record: a changed `entries.*.route.declines` path passes under an `evidence` entry, and a changed `tables.t.rows.c` fails.
5. The corpus runs on the Dell and on the Mac. A scenario that differs by CPU is stored in `gen_*_arm64_baseline.json`, which holds only those scenarios, and is listed in the PR report (catalog R19).
6. Hostile corpus: the 16 families of section 3.2.
7. Every record holds a route for each entry. Seeded check: `assert_same_result` with the route in `must_differ` fails for two records with the same route (`C0: tests/unit/execution/boundary/_compare.py:30-31`).
8. No record holds a value: every `rows` leaf is 64 hex characters, and every warning and error entry is a registered code.
9. The S0c tie: for each S0c fixture a scenario reuses, the table digest from the public entry equals the digest in `tests/unit/generation/stream/_main_digests.py:12`. This proves one digest form and that the public entries give the bytes `run_generation` gives.
10. Checker cases: slice `G0` loads the generation lists and slice `C0` the execution lists; a slice id in both maps is refused; a budget edit in either corpus beside a `src/` change fails; the committed `ALLOWED` of each corpus stays inside its budget (as `C0: tests/unit/test_check_boundary_diff.py:164`).
11. `check_boundary_diff.py --base <merge base> --slice G0` passes on the G0 head with an empty generation `ALLOWED`.

## 7. Budget rows for the later GEN rows

G0 commits one row per build step of catalog section 9 in `tests/unit/generation/boundary/budgets.py`. The kind is `evidence` in every row. No row allows a digest, schema, row count, warning or error path. A row changes only in a tests-only PR with a plan edit.

| Slice id | Budget |
|---|---|
| `G0` | none |
| `GEN-ONE-DRAW` | none |
| `GEN-ARROW-HANDOFF-S1`, `GEN-ARROW-HANDOFF-S2`, `GEN-ARROW-HANDOFF-S3` | none |
| `GEN-VECTOR-DRAWS-REF`, `GEN-VECTOR-DRAWS-CAT`, `GEN-VECTOR-DRAWS-STAT` | none |
| `GEN-ROW-PARALLEL` | none |
| `GEN-PER-COLUMN-REST` | `entries.*.route*` on the records of rows 11, 19, 23, 24, 25, 29, 30, 31, 34, 37, 38, 40, 42, 45 and 48, and on families 9, 10, 12 and 13. These are the rows that leave the legacy route at step 7 |
| `KEYED-ID-NATIVE` | none |
| `GEN-EXPR-ENGINE` | `entries.*.route.declines*` on rows 8, 41, 43, 44, 46 and 47 (a held column stops being listed) |
| `GEN-UNIQUE-STREAM` | `entries.*.route*` on rows 9, 18, 32 and 33 and on families 1 and 2 |
| `GEN-COMPOSITE-STREAM` | none |

Not budgeted in G0: BEHAVIOR-VERSION and GEN-POOL-WIDEN (gated, new records under a new version), and step 16, which deletes the legacy route. Step 16 must first retire the `_leg` records in a tests-only PR, because the checker refuses a deleted scenario (`C0: scripts/dev/check_boundary_diff.py:91-92`).

The entry-with-no-diff rule gives the proof the catalog asks for. A slice that claims to admit a row must show that row's route field change while its digests stay equal.

## 8. Slices

Size: large. About 1,100 lines of test code in 8 new modules, 3 new baseline files with about 440 records, about 20 changed lines in one script, and 5 small edits. No new public name. No `src/` change.

Two PRs, in order:

| PR | Holds | Size |
|---|---|---|
| G0a | section 5, `_record.py`, groups 1 and 2, the budgets, the generate-only pipeline scenario, CODEMAP, the catalog path fix, acceptance tests 1 to 4 and 6 to 11 | about 800 lines of code, about 155 records |
| G0b | the edges of 3.3, the Mac run and the per-CPU file (test 5) | about 300 lines of code, about 285 records |

GEN-ONE-DRAW may start after G0a. Slices that change batch code (catalog steps 3 to 5) wait for G0b.

Test depth: T0 on the touched files, T1 by impact selection. G0a edits a gate script, so it also rides the next full-suite train. Baselines are written on the Dell in the `uv.lock` environment. The builder reports the wall time of the new package and of its slowest test. T1 must stay within minutes and no test may pass 30 seconds (`testing.md`, Test depth). If a size edge breaks either limit, the 65,535 and 65,536 sizes are kept only for rows with a fast cell, and the 65,537 size stays for all 31.

## 9. Risks and pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| C0 changes before it merges | the anchors of section 5 move | G0 starts after C0 merges. The builder checks section 5 against the merged checker first |
| Legacy and core copies of a draw differ on main | a `_leg` pair has two digests | Record both, list the pair in `KNOWN_ROUTE_DIFFERENCES`, and report it. Do not pick one |
| The corpus is slow | the package takes minutes | the cut in section 8. Layout 1 only runs on small scenarios |
| A record changes between runs | a scenario fails on a second run on main | the scenario depends on a clock, a registry or process state. Fix the scenario, or record it without a digest as family 8 does |
| The `os.urandom` patch in family 13 reaches other code | another column changes | patch the name in the derivation module only, inside the scenario |
| The corpus misses a case | a golden or the output lock fails later | add the scenario on main first, in a tests-only PR, then redo the proof of that slice |
| A gated slice cannot add its new-version records | the checker refuses a new scenario beside a `src/` change (`C0: scripts/dev/check_boundary_diff.py:93-96`), but the catalog asks for them in the same slice | open question 3 |
| CPU differences | a Mac digest differs | the per-CPU file of test 5. A new difference in a later slice blocks it |

## 10. Reuse inventory

| Need | What exists | G0 use |
|---|---|---|
| Recorded generation digests | S0c: `tests/unit/generation/stream/_main_digests.py:10`, `:12` and its fixtures | kept as it is. Reused by config and tied by test 9. Not copied |
| Vector stream digests | `tests/unit/generation/stream/_vector_golden.py:8` | kept. Family 15 reuses its configs |
| Route independence over batch layouts | `tests/parity/test_phase_f_fr0_route_independence.py:1-9` (Hypothesis layouts) | kept. G0 fixes three layouts and records the result |
| The F0 golden and its re-freeze gate | `tests/parity/_fr0_refreeze.py:1-11` | kept. Not regenerated |
| CLI generate golden | `tests/unit/_gen_cli_golden.py:1-9` | kept |
| Faker output lock | `tests/sentry/dependencies/test_faker_output_lock.py:1-10`, composites at `tests/sentry/dependencies/test_faker_output_lock_route.py:73` | kept. It locks provider output per locale. G0 locks what a generate job returns |
| Checker, comparator, budget format | C0 (section 2) | shared |

## 11. Frozen contracts

- G0 changes no engine contract. Output for the same seed, the `generation_route` block and the `gen_legacy_*` codes are read and recorded, not changed.
- `scripts/faker-determinism/output_lock.json`, the F0 golden and `_main_digests.py` are not edited.
- The C0 record keys `tables.<t>.rows` and `tables.<t>.schema` become a shared contract between the two corpora. A rename needs both.

## 12. Enumerations

### Exit paths

- A run that returns tables: the record holds digests and `error: null`.
- A run that refuses: the record holds the exception type and code. Pinned refusals come from `execute_pinned` (`generation/_pinned_execute.py:203`). A cast refusal comes from `generation/kinds/_output_type.py:240`.
- A scenario that cannot be reproduced (clock free, family 8): the record holds route and schema and no digest.

### Routes

- Streamed core: `generation/_plan_entry.py:301`. Resident core: `generation/_plan_entry.py:220`.
- Legacy: chosen at `generation/_streamed.py:339`, run by `generation/_streamed.py:465`.
- Pinned: `generation/_pinned_execute.py:203`.
- `run_pipeline`: `execution/_pipeline.py:117`, recorded in the execution corpus.

### FK shapes

- A child draws a parent key: random, sequential, weighted (rows 26 to 28).
- Unique child keys and a `unique_together` pair (rows 32 to 34, families 1 and 2).
- A parent lookup with a null key and with a matched null value (family 7).
- A held key read by a child (family 10).

### Fields

- Record fields: `tables.<t>.rows.<column>`, `tables.<t>.schema`, `tables.<t>.row_count`, `entries.<entry>.route`, `entries.<entry>.layouts`, `warnings`, `error`.
- Budget fields: scenario pattern, field pattern, kind, reason (`C0: tests/unit/execution/boundary/budgets.py:19`).

### Output surfaces

- The baseline JSON files, read by the checker and by the tests.
- The checker output: rule tags, scenario names and field paths, never a recorded value.

## 13. Class table

| # | Class | Applies | Structure that closes it | Test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | the records | digests, schemas, codes and names only | acceptance test 8 | write one cell value into a record |
| 2 | Cleanup on an exit path | sinks and providers a scenario opens | each scenario uses `tmp_path` and the `_providers` context | a provider registered in a scenario is gone after it | drop the unregister call |
| 3 | State machine and concurrency | N/A: no shared state is added; each scenario runs alone in its own directory | N/A: tests only | N/A: tests only | N/A: tests only |
| 4 | Route parity and silent fallback | every record | the route block is part of every record | acceptance tests 4 and 7 | change one decline code |
| 5 | Referential integrity | families 1, 2, 7, 10 | parent keys recorded in insertion order by digest | the reference scenarios | sort the parent keys in a scratch branch |
| 6 | Untrusted producer | N/A: the checker parses only baseline files from the repository, as on C0 | N/A: no new parser | N/A: no new parser | N/A: no new parser |
| 7 | Check then use on a path (TOCTOU) | N/A: no path check is added; scenarios write under `tmp_path` | N/A: tests only | N/A: tests only | N/A: tests only |
| 8 | Weak tests and overclaimed evidence | every scenario | every scenario records its route, so a record of the wrong route cannot pass | acceptance tests 1, 3 and 7 | make a core scenario fall to legacy |
| 9 | Behavior-preserving refactor drift | the checker edit | the C0 checker cases still pass, plus test 10 | `tests/unit/test_check_boundary_diff.py` | drop one corpus directory from the tuple |
| 10 | Frozen contract drift | the shared record keys | section 11 | acceptance test 4, second part | rename `rows` in the generation record |

## 14. Open questions

| # | Question | Recommended answer |
|---|---|---|
| 1 | One `budgets.py` and `allowed_diffs.py` for both programs, or one pair per corpus? | One pair per corpus, read by the one checker (section 5). A shared `ALLOWED` list makes each program fail on the entries the other left |
| 2 | Fold `_main_digests.py` into the corpus and delete it? | Not in G0. Moving tests is a full-suite trigger. Keep both and tie them by test 9. Decide in the structure review |
| 3 | How does a gated slice add records for a new behavior version, when the checker refuses a new scenario beside `src/`? | Record them in a tests-only PR right after the gated slice merges. Decide in the BEHAVIOR-VERSION plan. Nothing before 1.0 needs it |
| 4 | Catalog R9 says a zero-row lookup and `null_probability: 1` keep the legacy route. Catalog section 9 counts row 11 as leaving it at step 7. Which holds? | G0 records the legacy digest and the `null` type either way. The GEN-PER-COLUMN-REST plan decides. If R9 holds, row 11 leaves the budget row |
| 5 | Split G0 into G0a and G0b? | Yes. G0a unblocks GEN-ONE-DRAW before the edge records are done |
