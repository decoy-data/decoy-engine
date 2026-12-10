Status: plan

# G0: the generation boundary corpus (GEN-BOUNDARY-CORPUS)

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN, Proportion), `reuse-first.md`, `proportionality.md`, `testing.md` (Test depth); engine `CODEMAP.md` ("Where Things Go"); catalog `docs/plans/2026-12-10-generate-speed-catalog.md` sections 3, 5, 6, 9, 11 and 12.

Owner: Cam. Author: planner. Date: 2026-12-10. Revision 3, after Codex round 1 (NO-GO on `ceb5b2221`, five findings) and round 2 (NO-GO on `8a7af5ac8`, three findings). Section 15 maps each finding to its fix. Risk: R1 (tests and one dev script, no `src/` change).

Bases. `main` is engine `origin/main` `6e5ff0e81`. `C0` is routing slice C0, branch `feat/routing-c0` at `a2466ab53` (the checker as hardened after its own review), not merged yet. G0 builds on top of C0 and starts only after C0 merges. A path with no prefix is under `src/decoy_engine/`. A citation marked `C0:` was read on the C0 branch at `a2466ab53`. Every other citation was read on `main`.

## 1. User goal

Each later generate speed slice must prove that it changes no output. Today that proof is an argument from reading code, and two reviews found such arguments wrong (catalog section 1). G0 records what generation gives a caller on main, one record per scenario. A later slice then proves sameness by running the shared boundary checker: the records do not change, or they change only inside the budget of that slice.

Guarantee: after G0, a change to any recorded digest, schema, row count, warning code, refusal or route field fails the checker unless the budget of the slice allows that field. A slice that promises to move a scenario off the legacy route fails the checker until the record shows that move. Non-goals: G0 ships no engine change, makes nothing faster, and does not prove sameness for a config that has no scenario.

## 2. What C0 gives and what G0 adds

There is one checker, one comparator and one budget format. G0 copies none of them.

| Part | C0 has it | G0 does |
|---|---|---|
| Checker | `C0: scripts/dev/check_boundary_diff.py` (299 lines). The rules are in `check` (`C0: scripts/dev/check_boundary_diff.py:164`). It reads baselines and policy from git blobs at `--base` and `--head` (`C0: scripts/dev/check_boundary_diff.py:242-244`, `:257-264`) | adds one corpus key and one rule, the required move (section 5) |
| Line format | `Entry`: scenario, field, kind, reason (`C0: scripts/dev/check_boundary_diff.py:36`). A field is a tuple of segments; `"*"` is one segment, a last `"**"` is any rest (`C0: scripts/dev/check_boundary_diff.py:112`). An allowlist entry must equal a budget line (`C0: scripts/dev/check_boundary_diff.py:145-157`) | uses it as it is. Adds no kind. Uses `evidence` only (`C0: tests/unit/execution/boundary/budgets.py:15`) |
| Policy files | `budgets.py` (`BUDGETS`, `C0: tests/unit/execution/boundary/budgets.py:44`) and `allowed_diffs.py` (`SLICE`, `ALLOWED`, `C0: tests/unit/execution/boundary/allowed_diffs.py:11`, `:13`). Plain data that imports nothing. `SLICE` must equal `--slice` (`C0: scripts/dev/check_boundary_diff.py:272`) | adds the same two files for the generation corpus |
| Comparator | `assert_same_result` (`C0: tests/unit/execution/boundary/_compare.py:24`). A mapping is compared as it is (`C0: tests/unit/execution/boundary/_compare.py:20-21`) | calls it with generation records. No change |
| Baseline write switch | `R3_WRITE_BASELINES=1` on a Linux node in the `uv.lock` environment (`C0: tests/unit/execution/boundary/test_boundary_corpus.py:5`, `:33`). Files must be canonical JSON (`C0: scripts/dev/check_boundary_diff.py:137-138`, `:182-183`) | uses the same switch and the same writer form |
| Digest | `ipc_bytes` (`tests/unit/generation/stream/_support.py:49`), sha256 over it written inline (`tests/unit/generation/stream/test_route_digests.py:341`), `_refilled` for a sink read-back (`tests/unit/generation/stream/test_route_digests.py:293`) | moves the one sha256 line into `ipc_digest` beside `ipc_bytes`. Both callers use it. No second digest form |
| Route evidence | the public route block: `on_route` (`generation/_plan_entry.py:229`), `result.route` (`tests/unit/generation/test_gen_stream_s4b_route_block.py:104`), `quality_metrics["generation_route"]` (`tests/unit/generation/test_gen_stream_s4b_route_block.py:47-51`) | records that block where the API gives it. No spy |

