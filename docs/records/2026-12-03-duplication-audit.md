# Engine Duplication Audit

Status: record

Audit date: 2026-12-03

Frozen revision: engine `d2e189d`. Roadmap read at `decoy-data/decoy` main `c5911ac`.

Release phase: pre-GA

This audit changed no production code and ran no test suite. Paths are relative to
`src/decoy_engine/` unless they start with `C:` (the CLI repo, `decoy-data/decoy`).

Roadmap slotting is a proposal for triage. The roadmap stays in `C:docs/ROADMAP.md`; this record
adds no rows.

## Summary

The engine has very little copy-paste, but one rule is implemented in several places often enough
that eleven of those rules now give different answers depending on the code path. Those eleven
should be decided before the 1.0 freeze; the rest is cleanup that can ride on existing rows.

- **Literal duplication is low.** 12 groups of identical functions and 9 groups identical after
  renaming, about 600 redundant lines in 240,000.
- **Semantic duplication is the real cost.** About 1,400 redundant lines sit in templates stamped
  once per strategy, and one concept (a foreign-key relationship) is declared in six shapes.
- **Most of it is already recorded, and less than half is scheduled.** The 2026-11-12 duplication
  census listed many of these items. Its packages A to D and G became rows; packages E, F and H to
  N never did.
- **The disagreeing rules are mostly new.** Seven of the eleven are in neither the census nor the
  roadmap.

### Decisions requested

1. Open a 1.0 row for the Group 1 items (working name DUP-DEFECTS-2), starting with a read-only
   reachability pass.
2. Add the `code_set` index-width decision to CODE-SET-NATIVE before its next native slice.
3. Extend DUP-GUARDS with three new sentries: null-cell predicate, check-digit arithmetic, scalar
   predicates.
4. Attach the large template collapses to TNR-DESCRIPTORS and KEYED-ID-NATIVE instead of opening
   standalone rows.
5. Give census packages E, F and H to N a disposition each: a row, or a rejection.

## Scope and method

| Layer | What it did | Result |
|---|---|---|
| Function clones | Hashed every function body, as written and with local names and literals normalised | 1,063 files, 7,917 functions; 12 exact groups, 9 renamed groups |
| Block clones | Hashed sliding windows of six statements inside functions | 9 groups |
| Structural signals | Same function or class name in several modules; repeated module constants; repeated long literals | 204 names, 30 classes, 40 constants |
| Responsibility census | Counted call sites per cross-cutting job (hashing, RNG, null checks, JSON, fsync, environment reads) | Used to pick the review lanes |
| Semantic review | Four reviewers each read one lane: check digits, serialization and hashing, parallel data models, small re-written helpers | Sections below |
| Test tree | Same clone hashing over `tests/` | 2,435 files; about 4,700 redundant lines, mostly per-file helpers |

The clone detector is a purpose-built AST script, reproduced in the appendix. `jscpd` was not
available in the audit session; census item D1 already proposes adding it to `gates.sh`.

## What the roadmap already covers

The 2026-11-12 duplication census (`C:docs/records/2026-11-12-duplication-census/REMEDIATION.md`)
is the prior record. Five of its packages became three rows, two of which are closed; the
extraction and refactor packages have no row.

| Census package | Roadmap row | State |
|---|---|---|
| A, B: copies that disagree (28 items) | 24zd DUP-DEFECTS | Closed 2026-11-14 |
| C: settle before the freeze | 24zf DUP-FREEZE | Closed 2026-11-24 |
| D, G: guards and churn reducers | 24ze DUP-GUARDS (Maintenance) | Partly merged |
| E, F: small extractions (31 items) | none | Not built |
| H to N: larger refactors (37 items) | none | Not built |

The census report ends with "No roadmap rows were added" for its own packages, and a search of the
group files found no row citing an E, F or H to N item.

### Each finding against the roadmap

| Finding | In the census | Scheduled |
|---|---|---|
| NPI, Luhn and IBAN validity rules disagree | No | No. FPE-CHECKSUM-NATIVE (1.0), INTL-IDS (1.x) and TNR-REDACT-CATALOG (1.x) touch the same code |
| `code_set` index uses 32 bits | No | No. CODE-SET-NATIVE (1.0, in progress) is rewriting the strategy natively |
| Formula RNG has no job key | Not confirmed | No. EXPR-ENGINE (1.x) would replace the code |
| Generation config digest keeps `default=str` | Yes, C3 | Row closed; this site remains as an allowlisted exception |
| Null-cell helpers | Yes, ED-2 | No row. A10 fixed two sites under DUP-DEFECTS |
| `_is_count` and `_is_int` variants | Yes, EN-8 | No |
| Date format lists; subset seed modes | No | No |
| Out-of-core native decision modules | Yes, EC-3 | Partly. TNR-DESCRIPTORS (1.x, not started) covers strategy fact tables |
| Identifier adapter boilerplate | Yes, EC-6 | No row. KEYED-ID-NATIVE (1.x) replaces the per-row Python path |
| Luhn arithmetic, output schema builder, chunked gate, DP carrier validation, fidelity scoring | Yes, E4, E6, E7, E2, E10 | No |
| Column-exists plan checks, composite generators, kernel loaders | Yes, EC-8, EC-10, EC-24 | No |
| Six FK relationship shapes | Partly, EC-18 | Only TNR-REL-FALLBACK (1.x), which removes one fallback parser |
| Durable-write and fsync policies | No | No. RATCHET-BURNDOWN (1.x) is routing raw writes through one form |

