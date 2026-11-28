# TEST-SPEED: every companion-gated test has a runner (G1)

Status: plan
Date: 2026-11-28 (rev 3: Codex round 2. Rev 3 deletes slice `TEST-SPEED--baseline-ids` and
rewords VERIFY 1 and 4; nothing else changes. Rev 2: Dennis round 1, 7 HIGH fixed.)
Author: Opus planner
Roadmap row: TEST-SPEED (slice `TEST-SPEED--G1-rule`, and the held slice `TEST-SPEED--G1-cover`).
`TEST-SPEED--baseline-ids` is moved to the V2 list.
Repo: decoy-engine only.
Risk: R2 for `G1-rule`. The slice record says R1, but it changes the gate verdict
(`gates.sh` exit rules and `_gates_report.py`), and a fail-open bug there lets a regression merge.
FRAME puts "CI, gate or runtime machinery" at R2. `G1-cover` is R1 (one workflow job).
Rules consulted: dev-rules README.md (routing), 00-universal.md, risk-and-exceptions.md,
development-loop.md (PLAN), testing.md (Test depth, escalation triggers),
cross-cutting-concerns.md (choke point, guard test, ratchet allowlist); orchestrator-loop.md
"Review scope and round cap" and "Plan and slice sizing"; engine CODEMAP rows "Dev tooling",
"CI lane registries", "Sentry test".
Anchors: vault `testing/TEST-REDUCTION-REPORT-2026-11-28.md` (G1); review
`docs/handoffs/2026-11-28-testing-setup-review.md` on CLI branch `claude/lucid-wozniak-a7ej7e`
(item 7); vault `handoffs/2026-11-28-testing-review-answers.md`.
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

### `TEST-SPEED--G1-rule`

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
     gap. `G1-cover` removes them.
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

### `TEST-SPEED--G1-cover` (held on OQ1)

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

## Acceptance tests (red first)

New pure tests go in a new folder, `tests/unit/scripts/gate_verdict/`, since
`tests/unit/scripts/` already holds 28 direct modules. Tests that drive a whole fake gate extend
the existing modules through `_gates_harness.py`. Junit inputs are small hand-written XML strings
in xunit1 shape (the shape `gates.sh` writes), including one collection-skip case copied from the
Dell junit.

`G1-rule`:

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

## VERIFY (on a node, never this devbox)

1. **Mandatory, before push.** One audit per gate node class. `_gates_skips.py` reads junit files
   and runs no tests. Each node gets its own finding count.
   - **Dell (`dell-wsl`):** one `gates.sh --full --keep-going` (default step list) on the main
     head, then `_gates_skips.py` over every step junit: `tests`, `sentry`, `licenses`, `layers`
     and each `-serial` file. This run gives the reason list of record.
   - **GCP (decoy-test-6):** no extra run. The slice's own mandatory T3 (item 3) is pinned to
     decoy-test-6, and the builder runs `_gates_skips.py` over its step junits.
   - **Mac:** one plain `pytest -o junit_family=xunit1 --junitxml` (xunit1 keeps the `file` attribute the audit matches on) over the Mac-eligible paths (the tree minus the paths in
     `~/.config/decoy/linux-only-paths`), then `_gates_skips.py` over that junit.

   Every reason found that is not under a cover or pending path gets a `[[skip]]` row. Merge only
   when each node shows zero findings, with pending equal to the 17 physical files. The PR lists
   the finding count per node, with the node named (for example `dell-wsl: 0`,
   `decoy-test-6: 0`, `mac: 0`), and the final reason list. All runs are on nodes, never on the
   devbox; the orchestrator schedules them through `vm-run`.
2. T1 on the exact head through `vm-run`.
3. Full suite: yes. The slice changes the gate tooling, an escalation trigger in testing.md. One
   `decoy-vm-t3 ... stored` per merge head on decoy-test-6, against the saved main baseline (no
   base-side rerun). Its junits are the GCP audit in item 1.