The catalog path `scripts/check_boundary_diff.py` is wrong. The real path is `scripts/dev/check_boundary_diff.py`, because root `scripts` is frozen at 26 modules (`tests/sentry/layout/test_package_fanout.py:42`). G0 corrects the three mentions in the catalog.

### 2.1 The generation record

One record per scenario, in a canonical JSON baseline file:

```
"gen_r07_categorical": {
  "tables": {"t": {"rows": {"id": "<sha256>", "c": "<sha256>"},
                   "schema": [["id", "int64", true], ["c", "string", true]],
                   "row_count": 30}},
  "entries": {"generate_tables": {"route": {"route": "resident", "declines": []}},
              "generate_tables_streamed": {"route": {"route": "streamed", "declines": []},
                                           "layouts": [1, 7, 65536]}},
  "warnings": []
}
```

- `tables.<t>.rows.<column>` is the sha256 of the IPC bytes of that one column. The digest is per column so that one column can be compared between two plans that put it on different routes.
- The path `tables.<t>.rows` and `tables.<t>.schema` is the path C0 protects: no table body may change (`C0: scripts/dev/check_boundary_diff.py:208-215`). Generation records get that rule with no edit.
- An entry never holds both `route` and `refusal`. A core entry and a `run_pipeline` entry hold exactly one of them. `route` is the observed public route block. It is recorded only when the API gives it: both core entries on a run that returns, and `run_pipeline`.
- `execute_pinned` returns tables only (`generation/_pinned_execute.py:203-205`). A pinned entry that returns holds neither key. The entry name is the evidence of what ran.
- A refusal holds `stage`, `type` and `code`, and no route. `stage` is `compile` when plan compile raises (for example a pinned fitted reference, `tests/unit/generation/test_pinned_generation.py:366-372`) and `execute` when the entry call raises. A run that raises gives no route: the resident callback runs only after the core returns (`generation/_plan_entry.py:286-297`).
- `warnings` holds warning codes. `reproducible` is a bool, present and false only on a record that is outside the reproducibility guarantee (families 3 and 8). No record holds a cell value, a `repr` of a warning or a message text.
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
| `gen_rNN_*_leg` | the 31 rows that run on the core today | the same column in a plan that also holds a forcing construct: a small `sequence` parent table and one `unique: true`, `sequential` `reference` column to it. That column declines the core (`generation/_admission.py:512-514`) and `reference` is not a held kind (`generation/stream/_column_plan.py:58-70`), so the plan runs on the legacy route. This is the legacy copy of the draw, which GEN-ONE-DRAW needs |
| `gen_pin_rNN_*` | all 48 | pinned column digests for the 22 rows pinned mode runs. A refusal with its stage and code for the 26 rows it refuses |

A `_leg` record uses a narrow projection. It holds only the digest of the target column, at `tables.<t>.rows.<target>`, and the route name of each core entry, at `entries.<entry>.route.route`. It holds no `declines` list, no schema, no row count and no other column. So an admission before step 11 that only changes a decline (for example `condition_on` at GEN-PER-COLUMN-REST) cannot change a `_leg` record.

One rule applies to all 31 `_leg` pairs. A test passes `{"digest": <target digest>}` from each record to `assert_same_result`, with no `must_differ`. The digests are equal, or the pair is in a reviewed list `KNOWN_ROUTE_DIFFERENCES` with a one-line reason. The test never reads a route, so no admission can fail it.

That the `_leg` record ran on the legacy route is a recorded fact, not a test-time assertion: its route name is in the baseline, and only a budgeted slice can change it. The forcing construct stays on the legacy route through catalog steps 2 to 10. Step 7 does not admit it; it admits the referenced `formula` (row 42), which is why that is not the forcing construct. GEN-UNIQUE-STREAM (step 11) admits it. Its budget row and required moves name the 31 `_leg` records (section 7). After step 11 a pair is two core runs with equal digests, which still passes.

### 3.2 Group 2: the cell families of catalog section 3