### Two things to check on the roadmap itself

- **DUP-GUARDS state may be stale.** The row lists the engine RNG and environment sentries (D2,
  D6) as still to do, but engine main has `tests/sentry/defects/test_rng_construction.py` and
  `test_environment_reads.py`.
- **An inbox item may be the same defect.** "`decoy scan` does not flag a 16-digit `card_number`
  column" (2026-11-22) could be the Luhn rule mismatch in Group 1. It was not traced.

## Group 1: one rule, different answers

Eleven rules are implemented more than once and the copies disagree today. Each one changes which
values are accepted or which bytes come out, so each meets the roadmap's freeze test.

The Checked column says who read the code: "Auditor" means the lead audit pass read both sides;
"Reviewer" means a lane reviewer reported it and it was not re-read.

| # | Rule | Copies | How they differ | Checked |
|---|---|---|---|---|
| 1.1 | Is this a valid NPI? | `checksums.py:119`, `providers_v2/identifiers/_npi.py:57`, `detection/_validators.py:168` | Detection strips spaces and dashes and has no "first digit 1 or 2" rule. `3123456782` and `123-456-7893` pass detection and fail the other two. Detection's copy is also called from `validation/post/_checks/_composite_coherence.py:191` and `profiling/features/builder.py:48` | Auditor |
| 1.2 | Is this a valid card number? | `checksums.py:74`, `detection/_validators.py:16`, `providers_v2/identifiers/_pan.py:69` | Detection accepts separators and any length from 13; the adapter wants exactly 16 digits. `4111 1111 1111 1111` passes one and fails the other | Auditor (detection), Reviewer (rest) |
| 1.3 | Digit gate before the checksum | `detection/_validators.py:16` and `:168`, `_pan.py:69` | `str.isdigit()` accepts characters `int()` rejects. A value such as sixteen superscript-two characters raises `ValueError` instead of returning False | Reviewer, by execution |
| 1.4 | Is this a valid IBAN? | `checksums.py:139`, `detection/_validators.py:124`, `providers_v2/identifiers/_iban.py:137`, `profiling/eval/fixtures.py:95` | Detection has no per-country length rule, so a 24-character `DE` IBAN passes. The adapter emits all-digit account parts and validates with detection's copy; its output for letter-format countries such as GB may fail `checksums.validate("iban")` | Reviewer; the adapter claim is untested |
| 1.5 | Digest of the generation config | `plan/_generation.py:459`, hashed at `execution/physical/_compiler.py:401`; versus `generation/_reproducibility.py:199` and `plan/_compile.py:672` | The first serialises with `json.dumps(sort_keys=True, default=str)`, which stringifies dates and unknown types and allows NaN. The other two use the canonical owner, which refuses them | Auditor |
| 1.6 | Pick an index from a keyed hash | Owner `determinism/_derive.py:323`; copies `transforms/code_set.py:538`, `reference_tables/_types.py:124`, mirrored at `execution/native/protocol/providers_mask.py:132` and `:176` | The owner reads 64 bits; the copies read the first 8 hex characters, 32 bits. Bias is larger and candidates past 2^32 are unreachable | Auditor (`code_set`), Reviewer (rest) |
| 1.7 | Formula RNG seed | `transforms/formula.py:93` | Seeded from `sha256(column name + formula text)` with no job seed or key, so the stream is identical in every job. The comment at `formula.py:87` (QA-1 M21) records this as deliberate; it needs re-confirming, not a new decision | Auditor |
| 1.8 | Is this cell null? | Owner `internal/pandas_missing.py:17`; helpers `transforms/windowed_date.py:312`, `quality/carrier_adapter.py:194`, `profiling/profiler.py:81`; about 8 inline variants | `windowed_date` checks identity plus Python-float NaN only; it misses numpy NaN, `datetime64` NaT and Decimal NaN. `carrier_adapter` treats a signalling Decimal NaN as present | Auditor (owner, `windowed_date`), Reviewer (rest) |
| 1.9 | Is this a count? Is this an int? | `_is_count` in 5 modules, `_is_int` in 5 | `_is_count` upper bounds are 2^63-1 (`publication/_types.py:132`), 2^53-1 (`verification/canary/_types.py:142`) or none. `_is_int` has three rules on numpy ints and int subclasses | Auditor (canary), Reviewer (rest) |
| 1.10 | Date format order | `transforms/date_shift.py:115` versus `detection/detectors.py:247` | `date_shift` tries month-first before day-first; the detector labels the same pattern day-first and knows three formats `date_shift` does not | Reviewer; reachability not shown |
| 1.11 | Subset seed modes | `config/_subset.py:18` versus `subset/_types.py:19` | Config allows `sample`, `filter`, `keys`; the runtime type adds `head`. This may be deliberate | Auditor |

