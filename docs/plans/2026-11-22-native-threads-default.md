Status: plan (revision 6.1, 2026-12-06; re-anchor of S2 and S3 on engine main `82d808036`. S3 is stopped by its own rule after the S3-M measurement. S2 is split into five slices of under 400 lines. S1b and S3-M are unchanged from revision 5. Revision 6.1 folds in Dennis round 1 on revision 6: GO, no V1 finding, 4 design notes and 3 smaller notes; section 0, item 10.)

# NATIVE-THREADS-DEFAULT: native kernels use the usable cores by default; per-row keyed draws move to AES primitives

Owner: Cam. Author: Architect (rev 6 re-anchor). Roadmap row: NATIVE-THREADS-DEFAULT (CLI `docs/roadmap/groups/run.md:29`, 1.0), from the V1 fast-path audit (vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`) and the owner direction of 2026-11-22: V1 is fast and reproducible, the faster and more robust design wins even when output bytes change, output stays deterministic per seed, and every byte change is named here and on the changelog `Breaking:` line.

Anchors: paths are in this repository (decoy-engine) unless they start with `CLI:`. Read at engine `origin/main` `82d808036` (0.28.11), merged into this branch. Line numbers are at that head. `S` stands for `src/decoy_engine`, `N` for `decoy-engine-native`.

Rules consulted for this revision: dev-rules `README.md`; the design of revisions 2 to 5 and the rulebooks they list are carried over. Engine `CLAUDE.md`.

Risk: S1b R2 (default concurrency of every native kernel). S2a, S2b, S2c R3 (a new keyed primitive and its kernel entry; no output byte changes). S2d, S2e R3 (switch keyed draws; masked bytes change). S3 R3, stopped. Plan review: Dennis, then Codex. Code gate: Codex and Dennis; `/cso` on S2a and S2b. V1 bar for findings: a function break, data loss, or a leak plausible in real use. Everything else goes to section 9 (1.x).

## 0. What moved since revision 5

1. **The branch was already at revision 5.** The request for this revision named revision 2 with only Dennis round 1 behind it. The branch held revisions 3, 4 and 5 (all 2026-12-06), anchored at `bc1fa1b51`. This revision builds on revision 5. It is committed on the new branch `plan/native-threads-default-r3`.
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
7. **A call-site guard already exists.** `tests/native/test_draw_site_inventory_coverage.py` scans the tree for draw calls and checks that every inventory `call_site` and `mirror_call_sites` entry resolves to a function that draws. Revision 5 planned a new census file for A16 and did not use this test. S2 now extends this test and adds no census file (section 3, A16). The new census is needed only for S3.
8. **S1b is in review as #985** (head `54df2c6a9`, open). It waits on the owner question NT-S1B-COMPAT-CHECKLIST. It edits `S/generation/pool/_sampler.py`, `.github/workflows/native-companion.yml`, `ci/companion-runs.toml`, `docs/compatibility-contract.md` and `tests/sentry/secret_material_census.json`, which S2 also edits. The later one rebases.
9. **Dropped from the plan as done:** S1 (#905), the S3-M measurement, the design of the S3 gate. **Dropped as stopped:** every S3 code item.
10. **Revision 6.1 (Dennis round 1 on revision 6, GO).** Four design notes are folded in: the testflight golden moves in S2d, and the `Breaking:` lines say the positional mode is the default (sections 3 and 8); the Rust known-answer test runs on aarch64 (A7, S2b); the `check-cfg` lint entry for the software-AES assert (S2b); the two run-time symbol checks, each with a red-first test (A17, S2c). Three smaller notes: the PRF refuses the inputs `derive` refuses (S2a, S2b); the CLI golden search is named in S2e; the kernel share at 1 thread (section 10).

## 1. S1: what #905 shipped

Merged 2026-12-02 as `2a3515db3`, "feat(chunked): run_mask_chunked defaults to the usable cores".

- `run_mask_chunked(..., native_threads: int | None = None)` (`S/execution/native/_chunked_entry.py`). The signature is frozen as prose in the contract (`docs/compatibility-contract.md:1104`); no freeze test pins it (section 0, item 5, finding 6).
- One place turns `None` into a count: `mask_chunked` (`S/execution/native/chunked/_core.py`) calls `native_threads_for_run(None)`.
- A denied CPU-affinity probe gives the coded detection failure and one thread (`S/execution/pipeline/_host.py`).
- Contract entry (`docs/compatibility-contract.md:1530-1535`), changelog fragment `changelog.d/native-threads-default-s1.md`, and `tests/unit/execution/native_threads/test_chunked_default.py`.

The rest of revision 2's S1 is slice S1b (section 5), in review as #985.

## 2. Slices and order

Line counts are hand-written source plus test lines. Generated files (known-answer JSON, regenerated goldens, census rows) are not counted.

| Slice | What | Risk | Lines | Changes masked bytes | Full suite | State |
|---|---|---|---|---|---|---|
| S1b THREADS-KNEE | knee removed, run budget, FF1 pool count, executor guard | R2 | as built in #985 | no | per #985 | in review, #985 |
| S3-M | measurement, nothing merges | R1 | n/a | no | no | done; result: stop S3 |
| S2a PRF-REFERENCE | Python positional PRF, known-answer file, key separation | R3 | about 355 | no | no | ready to build |
| S2b PRF-KERNEL | Rust positional PRF, `derive_position_index_batch`, three backends in CI | R3 | about 280 | no | no | after S2a |
| S2c PRF-WIRING | kernel method, loader and status stages, checked entry, abi-5 | R3 | about 380 | no | yes | after S2b |
| S2d PRF-SWITCH-FAKER | positional faker and positional computed sites move; inventory guard | R3 | about 365 | yes | yes | after S2c |
| S2e PRF-SWITCH-CATEGORICAL | positional categorical moves on both routes | R3 | about 265 | yes | yes | after S2c |
| S3 ROW-CMAC | source-keyed index draws move to AES-CMAC | R3 | about 2,100 in six slices if ever built | yes | yes | **stopped by the rule; not built** |

Order: S2a, S2b, S2c, then S2d and S2e in either order. One writer per worktree. S2c, S2d and S2e can be stacked and share one full suite on the top of the stack merged into main. The row closes with S1b and S2.

No S2 slice waits on an owner answer (section 10).

## 2a. Enumerations

### Exit paths

1. Normal run: the count is recorded in `quality_metrics["execution"]["native_threads"]`. Unchanged by S2.
2. S2 draws: the pool-size check and the index validation (`validated_index_array`, `S/generation/pool/_sampler.py:82-115`, and `check_pool_size`) apply unchanged. The HKDF output is fixed at 32 bytes, so no key-length error exists. A namespace over the `u32` length is refused with the existing namespace-overflow code, raised after any `except` closes.
3. Companion missing, at abi-4, or without the new symbol: status `absent`, `abi-mismatch` or `kat-corrupt` (`S/execution/native/_companion_status.py:42`); the run uses the Python reference and gives the same bytes.
4. A position outside the 64-bit domain: the existing coded refusal of `row_positions` (`S/execution/_positional_keys.py:23`), unchanged.

### Routes (S2)

- Native resident and native chunked: `run_kernel_step` calls at `S/execution/native/_operator_step.py:418` (faker) and `:462` (categorical); computed draws at `S/execution/native/draw/_computed_batch.py:152`.
- Sequential native: `S/execution/_sequential_native_ops.py:437`.
- Oracle (Python handlers): `S/execution/_strategies/_faker.py:212`, `S/execution/_strategies/_faker_positional.py:137`, `S/execution/_strategies/_categorical.py:284-310`.
- Out-of-core: no positional draw of its own. Out-of-core categorical refuses the positional mode (`S/execution/out_of_core/_mask_group_b.py:378-382`). The out-of-core native faker declines the positional mode (`S/execution/out_of_core/_faker_native.py:97`), so the Python handler draws there.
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
- `code` comes from one table, `POSITIONAL_SITES` in the new `S/determinism/_positional_prf.py`. It is never derived from a string at run time. The two shared draw functions take the site as a required keyword, so a caller cannot omit it.

| Site (inventory id) | `code` | `root` | Native draw | Oracle twin | Slice |
|---|---|---|---|---|---|
| `mask.faker_nondeterministic` | 1 | `job_seed` | `sample_faker_array_positional`, `S/execution/native/_operator_step.py:145`, kernel call `:192`; callers `:418` and `S/execution/_sequential_native_ops.py:437` | `positional_pool_indices`, `S/execution/_strategies/_faker_positional.py:62-84`; caller `S/execution/_strategies/_faker.py:212` | S2d |
| `mask.faker_computed_position` | 3 | `job_seed` | `S/execution/native/draw/_computed_batch.py:152` (through `sample_faker_array_positional`) | `computed_mask_draw`, `_faker_positional.py:137` (through `positional_pool_indices`) | S2d |
| `mask.categorical_nondeterministic` | 2 | `mask_key` | `native_categorical_positional`, `S/execution/native/_categorical_ext.py:152`, kernel call `:187`; caller `_operator_step.py:462` | the positional branch of `CategoricalStrategyHandler.run`, `S/execution/_strategies/_categorical.py:284-310`. No out-of-core twin. | S2e |

Not in S2 (all stay on HMAC):

- `mask.faker_computed_uuid_position` (`_computed_batch.py:164-171`, `_faker_positional.py:129-132`). Its value is a hash-kernel token.
- `mask.windowed_date` (`_draw_offsets`, `S/transforms/windowed_date.py:256`, draw at `:296`). It is keyed on `2 * row + k`, so it is a positional draw. It is Python only, and generation calls the same transform, so moving it would change generated dates. That needs the owner answer NATIVE-THREADS-GEN-VALUES. It is 1.x item 12.
- Every source-keyed site, vaults, tokens, FF1.

Property (uniformity and separation): under one key, AES-256 is a permutation of the block, so distinct (code, position) pairs give distinct blocks, and the index is the block's first 8 bytes reduced modulo the pool size, with a bias of at most `pool_size / 2^64`. Distinct namespaces and distinct primitives get independent keys. Secrecy of the indices is as today and no stronger: it rests on the root, and `job_seed` is 8 bytes and is not a secret key. For a 32-byte `mask_key` root the indices are indistinguishable from uniform up to `q^2 / 2^129`.

### Failure modes (V1 blockers; each has a test)

- **P1 route split.** A site moves on the native route and not on its oracle twin. The same column then gives different values by route, and by host when the companion is missing. Closed by: each table row moves in one PR; A9 compares the routes per site; A16 guards the call sites.
- **P2 old companion.** A companion at abi-4, or one without the new symbol, is used with the new engine. Closed by: the positional PRF is a new kernel entry with its own known-answer check, and the ABI is abi-5 (S2c). The old companion reports `abi-mismatch` (`_companion_status.py:326`, `:336`), the table downgrades to the oracle, and the Python reference gives the same bytes. A17.
- **P3 key reuse across primitives or namespaces.** Closed by the distinct salt and the length-prefixed `info`; A8.
- **P4 backend difference.** AES-NI, ARMv8 and the software path disagree. Closed by A7 on three backends.
- **P5 position domain.** Gate positions or chunk offsets change the draw. Closed by keeping `row_positions` as the only source of positions; A9.
- **P6 key or position in an error or a log.** Closed by coded errors raised after the `except` closes, and census rows; A7.
- **P7 half-wired kernel.** A bound wrapper or an injection point passes a kernel object that lacks the new method, and the run fails with `AttributeError` after output started. Closed by A17.

### Acceptance tests

- **A7 known answers and backends** (S2a Python, S2b Rust). Fixed vectors (roots of 8 and 32 bytes, the multibyte namespace, codes 1 to 3, positions 0, 1, 2^32, 2^64-1, pool sizes 1, 7, 10,000, 2^31) give the same indices in Rust, in Python, and in a third computation inside the test built from `cryptography` AES-ECB and HKDF directly. The Rust test runs on x86_64 AES-NI, on aarch64 ARMv8 (the `macos-15` leg), and on a software build: `env RUSTFLAGS='--cfg aes_backend="soft"' cargo test --locked --no-default-features` in `N`, as a new step beside the existing one (`.github/workflows/native-companion.yml:298-300`, job `companion-rust-lint`). The software run asserts `cfg!(aes_backend = "soft")`, and the default run asserts its negation. Each run records its backend. The three runs are required, with no `continue-on-error`. Errors carry no exception context and no key, root or position. Fail-before: the functions do not exist. The `macos-15` leg builds a wheel and does not run `cargo test` today, so nothing would run the Rust check on aarch64: S2b adds a `cargo test --locked --no-default-features` step to job `companion-wheel-macos` (`.github/workflows/native-companion.yml:215`), and the job fails if the positional test did not run.
- **A8 key separation** (S2a). The PRF key for namespace `foo` differs from the HMAC key for `foo` and for `decoy/positional-prf/v1foo`; the key for `ab` differs from the key for `a`. The known-answer file holds these vectors. The HMAC half is a control. Mutation: drop the length prefix from `info`.
- **A17 kernel entry wiring** (S2c). Four stages, each with a test: the known-answer constant; the loader stage (a stub companion without the symbol fails the load with the "companion too old" message, and a wrong vector fails it); the status stage (never `present-ok` when the entry is missing or wrong); the chunked preflight (the stage runs before the first chunk). Then one test per injection point of "Kernel entry wiring": a stub kernel without the new method gives a downgrade or the reference, never an `AttributeError`. The ABI tests (`tests/native/test_parity_smoke_abi_sync.py`, `tests/native/test_native_ext_abi.py`) pass at abi-5 with the matching wheel. A kernel that lacks the new method is caught at run time in two named places, and nowhere later: a symbol check in `load_compiled_index_kernel` (`S/execution/native/_index_ext.py:163`), which fails the load, and a check in `BoundFakerKernel.bind` (`S/execution/native/draw/_kernels.py:43-53`), which binds the reference when the given kernel has no `derive_position_index_batch`. Each check has a test written first and seen red: without the check, the stub kernel gives an `AttributeError` at the first positional draw.
- **A9 route parity and keyed-ness** (S2d for codes 1 and 3, S2e for code 2). Per site: the oracle and every native route the site has (resident, chunked, sequential) give identical bytes; identical across thread counts {1, 2, 4, None}; identical at chunk offsets 0 and 4,096 of 10,000 rows against the whole table, with and without a `when:` gate; identical with the companion disabled. A second root changes at least 99% of indices; a second namespace does the same. Chi-square over 10^6 draws into 100 buckets passes at p > 0.001. The expected values are the PRF known answers, so the test fails before the switch.
- **A10 speed** (S2b record, not a CI test). Positional draw at 1 thread at most 40 ns/row in Rust and 60 ns/row in the Python reference, per backend, with the key schedule built once per batch. The slice record also gives the HMAC kernel figure on the same host. Section 10, question 1 uses these numbers.
- **A15 inventory and controls** (S2d, S2e). Each moved inventory entry carries the family `position_keyed_aes`, and the pinned catalogue test (`tests/native/test_draw_sites_catalogue_pinned.py`) is updated in the same PR. The goldens of every site not moved in that PR are byte-identical, the computed uuid positional draw and `windowed_date` included.
- **A16 call-site guard** (S2d; no new census file). An extension of `tests/native/test_draw_site_inventory_coverage.py`. `ENTRY_DRAW_TOKEN` (`:359`) gains the spellings `derive_positional_indices(` and `derive_position_index_batch(`. A "leaf" is a function under `src/decoy_engine/` that calls one of those two names, found by the test's own walk; the modules that define the entry (`determinism/_positional_prf.py`, `execution/native/_index_ext.py`, `execution/native/_companion_status.py`, and the checked entry in `generation/pool/_sampler.py`) are not leaves. Four rules:
  1. A leaf holds no HMAC index spelling (`derive_index(`, `derive_index_batch(`, `derive_validated_indices(`, `derive_pool_indices(`).
  2. Every inventory entry of family `position_keyed_aes` names, in `call_site` or `mirror_call_sites`, a function that is a leaf or calls a leaf by name.
  3. Every leaf is reached that way by at least one such entry.
  4. No entry of another family names a leaf.

  Mutations that must turn it red: call `derive_index` in the positional categorical function (rule 1); put `positional_pool_indices` back on `derive_validated_indices` (rule 2); add an unlisted function that calls `derive_positional_indices` (rule 3). The guard does not census the HMAC sites or inline reductions; that was the S3 need (section 4).

### Slices

**S2a PRF-REFERENCE** (about 355 lines; no byte change; depends on nothing; no full suite)

- Does: adds the Python reference of the PRF and its known answers. Nothing calls it in a run.
- Failure modes: P3, P6.
- ATs: A7 (Python and third computation), A8.
- Files: new `S/determinism/_positional_prf.py` (about 110: `POSITIONAL_SITES`, key derivation through `S/determinism/_hkdf.py`, ECB batch through `cryptography`); export in `S/determinism/__init__.py` (6); new `N/vectors/generate_positional_prf_kat.py` (about 70) and generated `N/vectors/positional_prf_kat.json`; new `tests/unit/determinism/test_positional_prf.py` (about 170; strict model for the file: hex of fixed length, ints not bools, tag `positional-prf/v1`, unknown tag refused); rows in `tests/sentry/secret_material_census.json` (generated).
- Tests to run: the new file, `tests/unit/determinism/`, the secret-material census sentry.

**S2b PRF-KERNEL** (about 280 lines; no byte change; depends on S2a for the known-answer file; no full suite)

- Does: adds the Rust PRF and a new `#[pyfunction]` `derive_position_index_batch`. The symbol is additive, the ABI stays abi-4, and the engine does not call it yet.
- Failure modes: P4, P6.
- ATs: A7 (Rust, three backends), A10 record.
- Files: new `N/src/positional.rs` (about 110: `PositionalPrfContext`, block encryption in groups of 8); `N/src/arrow_ffi.rs` (about 50: the function beside `derive_index_batch` at `:369`, registered beside `:630`, reusing the range split of `N/src/batch/index.rs`); `N/src/lib.rs` (2); new `N/tests/kat_positional.rs` (about 90, beside `kat_derive.rs`); `.github/workflows/native-companion.yml` (about 25: the software-AES step); `ci/companion-runs.toml` if the audit asks for a row. `N/Cargo.toml` (3): a `[lints.rust]` entry `unexpected_cfgs = { level = "warn", check-cfg = ['cfg(aes_backend, values("soft"))'] }`, because `cfg!(aes_backend = "soft")` otherwise trips `unexpected_cfgs` under `cargo clippy -- -D warnings` (`native-companion.yml:292-294`). The macOS `cargo test` step of A7 (about 8). The PRF refuses what `derive` refuses, with the same codes: a root that is not 8 or 32 bytes and an empty namespace (`N/src/derive.rs:150-160`); S2a does the same in Python, and the known-answer file holds both refusals.
- Tests to run: `cargo test` in both configurations; the companion workflow on the PR.

**S2c PRF-WIRING** (about 380 lines; no byte change; depends on S2a and S2b; full suite: yes, the ABI pin moves)

- Does: makes the entry reachable and safe to miss. No production call site uses it yet.
- Failure modes: P2, P7.
- ATs: A17.
- Files: `S/execution/native/_index_ext.py` (about 110; 336 lines today): `derive_position_index_batch` on the protocol (`:80`), on `_CompiledIndexKernel` (`:114`) and on `_ReferenceIndexDerivation` (`:274`, calling the S2a function), `POSITION_INDEX_KAT` beside `INDEX_KAT` (`:66`), a loader stage in `load_compiled_index_kernel` (`:163`). `S/execution/native/_companion_status.py` (about 40): `_probe_position_index_kat` beside `_probe_index_kat` (`:153`), assembled in `native_companion_status` (`:276`). `S/generation/pool/_sampler.py` (about 35): the checked entry `derive_positional_indices` beside `derive_validated_indices` (`:120`), reusing `check_pool_size` and `validated_index_array`. ABI abi-5 in three places (6): `N/src/lib.rs:63`, `N/scripts/parity_smoke.py:43`, `S/execution/native/_crypto_ext.py:389`. New `tests/native/test_position_index_wiring.py` (about 190). `S/execution/native/draw/_kernels.py` (about 8): the check in `BoundFakerKernel.bind`.
- Tests to run: the new file, `tests/native/test_derive_index_kat.py`, the two ABI tests, then the full suite with the companion-present lane.

**S2d PRF-SWITCH-FAKER** (about 365 lines; `Breaking:`; depends on S2c; full suite: yes, masked bytes and goldens move)

- Does: moves codes 1 and 3 on every route in one PR, and adds the guard.
- Failure modes: P1, P5.
- ATs: A9 (codes 1 and 3), A15, A16.
- Files, source (about 75): `positional_pool_indices` (`_faker_positional.py:62-84`) calls `derive_positional_indices`; `sample_faker_array_positional` (`_operator_step.py:145`) calls the kernel method at `:192`; both gain the `site` keyword and the five callers pass it (`_faker.py:212`, `_faker_positional.py:137`, `_operator_step.py:418`, `_sequential_native_ops.py:437`, `_computed_batch.py:152`). Inventory entries `mask.faker_nondeterministic` (`S/execution/native/_draw_sites_gen_pool.py:99`) and `mask.faker_computed_position` (`:158`): family, derivation text. The family name joins `FAMILIES`. Providers `FakerNondeterministicProvider` and `FakerComputedPositionProvider` (`S/execution/native/_draw_site_providers_gen_pool.py:92`, `:139`) take a new primitive value `position_index`, with one branch beside `derive_index` in `SourceKeyedHmacProvider` (`S/execution/native/protocol/providers_base.py:161`, `:184-187`). Contract entry and `changelog.d/` fragment with the `Breaking:` line.
- Files, tests (about 290): new `tests/native/test_positional_prf_routes.py` (about 100); the A16 rules in `tests/native/test_draw_site_inventory_coverage.py` (about 70); edits to the tests that pin these sites (about 120): `tests/native/test_chunked_nondet_faker_step.py`, `test_chunked_nondet_faker_admission.py`, `test_c8_iii_d2_native_positional_when.py`, `test_r1b_operator_step.py`, `test_determinism_goldens.py`, `test_draw_site_providers_golden.py`, `test_draw_sites_catalogue_pinned.py`, `tests/parity/test_faker_default_pool.py`, `test_faker_native_widen.py`, `test_phase_d_faker_seq.py`, `test_phase_d_faker_seq_real.py`, `tests/physical/test_unified_slice_positional.py`, `tests/unit/execution/test_c1b_i_route_regression.py`.
- Size rule: `_operator_step.py` is at 600 lines, so the edit there is net zero. If the edits to existing tests pass 150 lines, code 3 (the computed site) moves to its own PR with its own A9 run.
- Testflight golden: `testflight/jobs/a_healthcare_claims/manifest.yaml:156` and `:162` have faker `name` and `email` columns with no `deterministic` key, and the default is `False` (`S/config/_tables.py:90`), so they draw positionally and their fingerprints move. The PR regenerates `testflight/golden_fingerprints.json` with the deliberate write step `scripts/test_flight.py --update-fingerprints`, and the slice record names the columns whose fingerprint changed; any other changed fingerprint blocks the PR.
- Cross-repo: CLI tests that pin a moved value fail on the engine re-pin. The builder lists them with a search of the CLI repo before the PR and names them in the slice record.

**S2e PRF-SWITCH-CATEGORICAL** (about 265 lines; `Breaking:`; depends on S2c; full suite: yes, shared with S2d when stacked)

- Does: moves code 2 on both routes in one PR.
- Failure modes: P1, P5.
- ATs: A9 (code 2, uniform and weighted), A15; A16 applies with no new code.
- Files, source (about 75): the positional branch of `CategoricalStrategyHandler.run` (`_categorical.py:284-310`) moves into its own function, which calls `derive_positional_indices` once per column; the deterministic loop keeps `derive_index`. `native_categorical_positional` (`_categorical_ext.py:152`) calls the kernel method at `:187`. Inventory entry `mask.categorical_nondeterministic` (`S/execution/native/_draw_sites_mask.py:91`): family, derivation text, `call_site` set to the new function, mirror set to `_categorical_ext.py::native_categorical_positional` (today it names `run_kernel_step`). Primitive map entry at `_draw_site_providers.py:201` set to `position_index`. Contract entry and fragment.
- Files, tests (about 190): A9 cases in `tests/native/test_positional_prf_routes.py` (about 80); edits (about 110) to `tests/native/test_categorical_positional_kernel.py`, `test_chunked_nondet_categorical_parity.py`, `test_chunked_nondet_categorical_admission.py`, the goldens, the catalogue pin, `tests/parity/test_out_of_core_group_b_parity.py` (control: the refusal stays). Cross-repo: as in S2d, the builder searches the CLI repo for tests that pin a positional categorical value before the PR and names them in the slice record. Testflight: if a testflight manifest has a categorical column without `deterministic`, its fingerprint moves here and is regenerated the same way; the builder checks and records the result.

### Kernel entry wiring (S2c; closes P2 and P7)

The draws reach the kernel as method calls on an injected `IndexDerivationKernel` object. The existing pair is left as it is: `derive_index_batch` on the compiled wrapper (`S/execution/native/_index_ext.py:123`) and on the reference (`:282`) stays HMAC, with `INDEX_KAT` unchanged.

Injection points that receive the kernel object, each checked by A17:

- `S/generation/pool/_sampler.py:52-78` (the cached compiled kernel and the reference kernel).
- `S/execution/native/_dispatch.py:546` (resident and chunked native route; downgrade through `_downgrade_to_oracle`, `:182`).
- `S/execution/_sequential_native.py:146-147` (`BoundIndexKernel` for the sequential route).
- `S/execution/physical/_shadow_batch_runner.py:163`.
- `S/execution/out_of_core/_hash_run.py:277-279` (`BoundIndexKernel`, defined at `S/execution/out_of_core/_categorical_native.py:51`; it holds the kernel object and forwards nothing by name).
- `S/execution/native/draw/_kernels.py:51-53` (`BoundFakerKernel`, compiled or reference).
- The chunked preflight: the chunked route gets its index kernel from the same loader before the first chunk (`S/execution/native/_chunk_masking.py:109-112`).

A companion with the abi-5 tag and a missing entry still downgrades, because the loader detects the symbol.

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
- Site table, anchors checked at `82d808036`:

  | Site | Native call | Twins that would move in the same PR |
  |---|---|---|
  | `mask.faker` (deterministic) | `sample_faker_array`, `_operator_step.py:82`, kernel call `:123` | `derive_pool_indices` and `derive_validated_indices`, `S/generation/pool/_sampler.py:148`, `:120`, kernel call `:139`; out-of-core `S/execution/out_of_core/_faker_native.py` |
  | `mask.faker_computed_value` | `_computed_batch.py` (through `sample_faker_array`) | `_faker_positional.py:135` (through `derive_pool_indices`) |
  | `mask.categorical_deterministic` | `_categorical_ext.py:73` | `_categorical.py:306`, `:310`; `S/execution/out_of_core/_mask_group_b.py:397`, `:407`; out-of-core `_categorical_native.py` |
  | `mask.date_shift` | `S/execution/native/_date_shift_ext.py:131` | `_offsets`, `S/execution/_strategies/_date_shift.py:270`, digest at `:295`, reduction at `:299` |
  | `mask.bucket_perturb` | `S/execution/native/_bucket_perturb_ext.py:174` | `_perturb_date`, `S/transforms/bucket_perturb.py:107`, digest at `:132`, reduction at `:133`; out-of-core `_bucket_native.py` |
  | generation pool selection keyed on a source value | none | `PoolSampler` paths in `_sampler.py`; scalar twin `S/generation/pool/_pool_adapter.py:157` |

  `mask.windowed_date` is removed from this table: it is keyed on the row number (section 3, "Not in S2").
- Slices, if built (each under 400 lines): S3a Python CMAC reference and vectors (about 340); S3b Rust CMAC, the crate, three backends (about 300); S3c kernel method, loader, status, ABI (about 330); S3d faker, computed value and the shared pool draw (about 380); S3e categorical on five routes (about 350); S3f date shift and bucket perturb (about 380). Every switch slice needs a full suite.
- Owner answers a restart would need: NATIVE-THREADS-GEN-VALUES (S3d moves the pool draw that generation shares) and NATIVE-THREADS-DRAW-CENSUS (the A16 census file `tests/sentry/index_draw_sites.json`, which lists the HMAC sites and inline reductions). While S3 is stopped, neither answer is needed by any slice.

## 5. S1b THREADS-KNEE

Rev 2's S1 guarantee, minus what #905 shipped. No masked byte changes. In review as #985 (head `54df2c6a9`); it waits on the owner question NT-S1B-COMPAT-CHECKLIST. This section is unchanged from revision 5 and its anchors are at `bc1fa1b51`; the PR is the current source.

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
| `_positional_prf.py` (S2a) | `S/determinism/` (3 modules today) | `_derive.py`, `_hkdf.py` |
| `positional.rs` (S2b) | `decoy-engine-native/src/` | `derive.rs`, `fpe.rs` |
| `positional_prf_kat.json` and its generator (S2a) | `decoy-engine-native/vectors/` | `derive_index_kat.json` |
| `kat_positional.rs` (S2b) | `decoy-engine-native/tests/` | `kat_derive.rs` |
| `test_positional_prf.py` (S2a) | `tests/unit/determinism/` | `test_derive.py` |
| `test_position_index_wiring.py` (S2c), `test_positional_prf_routes.py` (S2d, S2e) | `tests/native/` | `test_derive_index_kat.py` |
| `test_executor_context.py` (S1b) | `tests/sentry/` | `test_secret_material_census.py` |
| `test_thread_invariance.py` (S1b) | `tests/unit/execution/native_threads/` | `test_default.py` |

`S/execution/` and `S/execution/native/` get no new module. A16 adds no file: it extends `tests/native/test_draw_site_inventory_coverage.py`. The S3 files (`_row_cmac.py`, `row_cmac.rs`, `row_cmac_kat.json`, `test_row_cmac.py`, the census file) are not created while S3 is stopped.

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
- S2a, S2b, S2c: no output bytes change. S2c moves the companion ABI to `decoy-native-abi-5` and the companion version from 0.2.0. An older companion, or one that lacks the new entry, downgrades to the Python reference with identical output.
- S2d (`Breaking:`): masked values of positional faker columns and positional computed integer and choice columns change for every seed. The `Breaking:` line says that positional is the default mode (`deterministic` defaults to `False`), so the faker output of most configs changes. `testflight/golden_fingerprints.json` is regenerated.
- S2e (`Breaking:`): masked values of positional categorical columns change for every seed. The `Breaking:` line says the same for categorical: a column without `deterministic: true` changes.
- Unchanged by S2: deterministic columns, uuid draws, `windowed_date`, generated values, vaults, tokens, FF1. No join is affected, because no FK reads a positional draw.
- S3: stopped. No source-keyed value changes, and no generated value changes.
- Versioning: the HKDF salt versions the draw on its own. `SEED_PROTOCOL_VERSION` stays 7 (`N/src/derive.rs:40`), because a bump re-keys every keyed column and vault. The owner's "go with recommended" of 2026-11-22 covers this.

## 8a. Pre-mortem

- A host runs an old companion wheel with the new engine: abi-5 makes it fall back, with the same bytes and lower speed. The run records the companion status.
- A wheel has the abi-5 tag and no new entry (a partial build): the loader's symbol check and known-answer run catch it (A17).
- A positional column masked before S2d does not match a re-run after it: this is the named byte change. Positional columns are not joinable, so no join breaks. Re-mask.
- A CLI golden pins a moved value and the engine re-pin fails: the slice record lists those tests before the PR.
- S2 lands five R3 slices and the end-to-end gain is small, as S3-M saw for the index kernel: section 10, question 1 puts this to the owner before the switch slices.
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
10. The S2 form of A16 guards the positional draws only. A census of every HMAC index draw and inline reduction is the S3 form; it waits on S3 and on the owner answer NATIVE-THREADS-DRAW-CENSUS.
11. A signature freeze test for `run_mask_chunked` (Dennis round 1, low). The contract prose at `docs/compatibility-contract.md:1100-1104` is the only pin today.
12. `mask.windowed_date` moves to the positional PRF (it is keyed on the row number). It changes generated dates too, so it waits on the owner answer NATIVE-THREADS-GEN-VALUES.
13. S3 ROW-CMAC as a whole: stopped by its rule. A restart needs a new measurement that passes the same rule.

## 10. Open questions for the owner

Dev-board questions already asked, and what they block now:

- **NATIVE-THREADS-GEN-VALUES** (asked 2026-12-06, no answer). It asks whether generation moves with masking in S3. S3 is stopped, so no slice needs the answer. No S2 slice changes a generated value. It stays relevant only to 1.x items 12 and 13.
- **NATIVE-THREADS-DRAW-CENSUS** (asked 2026-12-06, no answer). It asks to approve the new census file `tests/sentry/index_draw_sites.json`. S2 no longer adds that file (A16 extends an existing test), so no S2 slice needs the answer. It stays relevant only to 1.x items 10 and 13.
- **NT-S1B-COMPAT-CHECKLIST** blocks the merge of #985 (S1b), not S2.

New question from this revision:

1. **Is S2 still wanted for 1.0, after what S3-M showed?** S3-M measured the HMAC index kernel at about 10 to 15 percent of the Mac wall time, and a faster primitive there gave no end-to-end gain on the Mac and about 1.1x on the Dell. The positional draw uses the same kernel, so S2's end-to-end gain is likely of the same order, for five R3 slices and a byte change on positional columns. S2 has no stop rule in this plan, and this revision adds none. Options: (a) build S2a and S2b, read the A10 numbers, and build S2c to S2e only if they justify it; (b) build all five now; (c) move S2 to 1.x and close the row with S1b. Recommended: (a). S2a and S2b change no bytes, so they are safe to build before the answer. Without an answer the default is (b), which is what the owner direction of 2026-11-22 says. One more figure for the owner: at 1 thread the index kernel is about 45 percent of the Mac wall time (three columns at 155.7 ns/row over 10M rows against 10.37 s), so S2 helps most where threads are few, such as a capped or governed run.

Answered since rev 2: S3 may change all deterministic masked values in V1, with the 1.3x Mac gate (vault `OWNER-OPEN-DECISIONS.md`, 2026-11-22); the gate was applied and S3 stopped. Versioning by per-draw salt and no fixed thread cap follow "go with recommended" of 2026-11-22.