| # | Family | Scenarios | What it pins | Reuses |
|---|---|---|---|---|
| 1 | sequential unique reference | 1 | the first n parent keys in insertion order (`generation/_unique.py:127-128`) | `ref`, `seq_parent` |
| 2 | random unique reference, unique categorical | 2 sizes each | the CPython `sample` order (`generation/_unique.py:110`, `:129`) | `tests/unit/generation/stream/test_route_digests.py:87` |
| 3 | custom Faker provider with a counter | 1 | its values in row order on one process. The record is marked outside the reproducibility guarantee (`generation/_reproducibility.py:18-21`) | `_providers` (`tests/unit/generation/stream/test_route_digests.py:283`) |
| 4 | the six composites, every field | one per key of `COMPOSITES` (`generation/composite/_factory.py:108`) | the bytes each field takes. The list is derived from the registry, not typed in | composite test builders |
| 5 | pinned `windowed_date` with `now` and `today` | 1 | resolution against the reference date | `tests/unit/generation/test_pinned_generation.py:270` |
| 6 | pinned fitted reference, pinned statistical with no digest | 2 | a `compile` refusal and an `execute` refusal, each with its code | `tests/unit/generation/test_pinned_generation.py:366`, `:421` |
| 7 | parent lookup: a null child key, and a matched parent with a null value | 2 | a null, and the refusal code. The third case, a key with no parent, stays the existing test (`tests/unit/generation/relational/test_routes.py:935`) | `tests/unit/generation/relational/test_routes.py:675`, `:847` |
| 8 | `date_between` on the core, clock free and clock frozen | 2 | free: route, schema and the exclusion mark, with no digest. Frozen: the values in row order | `tests/unit/generation/test_fr0_reproducibility.py:136`, `:159` |
| 9 | lookup with zero rows, lookup with `null_probability: 1` | 2 | the legacy route, the decline codes (`generation/_admission.py:431-434`) and the Arrow `null` type | `tests/unit/generation/stream/test_lookup_stream.py:203` |
| 10 | one held column, an all-held table, a held key read by a child, a statistical column beside a held column | 4 | route, decline codes, schema | S0c fixtures (`tests/unit/generation/stream/test_route_digests.py:135`, `:275`, `:254`, `:256`) |
| 11 | pooled Faker at 10, 10,000, 10,001 and 60,000 rows | 4 | the pool size rule (`generation/_faker_pool.py:114`), the build-order rule (`generation/_faker_pool.py:122`) and the 50,000-row floor (`generation/_faker_pool.py:101`) | `tests/unit/generation/stream/test_batch_invariance.py:19` |
| 12 | `formula` with `references` | 1 | the post-fill pass | `tests/unit/generation/stream/test_route_digests.py:257` |
| 13 | `determinism: fresh` with a fixed entropy root | 1 | the legacy digest under that root. The test patches `os.urandom` as seen by `generators/derivation.py:298` | none exists |
| 14 | declared `output_type`: a passing prefix, then the prefix plus one bad cell | 2 | the digest of the prefix, then an `execute` refusal with the cast code (`generation/kinds/_output_type.py:240`) and no route | `tests/unit/generation/stream/test_route_digests.py:145` |
| 15 | `sequence` at the int64 edge, a masked string constant | 2 | the list path | `tests/unit/generation/stream/test_vector_streams.py:168`, `:210` |
| 16 | size and null edges | see 3.3 | batch edges and null slots | group 1 configs |
| 17 | a generate-only `run_pipeline` job | 1 | see 3.4 | `tests/unit/generation/test_gen_stream_s4b_route_block.py:25` |

Family scenarios are named `gen_h<NN>_<slug>`, one name per scenario. Section 7 uses these names.

### 3.3 Edges

Edges are derived from the group 1 configs. They are not a full cross product.

- Row counts 0 and 1 for every row, at `null_probability` 0.
- `null_probability` 0.5 and 1 for every row, at the base row count of 30. A row that cannot take the option records the refusal. Row 34 is one: a `unique_together` member may not set it (`config/_generate_unique.py:73`).
- Row counts 65,535, 65,536 and 65,537 for the 31 rows that run on the core today. A batch edge exists only there. For a row that declines the core, the tests-only PR that comes before its admitting slice adds these three sizes (catalog section 3: a missing scenario is added on main first).

### 3.4 `run_pipeline`

G0 adds one generate-only `run_pipeline` scenario, `gen_pipeline_generate_only`, in the generation corpus. It is recorded with the generation projection of 2.1: column digests of `result.outputs`, warning codes, and the route block from `quality_metrics["generation_route"]` under `entries.run_pipeline`. It does not use the R3 projection, which writes cell values and `repr(w)` (`C0: tests/unit/execution/_r3_project.py:100`, `:133`). G0 edits no routing scenario and no routing baseline. The mixed job C0 records (`C0: tests/unit/execution/boundary/_scenarios.py:51`) stays the routing program's.

## 4. Files and placement