### Why these come first

- **Freeze.** After REL-GATE, changing an accepted value set, a digest or a deterministic output is
  a 2.0 break. Today it is a changelog line.
- **Safety.** Items 1.1, 1.2 and 1.4 sit in detection, where a rule that is too strict means a
  sensitive value is not flagged, and one that is too loose means false positives in the scan.
- **The Rust side mirrors some of them.** `decoy-engine-native/src/text_redact/validators.rs`
  carries the looser NPI rule, so the decision must be made once and applied in both languages.

Item 1.6 has a second clock: CODE-SET-NATIVE is in progress, and a native kernel that copies the
32-bit form fixes it for the life of 1.x.

## Group 2: one template, stamped per strategy

Nine families copy one skeleton per strategy or per identifier, about 1,400 redundant lines in
all. The copies agree today; the cost is that each new strategy adds another copy and each fix
must be made several times.

| # | Family | Where | Copies | Redundant lines | Census id |
|---|---|---|---|---|---|
| 2.1 | Out-of-core native decision modules: decision record, `entry()`, `gate()`, `decide_table()`, and per-strategy reason codes | `execution/out_of_core/_fpe_native.py`, `_categorical_native.py`, `_text_mask_native.py`, `_text_redact_native.py`, `_bucket_native.py`, `_faker_native.py`; a seventh record in `_hash_run.py:106` | 6 modules, 7 records | about 600 | EC-3 |
| 2.2 | Identifier adapters: `generate`, `generate_batch`, `capability_matrix` | `providers_v2/identifiers/_cusip.py`, `_ein.py`, `_iban.py`, `_icd10.py`, `_ndc.py`, `_npi.py`, `_pan.py` identical after renaming; `_ssn.py` and `_mrn.py` near | 7 identical, 2 near | about 300 | EC-6 |
| 2.3 | Chunked admission gate: source columns, unsafe-schema check, `reject_*_when`, `reject_*_fk_keys` | `execution/_chunked_bucket_perturb.py`, `_chunked_code_set.py`, `_chunked_text_mask.py` | 3 | about 150 | E7, EC-23 |
| 2.4 | Referenced-column-exists check | `plan/_checks_derived_aggregate.py:102`, `_checks_group_key.py:82` and `:102`, `_checks_date_shift.py:216`, `_checks_windowed_date.py:107`, `_checks_grouped_series.py:163`, `_checks.py:548` | 7 sites | about 70 | EC-8 |
| 2.5 | Differential-privacy carrier schema validation | `quality/carrier_adapter.py:125`, `quality/dp_fit_schema.py:96`, third bounds check at `quality/carriers.py:358` | 3 | about 60 | E2 |
| 2.6 | Luhn check-digit arithmetic | `checksums.py:90`, `transforms/fpe.py:198`, `providers_v2/identifiers/_pan.py:43`, `_npi.py:35`; `profiling/eval/fixtures.py:58` and `:76` are a deliberate independent oracle | 4 removable, 2 kept | about 45 | E4 |
| 2.7 | Output schema builder: `_fixed_output_schema`, `_fk_component_map` | `execution/out_of_core/_rewrite_pass.py:347` and `_stream_driver_support.py:46` | 2 exact | about 40 | E6 |
| 2.8 | Composite generators: `generate_bundle` and pool-size check | `generation/composite/_address.py:162`, `_custom.py:259`, `_name_email.py:200`, `_person.py:311`, `_provider.py:185` | 5 | about 120 | EC-10 |
| 2.9 | Native kernel loaders: import, ABI check, known-answer probe | `execution/native/_crypto_ext.py:462`, `_fpe_ext.py:248`, `_group_key_ext.py:169`, `_index_ext.py:163`, re-probed in `_companion_status.py` | 4 loaders | not measured | EC-24 |