4. First CI run after the merge: each of the 20 formerly skipped cases (the list in "Is the gap
   real?" item 3) shows as run, not skipped, in the new `core-companion-present` step junit.
   A step total of 20 is not enough on its own.

## Placement

- `scripts/dev/_gates_skips.py`: private gate helper beside `_gates_baseline.py` (CODEMAP "Dev
  tooling").
- `ci/companion-runs.toml`: CODEMAP "CI lane registries" (`ci/<registry>.toml`, closed schema,
  every entry with a reason or runner).
- `tests/sentry/tooling/_companion_runs.py` and `test_companion_runs.py`: engine-only CI lane
  policy (the CODEMAP `tests/sentry/ci_scan/` row says lane policy goes in
  `tests/sentry/tooling/`). A new file, because `test_ci_lanes.py` is already 818 lines.
- `tests/unit/scripts/gate_verdict/`: new folder, as above.
- Docs: the `gates.sh` header usage block (one paragraph), the CODEMAP rows above, a
  changelog fragment (heading `### Changed (gate verdict, <SLICE-ID>, <date>)`;
  `scripts/dev/check_fragment.py --base origin/main` exits 0 before push). The vault TEST-RUNBOOK
  gets one line per new EVIDENCE section in the DOCUMENT step.

Size: `G1-rule` about 750 to 800 lines (about 220 of them registry rows), `G1-cover` about 60.

Sibling overlap and build order: the threads and serial-lock slices edit `gates.sh`
(`split_pytest_cmds`, the serial run line), `_gate_workers.py`, `_gates_report.py --lib-env` and
`_gates_harness.run()`. These slices edit other functions in the same files. Build order is
fixed: `TEST-SPEED--threads`, then `TEST-SPEED--serial-lock`, then `TEST-SPEED--G1-rule`. One writer at a time, and each slice starts from the merged head of
the one before (rebase if it started early). E1-E2 edits test files only, so there is no
overlap.

## Established solutions

- Skip accounting from junit is what the repo already does: `pytest_must_not_skip.py` (a skip is
  found by its node, not by words) and `junit_ran.py`. The audit reuses `_gates_report._case_id`
  and `_xmls`.
- A registry that mirrors config, with a both-ways equality sentry, is the existing pattern of
  `ci/required-jobs.toml` and `ci/unlaned.toml` (rules R1 to R3, M1 to M7).
- Not used: a pytest plugin that records why a test skipped. Skip causes are free-form across
  about 100 files (`skipif`, `importorskip`, `pytest.skip` in a body), so a cause tracker would be
  a blocklist. The reason allowlist plus path coverage needs no cooperation from test files.

## Owner questions

OQ1 (spend, `G1-cover`). How should the ~700 companion-gated `tests/physical` tests run? The engine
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
pattern. Until OQ1 is answered, `G1-rule` keeps the 17 files as pending, and the C4 ratchet stops
any new file from joining them.

The orchestrator runs `/advisor` on OQ1 before taking the recommended answer under standing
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
- Baseline ids (stopped-running, `ran_sha`, failing-id expiry), formerly slice
  `TEST-SPEED--baseline-ids`, with Codex round 2 findings 1 to 3 as design input. Rev 2 of this
  plan holds the earlier design (commit `f10aa7e6e`).

## Slices

| Key | Builds | Risk | Depends on | Full suite |
|---|---|---|---|---|
| `TEST-SPEED--G1-rule` | registry, sentry C1 to C7, `_gates_skips.py`, `--skip-audit` reporter flag and `gates.sh` wiring, 4 gap files and the canary node id in `core-companion-present` | R2 | threads, then serial-lock, merged | yes (gate tooling), plus the VERIFY 1 audit on Dell, decoy-test-6 (the T3) and Mac |
| `TEST-SPEED--G1-cover` | the OQ1 lane, pending rows removed | R1 | G1-rule and the OQ1 answer | no (workflow only; the lane sentry runs in T1) |

Builder brief items for both slices: Conventional Commits subject, final line `cam`, no body
unless it explains why; T0 per edit, T1 per commit through `vm-run`, never on the devbox; ruff
check and format and mypy on the VM before push; the changelog fragment rule above; do not raise
any cap, pin, baseline or allowlist; point to vault `TEST-RUNBOOK.md` for the done-state.