| File | Where | Why there, and what it sits beside |
|---|---|---|
| `_record.py` (the one projection; about 140 lines) | `tests/unit/generation/boundary/` (new sub-package) | `tests/unit/generation/` holds 53 entries, and the catalog places the corpus in this sub-package. It sits beside `tests/unit/generation/stream/`, whose digest helpers it imports |
| `_rows.py` (group 1 as data; about 350), `_hostile.py` (group 2; about 300), `_edges.py` (about 80) | same | each stays under the 600-line goal (`tests/sentry/test_module_size.py:72`) |
| `budgets.py`, `allowed_diffs.py` | same | plain data in the C0 format, one pair per corpus (section 5) |
| `test_gen_boundary_corpus.py`, `test_gen_boundary_rules.py`, `test_no_cell_value_in_baselines.py` | same | the acceptance tests of section 6. The third is the value sentry |
| `gen_rows_baseline.json`, `gen_hostile_baseline.json`, `gen_edges_baseline.json` | same | names hold `baseline` and not `failure`, as the checker needs (`C0: scripts/dev/check_boundary_diff.py:133-134`, `:253`) |
| edit: `scripts/dev/check_boundary_diff.py` | in place | section 5. `scripts/dev` holds 22 modules on C0, under the cap of 25 (`tests/sentry/layout/test_package_fanout.py:25`). G0 adds no script |
| edit: `tests/unit/test_check_boundary_diff.py` | in place | new cases for section 5. No new module under `tests/unit/` |
| edit: `tests/unit/generation/stream/_support.py`, `test_route_digests.py` | in place | `ipc_digest`, used by `observed` and by `_record.py` |
| edit: `CODEMAP.md`, one row under "Where Things Go", after the C0 row (`C0: CODEMAP.md:326`) | in place | what generation returns for a known job is recorded in `tests/unit/generation/boundary/`. The guard is the checker |
| edit: the catalog, three path mentions | in place | section 2 |

Caps. The module size sentry and the fan-out sentry read `src/decoy_engine` and `scripts` only (`tests/sentry/test_module_size.py:64-68`, `tests/sentry/layout/test_package_fanout.py:49`). The checker grows from 299 to about 345 lines, under the 600-line goal. The physical-seam allowlist covers changed engine units (`tests/sentry/layout/test_scoped_changes.py:1`). G0 changes none, so it adds no row there.

## 5. The checker changes

All changes are in `scripts/dev/check_boundary_diff.py`. About 45 changed lines. No second checker, no second line format.

1. **One corpus key.** The constants `BOUNDARY_DIR`, `R3_FILES`, `BUDGETS_PATH` and `ALLOWED_PATH` (`C0: scripts/dev/check_boundary_diff.py:24-30`) become one table `CORPORA`. It has two rows: `routing` (the execution directory, the two R3 files, its two policy files) and `generation` (the new directory and its two policy files). This table is the one place a corpus is registered.
2. **Files carry their corpus.** `baseline_files` (`C0: scripts/dev/check_boundary_diff.py:247-254`) lists the files of every corpus with the corpus key. Every run still diffs every file of both corpora.
3. **A slice belongs to one corpus.** `load_slice` (`C0: scripts/dev/check_boundary_diff.py:267-274`) reads `BUDGETS` of every corpus from the head blob. The slice id must be in exactly one. It loads `allowed_diffs.py` of that corpus only and keeps the `SLICE` check.
4. **An allowance never crosses a corpus.** In `check`, the lookup of matching entries (`C0: scripts/dev/check_boundary_diff.py:193-197`) runs only for a file of the active corpus. For a file of the other corpus the match list is empty, so any change to an existing record there is `diff-without-entry`. A `"*"` scenario in a routing budget can then never match a `gen_` record, and the reverse. The rules for a deleted scenario, a new scenario beside `src/` and a file that is not canonical stay global.
5. **Budget edits.** The rule "no budget edit beside a `src/` change" (`C0: scripts/dev/check_boundary_diff.py:175-176`) covers the `budgets.py` of every corpus.
6. **Required moves.** A `budgets.py` may hold `REQUIRED_MOVES`: per slice, lines of `(scenario, exact path, old value, new value)`. For the slice under test, the checker reads the value at that path in the base record and in the head record. Both must match the line, or the problem is `required-move-not-shown`. A missing `REQUIRED_MOVES` means none, so the routing corpus needs no edit.

Not changed: `Entry`, `leaves`, `diff_paths`, `matches`, `entries_outside_budget`, the table-body rule and `_compare.py`.

Choke point. `CORPORA` and the corpus test in `check` are the one place the scope is enforced. Guards in `tests/unit/test_check_boundary_diff.py`: a routing allowlist with a `"*"` entry and a changed `gen_` record gives `diff-without-entry`; the same in the other direction. The mutation that must turn both red: drop the corpus test, so every entry matches every file.

