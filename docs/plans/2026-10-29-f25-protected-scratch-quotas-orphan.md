Status: plan

Summary: Make every engine temporary byte an owned, quota-enforced, encrypted resource, with fenced cleanup and explicit recovery semantics.

Baseline commit: `2a44723ff26ffd16c69f026582ec93998d67ca5d` (`git rev-parse HEAD`, this checkout, 2026-10-29).

# F25: Protected scratch, quotas, orphan recovery

**Revision 9 notice, 2026-12-06:** sections 1.5 to 1.8 and slices 4, 5 and 6 below are not the current plan. Section 6 at the end of this file checks them against engine `main` `7d411754a` and plans what row 58 still needs for them. The remaining 4c slices are in `docs/plans/2026-11-25-f25-4c-rest-s2a-s4b.md` (revision 6, on `origin/docs/plans-f25-4c-rest-1125`). The text between this notice and section 6 is kept as a record.

First draft for the Codex -> Gemini -> Dennis plan gate. No implementation approval, benchmark result, or review pass is claimed.

Rules consulted: `/home/cam/dev-rules/` README, 00-universal, risk-and-exceptions, development-loop, workspace-and-vcs, reuse-first, exploration, scope-discipline, architecture, feature-dev, api-and-compatibility, security, config-secrets-and-supply-chain, observability-and-resilience, performance, testing, verification, documentation. Repository guidance: AGENTS.md, README.md, CODEMAP.md, CONTRIBUTING.md, CLAUDE.md, SECURITY.md.

Risk: R2 design and implementation, because this changes confidentiality, storage ownership, compatibility, concurrency, and recovery. Executing destructive recovery against production resources is a separate operational authorization boundary. This task produces only the plan. Gemini and Dennis review this exact document before build; the author cannot certify it.

## 1. FRAME

### 1.1 Problem, guarantee, and boundaries

The MASTER F25 contract supplied with this task is authoritative. F25 is PARTIAL. Existing protections are useful but distributed: some directories are private, some writes stage before rename, and OOC has memory limits plus a periodic disk check. None creates one enforceable resource boundary.

The root cause is independent path allocation and independent lifecycles. A new `mkdtemp`, Arrow writer, SQL `COPY`, or library-managed spill can bypass both protection and capacity policy. Deleting directories named like scratch cannot prove ownership or distinguish a checkpoint from garbage.

**Guarantee:** before any engine-controlled temporary data write, one engine ScratchManager registers the resource under a job/attempt-owned restrictive arena and an enforced byte quota. Protection remains effective during native-library writes, cancellation, crash, restart, and publication. Every actual temporary path in the inventory below must migrate. An unsupported storage capability fails before data is written; it never silently becomes ordinary `/tmp` storage.

The shared ResourceLedger is the enforcement record for allocations, ownership, reservations, retention, and transitions. It is a new deliverable, not an existing class assumed by this plan. Filesystem quota counters remain the authority for actual usage. F25 does not implement a parallel Python disk-accounting algorithm.

Scope includes engine connectors, low-level exported primitives, output staging, subset intermediates, and isolated execution. Permanent inputs and successfully published outputs have their own retention policies; their temporary representations remain in scope. Dependencies F13, F23-F24, F26, and F45 come from the supplied MASTER contract. Their feature numbers do not prove that a specific engine interface exists. Resolve their actual contracts at the cross-surface gate without inventing prerequisite implementations.

Non-goals: a new cipher, a userspace encrypted random-access filesystem, a distributed lock service inside this library, general mid-query resume, changed masking results, a rewrite of memory routing, or protection against arbitrary code running with the engine's own privileges. F25's checkpoint support is a safe storage/retention contract. It does not make DuckDB query state or current operators resumable.

### 1.2 Grounding record and limitations

Searches actually run used `rg`, the repository's preferred equivalent of the requested recursive grep:

```text
rg -n 'tempfile|TemporaryDirectory|mkdtemp|spill|scratch|\.parquet|NamedTemporary' src/decoy_engine
rg -n 'cryptography|Fernet|HKDF|AES' src/decoy_engine
```

A second write census covered `open`, `write_*`, Arrow IPC/OSFile/ParquetWriter, `COPY`, all `duckdb.connect` calls, mkdir/rename, pandas serializers, joblib, logging, and Rust file creation. The broader repository scan separated scripts, test fixtures, and historical prose from production writers. No Rust file-write site was found by that scan. This is source evidence, not proof about compiled dependencies.

All file:line anchors below were opened in this checkout. Bare proposed paths are explicitly new deliverables. Existing line numbers describe this baseline, not the future implementation.

* `docs/plans/2026-09-26-s10-s11-tmpdir-localstage.md` is absent here. The corresponding platform plan, G14, P-C4, MX-04, platform orphaned-lock recovery, and `decoy-platform/docs/ROADMAP.md` are **asserted, verify before build**. Do not invent their line numbers or recovery API.
* The qmd recall attempt failed with `SQLITE_READONLY` during initialization. No indexed snippet was used as evidence. There is no `graphify-out/graph.json` in this checkout; direct source inspection grounds this draft.
* The OOC cap is a tree walk using logical file lengths, with stat errors ignored: `src/decoy_engine/execution/out_of_core/_budget.py:507`. It is explicitly point-in-time at `:524`; the runner checks after each table at `src/decoy_engine/execution/out_of_core/_runner.py:300`. It is not a hard write-time quota.
* `src/decoy_engine/execution/out_of_core/_duckdb.py:37` creates/chmods the spill directory and configures memory and threads at `:54`. It does not set `max_temp_directory_size`. Keep these memory controls; do not describe them as a process-wide memory guarantee.
* Atomic visibility is not automatically crash durability. The transactional sink renames at `src/decoy_engine/execution/_transactional_sink.py:295`; fixed-width publication already flushes, fsyncs, renames, and fsyncs its parent at `src/decoy_engine/profile/_fixed_width_writer.py:339`.
* The governor explicitly has no mid-job checkpointing: `src/decoy_engine/execution/_governor.py:28`. No persistent engine checkpoint writer was found. A checkpoint resource kind and real storage-level restart tests are proposed below, not claimed as shipped functionality.

### 1.3 Complete production temporary-path inventory

This is the migration checklist and the initial sentry manifest. An inventory row can own several physical files, but no row permits an unbounded exemption for its module. Allocate before opening. Register opaque native spill directories before handing them to a library.

| ID | Actual producer and verified anchors | Bytes and required migration |
|---|---|---|
| T01 | `src/decoy_engine/execution/out_of_core/_runner.py:207`, `:269`, `:332` | Default `decoy-ooc-*` or caller `temp_dir`; `joins`, `relations`, `staged` trees. Replace reuse/chmod of a caller root with a fresh owned child and one attempt capability. Replace subtree deletion with ledger release. |
| T02 | `src/decoy_engine/execution/out_of_core/_stage.py:65`; `_runner.py:271` in the same package | `staged/<table>/masked_keys.parquet`, incremental ParquetWriter. Allocate registered staged-key file. |
| T03 | `src/decoy_engine/execution/out_of_core/_relation.py:448`, `:459`, `:513` | Per-parent `*_key_relation.parquet`, `duckdb/*_key_staged.parquet`, `*_key_winners.parquet`, plus native dedup spill. Register all three files and the opaque DB directory. |
| T04 | `src/decoy_engine/execution/out_of_core/_multi_parent.py:134`, `:146` | `merged_key_relation.parquet`, `duckdb/merged_key_staged.parquet`, `merged_key_winners.parquet`, native merge/dedup spill. Same registration, including partial COPY failure. |
| T05 | `src/decoy_engine/execution/out_of_core/_duckdb.py:27`; `_batch_join.py:150`, `_join.py:107`, `_stream_join.py:587` in that package | All helper-created DuckDB connections: batch parent TEMP TABLE, legacy child TEMP TABLE, streaming join/order operations, relation builders T03/T04, and quality T08. Managed opaque spill-directory handles replace arbitrary paths. Native filenames inherit quota and encryption automatically. |
| T06 | `src/decoy_engine/execution/out_of_core/_stream_driver.py:253`, `:273`; `_stream_join.py:242`; `_payload_store.py:94`, `:146`, `:206` in that package | `payload.arrow`, `raw_parent_keys.arrow`, per-edge `child_keys.arrow`. Preserve Arrow IPC and repeatable sequential reads. Do not convert types that Parquet cannot represent. |
| T07 | `src/decoy_engine/execution/out_of_core/_stream_join.py:554`; `_external_sort.py:352`, `:380`, `:420` in that package | Per-edge `reorder/`, initial Arrow runs, merge-pass runs, final run. Input and output runs coexist during merging and all count. Register before write, release after last reader closes. |
| T08 | `src/decoy_engine/execution/native/_pool_quality.py:244` | `pairs_<column>_<uuid>.parquet` with source/masked values, plus helper-created DuckDB spill. Register even if this helper is called independently. Preserve overlap isolation. |
| T09 | `src/decoy_engine/execution/_transactional_sink.py:174`, `:216`, `:262` | `_decoy_stage_*/<table>.parquet`, whole-table and streaming writes. Managed publication arena on destination filesystem, counted until durable ownership transfer. |
| T10 | `src/decoy_engine/execution/_chunked_output_sink.py:450`, `:459` | `_decoy_hold_*/00000000.arrow` etc., currently beside `sink.spill_parent`. Replace the naked spill-parent capability with manager allocation. Preserve schema hold-back replay and missing-capability failure. |
| T11 | `src/decoy_engine/execution/_isolated_run.py:328`, `:371`, `:387`, `:417` | `decoy-isolated-run-*` or supplied work root, `sources/<name>.parquet`, `payload.json`, result envelope. Payload can contain credentials. Parent registers before serialization; child receives attempt-scoped capability, never a fresh independent quota. |
| T12 | `src/decoy_engine/execution/_isolated_commit.py:56`, `:65`, `:89`; `src/decoy_engine/execution/_isolated_worker.py:123`, `:185`, `:64` | Sibling output stage or `work_root/staging_output`, output Parquet, `row_errors.json`, envelope writer. Include in-process fallback staging and child staging. These files remain owned after abnormal child exit. |
| T13 | `src/decoy_engine/connectors/postgres_snapshot.py:215`, `:418`, `:445`, `:494`, `:509` | Separate `spill-<run_id>` and `.stage-<run_id>/<schema>.<table>.parquet`, then `snapshot-<run_id>`. Migrate both. Preserve snapshot transaction, ordered COPY, timeout and extension controls. |
| T14 | `src/decoy_engine/subset/_materialize.py:52`, `:71`; `src/decoy_engine/subset/_api.py:181` | Filtered `<table>.parquet` and `subset-manifest.json`. Current API writes caller output directly, not a hidden temporary directory. When consumed by masking these are intermediates and must stay registered; standalone subset publication must stage under the manager then transfer ownership. Closure's row budget is not a byte quota. |
| T15 | `src/decoy_engine/quarantine.py:358` | `_decoy_quarantine_stage_*.jsonl`, raw quarantine data. Move single-file stage inside a 0700 destination-side arena and preserve primary-error/cleanup behavior. Direct durable JSONL at `:304` is separately classified below. |
| T16 | `src/decoy_engine/profile/_fixed_width_writer.py:322`, `:339` | `.decoy-fw-*.tmp`, potentially raw fixed-width rows. Manager allocates within destination-side arena; retain current fsync/rename discipline. |
| T17 | `src/decoy_engine/data_discovery.py:158`, `:179` | Independent in-memory DuckDB connection with no configured spill root. A result row limit does not bound query workspace. Register/configure its native spill path or disable spilling and reject the workload before unprotected spill. Do not overlook this non-execution-package consumer. |

Additional classifications, to prevent misleading census totals:

* S3/GCS/SFTP source adapters yield network chunks, not local spool files: `src/decoy_engine/connectors/s3.py:259`, `src/decoy_engine/connectors/gcs.py:188`, `src/decoy_engine/connectors/sftp.py:321`. Profiling's seekable remote reader is memory/range backed at `src/decoy_engine/profile/_cloud_readers.py:49`. Caller-side cloud-to-local spools remain a required integration inventory, **asserted, verify before build**. Do not fabricate an engine spool producer for these readers.
* Vault persistence at `src/decoy_engine/vault.py:286` serializes Parquet into an in-memory buffer, encrypts it, then writes the requested durable vault at `:300`. It is not plaintext temporary Parquet. Any caller temporary vault path or future staging must register. Do not change the vault format as part of F25.
* Direct quarantine JSONL (`src/decoy_engine/quarantine.py:304`), model-pack output (`src/decoy_engine/profiling/model_pack/trainer.py:539`), and rotating operational logs (`src/decoy_engine/internal/logging.py:101`) are durable writers, not scratch exemptions for their entire modules. Register them as explicit durable-output sinks in the write census. A new temporary sibling cannot inherit that classification.
* Shipped reference Parquet and input-only Parquet readers are not allocations. Benchmark/test fixture directories are test infrastructure, not production jobs. Run their engine work with managed arenas; maintain separate exact exemptions for fixture creation in syscall tests.
* New ledger storage, journals, key envelopes, checkpoint files, publication records, and sweep tombstones are themselves controlled resources. The manager cannot create a recursive exception for its own metadata.

