Status: plan (revision 5, 2026-12-06; advisor revision after Codex round 2 on rev 4, the review cap for S2 and S3; S1b and S3-M passed at rev 4 and are unchanged)

# NATIVE-THREADS-DEFAULT: native kernels use the usable cores by default; per-row keyed draws move to AES primitives

Owner: Cam. Author: plan author (rev 3 re-anchor, rev 4 fixes). Roadmap row: NATIVE-THREADS-DEFAULT (group mask engine, 1.0), from the V1 fast-path audit (vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`) and the owner direction of 2026-11-22: V1 is fast and reproducible, the faster and more robust design wins even when output bytes change, output stays deterministic per seed, and every byte change is named here and on the changelog `Breaking:` line.

Anchors: paths are in this repository (decoy-engine) unless they start with `CLI:`. Read at engine `origin/main` `bc1fa1b51` (0.28.11), merged into this branch. Line numbers are at that head. `S` stands for `src/decoy_engine`.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md`, `cross-cutting-concerns.md`, `config-secrets-and-supply-chain.md`, `performance.md`, `documentation.md` (read for this revision); the other rulebooks rev 2 lists were read for rev 2 and its design is carried over; engine `CLAUDE.md`.

Risk: S1b R2 (default concurrency of every native kernel). S2 R3 (replaces the keyed primitive of the positional draw). S3 R3 (replaces the keyed primitive of the source-keyed index draw). Plan review: Dennis (round 1 done), then Codex. Code gate: Codex and Dennis; `/cso` on S2 and S3. V1 bar for findings: function break, data loss, or a leak plausible in real use. Everything else goes to section 9 (V2-LOG).

## 0. What moved since revision 2

1. **S1 shipped less than rev 2 planned.** Section 1 lists what #905 merged and what is still open. The open part is now slice S1b.
2. **A draw-site inventory exists and rev 2 did not use it.** `DRAW_SITES` (`S/execution/native/_determinism_protocol.py`, entries in `S/execution/native/_draw_sites_*.py`) lists every keyed draw with its entropy root and call site. Rev 2 said S3 covers "every other caller found by S3's walk". Rev 3 replaces that with a fixed site table taken from the inventory (sections 3 and 4) and a guard test (A16).
3. **New positional consumers.** Computed draws (uuid, bounded integer, element choice) were added after rev 2: `computed_mask_draw` in `S/execution/_strategies/_faker_positional.py` and `S/execution/native/draw/_computed_batch.py`. Their index draws share `positional_pool_indices` and `derive_pool_indices`, so they move with S2 and S3. Their uuid draws use the hash kernel and stay on HMAC.
4. **Rev 2 had the wrong key for positional categorical.** The inventory entry `mask.categorical_nondeterministic` keys on `mask_key`, not `job_seed`. S2 keeps each site's current entropy root.
5. **Each oracle twin computes the index its own way.** Date shift takes a digest and reduces it inline (`S/execution/_strategies/_date_shift.py:295-299`); bucket perturb does the same (`S/transforms/bucket_perturb.py:132`); categorical calls scalar `derive_index` (`S/execution/_strategies/_categorical.py:306`, `:310`); the out-of-core route has a third copy (`S/execution/out_of_core/_mask_group_b.py:397`, `:407`). S3 must move every twin of a moved site in the same PR, or a parent and child that take different routes stop joining. This is failure mode F1 of S3.
6. **The companion checks itself against known answers at load** (`S/execution/native/_companion_status.py:36-38`, reasons at `:42`). A kernel whose output changes under an existing entry name is rejected as `kat-corrupt`. S2 and S3 therefore add new kernel entries, each with its own known-answer check, and bump the ABI (now abi-4, `decoy-engine-native/src/lib.rs:57`, `decoy-engine-native/scripts/parity_smoke.py:43`).
7. **No `cargo deny` job exists** in `.github/workflows/`. Rev 2 relied on it for the `cmac` crate. Section 4 says what S3 does instead.
8. **The `lock/v1` probe does not cover a moved draw.** `run_probe` (`S/support/_probe.py:128`) draws only the hash and FPE values (`:73`, `:90`). Its digest does not change in S2 or S3.
9. **No local node has the companion installed.** #905 says so, and the Mac reported it as `absent` in the RUN-STREAM M1a smoke of 2026-12-06. Section 4 says how the S3 measurement gets it.
10. **Dennis round 1.** The gate ledger records two findings: the S2 key-separation collision, and the request for S3 (AES-CMAC, R3, `/cso`). Rev 2 closed both (length-prefixed `info`, one salt per primitive, the S3 slice). Both were checked again against this revision and stay closed. No round-1 finding is open.
11. **KAT files move** from `tests/native/` to `decoy-engine-native/vectors/`, beside `derive_index_kat.json` and its generator script, where the companion's other vectors are.
13. **Rev 5 (advisor, after Codex round 2).** Five fixes in S2 and S3 only: the HKDF `info` length is the UTF-8 byte count; the software AES job uses `--cfg aes_backend="soft"`; the ABI edit list includes the engine pin; A16 is a per-head census of call sites, so it passes on an S2-only head; A12 compares each route's own draw on a column with no declared FK. Generated `windowed_date` values are added to the S3 byte changes.
12. **Rev 4 (Dennis round 1 on rev 3).** The index draws are method calls on an injected kernel object, so the guard A16 matches by attribute name. Each new kernel entry gets its own known-answer constant, loader stage, status stage and preflight probe. The existing HMAC `derive_index_batch` pair is not changed; each slice adds a method to the `IndexDerivationKernel` protocol. The provider anchors, the A12 route pairs and the S3-M knee run are corrected. S1b and S3-M were passed as they stood (S3-M with the knee run).

## 1. S1: what #905 shipped

Merged 2026-12-02 as `2a3515db3`, "feat(chunked): run_mask_chunked defaults to the usable cores".

Shipped:

- `run_mask_chunked(..., native_threads: int | None = None)` (`S/execution/native/_chunked_entry.py:559`); the freeze row is updated (`tests/unit/execution/test_r3_public_signature_freeze.py:56`).
- One place turns `None` into a count: `mask_chunked` (`S/execution/native/chunked/_core.py:55-59`) calls `native_threads_for_run(None)`. The resolver is exported from `S/execution/pipeline/__init__.py`.
- A denied CPU-affinity probe gives the coded detection failure and one thread (`S/execution/pipeline/_host.py:196-205`).
- Contract entry (`docs/compatibility-contract.md:1527-1533`), changelog fragment `changelog.d/native-threads-default-s1.md` with its `Breaking:` line, and `tests/unit/execution/native_threads/test_chunked_default.py` (16 tests, rev 2's A2).

Not shipped (rev 2 put these in S1; they are slice S1b now):

- The knee is still 4: `decoy-engine-native/src/threads.rs:45` `DEFAULT_NATIVE_MASK_THREAD_KNEE = 4`. The contract still says so (`docs/compatibility-contract.md:1518`). This is the largest speed item of the row (Dell: 150 ns/row at knee 4 against 64 at 26 threads).
- `derive_validated_indices` (`S/generation/pool/_sampler.py:120`) still calls the kernel with no count (`:139`), so the faker oracle (`S/execution/_strategies/_faker_positional.py:80`), the pool sampler (`_sampler.py:177`, `:190`) and `windowed_date` (`S/transforms/windowed_date.py:296`) run on one thread.
- The FF1 pool still sizes from `os.cpu_count()` (`S/execution/_strategies/_fpe.py:403`), which ignores cgroup quota and affinity.
- No run budget variable, no executor guard, no A1, A3, A4, A5 or A6 evidence.
- Internal defaults of 1 remain at `S/execution/_pipeline_route_exec.py:125`, `:212`, `:555` and `S/execution/_sequential.py:221`. The contract entry says they take the value the public entry resolved, so they are correct as they are.

None of the open items breaks a function or loses data. S1b is a speed slice.

## 2. Slices and order

| Slice | What | Risk | Size (source, tests) | Changes masked bytes |
|---|---|---|---|---|
| S1b THREADS-KNEE | knee removed, run budget, FF1 pool count, executor guard | R2 | about 110 lines in 5 files; about 300 test lines | no |
| S2 POSITIONAL-PRF | positional index draws move to an AES-256 counter PRF | R3 | about 110 Python new, 110 Rust new, 60 Rust edits, 8 call-site files; about 350 test lines; goldens regenerated | yes: positional faker, positional categorical, positional computed integer and choice |
| S3-M ROW-CMAC measure | measurement on the Mac and the Dell; nothing merges | R1 | measure branch, about 120 throwaway lines | no |
| S3 ROW-CMAC | source-keyed index draws move to AES-CMAC; built only if S3-M passes | R3 | about 100 Python new, 120 Rust new, about 14 call-site files; about 400 test lines; goldens regenerated | yes: every site of the section 4 table |

Order: S3-M first (it is cheap and can stop S3). S2 and S1b do not depend on it or on each other. If both S2 and S3 build, S3 rebases on S2; the ABI rule is in section 3, "Kernel entry wiring". One writer per worktree.

## 2a. Enumerations

### Exit paths

1. Normal run: the count is recorded in `quality_metrics["execution"]["native_threads"]`; `auto_chunk["native_thread_clamp"]` reports the Rust clamp. Unchanged by S2 and S3.
2. Invalid explicit count: `invalid_native_threads` (`S/execution/native/_chunked_entry.py:106`), unchanged.
3. Invalid knee env: the coded Rust error (`decoy-engine-native/src/threads.rs:58-72`), unchanged.
4. S2 and S3 draws: the pool-size check and the index validation (`S/generation/pool/_sampler.py:96-115`) apply unchanged. The HKDF output is fixed at 32 bytes, so no key-length error exists. A namespace over the `u32` length is refused with the existing namespace-overflow code, raised after any `except` closes.
5. Companion missing or abi-4: status `absent` or `abi-mismatch` (`S/execution/native/_companion_status.py:42`); the run uses the Python reference and gives the same bytes.

### Routes

- Native resident and native chunked: the kernel calls of the section 3 and 4 tables.
- Oracle (Python handlers): the twins of the same tables.
- Out-of-core Python: `S/execution/out_of_core/_mask_group_b.py:397`, `:407` (categorical).
- Python only: `windowed_date` (`S/transforms/windowed_date.py:296`) and the generation pool selection (`_sampler.py:374`, `:512`).
- Out-of-core native: `_faker_native.py:313`, `_categorical_native.py:231`, `_bucket_native.py:260` (kernel from `_hash_run.py:278`). Date shift has no out-of-core route; out-of-core categorical has no positional mode.
- Draw-site provider references: the per-site primitive map (`S/execution/native/_draw_site_providers.py:194`) and `WindowedDateProvider` (`S/execution/native/protocol/providers_mask.py:318`).

### FK shapes

- S1b: N/A, the thread count does not reorder rows (A1 covers the FK-preserving kernels).
- S2: positional draws are keyed by row position and are not joinable by design; no FK reads them.
- S3: every source-keyed index draw that FK preservation relies on (pool index of a key column, categorical, date shift and bucket of a key) moves on every route in one PR and one release. Parent and child on different routes: A12. Parent and child masked by different engine versions: F8, named, not closed.

### Fields

- S1b changes no field.
- S2 changes positional faker columns, positional categorical columns and positional computed integer and choice columns.
- S3 changes deterministic faker, deterministic computed integer and choice, deterministic categorical, date shift, bucket perturb and windowed date columns, generated columns that pick from a pool by source value, and generated windowed dates.

### Output surfaces

- Masked bytes: S1b none; S2 and S3 as in Fields.
- `native_thread_clamp`: after S1b, 4 becomes the host's usable cores.
- Draw-site inventory: the family of each moved site changes; the pinned catalogue is updated.
- Companion ABI string: abi-4 to abi-5 with S2; abi-6 if S3 ships in a later companion release.
- `lock/v1` probe digest: unchanged (`S/support/_probe.py:73`, `:90` draw only hash and FPE).

## 3. S2 POSITIONAL-PRF

### Behavior

- `index = u64_be(AES-256_K(u64_be(code) || u64_be(position))[0:8]) mod pool_size`.
- `K = HKDF-SHA256(salt = "decoy-engine/positional-prf/v1", ikm = root, info = u32_be(len(ns_utf8)) || ns_utf8)`. `root` is the site's current entropy root from the inventory. The key schedule is built once per (root, namespace) per batch call.
- `ns_utf8` is the namespace encoded once as UTF-8, and the prefix is its byte count: Python `len(ns.encode("utf-8"))`, Rust `str::len()`. A character count is wrong (`café` has 4 characters and 5 bytes) and would give Python and Rust different keys. The KAT files of S2 and S3 pin the key and the indices for the multibyte namespace `café.地区`, the fixture of the existing index KAT (`decoy-engine-native/vectors/generate_derive_index_kat.py:222`).
- `position` is the full-table row number that `row_positions` gives today (`S/execution/_positional_keys.py:23`), gate positions included. Null rows, the pool-size check and the index validation (`S/generation/pool/_sampler.py:96-115`) do not change.
- `code` comes from one table, `POSITIONAL_SITES` in the new `S/determinism/_positional_prf.py`. It is never derived from a string at run time.

| Site (inventory id) | `code` | `root` | Native call | Oracle twin |
|---|---|---|---|---|
| `mask.faker_nondeterministic` | 1 | `job_seed` | `sample_faker_array_positional`, `S/execution/native/_operator_step.py:145`, kernel call `:192` | `positional_pool_indices`, `S/execution/_strategies/_faker_positional.py:63-84` |
| `mask.categorical_nondeterministic` | 2 | `mask_key` | `S/execution/native/_categorical_ext.py:180-187` | `S/execution/_strategies/_categorical.py`, the `run#2` branch of the inventory entry. No out-of-core twin exists: out-of-core categorical refuses the positional mode (`S/execution/out_of_core/_mask_group_b.py:378-382`) |
| `mask.faker_computed_position` | 3 | `job_seed` | `S/execution/native/draw/_computed_batch.py:152-163` (through `sample_faker_array_positional`) | `computed_mask_draw` in `_faker_positional.py` (through `positional_pool_indices`) |

Stays on HMAC in S2: `mask.faker_computed_uuid_position` (`_computed_batch.py:164-171`, `_faker_positional.py:129-132`; its value is a hash-kernel token), every source-keyed site, vaults, tokens, FF1.

Security property: without `root`, the indices of a column are indistinguishable from uniform except with advantage at most `q^2 / 2^129` plus the modulo bias `pool_size / 2^64` (`q = 10^10` gives about `2^-63`). Distinct namespaces and distinct primitives get independent keys. The bound of `job_seed`'s 8-byte entropy is as today.

### Failure modes (V1 blockers; each has a test)

- **P1 route split.** A site moves on the native route and not on its oracle or out-of-core twin. The same column then gives different values by route, and by host when the companion is missing. Closed by: each row of the table moves in one PR; A9 compares the routes per site; A16 guards the call sites.
- **P2 old companion.** An abi-4 companion is used with the new engine. Closed by: the positional PRF is a new kernel entry with its own known-answer check, and the ABI is abi-5 (see "Kernel entry wiring"). An abi-4 companion reports `abi-mismatch` (`_companion_status.py:326`, `:336`), the table downgrades to the oracle, and the Python reference gives the same bytes. A9 runs once with the companion disabled and once with a stub companion that lacks the new symbol.
- **P3 key reuse across primitives or namespaces.** Closed by the distinct salt and the length-prefixed `info`; A8.
- **P4 backend difference.** AES-NI, ARMv8 and the software path disagree. Closed by A7 on three backends.
- **P5 position domain.** Gate positions or chunk offsets change the draw. Closed by keeping `row_positions` as the only source of positions; A9 compares offset 0 and 4,096 of 10,000 rows with the whole table, with and without a `when:` gate.
- **P6 key or position in an error or a log.** Closed by coded errors raised after the `except` closes and census rows; A7.

### Acceptance tests

- **A7 known answers and backends.** Fixed vectors (root of 8 and 32 bytes, namespace, codes 1 to 3, positions 0, 1, 2^32, 2^64-1, pool sizes 1, 7, 10,000, 2^31) give the same indices in Rust, in Python, and in a third computation inside the test built from `cryptography` AES-ECB and HKDF directly. The Rust KAT runs on x86_64 AES-NI, on aarch64 ARMv8 (the `macos-15` CI leg), and on a software-AES build. For the pinned `aes` 0.9.3 the selector is `--cfg aes_backend="soft"`: `env RUSTFLAGS='--cfg aes_backend="soft"' cargo test --locked --manifest-path decoy-engine-native/Cargo.toml --no-default-features`. Each run records its backend, and the software job fails if the new KAT tests did not run. The three KAT jobs are required, with no `continue-on-error`. Errors carry no exception context and no key, root or position. Fail-before: the functions do not exist.
- **A8 key separation.** The PRF key for namespace `foo` differs from the HMAC key for `foo` and for `decoy/positional-prf/v1foo`; the S2 key for `ab` differs from the S2 key for `a` and from the S3 key for `ab`. The KAT file holds these vectors. The HMAC half is a control.
- **A9 route parity and keyed-ness.** For each table row: native, oracle and (where one exists) out-of-core give identical bytes; identical across thread counts and chunk offsets; identical with the companion disabled. A second root changes at least 99% of indices; a second namespace does the same. Chi-square over 10^6 draws into 100 buckets passes at p > 0.001. Fail-before: the test pins the PRF KAT values.
- **A10 speed.** Positional draw at 1 thread at most 40 ns/row in Rust and 60 ns/row in the Python reference, recorded per backend, with the key schedule built once per batch.
- **A15 inventory and controls.** The three inventory entries carry a new family name for the PRF and the pinned catalogue test (`tests/native/test_draw_sites_catalogue_pinned.py`) is updated in the same PR. The goldens of every site not in the table are byte-identical, the computed uuid positional draw included.
- **A16 call-site guard (S2 part).** See section 4. S2 adds the guard and the census file as they are true on the S2 head, and splits the positional categorical branch into its own function.
- **A17 kernel entry wiring.** See "Kernel entry wiring" below; the four stages each have a test.

### Build notes

- New: `S/determinism/_positional_prf.py` (about 110 lines: `POSITIONAL_SITES`, key derivation, ECB batch through `cryptography`), exported from `S/determinism/__init__.py`. `decoy-engine-native/src/positional.rs` (about 110 lines: `PositionalPrfContext`, block encryption in groups of 8). A new `#[pyfunction]` `derive_position_index_batch` beside `derive_index_batch` (`decoy-engine-native/src/arrow_ffi.rs:369`), reusing the range split of `batch/index.rs`.
- No flag on `derive_index_batch` or `derive_validated_indices`, and no change to either: the positional draw gets its own checked entry, which reuses the validation at `_sampler.py:96-115`. The kernel side is wired as "Kernel entry wiring" says.
- `S/execution/native/_operator_step.py` is at 600 lines, the soft goal. Edits there are net zero, or the slice adds a census entry (`tests/sentry/test_module_size.py`).
- Also updated in the PR: the draw-site provider references (`S/execution/native/protocol/providers_*.py`) and their goldens (`tests/native/test_draw_site_providers_golden.py`), `tests/native/test_determinism_goldens.py` and the chunked parity goldens for the three sites, the secret-material census (`tests/sentry/secret_material_census.json`), the ABI string in all three places (`decoy-engine-native/src/lib.rs`, `decoy-engine-native/scripts/parity_smoke.py:43`, and the engine's runtime pin `_EXPECTED_ABI_VERSION` at `S/execution/native/_crypto_ext.py:389`), checked by `tests/native/test_parity_smoke_abi_sync.py` and `tests/native/test_native_ext_abi.py` with the matching wheel installed, a contract entry and a `Breaking:` fragment.
- KAT: `decoy-engine-native/vectors/positional_prf_kat.json` with a generator script, read by `tests/native/test_positional_prf.py` through a strict model (hex of fixed length, ints not bools, tag `positional-prf/v1`, unknown tag refused).
- Cross-repo: CLI tests that pin masked bytes of a moved site fail on the engine re-pin. The builder lists them with a search of the CLI repo before the PR and names them in the slice record; they are regenerated in the CLI re-pin PR. The same holds for S3.

### Kernel entry wiring (S2 and S3; closes P2 and F2)

The draws reach the kernel as method calls on an injected `IndexDerivationKernel` object. The existing pair is left as it is: `derive_index_batch` on the compiled wrapper (`S/execution/native/_index_ext.py:123`) and on the reference (`:282`) stays HMAC, with `INDEX_KAT` unchanged. Each slice adds one method to the protocol (`_index_ext.py:80`), implemented on both `_CompiledIndexKernel` (`:114`) and `_ReferenceIndexDerivation` (`:274`): `derive_position_index_batch` (S2) and `derive_row_index_batch` (S3). The reference method calls the new `S/determinism/` function.

Each new entry gets the four parts the index kernel has today:

1. A known-answer constant beside `INDEX_KAT` (`POSITION_INDEX_KAT`, `ROW_INDEX_KAT`), with values taken from the slice's KAT file.
2. A loader stage in `load_compiled_index_kernel` (`_index_ext.py:163-187` and on): symbol detection with its own "companion too old" message, then the known-answer run. A companion that lacks the symbol or fails the vector fails this loader, so every table that needs the index kernel downgrades to the oracle (`_dispatch.py:546`), as it does today for an index-less companion.
3. A stage in `native_companion_status` (`_companion_status.py:117-241`, probes; assembled at `:342` and `:421`): a `_probe_*_kat` function per entry, so the status is never `present-ok` when a new entry is missing or wrong.
4. The chunked preflight probe: the chunked route gets its index kernel from the same loader before the first chunk (`S/execution/native/_chunk_masking.py:109-117`), so the new stage runs before any output.

Injection points that receive the kernel object and so the new methods, each checked by A17 (a stub kernel without the new method must give a downgrade or the reference, never an `AttributeError` after output started):

- `_sampler.py:57-78` (the cached compiled kernel and the reference kernel of `derive_validated_indices`).
- `S/execution/native/_dispatch.py:546` (resident and chunked native route).
- `S/execution/_sequential_native.py:147` (`BoundIndexKernel` for the sequential route).
- `S/execution/physical/_shadow_batch_runner.py:163`.
- `S/execution/out_of_core/_hash_run.py:278` (`BoundIndexKernel`, defined at `S/execution/out_of_core/_categorical_native.py:51`), which feeds `_faker_native.py:313`, `:329`, `_categorical_native.py:231` and `_bucket_native.py:260`.
- `S/execution/native/draw/_kernels.py:52` (`BoundFakerKernel`, compiled or reference).

A wrapper that forwards `derive_index_batch` by name (`BoundIndexKernel` and any other bound wrapper) gets the new methods too; A17's stub-kernel run finds a wrapper that forwards only the old one.

ABI: S2 bumps to `decoy-native-abi-5` in the wheel (`lib.rs`), the smoke script and the engine pin (`_crypto_ext.py:389`) together; a bump that misses the engine pin makes the engine reject the new wheel as `abi-mismatch`. If S3 ships in the same companion release, it shares abi-5. If S3 ships in a later release, it bumps to abi-6. Symbol detection is there in both cases, so a companion with the right tag and a missing entry still downgrades.

`_index_ext.py` is 336 lines; each slice adds about 110, so it stays under 600.

## 4. S3 ROW-CMAC

### The stop rule (unchanged from rev 2)

S3 changes masked values. It is built only if the measurement S3-M shows that the Mac end-to-end gain is at least 1.3x. Under 1.3x, S3 stops: no code PR, the numbers go to the owner, and the row closes with S1b and S2. The numbers are in the slice record before the first S3 code commit (A14).

### Failure modes (V1 blockers; each has a test)

- **F1 route split breaks joins.** A site moves on the native route and one of its twins (oracle, out-of-core, scalar) stays on HMAC. A parent on the native route and a child on another route then get different masked keys in one run. This is plausible in real use: one excepted column sends a table to the oracle. Closed by: the site table below names every twin; A12 compares each route's own draw with the expected CMAC values; A16 fails on a call site that the census does not list.
- **F2 old companion.** As P2 of S2: a new kernel entry with its own known-answer check, loader stage, status stage and preflight probe (section 3, "Kernel entry wiring"); abi-5 or abi-6 as stated there. A12 has a run with the companion disabled and a run with a stub companion that lacks the new symbol.
- **F3 a site outside the table moves.** `hash`, tokens, vault keys, subset and plan seeds, identifiers, FF1 keys or generation latents change by accident. Closed by: `derive` and `DeriveContext` (`S/determinism/_derive.py:260`, `:171`) are not edited; the CMAC draw is a separate function; A13 pins the controls.
- **F4 backend difference.** Closed by A11 on three backends.
- **F5 key reuse.** The CMAC key equals an HMAC or S2 key for some namespace. Closed by the salt `decoy-engine/row-cmac/v1` and the length-prefixed `info`; A8 holds the vectors.
- **F6 key or source value in an error or a log.** Closed as P6; A11.
- **F7 a void measurement.** S3-M times the Python reference because the companion did not load, or the run fell back to the oracle. Closed by the checks in "How the Mac gets the companion".
- **F8 mixed engine versions.** A table masked before S3 does not join a table masked after it on the moved columns. Not closed in code: pre-GA, named on the `Breaking:` line and in the contract entry; re-mask both.

### Acceptance tests

- **A11 CMAC known answers.** The RFC 4493 vectors pass in both implementations. Decoy KATs (mask key of 8 and 32 bytes, namespace, frames of source length 0, 1, 15, 16, 17 and 1,000 bytes, pool sizes 1, 7, 10,000) agree in Rust and Python on the three backends, as required jobs. Errors carry no exception context and no key or source value.
- **A12 route equality of the draw itself.** A declared FK cannot prove this: for a declared FK the out-of-core runner skips the child key and fills it from the parent's masked value (`S/execution/out_of_core/_stream_driver.py:195`, `:457`), so a join holds even when the child's own draw is stale. A12 therefore uses a plain column with no declared FK. One fixed column (same source values, key, namespace, strategy and pool) is masked once per route, and each output must equal the expected values computed from the CMAC KAT function, byte for byte. Equality with one expected value gives equality between every pair of routes.

  | Site | Routes, each run on the same column |
  |---|---|
  | `mask.faker` (deterministic), `mask.faker_computed_value` | native resident, native chunked, oracle, out-of-core native (`_faker_native.py:313`) |
  | `mask.categorical_deterministic` | native resident, native chunked, oracle, out-of-core native (`_categorical_native.py:231`), out-of-core Python (`_mask_group_b.py:397`) |
  | `mask.date_shift` | native resident, native chunked, oracle; no out-of-core route |
  | `mask.bucket_perturb` | native resident, native chunked, oracle, out-of-core native (`_bucket_native.py:260`), out-of-core Python (`_mask_group_c.py` through the shared transform) |
  | generation pool selection by source value | generation, compared with the mask oracle on the same key, namespace and pool |

  Each run also asserts which draw ran for that column, not only the table's route: a spy on the kernel method or on the reference function records the call, and the test fails if the expected backend did not make the draw. The oracle is forced by one extra column whose strategy the native route does not admit (`_downgrade_to_oracle`, `S/execution/native/_dispatch.py:182`); the out-of-core forms are forced through the out-of-core entry; the Python out-of-core forms run with the companion disabled. One more run uses a stub companion without the new symbol. `mask.windowed_date` is keyed by row number and is covered by A11 and its golden.

  One declared-FK case stays as an end-to-end check (parent native, child on the oracle, every child key equals its parent's masked key). It is not the proof of the child's draw.

  Fail-before: the expected values are CMAC values. Mutations that must turn it red: move only the native side of date shift; revert only the out-of-core Python categorical draw (`_mask_group_b.py:397`) to HMAC; revert only the Python out-of-core bucket path to HMAC.
- **A13 HMAC controls.** `hash` output, vault per-vault keys, `K_tok` and tokens, plan and subset seeds, FF1 keys, identifier draws (`derive_value`), group key, code set, joint mask, the text-mask date shift and the computed uuid draws are byte-identical to main. Mutation: route `hash` through CMAC.
- **A14 measurement record.** The S3-M numbers for the Mac and the Dell, the wheel hashes, the companion status and the fallback count are in the slice record before the first code commit, and the gate result is stated.
- **A16 call-site guard.** The choke point is the checked index draw: one function per primitive (HMAC, positional PRF, row CMAC) in `S/determinism/`, and one kernel method per primitive on `IndexDerivationKernel`. The draws are method calls on injected kernel objects (`_operator_step.py:123`, `:192`, `_categorical_ext.py:73`, `:187`, `_date_shift_ext.py:131`, `_bucket_perturb_ext.py:174`, `_sampler.py:139`), so the guard parses `src/decoy_engine/` and matches by attribute name on any receiver.

  The guard is a census, true at each head, and not a rule about a final state. One file, `tests/sentry/index_draw_sites.json`, lists every index draw as `(path, function, kind, primitive)`. `kind` is `call` (the names `derive_index_batch`, `derive_position_index_batch`, `derive_row_index_batch`, scalar `derive_index`) or `inline` (a reduction written from a digest, `int.from_bytes(<digest>[:8], "big") %`). `primitive` is `hmac`, `position` or `row`. The test fails when the walk and the file differ in either direction, and when an entry's primitive disagrees with the inventory family of its site.

  - **S2 head.** S2 adds the guard and the file. The file lists every site as it is on that head: the three positional sites with `position`, and every other site with `hmac`, the source-keyed sites included (`_sampler.py:139`, the deterministic categorical calls, the date shift and bucket perturb reductions). A clean S2 head passes whether or not S3 is ever built.
  - **S3 head.** S3 changes the entries of the section 4 sites from `hmac` to `row` in the same PR as the code.
  - **Entries that stay `hmac` after S3:** the protocol, the compiled wrapper, the reference method and its reduction (`_index_ext.py:282-318`), the loader's known-answer run, the status probe (`_companion_status.py:153`), `S/determinism/_derive.py`, code set, and the shared `derive_index` branch of the provider base.
  - **One function, one primitive.** The census key is the function, so a function may not hold draws of two primitives. Today the categorical handler holds the deterministic and the positional draw in one `run` (`S/execution/_strategies/_categorical.py:306`, `:310`). S2 moves the positional branch into its own function. Its entry is `position`; the deterministic function's entry stays `hmac` until S3.
  - **Mutations that must turn it red:** on the S2 head, call `derive_index` in the positional categorical function; on the S3 head, add an `obj.derive_index_batch(` call in a native extension module. Before the guard is trusted, the builder seeds one bypass of each kind in a scratch copy, a call on an arbitrary receiver included, and shows the test fails.
- **A17 kernel entry wiring.** As in section 3: known-answer constant, loader stage with symbol detection, status stage, preflight probe, and every injection point, for `derive_row_index_batch`.

### S3-M: what is measured

- Workload: a 10M-row table with a deterministic pooled faker column, a deterministic categorical column and a date-shift column, Parquet to Parquet, through `run_pipeline`. Baseline and candidate read the same input file.
- Per node: kernel ns/row at 1 thread (index kernel, pool 10,000), end-to-end wall time at 1 thread and at the default count, and peak RSS. One warm-up run, then 5 runs; the record gives the median, the minimum and the maximum. If the spread (max over min) is above 10%, run again; do not round toward the gate.
- Correctness guard: the candidate's output has the same row count and schema, and its three masked columns pass the CMAC KAT spot check on the first 1,000 rows.
- Thread settings: every end-to-end pair runs twice, once at the default knee (4) and once with `DECOY_NATIVE_MASK_THREAD_KNEE` set to the node's usable cores (10 on the Mac, 26 on the Dell), which is the setting S1b makes the default.
- Gate value: Mac end-to-end median of the baseline divided by the candidate's, at the default count. The gate must hold in both knee settings: under 1.3 in either one stops S3.
- Expected, stated before measuring: on the Dell (no SHA-NI) the kernel drops from about 580 ns/row to about 40 to 80. On the Mac, SHA-256 has hardware support, so the kernel gain is likely 2x to 4x and the end-to-end gain is smaller, because reads, writes and the Arrow boundary take a large share. The Mac may fail the gate. With more threads the kernel takes a smaller share of the run, so the gain at the raised knee is likely the lower of the two.
- The candidate is the branch `measure/row-cmac`: the CMAC kernel entry in the companion, and the native call sites of the table switched to it. The oracle twins are not switched, so the run is valid only with zero oracle fallbacks, and no parity test runs on it. The branch is never merged and is deleted after the record is written.

### How the Mac gets the companion

The Mac has no Rust toolchain, and nothing is installed on it for this.

1. Dispatch `native-companion.yml` (`workflow_dispatch`, `.github/workflows/native-companion.yml:40`) twice: on `main` for the baseline wheel and on `measure/row-cmac` for the candidate. Job `companion-wheel-macos` (`:215`, runner `macos-15`, target `aarch64-apple-darwin`) builds and smoke-tests an arm64 wheel per Python version.
2. Download the cp312 wheel of each run with `gh run download` on the devbox, record its SHA-256, and copy it to the Mac.
3. On the Mac, make one `uv` venv per wheel (Python 3.12), and install the matching engine checkout and the wheel.
4. Before any timing, each venv must report the companion as `present-ok` with the expected ABI (`_companion_status.py:42`). A status of `absent`, `abi-mismatch` or `kat-corrupt` voids the run.
5. After each timed run, the route evidence must show the native route for all three columns and zero oracle fallbacks. Any fallback voids the run.
6. The Dell numbers use the Linux x86_64 wheels of the same two workflow runs, with the same checks.

The Mac shares one pytest lock with its CI runners; the timing runs take that lock so CI load does not skew them.

### Scope: the site table

S3 moves the source-keyed index draw: the per-row value that is `u64_be(prf(frame)[0:8]) mod pool_size`. After S3, `prf` is `AES-CMAC_K(frame)` with the current length-prefixed frame (version, namespace length, namespace, source length, source) and `K = HKDF-SHA256(salt = "decoy-engine/row-cmac/v1", ikm = root, info = u32_be(len(ns_utf8)) || ns_utf8)`. The index reduction, the pool-size check, canonicalization and null handling do not change.

| Site (inventory id) | Native call | Twins that move in the same PR |
|---|---|---|
| `mask.faker` (deterministic) | `sample_faker_array`, `S/execution/native/_operator_step.py:82`, kernel call `:123` | `derive_pool_indices` and `derive_validated_indices`, `S/generation/pool/_sampler.py:148`, `:120`, kernel call `:139` |
| `mask.faker_computed_value` | `S/execution/native/draw/_computed_batch.py` (through `sample_faker_array`) | `S/execution/_strategies/_faker_positional.py:135` (through `derive_pool_indices`) |
| `mask.categorical_deterministic` | `S/execution/native/_categorical_ext.py:73` | `S/execution/_strategies/_categorical.py:306`, `:310`; `S/execution/out_of_core/_mask_group_b.py:397`, `:407` |
| `mask.date_shift` | `S/execution/native/_date_shift_ext.py:131` | `_offsets`, `S/execution/_strategies/_date_shift.py:295-299` |
| `mask.bucket_perturb` | `S/execution/native/_bucket_perturb_ext.py:174` | `_perturb_date`, `S/transforms/bucket_perturb.py:132` |
| `mask.windowed_date` | none (Python only) | `_draw_offsets`, `S/transforms/windowed_date.py:296`. Generation calls the same transform (`S/generation/_grouped_windowed_generators.py:167`, `S/generation/_column_streams.py:126`), so generated windowed dates change too |
| the generation pool selection keyed on a source value | none | `PoolSampler` paths at `_sampler.py:374`, `:512`; scalar twin `S/generation/pool/_pool_adapter.py:157` |

The last row is new in rev 3. The mask and generation sides share `derive_pool_indices`. Splitting them needs a flag on the one checked index draw, and a generated column keyed on a source value would then stop matching a masked column of the same key, namespace and pool. Rev 3 moves the shared function as a whole and names the generation byte change. Owner question 1.

The draw-site provider references move for the sites above, and only for them. `_SOURCE_KEYED_PRIMITIVE` (`S/execution/native/_draw_site_providers.py:194`) gives each single-primitive site its primitive; today `mask.date_shift` and `mask.bucket_perturb` say `derive`, and `mask.faker`, `mask.categorical_deterministic` and `gen.pool_deterministic` say `derive_index`. S3 sets these five to a new value `row_index`; S2 sets `mask.categorical_nondeterministic` to a new value `position_index`. The provider base gets one branch per new value beside the shared `derive_index` branch (`S/execution/native/protocol/providers_base.py:182-190`), which stays for the sites that keep it. `WindowedDateProvider` (`providers_mask.py:318`, its `derive_index` call at `:356`) moves in S3. `GroupedSeriesWalkProvider` (`providers_mask.py:264`, the digest at `:279`) stays on HMAC. Without the per-site values, date shift and bucket perturb would still be pinned as `derive` sites and the F3 controls would hold them on HMAC. The providers of the positional faker and computed sites move with their sites; the builder takes them from the provider registry, not from a search.

The HMAC reference kernel method (`S/execution/native/_index_ext.py:282-318`) is not changed (section 3, "Kernel entry wiring").

Stay on HMAC-SHA256: `mask.hash` (its output is the HMAC by contract), `mask.group_key`, `mask.code_set`, the joint-mask sites, `mask.tokenize` and `K_tok`, `mask.text_mask_date_shift`, the computed uuid draws, identifier draws through `derive_value`, composite latents, shuffle and per-group seeds, `mask.formula`, FF1 key derivation, vault keys, subset and plan seeds, the `lock/v1` probe.

Security property: AES-CMAC (NIST SP 800-38B, RFC 4493) is a PRF on the frame with a bound of about `sigma^2 / 2^128` (`sigma` total blocks). Keyed-ness and joinability are as today: equal source and namespace give equal output within a key.

### Build notes

- New: `S/determinism/_row_cmac.py` (about 100 lines; `cryptography` CMAC; exported from the package `__init__`), `decoy-engine-native/src/row_cmac.rs` (about 120 lines, `RowCmacContext` holding the key schedule per batch), one new `#[pyfunction]` `derive_row_index_batch`, wired as section 3 "Kernel entry wiring" says. `DeriveContext` in `derive.rs` (`:193`) is not edited.
- Crate: RustCrypto `cmac`, the exact release that builds against the `cipher` version of `aes` 0.9.3 (`decoy-engine-native/Cargo.toml:47`), pinned with `=` and locked; builds already use `--locked`. No `cargo deny` job exists, so the slice record carries the crate's license (MIT or Apache-2.0), its RustSec advisory lookup with the date, and the lockfile diff. Adding a `cargo deny` job is in the V2-LOG.
- `S/transforms/windowed_date.py` is at 592 lines and `_operator_step.py` at 600: edits are net zero or carry a census entry.
- Also updated in the PR: the inventory family of the moved sites and the pinned catalogue test, every golden of the moved sites (`tests/native/test_determinism_goldens.py`, the chunked parity goldens, the provider goldens), the secret-material census, the ABI string in the three places S2 names when S3 bumps it, a contract entry and a `Breaking:` fragment.
- KAT: `decoy-engine-native/vectors/row_cmac_kat.json` with its generator, read by `tests/native/test_row_cmac.py` (tag `row-cmac/v1`).

## 5. S1b THREADS-KNEE

Rev 2's S1 guarantee, minus what #905 shipped. No masked byte changes.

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
| `_positional_prf.py` (S2), `_row_cmac.py` (S3) | `S/determinism/` (3 modules today) | `_derive.py`, `_hkdf.py` |
| `positional.rs` (S2), `row_cmac.rs` (S3) | `decoy-engine-native/src/` | `derive.rs`, `fpe.rs` |
| `positional_prf_kat.json`, `row_cmac_kat.json` and generators | `decoy-engine-native/vectors/` | `derive_index_kat.json` |
| `test_positional_prf.py`, `test_row_cmac.py`, the A9 and A12 tests | `tests/native/` | `test_derive_index_kat.py` |
| `test_index_draw_sites.py` and `index_draw_sites.json` (A16), `test_executor_context.py` (S1b) | `tests/sentry/` | `test_secret_material_census.py` |
| `test_thread_invariance.py` (S1b) | `tests/unit/execution/native_threads/` | `test_default.py` |

`S/execution/` (102 modules) and `S/execution/native/` (56) get no new module.

## 7. Class table

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | PRF and CMAC errors; metrics | codes and counts only; errors raised after the `except` closes | A7, A11 | put the derived key in an error message |
| 2 | Cleanup missing on an exit path | run budget; derived keys | budget set and reset in one `with`; keys in census-checked form | A4, census | set the budget without the reset |
| 3 | State and concurrency | rayon ranges; executor workers | output written by row index; per-task context | A1, A4 | submit FF1 tasks with a bare `executor.map` |
| 4 | Route parity and silent fallback | native, oracle, out-of-core and scalar twins; old companion | one checked draw per primitive; new kernel entries and abi-5; shared KATs | A9, A12, A16, A17 | call `derive_index` in the positional categorical function (S2 head) |
| 5 | Referential integrity | S3 key columns across routes | all twins move in one PR and one release | A12 | revert only the out-of-core Python categorical draw to HMAC |
| 6 | Untrusted producer | namespace text; knee env | length-prefixed `info`; strict env parse | A8 | drop the length prefix from `info` |
| 7 | Check then use | host quota read; companion status | count resolved once per run; status read once per load | A3, A9 | read the quota again per batch |
| 8 | Weak tests | invariance at two counts; tiny uniformity samples | the count and row sets of A1; chi-square over 10^6 draws | A1, A9 | split rows by thread count |
| 9 | Refactor drift | sites that stay on HMAC | `derive` not edited; separate functions | A13, A15 | route `hash` through CMAC |
| 10 | Frozen contract drift | masked bytes; inventory; ABI | contract entries, `Breaking:` lines, pinned catalogue updated | A15, A16 | change a site's primitive without the inventory entry |

The KAT jobs on the three backends are required jobs with no `continue-on-error` (A7, A11), so a failing backend cannot hide.

Mutations run on the final head of each slice and the slice record names that head.

## 8. Frozen contracts and compatibility

- S1b: no output bytes change. `native_thread_clamp` values change; the knee sentence in the contract is replaced.
- S2 (`Breaking:`): masked values of positional faker, positional categorical and positional computed integer and choice columns change for every seed. Deterministic columns, uuid draws, vaults, tokens and FF1 do not change.
- S3 (`Breaking:`): masked values of every site of the section 4 table change. Two generation outputs change with them through shared functions: the pool selection keyed on a source value, and generated `windowed_date` values. A table masked before S3 does not join one masked after it on those columns; re-mask both. Vault keys and tokens do not change; a vault that recorded deterministic masked values from before S3 maps old values only (pre-GA, no vaults in the wild, `docs/compatibility-contract.md:786`).
- Versioning: the HKDF salts version each draw on its own. `SEED_PROTOCOL_VERSION` stays 7 (`derive.rs:40`), because a bump re-keys every keyed column and vault (`docs/compatibility-contract.md:980`). The owner's "go with recommended" of 2026-11-22 covers this.
- Companion: S2 moves the ABI to `decoy-native-abi-5`; S3 shares it in the same release or moves to abi-6 in a later one. The companion version moves from 0.2.0. An older companion, or one that lacks a new entry, downgrades to the Python reference with identical output.

## 8a. Pre-mortem

- One excepted column sends a child table to the oracle while its parent runs natively, and a twin was missed: keys stop joining. A12 and A16 exist for this.
- A host runs an old companion wheel with the new engine: abi-5 makes it fall back, with the same bytes and lower speed. The run records the companion status.
- The Mac gate is measured on the Python reference by mistake and shows a huge gain: the status and fallback checks void the run.
- S3 gains less than 1.3x on the Mac because SHA-256 has hardware support there: S3 stops before code, and the row closes with S1b and S2.
- The `cmac` crate gets an advisory later: no CI job reports it (V2-LOG item 3); the slice record holds the lookup date.
- A CLI golden pins a moved value and the engine re-pin fails: the slice record lists those tests before the PR.
- After S1b, small batches pay thread spawn cost: the rows-per-thread floor; A6 on the Mac.

## 9. V2-LOG (not V1 blockers)

1. Positional and deterministic computed uuid draws stay on the HMAC hash kernel. A 128-bit AES block could give the uuid directly.
2. `mask.text_mask_date_shift`, group key, code set, joint mask and identifier draws stay on HMAC. Move them only with a measured gain.
3. No `cargo deny` or `cargo audit` job in CI for the companion's crates.
4. Run artifacts do not record which draw primitive version produced a column. Mixed-version joins fail silently (F8); a version field in the run manifest would make that visible.
5. Linux aarch64 speed is not measured on hardware (QEMU smoke only).
6. Rev 2 owner question 1, a fixed default thread cap such as 32: not taken. The usable cores and `MAX_NATIVE_THREADS` (1024) cap it, as Polars and DuckDB do.
7. The internal `native_threads: int = 1` defaults in `_pipeline_route_exec.py` and `_sequential.py` could become required keywords so no caller can omit the count.
8. A shared host with many cores gets a run on every usable core. An explicit count, the knee env and cgroup quotas lower it.
9. No AES hardware: the software path is correct (A7, A11) and slower; A10 records it.
10. The A16 census catches the realistic bypasses (a call by name on any receiver, an inline reduction). Exotic spellings of the inline reduction are follow-up work.

## 10. Open questions for the owner

1. S3 also changes generated values in two places, because masking and generation share the code: where a generation column picks from a pool by source value (section 4, last table row), and generated `windowed_date` values. Recommended: yes, move them together, so a generated and a masked column with the same key and pool keep matching. The alternative keeps generation on HMAC and adds a switch on the shared draw.

Answered since rev 2: S3 may change all deterministic masked values in V1, with the 1.3x Mac gate (vault `OWNER-OPEN-DECISIONS.md`, 2026-11-22). Versioning by per-draw salt and no fixed thread cap follow "go with recommended" of 2026-11-22.