Smaller exact copies found by the clone hash, each under 15 lines: `_compute_overall` in
`quality/fidelity.py:582` and `quality/shape_fidelity.py:260` (census E10); the S3 and GCS source
and sink `check` methods; `_column_strategy` in two chunked modules; `_f2` in
`profiling/eval/harness.py:135` and `profiling/model_pack/trainer.py:202`.

Items 2.1 and 2.2 are verified by diff and by normalised hash. The line counts are estimates from
the size of the shared skeleton times the number of extra copies.

## Group 3: one concept, several models

Five concepts are declared as more than one class, with hand-written code to copy fields between
them. The foreign-key relationship is the largest: six shapes and six conversion sites.

| # | Concept | Declarations | Conversion or drift | Checked |
|---|---|---|---|---|
| 3.1 | FK relationship edge | `config/_relationships.py:41` (nested), `profile/_types.py:203` (flat), `relationships/_graph.py:72` (flat plus policy), `plan/_types.py:221` (nested again), `subset/_types.py:148` (flat plus `edge_id`, policy as `str`), `execution/_chunked_fk_edge_checks.py:31` (raw config values) | Built at `profile/_source.py:470-503`, `relationships/_graph.py:231`, `plan/_graph.py:110-134`, `subset/_edges.py:42-58` and `:119-134`, `execution/_chunked_fk.py:230-255`. Two serializer pairs exist only for the flat and nested split: `plan/_serialize.py:210` and `:553`, `profile/_serialize.py:139` and `:212` | Auditor (shapes), Reviewer (build sites) |
| 3.2 | Orphan policy vocabulary | `config/_relationships.py:25`, `plan/_types.py:56`, `relationships/_graph.py:51`, `support/_shape.py:122` | The enum's docstring says the forms are "kept in sync by tests" | Auditor |
| 3.3 | Resolved `text_mask` config | `execution/out_of_core/_text_mask_native.py:53`, `execution/native/_operator_params.py:85`, `execution/_sequential_native_text_mask.py:40` | Field resolution written twice near-verbatim at `_text_mask_native.py:70-84` and `_operator_params.py:276-288` | Reviewer |
| 3.4 | FPE config | `execution/native/_crypto_ext.py:139` `FpeConfig`, `execution/native/_operator_params.py:164` `FpeParams` | Defaults re-read by hand at `_operator_params.py:293`, with a comment naming the other copy | Reviewer |
| 3.5 | Other config vocabularies | Cardinality mode: `config/_tables.py:58` and `plan/_types.py:49`. Predicate operator and edge direction: `config/_subset.py:17-19` and `subset/_types.py:18-20` | Identical today except the seed mode in item 1.11 | Auditor |

Small exact copies in this group: `BoundFpeKernel` at `execution/_sequential_native_ops.py:227`
and `execution/out_of_core/_fpe_native.py:67` (the docstring says it was copied to avoid a circular
import); `NamespaceBinding` at `plan/_types.py:250` and `relationships/_namespace.py:66`;
`TopCodeParams` and `TopCodeSettings`; `MountRecord` and `Mount`.

The config model is public and should stay as it is. The five internal relationship shapes are the
candidates to merge.

One open question: `profile.ColumnProfile` and `profiling.FieldStats` (`profiling/types.py:70`)
both carry name, dtype, row, null and distinct counts and length statistics, computed by separate
walks. The reviewer did not read the walk code, so whether the statistics are computed twice is
not established.

## Group 4: helpers and plumbing re-written inline

Five jobs are done inline in many places. Three have a working owner module that is bypassed and
two have no owner. None has a sentry that would stop the next copy. All items in this group were
reported by lane reviewers; the lead pass re-read only the lines noted in Group 1.

| # | Job | Owner | Bypasses | Guard today |
|---|---|---|---|---|
| 4.1 | Seed and index derivation | `determinism/_derive.py`, `determinism/_seeds.py:36` | Inline `derive()[:8] % N` at `transforms/bucket_perturb.py:133`, `execution/_strategies/_date_shift.py:318`, `execution/native/_index_ext.py:317`. Raw seed bytes into Faker or Mimesis at `generation/_faker_pool.py:245`, `providers_v2/_faker_adapter.py:238`, `providers_v2/mimesis/_adapter.py:289`. Plain HMAC with no namespace at `transforms/text_mask.py:260`. Draw widths of 2, 4, 8 and 9 bytes across `providers_v2/identifiers/` | `test_rng_construction.py` covers RNG constructors only; it does not see `seed_instance` or inline modulo |
| 4.2 | Null-cell predicate | `internal/pandas_missing.py:17` | Three helpers and about 8 inline variants (item 1.8) | None for the predicate |
| 4.3 | Scalar predicates | None for Python scalars | `_is_int` x5, `_is_number` x4, `_is_count` x5; `int and not bool` inline at 18 sites, `type(x) is int` at 34 | None |
| 4.4 | Column-name NFKC normalisation | None | `execution/_chunked_carry.py:61`, `plan/column_access/_declarations.py:85`, inline at `execution/_transforms.py:212` | None |
| 4.5 | Durable write tail | `fileaccess` (`OutputTxn.publish`, `_durable`) | Three write-all loops: `fileaccess/_private.py:51`, `fileaccess/adapters/serial.py:59`, `declared_casting/_quarantine_local.py:51`. Four parent-directory fsync policies: `fileaccess/_local.py:225`, `_durable.py:76`, `_durable.py:128`, `_quarantine_local.py:356`. `connectors/postgres_snapshot.py:407` renames with no fsync | `test_file_access_boundary.py` polices who may write, not how durably |

