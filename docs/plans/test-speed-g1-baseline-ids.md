# TEST-SPEED: every companion-gated test has a runner (G1), and the baseline diff reads test ids

Status: plan
Date: 2026-11-28 (rev 2: Dennis round 1, 7 HIGH fixed, 3 V2-LOG notes taken)
Author: Opus planner
Roadmap row: TEST-SPEED (slices `TEST-SPEED--G1-rule`, `TEST-SPEED--baseline-ids`, and the held
slice `TEST-SPEED--G1-cover`)
Repo: decoy-engine only. One deploy step in `~/bin/decoy-vm-t3` on the devbox (not in a repo).
Risk: R2 for both build slices. The slice records say R1, but both change the gate verdict
(`gates.sh` exit rules and `_gates_report.py`), and a fail-open bug there lets a regression merge.
FRAME puts "CI, gate or runtime machinery" at R2. `G1-cover` is R1 (one workflow job).
Rules consulted: dev-rules README.md (routing), 00-universal.md, risk-and-exceptions.md,
development-loop.md (PLAN), testing.md (Test depth, escalation triggers, baseline rule),
cross-cutting-concerns.md (choke point, guard test, ratchet allowlist); orchestrator-loop.md
"Review scope and round cap" and "Plan and slice sizing"; engine CODEMAP rows "Dev tooling",
"CI lane registries", "Sentry test".
Anchors: vault `testing/TEST-REDUCTION-REPORT-2026-11-28.md` (G1); review
`docs/handoffs/2026-11-28-testing-setup-review.md` on CLI branch `claude/lucid-wozniak-a7ej7e`
(item 7, answer 6); vault `handoffs/2026-11-28-testing-review-answers.md`.
Siblings, not overlapped: `docs/plans/test-speed-threads-serial-lock.md` (branch
`plan/test-speed`) and `docs/plans/test-speed-e1-e2.md` (branch `plan/test-speed-e1-e2`).

## Is the gap real? Yes

Checked on origin/main `ecb01f046` and the Dell junit of 2026-11-27
(`dell-wsl:/tmp/gates.87GM32/branch-tests.xml`, 62,771 cases, companion absent).

1. Companion-present runs exist only in `.github/workflows/native-companion.yml`, in the jobs that
   use `./.github/actions/companion-env`:
   - `core-companion-present` (PR, push to main, nightly): whole `tests/native`,
     `tests/parity/native`, `tests/parity/*native*.py`, a few named files in `tests/unit/execution`
     and `tests/parity`, and 9 named `tests/physical` files.
   - `core-companion-wide` (push to main, nightly): whole `tests/parity` and
     `tests/unit/execution`.
2. No other lane has the companion. `ci.yml` installs `.[dev]` only. `gate-selfhosted.yml` runs
   `scripts/dev/gates.sh` after `bootstrap.sh`, which reports the companion and never installs
   it. The Dell gate venv (`~/.cache/decoy-gate-venv-engine`) fails `import decoy_engine_native`.
   The Mac has no engine gate venv with the companion. The saved main baseline
   (`linux-x86_64`, 5,763 skipped) is a companion-absent run.
3. Classifying the junit's companion skips (the reason names the companion or `_kernel`) against
   the paths in item 1: 5,435 companion skips, 2,825 run on PRs, 1,890 run only on main pushes,
   and **720 run nowhere**. This matches the report exactly: 700 in 17 `tests/physical` files,
   and 20 in 4 other files (`tests/unit/generation/pool/test_sampler_native_index_parity.py` 14,
   `tests/security/test_f31_translator_canary.py` 4,
   `tests/unit/generation/test_windowed_date_offsets.py` 1,
   `tests/unit/strategies/test_bucket_perturb_shape.py` 1). The junit is from a slice head, so the
   builder re-derives the list on main (VERIFY 1).
4. Nothing checks this today. The lane sentry (`tests/sentry/tooling/_ci_lanes.py`, rules M1 to
   M7) checks markers and the wide job's `-m` expression, not which files a companion lane covers.

So the native route of those 720 tests (unified slice, shadow group_key, date_shift, bucket
perturb, categorical, positional and when lanes) has no merge evidence.