A slice of one program cannot change a record of the other. That is on purpose. If a generation slice must change a `run_pipeline` record of the routing corpus, the routing budget gets a reviewed line first.

## 6. Acceptance tests and hostile corpus

Written before the scenarios. Items 1 to 7 answer the list of catalog section 11.

1. Every scenario of the PR's own scope exists and passes on main with no `src/` change. A coverage test derives the expected set: each of the 48 row ids once, each key of `COMPOSITES`, and each admitted kind as `tests/unit/generation/stream/test_route_digests.py:361` does.
2. Each scenario gives one set of column digests at every entry and layout it runs.
3. Seeded change, on a scratch branch: swap two draws in one stream and write the baselines again. With an empty allowlist the checker prints `diff-without-entry` with the scenario name. A second in-memory case gives the digest an `evidence` entry and gets `never-allowed-table-diff`. The two tags come from two cases, because the first skips the second (`C0: scripts/dev/check_boundary_diff.py:201-203`).
4. Seeded change, on a scratch branch: change one decline code. A route field differs and no digest differs.
5. The corpus runs on the Dell and on the Mac. A scenario that differs by CPU is stored in `gen_*_arm64_baseline.json` under the name `<scenario>__arm64`, so no name appears twice. The list goes in the PR report (catalog R19).
6. Hostile corpus: families 1 to 15 and 17 of section 3.2 in G0a, family 16 in G0b.
7. Route evidence is recorded only where it is observed. A core entry or `run_pipeline` entry that returns holds the public route block. A pinned entry that returns holds no route. A refusal holds stage, type and code and no route. A test fails a record whose entry has both keys or, for a core entry, neither. Seeded check: `assert_same_result` with the route name in `must_differ` fails for two mappings with the same route (`C0: tests/unit/execution/boundary/_compare.py:31-32`).
8. The value sentry, `test_no_cell_value_in_baselines.py`. Static part: a per-path schema over every leaf of every baseline file of the generation corpus, of any JSON type. A leaf at a path the schema does not list fails. The schema:

   | Path | Allowed leaf |
   |---|---|
   | `tables.<t>.rows.<column>` | a string of exactly 64 hex characters. `<t>` and `<column>` are names from the scenario's own config |
   | `tables.<t>.schema[i]` | a column name from the config, an Arrow type name from a closed list in the sentry, a bool |
   | `tables.<t>.row_count` | an integer equal to the configured row count. A count path |
   | `entries.<entry>.layouts[i]` | one of the integers 1, 7, 65536. A size path. `<entry>` is one of the four entry names |
   | `entries.<entry>.route.route` | `streamed`, `resident` or `legacy` |
   | `entries.<entry>.route.declines[i]` | exactly the keys `table`, `column`, `code` (`generation/stream/_route_report.py:54-58`). `table` and `column` are names from the config. `code` is a registered route code (`tests/unit/generation/test_gen_stream_s4b_route_block.py:52`) |
   | `entries.<entry>.refusal` | `stage`: `compile` or `execute`. `type`: an exception class name from a closed list. `code`: a registered code |
   | `warnings[i]` | a registered warning code |
   | `reproducible` | the bool false |
   | `tables`, `declines`, `warnings` when empty | the empty container |
   | `entries.execute_pinned` on a run that returns | the empty mapping `{}` |
   | a `gen_rNN_*_leg` record | only `tables.<t>.rows.<target>` (64 hex) and `entries.<entry>.route.route` for the two core entries. Any other path fails, `declines` included |

   No number is allowed anywhere else. Cases: a held-column record with one decline line passes; `gen_pin_r01_sequence`, a pinned record that returns, passes with `{}` at `entries.execute_pinned`; a digest replaced by a number fails; a digest of 63 characters fails; an added key fails. Canary part: a seeded scenario puts a recognizable token in a `constant` cell, in a warning message and in a refusal message, and a recognizable number in a numeric cell. It runs every entry including `run_pipeline` and writes its record with the real writer. Neither the token nor the number is in the JSON text. Mutation that must turn it red: put `to_pydict()` or `repr(w)` in `_record.py`.
9. The S0c tie: for each S0c fixture a scenario reuses, the whole-table digest from the public entry equals the digest in `tests/unit/generation/stream/_main_digests.py:12`. It is checked on the whole table, before any column is selected.
10. Checker cases: a slice id resolves to one corpus and an id in two is refused; the two cross-corpus guards of section 5; a budget edit in either corpus beside `src/` fails; a required move with the wrong base value, with an unchanged head value, and with a changed decline code but `route` still `legacy`, each gives `required-move-not-shown`; every committed required move names one scenario, and the committed record at its path holds its old value or, once the slice has landed, its new value, the same for all lines of one slice; the committed allowlist of each corpus stays inside its budget (as `C0: tests/unit/test_check_boundary_diff.py:282`).
11. `check_boundary_diff.py --base <merge base> --slice G0` passes on the G0 head with an empty generation `ALLOWED`.

