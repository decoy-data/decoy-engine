Status: plan (revision 7.1, 2026-12-06; re-anchor of S2 on engine main `9cda4eaf5`. It folds in Codex round 1 on revision 6.1 and the owner answers of 2026-12-06, joins the two plan branches, and writes every open slice in one form: behavior, failure modes, acceptance tests, files, frozen paths. S2a is built (#998). S3 stays stopped. S1b is unchanged. Revision 7.1 folds in plan round 1 on S2b and S2t: section 0, item 9.)

# NATIVE-THREADS-DEFAULT: native kernels use the usable cores by default; per-row keyed draws move to AES primitives

Owner: Cam. Author: Architect (rev 7 re-anchor). Roadmap row: NATIVE-THREADS-DEFAULT (CLI `docs/roadmap/groups/run.md:29`, 1.0), from the V1 fast-path audit (vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`) and the owner direction of 2026-11-22: V1 is fast and reproducible, the faster and more robust design wins even when output bytes change, output stays deterministic per seed, and every byte change is named here and on the changelog `Breaking:` line.

Anchors: paths are in this repository (decoy-engine) unless they start with `CLI:`. Read at engine `origin/main` `9cda4eaf5` (0.28.11), merged into this branch. Line numbers are at that head. `S` stands for `src/decoy_engine`, `N` for `decoy-engine-native`. Frozen paths are the prefixes that `scripts.release.frozen_map.load_frozen_prefixes()` returns at that head (105 prefixes). The ones this plan meets are `S/execution/`, `S/generation/`, `S/determinism/` and `S/contracts/stability.py`. `N/`, `tests/`, `testflight/`, `scripts/`, `.github/`, `ci/`, `docs/` and `changelog.d/` are not frozen. A PR that touches a frozen path carries the section 9 checklist of `docs/compatibility-contract.md` in its body.

Rules consulted for this revision: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `workspace-and-vcs.md`, the rule list of `proportionality.md`, and the PLAN phase of `development-loop.md`. The design of revisions 2 to 6.1 and the rulebooks they list are carried over. Engine `CLAUDE.md`.

Risk: S1b R2 (default concurrency of every native kernel). S2a, S2b, S2c R3 (a new keyed primitive and its kernel entry; no output byte changes). S2t R1 (test tooling only). S2-M R1 (a measurement; nothing merges). S2d, S2e R3 (switch keyed draws; masked bytes change). S3 R3, stopped. Plan review of this revision: Dennis, then Codex, on S2c, S2t, S2-M, S2d and S2e. Codex passed S2a and S2b on revision 6.1, and their design is not changed here. Code gate: Codex and Dennis; `/cso` on S2a and S2b. V1 bar for findings: a function break, data loss, or a leak plausible in real use. Everything else goes to section 9 (1.x).

## 0. What moved since revision 6.1

1. **The two plan branches are one again.** Revision 6.1 was on `plan/native-threads-default-r3` (`c570eddb1`). The branch the roadmap row names, `plan/native-threads-default`, stood at revision 5 (`9aa7a4181`). Revision 7 is on `plan/native-threads-default`, with the r3 branch and main merged in. The r3 branch has nothing this branch lacks; the orchestrator can delete it.
2. **Main moved three commits** (#996, #995, #990). Of the files this plan anchors, only `S/execution/native/_operator_step.py` changed (#995). It is 598 lines now, and its anchors moved up by one or two lines; they are corrected in sections 2a and 3. The contract gained three lines at `:1226`, so the S1 entry is at `docs/compatibility-contract.md:1533-1538`. The ABI is still abi-4. Every other S2 anchor of revision 6.1 is in a file that did not change, and Codex checked those at `82d808036`.
3. **S2a is built: #998** (head `d8e2bbb4e`, open; Codex GO on that head, Dennis GO). Three facts from the build bind the later slices:
   - `decoy_engine.determinism` exports `derive_positional_indices(root, namespace, *, site, positions, pool_size)`, `PositionalPrfContext`, `positional_prf_key` and `POSITIONAL_SITES`. Revision 6.1 gave the same name, `derive_positional_indices`, to the checked entry that S2c adds in `S/generation/pool/_sampler.py`. Two functions with one name in two modules would also defeat the A16 token match. The S2c entry is now `derive_validated_positional_indices`, beside `derive_validated_indices`.
   - An unknown site gives `ValueError`, and positions that are not a one-dimensional `uint64` array give `TypeError`. The seed and namespace checks are one helper, `check_seed_and_namespace` in `S/determinism/_derive.py`, with the codes `derive` uses. S2b mirrors these in Rust.
   - The known-answer file holds key cases, index cases and refusal cases, read through a strict model in `tests/unit/determinism/test_positional_prf.py`.

   #998 waits on the owner question NTD-S2A-SECRET-CENSUS (four census rows). NTD-S2A-COMPAT-CHECKLIST is answered.
4. **S1b is still #985** (head `54df2c6a9`, open). NT-S1B-COMPAT-CHECKLIST is answered.
5. **Owner answers of 2026-12-06.**
   - NATIVE-THREADS-GEN-VALUES: move together. Masking and the generation pool pick change in the same slice, with no switch. S3 is stopped, so no slice uses the answer today. It is recorded in section 4 for a restart. The answer covers the pool pick by source value. It does not cover generated `windowed_date` values, so 1.x item 12 still needs its own answer.
   - NATIVE-THREADS-DRAW-CENSUS: approved. The new file `tests/sentry/index_draw_sites.json` may be added. S2 does not add it: the S2 guard (A16) extends an existing test, covers the three positional sites, and passed Codex on revision 6.1. A census of every HMAC index draw has no consumer while S3 is stopped. The approval stands for an S3 restart, which then needs no new sign-off for the file.
6. **The orchestrator took option (a) of revision 6.1's question 1** (dev board, 2026-12-06, tech choice): build S2a and S2b, then read speed numbers before S2c to S2e. Revision 6.1 did not say which numbers or what they decide. This revision adds the measurement S2-M (section 3) and asks the owner for the rule (section 10).
7. **Codex round 1 on revision 6.1** (`~/scratch/prs/codex-ntd-plan-r6.out`): NO-GO as written, GO for S2a, S2b and the measurement. Status here:

   | Class | Finding | Status here |
   |---|---|---|
   | V1 | S2e cannot ship before S2d. S2e sets a provider primitive that the provider base refuses until S2d extends it, and the registry builds providers at import (`S/execution/native/_draw_site_providers.py:250`, `S/execution/native/protocol/providers_base.py:161`). | Closed: the order is S2d, then S2e (section 2). S2d has a test for the import (D3). |
   | DESIGN | `--update-fingerprints` refuses the S2d golden change, because the healthcare job has a data-only digest on record (`scripts/test_flight.py:154-177`). | Closed: slice S2t adds a scoped accept for named jobs; S2d uses it and records a per-column comparison. |
   | DESIGN | Two new test modules directly in `tests/native/`, which has 140 files. | Closed: new sub-package `tests/native/positional_prf/` (section 6). |
   | 1.x | S2c did not budget the tests that use the literal `abi-4` to mean "the matching ABI". | Folded into S2c (failure mode W1, about 30 one-token edits). |
   | 1.x | A9's "at least 99% of indices change" needs a named pool size. | Folded into A9: the 99% check uses pool size 10,000; small pools use exact expected indices. |

8. **One form for every slice.** Sections 3 and 5 of revision 6.1 gave S2b to S2e as short lists. Each open slice now states its behavior, its failure modes, and its acceptance tests with the reason each is red before the code, then its files and the frozen paths it touches.

9. **Revision 7.1 (plan round 1 on revision 7, S2b and S2t only).** Dennis: GO on both, 5 low notes. Codex: NO-GO on both, one V1 finding each. All are folded in:

   | Source | Finding | Where |
   |---|---|---|
   | Codex V1 | S2b: every index case of the known-answer file has 6 positions, and the kernel encrypts in groups of 8. No test with expected values crosses a group, and the 100,000-row test compares thread counts only with each other. | S2b: failure mode B4 and the group test, on the three backends |
   | Codex V1 | S2b: the wheel smoke vector has no null, so a lost Arrow validity bitmap passes. | S2b: failure mode B5 and a null in the smoke vector |
   | Codex V1 | S2t: a writer that saves only the accepted job passes the success test and deletes the other jobs' entries. | S2t: behavior 7, failure mode T4, and the whole-map comparison |
   | Dennis low | The default jobs assert the cfg only, not that hardware AES is in use. | S2b: the backend test |
   | Dennis low | The pool check runs before the root check; a negative pool size needs a signed reader. | S2b: behavior 3 and the builder notes |
   | Dennis low | A third copy of the seed-length check in Rust. | S2b: the builder notes |
   | Dennis low | The success test does not assert the printed job name; `--job` with the write step does nothing and says nothing. | S2t: behavior 6 and 8, failure mode T5, two tests |
   | Dennis low | "A recorded job" was not defined. | S2t: behavior 4 |

## 0a. Record: what moved between revisions 5 and 6.1

1. **The branch was already at revision 5.** The request for this revision named revision 2 with only Dennis round 1 behind it. The branch held revisions 3, 4 and 5 (all 2026-12-06), anchored at `bc1fa1b51`. This revision builds on revision 5. It was committed on the branch `plan/native-threads-default-r3`.
2. **A second plan lineage exists and is not merged here.** The devloop state file `~/.local/state/devloop/decoy/plans/NATIVE-THREADS-DEFAULT.md` holds a "revision 3c" of 2026-11-29 (Dennis round 1, then Codex GO at engine `866a2217a`). It splits the work into S2a, S2b, S3a to S3d and moves `windowed_date` in S2. The branch revisions 3 to 5 were written from revision 2 without it. This revision takes two things from it: the Dennis round 1 findings (item 5) and the split of S2 into small slices. Its other choices are not carried over.
3. **S3-M ran. S3 is stopped.** Vault `10_Projects/decoy/native-threads-s3m-results-2026-12-06.md`: the Mac end-to-end gain is 0.985x at knee 4 and 0.977x at knee 10. The rule needs 1.3x in both. Section 4 has the numbers.
4. **Main moved four commits** (#983, #984, #978, #988). None touches the companion crate, `S/determinism/`, the draw-site inventory, or a positional call site. #978 edited `S/execution/native/_operator_step.py`; the file is still 600 lines and the anchors used here did not move. The ABI is still abi-4.
5. **Dennis round 1** (`~/scratch/dennis-ntd-plan-r1.md`, 5 blockers and 1 low, written against the devloop revision 3). Status in this revision:

   | # | Finding | Status here |
   |---|---|---|
   | 1 | S3 misses the oracle and reference routes | S3 is stopped. The site table in section 4 names every twin, and the reference kernel gets its own method. Kept for a restart. |
   | 2 | S2 misses the positional categorical oracle and has no entry point of its own; say where `windowed_date` goes | Closed: S2e moves the oracle branch; S2c adds `derive_positional_indices` and the kernel method. `windowed_date` is keyed on the row number, so it is not an S3 site. It stays on HMAC in V1 (section 3, "Not in S2"). Revision 5 listed it under S3; that was wrong. |
   | 3 | CMAC key size not pinned; RFC 4493 tests AES-128 only | Not closed in revision 5 (it still named RFC 4493). Fixed in section 4: AES-256, HKDF length 32, the SP 800-38B AES-256 examples as known answers. S3 is stopped, so this binds only a restart. |
   | 4 | The soft-AES flag is `--cfg aes_backend="soft"`; the test must assert the cfg | Flag closed in revision 5. The assert is added to A7. |
   | 5 | The S3 speed gate was not concrete | Closed: S3-M ran as specified. |
   | 6 (low) | `tests/unit/execution/test_r3_public_signature_freeze.py:56` pins `run_pipeline`, not `run_mask_chunked` | Confirmed at this head: the file has no `run_mask_chunked` row. Section 1 of revision 5 said otherwise. S1 shipped; a freeze test for `run_mask_chunked` is 1.x item 11. |
   | wording | "without the root the indices are indistinguishable" overclaims for `job_seed` | Fixed in section 3, "Property". |

6. **Anchors that moved or were wrong in revision 5.** The ABI constant is at `N/src/lib.rs:63`, not `:57`. The providers of the positional faker and computed sites are in `S/execution/native/_draw_site_providers_gen_pool.py:92` and `:139`, not in `protocol/providers_*.py`. The positional categorical entry of the primitive map is at `S/execution/native/_draw_site_providers.py:201` (the map starts at `:194`). The oracle faker handler calls the positional draw at `S/execution/_strategies/_faker.py:212`, and the sequential route calls it at `S/execution/_sequential_native_ops.py:437`; revision 5 named neither. Every other S2 and S3 anchor of revision 5 was checked at `82d808036` and holds.
7. **A call-site guard already exists.** `tests/native/test_draw_site_inventory_coverage.py` scans the tree for draw calls and checks that every inventory `call_site` and `mirror_call_sites` entry resolves to a function that draws. Revision 5 planned a new census file for A16 and did not use this test. S2 extends this test and adds no census file (section 3, A16). The new census is needed only for S3.
8. **S1b is in review as #985** (head `54df2c6a9`, open). It waits on the owner question NT-S1B-COMPAT-CHECKLIST. It edits `S/generation/pool/_sampler.py`, `.github/workflows/native-companion.yml`, `ci/companion-runs.toml`, `docs/compatibility-contract.md` and `tests/sentry/secret_material_census.json`, which S2 also edits. The later one rebases.
9. **Dropped from the plan as done:** S1 (#905), the S3-M measurement, the design of the S3 gate. **Dropped as stopped:** every S3 code item.
10. **Revision 6.1 (Dennis round 1 on revision 6, GO).** Four design notes are folded in: the testflight golden moves in S2d, and the `Breaking:` lines say the positional mode is the default (sections 3 and 8); the Rust known-answer test runs on aarch64 (A7, S2b); the `check-cfg` lint entry for the software-AES assert (S2b); the two run-time symbol checks, each with a red-first test (A17, S2c). Three smaller notes: the PRF refuses the inputs `derive` refuses (S2a, S2b); the CLI golden search is named in S2e; the kernel share at 1 thread (section 10).

## 1. S1: what #905 shipped

Merged 2026-12-02 as `2a3515db3`, "feat(chunked): run_mask_chunked defaults to the usable cores".

- `run_mask_chunked(..., native_threads: int | None = None)` (`S/execution/native/_chunked_entry.py`). The signature is frozen as prose in the contract (`docs/compatibility-contract.md:1104`); no freeze test pins it (section 0a, item 5, finding 6).
- One place turns `None` into a count: `mask_chunked` (`S/execution/native/chunked/_core.py`) calls `native_threads_for_run(None)`.
- A denied CPU-affinity probe gives the coded detection failure and one thread (`S/execution/pipeline/_host.py`).
- Contract entry (`docs/compatibility-contract.md:1533-1538`), changelog fragment `changelog.d/native-threads-default-s1.md`, and `tests/unit/execution/native_threads/test_chunked_default.py`.

The rest of revision 2's S1 is slice S1b (section 5), in review as #985.

## 2. Slices and order

Line counts are hand-written source plus test lines. Generated files (known-answer JSON, regenerated goldens, census rows) are not counted.

| Slice | What | Risk | Lines | Changes masked bytes | Frozen paths | Full suite | State |
|---|---|---|---|---|---|---|---|
| S1b THREADS-KNEE | knee removed, run budget, FF1 pool count, executor guard | R2 | as built in #985 | no | yes (in #985) | per #985 | in review, #985 |
| S3-M | measurement, nothing merges | R1 | n/a | no | no | no | done; result: stop S3 |
| S2a PRF-REFERENCE | Python positional PRF, known-answer file, key separation | R3 | as built in #998 | no | yes (in #998) | no | built, #998; waits on NTD-S2A-SECRET-CENSUS |
| S2b PRF-KERNEL | Rust positional PRF, `derive_position_index_batch`, three backends in CI | R3 | about 330 | no | none | no | **build-ready** when #998 is merged |
| S2t TESTFLIGHT-ACCEPT | `--accept-data-change JOB` for a deliberate golden change | R1 | about 100 | no | none | no | **build-ready** now; depends on nothing |
| S2-M | measurement of the positional draw end to end; nothing merges | R1 | measure branch, about 60 throwaway lines | no | no | no | specified; runs when S2b is merged |
| S2c PRF-WIRING | kernel method, loader and status stages, checked entry, abi-5 | R3 | about 380, plus about 30 one-token ABI edits | no | yes | yes | specified; held (see below) |
| S2d PRF-SWITCH-FAKER | positional faker and positional computed sites move; provider branch; inventory guard | R3 | about 380 | yes | yes | yes | specified; held |
| S2e PRF-SWITCH-CATEGORICAL | positional categorical moves on both routes | R3 | about 265 | yes | yes | yes | specified; held |
| S3 ROW-CMAC | source-keyed index draws move to AES-CMAC | R3 | about 2,100 in six slices if ever built | yes | yes | yes | **stopped by the rule; not built** |

Order: S2a, S2b, S2-M, then S2c, S2d, S2e in that order. S2e needs S2d (the provider branch, the family name, the route test file and the A16 guard are added in S2d). S2t depends on nothing and must be merged before S2d. One writer per worktree. S2c, S2d and S2e can be stacked and share one full suite on the top of the stack merged into main.

What "held" means: S2c, S2d and S2e wait on the S2-M record and on the owner answer NTD-S2-SWITCH-RULE (section 10, question 1). Their sections are complete, so a build can start on the day the answer allows it. S2b and S2t do not wait on that answer: neither changes a byte, and S2-M needs S2b. S2t's first consumer is S2d. It is the only reviewed way to record a deliberate value change in the testflight golden, so it is useful to any later slice that changes values, but the orchestrator may hold it until S2d is let through.

The row closes with S1b and with whatever part of S2 the rule lets through.

## 2a. Enumerations

### Exit paths

1. Normal run: the count is recorded in `quality_metrics["execution"]["native_threads"]`. Unchanged by S2.
2. S2 draws: the pool-size check and the index validation (`validated_index_array`, `S/generation/pool/_sampler.py:82-115`, and `check_pool_size`) apply unchanged. The HKDF output is fixed at 32 bytes, so no key-length error exists. A namespace over the `u32` length is refused with the existing namespace-overflow code, raised after any `except` closes.
3. Companion missing, at abi-4, or without the new symbol: status `absent`, `abi-mismatch` or `kat-corrupt` (`S/execution/native/_companion_status.py:42`); the run uses the Python reference and gives the same bytes.
4. A position outside the 64-bit domain: the existing coded refusal of `row_positions` (`S/execution/_positional_keys.py:23`), unchanged.

### Routes (S2)

- Native resident and native chunked: `run_kernel_step` calls at `S/execution/native/_operator_step.py:416` (faker) and `:460` (categorical); computed draws at `S/execution/native/draw/_computed_batch.py:152`.
- Sequential native: `S/execution/_sequential_native_ops.py:437`.
- Oracle (Python handlers): `S/execution/_strategies/_faker.py:212`, `S/execution/_strategies/_faker_positional.py:137`, `S/execution/_strategies/_categorical.py:284-310`.
- Out-of-core: no positional draw of its own. Out-of-core categorical refuses the positional mode (`S/execution/out_of_core/_mask_group_b.py:378-382`). The out-of-core native faker declines the positional mode (`S/execution/out_of_core/_faker_native.py:97`), so the Python handler draws there.
- Providers: the draw-site registry builds every provider at import (`S/execution/native/_draw_site_providers.py:250`), so a provider change is live on every route at once.
- Generation: no generation code calls a positional draw (`positional_key_array` has callers only under `S/execution/`). S2 changes no generated value.

### FK shapes

- S2: positional draws are keyed by row position and are not joinable by design. No FK reads them.
- S3: stopped. The FK risk it carried (a parent and a child on different routes) does not arise.

### Fields

- S2d changes positional faker columns and positional computed integer and choice columns.
- S2e changes positional categorical columns.
- Nothing else changes. Deterministic columns, uuid draws, `windowed_date`, vaults, tokens and FF1 keep their bytes.

### Output surfaces

- Masked bytes: as in Fields.
- Draw-site inventory: the family of each moved site changes; the pinned catalogue is updated in the slice that moves the site.
- Companion ABI string: abi-4 to abi-5 in S2c.
- `lock/v1` probe digest: unchanged (`S/support/_probe.py` draws only hash and FPE values).

## 3. S2 POSITIONAL-PRF

### What it does

- `index = u64_be(AES-256_K(u64_be(code) || u64_be(position))[0:8]) mod pool_size`.
- `K = HKDF-SHA256(salt = "decoy-engine/positional-prf/v1", ikm = root, info = u32_be(len(ns_utf8)) || ns_utf8, L = 32)`. `root` is the site's current entropy root from the inventory. The key schedule is built once per (root, namespace) per batch call.
- `ns_utf8` is the namespace encoded once as UTF-8, and the prefix is its byte count: Python `len(ns.encode("utf-8"))`, Rust `str::len()`. The known-answer file pins the key and the indices for the multibyte namespace `café.地区`, the fixture of the existing index vectors (`N/vectors/generate_derive_index_kat.py`).
- `position` is the full-table row number that `row_positions` gives today (`S/execution/_positional_keys.py:23`), gate positions included. `positional_key_array` (`:55`) already returns it as a `uint64` array, and the new kernel entry takes that array as it is. Null rows, the pool-size check and the index validation do not change.
- `code` comes from one table, `POSITIONAL_SITES` in `S/determinism/_positional_prf.py` (S2a). It is never derived from a string at run time. The two shared draw functions take the site as a required keyword, so a caller cannot omit it.

| Site (inventory id) | `code` | `root` | Native draw | Oracle twin | Slice |
|---|---|---|---|---|---|
| `mask.faker_nondeterministic` | 1 | `job_seed` | `sample_faker_array_positional`, `S/execution/native/_operator_step.py:144`, kernel call `:191`; callers `:416` and `S/execution/_sequential_native_ops.py:437` | `positional_pool_indices`, `S/execution/_strategies/_faker_positional.py:62-84`; caller `S/execution/_strategies/_faker.py:212` | S2d |
| `mask.faker_computed_position` | 3 | `job_seed` | `S/execution/native/draw/_computed_batch.py:152` (through `sample_faker_array_positional`) | `computed_mask_draw`, `_faker_positional.py:137` (through `positional_pool_indices`) | S2d |
| `mask.categorical_nondeterministic` | 2 | `mask_key` | `native_categorical_positional`, `S/execution/native/_categorical_ext.py:152`, kernel call `:187`; caller `_operator_step.py:460` | the positional branch of `CategoricalStrategyHandler.run`, `S/execution/_strategies/_categorical.py:284-310`. No out-of-core twin. | S2e |

Not in S2 (all stay on HMAC):

- `mask.faker_computed_uuid_position` (`_computed_batch.py:164-171`, `_faker_positional.py:129-132`). Its value is a hash-kernel token.
- `mask.windowed_date` (`_draw_offsets`, `S/transforms/windowed_date.py:256`, draw at `:296`). It is keyed on `2 * row + k`, so it is a positional draw. It is Python only, and generation calls the same transform, so moving it would change generated dates. It is 1.x item 12.
- Every source-keyed site, vaults, tokens, FF1.

Property (uniformity and separation): under one key, AES-256 is a permutation of the block, so distinct (code, position) pairs give distinct blocks, and the index is the block's first 8 bytes reduced modulo the pool size, with a bias of at most `pool_size / 2^64`. Distinct namespaces and distinct primitives get independent keys. Secrecy of the indices is as today and no stronger: it rests on the root, and `job_seed` is 8 bytes and is not a secret key. For a 32-byte `mask_key` root the indices are indistinguishable from uniform up to `q^2 / 2^129`.

### Failure modes of S2 as a whole (V1 blockers; each has a test)

- **P1 route split.** A site moves on the native route and not on its oracle twin. The same column then gives different values by route, and by host when the companion is missing. Closed by: each table row moves in one PR; A9 compares the routes per site; A16 guards the call sites.
- **P2 old companion.** A companion at abi-4, or one without the new symbol, is used with the new engine. Closed by: the positional PRF is a new kernel entry with its own known-answer check, and the ABI is abi-5 (S2c). The old companion reports `abi-mismatch` (`S/execution/native/_companion_status.py:326`, `:336`), the table downgrades to the oracle, and the Python reference gives the same bytes. A17.
- **P3 key reuse across primitives or namespaces.** Closed by the distinct salt and the length-prefixed `info`; A8 (in #998).
- **P4 backend difference.** AES-NI, ARMv8 and the software path disagree. Closed by A7 on three backends.
- **P5 position domain.** Gate positions or chunk offsets change the draw. Closed by keeping `row_positions` as the only source of positions; A9.
- **P6 key or position in an error or a log.** Closed by coded errors raised after the `except` closes, and census rows; A7.
- **P7 half-wired kernel.** A bound wrapper or an injection point passes a kernel object that lacks the new method, and the run fails with `AttributeError` after output started. Closed by A17.

The slices below add their own failure modes (B, W, T, D and E numbers).

### Acceptance tests of S2 as a whole

Each slice lists the tests it owns and why each is red before the code. The definitions:

- **A7 known answers and backends** (Python part in #998; Rust part S2b). The fixed vectors of `N/vectors/positional_prf_kat.json` (roots of 8 and 32 bytes, the multibyte namespace, codes 1 to 3, positions 0, 1, 2^32, 2^64-1, pool sizes 1, 7, 10,000, 2^31) give the same indices in Rust, in Python, and in a third computation built from `cryptography` AES-ECB and HKDF directly. The Rust test runs on x86_64 AES-NI, on aarch64 ARMv8, and on a software build. Each run asserts its backend. The three runs are required, with no `continue-on-error`. Errors carry no exception context and no key, root or position.
- **A8 key separation** (in #998).
- **A9 route parity and keyed-ness** (S2d for codes 1 and 3, S2e for code 2). Per site: the oracle and every native route the site has (resident, chunked, sequential) give identical bytes; identical across thread counts {1, 2, 4, None}; identical at chunk offsets 0 and 4,096 of 10,000 rows against the whole table, with and without a `when:` gate; identical with the companion disabled. The expected values are the PRF known answers, so the test is red before the switch. Keyed-ness: with pool size 10,000, a second root changes at least 99% of 10,000 indices (99.99% is expected), and a second namespace does the same. For pool sizes 1 and 7 the test compares exact expected indices and makes no percentage claim. Chi-square over 10^6 draws into 100 buckets passes at p > 0.001.
- **A10 speed** (S2b record; not a CI test). Positional draw at 1 thread at most 40 ns/row in Rust and 60 ns/row in the Python reference, per backend, with the key schedule built once per batch. The record also gives the HMAC index kernel figure on the same host.
- **A15 inventory and controls** (S2d, S2e). Each moved inventory entry carries the family `position_keyed_aes`, and the pinned catalogue test (`tests/native/test_draw_sites_catalogue_pinned.py`) is updated in the same PR. The goldens of every site not moved in that PR are byte-identical, the computed uuid positional draw and `windowed_date` included.
- **A16 call-site guard** (S2d; no new census file). An extension of `tests/native/test_draw_site_inventory_coverage.py`. `ENTRY_DRAW_TOKEN` (`:359`) gains the spellings `derive_validated_positional_indices(`, `derive_positional_indices(` and `derive_position_index_batch(`. A "leaf" is a function under `src/decoy_engine/` that calls one of those three names, found by the test's own walk. The modules that define the entry are not leaves: `determinism/_positional_prf.py`, `execution/native/_index_ext.py`, `execution/native/_companion_status.py`, `generation/pool/_sampler.py`. Four rules:
  1. A leaf holds no HMAC index spelling (`derive_index(`, `derive_index_batch(`, `derive_validated_indices(`, `derive_pool_indices(`).
  2. Every inventory entry of family `position_keyed_aes` names, in `call_site` or `mirror_call_sites`, a function that is a leaf or calls a leaf by name.
  3. Every leaf is reached that way by at least one such entry.
  4. No entry of another family names a leaf.

  Mutations that must turn it red: call `derive_index` in the positional categorical function (rule 1); put `positional_pool_indices` back on `derive_validated_indices` (rule 2); add an unlisted function that calls `derive_validated_positional_indices` (rule 3). The guard does not census the HMAC sites or inline reductions; that is the S3 form (section 4).
- **A17 kernel entry wiring** (S2c). Defined in the S2c section.

### Slices

Every open slice below has the same parts. "Red before" is the reason the test fails on the slice's base, which the builder shows before writing the code. No test runs on the devbox; the builder follows `TEST-RUNBOOK.md` for the node.

#### S2a PRF-REFERENCE (built, #998; record only)

- Behavior, as built: `decoy_engine.determinism` exports `derive_positional_indices`, `PositionalPrfContext`, `positional_prf_key` and `POSITIONAL_SITES`. No run calls them. No masked or generated byte changes.
- Failure modes: P3, P6. Tests: A7 (Python and the third computation), A8, in `tests/unit/determinism/test_positional_prf.py`.
- Files: `S/determinism/_positional_prf.py` (new), `S/determinism/__init__.py`, `S/determinism/_derive.py` (the shared check helper), `S/contracts/stability.py` (one `DERIVATION_LABELS` row), `docs/compatibility-contract.md` (the label in section 3.3), `N/vectors/generate_positional_prf_kat.py` and `N/vectors/positional_prf_kat.json`, the secret-material census and its baseline, a changelog fragment.
- Frozen paths: yes. `S/determinism/` and `S/contracts/stability.py`.

#### S2b PRF-KERNEL (about 330 lines; no byte change; needs #998 merged for the known-answer file; no full suite)

Behavior:

1. The companion exports a new function, `derive_position_index_batch(positions, *, root, namespace, code, pool_size, native_threads=None)`. `positions` is a `uint64` Arrow array. The result is a `uint64` Arrow array of the same length, and a null position gives a null index, as `derive_index_batch` does (`N/src/arrow_ffi.rs:369`).
2. For every index case of `N/vectors/positional_prf_kat.json` the function gives the file's indices.
3. It refuses what the Python reference refuses, with the same codes: a root that is not 8 or 32 bytes, an empty namespace (`N/src/derive.rs:150-160`), and a pool size the existing pool guard refuses. The file's refusal cases are the list. The order is the reference's order, which is not the order of `derive_index_batch`: the pool size is checked first, so an invalid pool size wins over a bad root (the file's case `pool_invalid_beats_root`).
4. The output does not depend on `native_threads`.
5. Nothing else changes. The ABI stays abi-4, every existing entry gives its current output, and the engine does not call the new function.

Failure modes:

- P4 (a backend disagrees) and P6 (a root or a position in an error).
- **B1 a test that did not run.** The software job or the macOS job passes because it compiled and ran zero positional tests. Closed by running the test target by name; `cargo test --test kat_positional` fails when the target is missing.
- **B2 the range split changes the draw.** A split by thread count gives a different index for a row. Closed by the thread test below.
- **B3 the PyO3 wrapper is not covered.** `cargo test --no-default-features` does not build the Python entry, so a wrong keyword or a wrong array type would wait until S2c. Closed by a vector in the wheel smoke script.
- **B4 the group of 8 is wrong and no test sees it.** Every index case of the file has 6 positions, so the known-answer test never fills one group of 8 and never meets the tail after a group. A fault in the group path or in the tail would pass, and the 100,000-row thread test would pass too, because every thread count has the same fault. Closed by the group test below, which has expected values.
- **B5 a lost validity bitmap.** The wrapper returns indices for null positions, or returns nulls in the wrong rows. Closed by a null in the smoke vector.

Acceptance tests, written first:

| Test | Asserts | Red before |
|---|---|---|
| `N/tests/kat_positional.rs::kat_indices_match_the_shared_file` | A7: every index case of the file | `positional.rs` does not exist; the target does not compile |
| `kat_positional.rs::refusals_match_the_shared_file` | behavior 3, and no root or position in the error text | same |
| `kat_positional.rs::group_of_eight_and_tail_match_the_shared_file` | B4: the 6 positions of a pool-10,000 index case, repeated three times, give that case's 6 expected indices repeated three times. 18 positions are two full groups and a tail of 2. The same check with the 6 positions alone, with 8 and with 9 covers the edges of one group. Runs on the three backends, because the three CI runs execute the whole target | same |
| `kat_positional.rs::backend_is_the_one_this_job_names` | in the software job, `cfg!(aes_backend = "soft")`. In the default jobs, its negation, and also that hardware AES is present at run time: `is_x86_feature_detected!("aes")` on x86_64 and `std::arch::is_aarch64_feature_detected!("aes")` on aarch64. A default job on a runner without hardware AES fails; it does not pass as a second software run | same |
| a test beside `derive_index_thread_count_never_changes_output` (`N/src/batch/tests.rs`) | behavior 4: 100,000 positions at counts {1, 2, 4, 8} | the function does not exist |
| a positional vector in `N/scripts/parity_smoke.py`, with one null among the positions | B3 and B5: the built wheel gives the file's indices through the Python entry; the result is null at the null position and nowhere else | the wheel has no such symbol |
| CI: software step `env RUSTFLAGS='--cfg aes_backend="soft"' cargo test --locked --no-default-features --test kat_positional` in job `companion-rust-lint` (beside `.github/workflows/native-companion.yml:298-300`) | A7 on the software path; B1 | the step does not exist |
| CI: `cargo test --locked --no-default-features --test kat_positional` in job `companion-wheel-macos` (`native-companion.yml:215`) | A7 on aarch64; B1. The job builds a wheel and runs no `cargo test` today | the step does not exist |

A10 is a record in the slice record, measured on the Dell and through the macOS CI leg, not a CI test.

Files:

- New `N/src/positional.rs` (about 110: `PositionalPrfContext`, block encryption in groups of 8); `N/src/lib.rs` (2).
- `N/src/arrow_ffi.rs` (about 50: the function beside `derive_index_batch` at `:369`, registered beside `:630`, reusing the range split of `N/src/batch/index.rs`). The file is 634 lines; it is Rust, so the Python module-size sentry does not apply.
- New `N/tests/kat_positional.rs` (about 115, beside `kat_derive.rs`, reading the file as `kat_derive.rs:50` does); the thread test (about 15); `N/scripts/parity_smoke.py` (about 20).
- `N/src/derive.rs` (net about zero): one helper for the seed-length check, used by the two places that hold it today (`:150`, `:203`) and by `positional.rs`. A third copy of `SEED_LENGTHS.contains` is not added. The codes and the output of `derive` do not change; `kat_derive.rs` is the control.
- `N/Cargo.toml` (3): a `[lints.rust]` entry `unexpected_cfgs = { level = "warn", check-cfg = ['cfg(aes_backend, values("soft"))'] }`, because `cfg!(aes_backend = "soft")` otherwise trips `unexpected_cfgs` under `cargo clippy -- -D warnings` (`native-companion.yml:292-294`).
- `.github/workflows/native-companion.yml` (about 30: the two steps); `ci/companion-runs.toml` if the audit asks for a row. #985 also edits these two files; the later PR rebases.
- A changelog fragment.

Builder notes:

- The test reader takes `pool_size` as a signed 64-bit integer. The file has a refusal case with pool size -5, and an unsigned field fails to parse it.
- The order of checks is behavior 3. Copying the order of `derive_index_batch` (key first) fails the case `pool_invalid_beats_root`.
- The known-answer file is not edited in this slice. The group test builds its input from a case the file already has.

Frozen paths: none.

Tests to run: `cargo test` in both configurations on the Dell; the companion workflow on the PR. No engine suite.

#### S2t TESTFLIGHT-ACCEPT (about 100 lines; no engine code; depends on nothing)

Why: `scripts/test_flight.py --update-fingerprints` refuses to write the golden when a recorded data-only digest moved (`scripts/test_flight.py:154-177`, `check_data_digests` at `testflight/_fingerprint.py:134`). That refusal is correct for an unexplained change and it stays. S2d changes values on purpose, and no reviewed way to record that exists. Its first consumer is S2d.

Behavior:

1. A new option `--accept-data-change JOB`, which may be given more than once and is valid only with `--update-fingerprints`.
2. For a job named by the option, a moved data-only digest is not a refusal. Every other refusal stays for that job: the suite must pass, and the job must have a fresh digest.
3. For every job not named, all refusals stay as they are today.
4. A name that is not a recorded job is a refusal, so a typing error cannot pass. A recorded job is a job with a data-only digest in the stored golden, which is the map `load_golden_data()` returns.
5. A named job whose data-only digest did not move is a refusal, so a stale option is not carried in a command.
6. The run prints each accepted job by name. It prints no value.
7. A successful write changes two entries per accepted job, its combined digest and its data-only digest, and nothing else. Every other entry of the golden file is the same as before the write, and no entry is added or removed.
8. `--job` with `--update-fingerprints` is a refusal with a message, with or without the new option. Today the write step is inside the full-suite branch (`scripts/test_flight.py:139-143`), so a single-job run with the write flag exits without writing and without saying so.

Failure modes:

- **T1 the accept is too wide.** One option lets every job's data change through. Closed by behavior 3 and its test.
- **T2 the accept is silent.** A golden changes and the output does not say which job was accepted. Closed by behavior 6.
- **T3 the option works without the write step.** A normal check run with the option passes a moved digest. Closed by behavior 1: the check path does not read the option.
- **T4 the write drops the other jobs.** A writer that saves only the accepted job's entries records the right digests for that job and deletes the rest of the golden. A test that reads back only the accepted job passes. Closed by behavior 7 and the whole-map comparison.
- **T5 a write that did nothing reads as done.** `--job X --update-fingerprints --accept-data-change X` exits 0 and the golden is unchanged. Closed by behavior 8.

Acceptance tests, written first, beside the re-record tests of `testflight/test_fingerprint_gate.py:259-311` and using their harness:

| Test | Asserts | Red before |
|---|---|---|
| `test_accepted_job_data_change_is_recorded` | behavior 2, 6 and 7, T2 and T4. The test loads the whole golden map before the write and builds the expected map from it, with only the accepted job's two digests replaced. After the write, the whole stored map equals the expected map: same keys, same values. The output names the accepted job and holds no digest and no cell value | the option does not exist |
| `test_single_job_run_with_the_write_step_is_refused` | behavior 8, T5: non-zero exit, a message, the golden untouched | the run exits 0 and writes nothing |
| `test_other_job_data_change_still_refused` | behavior 3, T1: with job A accepted and job B also moved, the write is refused and the golden is untouched | same |
| `test_unknown_accepted_job_is_refused` | behavior 4 | same |
| `test_accepted_job_without_a_change_is_refused` | behavior 5 | same |
| `test_accept_needs_the_write_step` | behavior 1, T3 | same |

Files: `scripts/test_flight.py` (about 25), `testflight/_fingerprint.py` (about 10), `testflight/test_fingerprint_gate.py` (about 60), the re-record paragraph of `docs/acceptance-test-flight.md` (about 5), a changelog fragment.

Frozen paths: none.

Tests to run: `testflight/test_fingerprint_gate.py`.

#### S2-M: the positional draw measured end to end (nothing merges; runs when S2b is merged)

A10 gives kernel time only. S3-M showed that kernel time does not tell the end-to-end gain. S2-M uses the S3-M method on the positional draw.

- Workload: 10,000,000 rows, 4 columns (an id passthrough and 3 faker columns in the default positional mode, pool 10,000), Parquet to Parquet, one `run_pipeline` call. Baseline and candidate read the same input file.
- One wheel, built from `main` after S2b, serves both sides. Baseline: the engine at that `main`. Candidate: a measure branch `measure/native-threads-s2m` whose only change is that `sample_faker_array_positional` (`_operator_step.py:191`) calls the new companion function directly. The oracle twins are not switched, so a run is valid only with zero oracle fallbacks, and no parity test runs on the branch. The branch is never merged.
- Wheels: `native-companion.yml` by `workflow_dispatch` on `main`, cp312, as S3-M did (section 4, and the S3-M record for the steps on the Mac). Each venv must report the companion as `present-ok` before timing.
- Per node (Mac, the gate node; Dell): kernel ns/row at 1 thread, and end-to-end wall time at 1 thread, at 4 threads and at the usable cores (10 on the Mac, 26 on the Dell, set through `DECOY_NATIVE_MASK_THREAD_KNEE` if S1b is not merged yet). One warm-up, then 5 runs; median, minimum and maximum; run again when the spread is above 10%. The Mac runs take the pytest lock.
- Correctness guard: same row count and schema; the three masked columns equal the PRF known-answer function on the first 1,000 rows.
- Record: vault `10_Projects/decoy/native-threads-s2m-results-<date>.md`, with the wheel hashes, the companion status and the fallback count. The numbers go to the owner with question 1 of section 10.

Expected, stated before measuring. This is an estimate from the S3-M record, not a measurement. On the Mac the HMAC index kernel took 155.7 ns/row, which is 4.67 s of the 10.37 s one-thread run for three keyed columns. If the positional PRF meets its 40 ns/row budget and the kernel scales with threads:

| Mac setting | Baseline s (S3-M) | Estimated gain | Gain if the draw cost nothing |
|---|---|---|---|
| 1 thread | 10.37 | about 1.50x | 1.82x |
| 4 threads | 6.97 | about 1.14x | 1.20x |
| 10 threads (the default after S1b) | 6.59 | about 1.06x | 1.08x |

So S2 is likely to help a one-thread or capped run and to change little at the default thread count. On the Dell, which has no SHA hardware, the gain is likely larger.

#### S2c PRF-WIRING (about 380 lines, plus about 30 one-token ABI edits; no byte change; needs S2a and S2b; full suite: yes, the ABI pin moves)

Behavior:

1. `IndexDerivationKernel` (`S/execution/native/_index_ext.py:80`) has a second method, `derive_position_index_batch(positions, *, root, namespace, site, pool_size, native_threads=None)`. The compiled wrapper (`:114`) turns `site` into its code through `POSITIONAL_SITES` and calls the companion function. The reference (`:274`) calls `decoy_engine.determinism.derive_positional_indices`. Both give the known-answer indices. `derive_index_batch` on both (`:123`, `:282`) and `INDEX_KAT` (`:66`) are not changed.
2. `load_compiled_index_kernel` (`:163`) fails with its "companion too old" message when the companion has no `derive_position_index_batch`, and fails when the new known-answer vector (`POSITION_INDEX_KAT`) is wrong. Its callers already downgrade to the oracle on a failed load (`S/execution/native/_dispatch.py:182`).
3. `native_companion_status` (`S/execution/native/_companion_status.py:276`) is never `present-ok` when the new entry is missing or wrong: a new `_probe_position_index_kat` beside `_probe_index_kat` (`:153`) gives `kat-corrupt`.
4. The ABI is `decoy-native-abi-5` in three places together: `N/src/lib.rs:63`, `N/scripts/parity_smoke.py:43`, `S/execution/native/_crypto_ext.py:389`. A companion at abi-4 reports `abi-mismatch`. The companion version moves from 0.2.0 (`N/Cargo.toml:3`). The abi-3 to abi-4 change (#867, `6603fd89f`) is the template for the full edit list.
5. `S/generation/pool/_sampler.py` has a checked entry `derive_validated_positional_indices(positions, *, root, namespace, site, pool_size, kernel=None, native_threads=None)` beside `derive_validated_indices` (`:120`). It picks the compiled or the reference kernel as `:138` does, and it reuses `check_pool_size` and `validated_index_array` (`:82`). Its first callers are in S2d; S2c tests it directly.
6. `BoundFakerKernel.bind` (`S/execution/native/draw/_kernels.py:43-53`) binds the reference when the kernel it is given has no `derive_position_index_batch`.
7. No masked byte changes. No production call site uses the new method or the new entry.

Failure modes:

- P2 and P7.
- **W1 ABI test fixtures.** 16 test files hold the literal `abi-4` (36 places; `tests/native/test_index_ext.py:261` and `tests/native/test_crypto_ext_loader.py:281` among them). Where the literal means "the matching ABI", the test takes the mismatch branch after the bump and no longer reaches its own assertion. Closed by: those fixtures import `_EXPECTED_ABI_VERSION` instead of a literal, so the next bump needs no edit; a test that means "a stale wheel" keeps an explicit old literal. The builder sorts the 36 places into the two kinds and lists them in the slice record.
- **W2 engine and companion out of step.** A host with the new engine and the published abi-4 wheel runs every native table on the oracle: the same bytes, lower speed. This is the designed fallback. The run records the companion status, and the changelog fragment says the companion must be updated with the engine.
- **W3 a partial wheel.** A wheel with the abi-5 tag and no new entry. Closed by the symbol check of behavior 2.

Acceptance tests (A17), written first, in the new `tests/native/positional_prf/test_wiring.py`:

| Test | Asserts | Red before |
|---|---|---|
| `test_reference_method_matches_the_kat` | behavior 1, reference | the method does not exist |
| `test_compiled_method_matches_the_kat` (companion lane, must not skip) | behavior 1, compiled | same |
| `test_loader_refuses_a_companion_without_the_symbol` | behavior 2, W3: a stub module without the symbol gives the "too old" error | the loader accepts the stub |
| `test_loader_refuses_a_wrong_position_vector` | behavior 2 | the loader accepts it |
| `test_status_is_not_ok_without_the_entry` and `..._with_a_wrong_vector` | behavior 3 | status is `present-ok` |
| `test_chunked_preflight_runs_the_position_stage_before_the_first_chunk` | the chunked route loads its kernel before any output (`S/execution/native/_chunk_masking.py:109-112`) | the stage does not exist |
| `test_checked_entry_matches_the_kat_and_validates` | behavior 5: known-answer indices; an out-of-range index from a stub kernel is refused | the entry does not exist |
| `test_bind_uses_the_reference_for_a_kernel_without_the_method` | behavior 6, P7. Shown red first: without the check, the stub gives `AttributeError` at the first positional draw | `bind` keeps the stub |
| one test per injection point of the list below | P7: a stub kernel without the method gives a downgrade or the reference, never `AttributeError` | the stub is accepted |
| `tests/native/test_parity_smoke_abi_sync.py`, `tests/native/test_native_ext_abi.py` (existing) | behavior 4, at abi-5 with the matching wheel | they pin abi-4 |

A kernel that lacks the new method is caught in two named places and nowhere later: the symbol check of the loader, and the check in `bind`.

Injection points that receive the kernel object:

- `S/generation/pool/_sampler.py:52-78` (the cached compiled kernel and the reference kernel).
- `S/execution/native/_dispatch.py:546` (resident and chunked native route; downgrade through `_downgrade_to_oracle`, `:182`).
- `S/execution/_sequential_native.py:146-147` (`BoundIndexKernel` for the sequential route).
- `S/execution/physical/_shadow_batch_runner.py:163`.
- `S/execution/out_of_core/_hash_run.py:277-279` (`BoundIndexKernel`, defined at `S/execution/out_of_core/_categorical_native.py:51`; it holds the kernel object and forwards nothing by name).
- `S/execution/native/draw/_kernels.py:51-53` (`BoundFakerKernel`, compiled or reference).
- The chunked preflight (`S/execution/native/_chunk_masking.py:109-112`).

Files:

- `S/execution/native/_index_ext.py` (about 110; 336 lines today, so it stays under 600).
- `S/execution/native/_companion_status.py` (about 40; 433 lines today).
- `S/generation/pool/_sampler.py` (about 35; 543 lines today). #985 edits the same file; the later PR rebases.
- `S/execution/native/draw/_kernels.py` (about 8).
- The ABI string in the three places (6) and the companion version.
- New `tests/native/positional_prf/__init__.py` and `test_wiring.py` (about 190).
- The W1 edits (about 30 one-token edits in up to 16 files).
- Secret-material census rows for each new function that takes the root (generated), a contract entry for abi-5, a changelog fragment.

Frozen paths: yes. `S/execution/native/_index_ext.py`, `_companion_status.py`, `_crypto_ext.py` and `draw/_kernels.py` (prefix `S/execution/`), and `S/generation/pool/_sampler.py` (prefix `S/generation/`). No frozen output changes.

Size rule: if the hand-written lines pass 400, the checked entry of behavior 5 and its test (about 65) move to the first commit of S2d.

Census: S2c, S2d and S2e add secret-material census rows, as S2a did, and census growth needs the owner's sign-off. The builder of S2c lists the expected rows of all three slices in one dev-board question, so the three PRs do not each wait.

Tests to run: the new file, `tests/native/test_derive_index_kat.py`, the two ABI tests, the W1 files, then the full suite with the companion-present lane.

#### S2d PRF-SWITCH-FAKER (about 380 lines; `Breaking:`; needs S2c and S2t; full suite: yes, masked bytes and goldens move)

Behavior:

1. A positional faker column (`mask.faker_nondeterministic`, code 1) and a positional computed integer or choice column (`mask.faker_computed_position`, code 3) take their pool index from the positional PRF. The values equal the PRF known answers on every route the site has: native resident, native chunked, sequential native, the oracle, and out-of-core (where the Python handler draws, because the out-of-core native faker declines the positional mode, `S/execution/out_of_core/_faker_native.py:97`).
2. The values are the same at every thread count, at every chunk offset, with and without a `when:` gate, with the companion present, absent, at abi-4, or without the new symbol.
3. `positional_pool_indices` and `sample_faker_array_positional` take the site as a required keyword. A call without it is a `TypeError` at the call.
4. Nothing else moves: deterministic columns, the computed uuid positional draw, `windowed_date`, generated values, and positional categorical columns (still HMAC on every route until S2e) keep their bytes.
5. The inventory entries of the two sites carry the family `position_keyed_aes`, and their providers reproduce the new values through a new primitive value `position_index`.
6. The testflight golden of `a_healthcare_claims` changes, and only in the columns `name` and `email`. The other five jobs keep both digests.

Failure modes:

- P1 and P5.
- **D1 one twin left behind.** One of the five callers still reaches the HMAC draw. Closed by behavior 3 (the old call no longer type-checks or runs), by A9 per route, and by A16 rules 1 and 2.
- **D2 the golden change hides another change.** The re-record accepts a change in a column that S2d did not mean to move. Closed by the per-column comparison below and by S2t's scope: only `a_healthcare_claims` is accepted, so a moved digest in any other job is still a refusal.
- **D3 the provider registry fails at import.** The registry builds every provider at import (`S/execution/native/_draw_site_providers.py:250`), and the provider base refuses an unknown primitive (`S/execution/native/protocol/providers_base.py:161`). Closed by adding the `position_index` branch in this slice, before S2e uses it for the categorical site, and by the import test.
- **D4 a caller passes the wrong site.** The computed draw passes code 1. Closed by A9, whose expected values are per code, and by the site table test of #998.

Acceptance tests, written first. New file `tests/native/positional_prf/test_routes.py`; the A16 rules go into `tests/native/test_draw_site_inventory_coverage.py`.

| Test | Asserts | Red before |
|---|---|---|
| `test_routes.py::test_faker_positional_equals_the_prf_on_every_route` | A9 for code 1: behavior 1 and 2 | every route gives HMAC values |
| `test_routes.py::test_computed_positional_equals_the_prf_on_every_route` | A9 for code 3; D4 | same |
| `test_routes.py::test_second_root_and_namespace_change_the_draw` | A9 keyed-ness at pool size 10,000; exact indices for pools 1 and 7 | the expected values are PRF values |
| `test_routes.py::test_positional_draw_is_uniform` | chi-square, 10^6 draws, 100 buckets | passes before too; it is a property check, not a switch check |
| `test_routes.py::test_site_keyword_is_required` | behavior 3 | the functions take no site |
| `test_routes.py::test_catalogue_imports_with_position_index` | D3: the determinism catalogue imports, and both providers give the known answers | the base refuses `position_index` |
| A16 rules 1 to 4, with the three mutations | P1, D1 | no entry has the family; rule 2 has nothing to check and rule 3 finds unlisted leaves once the code moves |
| A15: the pinned catalogue and the goldens of the unmoved sites | behavior 4 and 5 | the catalogue pin names the old family |
| `testflight/test_fingerprint_gate.py` (existing) | behavior 6 | the stored digests are the HMAC ones |

Testflight golden, step by step (D2). `testflight/jobs/a_healthcare_claims/manifest.yaml:155-164` has faker `name` and `email` columns with no `deterministic` key, and the default is `False` (`S/config/_tables.py:90`).

1. On the test node, run `python scripts/test_flight.py --update-fingerprints` on the S2d head against the old golden. It must refuse, and it must name `a_healthcare_claims` only. The slice record holds that output.
2. Run the healthcare job on the S2d base and on the S2d head and compare the outputs column by column. The record names every column that differs. Any column other than `name` and `email` blocks the PR.
3. Run `python scripts/test_flight.py --update-fingerprints --accept-data-change a_healthcare_claims` and commit `testflight/golden_fingerprints.json`. The diff must change the two keys of that job and no other key.
4. `python scripts/test_flight.py` exits 0 on the head.

Files, source (about 90):

- `positional_pool_indices` (`S/execution/_strategies/_faker_positional.py:62-84`) calls `derive_validated_positional_indices`.
- `sample_faker_array_positional` (`S/execution/native/_operator_step.py:144`) calls the kernel method at `:191`. The file is 598 lines and the soft limit is 600, so the edit there is net zero or the slice adds a census entry (`tests/sentry/test_module_size.py`).
- The five callers pass the site: `S/execution/_strategies/_faker.py:212`, `_faker_positional.py:137`, `_operator_step.py:416`, `S/execution/_sequential_native_ops.py:437`, `S/execution/native/draw/_computed_batch.py:152`.
- Inventory entries `mask.faker_nondeterministic` (`S/execution/native/_draw_sites_gen_pool.py:99`) and `mask.faker_computed_position` (`:158`): family and derivation text. The family name joins `FAMILIES` (`S/execution/native/_draw_site_types.py:24`).
- Providers `FakerNondeterministicProvider` and `FakerComputedPositionProvider` (`S/execution/native/_draw_site_providers_gen_pool.py:91`, `:136`) take `position_index`, with one branch beside `derive_index` in `SourceKeyedHmacProvider` (`S/execution/native/protocol/providers_base.py:161`, `:184-187`).
- Contract entry and `changelog.d/` fragment with the `Breaking:` line (section 8).

Files, tests (about 290): `test_routes.py` (about 100); the A16 rules (about 70); edits to the tests that pin these sites (about 120): `tests/native/test_chunked_nondet_faker_step.py`, `test_chunked_nondet_faker_admission.py`, `test_c8_iii_d2_native_positional_when.py`, `test_r1b_operator_step.py`, `test_determinism_goldens.py`, `test_draw_site_providers_golden.py`, `test_draw_sites_catalogue_pinned.py`, `tests/parity/test_faker_default_pool.py`, `test_faker_native_widen.py`, `test_phase_d_faker_seq.py`, `test_phase_d_faker_seq_real.py`, `tests/physical/test_unified_slice_positional.py`, `tests/unit/execution/test_c1b_i_route_regression.py`. Two of these are over 800 lines already (`test_chunked_nondet_faker_admission.py`, `test_determinism_goldens.py`); edits there replace values and add no lines.

Frozen paths: yes. Every source file above is under `S/execution/`. The frozen output that changes is the masked value of the two sites; it is named on the `Breaking:` line and in the contract entry.

Size rule: codes 1 and 3 share both draw functions, so they move in one PR. If the edits to existing tests pass 150 lines, the A16 rules (about 70) go into a second PR stacked on this one, and S2e waits for it.

Cross-repo: CLI tests that pin a moved value fail on the engine re-pin. Before the PR, the builder searches the CLI repo for tests that pin a default-mode faker value and names them in the slice record.

Tests to run: the new file, the edited files, the coverage and catalogue tests, `testflight/test_fingerprint_gate.py`, then the full suite on the stack top with the companion-present and companion-absent lanes.

#### S2e PRF-SWITCH-CATEGORICAL (about 265 lines; `Breaking:`; needs S2d; full suite: yes, shared with S2d when stacked)

Behavior:

1. A positional categorical column (`mask.categorical_nondeterministic`, code 2, root `mask_key`), uniform or weighted, takes its draw from the positional PRF. The values equal the PRF known answers on the native routes (through `native_categorical_positional`) and on the oracle.
2. The same invariance as S2d, behavior 2.
3. A deterministic categorical column keeps its bytes on every route, and out-of-core categorical still refuses the positional mode (`S/execution/out_of_core/_mask_group_b.py:378-382`).
4. The oracle's positional draw is its own function. The deterministic loop keeps `derive_index` and holds no positional draw.
5. The inventory entry carries the family `position_keyed_aes`. Its `call_site` is the new oracle function and its mirror is `_categorical_ext.py::native_categorical_positional` (today it names `run_kernel_step`). The primitive map gives the site `position_index`.

Failure modes:

- P1 and P5.
- **E1 the weighted path moves differently from the uniform path.** The weighted branch reduces into the CDF resolution (`_WEIGHTED_CDF_RES`, `S/execution/_strategies/_categorical.py:310`) and the native side into its own. Closed by A9 with a uniform and a weighted column, each against expected values computed from the known-answer function with that pool size.
- **E2 the deterministic branch moves by accident.** Splitting `run` changes the deterministic loop. Closed by behavior 4, by the unchanged deterministic goldens (A15), and by A16 rule 1.
- **E3 a testflight categorical moves unseen.** Codex found that the categorical mask columns of testflight all select the deterministic mode at `82d808036`, so no digest should move. Closed by the check below.

Acceptance tests, written first:

| Test | Asserts | Red before |
|---|---|---|
| `test_routes.py::test_categorical_positional_equals_the_prf_on_every_route` (uniform and weighted) | A9 for code 2; E1 | both routes give HMAC values |
| `test_routes.py::test_categorical_keyedness` | on the weighted path, whose draw has 1,000,000 outcomes (`_WEIGHTED_CDF_RES`), a second root changes at least 99% of 10,000 draws, and a second namespace does the same; a uniform 3-category pool is compared with exact expected indices | the expected values are PRF values |
| `test_routes.py::test_deterministic_categorical_is_unchanged` | behavior 3, E2, on every route including out-of-core Python | passes before too; it is the control |
| A16 rules 1 to 4 (no new test code) | behavior 4 and 5; mutation: call `derive_index` in the positional function | the entry has the old family and names `run_kernel_step` |
| A15: catalogue pin and unmoved goldens | behavior 5 | the pin names the old family |
| `tests/parity/test_out_of_core_group_b_parity.py` (existing) | the out-of-core refusal stays | control |

Testflight (E3): the builder runs `python scripts/test_flight.py` on the S2e head. Exit 0 with no golden change is the expected result. If a digest moves, the steps of S2d apply, with the job named in `--accept-data-change`.

Files, source (about 75):

- The positional branch of `CategoricalStrategyHandler.run` (`S/execution/_strategies/_categorical.py:284-310`) moves into its own function, which calls `derive_validated_positional_indices` once per column.
- `native_categorical_positional` (`S/execution/native/_categorical_ext.py:152`) calls the kernel method at `:187`.
- Inventory entry `mask.categorical_nondeterministic` (`S/execution/native/_draw_sites_mask.py:91`).
- Primitive map entry at `S/execution/native/_draw_site_providers.py:201`.
- Contract entry and fragment with the `Breaking:` line.

Files, tests (about 190): the A9 cases in `test_routes.py` (about 80); edits (about 110) to `tests/native/test_categorical_positional_kernel.py`, `test_chunked_nondet_categorical_parity.py`, `test_chunked_nondet_categorical_admission.py`, the goldens, the catalogue pin, `tests/parity/test_out_of_core_group_b_parity.py`.

Frozen paths: yes. Every source file above is under `S/execution/`. The frozen output that changes is the masked value of a categorical column without `deterministic: true`.

Cross-repo: as in S2d, for tests that pin a positional categorical value.

Tests to run: the new cases, the edited files, the coverage and catalogue tests, the testflight gate, then the full suite on the stack top.

## 4. S3 ROW-CMAC: stopped

### The stop rule (unchanged)

S3 changes masked values. It is built only if the measurement S3-M shows that the Mac end-to-end gain is at least 1.3x. Under 1.3x, S3 stops: no code PR, the numbers go to the owner, and the row closes with S1b and S2. As revision 5 set for S3-M, the gate must hold in both knee settings: under 1.3 in either one stops S3.

### The result

S3-M ran on 2026-12-06 (vault `10_Projects/decoy/native-threads-s3m-results-2026-12-06.md`; branch `measure/native-threads-s3m`, raw JSON under `scripts/measure/results/`). 10M rows, three keyed columns, Parquet to Parquet, one warm-up and five timed runs per cell, zero fallbacks, companion `present-ok` at abi-4 in all four venvs, correctness guard passed on both nodes. Baseline wheel from `bc1fa1b51`.

| Node | Setting | HMAC median s | CMAC median s | Gain |
|---|---|---|---|---|
| Mac (gate) | knee 4 | 6.97 | 7.08 | 0.985x |
| Mac (gate) | knee 10 | 6.59 | 6.75 | 0.977x |
| Dell (noisy, loaded box) | knee 4 | 33.04 | 28.85 | 1.14x |
| Dell (noisy, loaded box) | knee 26 | 27.60 | 25.10 | 1.10x |

The gate fails in both settings. **S3 is stopped. No S3 code is built.** A14 (the measurement record) is met by the vault note. The index kernel is about 10 to 15 percent of the Mac wall time, so a leaner CMAC could not pass the gate either.

Left to do: delete the branch `measure/native-threads-s3m` (the plan says after the record is written; the orchestrator does this). The measure branch name differs from the `measure/row-cmac` that revision 5 named.

### What S3 would be, kept for a restart

Only the owner can reopen S3, and only with a new measurement that passes the same rule. This section is the record of the design, corrected, so a restart does not start from revision 5.

- Behavior: the source-keyed index draw `u64_be(prf(frame)[0:8]) mod pool_size` takes `prf = AES-256-CMAC_K(frame)` (NIST SP 800-38B), with the current length-prefixed frame and `K = HKDF-SHA256(salt = "decoy-engine/row-cmac/v1", ikm = root, info = u32_be(len(ns_utf8)) || ns_utf8, L = 32)`. Known answers: the SP 800-38B AES-256 examples, not only RFC 4493, which covers AES-128 (Dennis finding 3). The `cmac` crate is pinned with `=` to the release that builds against `cipher` 0.5.2 and `aes` 0.9.3 (`N/Cargo.toml:47`).
- Failure modes (V1 blockers if built): F1 a route split breaks joins (a parent on the native route and a child on the oracle get different masked keys); F2 an old companion; F3 a site outside the table moves; F4 a backend difference; F5 key reuse; F6 a key or a source value in an error or a log; F8 mixed engine versions (named on the `Breaking:` line, not closed in code).
- ATs: A11 (CMAC known answers on three backends), A12 (each route's own draw on a plain column with no declared FK equals the CMAC known answers, with a spy that proves which backend drew), A13 (HMAC controls byte-identical), A16 in its census form, A17 for `derive_row_index_batch`. Revision 5 has the full text; it stands, with the corrections here.
- Site table, anchors checked at `9cda4eaf5`:

  | Site | Native call | Twins that would move in the same PR |
  |---|---|---|
  | `mask.faker` (deterministic) | `sample_faker_array`, `_operator_step.py:81`, kernel call `:122` | `derive_pool_indices` and `derive_validated_indices`, `S/generation/pool/_sampler.py:148`, `:120`, kernel call `:139`; out-of-core `S/execution/out_of_core/_faker_native.py` |
  | `mask.faker_computed_value` | `_computed_batch.py` (through `sample_faker_array`) | `_faker_positional.py:135` (through `derive_pool_indices`) |
  | `mask.categorical_deterministic` | `_categorical_ext.py:73` | `_categorical.py:306`, `:310`; `S/execution/out_of_core/_mask_group_b.py:397`, `:407`; out-of-core `_categorical_native.py` |
  | `mask.date_shift` | `S/execution/native/_date_shift_ext.py:131` | `_offsets`, `S/execution/_strategies/_date_shift.py:270`, digest at `:295`, reduction at `:299` |
  | `mask.bucket_perturb` | `S/execution/native/_bucket_perturb_ext.py:174` | `_perturb_date`, `S/transforms/bucket_perturb.py:107`, digest at `:132`, reduction at `:133`; out-of-core `_bucket_native.py` |
  | generation pool selection keyed on a source value | none | `PoolSampler` paths in `_sampler.py`; scalar twin `S/generation/pool/_pool_adapter.py:157` |

  `mask.windowed_date` is removed from this table: it is keyed on the row number (section 3, "Not in S2").
- Slices, if built (each under 400 lines): S3a Python CMAC reference and vectors (about 340); S3b Rust CMAC, the crate, three backends (about 300); S3c kernel method, loader, status, ABI (about 330); S3d faker, computed value and the shared pool draw (about 380); S3e categorical on five routes (about 350); S3f date shift and bucket perturb (about 380). Every switch slice needs a full suite.
- Owner answers of 2026-12-06 that bind a restart. NATIVE-THREADS-GEN-VALUES, move together: S3d moves the shared pool draw as a whole, so masking and the generation pool pick by source value change in one slice, with no switch and no second draw path. The generation change is named on the `Breaking:` line. NATIVE-THREADS-DRAW-CENSUS, approved: the A16 census file `tests/sentry/index_draw_sites.json`, which lists the HMAC sites and inline reductions, is added by the first S3 switch slice (S3d) and needs no new sign-off. While S3 is stopped, no slice uses either answer.

## 5. S1b THREADS-KNEE

Rev 2's S1 guarantee, minus what #905 shipped. No masked byte changes. In review as #985 (head `54df2c6a9`); NT-S1B-COMPAT-CHECKLIST was answered on 2026-12-06. This section is unchanged from revision 5 and its anchors are at `bc1fa1b51`; the PR is the current source.

- Rust: the knee constant is removed (`decoy-engine-native/src/threads.rs:45`); `resolve` (`:144`) clamps to `min(requested, host_available)` and to the env knee only when `DECOY_NATIVE_MASK_THREAD_KNEE` is set; a rows-per-thread floor (start at 16,384, set from the A6 sweep) keeps small batches from paying spawn cost.
- Python: a run budget `ContextVar`, set and reset in one `with` at the run entry from `native_threads_for_run` (`S/execution/pipeline/_host.py:175`), read by `derive_validated_indices` (`_sampler.py:139`) and the FF1 pool (`_fpe.py:403`) when no explicit count is passed. FF1 tasks already go through `map_in_context` (`_fpe.py:409`; helpers at `S/fileaccess/_entry.py:272`, `:286`).
- Guard test `tests/sentry/test_executor_context.py`: every executor `submit` or `map` in `src/decoy_engine/` goes through `map_in_context` or `run_in_context`. Today the only executor is the FF1 pool (`_fpe.py:407`); the two monitor threads (`S/execution/_isolated_memwatch.py:274`, `S/execution/_governor_monitor.py:100`) are allowlisted by `(path, function)`. Mutation that must turn it red: submit the FF1 tasks with a bare `executor.map`.
- Contract: the sentence on the knee of 4 (`docs/compatibility-contract.md:1518`) is replaced; `native_thread_clamp` values change; changelog fragment.
- Acceptance tests, as rev 2 named them: **A1** thread invariance (kernels and a 6-column `run_pipeline` mask at counts {1, 2, 4, 8, 13, 26, None} and rows {1, 16,383, 16,385, 3,000,001}; the 26 case on the Dell); **A3** affinity and quota (a child with two CPUs, and a fake cgroup root with `cpu.max` of `200000 100000`: the run, the kernel and the FF1 pool all see 2); **A4** budget scope (two runs in one process with explicit 3 and 5 each see their own count; after a failed run no budget is left); **A5** guards with a seeded bypass per import spelling; **A6** speed (10M-row pooled faker mask at least 1.8x faster than knee 4; index kernel at 26 threads at most 80 ns/row on the Dell; on the Mac no count is slower than knee 4). A2 is done (#905).
- Named exceptions stay: `run_pipeline_isolated` with a memory cap and `run_job_with_governor` keep 1 (`docs/compatibility-contract.md:1519-1522`).

## 6. Established solutions, reuse and design notes

- Thread count from the host: Rust `std::thread::available_parallelism`; `detect_usable_cpus` (`_host.py:153`). Polars, DuckDB and Arrow default to the usable cores with an override.
- Context propagation: PEP 567 `copy_context` per task; the engine's `run_in_context` and `map_in_context`.
- Block-cipher PRF on a counter (S2): AES-CTR (NIST SP 800-38A) and CTR_DRBG (SP 800-90A); the PRP/PRF switching lemma bounds the gap at `q^2 / 2^129`.
- Variable-length MAC from a block cipher (S3): AES-CMAC (SP 800-38B, RFC 4493).
- Key separation: HKDF-SHA256 (RFC 5869) with one salt per primitive and a length-prefixed `info` (SP 800-108 fixed-input encoding).
- Implementations: Rust `aes` 0.9.3 (already a dependency; hardware AES detected at run time; `--cfg aes_backend="soft"` forces the constant-time software path), RustCrypto `cmac` (S3), Python `cryptography` (hard dependency). Not chosen: keyed BLAKE2b, BLAKE3, SipHash (reasons in rev 2). The external search is rev 2's; rev 3 added no new primitive.
### Reuse inventory

- Reused as is: `native_threads_for_run`; `NativeThreadBudget::resolve` and `resolve_on_host` (`threads.rs:144`, `:157`); `row_positions` and `positional_key_array` (`_positional_keys.py:23`, `:55`); `S/determinism/_hkdf.py`; the Rust `hkdf_key` pattern (`derive.rs:82`, salt at `:31`); the index validation of `_sampler.py`; the companion status probe; the draw-site inventory and its tests; the secret-material census; `derive_index_thread_count_never_changes_output` (`decoy-engine-native/src/batch/tests.rs:317`).

Design notes. One place per fact: the run's thread count is resolved once and read from one context-local budget; each draw primitive has one checked Python function and one kernel entry; site codes are in one table; the list of moved sites is the inventory family, and A16 reads it. No flag argument switches a primitive: each has its own entry point. Typed context objects (`PositionalPrfContext`, `RowCmacContext`) hold the key schedule per batch, as `DeriveContext` does for HMAC.

Placement:

| New file | Directory | Sits beside |
|---|---|---|
| `_positional_prf.py` (S2a, in #998) | `S/determinism/` (3 modules today) | `_derive.py`, `_hkdf.py` |
| `positional.rs` (S2b) | `decoy-engine-native/src/` | `derive.rs`, `fpe.rs` |
| `positional_prf_kat.json` and its generator (S2a) | `decoy-engine-native/vectors/` | `derive_index_kat.json` |
| `kat_positional.rs` (S2b) | `decoy-engine-native/tests/` | `kat_derive.rs` |
| `test_positional_prf.py` (S2a) | `tests/unit/determinism/` | `test_derive.py` |
| `__init__.py`, `test_wiring.py` (S2c), `test_routes.py` (S2d, S2e) | new sub-package `tests/native/positional_prf/` | the sub-packages `tests/native/text_splice/` and `tests/native/f31_canary/`. `tests/native/` has 140 modules, so it takes no new module of its own |
| `test_executor_context.py` (S1b) | `tests/sentry/` | `test_secret_material_census.py` |
| `test_thread_invariance.py` (S1b) | `tests/unit/execution/native_threads/` | `test_default.py` |

`S/execution/` and `S/execution/native/` get no new module. A16 adds no file: it extends `tests/native/test_draw_site_inventory_coverage.py`. S2t adds no file: it extends `scripts/test_flight.py`, `testflight/_fingerprint.py` and `testflight/test_fingerprint_gate.py`. The S3 files (`_row_cmac.py`, `row_cmac.rs`, `row_cmac_kat.json`, `test_row_cmac.py`, the census file) are not created while S3 is stopped.

## 7. Class table

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | PRF and CMAC errors; metrics | codes and counts only; errors raised after the `except` closes | A7, A11 | put the derived key in an error message |
| 2 | Cleanup missing on an exit path | run budget; derived keys | budget set and reset in one `with`; keys in census-checked form | A4, census | set the budget without the reset |
| 3 | State and concurrency | rayon ranges; executor workers | output written by row index; per-task context | A1, A4 | submit FF1 tasks with a bare `executor.map` |
| 4 | Route parity and silent fallback | native, oracle and sequential twins; old companion | one checked draw per primitive; a new kernel entry and abi-5; shared KATs | A9, A16, A17 | call `derive_index` in the positional categorical function (S2 head) |
| 5 | Referential integrity | none in S2 (positional draws are not joinable); S3 key columns if S3 is ever reopened | all twins move in one PR and one release | A12 (S3 only) | revert only the out-of-core Python categorical draw to HMAC |
| 6 | Untrusted producer | namespace text; knee env | length-prefixed `info`; strict env parse | A8 | drop the length prefix from `info` |
| 7 | Check then use | host quota read; companion status | count resolved once per run; status read once per load | A3, A9 | read the quota again per batch |
| 8 | Weak tests | invariance at two counts; tiny uniformity samples | the count and row sets of A1; chi-square over 10^6 draws | A1, A9 | split rows by thread count |
| 9 | Refactor drift | sites that stay on HMAC | `derive` not edited; separate functions | A15 | move the computed uuid positional draw to the PRF |
| 10 | Frozen contract drift | masked bytes; inventory; ABI | contract entries, `Breaking:` lines, pinned catalogue updated | A15, A16 | change a site's primitive without the inventory entry |

The KAT runs on the three backends are required with no `continue-on-error` (A7), so a failing backend cannot hide. Rows that name A11, A12 or A13 apply only if S3 is reopened.

Mutations run on the final head of each slice and the slice record names that head.

## 8. Frozen contracts and compatibility

- S1b: no output bytes change. `native_thread_clamp` values change; the knee sentence in the contract is replaced (in #985).
- S2a, S2b, S2c, S2t: no output bytes change. S2a adds one derivation label (`decoy-engine/positional-prf/v1`) to `S/contracts/stability.py` and to section 3.3 of the contract. S2c moves the companion ABI to `decoy-native-abi-5` and the companion version from 0.2.0. An older companion, or one that lacks the new entry, downgrades to the Python reference with identical output.
- S2d (`Breaking:`): masked values of positional faker columns and positional computed integer and choice columns change for every seed. The `Breaking:` line says that positional is the default mode (`deterministic` defaults to `False`), so the faker output of most configs changes. The `a_healthcare_claims` digests of `testflight/golden_fingerprints.json` are recorded again through `--accept-data-change` (S2t), after the per-column comparison of S2d.
- S2e (`Breaking:`): masked values of positional categorical columns change for every seed. The `Breaking:` line says the same for categorical: a column without `deterministic: true` changes.
- Unchanged by S2: deterministic columns, uuid draws, `windowed_date`, generated values, vaults, tokens, FF1. No join is affected, because no FK reads a positional draw.
- S3: stopped. No source-keyed value changes, and no generated value changes.
- Versioning: the HKDF salt versions the draw on its own. `SEED_PROTOCOL_VERSION` stays 7 (`N/src/derive.rs:40`), because a bump re-keys every keyed column and vault. The owner's "go with recommended" of 2026-11-22 covers this.

## 8a. Pre-mortem

- A host runs an old companion wheel with the new engine: abi-5 makes it fall back, with the same bytes and lower speed. The run records the companion status.
- A wheel has the abi-5 tag and no new entry (a partial build): the loader's symbol check and known-answer run catch it (A17).
- A positional column masked before S2d does not match a re-run after it: this is the named byte change. Positional columns are not joinable, so no join breaks. Re-mask.
- A CLI golden pins a moved value and the engine re-pin fails: the slice record lists those tests before the PR.
- S2 lands five R3 slices and the end-to-end gain is small, as S3-M saw for the index kernel: S2-M measures it before the switch slices, and section 10, question 1 asks the owner for the rule.
- The golden re-record of S2d takes in a change nobody meant: the accept is scoped to one job, and the slice record names the changed columns.
- S2e is built on a head without S2d and the engine fails at import: the order is fixed, and S2d has the import test (D3).
- S1b (#985) and an S2 slice both edit the census file, the contract and the companion workflow: the later one rebases and regenerates the census rows.
- After S1b, small batches pay thread spawn cost: the rows-per-thread floor; A6 on the Mac.

## 9. 1.x (not V1 blockers)

None of these breaks a function, loses data, or leaks in real use.

1. Positional and deterministic computed uuid draws stay on the HMAC hash kernel. A 128-bit AES block could give the uuid directly.
2. `mask.text_mask_date_shift`, group key, code set, joint mask and identifier draws stay on HMAC. Move them only with a measured gain.
3. No `cargo deny` or `cargo audit` job in CI for the companion's crates.
4. Run artifacts do not record which draw primitive version produced a column. A version field in the run manifest would show a mixed-version re-run.
5. Linux aarch64 speed is not measured on hardware (QEMU smoke only).
6. Rev 2 owner question 1, a fixed default thread cap such as 32: not taken. The usable cores and `MAX_NATIVE_THREADS` (1024) cap it.
7. The internal `native_threads: int = 1` defaults in `_pipeline_route_exec.py` and `_sequential.py` could become required keywords.
8. A shared host with many cores gets a run on every usable core. An explicit count, the knee env and cgroup quotas lower it.
9. No AES hardware: the software path is correct (A7) and slower; A10 records it.
10. The S2 form of A16 guards the positional draws only. A census of every HMAC index draw and inline reduction is the S3 form; it waits on S3. The owner approved the census file on 2026-12-06.
11. A signature freeze test for `run_mask_chunked` (Dennis round 1, low). The contract prose at `docs/compatibility-contract.md:1100-1104` is the only pin today.
12. `mask.windowed_date` moves to the positional PRF (it is keyed on the row number). It changes generated dates too. The owner answer NATIVE-THREADS-GEN-VALUES covers the generation pool pick, not generated dates, so this item needs its own answer before it is planned.
13. S3 ROW-CMAC as a whole: stopped by its rule. A restart needs a new measurement that passes the same rule.

## 10. Open questions for the owner

Answered on 2026-12-06, and what the answers change:

- **NATIVE-THREADS-GEN-VALUES**: move together. Used only by an S3 restart (section 4). No S2 slice changes a generated value.
- **NATIVE-THREADS-DRAW-CENSUS**: approved. Used only by an S3 restart; S2 adds no census file (section 0, item 5).
- **NT-S1B-COMPAT-CHECKLIST** and **NTD-S2A-COMPAT-CHECKLIST**: answered; they concern #985 and #998.

Open on the dev board: **NTD-S2A-SECRET-CENSUS** (four census rows of #998). It blocks the merge of #998, and so S2b, which reads the known-answer file from main.

New question from this revision. The plan does not answer it.

1. **NTD-S2-SWITCH-RULE: what decides whether S2c, S2d and S2e build for 1.0?** These three slices change the values of every faker and categorical column that does not set `deterministic: true`, which is the default mode, so most configs see new values. The orchestrator chose to build S2a and S2b and then read speed numbers, and no rule says what the numbers must show. The estimate from the S3-M record (section 3, S2-M) is a Mac end-to-end gain of about 1.5x at one thread, about 1.14x at 4 threads, and about 1.06x at the default thread count once S1b is merged. Options:
   - (a) The S3 rule: build S2c to S2e only if S2-M shows a Mac end-to-end gain of at least 1.3x at the default thread count. The estimate says S2 would stop here, as S3 did. S2a and S2b then stay in main as code with no caller, or are removed.
   - (b) A one-thread rule: build them if S2-M shows at least 1.3x on the Mac at one thread, because capped and governed runs use few threads. The estimate says S2 would pass.
   - (c) Build them for 1.0 whatever S2-M shows, on the owner direction of 2026-11-22 that the faster design wins even when bytes change.
   - (d) Stop S2 now: do not build S2b, and move S2b to S2e to 1.x.

   Recommended: (a), the rule the owner set for S3, which is the same kind of change. Option (b) is the choice if capped and governed runs matter more than the default run. Either way the rule is best set before S2-M runs, so the number does not pick its own rule. Until the answer, S2b, S2t and S2-M go ahead, and S2c to S2e are held.

One more owner step is foreseen and is not a question yet: S2c to S2e add secret-material census rows, and census growth needs sign-off. The S2c builder asks once with the full row list.

Answered since rev 2: S3 may change all deterministic masked values in V1, with the 1.3x Mac gate (vault `OWNER-OPEN-DECISIONS.md`, 2026-11-22); the gate was applied and S3 stopped. Versioning by per-draw salt and no fixed thread cap follow "go with recommended" of 2026-11-22.