Also seen while checking: `core-companion-wide` is red on main (run 46168642848 at `550791eff`,
one failure in `tests/parity/test_faker_default_pool.py`). That is outside this plan; it is a
red-main item for the orchestrator.

## Why the rule sits in `gates.sh`, not only in CI

The review (item 7) asks for an id-level join: every id the companion-absent run skips must appear
as run in a companion-present junit. The two junits live in different systems. The absent run on
every merge is `gates.sh` on the self-hosted gate (and on the nodes for T1 and T3); the present
runs are GitHub-hosted jobs. Joining them needs artifact plumbing across systems (V2 list).

This plan gets the same guarantee at path level in two halves, each run where its data already is:

- **Static half (sentry):** the set of paths that companion-present lanes run is read from the
  workflows and must equal a committed registry, `ci/companion-runs.toml`. The registry cannot
  drift from the workflows.
- **Runtime half (gate verdict):** every skipped case in the gate's own junit must be under a
  registry path, or carry a skip reason the registry lists with the lane that runs it. Anything
  else fails the gate. This is an allowlist: an unknown skip reason fails closed.

Together: a test that skips without the companion either sits under a path a companion job runs,
or the gate is red. Pinned guarantee: no skipped test id passes a gate unless a registry row
names where it runs. Non-goals: proving the companion run passed (CI's own job does that), the
CLI repo, and pre-merge companion runs of `tests/physical` (V2 list).

## Behavior

### Slice 1 `TEST-SPEED--G1-rule`

1. **Registry** `ci/companion-runs.toml`, closed schema (the existing R1 `_closed` helper):
   - `schema = 1`
   - `[[cover]] path, job`: one row per path a companion job runs. `path` is a file, a
     directory, a node id (`file.py::test`), or the literal shell glob the workflow uses
     (`tests/parity/*native*.py`). `job` is `native-companion.yml:<job>`.
   - `[[skip]] reason, runner`: an exact skip reason (after normalization, item 4) that is not a
     companion skip, and where it runs (`ci.yml:pg-gate`, `ci.yml:ner-gate`, ...) or
     `never: <why>` for static skips by design (the "known issue" type cells, Windows-only facts).
     The Dell junit has about 30 such reasons outside companion paths.
   - `[[pending]] path, question`: a companion-gated file with no runner yet. `question` names
     the owner question (`TEST-SPEED OQ1`). Seeded with the 17 `tests/physical` files from the
     gap. Slice 3 removes them.
2. **Coverage now, at no measurable cost:** `core-companion-present` gains one step that runs the 4
   non-physical gap files by name (20 tests, existing job, expected well under a minute). They go
   in as `[[cover]]` rows, so none of them is pending. The output metadata canary step
   (`native-companion.yml` line 393) drops `-k auto_chunk_native` and names the node id
   `'tests/security/test_output_metadata_canary.py::test_route_is_clean[auto_chunk_native]'`
   instead (quoted for the shell). It selects the same one case, still under
   `pytest_must_not_skip.py`, and becomes a node-id `[[cover]]` row. Without this the cell is a
   companion skip with no cover row, because C1 gives a `-k` step no coverage.
3. **Static sentry**, new helper `tests/sentry/tooling/_companion_runs.py` and test
   `tests/sentry/tooling/test_companion_runs.py`. It reuses `_ci_lanes.load`, `job_events`,
   `_pytest_args` and the shared `commands` tokenizer. It does not copy them. Rules:
   - **C1** The `[[cover]]` set equals the derived set exactly, both ways. Derived set: for every
     job whose steps use `./.github/actions/companion-env` and that starts on an automatic event,
     every positional test path of every pytest command, including the args after `--` of
     `scripts/ci/pytest_must_not_skip.py`. A command with `-k` covers nothing (it selects by
     name). A node-id argument keeps its `::` part.
   - **C2** Every `[[cover]]` and `[[pending]]` path exists in the tree (a glob matches at least
     one file).
   - **C3** No `[[pending]]` path is covered by a `[[cover]]` row. Coverage that lands must delete
     its pending row.
   - **C4** `[[pending]]` only shrinks: its paths are a subset of `FROZEN_PENDING`, a constant in
     the test listing the 17 files of this plan. Growing it means editing that constant, which a
     reviewer sees.
   - **C5** Every `[[skip]] runner` is `never: <text>` or names a `workflow:job` that exists.
   - **C6** No `[[skip]] runner` names a job that uses `companion-env`. A companion skip must be
     covered by path, never waved through as a listed reason.
4. **Runtime audit**, new stdlib module `scripts/dev/_gates_skips.py`. One public function,
   `unrun_skips(roots, registry) -> SkipAudit` (findings, pending hits). For every `testcase`
   with a `<skipped>` child whose `type` is not `pytest.xfail`:
   - Node id: `_gates_report._case_id` (one place for ids). A collection skip (empty
     `classname`) uses its `file`.
   - Covered if the id equals a `[[cover]]` path, starts with `path + "/"` or `path + "::"`, or
     its file matches a glob row (`fnmatch`). Pending rows are matched the same way and counted
     as pending hits, not findings.
   - Else the normalized reason must equal a `[[skip]] reason`. Normalization: the `message`
     attribute; for `message="collection skipped"`, the third element of the text tuple with the
     leading `Skipped: ` removed. Nothing else is stripped.
   - Else it is a finding: `UNRUN-SKIP <id> (<reason>)`.
   - The registry is read with `tomllib`, or `tomli` on Python 3.10 (the gate venv has it through
     the dev extra). If neither imports, the module raises and the reporter exits non-zero, so the
     gate fails with no EVIDENCE (exit 3). It never passes silently.
5. **Opt-in by flag, so other callers of the reporter are unaffected:** `_gates_report.py` runs
   the audit only when it is given `--skip-audit FILE`. `gates.sh` always passes
   `--skip-audit "$ROOT/ci/companion-runs.toml"`. A missing or bad file at that path still raises
   (exit 3, item 4). A caller with no flag skips the audit. The one such caller today is
   `~/bin/decoy-vm-t3-promote`, which runs the reporter from `~/decoy/gates-main-py/` with no repo
   checkout to read a registry from, only to write a baseline.
6. **Wiring:** with the flag, `_gates_report.main` calls the audit once over the branch junits of
   every pytest step (`tests`, `sentry`, `licenses`, `layers`; `_xmls` already returns each
   `-serial` file too), prints `-- UNRUN SKIPS --` (findings, then
   `pending: <n> cases in <m> files`), and writes the findings to `$OUT/unrun-skips`. `gates.sh`
   adds one line after the EVIDENCE checks and before the mode branches: a non-empty
   `$OUT/unrun-skips` exits 1 with
   `gates: FAIL: <n> skipped tests have no runner; see UNRUN SKIPS`. It applies to every mode
   (selection, `--full`, `--baseline`, `--baseline-file`), so a PR gate fails before merge when it
   selects the new test, and the main-push gate fails on every merge.
7. A venv that has the companion runs the companion tests instead of skipping them, so the audit
   finds nothing to flag. Correct by construction.
8. **Host-dependent reasons.** Skip reasons depend on what each node has installed (docker, spaCy
   models, h3, hvac, paramiko, mimesis, semgrep, root, Windows). The registry must list every
   reason each gate node class produces, or the first gate on that node fails. The Dell junit of
   2026-11-27 has these 36 non-companion reasons (exact text, after normalization). VERIFY 1 adds
   whatever the Mac and GCP runs show; the review counted 44 in all, and the builder's VERIFY 1
   output is the list of record.
   - `docker unavailable`
   - `spacy or en_core_web_sm not installed (ner extra)`
   - `spacy or en_core_web_md not installed (ner extra)`
   - `de_core_news_sm not installed (locale model)`
   - `could not import 'h3': No module named 'h3'`
   - `could not import 'hvac': No module named 'hvac'`
   - `could not import 'mimesis': No module named 'mimesis'`
   - `could not import 'paramiko': No module named 'paramiko'`
   - `needs the optional mimesis extra`
   - ``decoy_engine.providers_v2.mimesis requires the optional 'mimesis' dependency. Install it with `pip install decoy-engine[mimesis]`.``
   - `mutmut extra not installed (local/TQ runs only)`
   - `wheel-build frontend not installed (packaging-gate only)`
   - `semgrep not installed`
   - `platform api.jobs.v2_runner not importable from engine tests`
   - `drops privileges from root`
   - `drops privileges from root; the non-root variant above covers other users`
   - `Windows values`
   - `the unpatched refusal is the Windows fact`
   - `multi-GB forced-overflow reproducer; set DECOY_RUN_HEAVY=1 to run`
   - `large tier not on disk (regenerate to enable this check)`
   - `the stream core declines this type`
   - `pinned mode does not admit this type`
   - `date64 is stored as date32 in Parquet, so the lazy leg is the date32 case`
   - `dense_union: refused by the engine with estimate routing off (known issue)`, and the same
     sentence for `dictionary_float16`, `fixed_shape_tensor`, `ree_string_view`, `sparse_union`
     and `time64_ns` (6 rows)
   - `a blank predicate is normalized to None, not refused`
   - `audited safe path`
   - `baseline writer`
   - `golden writer`
   - `only a child stages for the parent`
   - `pre-GA: synthetic baseline is sufficient; capture real artifacts at GA`
   - `Sink does not advertise supports_multipart`

   Three companion reasons that do not name the companion (`compiled index kernel not available`,
   `needs the text span kernel`, `needs the text_redact span kernel`) all fall under cover paths
   today (`tests/native`, `tests/parity`, `tests/unit/execution`). They get no `[[skip]]` row (C6
   spirit: a companion skip is covered by path only).

### Slice 2 `TEST-SPEED--baseline-ids`

1. Baseline file `FORMAT_VERSION = 2` in `scripts/dev/_gates_baseline.py`. New fields:
   - `ran`: sorted test functions (node id with any `[...]` parameter suffix stripped) that had
     at least one case pass or fail (not skip) in the whole-suite run.
   - `ran_sha`: the commit the junit came from (the run's `head_sha` at write time). It never
     changes when a baseline is carried; `main_sha` and `head_sha` do.
   - `failing_since`: `{id: "YYYY-MM-DD"}` for every id in `failing`.
   The writer always writes version 2. `load_baseline` still reads version 1 so the slice's own
   T3 can compare against today's saved file; with a v1 file the compare prints
   `ids: not checked (baseline format 1; rewrite it)` and skips items 2 and 3. That window closes
   at the next baseline write, which follows every code merge to main.
2. **Stopped-running functions** (whole-suite stored compare only), at function level so that a
   renamed or regenerated parameter id does not read as a lost test:
   `lost = baseline.ran - branch.ran`, where both sides are sets of functions, and a function is
   in `branch.ran` when any one of its cases ran. A function whose file is in the explained set is
   dropped from `lost`. `gates.sh` writes the explained set once to `$OUT/explained-files`, the
   union of:
   - `git diff --name-only --no-renames <merge-base> HEAD` (the branch's own edits),
   - `git diff --name-only --no-renames <merge-base> origin/main` (main moved under the branch),
   - `git diff --name-only --no-renames <ran_sha> origin/main` (main moved since the junit in the
     baseline was recorded, through carried baselines).
   `--no-renames` lists both names of a moved file. `ran_sha` is read with
   `_gates_report.py --stored-field ran_sha`; if `git` cannot resolve it (pruned), the explained
   set is the whole tree and the check prints `stopped-running: not checked (ran_sha unknown)`,
   since a guess would fail innocent branches. The reporter prints `STOPPED-RUNNING <function>`
   lines and writes `$OUT/stopped-running`; `gates.sh` fails on a non-empty file, next to the
   existing `skip-increase` rule. A selection run skips this check, as it already skips
   now-passing.
3. **Expiry:** the writer carries `failing_since` for ids still failing from `--carry-from FILE`
   (the previous main baseline) and stamps today for new ones. If the run has failing ids and
   neither `--carry-from FILE` nor `--carry-from none` is given, the write is refused (exit 2), so
   a rewrite cannot reset the clock by accident. On compare, a baseline id older than
   `FAILING_ID_DAYS` (OQ2, recommended 7) is expired. An expired id fails the gate only when the
   branch run executed it and it failed again. An expired id that the branch run did not select,
   deletes, or ran and passed prints `EXPIRED (not blocking: <why>) <id> since <date>` and the gate
   goes on. A blocking one prints `EXPIRED <id> since <date>` and writes `$OUT/expired`, which
   `gates.sh` fails on. This gives every known failure the owner and date testing.md asks for,
   without blocking a branch that fixes or removes the test.
4. **Deploy (devbox, after merge).** Both scripts are live and read by running jobs, so each edit
   is made on a copy and `mv`'d into place.
   - `~/bin/decoy-vm-t3`, `write` mode: passes `--carry-from ~/decoy/base-<label>.json` (the saved
     baseline it already copies to the VM).
   - `~/bin/decoy-vm-t3-promote`, `merged` mode: its two `_gates_report.py --write-baseline`
     calls (lines 68 and 70 today) pass `--carry-from "$DEST"` (copied to the VM first, as
     `write` mode does), so a promoted baseline keeps the old `failing_since` dates.
   - `~/bin/decoy-vm-t3-promote`, `carry` mode: today it loads the JSON and resets `main_sha` and
     `head_sha` (line 80). It must keep `ran`, `ran_sha` and `failing_since` unchanged. The python
     one-liner already round-trips every field; the deploy step adds an assert after the rewrite
     that the three fields are present and equal to the old file's, so a later edit cannot drop
     them in silence.
   - Its reader check (line 91) already runs `load_baseline`, so a malformed v2 file is refused
     there.
5. **Rollout:** after slice 2 merges, the saved main baseline is v1 until the next write. Open
   branches must rebase onto the merge before their next T3, because a branch without slice 2
   runs the old reporter, which refuses a version 2 file (`load_baseline` checks the version).

### Slice 3 `TEST-SPEED--G1-cover` (held on OQ1)

Adds the companion lane for `tests/physical` the owner picks, as a whole-directory step, so new
physical files are covered with no edit. Adds the `[[cover]]` row, deletes the 17 `[[pending]]`
rows and empties `FROZEN_PENDING`. If the job is new and automatic, it goes in
`ci/required-jobs.toml` as the lane rules require.

## Failure handling

| Case | Result |
|---|---|
| Skip outside every cover path, reason not listed | `UNRUN-SKIP` finding, gate exit 1 |
| Skip under a pending path | counted as pending, no finding |
| Reason listed but differs by one character | finding (exact match by design) |
| A strict xfail (`type="pytest.xfail"`) | ignored |
| `--skip-audit` given, registry missing, unparsable, or schema not 1 | reporter raises, gate exit 3 (no EVIDENCE) |
| Reporter run with no `--skip-audit` (promote) | no audit, no `unrun-skips` file |
| A `[[skip]]` row names a companion-env job | C6 sentry red |
| No TOML reader in the venv | same, exit 3 |
| Junit case with no `file` and no `classname` | finding with the raw name (fail closed) |
| Workflow gains a companion step not in the registry | C1 sentry red |
| Registry row the workflows no longer run | C1 sentry red |
| Pending row for a file a lane now covers | C3 sentry red |
| Baseline file is version 1 | compare runs, id checks reported "not checked" (one-merge window) |
| Branch behind main, main added ids | explained by `merge-base..origin/main`, no finding |
| Main moved since the baseline's junit (carried baseline) | explained by `ran_sha..origin/main`, no finding |
| `ran_sha` not resolvable | stopped-running not checked, one notice line |
| Parameter ids change but the function still runs a case | not lost (function level) |
| Test renamed inside a file the branch edits | explained, no finding |
| Write with failing ids and no `--carry-from` | write refused, exit 2 |
| Expired id that fails again on the branch | `EXPIRED` line, gate exit 1 |
| Expired id the branch passes, deletes or does not run | `EXPIRED (not blocking: ...)`, no failure |
| Branch without slice 2 against a v2 baseline | old reader refuses (exit 2); rebase (Rollout) |

## Acceptance tests (red first)

New pure tests go in a new folder, `tests/unit/scripts/gate_verdict/`, since
`tests/unit/scripts/` already holds 28 direct modules. Tests that drive a whole fake gate extend
the existing modules through `_gates_harness.py`. Junit inputs are small hand-written XML strings
in xunit1 shape (the shape `gates.sh` writes), including one collection-skip case copied from the
Dell junit.

Slice 1:

| # | Test | Asserts |
|---|---|---|
| G1 | `gate_verdict/test_skip_audit.py::test_skip_outside_cover_with_unknown_reason_is_a_finding` | one finding naming the id and reason |
| G2 | `...::test_skip_under_a_cover_dir_file_node_or_glob_passes` | four cover shapes, no finding |
| G3 | `...::test_prefix_is_path_aware` | cover `tests/physical/test_a.py` does not cover `tests/physical/test_ab.py` |
| G4 | `...::test_listed_reason_passes_and_near_miss_fails` | exact reason passes; one changed character fails |
| G5 | `...::test_collection_skip_reason_is_read_from_the_text_tuple` | "Skipped: could not import 'hvac'..." normalized and matched |
| G6 | `...::test_xfail_is_ignored_and_pending_is_counted` | xfail no finding; pending case counted, no finding |
| G7 | `...::test_bad_registry_raises` | missing file, bad TOML, `schema = 2` each raise |
| G8 | `test_gates_baseline_file.py::test_unrun_skip_fails_every_mode` (harness) | fake junit with an unrun skip: exit 1 in selection, `--full`, `--baseline` and `--baseline-file`; the same junit with the reason listed exits 0 |
| G9 | harness `...::test_missing_registry_exits_3` | `ci/companion-runs.toml` removed from the clone: `gates.sh` exits 3 with no EVIDENCE block |
| G10 | `gate_verdict/test_skip_audit.py::test_no_flag_no_audit` | reporter without `--skip-audit` over a junit with an unrun skip: exit 0, no `unrun-skips` file |
| G11 | same file `::test_unrun_skip_in_a_serial_or_sentry_junit_is_found` | a finding in `branch-sentry-serial.xml` alone is reported |
| C1 | `tests/sentry/tooling/test_companion_runs.py::test_registry_matches_the_workflows` | real tree clean; seeded: drop a cover row, add a step path, add `-k` to a step, each red |
| C2-C6 | same file, one test per rule | real tree clean; one seeded case each red (missing path, pending now covered, pending grows past `FROZEN_PENDING`, runner names a missing job, runner names `native-companion.yml:core-companion-present`) |
| C7 | same file `::test_canary_cell_is_a_node_id_cover` | the real registry has the `test_route_is_clean[auto_chunk_native]` node-id row and no step for that file uses `-k` |

Choke point and guard: `_gates_skips.unrun_skips` is the only code that decides whether a skip
has a runner, called once from `_gates_report.main`. Guard tests: G8 and G9. Mutations that must
turn them red: (a) delete the `unrun-skips` exit line in `gates.sh` (G8); (b) make the cover match
a bare `startswith(path)` (G3); (c) treat a missing reason as listed (G4); (d) wrap the registry
load in `try/except` that returns an empty registry or skips the audit (G9 and G7 red); (e) drop
`--skip-audit` from the `gates.sh` reporter call (G8 red). These are gate-verdict logic,
so the builder runs them (orchestrator-loop "Mutations"). The C1 walk is proven by its seeded
cases: one added step path makes the derived set grow, one removed row makes it shrink.

Slice 2:

| # | Test | Asserts |
|---|---|---|
| B1 | `gate_verdict/test_baseline_ids.py::test_v1_file_compares_with_ids_not_checked` | loads; the compare prints "not checked" and writes no `stopped-running` |
| B2 | `...::test_write_stores_ran_and_failing_since` | version 2; ids and dates round-trip through `load_baseline` |
| B3 | `...::test_write_with_failing_ids_needs_carry_from` | refused without it; `none` accepted |
| B4 | `...::test_carry_keeps_the_old_date` | an id failing in both keeps the first date |
| B5 | harness `test_gates_baseline_file.py::test_a_lost_function_fails_with_equal_collected_count` | one function swapped for another (same count): exit 1, `STOPPED-RUNNING` names it |
| B6 | harness `...::test_a_lost_function_in_an_edited_file_is_explained` | file in the branch diff: exit 0 |
| B7 | harness `...::test_an_expired_id_that_fails_again_fails` | date past the limit and the id fails on the branch: exit 1 with `EXPIRED` |
| B8 | harness `...::test_an_expired_id_that_passes_on_the_branch_exits_0` | date past the limit, the branch runs it and it passes: exit 0, `EXPIRED (not blocking` line |
| B9 | `gate_verdict/test_baseline_ids.py::test_changed_params_keep_the_function` | baseline ran `f[a]`, branch ran only `f[b]`: not lost |
| B10 | `...::test_carried_baseline_explains_main_changes_since_ran_sha` | file changed in `ran_sha..origin/main` only: not lost; `ran_sha` unknown: "not checked" |
| B11 | `...::test_carry_keeps_ran_ran_sha_and_failing_since` | the carry rewrite (the promote one-liner's logic, run on a fixture file) keeps the three fields |

Guard for slice 2: B5. Mutations: drop the `stopped-running` exit line (B5 red); drop the
explained-set subtraction (B6 red); compare dates with the wrong sign (B7 red); block on every
expired id regardless of the branch result (B8 red); compare full ids instead of functions (B9
red); leave `ran_sha..origin/main` out of the explained set (B10 red).

## VERIFY (on a node, never this devbox)

1. **Mandatory, before push (slice 1).** One full gate run with every step (`gates.sh --full
   --keep-going`, default step list) on the main head, once on each gate node class: the Dell
   (`dell-wsl`), the Mac, and the GCP gate VM (decoy-test-6). Then run `_gates_skips.py` (it
   reads files and runs no tests) over every step junit of each run: `tests`, `sentry`,
   `licenses`, `layers`, and each `-serial` file. Every reason found that is not under a cover or
   pending path gets a `[[skip]]` row. Push only when all three runs show zero findings, with
   pending equal to the 17 physical files. The builder pastes the three finding counts and the
   final reason list into the PR. These runs are three full suites on nodes, never on the
   devbox; the orchestrator schedules them through `vm-run` like a T3.
2. T1 on the exact head through `vm-run`.
3. Full suite: yes for both slices. They change the gate tooling, an escalation trigger in
   testing.md. One `decoy-vm-t3 ... stored` per merge head, against the saved main baseline (no
   base-side rerun). After slice 2 merges, the next baseline write is the first v2 file.
4. First CI run after slice 1: the new `core-companion-present` step ran 20 cases, no skips.

## Placement

- `scripts/dev/_gates_skips.py`: private gate helper beside `_gates_baseline.py` (CODEMAP "Dev
  tooling").
- `ci/companion-runs.toml`: CODEMAP "CI lane registries" (`ci/<registry>.toml`, closed schema,
  every entry with a reason or runner).
- `tests/sentry/tooling/_companion_runs.py` and `test_companion_runs.py`: engine-only CI lane
  policy (the CODEMAP `tests/sentry/ci_scan/` row says lane policy goes in
  `tests/sentry/tooling/`). A new file, because `test_ci_lanes.py` is already 818 lines.
- `tests/unit/scripts/gate_verdict/`: new folder, as above.
- Docs: the `gates.sh` header usage block (one paragraph per slice), the CODEMAP rows above, a
  changelog fragment per slice (heading `### Changed (gate verdict, <SLICE-ID>, <date>)`;
  `scripts/dev/check_fragment.py --base origin/main` exits 0 before push). The vault TEST-RUNBOOK
  gets one line per new EVIDENCE section in the DOCUMENT step.

Size: slice 1 about 750 to 800 lines (about 220 of them registry rows), slice 2 about 500,
slice 3 about 60.

Sibling overlap and build order: the threads and serial-lock slices edit `gates.sh`
(`split_pytest_cmds`, the serial run line), `_gate_workers.py`, `_gates_report.py --lib-env` and
`_gates_harness.run()`. These slices edit other functions in the same files. Build order is
fixed: `TEST-SPEED--threads`, then `TEST-SPEED--serial-lock`, then `TEST-SPEED--G1-rule`, then
`TEST-SPEED--baseline-ids`. One writer at a time, and each slice starts from the merged head of
the one before (rebase if it started early). E1-E2 edits test files only, so there is no
overlap.

## Established solutions

- Skip accounting from junit is what the repo already does: `pytest_must_not_skip.py` (a skip is
  found by its node, not by words) and `junit_ran.py`. The audit reuses `_gates_report._case_id`
  and `_xmls`.
- A registry that mirrors config, with a both-ways equality sentry, is the existing pattern of
  `ci/required-jobs.toml` and `ci/unlaned.toml` (rules R1 to R3, M1 to M7).
- Quarantine with an expiry date is the common flaky-test practice (Google's flaky-test
  quarantine; per-test expiry lists in pytest quarantine plugins). The review asks for the same on
  baseline-failing ids.
- Not used: a pytest plugin that records why a test skipped. Skip causes are free-form across
  about 100 files (`skipif`, `importorskip`, `pytest.skip` in a body), so a cause tracker would be
  a blocklist. The reason allowlist plus path coverage needs no cooperation from test files.

## Owner questions

OQ1 (spend, slice 3). How should the ~700 companion-gated `tests/physical` tests run? The engine
repo is public, so GitHub-hosted minutes are not billed; the cost is runner concurrency and queue
time. Estimate per run: about 20 to 25 minutes wall on a 4 vCPU runner (35 Dell test-minutes
already run there without the companion, plus the 700 cells at a few seconds each, at 4 workers,
plus about 5 minutes to build the companion). Main had 4 to 15 pushes a day this week.

- A. New job `core-companion-physical`: whole `tests/physical` with the companion, `-n 4`, on push
  to main, nightly and dispatch (not PRs). Same pattern as `core-companion-wide`. A break shows on
  the merge that caused it.
- B. Same job, nightly and dispatch only. One run a day; a break shows the next morning.
- C. Add `tests/physical` to the existing `core-companion-wide` job. No new job, but that job
  already takes 29 minutes of its 90 minute cap, and one slow job delays the signal for both.
- D. Run it on the self-hosted Dell gate with a second, companion venv. No hosted runner, but the
  Dell needs a Rust toolchain and the companion build, and the job queues behind merge gates.

Recommended: A. It closes the gap on every merge at no billed cost and follows the existing
pattern. Until OQ1 is answered, slice 1 keeps the 17 files as pending, and the C4 ratchet stops
any new file from joining them.

OQ2 (slice 2). How long may an id stay failing in the main baseline before every gate fails?

- A. 7 days, then every gate against that baseline fails until the test is fixed or removed.
- B. 14 days, same effect.
- C. Warn only, never fail.

Recommended: A. Main's baseline has 0 failing ids today, and "red main is fixed first" already
expects days, not weeks. C leaves open the hole the review found.

The orchestrator runs `/advisor` on both before taking the recommended answers under standing
approval.

## V2 list (outside the V1 bar)

- An id-level join of the absent junit and the companion-present junits (artifacts across the
  self-hosted gate and GitHub), which would also handle `--deselect` and `-k` precisely.
- A `--deselect` in a companion step still counts its path as covered.
- Marker drift between PR companion steps (addopts default) and the `gates.sh` expression.
- Running `tests/physical` with the companion on PRs (pre-merge) rather than on main pushes.
- Per-node skip reasons: a new node with a new missing extra fails the gate once until its reason
  is listed. A per-node reason table could absorb this.
- The same rule for the CLI repo, which has no companion lane today.
- `stopped-running` in selection runs (needs the selection's expected id set).
- Refusing v1 baselines outright once every saved baseline is v2.

## Slices

| Key | Builds | Risk | Depends on | Full suite |
|---|---|---|---|---|
| `TEST-SPEED--G1-rule` | registry, sentry C1 to C7, `_gates_skips.py`, `--skip-audit` reporter flag and `gates.sh` wiring, 4 gap files and the canary node id in `core-companion-present` | R2 | threads, then serial-lock, merged | yes (gate tooling), plus VERIFY 1 on Dell, Mac and GCP |
| `TEST-SPEED--baseline-ids` | baseline v2 (`ran`, `ran_sha`, `failing_since`), stopped-running at function level, expiry, `decoy-vm-t3` and `decoy-vm-t3-promote` deploy | R2 | G1-rule merged | yes (gate tooling) |
| `TEST-SPEED--G1-cover` | the OQ1 lane, pending rows removed | R1 | G1-rule and the OQ1 answer | no (workflow only; the lane sentry runs in T1) |

Builder brief items for every slice: Conventional Commits subject, final line `cam`, no body
unless it explains why; T0 per edit, T1 per commit through `vm-run`, never on the devbox; ruff
check and format and mypy on the VM before push; the changelog fragment rule above; do not raise
any cap, pin, baseline or allowlist; point to vault `TEST-RUNBOOK.md` for the done-state.