### Smaller items in the same lanes

- **Hashes framed with `repr()`.** `execution/physical/_inputs.py:271` and `:377`,
  `_activation.py:140`, `_shadow_snapshot.py:49`. They are not JSON, so the canonical-JSON sentry
  does not see them. Whether `plan_hash` is compared across processes was not established.
- **Model-pack report hash.** `profiling/model_pack/trainer.py:591` hashes an indented dump, and
  the sentry allowlist note for that site describes the loader, not the writer.
- **Record-codec glue.** `publication/_descriptor.py:118-170` and
  `delivery/resume/_records.py:194-256` carry near-identical refuse, load, dump and parse helpers
  over the shared strict spec.
- **Lenient JSON readers.** Seven on-disk readers use plain `json.loads` with no duplicate-key
  rejection, including `execution/_isolated_commit.py:570` and
  `declared_casting/_quarantine_local.py:426`.
- **One environment variable read two ways.** `DECOY_PACK_SIGNING_KEY` at
  `profiling/model_pack/provenance.py:282` (raw truthiness) and `loader.py:419` (stripped). A
  whitespace-only value is "invalid" in one and "unset" in the other.
- **CPU count.** `execution/_strategies/_fpe.py:403` uses `os.cpu_count()` and bypasses the
  cgroup-aware `detect_usable_cpus`.
- **No production caller.** `internal/crypto.py:38` `hmac_seed` and `internal/memory.py`
  `MemoryMonitor`. The second is already proportionality-audit item C1.

## Cleared: not duplication

These looked like duplicates in the scans and are not. They are listed so nobody triages them
again.

| Item | Why it is cleared |
|---|---|
| `canonical_bytes` in `phase.py:539`, `records/_canonical.py:20`, `signed_evidence/_canonical.py:18` | The first two delegate to the one owner in `_canonical/_json.py`. The third is a documented separate form (RFC 8785) for signed statements. `test_canonical_json_choke_point.py` enforces the owner |
| Strict JSON readers | `signed_evidence/_strict_json.py` is a profile over the one strict reader, not a second parser |
| Memory-limit detection | One owner, `execution/out_of_core/_budget.py:332`. `generation/_bounds.py:561` wraps it and `generation/__init__.py:71` re-exports it. `test_one_memory_limit_parser.py` guards it |
| `_bucket_start_and_size` in `transforms/bucket_perturb.py:66` and `execution/native/_bucket_perturb_ext.py:112` | Documented oracle and native pair with parity tests |
| `profiling/eval/fixtures.py` Luhn and IBAN | Docstring: "Intentionally reuses NO engine internals". It is the independent oracle |
| `_cusip.py:78` `_luhn_check_digit` | Shares the name only; it is a different base-39 algorithm |
| `declared_casting/_catalog.py:301` and `:305`, `generation/pool/_capacity.py:12`, `execution/native/_date_shift_ext.py:68` | Thin forwards to the contracts owner |
| In-memory and persisted scan-set records in `profiling/_scan_core.py` | Deliberate mirror of a versioned wire format |
| `_digest` x4, `_fingerprint` x3, `_coerce` x2, `_format_ssn` x2, `_scatter` x2 | Name collisions; different jobs |
| Classes `Outcome`, `Phase`, `Limits`, `ColumnProfile`, `RouteDecision`, `WhenMasks`, `FileSource`, `CheckResult`, `SourceFacts`, `PhaseEvent` | Name collisions; different concepts |
| Three null-token vocabularies (`io/bounded_reader.py:40`, `validators/_dates.py:26`, `profiling/sentinels.py:55`) | Each has a documented, distinct purpose |
| Same reason id in two or three namespaces (24 ids, for example `when_masked_reference_unsupported`) | The registry keys on namespace plus code and rejects a true duplicate |

## Recommended approach

Sort the work by the roadmap's freeze test, not by size: decide the disagreeing rules before
REL-GATE, add guards now, and let the large collapses ride on rows that already rewrite those
files.