### 1.4 Established solutions, surveyed before design

Online searches included `site.kernel.org fscrypt project quota encryption filesystems`, `site.man7.org fsync rename quotactl project quota`, `site.etcd.io concurrency lock lease fencing revision`, and `site.cryptography.io Fernet limitations memory`. Primary documentation was opened. The following selection is a proposed engineering composition, not a claim that these sources document Decoy's design.

| Problem | Established pattern and source | Decision |
|---|---|---|
| Private allocation | Python [tempfile](https://docs.python.org/3/library/tempfile.html), explicit parent and secure creation | Manager alone creates random private arenas; 0700 dirs and 0600 metadata, with parent/owner verification before exposing paths. |
| Durable publication | Linux [fsync](https://man7.org/linux/man-pages/man2/fsync.2.html) and [rename](https://man7.org/linux/man-pages/man2/rename.2.html) | Flush/close data, fsync files and affected directories, atomic rename on one filesystem, then durable completion record. No cross-device copy masquerading as atomic rename. |
| Actual capacity enforcement | Linux [quotactl project hard limits](https://man7.org/linux/man-pages/man2/quotactl.2.html) | Kernel-enforced project quotas, including native writes and deleted-but-open files. Tree scans remain diagnostics only. |
| Transparent at-rest coverage | Linux [fscrypt](https://docs.kernel.org/filesystems/fscrypt.html), managed through [fscryptctl](https://github.com/google/fscryptctl) | Qualify ext4 encryption plus project quota support on the actual deployment. Existing tools configure policy; no new encryption filesystem or raw ioctl implementation. |
| Small authenticated key envelopes | PyCA [Fernet](https://cryptography.io/en/stable/fernet/) | Reuse the installed crypto stack for bounded key envelopes. Fernet requires each message in memory; do not encrypt an entire spill file with it. |
| Local durable authority and live-writer exclusion | SQLite [transactions](https://www.sqlite.org/lang_transaction.html), [temporary-file inventory](https://www.sqlite.org/tempfiles.html), and Linux [flock](https://man7.org/linux/man-pages/man2/flock.2.html) | Short serialized ownership transactions plus a lifetime lock. SQLite sidecars are controlled resources; locks use a stable identity and survive child handoff. |
| Safe ownership expiry | etcd's [expired-lease/fencing example](https://github.com/etcd-io/etcd/blob/main/contrib/lock/README.md) | Lease expiry alone is insufficient. Compare ownership generation transactionally and fence resource access before deletion. This is a pattern source, not a new etcd dependency. |

Rejected alternatives: permission-only scratch does not protect an offline disk; post-write encryption leaves a plaintext window; Parquet-only encryption misses Arrow, JSON and native spill; DuckDB's own temp cap cannot account for other writers; periodic `du`/stat sampling cannot enforce a hard quota; a custom encrypted seekable stream and Python quota counter would recreate established storage mechanisms. Stop and return to the plan gate if the builder proposes either.

Every new scratch, quota-adapter, crypto-envelope, and sweep module must cite its applicable primary pattern in its module docstring and state its limitations. Local code reuse includes the vault's PyCA pattern, the existing canonical HKDF, and fixed-width fsync discipline. A thin lifecycle adapter is custom because Decoy must bind storage resources to its attempts and publication contract. Crypto and filesystem accounting are not custom.

### 1.5 Scratch manager, registration API, and quota construction

Proposed new package: `src/decoy_engine/scratch/`. Public types and operations are provisional names to freeze at plan gate:

```text
ScratchPolicy(job_id, attempt_id, quota_bytes, quota_inodes, retention, storage_profile)
ScratchManager.open_attempt(policy, storage_provider, ownership_authority)
Arena.allocate_file(kind, opaque_name) -> RegisteredFile
Arena.allocate_native_dir(kind, writer_id) -> NativeDirectory
Arena.allocate_publication(destination, retention_owner) -> PublicationStage
Arena.checkpoint(resource, recovery_descriptor, validator_or_manifest) -> CheckpointRef
Arena.release(resource) -> CleanupReport
ScratchManager.sweep(scope, authority) -> SweepReport
```

Pass a narrow typed arena capability through execution context and into each low-level producer. It contains attempt identity, fence generation, approved roots, quota assignment, and resource kind. A raw `Path` does not authorize writing. Registration is durable before a writable path/FD is returned. Opaque DB directories register their whole inherited namespace before connect; a bounded directory-level record is sufficient for filenames controlled by DuckDB. Python-created files have individual records. No retrospective `register(existing_path)` for arbitrary data. A subprocess child receives the arena capability and the liveness-lock file descriptor only through a dedicated restricted pipe or an inherited file descriptor cleared after a single read, never through argv, environment, or a discoverable path; A04 asserts this transport security.

Use generated opaque resource components, not table names or tenant strings as filesystem traversal. Reject symlinks, unexpected owner/mode, hard-link aliases, mount substitution, and path escape. Resolve beneath approved root directory descriptors. Never chmod, adopt, or recursively delete an arbitrary caller root. All child creation inherits an already verified encryption and quota domain. A crash during creation leaves a registered CREATING resource or a conservatively retained unknown object, not an unowned data directory.

The selected first deployment profile is Linux local ext4 with verified fscrypt v2 and enforced project quotas. This is a **qualification target**, not an assertion about the current host. A deployment-owned provisioning adapter supplies privileged setup; the engine does not acquire root or mount volumes. Pin tool/kernel/filesystem/library versions in the qualification evidence. Other platforms require equivalent independently proven adapters. Ordinary memory-only operations may continue; operations requiring temporary storage reject with `scratch_backend_unavailable` if no qualified profile exists. This is an intentional compatibility change requiring coordinated release, not an optional safety toggle.

Quota semantics:

1. The declared byte cap bounds filesystem-allocated data blocks charged to the attempt's project quota, including native spill, file tails, metadata files charged by that filesystem, and open-but-unlinked files. Report logical lengths separately. Round an unrepresentable requested cap down to the provider's enforcement unit, expose the effective cap, and reject a cap below the minimum usable allocation. Bound inode count separately and reserve filesystem metadata headroom.
2. On one filesystem, all attempt arenas share one project quota domain. On several filesystems, immutable sublimits sum to at most the attempt cap. Initial V1 does not dynamically rebalance them. Do not allocate the whole cap independently to each sink/connection/worker.
3. Host admission reserves these hard limits plus an explicit control-plane/metadata margin transactionally before allocation. All Decoy jobs on the managed volume use that allocator. A shared volume with uncontrolled writers cannot promise remaining free space; use a dedicated managed pool or reject that capacity guarantee. `statvfs` preflight is advisory, not a reservation.
4. Set/verify project inheritance and hard limits before any writer starts. Quota accounting comes from the kernel through maintained provisioning tools. The ledger stores allocation reservations and kernel observations, not a running sum of intercepted Python writes. Keep DuckDB memory/thread caps and add its temp-size limit as a second backstop only after testing the selected versions.
5. Quota/ENOSPC failures during write, writer close, footer flush, fsync, or SQL execution stop the attempt and prohibit publication. Return typed failure with effective cap, observed usage, arena/resource IDs, and retained-resource disposition. Preserve the primary failure if cleanup also fails. The shared failure reason is `scratch_quota_exceeded`; existing public wrappers retain their documented error code where required, including `out_of_core_temp_disk_exceeded`, and attach the shared report. Freeze other adapter mappings at Slice 0. Do not identify EDQUOT by parsing potentially sensitive native exception strings; use errno where preserved and provider quota evidence otherwise, with an explicit unknown-I/O classification.
6. Release capacity only after writers and descriptors close and the quota provider confirms reclamation or durable-output ownership transfer. A failed cleanup retains its charge and inventory. Never report zero just because a pathname disappeared.

ResourceLedger records: format version, opaque job/attempt/arena/resource IDs, root device/inode identity, resource kind, owner principal, monotonic fence generation, lease reference, quota-domain ID/limit, encryption-policy/key-version reference, recovery/retention classification, and lifecycle state. No DSNs, source values, raw keys, or user-derived filenames in control records.

For standalone local use, a proposed SQLite transactional ownership adapter uses the standard library, short `BEGIN IMMEDIATE` transactions, and conditional updates that verify affected-row counts. Select durable rollback journaling with full synchronization for V1; bound busy waits and treat timeout as unavailable authority. Do not disable journaling to avoid accounting for it. Use one durable control database per managed local pool, not one independent authority per process. Its DB/journal/WAL/SHM and bounded lock records live in a provider-provisioned, encrypted, quota-reserved control arena. That bootstrap arena has an explicit control-job owner, 0700 directory, finite byte/inode quota and durable retention policy, and is registered in the provisioning inventory before opening SQLite. Its temporary sidecars are owned by that control job; bootstrap is not an unregistered scratch exemption. Failure to reserve control space rejects admission; it must still be possible to record a data-quota breach. Set query temporary storage to memory for the bounded metadata workload; this does not eliminate durable rollback journals. Reject operations that can create uncontrolled auxiliary databases, including online VACUUM. Any remaining SQLite temporary storage must stay in a registered native directory. Test its actual files. The platform adapter must bind to its existing durable ownership authority, not run competing local lease decisions. The control arena's reservation is sized so it can always record a terminal failure (for example `scratch_quota_exceeded`) for every other active arena even when near its own limit: recording a data-quota breach can never itself fail on a control-quota limit, and a new acceptance test proves it. The control-arena bootstrap verifies its DB, journal/WAL, and liveness-lock paths all resolve to one device and filesystem, failing otherwise (covered by A13).

Design notes: one resource descriptor is the source of truth for identity and retention; policy is separated from storage capabilities because Linux provisioning and platform lease authority have different owners. Typed contexts avoid long path/key/limit argument lists. Small focused modules hide crypto and quota mechanics from producers. Avoid a universal resource framework for unrelated memory/CPU budgets; expose the scratch ledger seam for the named carrier features to consume.

### 1.6 At-rest protection and publication

The package already depends on `cryptography` (`pyproject.toml:157`). `src/decoy_engine/vault.py:128` uses Fernet and domain-separated derivation; `src/decoy_engine/keyprovider.py:123` validates real secrets. `src/decoy_engine/context.py:348` delegates HKDF to the canonical implementation. Reuse these dependencies and derivation practice, not vault private functions, its seed fallback, or its file format.

Data-path encryption is transparent filesystem encryption, so Arrow IPC, Parquet random access, native DuckDB spills, JSON, and temporary fixed-width files remain ordinary library formats inside the protected mount. Use a fresh OS-CSPRNG arena data key of the size required by the approved fscrypt policy. The key provider supplies entropy and purpose-separated wrapping material; no seed-derived or masking-output-derived scratch key is allowed. Protect a resumable arena's small recovery envelope with PyCA Fernet under a separately versioned scratch wrapping key derived using the existing HKDF. Authenticate the arena/job/policy/version binding inside that envelope and verify it against the trusted ledger. Do not invent chunk framing, nonce management, or an encrypted random-access file protocol.

The fscrypt source documents inherited file/name encryption, visible filesystem metadata, lack of protection against root with loaded keys, policy restrictions on rename, and potentially incomplete key removal. These limits constrain the design. Content authentication for mutable scratch is not claimed by filesystem encryption; authenticated key envelopes do not turn it into tamper-proof storage. Cross-host or hostile-storage checkpoint integrity needs the checkpoint owner's validated format and is outside this local profile.

**Publication must not break encryption or atomicity.** Ephemeral scratch and durable publication stages are different retention classes under the same manager. A publication stage is allocated on the destination filesystem under the destination's approved persistent encryption policy and a per-attempt quota domain. Its key lifetime is owned by the durable destination, not the ephemeral arena. The manager verifies same-filesystem and compatible encryption policy before data production. Unsupported destinations fail before staging; there is no plaintext sibling or copy fallback. Where a copy from ephemeral scratch is necessary, it goes only to another registered, quota-charged protected stage, then the existing single rename publishes it.

Before rename: seal/close writers, fsync data and stage directory, and durably record PUBLISHING with source/destination identity and retention owner. After rename: fsync affected parents, then record PUBLISHED and transfer quota/retention ownership. A crash between rename and ledger completion is reconciled under the publication lock using recorded identities. The sweep always retains ambiguous publication state. Promotion must not remove encryption keys needed by final output or allow quota transfer to exceed the durable storage budget. F25 preserves each existing publisher's transaction boundary; it does not promise one atomic transaction across independently published output and quarantine artifacts.

### 1.7 Threat model and key recovery

Assets include raw source columns, source-to-masked mappings, credentials in isolated payloads, raw quarantine rows, and checkpoint state. Private directories protect against other Unix users; encryption protects storage when keys are unavailable. Neither protects against root, a compromised engine process, or another job sharing that principal and key access. Strong inter-tenant isolation requires the worker's process/identity boundary.

| Policy | Custody and crash behavior | Cleanup/resume rule |
|---|---|---|
| Ephemeral, non-resumable | Fresh arena key, no durable recovery envelope. Worker/key custodian holds it only for the attempt. A process crash may leave a kernel-loaded key, so “lost on crash” is a recovery promise, not instant cryptographic erasure. | Never advertise resume. After fencing and closing users, attempt key removal and record busy/incomplete removal. A host restart without retained keys cannot recover the arena. Authorized orphan cleanup can still delete it. |
| Resumable storage | Persist and fsync the authenticated recovery envelope under a durable approved wrapping-key reference before marking a checkpoint valid. Keep the versioned wrapping key accessible across worker/host restart through the caller's key service. | A new owner must obtain a new fence, authorize unwrap, authenticate identity, and validate checkpoint format/completeness before resume. Unsupported key-provider recovery refuses checkpoint creation. |
| Durable publication | Persistent destination policy and key custody, established before publication. | Survives attempt cleanup. It is not swept or rendered unreadable when ephemeral keys are removed. |

Checkpoint validity is a committed state, never a filename convention. Register a fresh checkpoint generation as WRITING; write its payload and recovery envelope, close and fsync both, then atomically publish and fsync the checkpoint manifest that binds their identities and the consumer format/version. Only then CAS the durable ledger to CHECKPOINT_VALID under the current owner fence. Keep the previous valid generation until this transition completes. A crash leaves the previous checkpoint valid and the new generation incomplete or ambiguous, which startup retains for reconciliation. Resume requires the consumer to validate the complete format before returning a usable checkpoint handle. `Arena.checkpoint` accepts a validator callable or an expected-contents manifest (files, sizes, checksums); after `CHECKPOINT_VALID` the manager can run `verify()` to distinguish a structurally complete but encrypted checkpoint from a corrupted or partially written one, so provably broken checkpoints can be garbage-collected rather than retained forever. A09 exercises this verification step.

Missing, revoked, wrong-version, or unavailable wrapping keys produce `scratch_recovery_key_unavailable`; authentication failure produces `scratch_recovery_invalid`. Both retain the checkpoint and emit a safe diagnostic. Key failure is never evidence that the checkpoint is disposable. Rotation preserves old versions while referenced, or rewraps and durably verifies envelopes before retiring them. Rewrap failure leaves the old valid envelope. Never place key bytes in configs, manifests, argv, environment dumps, or the isolated JSON payload; use an inherited restricted channel or caller key service.

Swap, core dumps, hibernation and backups are deployment controls: disable them for the worker or independently encrypt/protect them with documented custody. Filesystem encryption does not cover plaintext RAM or an application-level backup taken while unlocked. Exclude ephemeral arenas from backups; align checkpoint backup retention with key retention. Ordinary unlink is not secure erasure on SSDs, snapshots, journaled storage or backups. Key removal cannot erase copied keys, unlocked backups, page caches, or busy kernel users. Reports must distinguish deleted, retained, key-removal-pending, and unknown; no unconditional “securely erased” claim.

### 1.8 Lease-checked orphan sweep

The engine exports a bounded sweep operation; the CLI/worker decides when to call it. No engine background daemon or import-time recursive cleanup.

Ownership authority operations must atomically compare `(owner, attempt, generation, lease, state)` and advance the fence. Local leases use one transactional authority and conservative clock handling: expiry is only candidate selection. Clock jumps, authority outage, unverifiable schema/ownership, and partial manifests retain resources. PID existence, PID absence, mtime, and a directory prefix are never deletion authority.

A writer holds an arena liveness lock for the complete lifetime of open native/Arrow handles. The local profile uses kernel advisory locks with verified single-host filesystem semantics. Every child that can write must hold or inherit the liveness lock independently of parent survival; an untracked subprocess is inadmissible. Inherited lock descriptors close only after that participant stops writing; do not issue a shared-description unlock while another participant still writes. Lock files have stable identities in the control arena and are never replaced while referenced. A sweep must obtain the exclusive lock as well as a successful authority CAS. This closes the stale-native-writer gap: changing a database fence cannot revoke an already open native file descriptor. If an expired worker is paused but still holds its lock, retain the arena. Worker lifecycle may first stop and reap its isolated execution group, then retry. Cross-host shared filesystems are unsupported until equivalent storage-level fencing is proven.

Sweep sequence:

1. Enumerate only registered arenas under provisioned roots; validate device/inode, ownership and format without following links. Unknown entries are reported for reconciliation, not deleted by prefix.
2. Read retention/publication/checkpoint state from the durable authority. Active lease, valid checkpoint, resumable hold, PUBLISHING, PUBLISHED, or unknown state is ineligible. An expired lease alone does not cancel checkpoint retention.
3. Acquire exclusive liveness lock; transactionally recheck lease, retention, identity and generation, then claim REAPING with a new generation. Renewal/resume and the reaper race through the same CAS; only one wins.
4. Hold the lock through deletion. Fence all new allocations, checkpointing and publishing. Revalidate immediately before destructive work. No caller may recreate the same arena identity.
5. Delete only the owned arena. Close/revoke keys as applicable, fsync removal, query quota reclamation, then mark REAPED. Partial deletion stays REAPING with remaining charges and bounded retries. A second sweep is idempotent.

Startup runs reconciliation or this same conservative sweep, never unconditional `rmtree`. Old unregistered directories require a separate authorized legacy-inventory procedure. They cannot be retroactively attributed from their names. This composes with platform orphaned-lock recovery through one authority adapter; its exact integration is **asserted, verify before build**.

### 1.9 Behavior contract, failure modes, and acceptance tests

Acceptance is specified here before implementation slices. New test names below are deliverables, not existing files. Use synthetic sentinels, never production source data. Each negative test must demonstrate that it exercises a real allocation/write or contested transition.

| Test | Scenario and observable acceptance |
|---|---|
| A01 Ownership and isolation | Create two concurrent attempts under permissive umask. All arenas are 0700, metadata 0600 from creation, IDs differ, and registration precedes the first data write. Reject traversal, symlink substitution, mount/owner mismatch, and a caller root containing unrelated files without changing that root. |
| A02 Hard quota and report | Force each writer family T02-T17 beyond a small real quota, including one large write before any table boundary and a footer/close failure. The write fails without exceeding the effective kernel cap; attempt stops and output is uncommitted. Typed report identifies cap/usage/resources and cleanup outcome without data values. Another job still writes within its allocation and pool reserve remains available. Separately exhaust the inode quota with zero-byte files and assert the correct typed failure and report, so a runaway tiny-file producer cannot evade the byte cap. |
| A03 Concurrency/accounting | Concurrent DuckDB connections, Arrow writes, multi-mount sublimits, merge-input/output overlap, and parent/child writers share one attempt budget. Exercise truncate, replacement and deleted-but-open files. Kernel usage controls release; failed cleanup remains charged. No per-connection multiplication of quota. |
| A04 Coverage and parity | Execute every T row with actual writes and real spill, both OOC lanes, all applicable native/no-companion paths, full and streamed sinks, isolated/fallback runs, subset-then-mask, snapshot, discovery, quarantine and fixed-width. OS tracing finds every data write under a registered resource or an exact durable-output exemption. Values, schema, order, warnings and existing deterministic output-byte contracts match baseline. |
| A05 Encryption demonstration | On the selected backend, round-trip IPC, Parquet, JSON, fixed-width and actual DuckDB spill. Verify encryption policy on created files; force spill and observe nonzero charged bytes. Offline/remounted ciphertext inspection cannot find known plaintext sentinels; unauthorized keyless reads fail. Reinserting the correct key restores data. A plaintext control makes the sentinel detector fail as expected. Mounted plaintext absence alone is not evidence. |
| A06 Envelopes and key failures | Property-test authenticated envelope round-trips. Wrong key, tampering, arena-envelope substitution, wrong version, missing service and revocation fail closed. No key/data in exceptions, repr, logs, manifests, payload.json or process arguments. Preserve existing vault round-trips unchanged. |
| A07 Active arena safety | Expired candidate races heartbeat, resume, second sweeper and paused native writer. Active or lock-held arenas survive unchanged. CAS loser cannot delete. Reused PID has no effect. Inject clock jumps, authority errors and ownership mismatch; all retain safely. |
| A08 Orphan recovery | Kill worker after registration, first write, flush and cleanup start. After authority expiry and exclusive fencing, sweep removes only abandoned ephemeral arena, releases quota, and reports it. Kill sweeper mid-delete; retry completes idempotently. Cleanup failure reports retained bytes/resources, not success. |
| A09 Checkpoint survival | Write a real registered storage checkpoint and durable recovery envelope, restart a fresh manager/process, expire the old lease, and run startup cleanup. Checkpoint bytes and key reference survive and authorized reopen round-trips. Repeat with unavailable key, interrupted checkpoint commit, old schema and expiry racing retention renewal: no valid checkpoint is erased. A fixture is storage-level evidence, not operator-resume evidence. |
| A10 Publication crash matrix | Fault before/after file fsync, stage fsync, PUBLISHING record, rename, parent fsync and PUBLISHED record. Existing output remains untouched or new output is complete. No partial output is reported committed. Ambiguous durable state is retained for reconciliation. Final output stays readable after ephemeral key destruction. Cross-device/policy mismatch rejects before data staging. |
| A11 Ephemeral versus resumable | Crash ephemeral owner: no durable key envelope and resume rejected. Simulate lingering kernel key and incomplete removal; report limitations truthfully. Resumable owner restart plus key rotation succeeds under the retained version; unavailable old key retains data. |
| A12 Sentry teeth | Inject an unregistered tempfile, aliased Arrow writer, new DuckDB connect, SQL COPY, hardcoded temporary path, new execution module, and changed allowlisted producer. Each makes the sentry fail. An unused stale manifest entry also fails. An integration mutation that spills outside the arena is detected at the OS boundary, including a native write. Add an `O_TMPFILE` / `open`+`unlink` producer whose write the syscall trace must catch as unregistered, since such files consume quota until the last descriptor closes. |
| A13 Unsupported backend/control failure | No quotas, encryption policy missing, provider revoked, unsafe destination, control arena full, or unsupported shared filesystem: reject before raw bytes, with no plaintext fallback. Inject a crash during arena setup and confirm reconciliation never deletes unrelated files. |
| A14 Measured overhead | Run the benchmark protocol below with correctness assertions and archive raw measurements plus environment. A summary without actual native-spill evidence or without the plaintext/quota-only controls fails this acceptance. |

Encryption/ledger benchmark protocol: fixed synthetic datasets and seeds; tiny job for setup latency, large sequential spool, wide IPC reorder with multiple merge passes, DuckDB join/dedup forced beyond memory, subset-then-mask, and destination staging. Measure the baseline checkout, manager plus quota on disposable plaintext synthetic storage as an experimental control, and the full encrypted profile. Only the protected profile is production-admissible. Keep library versions, compression, row groups, memory/thread caps and hardware constant. Run warmup then at least five measured repetitions per case, cold and warm cache separately where controllable. Record all samples, median, range and p95 with sample-count caveat; wall time, throughput, CPU, RSS, allocated-byte peak, IO bytes, setup/cleanup/unwrap latency and quota/fence outcomes. Include concurrent attempts. Record kernel, filesystem flags, tool versions and CPU crypto capabilities.

Do not adopt a percentage overhead estimate. Before implementation acceptance, reviewers set deployment throughput/latency budgets from the measured baseline and workload requirements; preserve those budgets for the full-profile comparison. Correctness, hard quota, no bypass and checkpoint safety are unconditional gates. A performance miss returns to profile selection/optimization and cannot disable encryption or weaken tests. Existing bounded-RSS behavior must remain intact: buffered readers at `src/decoy_engine/execution/out_of_core/_payload_store.py:244` and `_external_sort_run.py:37` must not become whole-file decryptions or new memory maps.

## 2. Single choke-point and CI SENTRY

Deliverable: **Scratch Allocation Sentry**, proposed `tests/sentry/test_scratch_allocation_sentry.py`, with one machine-readable producer manifest under `tests/sentry/` (new). T01-T17 seed it. It mirrors the broad scan plus deliberate connection allowlist at `tests/sentry/test_physical_seam_disconnection.py:173` and stale-entry check at `:192`. That precedent is verified, not a claim that scratch enforcement already exists.

The runtime choke-point is ScratchManager. All temporary producers require RegisteredFile, NativeDirectory or PublicationStage capabilities. Only storage adapters unwrap native paths. Lower-level APIs cannot opt out by accepting an arbitrary directory. Root creation, project/quota assignment, key/policy setup, durable ownership registration and lease validation precede capability issuance. Nested producers reuse the same attempt ledger. Directory-based native writers inherit the storage boundary without intercepting each write.

The sentry has three complementary checks:

1. Scan all production sources, not a hand-maintained subset of execution modules. Resolve Python imports/aliases and inspect calls for allocation, write/create modes, serializers, DuckDB connections/configuration, SQL export and deletion. Include string/name scans as a conservative backstop, plus native-source and subprocess writer surfaces. Any new candidate must be classified. Existing durable writes require exact call-site exemptions with rationale.
2. Each allowed producer has a qualified symbol, normalized AST/body fingerprint, resource kind, allocation wrapper and acceptance witness. A new or changed producer fails until its binding and witness are reviewed. Whole-module exclusions are prohibited. Stale entries fail. Changes to entrypoints or dependency spill capabilities require updated route coverage; mere presence of an `import scratch` is not proof of use.
3. Run A04/A12 in fresh subprocesses with native syscalls traced. Trace create/write/rename/unlink and inherited descriptors, including files created then unlinked; an end-of-run directory listing is insufficient. Correlate with ledger registration timing. Include actual library-induced spill and its cleanup. Tests must fail if a workload did not spill when it was intended to.

Static analysis is a drift guard, not a proof against arbitrary dynamic Python. The capability boundary, inherited kernel protection, exact producer review and OS-level tests provide the combined evidence. CI must not label a mocked filesystem test as encryption/quota qualification. Keep the fast sentry in the existing regression suite (`.github/workflows/ci.yml:124`, `:143`); add a required Linux storage integration job with a provisioned test volume. Missing privileges/backend must fail that job's setup, not skip it green. Other OS jobs assert the documented fail-closed behavior until qualified.

## 3. PLAN

Every slice starts by implementing its named acceptance witnesses, preserving the FRAME criteria. Proposed package/test/benchmark paths below are new deliverables. Existing anchors identify integration seams, not files to invent. All source slices require lint, format, typing, relevant existing suites, sentries, per-unit branch coverage and mutation evidence for security-critical transitions. Never weaken an accepted assertion to pass a gate.

### Slice 0: Qualify the storage profile and freeze integration contracts

**Scope:** reconcile the inventory against current build HEAD; obtain the missing platform plan and lifecycle/key contracts; prove ext4 quota/encryption coexistence, native spill, same-policy publication and quota transfer on the intended deployment. Open actual F13/F23-F24/F26/F45 contracts and record their interfaces. Prototype through maintained tools using disposable synthetic fixtures only. Freeze limits, supported versions, output-directory requirements and public failure behavior. Deliver a dependency-verification report as the hard gate that blocks all later slices: a working `fscryptctl` + `quotactl` prototype demonstrating the exact arena-creation sequence and proving a test binary's native writes are charged to the project quota; the explicit contract subordinating the engine's local SQLite ledger to the platform's durable ownership authority (never two competing lease sources of truth); the worker/CLI hooks for secret injection, lease maintenance and sweep invocation; and the caller-side cloud-to-local spool contract. An unavailable or divergent contract forces a plan revision before build.

**Anchors:** `src/decoy_engine/execution/out_of_core/_duckdb.py:27`, `src/decoy_engine/data_discovery.py:179`, `src/decoy_engine/connectors/postgres_snapshot.py:221`, `src/decoy_engine/execution/_transactional_sink.py:295`, `pyproject.toml:88`, `:157`. The broad DuckDB lower bound is not a certified encryption/spill matrix.

**Acceptance:** qualifying probes for A02, A05, A10, A13 and baseline A14. Freeze exact platform authority/lock integration from real source. Establish whether destination quota/project transfer and encryption-policy-preserving rename work as required.

**Gate:** Gemini/Dennis plan findings resolved on the exact document; backend evidence supports the proposed contract. If the deployment cannot provide the hard boundary, stop and revise the profile. Do not substitute hand-written crypto/accounting or claim F25 complete on the strength of an interface alone. Run this qualification against the ACTUAL shipped self-hosted deployment baseline, not a lab ext4 box; the owner must explicitly accept that temp-storage operations hard-fail with `scratch_backend_unavailable` on any customer host lacking ext4 + fscrypt v2 + project quotas, or the profile is revised before build. (Owner-decision carry-forward: Decoy ships self-hosted to customers who control their own filesystems.)

### Slice 1: Scratch manager, ResourceLedger, registration and sentry

**Scope:** introduce typed capabilities, storage-provider interface, local transactional ledger, restrictive allocation, hard quota assignment, control-arena bootstrap, safe errors and cleanup reports. Implement the initial producer manifest and sentry mutation tests. Include the full retention/state schema now so later sweep/key slices do not reinterpret old records unsafely. Initially disconnected from production execution until the selected backend is qualified.

**Anchors:** `src/decoy_engine/execution/out_of_core/_budget.py:507`, `:524`; `tests/sentry/test_physical_seam_disconnection.py:173`, `:192`; `.github/workflows/ci.yml:143`.

**Acceptance:** A01-A03, A12-A13 using real quota enforcement plus deterministic authority-fault tests. Verify control DB sidecars and setup-crash recovery. Mutation tests kill removal of ownership check, quota assignment, registration ordering and generation predicate.

**Gate:** no permissive fallback backend; no rolling Python actual-byte counter; no production bypass through raw paths; new module sizes meet repository caps. The temporary migration manifest may identify legacy producers explicitly, but final F25 activation cannot retain them.

### Slice 2: Migrate every OOC and native-quality allocation, T01-T08

**Scope:** thread the attempt capability through both OOC lanes and every helper caller. Replace root creation, masked-key staging, relation/merged relation files, IPC payload/raw/child key spools, all sorter runs and quality-pair spools. Register every DuckDB spill directory. Preserve format/schema/order and existing memory models. Route the old disk diagnostic through provider observations without treating it as enforcement.

**Anchors:** `_runner.py:207`, `:269`, `:300`; `_stage.py:65`; `_relation.py:448`; `_multi_parent.py:134`; `_payload_store.py:94`, `:146`, `:206`; `_external_sort.py:352`; `_batch_join.py:150`; `_join.py:107`; `_stream_join.py:587`, all under `src/decoy_engine/execution/out_of_core/`; `src/decoy_engine/execution/native/_pool_quality.py:244`.

**Acceptance:** A02-A04, including actual forced native spill and all direct low-level callers. Existing relation, batch-join, stream-join, multi-parent, runner, route-seam parity and bounded-memory suites remain meaningful. Early consumer close, writer constructor failure and native exception must release handles before quota reservations.

**Gate:** T01-T08 have no legacy exemption; syscall evidence and sentry agree. Both reorder and batch lanes pass with and without the native companion where supported. No mmap or whole-file buffering regression.

### Slice 3: Migrate remaining temporary surfaces, T09-T17

**Scope:** transactional and hold-back sinks; isolated parent/child/fallback staging and envelopes; PostgreSQL snapshot spill/export; subset output-as-intermediate and standalone publication; quarantine and fixed-width staging; discovery DuckDB. Coordinate caller spool contracts. Publication uses registered destination-side arenas, not a bypass for same-filesystem rename.

**Anchors:** `src/decoy_engine/execution/_transactional_sink.py:262`; `_chunked_output_sink.py:450`, `_isolated_run.py:328`, `_isolated_commit.py:56`, `_isolated_worker.py:123` under `src/decoy_engine/execution/`; `src/decoy_engine/connectors/postgres_snapshot.py:445`; `src/decoy_engine/subset/_api.py:181`; `src/decoy_engine/quarantine.py:358`; `src/decoy_engine/profile/_fixed_width_writer.py:322`; `src/decoy_engine/data_discovery.py:179`.

**Acceptance:** A01-A04, A10, A12-A13. Preserve subset closure-before-write behavior, snapshot ordering/transaction checks, quarantine commit fate, fixed-width output, isolated failure classification, and custom-sink failure behavior. A cloud spool consumes one source stream and stops reading on quota failure; no extra unregistered download.

**Gate:** all T rows have acceptance witnesses, no production legacy allowances remain, and destination incompatibility is visible before data writes. Confirm that parent and child do not get separate full-size quotas. Cross-surface consumers are either migrated or explicitly rejected; they cannot be silently excluded from the completion claim.

### Slice 4: At-rest encryption, key envelopes and measured overhead

**Scope:** wire the qualified encrypted backend for every arena and publication domain. Add purpose-separated PyCA key-envelope handling without changing vault/masking crypto. Transport child capabilities/key access safely. Deliver a reproducible benchmark driver and result record under the repository's existing scripts/docs conventions (new artifacts, names frozen at build).

**Anchors:** `src/decoy_engine/vault.py:128`, `:286`; `src/decoy_engine/keyprovider.py:123`; `src/decoy_engine/context.py:348`; `src/decoy_engine/execution/_isolated_run.py:387`; `src/decoy_engine/execution/out_of_core/_payload_store.py:244`; `pyproject.toml:157`.

**Acceptance:** A04-A06, A10-A11, A13-A14 on the qualified backend; retain byte-identical output guarantees while allowing nondeterministic encrypted storage bytes. Inspect swap/dump/backup policy evidence. Benchmark forced-spill workloads rather than quoting an estimate.

**Gate:** no file family uncovered; no decrypt-to-unmanaged-temp helper; actual native/library compatibility demonstrated. Publish measured overhead and limits for review. Slices 1-3 are internal migration increments and cannot ship as completed F25 before this gate. No release flips the default production write path onto a managed-but-unencrypted arena; managed-plaintext scratch is never shipped as an interim improvement.

### Slice 5: Lease/fence-checked orphan recovery

**Scope:** implement candidate selection, transactional claim, exclusive liveness fencing, bounded deletion and reconciliation. Replace cleanup that suppresses resource accounting with reported outcomes. Add startup entrypoint for callers, with no implicit cleanup in engine imports. Compose with the platform lock authority once verified.

**Anchors:** current cleanup to replace or wrap: `src/decoy_engine/execution/out_of_core/_runner.py:324`; `src/decoy_engine/execution/_transactional_sink.py:306`; `src/decoy_engine/execution/_isolated_run.py:357`; `src/decoy_engine/connectors/postgres_snapshot.py:517`. No current engine lease-reaper implementation is asserted.

**Acceptance:** A07-A10, A13. Include a paused live native writer, child surviving parent death, two simultaneous sweepers, renewal CAS, interrupted publication, partial deletion and unavailable authority. Kill/restart real subprocesses as well as testing state transitions.

**Gate:** no PID-only inference, no prefix-only deletion, no generation check without access fencing, no deletion of valid/unknown checkpoint or publication state. Platform orphan-lock recovery must consume the same decision instead of independently deleting paths.

### Slice 6: Recovery policy, compatibility and end-to-end completion

**Scope:** finalize versioned ephemeral/resumable policy, checkpoint storage commit/reopen, key rotation and retention behavior. Wire actual resume-capable consumers only where independently supported; unsupported operator resume fails clearly. Publish engine API/storage contract, CLI migration guidance, deployment requirements and measured limits. Keep legacy arenas out of automatic sweeping.

**Anchors:** `src/decoy_engine/execution/_governor.py:28` proves restart semantics to preserve; `src/decoy_engine/keyprovider.py:123` identifies existing secret-provider boundary; `src/decoy_engine/execution/_isolated_commit.py:73` identifies publication integration. New scratch APIs and test files are deliverables, not existing prerequisites.

**Acceptance:** all A01-A14, with A09/A11 executed across fresh process/host-key lifecycle and key-service outage. Consumer contract tests prove startup cleanup preserves valid checkpoints and final outputs. Include standalone library, CLI and worker lifecycles in release evidence.

**Gate:** Dennis adversarial implementation verdict, independent exact-artifact final gate per repository policy, Barry documentation reconciliation, required checks and qualification evidence all refer to the final revision. Existing relevant suites plus `tests/sentry`, security/privacy and full regression checks run; large-block test-flight gate follows CONTRIBUTING.md. A missing privileged test is an unresolved gap, not a pass. No merge/push is part of this draft task.

Rollout/rollback: inventory existing consumers before changing defaults. Require an explicit configured storage provider for temporary work; refuse old naked-directory behavior after activation. Keep format versions and key references in the ledger. Rollback stops new attempts and preserves retained arenas/checkpoints; an older binary must refuse unknown ledger versions rather than delete them. Resume or disposal uses a compatible recovery tool. Do not automatically migrate historical scratch contents or remove keys during a binary rollback.

## 4. Cross-surface notes and build blockers

| Surface | Contract to verify and implement | Evidence status |
|---|---|---|
| Engine connector adapters | Source streams may be memory-only; any local materialization obtains a managed file and stops source consumption on failure. PostgreSQL snapshot is already in this repo and is T13. | Engine anchors above verified. Caller spool implementations **asserted, verify before build**. |
| CLI | Configure approved storage/key provider; create one job/attempt capability; use managed staging for downloads and subset-then-mask; show quota and retained-resource reports; call conservative reconciliation. | CLI source paths and flags **asserted, verify before build**. No fabricated anchors. |
| Worker lifecycle | Provision quota/encryption domains, inject identity and key access, maintain leases, own execution-group fencing, account for all attempts, invoke authorized sweep, preserve checkpoint retention. | Worker authority and process-control interfaces **asserted, verify before build**. |
| Platform lock recovery | Reuse its durable job/attempt/lock authority and owner-generation rules. Lock recovery alone must not authorize arena deletion. | Existing lock recovery and MX-04 detail **asserted, verify before build**. |
| Roadmap and carrier features | Reconcile F13, F23-F24, F26, F45 contracts with the ResourceLedger seam; update platform F25 status only when evidence covers actual consumers. Retrieve S10/S11 plan and G14/P-C4 records. | `decoy-platform/docs/ROADMAP.md` and missing planning records **asserted, verify before build**. |

The qualification gate must resolve storage provisioning, output policy compatibility, quota transfer, key-service recovery and ownership-authority integration. These are concrete unanswered deployment questions, not excuses to implement an unenforced placeholder. This draft makes a falsifiable backend choice and specifies what would force revision.

Documentation ownership during implementation follows the repository role split. This first draft is authored directly as requested; it does not run or impersonate the subsequent Gemini or Dennis review.

## 5. Provenance

Draft verification: source/write census and cited-anchor existence checks completed; T01-T17 and A01-A14 are enumerated; no em-dashes or whitespace errors. Implementation tests, backend qualification and benchmarks have not run. The review fields below are intentionally empty.

### Gemini review

Gemini 2.5 Pro (plan gate, 2026-10-29): **GO-WITH-FIXES**. Assessed exceptionally strong; the capability model, kernel-quota authority, fscrypt honesty, lease-checked sweep, and sentry are all sound, with no viable T01-T17 bypass. Fixes folded: (Tier1) Slice 0 now delivers a hard dependency-verification report with a working fscryptctl+quotactl native-charge prototype and the single-lease-authority subordination contract, blocking later slices; (Tier2) the control arena is sized to always record a terminal failure even near its own limit, `quota_inodes` is a first-class policy field with an A02 inode-exhaustion test, and subprocess children receive the capability + lock fd only over a restricted pipe/inherited fd, never argv/env/path; (Tier3) `Arena.checkpoint` takes a validator/manifest with a manager `verify()` (A09), the control-arena bootstrap verifies single-device placement (A13), and A12 adds an `O_TMPFILE`/`open`+`unlink` sentry case. The standing risk Gemini named is the asserted platform dependencies, which the hardened Slice 0 manages.

### Dennis review

Dennis (repo-grounded plan gate, 2026-10-29): **GO**, 0 blocker / 0 high, 1 MEDIUM (Slice-0 carry-forward) / 2 LOW. Verified ~40 source anchors across T01-T17 plus the grounding/crypto/CI/sentry-precedent anchors first-hand against baseline `2a44723f`; confirmed the OOC cap is a point-in-time walk not a quota, no existing checkpoint writer or lease-reaper, no Rust write site, and exemplary phantom-prereq discipline (the ext4+fscrypt+quotactl profile is a qualification target, not an assertion). Judged the choke-point/sentry sound (the DB-fence-cannot-revoke-an-open-fd race is correctly closed by the exclusive kernel liveness lock held through deletion), the crypto/quota/sweep honest, and all seven folded Gemini fixes coherent. MEDIUM M1 (owner-decision carry-forward, now named in the Slice-0 gate): the fail-closed `scratch_backend_unavailable` posture hard-fails temp-storage operations on any host without ext4 + fscrypt v2 + project quotas, so Slice 0 must qualify against the actual shipped self-hosted deployment baseline and the owner must accept the hard-fail. Folded: L1 bars shipping managed-plaintext scratch as an interim improvement; L2 (platform contracts as the standing dependency) is carried as the known risk, bounded by the Slice-0 hard gate.

## 6. Revision 9 (2026-12-06): slices 4b, 5 and 6 checked against main

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `testing.md` (test depth, full-suite triggers), `security.md`, `destructive-operations.md`, `observability-and-resilience.md`, `proportionality.md`, `scope-discipline.md`, `reuse-first.md`, `api-and-compatibility.md`, `documentation.md`, `workspace-and-vcs.md`; engine `CLAUDE.md` (module size: aim 600, hard max 700) and `CODEMAP.md` "Where Things Go"; CLI `tests/sentry/layout/test_module_size.py` (limit 800).

Author: planner (Fable), 2026-12-06. Owner: Cam. Review: Dennis round 1 GO-WITH-FIXES (2026-12-06), six findings folded (list at the end of 6.14). Codex round 2 NO-GO on all four CLI slices (2026-12-06, on `8b21fafa9`); the review cap is reached, so the advisor revision below gives the simplest design that closes each finding (list at the end of 6.14). Next: one scoped Codex confirm.

Anchors: a path with no prefix is in this repository at `origin/main` `7d411754a` (engine 0.28.11 plus 16 commits). `C:` is the CLI repository at `origin/main` `7f7a4120`, which pins `decoy-engine==0.28.11` (`C:pyproject.toml:164`). I read every cited line at those heads. Nothing was run: no test, no benchmark, no DuckDB probe.

Risk: R2 for the section as a whole. Slice C-OR2 moves the cleanup of a folder that holds unmasked source rows. Slice C-OR3 deletes directories. C-OR1 is R1 (read-only).

Why this file and not the revision 6 rest plan: the CLI roadmap row 58 cites slices 4b, 5 and 6 of this file, and this is the only F25 plan file on `main`. The supersession notices for those slices are on plan branches only (`origin/plan/f25-v1-finish`), so a reader of `main` still sees them as open work. The revision 6 rest plan is on its own branch with a Codex GO for its exact text; a second copy on this branch could drift from it. This section does not change any slice of that plan.

### 6.1 Frame

CLI roadmap row 58 is "F25, 1.0 part: protected scratch and orphan recovery". Its state text ends: "plan slices 4b (at-rest encryption), 5 (orphan recovery) and 6 (recovery policy and end-to-end) still need a check against what #522 shipped". This section is that check, and the plan for what is left.

Verdict per slice:

| Slice of this file | Where it went | State on `main` | Left for row 58 |
|---|---|---|---|
| 4b, at-rest encryption | Owner call, plan revision 8.6 Q1: "Q1 at-rest encryption: **not in V1 (owner).**" (`origin/plan/f25-v1-finish:docs/plans/2026-10-30-f25-4c-consumer-capabilities.md:433`). Superseded on 2026-11-02 by the permissions-only profile. | Not built. The limit is written down: `docs/security/file-access-policy.md:326` ("Scratch is not encrypted ... Full-disk encryption is the user's control"), recorded per producer by #981. | No build. Roadmap text only (owner question OQ-2). Survey in 6.4. |
| 5, orphan recovery | Built as F26 slice E3 (row 74, closed 2026-12-05): `fileaccess.sweep_scratch` (`fileaccess/_reclaim.py:106`). | Engine half shipped: preview (#898) and removal (#919), with kill tests (`tests/fileaccess/scratch/test_scratch_sweep.py`, `test_scratch_sweep_apply.py`, `test_arena_reclaim_arm.py`). Both are in tag `v0.28.10` and later. | The sweep has no caller. See 6.2. Slices C-OR1, C-OR2 and (owner call) C-OR3 below. |
| 6, recovery policy and end to end | Checkpoint and resume policy: no checkpoint writer exists; resume is row 85 (Later). Activation and the fail-closed default: V2-LOG (revision 8.6 section 11). Crash tests T-A08 and T-A10: slice S4a of the revision 6 rest plan (passed). | Not built, by decision. | The end-to-end proof at the CLI layer is AT-D2 and AT-A1 below. Nothing else. |

### 6.2 Evidence: what a killed run leaves in 1.0, and who removes it

1. A stage opens one arena under `scratch_root()` with `stage_scratch()` (`fileaccess/_scratch.py:533-553`). The arena takes a shared `flock` before it gets its final name (`_mark_and_publish`, `fileaccess/_scratch.py:257-277`) and holds it until reclaim. A killed process loses the lock and leaves the arena, which holds spill files, staged copies and key tables of source values, in a 0700 directory.
2. `sweep_scratch(*, apply)` judges every exact arena name directly in `scratch_root()`: owner uid by `fstatat` without following, `O_NOFOLLOW` open, exact 0700 directory, marker token equal to the name's token, `LOCK_EX|LOCK_NB`, then every check again after the lock (`fileaccess/_reclaim.py:198-224`, `_judge_arena` at `fileaccess/_fdtree.py:545-571`). With `apply=True` a dead arena goes through the one removal arm (`_apply_arena_reclaim`, `fileaccess/_scratch.py:201-219`). The report holds counts only (`ReclaimReport`, `fileaccess/_scratch_reports.py:78-101`). On win32 the report is empty (`fileaccess/_reclaim.py:116-117`).
3. Nothing calls it. `git grep sweep_scratch origin/main -- src` in the engine finds only the definition and the facade export (`fileaccess/__init__.py:75`, `:276`). The same grep in the CLI `src/` finds nothing. The planned caller was the `decoy cleanup` command (F26 plan Q1: "the CLI command is the sweep's only V1 caller"). The owner moved that command to row 74b (1.3) on 2026-11-22. The F26 plan also lists "automatic cleanup at the start of `decoy run`" as a V1 non-goal.
4. So in 1.0 a run killed by `SIGKILL`, the OOM killer or a power loss leaves unmasked source data under the temp root. The user is not told. No command removes it. With the default `/tmp`, some hosts age it out (`systemd-tmpfiles`, the macOS periodic cleaner). With `TMPDIR` on a data disk, which is the usual setup for large jobs, nothing does. The disk cap of an out-of-core run is 0.9 of the free bytes at the root (`docs/security/file-access-policy.md:287`), so leftover spill also shrinks what later runs may use.
5. What the sweep cannot see today (`docs/security/file-access-policy.md:329-333`): the job directories of the profiling scan and the isolated route, an arena under a caller-named parent, and anything on Windows. The scan directory is `protected_scratch_dir(..., prefix="decoy-scan-integrity-")` at `profiling/_scan_integrity.py:243`. The isolated job directory has the prefix `decoy-isolated-run-` at `execution/_isolated_run.py:393`. Slices S2a-1c-iii-a and S3a of the revision 6 rest plan move both to `stage_scratch()` scopes, so both become arenas the sweep sees. That work has a passed plan and is not repeated here.
6. The CLI passes no caller-named scratch directory to the engine. `git grep -E 'temp_dir=|staging_dir=|spill_dir=|temp_directory=' origin/main -- src` in the CLI finds nothing. So for CLI runs every engine arena sits directly under the scratch root. The `under=` gap matters to library callers only.
7. The CLI makes one scratch directory of its own that holds source rows. `decoy run --duckdb-source` copies each relation to Parquet under `tempfile.mkdtemp(prefix="decoy-duckdb-")` (`C:src/decoy/cli/run/_prepare.py:422-426`, the `COPY` at `C:src/decoy/cli/_duckdb_source.py:140`) and removes it with `shutil.rmtree(..., ignore_errors=True)` (`C:src/decoy/cli/run/_flow.py:252-255`). After a kill it stays. It is not an arena, so no sweep can ever prove it dead. A failed removal is silent.

The V1 bar blocks on a function break, data loss or a leak to a non-admin. Leftover scratch is owner-only, so it is not a leak to another user. I still plan a small remainder, for two reasons. The row is a 1.0 row whose title names orphan recovery, and today no user can reach the recovery that shipped. And a masking tool that leaves unmasked rows on disk without a word after a crash fails the user in the one case they cannot see. The remainder below adds no command and no flag.

### 6.3 Merged state (checked 2026-12-06 with `gh pr list --state merged` and `git log origin/main`)

| PR | What it shipped | Matters here because |
|---|---|---|
| #494, #522 | The scratch arena; `connect_duckdb` on the arena | The marker and lock that make a dead arena provable |
| #788 (G6-1) | One scratch root and temp budget | `scratch_root()` (`fileaccess/_protected_dir.py:355`) is the one directory the sweep lists |
| #969 (G6-2) | `stage_scratch()`, the win32 stand-in | The entry C-OR2 uses. Not in 0.28.11: `stage_scratch` is absent from the facade at tag `v0.28.11` and present on `main` (`fileaccess/__init__.py:84`, `:275`) |
| #974 (G6-3), #981 (G6-4) | Hold-back spill on the arena; scratch at rest recorded per producer | The written limits in `file-access-policy.md` |
| #818, #975, #977, #979 | `remove_tree`, the connect sentry, strict discovery text, the worker read | Parts of the rest plan; no overlap with this section |
| #638, #641 (F26 E1, E2a) | Stage lock and marker; `reclaim_stages(apply=False)` | Stage reclaim stays with row 74b. `reclaim_stages(apply=True)` raises `NotImplementedError` (`fileaccess/_reclaim.py:84-85`) |
| #898, #919 (F26 E3b-1, E3b-2) | `sweep_scratch` preview and removal | The engine half of slice 5 |

No merged CLI PR calls the sweep. CLI PR #68 (`decoy local-cleanup`, row 74b) is open, not merged.

### 6.4 Established solutions and reuse

Orphan recovery. Surveyed: `systemd-tmpfiles(8)` (skips an entry whose BSD lock is held, takes an exclusive lock to clean), PostgreSQL (removes `pgsql_tmp` files at postmaster start, safe because one postmaster owns the data directory), DuckDB (removes its own temp directory when the database closes; a crash leaves it), pid files with a boot id or start time (weak: pids are reused and a pid proves no ownership of a directory), Maildir `tmp/` aging. The engine already uses the strong form: a kernel lock held for the owner's whole life, a marker that binds the directory to its name, and a recheck after the lock. Nothing new is needed in the engine. The open part is only who calls it and when. PostgreSQL's answer is "the next start"; the F26 plan's answer for 1.0 was "a command", and the command moved to 1.3.

At-rest encryption (slice 4b). Surveyed:

- Chunked AEAD with a random per-file key: the STREAM construction (Hoang, Reyhanitabar, Rogaway, Vizar, 2015), as used by `age` (ChaCha20-Poly1305, 64 KiB chunks) and Tink streaming AEAD (AES-GCM-HKDF). It suits files that one writer streams and one reader streams. Most engine scratch is written by DuckDB and Arrow natively and read with random access, so a Python stream wrapper does not cover it.
- Format-level encryption: Parquet modular encryption (pyarrow `parquet.encryption`; DuckDB `PRAGMA add_parquet_key` with `ENCRYPTION_CONFIG`) covers Parquet files only. Arrow IPC has no encryption. DuckDB encrypts its own temporary files only as part of an encrypted database in recent versions; the engine pin is `duckdb>=0.10.0,<2.0` (`pyproject.toml:88`) and uses in-memory connections with a `temp_directory`. Whether any pinned version can encrypt that spill is not verified.
- OS level: full-disk encryption (LUKS, FileVault, BitLocker) covers every writer and needs nothing from the engine. `fscrypt` per directory needs ext4 or f2fs, a policy set up by root, and fails closed on every other host (Dennis M1 on the first draft of this file). `tmpfs` keeps scratch in memory, which defeats the out-of-core route.
- Key lifetime: a key held only in process memory makes a killed run's scratch unreadable, which would also answer the retention problem in 6.2. It needs every writer covered first, and the list above shows two that are not (Arrow IPC, DuckDB spill).

Decision: no V1 build, as the owner decided. Full-disk encryption stays the stated control. A 1.x row would start with a qualification slice (which writers the pinned libraries can encrypt, measured overhead) before any design. That row is not planned here.

Reuse inventory for the slices below: `sweep_scratch`, `ReclaimReport`, `scratch_root`, `ScratchRootUnusable`, `stage_scratch`, `stage_child`, `ScratchArena.reclaim` (all on the `decoy_engine.fileaccess` facade); the CLI doctor row shape (`C:src/decoy/cli/cockpit.py:609-630`, `_resource_checks`); the run scope stack (`_scopes`, `C:src/decoy/cli/run/_prepare.py:332`); the CLI's one stderr console. No new engine code.

### 6.5 Guarantee and non-goals

After C-OR1, C-OR2 and C-OR4 (and C-OR3 if the owner says yes):

- R-G1. On POSIX, every directory that a `decoy run` or a `decoy.api` call makes for unmasked source rows is an engine arena directly under the scratch root, so a killed process leaves only directories that `sweep_scratch` can prove dead. (The engine arenas today, the DuckDB source snapshot after C-OR2, the Python API spool after C-OR4, the scan and isolated job directories after the rest plan's iii-a and S3a.)
- R-G2. `decoy doctor` and the start of `decoy run` tell the user how many dead scratch folders are under the scratch root. The check is read-only and never changes a run's exit code, stdout or JSON.
- R-G3 (C-OR3 only). The start of a real `decoy run` removes exactly what `sweep_scratch(apply=True)` removes, and says how many. That is two kinds of entry directly under the scratch root, each owned by the current user, mode 0700, with an exact arena name, and with the exclusive lock obtained: (a) an arena with a valid marker, proved dead, removed with its contents; (b) an empty directory with no marker, removed by `rmdir` (`fileaccess/_reclaim.py:52-58`, `fileaccess/_scratch.py:123`). It never touches a live arena, a foreign-owned entry, a link, an entry whose name or mode is not exact, an entry whose lock cannot be taken, or a directory that is not empty and has no valid marker (`kept`).
- R-G4. No output of these slices carries a path below the root, a file name from inside an arena, or a value.

Non-goals: at-rest encryption; a `decoy cleanup` command or any new flag (row 74b); reclaim of publication stages (row 74b); `sweep_scratch(under=...)` for library callers with a caller-named parent (V2-LOG); empty pending directories from a crash inside `open` (named limit L4, V2-LOG); Windows (the sweep is empty there; rows 89 and 6 are 1.0.1); checkpoint and resume (row 85); any change to engine code.

### 6.6 Behavior

C-OR1, the notice. One helper, `leftover_scratch()`, in `C:src/decoy/cli/io/_scratch_leftovers.py` and exported by the public `decoy.cli.io` package, calls `sweep_scratch(apply=False)` and returns a small frozen result: `dead` (the report's `eligible`), `unchecked` (true when `scope_unavailable` is set, or the engine raises `FileAccessUnavailable`: an unusable root, or a strict file access policy) and `variable` (which of `TMPDIR`, `TEMP`, `TMP` chose the root, or none for the system default).

- `decoy doctor` gets one row named `scratch`, kind `soft`. `dead == 0`: status `pass`, note `no leftover scratch`. `dead > 0`: status `warn`, note `<n> leftover scratch folder(s) from an interrupted run under the temp folder (<variable or "system default">); they may hold source data`. The count is the engine's `eligible` count, which also includes an empty arena-named directory, so the text says "may". `unchecked`: status `warn`, note `scratch folder could not be checked`. The exit code rule of doctor is unchanged (soft rows never fail it).
- `decoy run`, once, before `_prepare.prepare` makes any scratch (`C:src/decoy/cli/run/_flow.py`, inside `_phases`, real runs only, not `--rows` previews): when `dead > 0` it prints one warning line on the stderr console with the same text plus the action. The line names no folder pattern and gives no delete instruction. Without C-OR3 it ends `run decoy doctor to see the count; see the troubleshooting guide`. With C-OR3 the line reports the removal instead. Reason: a user can have a directory that matches `decoy-arena-v1-*`, is not empty and has no valid marker. The engine keeps it (`kept`, `fileaccess/_fdtree.py:545`). A notice that tells users to delete by pattern would have them delete data the engine preserves. The guide follows the same rule: it explains what the folders are and that only the engine can tell a dead one from a kept one, and it gives no glob and no `rm` command. It says removal is done by Decoy itself (C-OR3 on owner yes, or `decoy cleanup` in row 74b), and that a temp folder cleared at boot clears them too. In `--quiet` mode nothing is printed. In `--json` mode stdout is unchanged.
- `live`, `foreign`, `unproven`, `kept` and `lock_unavailable` entries are never counted as leftover.

C-OR2, the DuckDB source snapshot. `prepare` enters `stage_scratch(win32_stand_in=True)` on `_scopes` and takes `stage_child(stage, "duckdb-source")` as the destination for `acquire_relation`. The `mkdtemp` call, the `_duckdb_tmpdir` removal in `_flow.py:252-255` and its `ignore_errors` go. On POSIX the CLI calls the arena's `reclaim()` itself when the scope closes, and a `RETAINED` report gives one warning line (`scratch could not be removed; it holds source data`) and does not change the exit code. Order: `_scopes` is the `ExitStack` opened at `C:src/decoy/cli/run/_flow.py:196`, and it closes when the `with` block ends. That is after `_execute.execute` has read the staged Parquet, and before the `except` arm (where `_errors.fail` writes the failure envelope), before the `finally` block and its `_end_trace` call (`:252-258`), and before the success tail (`_render.finish`, the last line of `_phases`). So the reclaim runs before any envelope is written and before the trace ends. The reclaim only records its outcome on the run context. The warning line is printed later, at one place: a `finally` clause on the `try` in `execute` (`C:src/decoy/cli/run/_flow.py:148-153`), after its two `except` clauses. Every document of a run is written inside that `try` or inside one of those handlers: the success and findings envelope in `_result.finish`, which then raises `typer.Exit` for a nonzero result (`C:src/decoy/cli/run/_result.py:495`); the failure envelope in `_errors.fail` inside `_phases`; the refusal envelope in `_errors.refused`; and the Ctrl-C envelope in `_errors.interrupted`, which runs after `_phases` and its `finally` have unwound. A `finally` on that same `try` runs after the handler body, so the line follows the complete envelope on success, on an enforced-findings exit, on an engine error, on a refusal and on Ctrl-C, and it is never skipped by an exit raised in the tail. The exit code is not changed. Nothing is printed from the `finally` inside `_phases`. The run result, the staged Parquet bytes and every refusal that happens before the first database access stay as they are (the comment at `C:src/decoy/cli/run/_prepare.py:400-402` states that order).

C-OR4, the Python API spool. `decoy.api` writes a caller's in-memory table to a Parquet file before the engine reads it (`C:src/decoy/api.py:314-321`, `pq.write_table` of the caller's rows into `create_private_temp(prefix="decoy-mask-<name>-")`, a file directly in the system temp folder, `C:src/decoy/_private_file.py:355-365`). The rows are unmasked source rows. The file is removed in a `finally` (`C:src/decoy/api.py:692-696`, and `:790-792` for scan), so a killed process leaves it, and no sweep can prove it dead. This is the same class as the DuckDB snapshot. C-OR4 moves the spool into `stage_child(stage, "api-source")` of one `stage_scratch(win32_stand_in=True)` arena per API call, entered before the first spool file is written and closed where the `finally` unlinks today. Each file is still made by `create_private_temp` (private, exclusive, 0600 before any byte is written), now with the arena child as its parent, so the file-level guarantee the API has today is kept. Results, errors and the refusal order (`_gate_in_memory_data` runs before any temp file, `C:src/decoy/api.py:332`, called at `:371`) stay as they are. The API has no console: a `RETAINED` reclaim is logged once at warning level through the module logger with the fixed text, and the call's result is unchanged.

C-OR3, removal at run start (only on owner yes to OQ-1). The same helper takes `apply=True` for a real run. The line becomes `removed <n> leftover scratch folder(s) from an interrupted run`. `failed > 0` adds `<m> could not be removed`. `decoy doctor`, `decoy validate`, `decoy scan` and `--rows` previews stay read-only. How this meets `destructive-operations.md`: the target is resolved exactly (full-match name, same inode before and after the lock, marker token equal to the name, owner uid, exact mode); no wildcard, no path walk, no link is followed; liveness is proved by the kernel lock, not by a pid or an age; the pass is bounded to the direct children of one directory, once per run; the outcome is counted and shown. There is no restore path, and none is needed in 1.0: a dead arena has no reader, because no run resumes (row 85). The standing authorization is the owner's answer to OQ-1, recorded in the roadmap decisions file.

### 6.7 Failure modes and exit paths

| Case | Expected |
|---|---|
| Clean exit, error exit, Ctrl-C | The owner reclaims its arena as today. Nothing is left; the notice counts 0. |
| `SIGKILL` or OOM kill mid-run | The arena stays, lock released. Next doctor or run: counted (C-OR1), removed (C-OR3). |
| Reboot or power loss | Every lock is gone, so every arena under the root is dead. Same as above. |
| Kill inside `ScratchArena.fresh` before the rename | An empty pending-name directory stays (L4). Not judged, not counted, not removed. |
| Two runs share one root | The other run's arena holds its shared lock: `live`, never counted, never removed. The other run finishes with the same output. |
| A run paused (`SIGSTOP`) for hours | Still holds its lock: `live`. |
| A killed parent whose isolated child still runs | Until rest-plan S3a the job directory is not an arena and is not judged. After S3a the child inherits the lock descriptor, so the arena is `live` until the child exits. |
| Entry with an arena-like name that is a symlink, a file, another user's directory, or not 0700 | `unproven` or `foreign`. Never opened through the link, never counted, never removed. |
| Exact name, no valid marker, not empty | `kept`. Never removed. |
| `flock` not supported on the file system | `lock_unavailable`. Never removed. Not counted. |
| Scratch root unusable (`TMPDIR` names a file or a missing directory) | The helper catches `FileAccessUnavailable` (`ScratchRootUnusable` is a subclass, `fileaccess/_protected_dir.py:71`) and returns `unchecked`. Doctor shows the warn row. `decoy run` prints nothing from the helper and then stops with the engine's own `runtime.scratch_root_unusable` refusal, as on `main`. |
| Root cannot be listed | `scope_unavailable`: `unchecked`. |
| Strict file access policy in the process | `sweep_scratch` calls `require_ambient` first (`fileaccess/_reclaim.py:117`, `fileaccess/_entry.py:110-115`), which raises `FileAccessUnavailable`. The helper catches `FileAccessUnavailable` and returns `unchecked`. Doctor shows the warn row `scratch folder could not be checked`. `decoy run` prints nothing from the helper and goes on. With C-OR3 nothing is removed. The CLI runs under the ambient policy today, so this is the path for an embedding that sets a strict policy, and the cell that keeps a policy refusal from ending a run that would otherwise work. |
| Read-only root | The preview works. With C-OR3 the removal fails: `failed` is counted and shown, the run goes on to its own result. |
| Sweeper killed mid-removal (C-OR3) | Residue is one of the three states `_apply_arena_reclaim` names; the next run finishes it. Covered at the engine layer by AT-E12; not repeated here. |
| A different `TMPDIR` than the killed run used | Its arenas are under another root and are not seen. The docs say so. |
| Windows | The engine report is empty: the row is `pass`, no line, no removal. C-OR2 uses the stand-in directory, removed on scope exit as the engine does it. |
| Removal of the run's own arena fails at scope exit (C-OR2) | One warning line, exit code unchanged. The arena is dead after exit, so the next run counts or removes it. |
| The helper itself raises anything else | Not caught. It is a defect and must fail loudly in tests. `FileAccessUnavailable` is the one class the helper handles, and it handles it by reporting `unchecked`, never by reporting `pass`. |
| Process killed during a Python API call with in-memory data (C-OR4) | Before C-OR4 a `decoy-mask-<name>-*.tmp` file with source rows stays in the temp folder and nothing counts it. After C-OR4 it is in a dead arena: counted by C-OR1, removed by C-OR3. |

### 6.8 Acceptance tests (written first; each fails before its slice unless marked control)

Fixtures: each test sets `TMPDIR` to a fresh directory. A "dead arena" is made by a real child process that opens `ScratchArena.fresh()` (exported by `decoy_engine.fileaccess` at the pinned `v0.28.11`; `stage_scratch` is not in that tag, so a C-OR1 test cannot use it), writes a file named with a sentinel and holding a sentinel, prints `ready` and is killed with `SIGKILL`. A "live arena" is the same child left paused. POSIX only unless a cell says win32.

C-OR1 (new `C:tests/e2e/test_scratch_leftovers.py`):

- AT-R1 doctor counts a dead arena. `decoy doctor --json` has a check `scratch` with status `warn` and a note with count 1 and `TMPDIR`. Exit 0. Fail-before: no `scratch` check.
- AT-R2 clean root. The check is `pass`, `no leftover scratch`. Fail-before: no check.
- AT-R3 a live arena is not leftover. With one paused child: status `pass`. After the check the child is resumed, writes a second file in its arena and exits 0. Fail-before: no check. This is the liveness cell.
- AT-R4 run-start line. A small real `decoy run` with one dead arena under the root: stderr has exactly one line with the fixed text and count 1; the exit code, stdout and the `--json` envelope equal those of the same run on a clean root (the envelope compared after dropping its time and run-id fields). With `--quiet`: no line. Fail-before: no line.
- AT-R5 the preview changes nothing. After AT-R1 and AT-R4 (without C-OR3) the dead arena, its marker and its sentinel file are still there, same inodes. Control for the engine's preview, red under mutation M-R2.
- AT-R6 unusable root. `TMPDIR` names a regular file: doctor shows `scratch` `warn`, `could not be checked`, exit 0. `decoy run` gives the same exit code and error code as on the base commit (captured in the test from a run with the helper patched out). Fail-before: no check.
- AT-R6b strict policy. With the engine sweep raising `FileAccessUnavailable` as `require_ambient` does (the test sets a strict policy through the engine's own test seam, or stubs the sweep if the CLI cannot set one): the helper returns `unchecked`, doctor shows `scratch` `warn`, `could not be checked`, exit 0, and a small real `decoy run` has the same exit code, stdout and envelope as with the helper patched out, and no line from the helper. Fail-before: no check. Red under M-R3.
- AT-R7 only `eligible` counts. Unit test of the helper with a stubbed report: `live=2, foreign=1, unproven=1, kept=1, lock_unavailable=1` gives `dead == 0`; `scope_unavailable=1` gives `unchecked`; an empty report (the win32 shape) gives `dead == 0`. Fail-before: no helper.
- AT-R8 value-free. The sentinel file name, the sentinel content and the arena's directory name are absent from stdout, stderr and the JSON of AT-R1 and AT-R4. Control, red under M-R5.

C-OR2 (in `C:tests/e2e/test_duckdb_source.py` and a new kill test beside it):

- AT-D1 the snapshot is an arena child. A hook between acquisition and the engine call records the snapshot's parent chain: it is `<root>/decoy-arena-v1-<16 hex>/duckdb-source`, both directories 0700 under umask 0. Fail-before: `<root>/decoy-duckdb-<random>`.
- AT-D2 a killed run is provable and removable. Start `decoy run --duckdb-source` on a table with a sentinel value, pause it at the same hook, `SIGKILL` it. Then `sweep_scratch(apply=False)` reports `eligible == 1`, and `sweep_scratch(apply=True)` reports `removed == 1` and no file under the root holds the sentinel. Fail-before: `eligible == 0` and `decoy-duckdb-*` with the sentinel Parquet stays after the sweep. This is the end-to-end cell of old slice 6.
- AT-D3 every normal exit leaves nothing. Success, a gate refusal after acquisition, an engine error and Ctrl-C: no arena-named entry is left under the root. The five existing spies on `mkdtemp` move to a spy on the stage entry and keep their assertions: `C:tests/e2e/test_duckdb_source.py:161-168`, `C:tests/e2e/config_explicit/test_config_explicit_run.py:316-334`, `C:tests/e2e/run_native/test_companion_required.py:204-215` (still asserts no snapshot is made on that path), `C:tests/e2e/test_run_otel.py:488`, `C:tests/e2e/test_run_validate_always.py:516-523`. Control for the exits that pass today; red for Ctrl-C only if the scope is entered wrongly (M-D2).
- AT-D4 a failed removal is said once, after the envelope, on every exit. With the arena's `reclaim` patched to return `RETAINED`, five cells with `--json`: a run that succeeds; a run that completes with enforced findings (nonzero exit from `_result.finish`); a run that fails with an engine error; a refusal raised after the snapshot is made; and Ctrl-C (`SIGINT` sent while the run is paused at the AT-D1 hook). In each: stdout parses as one complete envelope equal to the same run without the patch (time and run-id fields dropped); stderr has exactly one line with the fixed text; the exit code equals the unpatched run's. Order proof in each cell: the run is repeated with stdout and stderr on one pipe, and the warning line starts after the envelope's last byte. A sixth cell without `--json` asserts the one line and the unchanged exit code. Fail-before: silence (`ignore_errors=True`). Red under M-D4, M-D5 and M-D6.
- AT-D5 refusals still come first. A bad `--duckdb-source` flag, an unknown table and an invalid config refuse with no directory made under the root (an empty listing). Control: the existing order at `_prepare.py:400-421`, red under M-D3.
- AT-D6 win32 cell (Windows lane, `~/bin/win-run`, when the lane is up): the run completes through the stand-in and leaves nothing. If the lane is down the slice record says "not run"; it does not claim a pass.

C-OR4 (new `C:tests/unit/test_api_spool_scratch.py` and a kill test beside the C-OR2 one):

- AT-P0 the spool file is private while it exists (existing test, kept unchanged): `C:tests/e2e/private_file/test_private_surfaces.py:311` (`test_mask_spool_is_private_while_it_exists`) sets umask 0 and checks that the file already exists with mode 0600 when `pq.write_table` receives it. It must pass with no edit. Red under M-P4.
- AT-P1 the spool is an arena child. A hook after the spool write records the file's parent chain during `decoy.api` masking of a DataFrame: `<root>/decoy-arena-v1-<16 hex>/api-source`, both directories 0700 and the file 0600 under umask 0, one file per in-memory table for a call with two tables, and no `decoy-mask-*` entry directly under the root. Same for the scan entry. Fail-before: `<root>/decoy-mask-<name>-*.tmp`. The scan assertion at `C:tests/unit/api_scan/test_inputs.py:120`, which expects the spool directly under the temp root, changes to the arena child and keeps its fixed-name and removal checks.
- AT-P2 a killed call is provable and removable. A child process calls the API on a table with a sentinel value, pauses at the hook and is killed with `SIGKILL`. `sweep_scratch(apply=False)` reports `eligible == 1`; `sweep_scratch(apply=True)` reports `removed == 1` and no file under the root holds the sentinel. Fail-before: `eligible == 0` and the spool file with the sentinel stays.
- AT-P3 every normal exit leaves nothing. Success, a config refusal after staging and an engine error: no arena-named entry and no `decoy-mask-*` entry is left; results and raised errors equal the base commit's. Path inputs (no in-memory data) open no arena. Control for results; red under M-P2.
- AT-P4 refusals still come first. An undeclared table or column in in-memory data refuses with an empty listing under the root. Control, red under M-P3.

C-OR3 (only on owner yes; same file as C-OR1):

- AT-A1 the next run removes it. One dead arena with a sentinel file, then a small real `decoy run`: stderr has the `removed 1 ...` line, the arena is gone, no file under the root holds the sentinel, exit code and JSON equal the clean-root run. Fail-before (C-OR1 head): the arena is still there.
- AT-A2 a concurrent live run survives. Process A is a real `decoy run --duckdb-source` paused at the AT-D1 hook, holding its arena. Process B is a full `decoy run` in the same root. B's line does not count A. A is resumed and finishes with output equal to a solo run of A. Fail-before: not applicable on C-OR1 (nothing removes); red under M-A3.
- AT-A3 wrong entries survive, and the one markerless case the engine removes is shown. Under the root: a symlink with an exact arena name that points at a directory holding a user file; a regular file with an exact arena name; an exact-name directory with mode 0755; an exact-name 0700 directory with a user file and no marker. After a run all four are unchanged and the user files are intact. Control at this layer for the engine's judge; red under M-A4. Fifth entry: an empty, owner-owned, exact-name 0700 directory with no marker. It is removed by the run and counted in the line, as R-G3 (b) says.
- AT-A4 read-only paths do not remove. `decoy doctor`, `decoy validate` and `decoy run --rows 5` leave a dead arena in place. Red under M-A1.
- AT-A5 failed removal is counted. With the engine sweep stubbed to return `failed=1`: the line names 1 not removed, the run's exit code is unchanged.

Not run in this plan: any of the above. Each slice record names the head its tests and mutations ran on.

### 6.9 Named mutations (each must turn the named test red on the slice's final head)

- M-R1 the helper adds `live` to `dead`: AT-R3 and AT-R7 red.
- M-R2 the helper calls `sweep_scratch(apply=True)` on the C-OR1 head: AT-R5 red.
- M-R3 the helper catches only `ScratchRootUnusable`, or lets `FileAccessUnavailable` escape: AT-R6b red; letting both escape turns AT-R6 red too.
- M-R4 the run-start line goes to stdout: AT-R4 red.
- M-R5 the line prints the arena directory name: AT-R8 red.
- M-D1 restore `tempfile.mkdtemp`: AT-D1 and AT-D2 red.
- M-D2 open the stage outside `_scopes` (never closed): AT-D3 red.
- M-D3 open the stage before the flag and config checks: AT-D5 red.
- M-D4 drop the `RETAINED` warning: AT-D4 red.
- M-D5 print the `RETAINED` line at scope exit or in the `finally` of `_phases`: AT-D4 order proof red on the success and Ctrl-C cells.
- M-D6 print the line after `_render.finish` in the success tail and not in `execute`: AT-D4 red on the enforced-findings cell (no line).
- M-P1 restore `create_private_temp` for the spool: AT-P1 and AT-P2 red.
- M-P4 write the spool with a plain `open` or `pq.write_table` to a new path inside `api-source` (no private exclusive create): AT-P0 red.
- M-P2 never close the API arena: AT-P3 red.
- M-P3 open the API arena before `_gate_in_memory_data`: AT-P4 red.
- M-A1 `decoy doctor` passes `apply=True`: AT-A4 red.
- M-A2 `decoy run --rows 5` passes `apply=True`: AT-A4 red on the preview cell.
- M-A3 replace the engine sweep in the helper with a plain `rmtree` of every `decoy-arena-v1-*` entry: AT-A2 and AT-A3 red. This is the mutation that shows the tests would catch a hand-rolled delete.
- M-A4 same as M-A3 but following links: AT-A3 red on the symlink cell.

### 6.10 Slices

| Slice | Repo | Scope | Files (lines at `C:` `7f7a4120`) | Size | Risk | Full suite at the slice | Starts |
|---|---|---|---|---|---|---|---|
| C-OR1 | CLI | Leftover-scratch notice: doctor row and run-start line, read-only | new `src/decoy/cli/io/_scratch_leftovers.py` (about 70) and one export line in `src/decoy/cli/io/__init__.py` (405); `src/decoy/cli/cockpit.py` (748, limit 800: +4, one `checks.extend` line and `from decoy.cli.io import leftover_scratch`); `src/decoy/cli/run/_flow.py` (293: +5, same import); new `tests/e2e/test_scratch_leftovers.py` (about 170); `docs/` troubleshooting text (about 20); CHANGELOG | about 270 | R1 | No trigger. `doctor` is exempt from the frozen JSON shape snapshot (`C:tests/e2e/release_freeze/write_shapes.py:39`, `C:tests/fixtures/release_freeze/json-shapes.json:37-39`: "the check list depends on the installed extras and the host"), so a new doctor row changes no frozen shape. T1 plus the doctor and run e2e sets | Now. `sweep_scratch` with both arms is in the pinned 0.28.11 |
| C-OR2 | CLI | DuckDB source snapshot on an engine arena; failed removal reported | `src/decoy/cli/run/_prepare.py` (585: net 0 or less, the `mkdtemp` block is replaced); `src/decoy/cli/run/_flow.py` (-5); `src/decoy/cli/run/_context.py` (441: the `_duckdb_tmpdir` field goes or is renamed); `tests/sentry/io_policy/file_sinks.toml` (the matching `mkdtemp` row is retired too: a shrink); `tests/sentry/baselines/private-file-sinks.json` (the `prepare::tempfile.mkdtemp::1` row and its `moved_from` line are retired: a shrink); the five test files in AT-D3; new kill test (about 90); CHANGELOG | about 260 | R2 | No trigger of its own (no pin, fixture, lock or contract change). T1 plus the DuckDB-source and run e2e sets | After the CLI pins an engine release that has `stage_scratch` (0.28.12, the release duty in the plan buffer) |
| C-OR4 | CLI | Python API spool of in-memory data on an engine arena | `src/decoy/_private_file.py` (`create_private_temp` at `:355` gains an optional destination parent; existing callers keep the default, the system temp folder); `src/decoy/api.py` (795, limit 800: net zero; `_stage_source_entry` at `:314-316` passes the `api-source` arena child as the parent, so each in-memory table still gets its own private, exclusive 0600 file; the arena scope is entered once per call and its reclaim takes the place of the two unlink loops at `:692-696` and `:790-792`); `tests/sentry/io_policy/file_sinks.toml:34-41` (the `_stage_source_entry` `write_table` row stays as it is, `via = "create_private_temp"`: no row added, none changed); `tests/unit/api_scan/test_inputs.py:120`; new unit test (about 120) and kill test (about 60); CHANGELOG | about 200 | R2 | No trigger. T1 plus the API unit and e2e sets | After C-OR2 (same pin, same pattern; the kill-test fixture is shared) |
| C-OR3 | CLI | Removal of dead arenas at the start of a real run | `cli/io/_scratch_leftovers.py` (+25); `run/_flow.py` (+2); `test_scratch_leftovers.py` (+160); docs (+10); `docs/roadmap/decisions.md` (the OQ-1 answer); CHANGELOG | about 210 | R2 | No trigger. T1 plus the run e2e set | After C-OR1 and C-OR2, and only on owner yes to OQ-1. It does not wait for C-OR4 |

Engine: no slice. This commit is the engine-side change (plan text). The engine policy doc is already correct (`docs/security/file-access-policy.md:254-270`, `:326-335`); it describes the sweep and does not name callers, by design ("library code does not know its callers", F26 plan).

Module sizes. Engine files are not touched. For the record, `fileaccess/_scratch.py` is 600 lines (at the goal; any later slice there stays net zero) and `fileaccess/_reclaim.py` is 303. CLI limit is 800: `cockpit.py` at 748 takes at most +4 here; if the builder needs more, the new row's code goes in the `cli/io/_scratch_leftovers.py` module, not in a new flat module. `api.py` is at 795: C-OR4 is net zero or less there, and if it cannot be, the spool staging (`_stage_source_entry`, `_stage_data_sources`, `C:src/decoy/api.py:266-373`) moves to a private module in a move-only commit first.

Placement and fan-out. The flat `src/decoy/cli/` folder holds 26 modules against a limit of 25 and may only shrink (`C:CODEMAP.md:51`, `C:tests/sentry/layout/test_package_fanout.py:21-26`), so no slice adds a module there. The helper goes in `src/decoy/cli/io/` (22 direct modules, 23 after C-OR1), which `C:CODEMAP.md:59` names as the home of project layout services that everything outside the package imports through the public `decoy.cli.io` facade. `cockpit.py` and `run/_flow.py` import `leftover_scratch` from `decoy.cli.io`, never from the `_` module. No fan-out, census or baseline entry grows. The C-OR1 builder adds the module to the `C:CODEMAP.md:59` row.

Sentry, baseline and allowlist changes: one, and it is a shrink (the retired `mkdtemp` row). The `acquire_relation::execute.copy_to::1` row stays; its reason text ("the 0700 spill directory run.py makes") is updated to name the arena child, with no new entry. If a builder finds that any slice needs a new allowlist, baseline, census or exemption entry (for example in `C:tests/sentry/test_engine_internal_boundary.py` or the one-stderr-console sentry), it stops and that entry becomes an owner question. None is planned.

Test scope block for the briefs: tiers T0 and T1; named tests AT-R1 to AT-R8 with AT-R6b, AT-D1 to AT-D6, AT-P0 to AT-P4, AT-A1 to AT-A5; guards `C:tests/sentry/test_engine_import_surface.py`, `test_one_stderr_console.py`, `test_baseline_registry.py`, `layout/test_module_size.py`, `layout/test_package_fanout.py`; mutations as 6.9; full suite: not at the slice.

Docs per slice: C-OR1 adds a short "Leftover scratch after an interrupted run" part to the CLI troubleshooting or install guide (what it is, that it may hold source data, which temp variable decides the place, and that Decoy removes it, with no glob and no delete command). C-OR3 changes the action sentence. The CLI roadmap row 58 text and RECENTLY-SHIPPED go in the next docs batch.

### 6.11 Overlap with work in flight

- The F25 S2a-1c chain (rest plan, `execution/out_of_core/`, `fileaccess/_types.py`, `tests/sentry/test_module_size.py`): no file in common. These slices are in the CLI repository.
- Rest-plan slices S2a-1c-iii-a and S3a widen what the sweep sees. C-OR1 and C-OR3 need no change when they land; AT-R1 uses an arena made directly, so it does not depend on them.
- The engine release 0.28.12 and the CLI repin: C-OR2 waits for it. C-OR1 does not.
- CLI `feat/rs-s1b3-sink-surface` and `feat/rs-m1a` (RUN-STREAM) edit `cli/run/`. C-OR1 adds five lines to `_flow.py`; C-OR2 edits `_prepare.py:422-426` and `_flow.py:252-255`. If RUN-STREAM S2a is open on those lines, C-OR2 goes second and rebases.
- Row 74b (`decoy cleanup`, 1.3) later calls the same `sweep_scratch`. With C-OR3 in 1.0, the scratch half of that command becomes a manual trigger of the same pass. No conflict; the row 74b plan should note it.
- `origin/plan/f25-v1-finish` holds an older, longer copy of this file with other notices. It is a stale plan branch. If it is ever merged, this section is kept as is.

### 6.12 Pre-mortem

1. A user runs two jobs at once and fears the second deletes the first's scratch. It cannot: the first holds its lock. AT-A2 is the proof and M-A3 shows the test has teeth.
2. A later feature keeps scratch for resume (row 85). Then a dead arena may be wanted. That feature must mark such an arena so the judge returns `kept`, before it ships. Named here so the row 85 plan finds it.
3. `/tmp` holds tens of thousands of entries and the run-start listing is slow. The pass is one `scandir` and opens only exact arena names. The C-OR1 record states the measured time on a root with 10,000 other entries; if it is over 100 ms the line moves behind a first-scratch hook. No test asserts a time.
4. The notice annoys users who cannot act on it (no command in 1.0). This is the cost of the notice-only answer to OQ-1, and the reason C-OR3 is recommended.
5. A builder "fixes" the missing `decoy-duckdb-` cleanup with a glob delete of old directories. That is an inferred target with no liveness proof. The plan's answer is to make the directory an arena (C-OR2) so the one proven sweep covers it.
6. NFS or another file system without `flock` as the scratch root. Every arena is `lock_unavailable`, nothing is counted or removed, and the notice is silent. The docs name this limit.
7. The CLI holds two more temp items beside the DuckDB snapshot. `decoy-models-*` (`C:src/decoy/cli/models/_private.py:24`) holds install work files and no source rows; it is left as it is. The `decoy-mask-<name>-` spool of the Python API (`C:src/decoy/api.py:314-321`) holds unmasked source rows (the caller's in-memory table written as Parquet). It is slice C-OR4.

### 6.13 Owner questions

| # | Question | Recommended | If no answer |
|---|---|---|---|
| OQ-1 | Should a real `decoy run`, at its start, run the engine's scratch sweep in apply mode (C-OR3)? The sweep looks only at direct children of the scratch root that are owned by the current user, have mode 0700 and an exact arena name (`decoy-arena-v1-` plus 16 hex digits, or its reclaim form), and whose exclusive lock it can take, which proves no live process holds them. Of those it removes two kinds: (a) a folder with a valid Decoy marker, with everything in it; (b) an empty folder with no marker, by `rmdir`. It never removes a folder that is not empty and has no valid marker, a live run's folder, another user's entry, a link, or anything it cannot lock. This reverses the F26 plan's V1 non-goal "automatic cleanup at the start of `decoy run`" for scratch only. Output stages are not touched and stay with row 74b. | Yes. The proof is a kernel lock plus a marker, the same rule PostgreSQL and `systemd-tmpfiles` apply, and the empty-folder case removes nothing that holds data. Without it 1.0 can only tell the user that leftovers exist. | C-OR1, C-OR2 and C-OR4 are built; C-OR3 waits. The 1.0 notice gives the count and no removal step. |
| OQ-2 | Roadmap text for row 58: record slice 4b (at-rest encryption) as a Later row or a V2-LOG line, and slice 6 as covered by row 85 and the V2-LOG, so row 58 closes on the rest-plan chain plus C-OR1, C-OR2 and C-OR4 (and C-OR3 on yes)? | Yes. It matches the owner's call (revision 8.6 Q1, `origin/plan/f25-v1-finish:docs/plans/2026-10-30-f25-4c-consumer-capabilities.md:433`) and what `file-access-policy.md:326` already tells users. | The row text stays as it is and row 58 cannot close. |

### 6.14 Not verified

- No test, mutation, benchmark or Windows lane run.
- DuckDB temp-file and Parquet encryption behavior on the pinned range: from documentation knowledge only, not probed.
- Whether the CLI can set a strict file access policy in a test without a stub (AT-R6b names both ways).
- Whether `create_private_temp` has a census row keyed on its argument list (C-OR4 builder checks; an optional parameter must not need a new row, and if it does the builder stops).
- The engine 0.28.12 release contents: assumed to include #969 because it is on `main`; the C-OR2 builder confirms `stage_scratch` on the pinned tag before starting.
- CLI PRs: a `gh pr list` search for the sweep or a cleanup command finds only #68 (open, `decoy local-cleanup`, row 74b). I did not read its diff.

Dennis round 1 (2026-12-06, on `f1f60b989`), folded in this section only: (1) HIGH, the helper moved from the flat `cli/` folder to `cli/io/` behind the `decoy.cli.io` facade (6.6, 6.10); (2) `doctor` is exempt from the frozen JSON snapshot, so the conditional full-suite trigger and the pre-mortem item are gone (6.10, 6.12); (3) a strict policy makes `sweep_scratch` raise `FileAccessUnavailable`, which the helper reports as `unchecked` (6.6, 6.7, AT-R6b, M-R3); (4) the C-OR2 reclaim order against the envelope and `_end_trace` is stated and AT-D4 proves the line follows a complete envelope (6.6, 6.8, M-D5); (5) the Python API spool holds source rows and is new slice C-OR4 (6.6 to 6.10); (6) the 4b owner call is cited by file and line (6.3, 6.13).


Codex round 2 (2026-12-06, on `8b21fafa9`, NO-GO on C-OR1 to C-OR4), advisor revision in this section only: (1) C-OR1: the notice and the guide name no folder pattern and no delete step, the text says "may hold source data", and the kill fixture uses `ScratchArena.fresh()` on the 0.28.11 pin (6.6, 6.8, 6.10); (2) C-OR2: the `RETAINED` line is printed from one `finally` in `execute`, after every envelope, and AT-D4 proves the order on success, enforced findings, engine error, refusal and Ctrl-C (6.6, 6.8, M-D5, M-D6); (3) C-OR3: R-G3 and OQ-1 now state the engine's apply scope exactly, including the empty markerless directory, with a fifth AT-A3 entry; the slice stays owner-gated (6.5, 6.8, 6.13); (4) C-OR4: the spool keeps private exclusive 0600 creation per table through `create_private_temp` with a destination parent, the existing 0600 test is kept as AT-P0, and no census row is added (6.8, 6.9, 6.10).