## 7. Budget rows for the later GEN rows

G0 commits one row per build step of catalog section 9 in `tests/unit/generation/boundary/budgets.py`. Every line names one scenario and one exact field, because an allowlist entry must equal a budget line. The kind is `evidence` in every line. No line allows a digest, schema, row count, warning or refusal path. A row changes only in a tests-only PR with a plan edit.

Paths: `R` is `("entries", "*", "route", "**")` and `D` is `("entries", "*", "route", "declines", "**")`. A route move is `route.route` from `legacy` to `resident` under `generate_tables` and from `legacy` to `streamed` under `generate_tables_streamed`. A declines move is the `declines` list from its held lines to empty, with `route.route` unchanged.

| Slice id | Budget (`evidence`) and required moves, per scenario |
|---|---|
| `G0`, `GEN-ONE-DRAW`, `GEN-ARROW-HANDOFF-S1`, `-S2`, `-S3`, `GEN-VECTOR-DRAWS-REF`, `-CAT`, `-STAT`, `GEN-ROW-PARALLEL`, `KEYED-ID-NATIVE`, `GEN-COMPOSITE-STREAM` | none |
| `GEN-PER-COLUMN-REST` | `R` and a route move on each of: the `gen_rNN_*` record of rows 11, 19, 23, 24, 25, 29, 30, 31, 34, 37, 38, 40, 42, 45 and 48; both scenarios of family 9 (legacy today, `tests/unit/generation/stream/test_lookup_stream.py:203-206`); `gen_h10_all_held`, `gen_h10_held_key_child` and `gen_h10_stat_beside_held` (legacy today, `tests/unit/generation/stream/test_route_digests.py:275`, `:254`, `:256`); `gen_h12_formula_references` (legacy today, `tests/unit/generation/stream/test_route_digests.py:257`); `gen_h13_fresh`. `D` and a declines move on `gen_r08_*` (catalog section 6.1). `gen_h10_one_held` runs on the core today (`tests/unit/generation/stream/test_route_digests.py:135`) and has no line |
| `GEN-EXPR-ENGINE` | `D` and a declines move on the `gen_rNN_*` record of rows 41, 43, 44, 46 and 47 |
| `GEN-UNIQUE-STREAM` | `D` and a declines move on `gen_r09_*`, `gen_r18_*` and the two unique categorical scenarios of family 2, which are held on the core today (`tests/unit/generation/stream/test_route_digests.py:87-96`, `:135`). `R` and a route move on `gen_r32_*`, `gen_r33_*`, `gen_h01_sequential_unique_reference` and the two random unique reference scenarios of family 2. For each of the 31 `gen_rNN_*_leg` records: the exact path `("entries", "*", "route", "route")` and a route move. A `_leg` record has no `declines` path, so it has no decline line in any row |

The builder writes every line from the committed G0 record, one line per scenario name and entry, never per family. If the record of a scenario listed here for a route move does not hold `legacy`, the line is not written as listed: the builder stops and reports it, and the plan is corrected. Acceptance test 10 checks every old value against the record.

A required move is checked whether or not the allowlist names the field. So a slice whose budget holds an admission cannot pass with unchanged records, and cannot pass by changing a decline code while the route stays `legacy`. The table-body rule keeps the column digests equal across the move.

GEN-PER-COLUMN-REST ships in several slices. Its plan splits this row into one slice id per sub-slice, in a tests-only PR, before its first slice. Each claim then sits with the slice that makes it.

Not budgeted in G0: BEHAVIOR-VERSION and GEN-POOL-WIDEN (gated, new records under a new version), and step 16, which deletes the legacy route. The checker refuses every deleted scenario (`C0: scripts/dev/check_boundary_diff.py:184-185`), so the `_leg` records cannot be retired today. Open question 3 covers both.

## 8. Slices

Size: large. About 1,200 lines of test code in 9 new modules, 3 new baseline files with about 440 records, about 45 changed lines in one script, and 5 small edits. No new public name. No `src/` change.

Two PRs, in order:

| PR | Holds | Acceptance tests | Size |
|---|---|---|---|
| G0a | section 5, `_record.py`, group 1, families 1 to 15 and 17, the budgets and required moves, the value sentry, CODEMAP, the catalog path fix | 1 (for this scope), 2, 3, 4, 6 (first part), 7 to 11 | about 900 lines of code, about 155 records |
| G0b | the edges of 3.3 (family 16), the Mac run and the per-CPU file | 1 and 2 for the edge records, 5, 6 (second part), 8 on the new file, 11 | about 300 lines of code, about 285 records |

GEN-ONE-DRAW may start after G0a. Slices that change batch code (catalog steps 3 to 5) wait for G0b.

Test depth: T0 on the touched files, T1 by impact selection. G0a edits a gate script, so it also rides the next full-suite train. Baselines are written on the Dell in the `uv.lock` environment. The builder reports the wall time of the new package and of its slowest test, on the Dell and on the Mac. T1 must stay within minutes and no test may pass 30 seconds (`testing.md`, Test depth). If a size edge breaks either limit, the 65,535 and 65,536 sizes are kept only for rows with a fast cell, and the 65,537 size stays for all 31.

## 9. Risks and pre-mortem

| Risk | Sign | Answer |
|---|---|---|
| C0 changes again before it merges | the anchors of section 5 move | G0 starts after C0 merges. The builder checks section 5 against the merged checker first |
| Legacy and core copies of a draw differ on main | a `_leg` pair has two digests | Record both, list the pair in `KNOWN_ROUTE_DIFFERENCES`, and report it. Do not pick one |
| The corpus is slow | the package takes minutes | the cut in section 8. Layout 1 only runs on small scenarios |
| A record changes between runs | a scenario fails on a second run on main | the scenario depends on a clock, a registry or process state. Fix the scenario, or record it without a digest as family 8 does |
| The `os.urandom` patch in family 13 reaches other code | another column changes | patch the name in the derivation module only, inside the scenario |
| The corpus misses a case | a golden or the output lock fails later | add the scenario on main first, in a tests-only PR, then redo the proof of that slice |
| A required move names a value main does not have | the first later slice fails on the base value | acceptance test 10 checks every old value against the committed record, per scenario |
| The forcing construct of a `_leg` record changes the bytes of the target column | a `_leg` pair has two digests at G0 | the same answer as the next row: record both and list the pair |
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
| Checker, comparator, line format, policy file form | C0 (section 2) | shared |

## 11. Frozen contracts

- G0 changes no engine contract. Output for the same seed, the `generation_route` block and the `gen_legacy_*` codes are read and recorded, not changed.
- `scripts/faker-determinism/output_lock.json`, the F0 golden and `_main_digests.py` are not edited.
- The record path `tables.<t>.rows` and `tables.<t>.schema` becomes a shared contract between the two corpora. A rename needs both.

## 12. Enumerations

### Exit paths

- A run that returns tables: the record holds digests, and a route where the API gives one.
- A refusal at compile: stage `compile`, type and code, no route (`tests/unit/generation/test_pinned_generation.py:366`).
- A refusal inside an entry: stage `execute`, type and code, no route. Pinned: `generation/_pinned_execute.py:203`. A cast: `generation/kinds/_output_type.py:240`.
- A scenario that cannot be reproduced (clock free, family 8): the record holds route and schema and no digest.

### Routes

- Streamed core: `generation/_plan_entry.py:301`. Resident core: `generation/_plan_entry.py:220`.
- Legacy: chosen at `generation/_streamed.py:339`, run by `generation/_streamed.py:465`.
- Pinned: `generation/_pinned_execute.py:203`. It reports no route.
- `run_pipeline`: `execution/_pipeline.py:117`, recorded in the generation corpus with the generation projection.

### FK shapes

- A child draws a parent key: random, sequential, weighted (rows 26 to 28).
- Unique child keys and a `unique_together` pair (rows 32 to 34, families 1 and 2).
- A parent lookup with a null key and with a matched null value (family 7).
- A held key read by a child (family 10).

### Fields

- Record fields: `tables.<t>.rows.<column>`, `tables.<t>.schema`, `tables.<t>.row_count`, `entries.<entry>.route`, `entries.<entry>.refusal`, `entries.<entry>.layouts`, `warnings`.
- Policy fields: a budget line (scenario, field, kind), an allowlist entry (the same plus a reason), a required move (scenario, path, old value, new value).

### Output surfaces

- The baseline JSON files, read by the checker and by the tests.
- The checker output: rule tags, scenario names and field paths, never a recorded value.

## 13. Class table