1. **Decide the Group 1 rules before the freeze.** Run it the way DUP-DEFECTS ran: a read-only
   reachability pass marks each item confirmed or not, then each confirmed item gets one rule, the
   copies are routed to the existing owner, and a test pins the rule. Items 1.1 to 1.4 need an
   owner decision on which rule wins and the same change in the Rust validators.
2. **Settle the `code_set` index width inside CODE-SET-NATIVE.** Item 1.6 should not wait for a
   separate row, because the native slice will copy whichever width Python has when it is written.
3. **Add guards for the unpoliced owners.** Three shrink-only sentries with a baseline of today's
   sites, on the DUP-GUARDS pattern: the null-cell predicate, check-digit arithmetic outside
   `checksums.py`, and the scalar predicates. They change no behaviour and stop new copies while
   1.0 rows keep adding code.
4. **Do not schedule the large template collapses on their own.** Items 2.1 and 2.2 sit in files
   that 1.0 fast-path rows are editing, and the one-writer rule would stall those rows. Fold 2.1,
   3.3 and 3.4 into TNR-DESCRIPTORS, and 2.2 into KEYED-ID-NATIVE.
5. **Use the small exact copies as filler.** Items 2.5, 2.6, 2.7 and the unsafe-schema check in
   2.3 are census E2, E4, E6 and E7: each under about 50 lines, behaviour-preserving, mergeable
   between row merges.
6. **Give the relationship shapes a 1.x row** after TNR-REL-FALLBACK, and close out the census by
   giving packages E, F and H to N a row or a rejection each.

### Proposed slotting

Tiers and sizes are proposals for triage. Sizes use the census scale: S under 50 lines or 10
sites, M up to 200 lines or 30 sites, L above.

| Proposed row | Items | Tier | Meets which test | Size | After |
|---|---|---|---|---|---|
| DUP-DEFECTS-2: reachability pass, then fixes | 1.1 to 1.5, 1.7 to 1.11 | 1.0 | Freeze; safety for 1.1 to 1.4 | S for the pass; S to M for fixes | none |
| Fold into CODE-SET-NATIVE | 1.6 | 1.0 | Freeze | S | before the next native slice |
| Extend 24ze DUP-GUARDS | Three sentries for 4.2, 2.6, 4.3; widen the RNG sentry to `seed_instance` (4.1) | Maintenance | Guard | S each | DUP-DEFECTS-2 for the baselines |
| DUP-EXTRACT-E: census package E filler | 2.5, 2.6, 2.7, part of 2.3, 4.4, E10 | Maintenance | Small and safe | S each | none; skip files in a live lane |
| Fold into TNR-DESCRIPTORS | 2.1, 3.3, 3.4, rest of 2.3 | Later (1.x) | none | L | TNR-PLAN |
| Fold into KEYED-ID-NATIVE | 2.2, the draw widths in 4.1 | Later (1.x) | none | M | GEN-NONFAKER-DRAWS |
| REL-SHAPES: one internal relationship edge | 3.1, 3.2, 3.5 | Later (1.x) | none | M | TNR-REL-FALLBACK |
| Fold into RATCHET-BURNDOWN | 4.5 durable-write tail | Later (1.x) | none | M | RATCHET-GROWTH |
| Fold into EXPR-ENGINE or TNR work as files are touched | 2.4, 2.8, 2.9 | Later (1.x) | none | M | per file |

### Risks in the approach

- **Output changes need goldens regenerated.** Items 1.5, 1.6 and 1.7 move digests or
  deterministic output. Batch them with FAKER-MIGRATE's golden regeneration if the timing allows,
  so the goldens move once.
- **Capability matrix must stay byte-identical** when 2.2 is collapsed; the census notes this for
  EC-6.
- **Detection changes alter scan results.** Tightening 1.1 or 1.2 removes findings some users see
  today; loosening the adapters changes what generated values validate. The owner decision should
  say which side moves.

## Proposed inbox lines

Nine lines for `C:docs/roadmap/inbox.md`, in its format of date, source and what it is. Triage
decides the tier; the proposed one is in brackets. None has been added to the inbox.

- 2026-12-03, engine duplication audit: NPI, card-number and IBAN validity are each decided by
  three or four implementations that disagree (`checksums.py`, `detection/_validators.py`,
  `providers_v2/identifiers/`); detection accepts `3123456782` as an NPI and the adapter refuses
  it. Needs one rule per identifier, applied in Python and in the Rust validators. [1.0, freeze
  and safety]
- 2026-12-03, engine duplication audit: `detection/_validators.py` and
  `providers_v2/identifiers/_pan.py` gate on `str.isdigit()` and then call `int()`; a non-ASCII
  digit string raises `ValueError`. [1.0, broken today if reachable]
