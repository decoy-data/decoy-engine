# History index

Status: current

Old plans, records and ledgers are not in the main tree. They stay in git history.
The tag `docs-history-2026-12` points at the last commit that holds them. Until the tag exists, the
index stands in for it with commit `eeab604c5`.

Read an old file:

```
git show docs-history-2026-12:docs/plans/<name>.md
git ls-tree -r --name-only docs-history-2026-12 docs/plans docs/records docs/archive
git grep -n WORDS docs-history-2026-12 -- docs/plans docs/records docs/archive
```

Bring one back to read it next to the code: `git restore --source=TAG -- PATH`.
A link from a page goes to the tagged file: `blob/docs-history-2026-12/PATH` on GitHub.

A plain mention of an old path in code, tests or docs must be in this table, or exist.
A clickable link must resolve. Tests check both.
Do not edit the table by hand. `scripts/dev/docs_history.py` writes it. The last column
comes from `scripts/dev/docs_history_notes.toml`.

10 files are left out because of their names. Use `git ls-tree` for them.
<!-- left out: 2093bfe332db 4ff98a02974b 5746cd1e0204 5be6931cbc12 7504d5335b8f 760e2aba297e 8b84f55551d7 8bae3ef8c54a 8c446f6ec878 e8030f866100 -->

| Path | What it was | Where it stands now |
|---|---|---|
| `docs/archive/README.md` | Archive (Tier 4) | - |
| `docs/archive/adversarial-architecture-review-2026-07-12.md` | Decoy Engine Adversarial Architecture Review | - |
| `docs/archive/discussions/2026-07-13-crypto-ga-blockers.md` | Crypto / security GA release blockers: DE-01, DE-02, DE-03 | - |
| `docs/archive/discussions/2026-07-13-de01-fpe-options.md` | DE-01 — FPE ("format-preserving encryption"): what it is, what we built, and the options | - |
| `docs/archive/discussions/2026-07-13-de03-output-projection-design.md` | DE-03 — fail-closed output projection: design | - |
| `docs/archive/discussions/2026-07-13-de11-pool-size-precedence.md` | DE-11: the `pool_size` precedence problem | - |
| `docs/archive/discussions/2026-07-14-de01-optionC-ff1-design.md` | DE-01 Option C: audited NIST FF1 + vault-token fallback — design & analysis | - |
| `docs/archive/discussions/2026-07-14-de01-vault-token-for-fpe.md` | DE-01 fast-follow: vault_token for FPE + the partial-prefix limitation | - |
| `docs/archive/discussions/2026-07-14-de02-keyprovider-design.md` | DE-02: KeyProvider design (Sprint 4) — decision-ready | - |
| `docs/archive/engine-consultant-findings-2026-07-09.md` | Decoy Engine Consultant Findings - 2026-07-09 | - |
| `docs/archive/job-performance-sprints.md` | Job Performance Sprint Plan | - |
| `docs/archive/relationships-memory-scaling.md` | Masking relationships under memory constraints | - |
| `docs/archive/relationships-out-of-core-sprints.md` | Option 4 Sprint Plan: Out-of-Core Relationship Backend | - |
| `docs/archive/review-notes/2026-07-12/README.md` | Adversarial Review Evidence Directory - 2026-07-12 | - |
| `docs/archive/review-notes/2026-07-12/contracts-tests-operations.md` | Contracts, Tests, Packaging, and Operations Review | - |
| `docs/archive/review-notes/2026-07-12/execution-and-integrity.md` | Execution and Data-Integrity Adversarial Review - 2026-07-12 | - |
| `docs/archive/review-notes/2026-07-12/lead-security-and-config-contracts.md` | Lead Security and Runtime-Contract Review - 2026-07-12 | - |
| `docs/archive/review-notes/2026-07-12/report-adversarial-check.md` | Adversarial Check of the Architecture Review | - |
| `docs/backlog/all-null-chunk-string-output-limitation.md` | All-null chunk breaks string-output coarsening strategies (chunked route) | Kept in the roadmap item ALL-NULL-CHUNK of the CLI repository. Still open. |
| `docs/backlog/chunked-audit-evidence-row-indices.md` | Chunked audit-evidence row indices are chunk-local and under-report | Kept in the roadmap item CHUNKED-AUDIT-ROW-INDICES of the CLI repository. |
| `docs/backlog/dps-dp-synthetic-implementation.md` | DPS — DP Synthetic Data (Path A) Implementation Plan | DPS-1 to DPS-3 are built. The DPS-4 outline is in the COPULA.5 note of the CLI repository, `docs/roadmap/releases-1x.md`. |
| `docs/backlog/hc-1-codeset-slice2-and-hardening-tail.md` | HC-1 code_set: slice-2 scope + hardening tail | The open sourcing decision is in the roadmap row HC1-CORPORA of the CLI repository. |
| `docs/backlog/hc-5-cli-fit-wiring.md` | HC-5 CLI `decoy fit` wiring — deferred follow-up | Kept in the roadmap row HC5-FIT-CLI of the CLI repository. |
| `docs/backlog/s2-fk-leak-remediation-guide.md` | S2 BLOCKER Remediation Guide: quarantine-aware FK resolution (raw-PII child leak) | - |
| `docs/backlog/s2-fk-leak-remediation-r3-guide.md` | S2 BLOCKER Remediation Guide (Round 3): exhaustive FK-topology leak closure | - |
| `docs/backlog/s2-fk-sequential-wiring-guide.md` | S2 (A2) Implementation Guide: wire FK-sequential into `run_pipeline` | - |
| `docs/backlog/top-code-float64-numeric-domain.md` | top_code non-integer column domain — RESOLVED (Option A′) | Kept in the `top_code` section of `docs/strategies.md`. |
| `docs/backlog/tx-freetext-ner-implementation.md` | TX — Free-text NER Coverage Implementation Plan | - |
| `docs/plans/2026-06-13-custom-strategy-sdk.md` | Custom-Strategy SDK Implementation Plan | - |
| `docs/plans/2026-07-03-sprint-g-fk-subsetting.md` | Sprint G: FK-Aware Subsetting Core (engine) | - |
| `docs/plans/2026-07-03-sprint-g-implementation-guide.md` | Sprint G implementation guide: FK-aware subsetting engine core (SS1-SS5) | - |
| `docs/plans/2026-07-06-100m-row-scaling-program.md` | Program: 100M-Row FK Scaling (engine + platform) | - |
| `docs/plans/2026-07-07-next-up-roadmap.md` | Next-Up Development Roadmap | - |
| `docs/plans/2026-07-09-consultant-f1-f2-bounded-profiling.md` | Program: Bounded-Memory Profiling + Reject-Before-Read (consultant-2026-07-09 F1/F2) | - |
| `docs/plans/2026-07-10-oom-avoidance-routing-redesign.md` | OOM-Avoidance Execution-Routing Redesign — Implementation Spec | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/2026-07-10-testflight-golden-gate-hardening.md` | Program: Test-Flight Golden-Gate Hardening (TH-1 .. TH-4) | - |
| `docs/plans/2026-07-12-adversarial-architecture-review.md` | Adversarial Architecture Review Plan | - |
| `docs/plans/2026-07-12-tb-de-remediation-program.md` | Track B + Adversarial-Remediation Program | - |
| `docs/plans/2026-07-12-track-b-completion-program.md` | Track B Completion Program — Autoroute to Avoid OOM at Any Size | - |
| `docs/plans/2026-07-13-crypto-de11-delivery-plan.md` | Crypto + DE-11 GA-hardening — delivery plan | - |
| `docs/plans/2026-07-13-tb3-cgroup-validation-results.md` | TB-3 results: local cgroup-capped validation of the OOM-avoidance router | - |
| `docs/plans/2026-07-13-tb4-calibration-results.md` | TB-4 results: MEASURED k_path calibration for the OOM-avoidance estimator | - |
| `docs/plans/2026-07-21-test-quality-program.md` | Test-Quality Program (TQ-0 .. TQ-3) | - |
| `docs/plans/2026-07-22-dps-established-library-survey.md` | DPS established-library survey | - |
| `docs/plans/2026-07-22-dps-scope-b-implementation-guide.md` | Decoy DPS Scope B implementation guide | - |
| `docs/plans/2026-07-22-dps-scope-b-spike-result.md` | DPS Scope B: dependency spike result (STOP) | - |
| `docs/plans/2026-07-22-input-format-parity.md` | Input-Format Parity (fixed-width / delimited / Parquet x local / S3 / GCS): Implementation Guide | - |
| `docs/plans/2026-07-22-ooc-b-external-reorder-implementation.md` | OOC-B Final Architecture: Unordered DuckDB Join + Bounded External row_nr Reorder | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/2026-07-22-ooc-b-milestone-1-sorter-budget.md` | OOC-B Milestone 1: external row_nr sorter + reorder budget ledger | - |
| `docs/plans/2026-07-23-dps-codec-implementation-guide.md` | DPS-CODEC implementation guide | - |
| `docs/plans/2026-07-24-dp-test-certification-awareness.md` | Plan: DP test certification-awareness (CI fix #4) | - |
| `docs/plans/2026-08-26-engine-efficiency-plan.md` | Engine Efficiency: Part 1 Hot Path and Deferred Part 2 | - |
| `docs/plans/2026-08-28-part1-phase2-detail-DRAFT.md` | Part 1 Phase 2 (Native Masking Hot Path) - Detailed Task-by-Task | - |
| `docs/plans/2026-08-29-native-efficiency-test-plan.md` | Engine-efficiency native surface: thorough testing plan | - |
| `docs/plans/2026-08-30-part1-phase3-c1-slice.md` | Part 1 Phase 3: C1 masking vertical slice (bounded Faker pools + native source-keyed selection) | - |
| `docs/plans/2026-08-30-phase3-c1-test-plan.md` | Phase 3 C1 native surface: thorough testing plan | - |
| `docs/plans/2026-08-31-p4-slice1-dgrn-windowed-date.md` | Phase 4 Slice 1: durable row offset -> windowed_date on the chunked route | - |
| `docs/plans/2026-08-31-p4-slice2-group-key-chunked.md` | Phase 4 Slice 2: group_key on the chunked route | - |
| `docs/plans/2026-08-31-part2-phase4-plan.md` | Part 2 Phase 4: global and relational streaming (research + per-strategy design) | - |
| `docs/plans/2026-09-01-p4-slice3-text-mask-chunked.md` | Phase 4 Slice 3: text_mask on the chunked route | - |
| `docs/plans/2026-09-01-p4-slice4-code-set-chunked.md` | P4 slice 4: `code_set` (mask mode) on the chunked route | - |
| `docs/plans/2026-09-01-p4-slice5-bucket-perturb-chunked.md` | P4 slice 5: `bucket_perturb` (explicit date_format) on the chunked route | - |
| `docs/plans/2026-09-01-p4a-ooc-residency-guard.md` | P4-A (residency): scope the out-of-core never-OOM guarantee honestly | - |
| `docs/plans/2026-09-01-p4a1-fk4a-join-free-out-of-core.md` | P4-A.1: FK-4a join-free self-mask on the out-of-core route | - |
| `docs/plans/2026-09-01-p4a2-bounded-external-sorter.md` | P4-A.2: the bounded external sorter (port + key-generalize `BoundedExternalSorter`) | - |
| `docs/plans/2026-09-01-phase5-hard-tail-research.md` | Phase 5: The Hard Tail | - |
| `docs/plans/2026-09-02-chunked-fk-cascade-safety.md` | Chunked-FK admission soundness: restrict self-mask to the robust key strategies | - |
| `docs/plans/2026-09-02-p4-fk4a-independent-remap.md` | P4 FK-4a: independent-remap fast path (no-join FK for hash/fpe + remap edges) | - |
| `docs/plans/2026-09-02-p4-task6-reorder-driver.md` | P4-A Task 6: sequential per-edge reorder driver | - |
| `docs/plans/2026-09-02-p4a-bounded-parent-split-dedup.md` | P4-A (slice 1): bounded-parent split-dedup | - |
| `docs/plans/2026-09-02-p4a3-order-restore-min-slice.md` | P4-A.3 (minimal slice): order-restore reland — the sorter's first consumer | - |
| `docs/plans/2026-09-02-polars-hash-kernel-parity.md` | Polars hash: cross-adapter parity for the common key dtypes via the shared kernel | - |
| `docs/plans/2026-09-03-p4-high1-ooc-module-decomposition.md` | Phase 4 HIGH-1: out-of-core module-size decomposition | - |
| `docs/plans/2026-09-03-p4-task7-route-seam.md` | P4-A Task 7: reorder-route live seam (auto-select by parent-key size) | - |
| `docs/plans/2026-09-03-phase4-merge-readiness.md` | Phase 4 (engine-efficiency) merge-readiness | - |
| `docs/plans/2026-09-04-native-route-production-seam.md` | Q3 slice 1: a single-pass streaming native lane for string-column passthrough, redact, truncate | - |
| `docs/plans/2026-09-04-p4-task7-wide-row-slim-sort.md` | P4-A Task 7 wide-row fix: slim the reorder sort (raw payload out-of-line) | - |
| `docs/plans/2026-09-05-native-route-wider-types.md` | Q3 slice 2: widen the native lane to integer, boolean, and timestamp columns | - |
| `docs/plans/2026-09-08-ooc-preflight-overreject-recalibration.md` | OOC capacity preflight: advisory build-floor, hard fan-in end-to-end, completion-cap recalibration | - |
| `docs/plans/2026-09-08-p5-ner-batch-helper.md` | Phase 5 slice: batched NER inference helper (`iter_ner_spans_batch`) | - |
| `docs/plans/2026-09-09-execution-consolidation-and-native-throughput.md` | Execution Consolidation and Native Throughput | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/2026-09-13-physical-plan-design.md` | Physical Plan Design (Task 4.1) — v3 | - |
| `docs/plans/2026-09-18-polars-masking-removal.md` | PLAN — Remove the dormant Polars MASKING adapter (keep Polars for subsetting) | - |
| `docs/plans/2026-09-18-route-activation.md` | Route activation: unified-slice lane as production default (Task 4.6 activation) | - |
| `docs/plans/2026-09-20-task-4.7-delete-native-route.md` | Task 4.7: delete the superseded standalone native routing lane | - |
| `docs/plans/2026-09-20-unified-slice-activation.md` | Unified-slice route activation (Phase 4 / roadmap A2) | - |
| `docs/plans/2026-09-21-native-bucket-perturb.md` | PLAN — native `bucket_perturb` operator | - |
| `docs/plans/2026-09-21-native-group-key.md` | PLAN — native `group_key` operator | - |
| `docs/plans/2026-09-21-phase5-native-operator-expansion.md` | PLAN — Phase 5: native operator expansion (parallelize redact/truncate + native categorical) | - |
| `docs/plans/2026-09-21-worldb-sampler-native-index.md` | Native-ize the World B pool sampler's per-row index derivation | - |
| `docs/plans/2026-09-23-distribution-integrity-ks-chisquare.md` | A2: KS + chi-square methods in the distribution-integrity comparator | - |
| `docs/plans/2026-09-23-wire-post-validation-suite.md` | A1: Wire the post-validation suite into the run path | - |
| `docs/plans/2026-09-24-phase5-native-operator-expansion.md` | Phase 5: Native operator expansion (land categorical + native date_shift; defer code_set/bucketize;  | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/2026-09-29-unified-input-formats-csv-fixed-width.md` | Track A: Rust fast-path input-format coverage (CSV + fixed-width) | - |
| `docs/plans/2026-09-30-engine-owned-transforms.md` | Engine-owned table transforms (Rust engine program A8) | - |
| `docs/plans/2026-09-30-retire-d9-rss-ratio.md` | Retire the D9 peak-memory ratio gate (Rust engine program A7) | Peak memory is an absolute ceiling, not a ratio to the pandas arm. The rule is in the comment above the gate in scripts/bench-unified-slice/bench_compare.py. |
| `docs/plans/2026-09-30-rust-coverage-evidence-audit.md` | Rust coverage evidence audit | - |
| `docs/plans/2026-09-30-rust-engine-program.md` | Rust engine program | - |
| `docs/plans/2026-09-30-unified-lane-timings.md` | Unified lane per-column timings (Rust engine program A6) | - |
| `docs/plans/2026-10-01-byte-estimate-temporal-columns.md` | Byte-estimate routing: price columns by Arrow type, not "not numpy means string" | - |
| `docs/plans/2026-10-01-dispatcher-auto-chunk.md` | Engine auto-chunk on the chunked dispatcher (Rust engine program B2) | - |
| `docs/plans/2026-10-01-dispatcher-production-contract.md` | Chunked dispatcher production contract (Rust engine program B1) | - |
| `docs/plans/2026-10-01-file-format-contract-writeup.md` | File-Format Contract for Local and Cloud Sources | - |
| `docs/plans/2026-10-01-multi-table-dispatch.md` | Independent multi-table dispatch in run_pipeline (Rust engine program B7) | - |
| `docs/plans/2026-10-01-native-unconfigured-passthrough.md` | Native admission for unconfigured passthrough columns (Rust engine program B8) | - |
| `docs/plans/2026-10-02-b6a-incremental-output-sink.md` | Engine auto-chunk incremental output sink (Rust engine program B6a) | - |
| `docs/plans/2026-10-02-b6b-lazy-batch-input.md` | LazySource batch input on the auto-chunk lane (Rust engine program B6b) | - |
| `docs/plans/2026-10-02-file-access-authz-engine-platform.md` | PLAN: Close the host-file read/write class at the engine's open calls (engine + platform) | - |
| `docs/plans/2026-10-04-c1-chunked-categorical.md` | 2026-10-04-c1-chunked-categorical | - |
| `docs/plans/2026-10-04-c1b-i-seeded-nondet-categorical-everywhere.md` | 2026-10-04-c1b-i-seeded-nondet-categorical-everywhere | - |
| `docs/plans/2026-10-04-c1b-ii-chunked-nondet-categorical.md` | 2026-10-04-c1b-ii-chunked-nondet-categorical | - |
| `docs/plans/2026-10-04-c2-chunked-bucket-perturb.md` | 2026-10-04-c2-chunked-bucket-perturb | - |
| `docs/plans/2026-10-04-c4-chunked-date-shift.md` | 2026-10-04-c4-chunked-date-shift | - |
| `docs/plans/2026-10-05-c3-chunked-group-key.md` | 2026-10-05-c3-chunked-group-key | - |
| `docs/plans/2026-10-05-c5a-unified-slice-faker.md` | C5a: pooled Faker on the unified slice | - |
| `docs/plans/2026-10-05-c5b-i-positional-nondet-faker.md` | C5b-i: position-keyed non-deterministic Faker (oracle semantics, routes held constant) | - |
| `docs/plans/2026-10-05-unified-route-evidence.md` | Unified-slice per-column route evidence | - |
| `docs/plans/2026-10-06-c5b-ii-chunked-nondet-faker.md` | C5b-ii: non-deterministic REUSE Faker on the chunked native route | - |
| `docs/plans/2026-10-06-c5b-iii-unified-positional.md` | C5b-iii: position-keyed categorical and Faker on the unified full-frame route | - |
| `docs/plans/2026-10-06-c6c-i-text-redact-arrow.md` | C6c-i: text_redact as an Arrow operator on both native routes | - |
| `docs/plans/2026-10-06-c8-i-when-native.md` | C8-i: a public, closed `when:` language, plus native `when` on the chunked route | - |
| `docs/plans/2026-10-06-r0-engine-cleanup.md` | R0 (engine): small cleanups from the 2026-10-06 health report | - |
| `docs/plans/2026-10-06-r1-operator-registry.md` | R1: one descriptor per masking operator | - |
| `docs/plans/2026-10-06-r1b-merged-dispatch.md` | R1b: one kernel step per operator, shared by both routes | - |
| `docs/plans/2026-10-07-bucket-perturb-format-guard.md` | bucket_perturb: reject a `date_format` that cannot write a date back | - |
| `docs/plans/2026-10-07-c5c-a-nullable-int-faker.md` | C5c-a: deterministic Faker over integer columns with nulls | - |
| `docs/plans/2026-10-07-c5c-nonstring-faker.md` | C5c-i: positional Faker over numeric and boolean sources | - |
| `docs/plans/2026-10-07-c8-ii-unified-when.md` | C8-ii: `when:` on the unified full-frame route | - |
| `docs/plans/2026-10-07-c8-iii-a-when-operators.md` | C8-iii-a: `when:` for text_redact, bucket_perturb and date_shift on both native routes | - |
| `docs/plans/2026-10-07-c8-iii-b-numeric-refs.md` | C8-iii-b: auto-chunk `when:` columns whose predicate reads non-string columns | - |
| `docs/plans/2026-10-07-c8-iii-c-rawdict-when.md` | C8-iii-c: every `when:` predicate goes through the closed grammar | - |
| `docs/plans/2026-10-07-fpe-reference-empty.md` | FPE reference kernel: empty strings match the shipped strategy | - |
| `docs/plans/2026-10-07-oom-classification.md` | Isolated-run OOM classification: post-run memory failures, Wrapping scrub, CI diagnostic | - |
| `docs/plans/2026-10-07-oom-vmdata-monitor.md` | Isolated-run memory evidence for silent crashes (rev 2) | - |
| `docs/plans/2026-10-08-c6a-fpe-native.md` | C6a: format-preserving encryption (FF1) on the Rust/native execution paths | - |
| `docs/plans/2026-10-08-c8-iii-d1-fulltable-positions.md` | C8-iii-d-1: positional draws under `when:` keyed on the full-table row (oracle) | - |
| `docs/plans/2026-10-08-c8-iii-d2-native-positional-when.md` | C8-iii-d-2: positional draws under `when:` run natively, byte-identical to the d-1 oracle | - |
| `docs/plans/2026-10-09-c5c-ii-deterministic-nonstring-faker.md` | C5c-ii: deterministic Faker over non-string sources on the native routes | - |
| `docs/plans/2026-10-09-c6c-ii-text-redact-rust-kernel.md` | C6c-ii: a Rust span-detection kernel for text_redact | - |
| `docs/plans/2026-10-10-c6b-fakerfix-faker-reuse.md` | C6b-fakerfix: reuse the Faker instance in text_mask span synthesis | - |
| `docs/plans/2026-10-10-c6b-i-text-mask-arrow.md` | C6b-i: admit text_mask to the native routes as ARROW_PYTHON | - |
| `docs/plans/2026-10-10-phase-d-fk-routes-program.md` | Phase D: Rust/native FK routes | - |
| `docs/plans/2026-10-10-r3-run-context-route-executors.md` | R3 engine refactor: pipeline run context + layer-1 route executors + out-of-core liveness reconcilia | - |
| `docs/plans/2026-10-11-phase-d-d0-parity-contract-witness.md` | Phase D / D0: strict-parity baseline + native-execution witness (OOC chain, no kernel) | - |
| `docs/plans/2026-10-11-phase-d-d1a-hash-native-ooc.md` | Phase D / D1a: hash masking native on the out-of-core route | - |
| `docs/plans/2026-10-11-phase-d-d1b-i-bucket-perturb-native-ooc.md` | Phase D / D1b-i: bucket_perturb masking native on the out-of-core route | - |
| `docs/plans/2026-10-11-phase-d-d1b-ii-categorical-native-ooc.md` | Phase D / D1b-ii: categorical masking native on the out-of-core route | - |
| `docs/plans/2026-10-12-phase-d-d1c-sentinel-preserve.md` | Phase D / D1c: date sentinel-preserve | - |
| `docs/plans/2026-10-12-phase-d-d2a-seq-hash-native.md` | Phase D / D2a: SEQ-route parity contract + hash on the compiled kernel | - |
| `docs/plans/2026-10-12-phase-d-d2b-seq-fk-shapes.md` | Phase D / D2b: SEQ-route hash native across all acyclic FK shapes + composite keys | - |
| `docs/plans/2026-10-12-phase-d-d2c-i-seq-native-framework-fpe.md` | Phase D / D2c-i: generalize the SEQ-native seam + wire `fpe` | - |
| `docs/plans/2026-10-12-phase-d-d2c-ii-seq-index-kernels.md` | Phase D / D2c-ii: wire `categorical` into the SEQ-native framework + generalize the disposition | - |
| `docs/plans/2026-10-12-phase-d-d2c-iii-seq-bucket-perturb.md` | Phase D / D2c-iii: `bucket_perturb` native on the SEQ route | - |
| `docs/plans/2026-10-13-phase-d-d2c-iv-seq-date-shift.md` | Phase D / D2c-iv: `date_shift` native on the SEQ route | - |
| `docs/plans/2026-10-13-phase-d-dcomp-composite-seq.md` | Phase D / Dcomp: composite FK parity-completeness on the sequential route (hash-key subset) | - |
| `docs/plans/2026-10-13-phase-d-faker-seq-native.md` | Phase D / faker native on the sequential route | - |
| `docs/plans/2026-10-13-phase-d-fpe-key-native.md` | Phase D / FK-key-native: fpe on an FK key native; the non-injective-risk operators decline with a re | - |
| `docs/plans/2026-10-13-phase-d-seq-native-decisions-split.md` | Phase D prereq: split the SEQ-native decision types into `_sequential_native_decisions.py` | - |
| `docs/plans/2026-10-14-c-text-redact-seq-native.md` | text_redact native on the sequential route | - |
| `docs/plans/2026-10-14-c6b-ii-native-text-mask.md` | C6b-ii: a native (Rust) splice for text_mask, reusing the text_redact span-detection kernel | - |
| `docs/plans/2026-10-14-gap6-prefer-bounded-fk-routing.md` | Prefer the bounded route over the full-frame oracle for RAM-fitting FK jobs | - |
| `docs/plans/2026-10-14-ooc-fpe-native.md` | fpe native on the out-of-core route | - |
| `docs/plans/2026-10-14-ooc-text-redact-native.md` | text_redact native on the out-of-core route | - |
| `docs/plans/2026-10-14-seq-fpe-int-key-native.md` | fpe on an integer FK key native on the sequential route | - |
| `docs/plans/2026-10-15-d3a-validators-bounded-ooc.md` | D3a: validators on the bounded out-of-core route | - |
| `docs/plans/2026-10-15-d3b-vault-bounded-ooc.md` | D3b: token vault on the bounded out-of-core route | - |
| `docs/plans/2026-10-15-d4-reorder-large-string-overflow.md` | D4: fix the reorder-lane Arrow 2GB offset overflow (large-string internally) | - |
| `docs/plans/2026-10-15-d4-scale-proof.md` | D4: external-reorder revalidate + 100M/200M FK scale proof | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/2026-10-15-gap9-native-thread-grant.md` | GAP9: honor the native_threads grant on the sequential + out-of-core routes | - |
| `docs/plans/2026-10-15-ooc-null-bearing-int-guard-parity.md` | OOC null-bearing-int ingest-guard parity (fail-closed fix) | - |
| `docs/plans/2026-10-15-reorder-parent-size-guard.md` | Reorder-lane parent-size admission guard | - |
| `docs/plans/2026-10-16-int-null-hash-support-consistent.md` | int+null+hash supported consistently across all routes | - |
| `docs/plans/2026-10-16-ooc-spill-mmap-rss-fix.md` | Out-of-core spill readers: stop memory-mapping (unbounded file-backed RSS) | - |
| `docs/plans/2026-10-16-phase-d-d-audit-no-legacy.md` | D-audit: no-legacy compute-backend audit (terminal Phase D slice) | - |
| `docs/plans/2026-10-16-phase-f-f0-contract.md` | Phase F slice F0: generation parity contract + executed-backend witness | - |
| `docs/plans/2026-10-16-phase-f-program.md` | Phase F program: generation and mixed jobs | - |
| `docs/plans/2026-10-16-r4-shadow-coordinator-split.md` | R4 / E6: ShadowCoordinator coordinator/batch-runner split | - |
| `docs/plans/2026-10-17-phase-f-f2-mixed-masking-rust.md` | Phase F slice F2: mixed generate+mask with the masking on Rust | - |
| `docs/plans/2026-10-17-phase-f-f4-capacity.md` | Phase F slice F4: generate + mixed-route capacity validation (1M/10M/100M) | - |
| `docs/plans/2026-10-18-arrow-fk-writeback.md` | Arrow-native write-back for the FK resolve (bound the 100M memory) | - |
| `docs/plans/2026-10-18-arrow-native-fk-resolve.md` | Arrow-native FK-key resolve for the F2 mixed route (100M fix) | - |
| `docs/plans/2026-10-18-gen-dob-anchor.md` | Generation: deterministic seed-stable dob via an anchored reimplementation | - |
| `docs/plans/2026-10-18-phase-f-rebaseline-f1-f3.md` | Phase F re-baseline: one generation oracle, then F1 + F3 | - |
| `docs/plans/2026-10-19-obs-1b-engine-log-leak-scrub.md` | OBS-1b: engine log-leak scrub + safe error-summary + sentry blind-spot closure | - |
| `docs/plans/2026-10-19-obs-2-engine-evidence.md` | OBS-2 engine evidence emission (consolidated) | - |
| `docs/plans/2026-10-19-phase-f-f-audit-no-legacy.md` | F-audit: no-legacy generation compute audit (terminal Phase F slice) | - |
| `docs/plans/2026-10-22-di1b-gof-omission-propagation.md` | DI1b (F-DI0-2): propagate nested-GOF unavailability into the quality report | - |
| `docs/plans/2026-10-22-engine-correctness-when-numeric.md` | Engine correctness: §WHEN-NUMERIC crash + confirm §MEM-EST-DTYPES closed | - |
| `docs/plans/2026-10-22-fixed-width-output-writer.md` | Fixed-width OUTPUT: writer that inverts the reader | - |
| `docs/plans/2026-10-22-job-time-estimator.md` | Job-time estimator: a shared advisory `estimate_job` primitive (PLAN) | - |
| `docs/plans/2026-10-23-genapi-1c-e-pinned-admission.md` | GEN-API 1c-E: pinned-admission bridge (engine) | - |
| `docs/plans/2026-10-23-genapi-1c-e2-pinned-generation.md` | GEN-API 1c-E2: expose the GenerationPlan from the pinned compile | - |
| `docs/plans/2026-10-23-genapi-1c-engine-prereqs.md` | GEN-API 1c engine prerequisites: admission bridge + reference_date field | - |
| `docs/plans/2026-10-24-parity-e1-progress-contract.md` | Parity E1: engine progress contract | - |
| `docs/plans/2026-10-24-parity-e2-promote-data-plane.md` | Parity E2: promote platform data-plane modules into the engine | - |
| `docs/plans/2026-10-24-parity-e3-engine-surface-hygiene.md` | Parity E3: engine surface hygiene (vestigial knobs, dead config, stale maps) | - |
| `docs/plans/2026-10-24-phase-d-dcomp-composite-ooc.md` | Phase D / Dcomp-OOC: composite FK strict parity on the out-of-core route | - |
| `docs/plans/2026-10-24-phase-d-dmp-multi-parent-ooc.md` | Phase D / Dmp: multi-parent FK on the out-of-core route (first-hit-wins, declared order) | - |
| `docs/plans/2026-10-28-a7-text-redact-speedup-completion-remote.md` | A-7 text-redact detection speedup: completion plan for a remote worker | Kept in the doc comment of `scan_lookaround` in `decoy-engine-native/src/text_redact/scanners.rs`. |
| `docs/plans/2026-10-28-b10-job-time-estimator-completion-remote.md` | B-10 job-time estimator (engine primitive): completion plan for a remote worker | - |
| `docs/plans/2026-10-29-f06-declared-parsing-casting-quarantine.md` | F06: declared parsing, casting, and quarantine | - |
| `docs/plans/2026-10-29-f22-atomic-idempotent-publication.md` | F22: atomic and idempotent publication | - |
| `docs/plans/2026-10-29-f22-slice0-dependency-report.md` | F22 Slice 0: dependency-verification report | - |
| `docs/plans/2026-10-29-f25-protected-scratch-quotas-orphan.md` | F25: Protected scratch, quotas, orphan recovery | - |
| `docs/plans/2026-10-29-f29-machine-readable-errors-progress.md` | F29: FRAME + PLAN | - |
| `docs/plans/2026-10-29-f33-signed-evidence-offline-verify.md` | F33: Unified signed evidence and offline verification | - |
| `docs/plans/2026-10-30-f22-publication-replan.md` | F22 publication: re-plan (revision 11, V1 scope) | - |
| `docs/plans/2026-10-31-slice0-derived-visibility.md` | Slice 0, item 3: derived expression visibility (12.1 residue), PLAN (revision 5) | - |
| `docs/plans/2026-10-31-slice0-ooc-fk-typed-seam.md` | Slice 0, item 2: typed FK output in the out-of-core join (14.1), PLAN (revision 3) | - |
| `docs/plans/2026-10-31-slice0-vault-key-floor-and-simpleeval.md` | Slice 0, item 1: vault key floor (11.1) and the simpleeval floor (12.3), PLAN (revision 3) | - |
| `docs/plans/2026-11-05-scan-multi-fk-discovery.md` | SCAN-MULTI: one scan over many tables, one starter pipeline YAML | - |
| `docs/plans/2026-11-06-ci-e1s.md` | CI-E1s: lock security bump, DP certified-row re-pin, audit-guard gaps | - |
| `docs/plans/2026-11-06-layout-map-and-guards.md` | LAYOUT: layout map and placement guards for engine and CLI | - |
| `docs/plans/2026-11-07-v1plus-p3.3-card-keep-bin.md` | V1P-3.3: card mask keeps the BIN/IIN and stays Luhn-valid | - |
| `docs/plans/2026-11-07-v2-3.1-generalization-hierarchies.md` | V2-3.1: generalization hierarchies for quasi-identifiers | - |
| `docs/plans/2026-11-09-gen-fit-shape.md` | GEN-FIT-SHAPE: fitted generation keeps nulls, blanks, precision and resolution (roadmap row 24l) | - |
| `docs/plans/2026-11-10-fid-range.md` | FID-RANGE: numeric fidelity scale that one value cannot stretch | - |
| `docs/plans/2026-11-10-gen-cond-cap.md` | GEN-COND-CAP: a raisable `condition_on` joint cap and two warnings (roadmap row 24w) | - |
| `docs/plans/2026-11-10-gen-num-shape.md` | GEN-NUM-SHAPE: fitted number columns survive outliers, skew and few distinct values (roadmap row 24u | - |
| `docs/plans/2026-11-19-nonfk-oom.md` | NONFK-OOM: guard and widen the non-FK full-frame path (1.0 row M1) | - |
| `docs/plans/2026-11-20-24f-interior-bin-floor.md` | 24f interior bin floor: no plain-fit numeric bin holds 1 to 9 rows, and `numeric_bins` has a ceiling | - |
| `docs/plans/2026-11-21-column-shape-rule.md` | COLUMN-SHAPE-RULE: declare a column's type and format only where the engine would otherwise guess | - |
| `docs/plans/2026-11-21-doc-drift-routes.md` | DOC-DRIFT-ROUTES: route docs that disagree with the code (record section 7, items 1 to 5) | - |
| `docs/plans/2026-11-22-expect-off-route.md` | EXPECT-OFF-ROUTE: validators run on the route that was chosen, and the run card reports them | - |
| `docs/plans/2026-11-22-signature-sentry.md` | SIGNATURE-SENTRY: a public signature break needs a Breaking line that names it | - |
| `docs/plans/2026-11-23-fixed-list-null.md` | FIXED-LIST-NULL: an in-memory source that Parquet cannot store no longer breaks the run, and Parquet | - |
| `docs/plans/2026-11-24-f31-audit.md` | F31-AUDIT: outbound text audit and one safe-output boundary | - |
| `docs/plans/2026-11-24-postmask-fail-closed-and-ratchet-growth.md` | Post-mask fail-closed and ratchet growth guard | Kept in `docs/roadmap/decisions.md` in the CLI repository. |
| `docs/plans/2026-11-25-deliv-be0.md` | DELIV BE0: refuse `delivery: best_effort` at validate in 1.0 | - |
| `docs/plans/2026-11-25-f25-g7-1-bounded-cloud-reads.md` | F25 G7-1: bounded cloud reads, acceptance cases | - |
| `docs/plans/2026-11-25-f31-ae3-plan-amendment.md` | F31 AE3 plan amendment: one closed rule for log arguments | - |
| `docs/plans/2026-11-25-f31-ae5-plan-amendment.md` | F31 AE5 plan amendment: one builder for config loader refusal text | - |
| `docs/plans/2026-11-25-fpe-checksum-native-s2.md` | FPE-CHECKSUM-NATIVE slices S2a, S2b-core and S2b: check digits, the Rust batch path, then the keywor | - |
| `docs/plans/2026-11-25-gen-stream-all-s1a-round4.md` | GEN-STREAM-ALL S1a, round 4: one Faker footprint rule | - |
| `docs/plans/2026-11-25-pm1-number-keys-r5.md` | Post-mask number keys, round 5 | - |
| `docs/plans/2026-11-25-post-mask-value-key-round4.md` | Post-mask value key, round 4 | - |
| `docs/plans/2026-11-25-prop-fallback.md` | PROP-FALLBACK (row 24zi): quiet fallbacks that weaken output while the run reports success | Kept as a comment in `src/decoy_engine/execution/_chunked_fk_dtype_safety.py`. |
| `docs/plans/2026-11-25-run-stream.md` | RUN-STREAM (row 63a): what is left, re-planned on current code | - |
| `docs/plans/2026-11-27-f25-g7-3-isolated-materialization-cap.md` | F25 G7-3: materialization cap on the isolated route | - |
| `docs/plans/2026-11-27-pm1-canonical-cell-walk.md` | Post-mask canonical cell walk | - |
| `docs/plans/2026-11-27-pm1-comparison-redesign.md` | PM-1 comparison authority redesign | - |
| `docs/plans/2026-11-28-engine-export-remote-path.md` | ENGINE-EXPORT-REMOTE-PATH: no remote locator in a default library export | - |
| `docs/plans/2026-12-03-expr-engine-p1-keyed-formula.md` | EXPR-ENGINE P1: mask `formula` draws use a keyed per-row seed | - |
| `docs/plans/2026-12-03-type-roundtrip-s1.md` | TYPE-ROUNDTRIP S1: `shuffle` writes the source type and exact values | - |
| `docs/plans/2026-12-10-generate-speed-catalog.md` | Generate speed catalog: every provider and strategy on every generate route | - |
| `docs/plans/2026-12-10-routing-1x.md` | Routing 1.x program: FK-CHUNKED-NATIVE, PER-COLUMN-ROUTING-S2, UNIFIED-MULTI-TABLE | - |
| `docs/plans/2026-12-14-memlimit-csv-once.md` | MEMLIMIT-REFUSE and CSV-READ-ONCE: engine slice plan | - |
| `docs/plans/2026-12-14-route-output-agree.md` | ROUTE-OUTPUT-AGREE: the route we show is the route we planned and ran | - |
| `docs/plans/2026-12-24-text-redact-options.md` | TEXT-REDACT-OPTIONS: text_redact and text_mask options are validated at compile | - |
| `docs/plans/2026-12-25-option-value-rules.md` | OPTION-VALUE-RULES: day bounds, joint_mask column lists and config containers | - |
| `docs/plans/2026-12-26-date-format-rules.md` | DATE-FORMAT-RULES: what a `date_format` writes for `date_shift` and `bucket_perturb` | - |
| `docs/plans/2026-12-26-key-label-separation.md` | KEY-LABEL-SEPARATION: one root per strategy | - |
| `docs/plans/PHASE2-BASELINE.md` | Phase 2 performance baseline (Task 2.0): pandas full-frame oracle on W2 | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/PHASE3-C1-BASELINE.md` | Phase 3 C1 baseline (Task 3.0): deterministic-faker pool_quality + JC-3 freeze | The frozen constants and the pool_quality rule are in scripts/native-baseline/bench_c1_oracle.py. |
| `docs/plans/PROP-SURFACE-WIDE-PLAN.md` | PROP-SURFACE wide: cut the engine root to its consumed names | - |
| `docs/plans/evidence/2026-10-29-f06-build-evidence.md` | F06 build evidence | - |
| `docs/plans/evidence/2026-10-29-f06-red-baseline.md` | F06 RED evidence on baseline `fdd08a89` | - |
| `docs/plans/evidence/2026-10-30-f06-r2-evidence.md` | F06 r2 evidence (exact-artifact, self-contained) | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/evidence/2026-10-30-f06-r3-evidence.md` | F06 r3 evidence (remediation of the round-2 findings) | - |
| `docs/plans/evidence/2026-10-30-f06-r4-evidence.md` | F06 r4 evidence (round-3 fixes) | - |
| `docs/plans/evidence/2026-10-30-f06-r5-evidence.md` | F06 r5 evidence | - |
| `docs/plans/evidence/2026-10-30-f06-r6-evidence.md` | F06 r6 evidence: stopped on a new referential-integrity defect | - |
| `docs/plans/evidence/2026-10-30-f06-r7-evidence.md` | F06 r7 evidence: parse-stage parent quarantine refused unless `orphan_policy: fail` | Kept in `docs/roadmap/corrective/file-access.md` in the CLI repository. |
| `docs/plans/evidence/2026-10-30-f13-keyed-test-migration-audit.md` | F13 HIGH-1: keyed-test migration audit (fallback removal) | - |
| `docs/plans/evidence/2026-10-30-f13-r2-failures-py310-base.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r2-failures-py310-branch.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r2-parity-failures-py312-base.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r2-parity-failures-py312-branch.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r2-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r3-mutation-report.md` | F13 r3: mutation report (secret-provider cache, admission, error translation, keyprovider) | - |
| `docs/plans/evidence/2026-10-30-f13-r3-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r4-mutation-report.md` | F13 r4: mutation report (secret-provider cache, admission, errors, types, Vault adapter, keyprovider | - |
| `docs/plans/evidence/2026-10-30-f13-r4-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-r5-mutation-report.md` | F13 r5: mutation rerun after the `_parse_vault` fix (same scope and harness as r4) | - |
| `docs/plans/evidence/2026-10-30-f13-r5-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-30-f13-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-31-slice0-derived-mutation-report.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-31-slice0-derived-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-31-slice0-derived-rev5-probes.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-31-slice0-ooc-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-10-31-slice0-vault-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-a4-f13-reconcile-r3-red.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-a4-f13-reconcile-r4-red.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-a4-f13-reconcile-r5-red.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-a4-f13-reconcile-r6-red.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-a4-f13-reconcile-r7.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-a4-f13-reconcile-red-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-01-slice0-derived-round2-red-and-mutants.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-mutate.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-mutations.sh` | data file (sh) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-head-r3.jsonl` | data file (jsonl) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-head.jsonl` | data file (jsonl) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-main.jsonl` | data file (jsonl) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-matrix-r3.sh` | data file (sh) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-matrix.sh` | data file (sh) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-table.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf-table.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-perf.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-19-freeze-o1-performance.md` | FREEZE-OUTPUT O1: build record (performance, mutations, goldens) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/censuslib.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/cli-copies.tsv` | data file (tsv) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/cli-sites.json` | data file (json) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/cli-triage.tsv` | data file (tsv) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/copies.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/engine-copies.tsv` | data file (tsv) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/engine-registry-share.tsv` | data file (tsv) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/engine-sites.json` | data file (json) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/engine-triage.tsv` | data file (tsv) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/overrides.tsv` | data file (tsv) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/registry_share.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/run.sh` | data file (sh) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/sites.py` | data file (py) | - |
| `docs/plans/evidence/2026-11-24-f31-audit/triage.py` | data file (py) | - |
| `docs/plans/evidence/2026-12-02-prop-fallback-ef2-census.md` | PROP-FALLBACK E-F2: A5 census evidence | - |
| `docs/plans/evidence/2026-12-12-rg-ga-part1.txt` | data file (txt) | - |
| `docs/plans/evidence/2026-12-12-rg-ga-part1b.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r2/full-suite-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r2/full-suite-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r2/integration-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r2/perf.json` | data file (json) | - |
| `docs/plans/evidence/f06-r2/red-r2-on-r1.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r2/red-slice0-on-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/full-suite-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/integration-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/mutation-cloud-readers.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/mutation-matrix-sentry.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/mutation-post-seal.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/mypy-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/mypy-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/red-r3-on-r2.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/static-gates.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r3/touched-suites.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/f06-acceptance.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/f06-unit-sec-prop.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/format.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/mutation-per-site.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/mypy-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/mypy-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/red-chunked-site.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/ruff.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r4/sentry.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/f06-acceptance.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/f06-unit-sec-prop.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/mypy-baseline.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/mypy-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/red-r5-on-r4-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/sentry.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r5/static-gates.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/mypy-pinned-head.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/parse_stage_orphans_composite_selfref.py` | data file (py) | - |
| `docs/plans/evidence/f06-r6/parse_stage_orphans_composite_selfref.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/parse_stage_orphans_single.py` | data file (py) | - |
| `docs/plans/evidence/f06-r6/parse_stage_orphans_single.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/parse_stage_warnings_and_completeness.py` | data file (py) | - |
| `docs/plans/evidence/f06-r6/parse_stage_warnings_and_completeness.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/r5-tests-on-426f40a0.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/r5-tests-on-b2973f95.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/route_identity_probe.py` | data file (py) | - |
| `docs/plans/evidence/f06-r6/route_identity_probe.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r6/source_orphan_policy_control.py` | data file (py) | - |
| `docs/plans/evidence/f06-r6/source_orphan_policy_control.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/budget-mutation-shared-root-reverted.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/budget-red-at-d6814150.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/close-failure-mutation.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/close-failure-red-at-d6814150.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/matrix-mutation-refusal-removed.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/matrix-red-at-d6814150.txt` | data file (txt) | - |
| `docs/plans/evidence/f06-r7/mypy-pinned-head.txt` | data file (txt) | - |
| `docs/plans/gen-cli.md` | GEN-CLI: one path rule and a generation-aware CLI (roadmap row 24o) | - |
| `docs/plans/h1-wave-b/manifests/e3.json` | data file (json) | - |
| `docs/plans/h1-wave-b/manifests/e5.json` | data file (json) | - |
| `docs/plans/locator-credentials.md` | LOCATOR-CREDS: one recognizer and redactor for credentials in file locators | - |
| `docs/plans/native-phase3-C1-gate.md` | Phase 3 C1 evidence gate (Task 3.6): engine-leg certification | - |
| `docs/plans/native-testing-P3T0-harness.md` | P3-T0 harness precondition: Phase 3 C1 native mutation + coverage harness | - |
| `docs/plans/native-testing-P3T1-eligibility-identity.md` | P3-T1 pool identity + C1 eligibility: measurement, fill, and adjudication | - |
| `docs/plans/native-testing-P3T2-pool-quality.md` | P3-T2 pool-quality measurement + enforcement: zero-unadjudicated-survivor gate | - |
| `docs/plans/native-testing-P3T3-dispatch-diagnostics.md` | P3-T3 dispatch faker branch + route diagnostics: route-integrity, masking-output, fail-closed gate | - |
| `docs/plans/native-testing-P3T4-e2e-consolidation.md` | P3-T4 end-to-end C1 gate + parity consolidation (right-sized, final batch) | - |
| `docs/plans/native-testing-T0-harness.md` | T0 harness pilot: native-efficiency cross-language coverage + mutation | - |
| `docs/plans/native-testing-T1-rust-core.md` | T1 Rust kernel core: measurement, fixes, and adjudication | - |
| `docs/plans/native-testing-T2-loader.md` | T2 loader + keyed reference: measurement, fixes, and adjudication | - |
| `docs/plans/native-testing-T3-kernels.md` | T3 scalar + keyed kernels: measurement, fill, and adjudication | - |
| `docs/plans/native-testing-T4-eligibility.md` | T4 eligibility: measurement, fill, and adjudication | - |
| `docs/plans/native-testing-T5-dispatch.md` | T5 dispatch + route integrity: measurement, fill, and adjudication | - |
| `docs/plans/native-testing-T6-e2e.md` | T6 end-to-end gate hardening + 100M-row certification | - |
| `docs/plans/native-throughput-phase0-acceptance-matrix.md` | Phase 0 Task 0.4: Acceptance matrix | - |
| `docs/plans/native-throughput-phase0-baseline.md` | Phase 0 Task 0.2: Authoritative baseline (8-core reference host) | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/plans/native-throughput-phase0-frozen-workloads.md` | Phase 0 Task 0.1: Frozen reference workloads, host, and targets | - |
| `docs/plans/native-throughput-phase0-route-inventory.md` | Phase 0 / Task 0.3 - Route and Contract Ownership Inventory | - |
| `docs/plans/native-throughput-phase1-task1.1-feasibility.md` | Phase 1 Task 1.1: Feasibility gate result (reference host) | - |
| `docs/plans/native-throughput-phase1-task1.2-record.md` | Phase 1 Task 1.2: Compute the namespace key once (DeriveContext) | - |
| `docs/plans/native-throughput-phase1-task1.4-record.md` | Phase 1 Task 1.4: Release the GIL around the pure-Rust compute | - |
| `docs/plans/prop-surface/prop-surface-closure-exclusions.csv` | data file (csv) | - |
| `docs/plans/prop-surface/prop-surface-inventory.csv` | data file (csv) | - |
| `docs/plans/reg-release.md` | REG-RELEASE: stamp the reason registry and the CHANGELOG at release time | - |
| `docs/plans/size-ceil.md` | SIZE-CEIL: module-size pins become ceilings with headroom | - |
| `docs/plans/test-speed-e1-e2.md` | TEST-SPEED E1-E2: build the proof manifest once, run each auto-chunk cell once | - |
| `docs/plans/test-speed-threads-serial-lock.md` | TEST-SPEED: library thread caps per worker, and a host lock for the serial pass | - |
| `docs/quality/mutation-ledgers/contracts_distribution_behavior.md` | Mutation grading: `contracts/distribution_behavior.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/determinism_derive.md` | Equivalent-mutant ledger: `determinism/_derive.py` | - |
| `docs/quality/mutation-ledgers/determinism_hkdf.md` | Equivalent-mutant ledger: `determinism/_hkdf.py` | - |
| `docs/quality/mutation-ledgers/execution_capacity.md` | Mutation grading: `execution/capacity.py` -- substrate bar 79.94% | - |
| `docs/quality/mutation-ledgers/execution_chunked.md` | Mutation grading: `execution/_chunked.py` -- substrate bar 77.91% | - |
| `docs/quality/mutation-ledgers/execution_chunked_bucket_perturb.md` | Mutation grading: `execution/_chunked_bucket_perturb.py` -- 81.15% logic, 0 unresolved | - |
| `docs/quality/mutation-ledgers/execution_chunked_code_set.md` | Mutation grading: `execution/_chunked_code_set.py` -- 0 unresolved logic | - |
| `docs/quality/mutation-ledgers/execution_chunked_dgrn.md` | Mutation grading: `execution/_chunked_dgrn.py` -- 88.46% (0 unresolved) | - |
| `docs/quality/mutation-ledgers/execution_chunked_fk.md` | Mutation grading: `execution/_chunked_fk.py` -- substrate/RI-guard tier | - |
| `docs/quality/mutation-ledgers/execution_chunked_fk_dtype_safety.md` | Mutation grading: chunked-FK cascade-safety predicate (`_chunked_fk_dtype_safety.py`) | - |
| `docs/quality/mutation-ledgers/execution_chunked_group_key.md` | Mutation grading: `execution/_chunked_group_key.py` -- 0 unresolved logic | - |
| `docs/quality/mutation-ledgers/execution_chunked_text_mask.md` | Mutation grading: `execution/_chunked_text_mask.py` -- 85.85% (0 unresolved logic) | - |
| `docs/quality/mutation-ledgers/execution_external_sort.md` | Mutation grading: `out_of_core/_external_sort.py` -- logic 0 unresolved | - |
| `docs/quality/mutation-ledgers/execution_fk_keys.md` | Equivalent-mutant ledger: `_fk_keys.py` | - |
| `docs/quality/mutation-ledgers/execution_governor.md` | Mutation grading: `execution/_governor.py` -- runtime governor (reroute ladder) | - |
| `docs/quality/mutation-ledgers/execution_mem_estimate.md` | Mutation grading: `execution/_mem_estimate.py` -- pure schema-derived estimator | - |
| `docs/quality/mutation-ledgers/execution_mem_estimate_schema.md` | Mutation grading: `execution/_mem_estimate_schema.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/execution_mem_telemetry.md` | Mutation grading: `scripts/mem_telemetry*.py` -- peak-RSS calibration model | - |
| `docs/quality/mutation-ledgers/execution_native_route.md` | Mutation grading: `_native_route.py` + `_native_route_exec.py` (native-route production seam) | - |
| `docs/quality/mutation-ledgers/execution_native_route_wider_types.md` | Mutation grading: `_native_route_preflight.py` + `_native_route_digest.py` (Q3 slice 2 widened admis | - |
| `docs/quality/mutation-ledgers/execution_pandas_adapter.md` | Mutation grading: `execution/_pandas_adapter.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/execution_pipeline_routing_signals.md` | Mutation grading: `execution/_pipeline_routing_signals.py` -- routing-signal computation | - |
| `docs/quality/mutation-ledgers/execution_planner.md` | Mutation grading: `execution/_planner.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/execution_polars_hash.md` | Mutation grading: Polars hash cross-adapter parity fix (`polars/_strategies/_hash.py`) | - |
| `docs/quality/mutation-ledgers/execution_probe.md` | Mutation grading: `execution/_probe.py` -- memory micro-probe | - |
| `docs/quality/mutation-ledgers/execution_probe_scale.md` | Mutation grading: `execution/_probe_scale.py` -- pure down-scaling math | - |
| `docs/quality/mutation-ledgers/execution_relation_split_dedup.md` | Mutation grading: bounded-parent split-dedup (`_relation.py::_build_relation`) | - |
| `docs/quality/mutation-ledgers/execution_residency_warning.md` | Mutation grading: `execution/_residency_warning.py` -- logic 0 unresolved | - |
| `docs/quality/mutation-ledgers/execution_sequential.md` | Mutation grading: `execution/_sequential.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/execution_strategies_bucket_perturb.md` | Mutation grading: `execution/_strategies/_bucket_perturb.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_bucketize.md` | Mutation grading: `execution/_strategies/_bucketize.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_categorical.md` | Mutation grading: `execution/_strategies/_categorical.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_composite.md` | Mutation grading: `execution/_strategies/_composite.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_derived.md` | Mutation grading: `execution/_strategies/_derived.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_faker.md` | Mutation grading: `execution/_strategies/_faker.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_formula.md` | Mutation grading: `execution/_strategies/_formula.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_hash.md` | Mutation grading: `execution/_strategies/_hash.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_nested.md` | Mutation grading: `execution/_strategies/_nested.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_orphan.md` | Mutation grading: `execution/_strategies/_orphan.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_redact.md` | Mutation grading: `execution/_strategies/_redact.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_shuffle.md` | Mutation grading: `execution/_strategies/_shuffle.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_text_mask.md` | Mutation grading: `execution/_strategies/_text_mask.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_text_redact.md` | Mutation grading: `execution/_strategies/_text_redact.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_top_code.md` | Equivalent-mutant ledger: `execution/_strategies/_top_code.py` | - |
| `docs/quality/mutation-ledgers/execution_strategies_truncate.md` | Mutation grading: `execution/_strategies/_truncate.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_strategies_windowed_date.md` | Mutation grading: `execution/_strategies/_windowed_date.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/execution_stream_driver.md` | Mutation grading: P4-A Task 6 reorder driver (`_stream_driver.py`) | - |
| `docs/quality/mutation-ledgers/execution_stream_join_reorder.md` | Mutation grading: P4-A.3 order-restore (the `_stream_join.py` reorder consumer) | - |
| `docs/quality/mutation-ledgers/execution_technique_class.md` | Mutation grading: `execution/_technique_class.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/execution_when_gate.md` | Mutation grading: `execution/_when_gate.py` -- substrate bar 75% | - |
| `docs/quality/mutation-ledgers/keyprovider.md` | Equivalent-mutant ledger: `keyprovider.py` | - |
| `docs/quality/mutation-ledgers/native_batch_derive_index.md` | Equivalent-mutant ledger: `decoy-engine-native/src/batch/index.rs::derive_index_array` | - |
| `docs/quality/mutation-ledgers/ner_batch_helper.md` | Mutation grading: `detection/ner.py::iter_ner_spans_batch` -- 91.4% (0 unresolved logic) | - |
| `docs/quality/mutation-ledgers/quality_dp.md` | Mutation grading: `quality/dp.py` -- pure layer LOGIC-100%, mechanism on CI cert-gate | - |
| `docs/quality/mutation-ledgers/quality_dp_budget.md` | Equivalent-mutant ledger: `dp_budget.py` | - |
| `docs/quality/mutation-ledgers/quality_dp_provenance.md` | Mutation grading: `quality/dp_provenance.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/relationships_graph.md` | Equivalent-mutant ledger: `relationships/_graph.py` | - |
| `docs/quality/mutation-ledgers/transforms_bucket_perturb.md` | Mutation grading: `transforms/bucket_perturb.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_code_set.md` | Mutation grading: `transforms/code_set.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_codeset_config_checks.md` | Mutation grading: `transforms/_codeset_config_checks.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_codeset_index.md` | Mutation grading: `transforms/_codeset_index.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_date_shift.md` | Mutation grading: `transforms/date_shift.py` -- LIVE SURFACE LOGIC-100% (rest dead) | - |
| `docs/quality/mutation-ledgers/transforms_derived.md` | Mutation grading: `transforms/derived.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_derived_aggregate.md` | Mutation grading: `transforms/derived_aggregate.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_ff1.md` | Equivalent-mutant ledger: `transforms/_ff1.py` | - |
| `docs/quality/mutation-ledgers/transforms_formula.md` | Mutation grading: `transforms/formula.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_fpe.md` | Equivalent-mutant ledger: `transforms/fpe.py` | - |
| `docs/quality/mutation-ledgers/transforms_fpe_checksum.md` | Mutation grading: `transforms/_fpe_checksum.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_group_key.md` | Mutation grading: `transforms/group_key.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_grouped_series.md` | Mutation grading: `transforms/grouped_series.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_joint_mask.md` | Mutation grading: `transforms/joint_mask.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_text_mask.md` | Mutation grading: `transforms/text_mask.py` -- LOGIC-100% | - |
| `docs/quality/mutation-ledgers/transforms_windowed_date.md` | Mutation grading: `transforms/windowed_date.py` -- LOGIC-100% | - |
| `docs/records/2026-09-30-d9-v2-recert.md` | D9 v2 re-certification (A6 lane timings + A7 absolute memory ceiling) | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/2026-09-30-rust-coverage-evidence-audit.md` | Rust coverage evidence audit: record | - |
| `docs/records/2026-10-01-b2-dispatcher-auto-chunk-build.md` | B2 dispatcher auto-chunk: build record | - |
| `docs/records/2026-10-02-b6a-incremental-sink-build.md` | B6a incremental output sink: build record | - |
| `docs/records/2026-10-02-b7-multi-table-dispatch-build.md` | B7 multi-table dispatch: build record | - |
| `docs/records/2026-10-02-b8-native-unconfigured-passthrough-build.md` | B8 native unconfigured passthrough: build record | - |
| `docs/records/2026-10-03-b6b-lazy-batch-input-build.md` | B6b LazySource batch input: build record | - |
| `docs/records/2026-10-04-c1-chunked-categorical-build.md` | C1 chunked dispatcher, deterministic categorical: build record | - |
| `docs/records/2026-10-04-c1b-ii-chunked-nondet-categorical-build.md` | C1b-ii chunked seeded non-deterministic categorical: build record | - |
| `docs/records/2026-10-05-c3-chunked-group-key-build.md` | C3 chunked dispatcher, group_key native: build record | - |
| `docs/records/2026-10-05-c4-chunked-date-shift-build.md` | C4 chunked dispatcher, date_shift native (prepass): build record | - |
| `docs/records/2026-10-05-c5a-unified-slice-faker-build.md` | C5a unified-slice pooled Faker: build record | - |
| `docs/records/2026-10-05-c5b-i-positional-nondet-faker-build.md` | C5b-i position-keyed non-deterministic Faker: build record | - |
| `docs/records/2026-10-05-unified-route-evidence-build.md` | Unified-slice route evidence: build record | - |
| `docs/records/2026-10-06-c5b-ii-chunked-nondet-faker-build.md` | C5b-ii chunked non-deterministic REUSE Faker: build record | - |
| `docs/records/2026-10-06-c5b-iii-unified-positional-build.md` | C5b-iii build record: position-keyed categorical and Faker on the unified route | - |
| `docs/records/2026-10-06-c6c-i-text-redact-arrow-build.md` | C6c-i build record: text_redact as an Arrow operator on both native routes | - |
| `docs/records/2026-10-06-c8-i-when-native-build.md` | C8-i public closed `when:` grammar and native chunked `when`: build record | - |
| `docs/records/2026-10-06-r0-engine-cleanup-build.md` | R0 engine cleanup: build record | - |
| `docs/records/2026-10-06-r1-operator-registry-build.md` | R1 build record: one descriptor per masking operator | - |
| `docs/records/2026-10-06-r1b-merged-dispatch-build.md` | R1b build record: one kernel step per operator, shared by both routes | - |
| `docs/records/2026-10-07-bucket-perturb-format-guard-build.md` | bucket_perturb date_format guard: build record | - |
| `docs/records/2026-10-07-c5c-a-nullable-int-faker-build.md` | C5c-a nullable-int deterministic Faker: build record | - |
| `docs/records/2026-10-07-c5c-nonstring-faker-build.md` | C5c-i build record: positional Faker over numeric and boolean sources | - |
| `docs/records/2026-10-07-c8-ii-unified-when-build.md` | C8-ii build record: `when:` on the unified full-frame route | - |
| `docs/records/2026-10-07-c8-iii-a-when-operators-build.md` | C8-iii-a build record: `when:` for text_redact, bucket_perturb and date_shift | - |
| `docs/records/2026-10-07-c8-iii-b-numeric-refs-build.md` | C8-iii-b build record | - |
| `docs/records/2026-10-07-c8-iii-c-rawdict-when-build.md` | C8-iii-c build record: every `when:` predicate goes through the closed grammar | - |
| `docs/records/2026-10-07-file-access-e1-build.md` | File access E1 (engine `FileAccess` policy): build record | - |
| `docs/records/2026-10-07-fpe-reference-empty-build.md` | FPE reference empty strings: build record | - |
| `docs/records/2026-10-07-oom-classification-build.md` | Isolated-run OOM classification: build record | - |
| `docs/records/2026-10-07-oom-vmdata-monitor-build.md` | Isolated-run memory evidence: build record | - |
| `docs/records/2026-10-08-c8-iii-d1-fulltable-positions-build.md` | C8-iii-d-1 build record (full-table positional keying under `when:`) | - |
| `docs/records/2026-10-08-c8-iii-d2-native-positional-when-build.md` | C8-iii-d-2 build record: native positional under `when:`, byte-identical to the d-1 oracle | - |
| `docs/records/2026-10-09-c5c-ii-deterministic-nonstring-faker-build.md` | C5c-ii deterministic Faker over non-string sources: build record | - |
| `docs/records/2026-10-09-c6c-ii-text-redact-rust-kernel-build.md` | C6c-ii build record: a Rust span-detection kernel for text_redact | - |
| `docs/records/2026-10-10-ooc-reorder-liveness.md` | Out-of-core external-reorder lane: liveness reconciliation | - |
| `docs/records/2026-10-15-d4a-reorder-revalidation.md` | D4a: external-reorder lane revalidation | - |
| `docs/records/2026-10-16-d-audit-compute-matrix.md` | D-audit: compute-admission matrix and no-legacy classification | - |
| `docs/records/2026-10-17-f4-mixed-capacity.md` | F4 mixed generate + mask capacity: 1M and 10M light tiers (2026-10-17) | - |
| `docs/records/2026-10-18-arrow-fk-resolve-writeback.md` | Arrow-native FK resolve and string write-back for the mixed route (2026-10-18) | - |
| `docs/records/2026-10-18-f4a-gen-capacity.md` | F4a: lower-tier generation capacity evidence (2026-10-18) | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/2026-10-18-gen-dob-anchor-build.md` | Generation: seed-stable date of birth (build record, 2026-10-18) | - |
| `docs/records/2026-10-22-c6c-ii-text-redact-lookaround-port-build.md` | C6c-ii follow-up build record: porting the three lookaround detectors into the Rust kernel | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/2026-10-29-f29-e0-inventory.md` | F29 E0: reason-code inventory and freeze | - |
| `docs/records/2026-10-29-f29-engine-build.md` | F29 engine build record | - |
| `docs/records/2026-10-30-f22-r5-evidence.md` | F22 remediation r5: evidence | - |
| `docs/records/2026-10-31-main-health-engine.md` | Main health audit: decoy-engine (2026-10-31) | - |
| `docs/records/2026-11-02-f29-c0-consumer-grounding.md` | F29 C0: consumer grounding record, failure-tail census | - |
| `docs/records/2026-11-02-f32-e1-labels-build.md` | F32 E1 build, half 2 of 2: ordinal labels, shape cells, no-network sentry | - |
| `docs/records/2026-11-02-f32-e1-types-build.md` | F32 E1 build, half 1 of 2: support bundle types | - |
| `docs/records/2026-11-02-f34-e0-build.md` | F34 E0 build record: canary report types, verdict policy and the 12 reasons | - |
| `docs/records/2026-11-02-f34-e1-build.md` | F34 E1 build: rule M3 normalization and the span matcher | Kept in `docs/roadmap/corrective/engine-native.md` in the CLI repository and in the docstring of `src/decoy_engine/verification/canary/_normalize.py`. |
| `docs/records/2026-11-02-f34-e2-build.md` | F34 E2: typed canonical text for Arrow cells (build record) | - |
| `docs/records/2026-11-03-f30-e1-build.md` | F30 slice E1: engine span recorder `decoy_engine.telemetry` (build) | - |
| `docs/records/2026-11-03-f31-e0a-build.md` | F31 E0a: `SafeEvent` type contract and the closed exception label, build record | - |
| `docs/records/2026-11-03-h1-e0a-build.md` | H-1 E0 Part A: pure-move checker, rules 1 to 4 (build record) | - |
| `docs/records/2026-11-03-h1-e0a2-build.md` | H-1 E0 Part A2: pure-move checker, rules 5 and 6 (build record) | - |
| `docs/records/2026-11-03-h1-e0b-build.md` | H-1 E0 Part B: string-target, registry-version, baseline and owner sentries (build record) | - |
| `docs/records/2026-11-03-h1-e0s-build.md` | H-1 E0 Part S: pure-move checker, rules 7 and 8 (build record) | - |
| `docs/records/2026-11-04-f31-e0c-build.md` | F31 E0c build record: `platform` and `safe_output` reason namespaces | - |
| `docs/records/2026-11-04-h1-e3-build.md` | H-1 E3 build record: split `profiling/eval/corpus.py` | - |
| `docs/records/2026-11-04-h1-e5-build.md` | H-1 E5 build record: `_pipeline_routing.py` prose move | - |
| `docs/records/2026-11-04-rust-companion-design-audit.md` | Rust companion design audit: cross-cutting concerns | - |
| `docs/records/2026-11-04-x0a-engine-build.md` | X0a engine build record | - |
| `docs/records/2026-11-04-x0a-engine-ci.md` | X0a engine CI record | - |
| `docs/records/2026-11-04-x0a-engine-registry.md` | X0a engine registry record | - |
| `docs/records/2026-11-04-x7b-build.md` | X7b engine build: `write_private`, the isolated payload site, private-file sentry | - |
| `docs/records/2026-11-05-ci-e1-build.md` | CI-E1 build evidence (engine hosted installs from uv.lock) | - |
| `docs/records/2026-11-05-x4d-build.md` | X4d build evidence: GCS client factory, timeouts and retry, value-free errors, outbound sentries | - |
| `docs/records/2026-11-06-ci-e1s-build.md` | CI-E1s P1 build evidence (lock security bump and certified row) | - |
| `docs/records/2026-11-06-csv-source-reader-build.md` | CLI-DIALECT Part E: the public CSV source reader (build record) | - |
| `docs/records/2026-11-06-engine-par-p1-build.md` | ENGINE-PAR P1 build record: stored failing-id baseline for engine gates | - |
| `docs/records/2026-11-06-reg-policy-central-build.md` | REG-RENUMBER Part 1: reason manifest policy module build record | - |
| `docs/records/2026-11-06-reg-renumber-build.md` | REG-RENUMBER Part 2: renumber tool build record | - |
| `docs/records/2026-11-06-result-e1-build.md` | RESULT E1 build record: the run-result model and outcome | - |
| `docs/records/2026-11-06-sub-stop-build.md` | SUB-STOP build record | - |
| `docs/records/2026-11-07-ci-gate-any-runner.md` | Engine merge gate on any decoy-gate runner | - |
| `docs/records/2026-11-07-engine-par-p2-build.md` | ENGINE-PAR P2 build record: run the engine suite in parallel with xdist in gates.sh | - |
| `docs/records/2026-11-07-iw-e0-build.md` | INIT-WIZARD E0: a public strategy catalog in the engine | - |
| `docs/records/2026-11-07-lib-l0-1-build.md` | LIB L0.1 build record: protected directory allocator | - |
| `docs/records/2026-11-07-release-0190-prep-build.md` | Release 0.19.0 prep: build record | - |
| `docs/records/2026-11-07-scanml-m0-build.md` | SCAN-ML M0: declare click for spaCy and gate the ner extra in CI | - |
| `docs/records/2026-11-07-scanml-m1-build.md` | SCAN-ML M1: detector config, model status and strict loading | - |
| `docs/records/2026-11-08-config-explicit-e1-build.md` | CONFIG-EXPLICIT E1 build record: has_header required, column_names_file | - |
| `docs/records/2026-11-08-config-explicit-e2a-build.md` | CONFIG-EXPLICIT E2a build record: declared-columns module, codes, codemod modes | - |
| `docs/records/2026-11-08-layout-e1-build.md` | LAYOUT E1 build record | - |
| `docs/records/2026-11-08-lib-l1a-build.md` | LIB L1a build record: records module | - |
| `docs/records/2026-11-08-numeric-typing-refreeze.md` | Generated numeric typing: F0 golden re-freeze | - |
| `docs/records/2026-11-10-config-explicit-e2c-build.md` | CONFIG-EXPLICIT E2c build record | - |
| `docs/records/2026-11-12-ci-e2a-build.md` | CI-E2a build evidence (restored CI triggers, determinism job, lane registries and sentry) | - |
| `docs/records/2026-11-12-ci-e2b-build.md` | CI-E2b build evidence (required-check verifier) | - |
| `docs/records/2026-11-12-config-explicit-e2b-f-build.md` | Config-explicit E2b-f: fixture alignment build record | - |
| `docs/records/2026-11-12-config-explicit-e2b-r1-build.md` | Config-explicit E2b-r1: created-column contract and supplied-source profiling | - |
| `docs/records/2026-11-12-config-explicit-e2b-r2-build.md` | Config-explicit E2b-r2: declared-but-missing refusal build record | - |
| `docs/records/2026-11-12-config-explicit-e2d-build.md` | CONFIG-EXPLICIT E2d build record | - |
| `docs/records/2026-11-12-f34-e3-build.md` | F34 E3 build record: canary scan entry point and report aggregation | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/2026-11-12-gen-types-e3-build.md` | GEN-TYPES E3 (`lookup`) build record | - |
| `docs/records/2026-11-12-lib-evidence-binding-build.md` | LIB evidence project binding build (2026-11-12) | - |
| `docs/records/2026-11-12-postscan-ps2a-keys-build.md` | POSTSCAN-STREAM PS-2a build record: declared key checks | - |
| `docs/records/2026-11-12-postscan-ps2b-build.md` | POSTSCAN-STREAM PS-2b build record: one blocking verdict and key baseline status | - |
| `docs/records/2026-11-12-postscan-ps2b0-build.md` | POSTSCAN-STREAM PS-2b0 build record: comparable key type families | - |
| `docs/records/2026-11-12-postscan-ps5-build.md` | POSTSCAN-STREAM PS-5 build record (exact column facts) | - |
| `docs/records/2026-11-12-sample-se1-build.md` | SAMPLE SE1 build: the engine sample request (2026-11-12) | - |
| `docs/records/2026-11-12-scan-ml-m2-build.md` | SCAN-ML M2: classifier stack in the base install | - |
| `docs/records/2026-11-13-formula-typing-refreeze.md` | Generate formula typing refreeze | - |
| `docs/records/2026-11-13-postscan-ps8-build.md` | POSTSCAN-STREAM PS-8 build record: the post-scan gate wired into run_pipeline | - |
| `docs/records/2026-11-14-postscan-ps10-build.md` | POSTSCAN-STREAM PS-10 build record: the gate reads the staged sink | - |
| `docs/records/2026-11-16-f25-protected-scratch-stack-review.md` | F25 protected scratch: stack review record | - |
| `docs/records/2026-11-16-ner-md-rate-evidence.json` | data file (json) | - |
| `docs/records/2026-11-17-f24-lifecycle-calibration.md` | F24 lifecycle estimate: accuracy calibration (84-E1) | - |
| `docs/records/2026-11-18-faker-repin-impact.md` | FAKER-MIGRATE S0: what Faker 40.54.0 changes in the engine | - |
| `docs/records/2026-11-18-output-metadata-canary.md` | OUTPUT-METADATA-LEAK E0: the canary matrix | - |
| `docs/records/2026-11-19-engine-speed-and-route-completeness.md` | Engine speed and route completeness: current state, limits, vision, V1 paths | - |
| `docs/records/2026-11-19-gen-windowed-batch-bench.md` | windowed_date batching, S1 benchmark | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/2026-11-19-nonfk-oom-baseline.md` | NONFK-OOM S1: baseline memory of the non-FK full-frame fall-through | - |
| `docs/records/2026-11-20-gen-windowed-offsets-bench.md` | windowed_date offsets from the index kernel, S2 benchmark | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/2026-11-25-thermo-nuclear-code-quality-review.md` | Thermo-Nuclear Code Quality Review | - |
| `docs/records/2026-11-25-thermo-nuclear-native-transforms.md` | Thermo-Nuclear Evidence: Native and Transforms | - |
| `docs/records/2026-11-25-thermo-nuclear-python-architecture.md` | Thermo-Nuclear Evidence: Python Architecture | - |
| `docs/records/2026-11-25-thermo-nuclear-remediation.md` | Thermo-Nuclear Remediation Register | - |
| `docs/records/2026-11-25-thermo-nuclear-tests-contracts.md` | Thermo-Nuclear Evidence: Tests and Contracts | - |
| `docs/records/2026-11-28-ratchet-burndown-ledger.md` | RATCHET-BURNDOWN guard ledger (slice BD-A0) | - |
| `docs/records/2026-12-13-py-floor-compare.md` | Python 3.12.16 compare with the native companion (PF-1) | - |
| `docs/records/README.md` | Dated Records | - |
| `docs/records/audit-2026-09-30/branch-witness-ledger.md` | Branch-witness ledger | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/audit-2026-09-30/environment.json` | data file (json) | - |
| `docs/records/audit-2026-09-30/independent-code-audit.md` | Independent code-only audit (2026-09-30) | - |
| `docs/records/audit-2026-09-30/preflight.json` | data file (json) | - |
| `docs/records/audit-2026-09-30/provenance-2b.md` | Provenance backfill: stage 2b rows R025-R042 | - |
| `docs/records/audit-2026-09-30/runs.jsonl` | data file (jsonl) | - |
| `docs/records/audit-2026-09-30/stage-2a-summary.md` | Stage 2a: first probe batch, engine-direct entry point | - |
| `docs/records/audit-2026-09-30/stage-2b-summary.md` | Stage 2b: specific checks + remaining entry points | - |
| `docs/records/audit-2026-09-30/stage-2c-summary.md` | Stage 2c: FK/relationship shapes, the cycle bug, a real Postgres claim, and the 430s reconciliation | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/audit-2026-09-30/stage-2d-summary.md` | Stage 2d: remediating the reviewer's evidence gaps | - |
| `docs/records/b2-bench-2026-10-01/b2-bench-1m.json` | data file (json) | - |
| `docs/records/b6a-bench-2026-10-02/b6a-bench-3cells.json` | data file (json) | - |
| `docs/records/b6a-bench-2026-10-02/b6a-bench-merged.json` | data file (json) | - |
| `docs/records/b6a-bench-2026-10-02/hand-mutation-round1.json` | data file (json) | - |
| `docs/records/b6a-bench-2026-10-02/hand-mutation-round2.json` | data file (json) | - |
| `docs/records/b6a-bench-2026-10-02/oracle-10m-meta.json` | data file (json) | - |
| `docs/records/b6a-bench-2026-10-02/oracle-10m-results.jsonl` | data file (jsonl) | - |
| `docs/records/b6b-bench-2026-10-03/results.jsonl` | data file (jsonl) | - |
| `docs/records/b6b-bench-2026-10-03/sources.jsonl` | data file (jsonl) | - |
| `docs/records/b6b-bench-2026-10-03/summary-final.json` | data file (json) | - |
| `docs/records/b6b-bench-2026-10-03/summary-partial.json` | data file (json) | - |
| `docs/records/b7-bench-2026-10-02/b7-bench-1m.json` | data file (json) | - |
| `docs/records/b8-bench-2026-10-02/b8-bench-1m.json` | data file (json) | - |
| `docs/records/d9-v2-recert-2026-09-30/d9_cert.json` | data file (json) | - |
| `docs/records/evidence/2026-10-15-d4a-bench.json` | data file (json) | - |
| `docs/records/evidence/2026-10-15-d4a-build.json` | data file (json) | - |
| `docs/records/evidence/2026-10-18-f4a-gen-capacity.json` | data file (json) | - |
| `docs/records/evidence/2026-11-19-windowed-date-batch-s1-bench.json` | data file (json) | - |
| `docs/records/evidence/2026-11-20-windowed-date-offsets-s2-bench.json` | data file (json) | - |
| `docs/records/f22-a1a-evidence.md` | F22 slice a1a: build evidence | - |
| `docs/records/f22-a1b-evidence.md` | F22 slice a1b: build evidence | - |
| `docs/records/f22-a2-evidence.md` | F22 slice a2: build evidence | - |
| `docs/records/f22-a3-evidence.md` | F22 slice a3: build evidence | - |
| `docs/records/f22-b2-evidence.md` | F22 slice b2: build evidence | - |
| `docs/records/f22-c1a-evidence.md` | F22 slice c1a: build evidence | - |
| `docs/records/f22-c1b-evidence.md` | F22 slice c1b: build evidence | - |
| `docs/records/f22-c2-evidence.md` | F22 slice c2: build evidence | - |
| `docs/records/gen-inherit-e1-evidence.md` | GEN-INHERIT E1 build evidence | - |
| `docs/records/gen-inherit-e2-evidence-addendum.md` | GEN-INHERIT E2 build evidence: addendum | - |
| `docs/records/gen-inherit-e2-evidence.md` | GEN-INHERIT E2 build evidence | - |
| `docs/records/gen-rel-e1-evidence-addendum.md` | GEN-REL E1 build evidence: merge and review addendum | - |
| `docs/records/gen-rel-e1-evidence.md` | GEN-REL E1 build evidence | - |
| `docs/records/gen-rel-e2-evidence-addendum.md` | GEN-REL E2 build evidence: addendum | - |
| `docs/records/gen-rel-e2-evidence.md` | GEN-REL E2 build evidence | - |
| `docs/records/gen-rel-e3a-evidence-addendum.md` | GEN-REL E3a build evidence: addendum | - |
| `docs/records/gen-rel-e3a-evidence.md` | GEN-REL E3a build evidence | - |
| `docs/records/gen-rel-e3b-evidence-addendum.md` | GEN-REL E3b build evidence: addendum | - |
| `docs/records/gen-rel-e3b-evidence.md` | GEN-REL E3b build evidence | Its stale sentence is removed from `docs/strategies.md`. |
| `docs/records/key-one-e3-faker-speed.md` | KEY-ONE E3: speed of the value-keyed `faker` default | Measured numbers kept in `docs/benchmarks.md`. |
| `docs/records/reg-release-e2-evidence.md` | REG-RELEASE E2 build evidence | - |
| `docs/records/release-r0190-facts.md` | Engine release R-0190: facts for the CLI and platform repin | - |
| `docs/records/release-ra-facts.md` | Engine release R-a: facts for the platform and CLI repin | - |
| `docs/records/release-rb-facts.md` | Engine release R-b: facts for the platform and CLI repin | - |
| `docs/records/scan-ml-m4-evidence.md` | SCAN-ML M4: model findings in the post-scan | - |
| `docs/records/scan-ml-m5-evidence.md` | SCAN-ML M5: post-scan route guard | - |