| # | Class | Applies | Structure that closes it | Test | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | every generation baseline | one projection, `_record.py`: digests, schemas, codes and names only | the value sentry with its canary (test 8) | put `to_pydict()` or `repr(w)` in the projection |
| 2 | Cleanup on an exit path | sinks and providers a scenario opens | each scenario uses `tmp_path` and the `_providers` context | a provider registered in a scenario is gone after it | drop the unregister call |
| 3 | State machine and concurrency | N/A: no shared state is added; each scenario runs alone in its own directory | N/A: tests only | N/A: tests only | N/A: tests only |
| 4 | Route parity and silent fallback | every record, every admission | the observed route in the record, and required moves in the checker | tests 4, 7 and 10 | change a decline code and leave the route on `legacy` |
| 5 | Referential integrity | families 1, 2, 7, 10 | parent keys recorded in insertion order by digest | the reference scenarios | sort the parent keys in a scratch branch |
| 6 | Untrusted producer | N/A: the checker reads only blobs of the named commits, as on C0 | N/A: no new parser | N/A: no new parser | N/A: no new parser |
| 7 | Check then use on a path (TOCTOU) | N/A: no path check is added; scenarios write under `tmp_path` | N/A: tests only | N/A: tests only | N/A: tests only |
| 8 | Weak tests and overclaimed evidence | every scenario | no route is recorded that the API did not give; a claimed admission must be shown | tests 3, 7 and 10 | record a fixed route name for a refusal |
| 9 | Behavior-preserving refactor drift | the checker edit | the C0 checker cases still pass, plus the corpus guards | `tests/unit/test_check_boundary_diff.py` | drop the corpus test in `check` |
| 10 | Frozen contract drift | the shared record path | section 11 | the in-memory `never-allowed-table-diff` case of test 3 | rename `rows` in the generation record |

## 14. Open questions

| # | Question | Recommended answer |
|---|---|---|
| 1 | Fold `_main_digests.py` into the corpus and delete it? | Not in G0. Moving tests is a full-suite trigger. Keep both and tie them by test 9. Decide in the structure review |
| 2 | How does a gated slice add records for a new behavior version, when the checker refuses a new scenario beside `src/` (`C0: scripts/dev/check_boundary_diff.py:186-189`)? | Record them in a tests-only PR right after the gated slice merges. Decide in the BEHAVIOR-VERSION plan. Nothing before 1.0 needs it |
| 3 | How are the `_leg` records retired when step 16 deletes the legacy route? | A reviewed `retire` line in the budget, added by the plan of step 16. Not designed here; step 16 is conditional and last |
| 4 | Catalog R9 says a zero-row lookup and `null_probability: 1` keep the legacy route. Catalog section 9 counts row 11 as leaving it at step 7. Which holds? | G0 records the legacy digest and the `null` type either way. The GEN-PER-COLUMN-REST plan decides. If R9 holds, row 11 and family 9 leave its budget row and its required moves |

## 15. Review round 1: findings and fixes

| Finding (Codex, on `ceb5b2221`) | Fix |
|---|---|
| A routing allowance can cover a generation record | one corpus key in the checker; an allowance applies only to files of its own corpus (section 5, items 1 to 4; test 10) |
| The pipeline record saves generated cells | the scenario moved to the generation corpus and uses the generation projection (3.4); the value sentry with a seeded canary (test 8) |
| A refusal cannot supply an observed route | `route` only where observed; a refusal holds stage, type and code; a pinned run holds no route (2.1; test 7) |
| A slice can pass while a promised admission stays on legacy | `REQUIRED_MOVES`, checked by the checker for the old and new `route.route` (section 5, item 6; section 7; test 10) |
| Row 8's budget is on the wrong slice | moved to `GEN-PER-COLUMN-REST` (section 7) |

Also taken from the review's logged items: one `ipc_digest` helper, the S0c tie on the whole table, `_leg` pairs compared on the target-column digest, separate cases for the two checker tags, per-PR acceptance sets, the row 34 edge refusal, and distinct names for per-CPU records.

Round 2, on `8a7af5ac8`:

| Finding | Fix |
|---|---|
| Required moves start from the wrong route | moves are per scenario; families 10 and 2 list only the scenarios that move, each with the route its fixture has on main; test 10 checks each old value against the record (section 7) |
| `_leg` pairs fail once referenced formulas are admitted | the forcing construct is a unique sequential reference, which stays on the legacy route until step 11; every pair is compared on the target-column digest only, with no `must_differ`; GEN-UNIQUE-STREAM carries the `_leg` moves (3.1, section 7) |
| The value sentry rejects valid declines and misses numbers | a per-path schema over all leaves; numbers only at `row_count` and `layouts`; declines allow `table`, `column` and a registered `code`; an unlisted path fails; the canary also seeds a number (test 8) |