- 2026-12-03, engine duplication audit: `plan/_generation.py:459` builds `config_json` with
  `default=str` and `execution/physical/_compiler.py:401` hashes it, while
  `generation/_reproducibility.py:199` hashes the canonical form. Left over from census C3. [1.0,
  freeze]
- 2026-12-03, engine duplication audit: `transforms/code_set.py:538` and
  `reference_tables/_types.py:124` pick an index from 32 bits of the digest; the owner
  `derive_index` uses 64. Decide before CODE-SET-NATIVE copies it into the kernel. [1.0, freeze]
- 2026-12-03, engine duplication audit: `transforms/formula.py:93` seeds its RNG from column name
  and formula text only, so the stream is the same in every job. QA-1 M21 chose this on purpose
  (comment at `formula.py:87`); re-confirm it before the freeze. [1.0, freeze]
- 2026-12-03, engine duplication audit: null-cell, count and int predicates have an owner or
  should have one, and at least 13 private copies with different rules
  (`transforms/windowed_date.py:312` misses numpy NaN and Decimal NaN; `_is_count` has three upper
  bounds). Reachability pass, then route to `internal/pandas_missing.py` and one scalar-predicate
  home. [1.0 for confirmed items, else Maintenance]
- 2026-12-03, engine duplication audit: `date_shift` and the date detectors hold separate format
  lists with opposite day and month order; `config/_subset.py` and `subset/_types.py` disagree on
  seed modes (`head`). Check reachability and intent. [1.0 if confirmed]
- 2026-12-03, engine duplication audit: three new shrink-only sentries on the DUP-GUARDS pattern
  (null-cell predicate, check-digit arithmetic outside `checksums.py`, scalar predicates), and
  widen the RNG sentry to `seed_instance`. [Maintenance, extend 24ze]
- 2026-12-03, engine duplication audit: census packages E, F and H to N (68 items) have no row and
  no rejection. Proposed homes: package E filler as Maintenance; EC-3 with TNR-DESCRIPTORS; EC-6
  with KEYED-ID-NATIVE; a new 1.x row for the six FK relationship shapes after TNR-REL-FALLBACK.
  [Maintenance and Later]

## Limits

This is a static read of the code; no failure was reproduced end to end and no test suite was run.

- **Reachability is not shown.** Group 1 states what each copy does at the cited line. Whether a
  real config reaches the divergent branch is the job of the proposed reachability pass.
- **Two levels of checking.** Items marked Auditor were read on both sides in the lead pass. Items
  marked Reviewer come from one of four lane reviewers and were spot-checked only where noted.
- **Third-party behaviour is unconfirmed.** `stdnum` was not installed in the audit session, so
  statements about what `checksums.py` accepts for Luhn and IBAN rest on reading, not on running
  it.
- **Line numbers are for engine `d2e189d`.** The census line numbers from 2026-11-12 have drifted;
  this record's will too.
- **Redundant-line counts are estimates**, from the shared skeleton size times the number of extra
  copies.
- **Not covered:** the Rust crate beyond noting where it mirrors Python, the CLI source, the
  platform repo, and the vault documents the roadmap links to.
- **Shallow clones.** Both repositories were read at one commit, so nothing here says when a copy
  was introduced or by which change.

## Appendix: the clone detector

Run from the repository root as `python3 dupaudit.py src/decoy_engine out.json`. It needs only the
standard library.

```python
"""AST duplication audit: exact/renamed function clones, statement-window clones,
same-name definitions, duplicated module constants and long literals."""
import ast, hashlib, json, sys, collections, pathlib

ROOT = pathlib.Path(sys.argv[1])
OUT = pathlib.Path(sys.argv[2])
WINDOW = 6

def strip_doc(body):
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
        return body[1:]
    return body

class Renamer(ast.NodeTransformer):
    """Normalise local names and literals; keep attribute and called names."""
    def __init__(self):
        self.m = {}
    def _n(self, s):
        return self.m.setdefault(s, f"v{len(self.m)}")
    def visit_Name(self, n):
        return ast.copy_location(ast.Name(id=self._n(n.id), ctx=n.ctx), n)
    def visit_arg(self, n):
        return ast.arg(arg=self._n(n.arg), annotation=None)
    def visit_Constant(self, n):
        v = n.value
        tag = "S" if isinstance(v, str) else "N" if isinstance(v, (int, float)) and not isinstance(v, bool) else repr(v)
        return ast.copy_location(ast.Constant(value=tag), n)
    def visit_FunctionDef(self, n):
        n = self.generic_visit(n); n.name = "f"; n.returns = None; return n
    visit_AsyncFunctionDef = visit_FunctionDef
    def visit_AnnAssign(self, n):
        n = self.generic_visit(n); n.annotation = ast.Constant(value="A"); return n

def h(s):
    return hashlib.sha1(s.encode()).hexdigest()[:16]

def dump(nodes):
    return "\n".join(ast.dump(x, annotate_fields=False) for x in nodes)

def nnodes(nodes):
    return sum(1 for x in nodes for _ in ast.walk(x))

funcs = []          # dict per function
windows = collections.defaultdict(list)
names = collections.defaultdict(list)
classes = collections.defaultdict(list)
consts = collections.defaultdict(list)
strs = collections.defaultdict(set)

files = sorted(p for p in ROOT.rglob("*.py"))
for p in files:
    rel = str(p)
    try:
        tree = ast.parse(p.read_text())
    except SyntaxError:
        continue
    # module-level constants
    for node in tree.body:
        tgt = val = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            tgt, val = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            tgt, val = node.target.id, node.value
        if tgt and tgt != "__all__" and val is not None:
            d = ast.dump(val, annotate_fields=False)
            if len(d) > 120 or (isinstance(val, ast.Constant) and isinstance(val.value, str) and len(val.value) > 14):
                consts[h(d)].append((rel, node.lineno, tgt, ast.unparse(val)[:160]))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) >= 28 and "\n" not in node.value:
            strs[node.value].add(rel)
    # functions with qualnames
    def walk(body, prefix, in_class):
        for node in body:
            if isinstance(node, ast.ClassDef):
                classes[node.name].append((rel, node.lineno, node.end_lineno - node.lineno + 1))
                walk(node.body, prefix + node.name + ".", True)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body_ = strip_doc(node.body)
                size = nnodes(body_)
                lines = node.end_lineno - node.lineno + 1
                exact = h(dump(body_))
                r = Renamer()
                import copy
                ren_nodes = [r.visit(copy.deepcopy(x)) for x in body_]
                ren = h(dump(ren_nodes))
                rec = dict(file=rel, line=node.lineno, end=node.end_lineno, name=prefix + node.name, short=node.name,
                           size=size, lines=lines, exact=exact, ren=ren, nstmt=len(body_), method=in_class,
                           nargs=len(node.args.args) + len(node.args.kwonlyargs))
                funcs.append(rec)
                if not in_class:
                    names[node.name].append(rec)
                # statement windows, renamed per window
                flat = body_
                if len(flat) >= WINDOW:
                    for i in range(len(flat) - WINDOW + 1):
                        rr = Renamer()
                        w = [rr.visit(copy.deepcopy(x)) for x in flat[i:i + WINDOW]]
                        if nnodes(w) >= 90:
                            windows[h(dump(w))].append((rel, flat[i].lineno, flat[i + WINDOW - 1].end_lineno, prefix + node.name))
                walk(node.body, prefix + node.name + ".", False)
    walk(tree.body, "", False)

def groups(key, minsize):
    g = collections.defaultdict(list)
    for f in funcs:
        if f["size"] >= minsize:
            g[f[key]].append(f)
    return [v for v in g.values() if len(v) > 1]

exact = groups("exact", 40)
exact_ids = {id(f) for g in exact for f in g}
ren = [g for g in groups("ren", 60) if len({f["exact"] for f in g}) > 1]

def dedupe_windows():
    out = []
    for k, v in windows.items():
        locs = {(a, d) for a, b, c, d in v}
        if len(locs) > 1:
            out.append(v)
    return out

res = dict(
    nfiles=len(files), nfuncs=len(funcs),
    exact=sorted(exact, key=lambda g: -g[0]["size"] * len(g)),
    renamed=sorted(ren, key=lambda g: -g[0]["size"] * len(g)),
    windows=sorted(dedupe_windows(), key=lambda v: -len(v)),
    names={k: v for k, v in names.items() if len({f["file"] for f in v}) > 1},
    classes={k: v for k, v in classes.items() if len({f[0] for f in v}) > 1},
    consts=[v for v in consts.values() if len({x[0] for x in v}) > 1],
    strs={k: sorted(v) for k, v in strs.items() if len(v) > 1},
)
OUT.write_text(json.dumps(res, indent=1, default=str))
dup_lines = sum(sum(f["lines"] for f in g[1:]) for g in res["exact"])
ren_lines = sum(sum(f["lines"] for f in g[1:]) for g in res["renamed"])
print(f"files={len(files)} funcs={len(funcs)}")
print(f"exact groups={len(res['exact'])} redundant_lines={dup_lines}")
print(f"renamed groups={len(res['renamed'])} redundant_lines={ren_lines}")
print(f"window groups={len(res['windows'])}")
print(f"same-name top-level fn in >1 module={len(res['names'])}")
print(f"same-name classes={len(res['classes'])} dup consts={len(res['consts'])} dup long strs={len(res['strs'])}")
```
