Status: plan (revision 12, 2026-12-05). Re-anchor of revision 10 to engine `origin/main` `6486d9f5a`. S1a, S1k, A1, A2 and A3 are merged, and so is PER-COLUMN-ROUTING S1. The rest stays cut into half-day slices on an allowlist of shapes.

Revision 12.1 (2026-12-05, after Codex r12: rev 12 closes the three round-2 findings; one V1 left on A5a). On a mixed-route chunk that fails, the Python half raises before its warnings merge, so the public `chunk_result_sink` loses a Python-half warning such as `top_code_generalized`. A5a fixes it: when the Python half raises on a chunk, keep that half's warnings for the chunk, merge them with the native half's warnings in work order, and keep the mixed diagnostic output at zero rows. New AT-A5-10 (in `tests/parity/native/test_bucket_topcode_native.py`): three independent columns from a fixed-schema producer, caps 89, width 10. On the failing chunk, `a` is `int64` `top_code` with value 5, `b` is `float32` `top_code` with value 100, and `c` is `float32` `bucketize` with value `2**53`. The sink must get one warning for `b` and one row error for `c`, equal to the forced whole oracle. Mutation: drop the Python-half warnings on raise. V2-LOG: AT-A5-6's `float32` plus `redact` fixture finds the decline on whole-table admission; a fixture with an independent initial decline is needed to exercise the numeric check during replan.

Revision 12 (2026-12-05, after Codex r11 NO-GO on A5, review cap reached, advisor redesign). Rounds 1 and 2 each found a new form of one fault: A5 put admission and schema rules in several places that had to agree. Revision 12 removes those places. It does not patch them one by one.

1. One owner per decision. Source type: one function, `numeric_bucket_decline`, scans every numeric node. `real_type_decline` calls it once, after its node loop, so a column that passes cannot end the scan (finding a). Config: both config dispatchers end in one shared function, `config_only_rejection`, so the eligibility query and the compiled gate cannot give different answers (finding b). Section 6 item 10.
2. The query reads the same config the compiler reads. The declared-integer flag is not in the raw `provider_config`. It comes from `declared_provider_config_items` (`E:contracts/declared_casting.py:262`), which the plan compiler calls at `E:plan/_seed_envelope.py:220`. The query now calls it too. Without this the query would still say accepted for a declared-integer `bucketize`.
3. Chunk schema rule by explicit operator. The chunk masker names the parameter classes it reconciles (`BucketPerturbParams`, `TopCodeParams`, `BucketizeParams`). It does not read `full_frame_assembly`, so `text_redact` and `text_mask` yields stay `string` (finding c). Section 6 item 7.
4. A5 is cut in two. A5a registers `top_code` only. `top_code` has no config decline and no native row error, so A5a needs no config gate and no mixed-split refusal. A5b registers `bucketize` and adds those two. Each slice keeps output equal to the oracle for every input it accepts (section 9).
5. Fixtures. The successful split in AT-A5-1 is two `top_code` columns, `int64` then `float32`. AT-A5-6 expects the public compile error for integer width `2**53` and tests the predicate directly. New AT-A5-8 (query and compiler agree) and AT-A5-9 (text yields unchanged).

Revision 11 (2026-12-05, after Codex r10 NO-GO on A5). Four V1 fixes, all in A5:

1. Wide integer beside a null. The oracle keeps a `top_code` int64 column exact (lossless ingest), so `[None, -9007199254740993, 5]` with cap 89 gives `[None, "-9007199254740993", "5"]` wherever the chunk boundary falls. The float64-view rule (H1) is removed. AT-A2-4 now pins the exact text through the public chunked entry, and the invalid cap `2**53` is replaced by `2**53 - 1` (section 1, AT-A2-4, section 6 item 4).
2. Admission wiring. A5 calls A2's `bucketize_config_rejection` from the compiled config gate and A1's `numeric_source_decline` from the real-schema admission that both the whole-table decision and S1's mixed replan use. New AT-A5-6 runs each decline through the public entry (section 6 item 10).
3. Chunk-path schema. The chunk masker maps a zero-row or all-null `bucketize` or `top_code` output to the oracle's per-chunk type, the same branch `bucket_perturb` uses. New AT-A5-7 compares each yield, not only the joined table (section 6 item 7).
4. Mixed routing. A mixed split is refused when the native half has a `bucketize` column and the Python half has a column that can raise a row error. The whole oracle runs and returns every record. AT-A5-4 and the A5 acceptance gate are rewritten (section 6 item 11, section 5).

PR #790 is stale and is no longer a dependency. Anchors are corrected to `6486d9f5a`.

Revision 1a (2026-11-29, after Dennis round 1, GO-WITH-FIXES): H1 native `top_code` on an int64 chunk with a null takes the float64 view of the whole column, as the oracle does (hostile cell added). H2 chunked has no quarantine and keeps chunk-local row indexes: AT-A5-4, AT-A3-1 and section 3 rewritten. H3 chunked reason text is per operator, keyed through the reason leaf; A3 and A6 now come after E0b-3, and the section 8 overlap claim is corrected. H4 AT-B2-4 added (`preserve_values` on `date32`); B1 extends E0b's `perturb_day_dates` and adds no third copy. M1 the metadata check reuses and generalises `metadata_shape_admits` with the `C5cIiAdmissionContext` stream guarantee; slices A4a and A4b and the mixed-route evidence change are dropped. M2 the new predicates go in `_real_type_admission.py`; test paths fixed. Also: #783 overlap, the A1 fallback on main, landing files for B2 and the A5 wiring, route parity cells per admitted family, masked ints and an all-NaN chunk, and the `_STRING_ONLY` line. Owner answers of 2026-11-29 are written in as answered (section 13).

# BUCKET-TOPCODE-NATIVE: `bucketize`, `bucket_perturb` and `top_code` run natively (roadmap row, group mask)

Owner: Cam. Author: Opus (Architect). Date: 2026-11-29. Roadmap row text (CLI `docs/roadmap/groups/mask.md:24`): "`bucketize`, `bucket_perturb` and `top_code` run natively. Owner 2026-11-22 (V1 fast path)". Depends on COLUMN-SHAPE-RULE.

Rules consulted: `/home/cam/dev-rules/00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `catalogs/recurring-defects.md`, `testing.md` (Test depth), `reuse-first.md`, `scope-discipline.md`, `proportionality.md`, `architecture.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`, `performance.md`, `documentation.md`, `workspace-and-vcs.md`; vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`; engine `CLAUDE.md` and `CODEMAP.md`.

Risk: R2. Two anonymisation strategies move off pandas on two routes. Output must not change for any input the oracle accepts. Plan review: Dennis, then Codex. Code gate: Codex.

Paths with prefix `E:` are in `/home/cam/vscode/decoy-engine` under `src/decoy_engine/` unless they start with `tests/`, `docs/` or `changelog.d/`. Paths with prefix `C:` are in `/home/cam/vscode/decoy`. Line numbers were read at engine `6486d9f5a`. Builders re-anchor them on the merge head.

## 0. Was there a plan already

Yes. A long plan exists. This file re-anchors and re-cuts it. It does not change the design where the design still holds.

Searches run on 2026-11-29:

- Engine branch `origin/plan/bucket-topcode-native`, file `docs/plans/2026-11-22-bucket-topcode-native.md`, revision 9, head `2882e1d90`. Reviewed by Dennis and Codex rounds 1 to 5. Revision 9 covers `bucketize` and `top_code` only, in eight slices of 9.5 builder-days.
- Branch `origin/plan/f1-bucket-perturb-and-unplanned` is the F-1 format error plan. It is not this row.
- Devloop brief `plans/BUCKET-TOPCODE-NATIVE--S1k.md`: S1k passed plan under the loop, PR #807. Its open finding (90-minute test cap) is closed by the merge.
- `gh pr list` with "bucket OR top_code": #804, #807, #819, #762, #753, #745 and older Phase D PRs, all merged. No open PR for this row.
- `qmd search "BUCKET-TOPCODE-NATIVE"`: the fast-path audit says "2 slices". Revision 9 grew past that. This file cuts it back.

### What is merged

| Item | PR | State |
|---|---|---|
| S1a: `bucketize` row error for an out-of-range value (B2, B3), float width on any int dtype (B4), leaf `E:contracts/format_error_reasons.py`, shared `EXACT_INT_BOUND` | engine #804 | merged 2026-11-24 |
| S1k: array code `bucketize_array`, `top_code_array`, `floor_multiple`, `python_float_str` in `E:kernel/_bucket.py`; `BucketizeSettings` and `TopCodeSettings` shared by handler and kernel; sparse NaN labels. Nothing calls it. | engine #807 | merged 2026-11-24 |
| `bucket_perturb` native on unified, chunked, sequential and out-of-core for a string date with an explicit `date_format` | #195, #239, #245 and later | merged |
| `bucket_perturb` needs `date_format` on text, no detection (COLUMN-SHAPE E2) | #762 | merged |
| `bucketize` and `top_code` read only typed numbers (COLUMN-SHAPE E3) | #753 | merged |
| A1: numeric domain `NUMERIC_BUCKET_SOURCE_TYPES` (`E:execution/_operator_registry.py:123`), `numeric_source_decline` (`E:execution/native/_real_type_admission.py:230`), route code `source_type_not_numeric`. No production caller yet. | engine #854 | merged |
| A2: `native_bucketize`, `native_top_code`, `bucketize_config_rejection` (`E:execution/native/_operator_config_rejections.py:477`). No production caller yet. | engine #875 | merged |
| Shared F06 projection and `top_code` lossless ingest columns | engine #934 | merged |
| A3: `bucketize` row-error reason and `top_code` warning counts in the chunk masker and step | engine #935 | merged |
| PER-COLUMN-ROUTING S1: mixed native and Python columns on the chunked lane (`E:execution/native/chunked/_mixed_route.py`) | engine #941 | merged |

### What still declines

| Strategy | Route | Today | Evidence |
|---|---|---|---|
| `top_code` | unified, chunked | no registry row, so no kernel (`NATIVE_KERNEL_STRATEGIES` is derived from the registry at `E:execution/native/_requirements.py:130`); the unified slice sends it to full frame pandas | `E:execution/native/_capabilities.py:281`, `E:execution/physical/_shadow_full_frame.py:119` |
| `bucketize` | unified, chunked | no registry row; chunked pandas for a null-free numeric source, full frame otherwise | `E:execution/native/_capabilities.py:273`, `E:execution/native/_requirements.py:130` |
| `bucket_perturb` on a typed `date32` column | unified, chunked, sequential | native admits string sources only, so the oracle runs in pandas | `E:execution/_operator_registry.py:249` (the `bucket_perturb` row; `_STRING_ONLY` is defined at `:97` and used at `:255`), `E:execution/_chunked_bucket_perturb.py:109` |
| `bucket_perturb` on text | all | native. One decline remains: a date within one bucket of the pandas bounds (1677 to 2262). That belongs to COLUMN-SHAPE-RULE E0b, not to this row | `E:execution/native/_bucket_perturb_ext.py:93` |

The row is not done. Two lanes remain: lane A (`bucketize` and `top_code`, numeric) and lane B (`bucket_perturb` on a typed date).

## 1. Frame: behavior and guarantee

Guarantee. For an admitted table, native output equals the pandas route output for the same seed: same values, same Arrow types, same row errors, same warnings. This is a parity golden, not a new golden. No plan hash, seed protocol, route evidence name outside the one new code, or published artifact moves. Any golden move found by a test is an owner question (section 13). The only output changes in this family are B2, B3 and B4 from S1a, already merged in the oracle. Native copies them.

Route outcome. Output stays byte-equal because the oracle and the array code share one settings object and one set of rules. The oracle remains the reference and the fallback.

Allowlist. The cut that makes this plan smaller than revision 9. Native admits only:

- Source physical type `int8` to `int64`, `uint8` to `uint32`, or `float64`.
- Schema metadata that passes the closed shape check `metadata_shape_admits` (no metadata, or plain pandas metadata with an identity column mapping), under a stream guarantee (section 6 item 4). A pandas masked integer dtype (`Int64` and the like) is not in that closed set, so it declines by code and the oracle runs. A NaN in a plain `float64` column is missing, so it becomes null on both routes.
- Config that resolves through the existing resolvers, with an integer width below `EXACT_INT_BOUND`, and no declared integer output for `bucketize`.
- For lane B, a `date32` column the plan lists as a date shape.

Everything else declines by a code and runs the oracle: `float32`, `uint64`, `decimal`, `bool`, text, extension floats (`Float64`, `double[pyarrow]`, `Float32`), any pandas dtype that is not identity, including masked integers. This drops the sparse-NaN render path of revision 9 (its S1d "raw NaN rendering") and the extension-float cases. They go to the V2-LOG (section 14).

Behavior of a native run:

- `bucketize` with an integer width: `lower`, `range`, `midpoint` labels exactly as `bucketize_array` renders them. A finite value at or above 2**53, or an infinity, is a `format_error` row error with reason `value is out of range under bucketize`, and the cell is null.
- `bucketize` with a float width: float labels, no exit.
- `top_code`: `over_label` above `cap`, `under_label` below `floor` when both are set, else the integer text or the float text. No row error on typed input. An `int64` value prints exactly, with or without a null in its chunk. The oracle names every `top_code` column in `lossless_int_columns` (`E:execution/_pandas_adapter.py:201`), so a null never widens it to float64. Example: `[None, -9007199254740993, 5]`, cap 89, no floor, gives `[None, "-9007199254740993", "5"]` for every chunk split. One `top_code_generalized` warning per chunk or frame with `over_count` and `under_count`.
- `bucket_perturb` on `date32`: the offset key is the ISO date text, the same bytes a text column holding that date gives, so a typed date and the same date as text move alike in one namespace. Bucket arithmetic runs in whole days, so the pandas year bounds do not apply. A bucket position outside years 1 to 9999 is a row error.
- A column that fails a gate runs the oracle for that table (unified) or that chunk (chunked). The run card names the decline code.

Non-goals: the out-of-core and sequential routes for `bucketize` and `top_code`; Rust; new formats; string parsing (the F06 boundary does it); timestamp and zoned sources for `bucket_perturb`.

## 2. Measurement and design choice

Probe on the Dell node, 1,000,000 rows, minimum of five runs (revision 9 section 1, pyarrow 24.0.0, pandas 2.3.3): `bucketize` int64 with nulls, width 10, `range`: pandas 783 ms, Arrow 82 ms (9.5x). `top_code` int64: 1,009 ms against 48 ms (21x). Writing the label column alone costs about 149 ms, so a Rust kernel can save only the compute. Decision: Arrow operators with `ARROW_PYTHON` and `required_kernel=None`, no Rust. This matches `native_redact` and `native_truncate` (`E:execution/native/_kernels_scalar.py:105`). Lane B uses the existing index kernel for offsets, as `bucket_perturb` already does.

Established solutions: fixed-width recoding is `floor(x / w) * w` (sdcMicro `globalRecode`, Polars `floor`). Top-coding is a threshold compare with a replacement label (sdcMicro `topBotCoding`; HIPAA Safe Harbor 164.514(b)(2)(i)(C)). ISO week, month and quarter periods follow ISO 8601. Nothing is invented. Revision 9 section 2 stands.

## 3. Enumerations

### Exit paths

- `bucketize` integer width: `abs(f) >= 2**53` or an infinity gives one `format_error` row error and a null cell (`E:kernel/_bucket.py:37` `integer_width_exit_mask`). A valid NaN in a plain float column is ordinary missing.
- `bucketize` float width: no row error.
- `top_code` on a numeric column: no row error and no exit.
- Gate declines (table or chunk runs the oracle): `source_type_not_numeric`, `pandas_metadata_not_identity`, `chunk_schema_not_guaranteed`, `resident_round_trip_mismatch`, `bucketize_integer_width_out_of_range`, `bucketize_declared_integer_output`. The first is a new route code; the others reuse `fallback_policy_not_native` with a stable detail. A decline covers the whole stream or table for that column, as the Faker admission does. There is no per-chunk routing.
- Lane B: a bucket position outside years 1 to 9999 is a `format_error` row error (`E:transforms/bucket_perturb.py:256` `apply_bucket_perturb_dates`). A null date stays null.
- Unified and full frame: a fail-policy run fails before the transactional output publishes. A quarantine run drops the row from the main output and writes the quarantine record with the frame row index.
- Chunked (H2): there is no quarantine channel. A row error stops the run at the first chunk that has one, under every policy, and nothing publishes. `row_index` is chunk-local; the oracle never adds the chunk offset (`E:execution/native/_chunked_row_errors.py:9-11`). Because the run stops at the first erroring chunk, nothing accumulates across chunks. The raised error carries every record of that chunk, for all columns, in the oracle's work order (`E:execution/chunked/_oracle_step.py:147`).
- Mixed chunked (S1): the native half raises before the Python half runs (`E:execution/native/_chunked_entry.py:304-313`), so the Python half's records would be lost. A5b refuses the split for that shape (section 6 item 11), and the whole oracle runs. Native `top_code` raises no row error, so A5a needs no refusal.

### Routes

- Unified slice (`E:execution/_unified_slice_admission.py:159` admitted formats `parquet`, `csv`, `fixed_width`): activated in A6 and B2.
- Chunked, explicit and automatic: `top_code` activated in A5a, `bucketize` in A5b. The planner keeps its two gates: `bucketize` needs a null-free numeric source (`E:execution/_planner.py:515-525`), ordinary nullable-integer `top_code` stays full frame.
- Sequential: `bucket_perturb` typed date in B2; `bucketize` and `top_code` keep the handler.
- Out-of-core: unchanged for all three. A typed date takes the Python path already named in `docs/strategies.md`.
- Physical shadow wrapper: `top_code` per node in A7 (`E:execution/physical/_shadow_full_frame.py:119`).
- Full frame pandas stays the reference and the fallback.

### FK shapes

- A `bucketize`, `top_code` or `bucket_perturb` column that is an FK parent or child key: the chunk dispatcher declines FK relationship tables, and the sequential FK route masks non-key columns with the handler. No change. A test pins it (AT-A5-5).
- A column that is not a key in an FK table keeps the same declines it has today. Cross-table FK cycles are denied for V1 (standing decision).

### Fields

- `bucketize`: `width` or a preset, `format` (`lower`, `range`, `midpoint`, unknown becomes `lower`), declared integer output. Read through `E:execution/_strategies/_bucketize.py:107` `BucketizeSettings`.
- `top_code`: `cap`, `over_label`, optional `floor` and `under_label` pair, or the `hipaa_age` preset. Read through `E:execution/_strategies/_top_code.py:137` `TopCodeSettings`.
- `bucket_perturb`: `bucket` (`week`, `month`, `quarter`), `date_format`, `namespace`, `preserve_values`, `when:`.
- Plan fields read by the route: the column shape (`DATE` for lane B), the declared (F06) casts, the pandas metadata of the raw chunk.
- Output Arrow types: `string` for both numeric strategies, `date32` for a typed bucket_perturb column. Degenerate shapes: full frame uses the registry `full_frame_assembly` rule (`E:execution/physical/_shadow_assembly.py:47`). The chunk path has its own rule (section 6 item 7): each yielded chunk has the type the oracle gives that chunk.

### Output surfaces

- The masked table or file (the parity golden).
- Row-error records and the quarantine file, with the reason text from `E:contracts/format_error_reasons.py`.
- The `top_code_generalized` warning and its counts.
- Public route evidence: the executed backend per column (`arrow_python`), decline records, the run card.
- Logs and exception text. They carry column names, counts and type names only. No cell value, label or config value.
- Docs, CODEMAP, route contract and changelog fragments.

## 4. Failure modes

| Failure | Expected result | Test |
|---|---|---|
| Source type outside the allowlist | decline `source_type_not_numeric`, oracle runs, output equal | AT-A1-1 |
| Extension float or non-identity pandas metadata | decline `pandas_metadata_not_identity`, oracle runs | AT-A1-2 |
| Partly-null integer `bucketize` in a resident frame | decline `resident_round_trip_mismatch` | AT-A6-2 |
| Chunked stream with no producer guarantee, or metadata outside the closed shape set | the column declines for the stream, decline code, oracle runs, output equal | AT-A1-5 |
| Later chunk has a different Arrow type than the first | refused by the existing `native/_chunk_schema.py` check; no new code | AT-A1-6 |
| `int64` chunk with a null, value below -2**53, no floor, explicit chunked | exact integer text, the same for every chunk split | AT-A2-4 |
| All-NaN `float64` chunk (NaN values, null_count 0) | typed and labelled as the oracle does | AT-A5-1, AT-A5-7 |
| Zero-row or null-only chunk before or after a populated chunk | each yield has the oracle's type for that chunk | AT-A5-7 |
| Declined source type (`float32`) after the row is registered, in any column position | decline by code at admission, the oracle runs for that column, no kernel sees it; also on S1's mixed replan | AT-A5-6 |
| Two `top_code` columns, `int64` first and `float32` second | the scan reaches the second column; the table splits, `a` runs native and `b` runs Python, output equal | AT-A5-1, AT-A5-6 |
| Declared integer `bucketize` after A5b registers the row | the compiled gate and the eligibility query both reject it with the same reason; the oracle runs | AT-A5-6, AT-A5-8 |
| Integer width `2**53` | plan compile refuses it (`E:plan/_checks_bucketize.py:103`); the predicate and the query reject it too | AT-A5-6 |
| Typed all-null or zero-row `text_redact` or `text_mask` chunk on the legacy chunked entry | yield type is the same as on main (`string`) | AT-A5-9 |
| Two `bucketize` columns, one native and one declined, both erroring on the same row of chunk two | split refused, whole oracle runs, both records returned in order | AT-A5-4 |
| Integer width at or above 2**53, declared integer output | decline with a stable detail, oracle runs | AT-A2-2 |
| Value at or above 2**53 or an infinity, integer width | one row error per cell, null cell; chunk-local row index on chunked, frame index on unified | AT-A3-1 |
| Row error in chunk two on chunked, any policy | run fails at that chunk, nothing published, no quarantine split | AT-A5-4 |
| Row error on unified, quarantine policy | row dropped from the main output, quarantine record written | AT-A6-1 |
| Companion absent | same result (no Rust in lane A) | AT-A5-1 |
| `date32` outside years 1 to 9999 after bucketing | row error, same as oracle | AT-B1-2 |
| `date32` null | stays null | AT-B2-1 |
| Typed date and the same date as text in one namespace | same offset | AT-B2-2 |
| `preserve_values` on `date32` (sentinel `9999-12-31`) | sentinel unchanged, evidence and error positions equal the oracle | AT-B2-4 |
| Timestamp or zoned source for `bucket_perturb` | declines, oracle runs | AT-B2-3 |
| Any gate misfires and native output differs from the oracle | a parity test fails the slice | every slice |

## 5. Acceptance tests (red first)

Each test is written first and must fail on the old code. Each has a mutation that turns it red. Mutations run on the exact head of the slice and the head is recorded (catalog class 9). Test files go beside the owner's tests (section 9).

| ID | Test | Mutation that must turn it red |
|---|---|---|
| AT-A1-1 | the physical allowlist: `int8` to `int64`, `uint8` to `uint32`, `float64` admit; `float32`, `uint64`, string, `decimal128`, `bool` decline `source_type_not_numeric` | add `float32` to the domain |
| AT-A1-2 | metadata identity through the generalised `metadata_shape_admits`: no metadata and plain NumPy pandas metadata admit; `Int64` and other masked integers, `Float64`, `double[pyarrow]`, `Float32`, `int64[pyarrow]`, a field tagged `bool[pyarrow]` and a malformed metadata blob decline `pandas_metadata_not_identity`; the Faker admission tests pass unchanged | admit a masked integer |
| AT-A1-3 | the serialized code is exactly `route/source_type_not_numeric`; the reason baseline grows by one row and no other | rename the code |
| AT-A1-4 | decline detail holds strategy, column and type name only; a column named like a value leaks nothing else | put the first cell in the detail |
| AT-A2-1 | params built from `BucketizeSettings` and `TopCodeSettings` equal the handler's resolved values for every preset and format | re-resolve the width in the native module |
| AT-A2-2 | integer width at or above `EXACT_INT_BOUND`, and declared integer output, decline with `bucketize_integer_width_out_of_range:{col}` and `bucketize_declared_integer_output:{col}` | drop the width check |
| AT-A1-5 | chunked stream without the producer guarantee declines `chunk_schema_not_guaranteed:{col}`; with it, a schema outside the closed shape set declines `pandas_metadata_not_identity:{col}`; output equals the oracle | admit without the guarantee |
| AT-A1-6 | a later chunk with a different Arrow type is refused by the existing chunk schema check; no new route code is added | add a per-chunk reroute |
| AT-A2-3 | `native_bucketize` and `native_top_code` equal the handler cell by cell on int64, `uint32`, `float64` edges (24 cells for bucketize) | truncate toward zero instead of floor |
| AT-A2-4 | hostile cell. The scalar part is on main (`tests/native/test_kernels_scalar.py:655`). A5a carries it through the public chunked entry (`run_mask_chunked`, fixed-schema producer): `int64` `[None, -9007199254740993, 5]`, cap 89, `over_label` `90+`, no floor. With chunk size 3 (null in the same chunk) and chunk size 1 (null in the chunk before), both routes give `[None, "-9007199254740993", "5"]`. A boundary cell: `[None, 2**53 + 1, 5]` with cap `2**53 - 1` gives `[None, "OVER", "5"]` and `over_count` 1. Executed backend is `arrow_python` | print from a float64 view when the chunk has a null |
| AT-A3-1 | exit positions become records with the exact text `value is out of range under bucketize`, the column, and the chunk-local `row_index` on chunked (the frame index on unified); the cell is null. `top_code` records carry its own text. Both come from the reason leaf keyed by strategy | add the chunk offset; fall back to the date_shift text |
| AT-A3-2 | `top_code` warning counts equal `top_code_warning` for the same frame and chunk; NaN is not counted over | count a NaN as over |
| AT-A3-3 | records, warnings and exception text carry no value | write the value into the reason |
| AT-A5-1 | chunked parity, one route cell per admitted family (`int8`, `int16`, `int32`, `int64`, `uint8`, `uint16`, `uint32`, `float64`): `bucketize` (null-free ints, float64 with NaN) and `top_code` (ints, float64, `hipaa_age`) over chunk sizes 1, 3, 1000. Gate rules for every positive cell: the input comes from the fixed-schema producer (`fixed_schema_chunks_from_resident`), because a plain iterable carries no guarantee and would let pandas run on both sides; the native leg runs with the chunked oracle poisoned (the `poisoned_chunked_oracle` pattern in `tests/native/test_c5c_ii_chunked_deterministic.py`); the route evidence shows `arrow_python` for each admitted column; the reference is a whole oracle forced on its own (`force_whole_oracle` in `tests/native/_chunked_entry_support.py`) over the same input, config, seed and chunk boundaries. Compare each yield (values and schema) and the per-chunk warning counts. A5a runs the `top_code` cells and one mixed table that splits and succeeds: two `top_code` columns in this order, `a` plain `int64` (native) and `b` plain `float32` (Python). It compares per-column routes (`arrow_python` for `a`, oracle for `b`), values, schemas and per-chunk warnings the same way. A5b adds the `bucketize` cells and a second successful split: a native `bucketize` beside a Python column whose capabilities list no `row_error_modes` (the builder picks one from `E:execution/native/_capabilities.py`, for example `geo_generalize`). A native `bucketize` beside a `float32` `top_code` is not a successful split: item 11 refuses it, and AT-A5-4 owns that shape. A masked-integer source (`Int64`) declines by code with output equal | change the odd-width midpoint; in A5a, return from the numeric scan at the first admitted column |
| AT-A5-2 | executed backend is `arrow_python`; the registry rows name no kernel; the unified slice still declines both strategies until A6 (route unchanged) | label the backend `rust_companion`; admit on the unified slice |
| AT-A5-3 | seeds: same seed gives the same bytes on native and oracle; the existing determinism golden file is untouched | touch the seed tuple |
| AT-A5-4 | (A5b) mixed failure. Two independent `bucketize` columns, width 10: `a` plain `int64` (admits natively), `b` plain `float32` (declines). Both hold `2**53` on the same row of chunk two. Under fail, quarantine and any other policy: the iterator yields chunk one clean, then raises `RowErrorsFailedError` on chunk two. The raised records equal the forced whole oracle's records for the same input, config, seed and chunk boundaries: two `format_error` records, in the same order, with chunk-local `row_index` and the exact reason text. The transactional sink publishes nothing. No quarantine split happens (the split is unified and full frame only) | let the mixed split run (one record) |
| AT-A5-5 | an FK key column and a table with `when:` stay on the handler | admit FK tables |
| AT-A5-6 | declines through the public entry after the rows are registered, parametrized over `NUMERIC_BUCKET_STRATEGIES` (derived from the registry, not a hand list; `top_code` in A5a, `bucketize` joins in A5b). Source type: two columns of the strategy, one plain `int64` and one plain `float32`, in both orders (`int64` first, then `float32` first). In both orders the `float32` column declines `source_type_not_numeric`, no kernel raises, the output values and Arrow types equal the forced whole oracle, and the route evidence shows the oracle backend for the `float32` column. The same `float32` column beside an admitted `redact` column goes through S1's mixed replan and is still declined there. A unit cell calls `numeric_bucket_decline` with `[int64, float32]` nodes and expects the decline for the second. Config (A5b): a `bucketize` column declared `logical_type: integer` declines `bucketize_declared_integer_output:{col}` through the public entry, the oracle runs and the output type equals the forced whole oracle. Integer width `2**53` cannot reach the route: assert the public `PlanCompileError` from `E:plan/_checks_bucketize.py:103`, and assert `bucketize_config_rejection` directly returns `bucketize_integer_width_out_of_range:{col}` | return from `numeric_bucket_decline` at the first admitted node; remove the `numeric_bucket_decline` call from `real_type_decline`; remove `bucketize` from the `config_only_rejection` table |
| AT-A5-7 | chunk-path schema, each yield compared on both routes (not the joined table, because the join promotes `null`). For `top_code` (A5a) and `bucketize` (A5b), chunk sequences with an empty chunk, a typed all-null chunk and a valid all-NaN `float64` chunk, each placed before and after a populated chunk. Each native yield has the type and values of the matching oracle yield | drop `TopCodeParams` (A5a) or `BucketizeParams` (A5b) from the chunk reconciliation tuple |
| AT-A5-8 | (A5b) the query and the compiler agree. Add `bucketize` and `top_code` columns to the existing parametrized `test_eligibility_agrees_with_compiler_on_config_gates` (`tests/native/test_native_plan_config_aware.py:256`): plain `bucketize`, `bucketize` declared `logical_type: integer`, plain `top_code`. For each, `native_route_eligibility(...).accepted` equals "every node of `compile_native_plan` is native". Direct cells on the query: the declared-integer column gives the rejection `bucketize_declared_integer_output:{col}`, and a raw config with integer width `2**53` gives `bucketize_integer_width_out_of_range:{col}` | pass the raw `provider_config` to the query instead of the `declared_provider_config_items` projection; call the predicate from only one dispatcher |
| AT-A5-9 | (A5a) text yields unchanged. Through `run_native_or_oracle_chunked` (the legacy entry, `enforce_schema_rule=False`), an admitted `text_redact` column and an admitted `text_mask` column, each with a chunk holding one typed string null and a zero-row chunk: every yield has Arrow type `string`, the same as on main. The test passes before the slice and must still pass after it | key the chunk reconciliation on `full_frame_assembly="null_on_empty"` |
| AT-A6-1 | unified parity for the same matrix as AT-A5-1 (every admitted family, masked ints, all-NaN float) through the full frame entry; a row error under quarantine drops the row and writes the record with the frame index | skip the post-cast check |
| AT-A6-2 | partly-null integer `bucketize` declines `resident_round_trip_mismatch`; `Float64` metadata declines `pandas_metadata_not_identity`; output equals the oracle | admit on type alone |
| AT-A7-1 | a snapshot with an admitted numeric `top_code` and a `shuffle` node skips the wrapper; declared raw text still triggers it (existing test unchanged) | skip the wrapper for raw text |
| AT-A8-1 | docs, CODEMAP and the route contract name the two operators; recorded wall time and RSS at 120,000 and 1,000,000 rows, three runs, are in the PR | no mutation: a measurement record |
| AT-B1-1 | `perturb_day_dates` (E0b-1's function, extended in B1) for `week`, `month`, `quarter` equals the old `_perturb_date` result over 1000 sampled dates including leap days and year edges; `_perturb_date` calls it | start the ISO week on Sunday |
| AT-B1-2 | bucket position outside years 1 to 9999 is a row error on both implementations | wrap the year |
| AT-B2-1 | native `date32` output equals the oracle for 100,000 random dates with seed; null stays null | key by day number |
| AT-B2-2 | the same date as text (format `%Y-%m-%d`) and as `date32` gives the same offset in one namespace | key by the format output |
| AT-B2-3 | timestamp, zoned and `time32` sources decline; oracle output equal | admit a naive timestamp |
| AT-B2-4 | `preserve_values` on `date32`: sentinel `9999-12-31` stays unchanged; the output, the `preserved_rows` evidence and the error positions of preserve-filtered rows equal the oracle | ignore the preserve mask |
| AT-B3-1 | parity matrix rows for unified, chunked and sequential with companion present and absent | skip the absent-companion leg |

Hostile corpus for the numeric gates: `-9007199254740993` in an int64 chunk with a null and in the chunk after a null, `2**53`, `2**53 + 1`, `2**63 - 1`, `-2**63`, `inf`, `-inf`, `nan`, `-0.0`, `1e300`, `0`, empty column, all-null column, a one-row chunk. For lane B: `0001-01-01`, `9999-12-31`, `1677-09-21`, `2262-04-11`, a leap day, an ISO week 53 date.

## 6. Design

Revision 9 sections 4 and 5 stand except where this section cuts them. Builders read them with this file.

1. Shared settings and array code exist (S1k). The native entry points call them. They do not copy the width or bound rules.
2. Add `native_bucketize` and `native_top_code` to `E:execution/native/_kernels_scalar.py` beside `native_truncate`. Params come from `E:execution/native/_operator_params.py`. Config declines go in `E:execution/native/_operator_config_rejections.py`, so `E:execution/native/_requirements.py` does not grow.
3. Done in A1 (#854): the numeric set is `NUMERIC_BUCKET_SOURCE_TYPES` (`E:execution/_operator_registry.py:123`), used through the `unified_resident_types` field (`:80`) when A5a and A5b add the rows, and the route code `SOURCE_TYPE_NOT_NUMERIC` is in `E:reasons/route/_part1.py`. PR #790 is stale and plays no part.
4. Pandas metadata identity reuses the Faker mechanism. `E:execution/native/_faker_deterministic_admission.py` already holds `C5cIiAdmissionContext` (the chunk stream guarantee: a fixed, metadata-inclusive schema), `metadata_shape_admits` (a closed strict-JSON allowlist over `PLAIN_PAIRS`) and the coded decline. A1 generalises `metadata_shape_admits` to take the target type set (default stays the Faker set, so Faker is unchanged). The numeric predicate in `E:execution/native/_real_type_admission.py` calls it with the numeric set and the same context. Unified passes the resident table schema as the context. No stream guarantee means decline `chunk_schema_not_guaranteed`. No zero-row slice and no new metadata parser. A later chunk cannot change the Arrow type, because `native/_chunk_schema.py:84-139` refuses drift. Null presence does not change the printed value: the oracle ingests `top_code` columns losslessly (`E:execution/_pandas_adapter.py:201`, `lossless_int_columns`), and native prints from the exact int64 source.
5. There is no per-chunk routing and no change to chunk evidence. The gates decide once on the guaranteed schema. A declined column runs the oracle for the stream. Since S1 (#941) a declined column can go to the Python half of a mixed table while the other columns stay native; A5a uses S1 as it is, and A5b adds item 11.
6. Row errors use the existing chunked format-error channel and the unified coordinator's routed diagnostics. Reason text comes from `E:contracts/format_error_reasons.py`, keyed by strategy. A3 (#935) added the `bucketize` reason. Numeric `top_code` emits no format-error positions, so it needs no reason key. Moving the bucket_perturb and date_shift literals into that leaf (revision 9 S1d) is cut. It edits two date_shift files that PR #790 and DATE-SHIFT-TYPED own. It goes to the V2-LOG.
7. Degenerate types, two rules, one per path.
   - Full frame: the registry rows for `bucketize` and `top_code` use `full_frame_assembly="null_on_empty"`, read by `assemble_column` (`E:execution/physical/_shadow_assembly.py:47`). The top_code warning joins `per_node_warnings`.
   - Chunk path: the chunk masker takes the kernel's string array as it is, so it needs its own rule. In `E:execution/native/_chunk_masking.py:281` the reconciliation that maps a zero-row or all-null `bucket_perturb` output to `pa.nulls(len(out))` tests `isinstance(params, BucketPerturbParams)` today. The test becomes `isinstance(params, _NULL_TYPED_WHEN_NO_VALUE)`, a module tuple of parameter classes: `(BucketPerturbParams, TopCodeParams)` in A5a, plus `BucketizeParams` in A5b. This is an explicit operator list. It does not read the registry and it does not read `full_frame_assembly`. `text_redact` and `text_mask` also carry `null_on_empty`, and their chunk yields are `string` today on the legacy entry (`run_native_or_oracle_chunked`, `E:execution/native/_dispatch.py:630`, which turns the schema rule off). A rule keyed on the flag would change those yields to `null`. AT-A5-9 pins them.
   - Why `null`: the oracle's chunk is a fresh object column (`E:execution/_strategies/_top_code.py:295`, `_bucketize.py:222`), so a chunk with no string value converts back as Arrow `null`. The rule is "each native yield has the oracle's type for that chunk". AT-A5-7 checks it on empty, typed all-null and valid all-NaN chunks before and after a populated chunk. If the oracle gives another type for one of those shapes, the builder stops and reports it; the rule follows the oracle.
   - The chunked output is not pinned to `string` by `_chunked_schema_rule.py`. A pin would change the oracle leg's bytes too.
8. Lane B reuses `E:transforms/bucket_perturb.py` `apply_bucket_perturb_dates` as the oracle. The day arithmetic has one owner: `perturb_day_dates` in `E:transforms/date_preserve.py`, which E0b-1 builds. B1 extends or vectorises it, and makes `_perturb_date` (`E:transforms/bucket_perturb.py:117`) call it. B1 adds no third copy. The native wrapper calls it too. The wrapper applies the `preserve_values` mask as the text wrapper does (`E:execution/native/_bucket_perturb_ext.py:225-268`). The native wrapper builds the ISO text keys with an Arrow cast, calls the index kernel for offsets, does integer-day arithmetic, and returns `date32`. It follows the structure `date_shift` gets in #790 (`shift_typed_days`). It does not call the string parse path.
9. File budgets at `6486d9f5a`: `_dispatch.py` 642 lines, `_chunked_entry.py` 641, `_requirements.py` 651, `_real_type_admission.py` 366, `_chunk_masking.py` 485, `native/chunked/_mixed_route.py` 298, `_operator_registry.py` 345, `_sequential_native.py` 700 (its MAX). Ceilings in `tests/sentry/baselines/module-size.json`: `_dispatch.py` 651, `_requirements.py` 677, `_chunked_entry.py` 641 (no room). A5a adds one line to `_dispatch.py` and none to `_chunked_entry.py`. A5b adds about two lines to `_requirements.py`. `_operator_config_rejections.py` is 510 lines and `_plan.py` is 422. B2 goes in `E:execution/_sequential_native_ops.py` (572 lines, the `NativeOp` descriptor is the existing way to register a sequential op) and, if it needs a decision, `_sequential_native_decisions.py` (112). B2 does not edit `_sequential_native.py`. Builders check the line count of every touched file before and after. No file may cross its current ceiling and no ceiling, census, allowlist, baseline or pin moves. If a budget cannot be met, stop and report BLOCKED. Run `tests/sentry/test_module_size.py`, the fan-out, import-layer and registry-import sentries per slice. Keep new plumbing in the existing owners. Do not move unrelated code to buy space.
10. Numeric admission: one owner per decision. Registering a row makes its strategy kernel-eligible (`NATIVE_KERNEL_STRATEGIES`, `E:execution/native/_requirements.py:130`). Two decisions must then hold for every caller: "is the source type and metadata one the kernel takes" and "is the config one the kernel takes". Each gets one function. No caller writes its own branch.
    - The strategy set is derived. `NUMERIC_BUCKET_STRATEGIES` in `E:execution/_operator_registry.py`, after `OPERATORS`: the strategies whose row has `unified_resident_types == NUMERIC_BUCKET_SOURCE_TYPES`. Empty on main, `{top_code}` after A5a, both after A5b. A row with the numeric domain is under the gate because it is registered. There is no second list to keep in step.
    - Source decision (A5a): `numeric_bucket_decline(node_routes, schema, *, table, admission) -> CodedDecline | None` in `E:execution/native/_real_type_admission.py`, beside `numeric_source_decline`. It loops over every node whose strategy is in `NUMERIC_BUCKET_STRATEGIES`, calls `numeric_source_decline` for it, and returns the first decline that is not None. It returns None only after the last node. The loop is inside this function, so a column that passes cannot end it.
    - Its one production caller: `real_type_decline` (`:291`). The final `return None` after the node loop becomes `return numeric_bucket_decline(node_routes, first_schema, table=table, admission=admission)`. Nothing is added inside the existing node loop. `real_type_decline` takes a new keyword `admission: C5cIiAdmissionContext | None = None`. The call in `plan_native_route` (`E:execution/native/_dispatch.py:499`) passes the `c5c_ii_admission` it already holds (`:353`). That is the one line added to `_dispatch.py`.
    - Who reaches it. The whole-table chunked decision calls `plan_native_route`. S1's replan (`E:execution/native/chunked/_mixed_route.py:205`) calls `plan_native_route` with the same context on each pass, so the mixed route gets the same scan with no edit there. `real_type_rejection` (`:356`) passes no context, so a numeric column declines `chunk_schema_not_guaranteed` there, which fails safe. The kernel's own type check (`E:kernel/_bucket.py:100`) stays as a backstop and must never fire in a test.
    - Config decision (A5b): `config_only_rejection(strategy, name, provider_config) -> ConfigRejection | None` in `E:execution/native/_operator_config_rejections.py`. It looks the strategy up in a module table, `{"bucketize": bucketize_config_rejection}`, and returns None for a strategy with no entry. Only predicates that need the provider config alone go in the table.
    - Its two callers are the two config dispatchers, and both call it as their last line, in place of `return None`. Compiled gate: `_config_gate_rejection` (`E:execution/native/_requirements.py:473`) ends with `return config_only_rejection(strategy_name, name, cfg)`. `cfg` is the compiled provider config and already holds the declared-integer flag. Eligibility query: `_plan._config_rejection` (`E:execution/native/_plan.py:313`) ends with `return config_only_rejection(strategy, name, dict(declared_provider_config_items(strategy, col)))`. `declared_provider_config_items` (`E:contracts/declared_casting.py:262`) is the projection the plan compiler uses (`E:plan/_seed_envelope.py:220`). The raw `col["provider_config"]` does not hold the flag, so the query must not read it for this check.
    - `native_route_eligibility` (`E:execution/native/_plan.py:221`) does not go through `_config_gate_rejection`. It calls `_plan._config_rejection`. Revision 11 said one function served both. That was wrong, and it is why both dispatchers now end in the same call.
    - No branch for `bucketize` or `top_code` is written in either dispatcher. `top_code` has no config decline, so it has no table entry. The existing per-strategy branches (hash, truncate and the rest) are not moved in this row.
    - Unified: the rows keep `routed_diagnostics` empty, so the unified slice still declines both strategies until A6 (AT-A5-2).
    - Guards: AT-A5-6 is parametrized from `NUMERIC_BUCKET_STRATEGIES` and runs both column orders. AT-A5-8 extends the existing query-against-compiler agreement test.
11. A5b mixed-split refusal (not in A5a). In `plan_mixed_route` (`E:execution/native/chunked/_mixed_route.py:175`), after the native half admits (`:223`), return None (keep the whole-table route) when the native half holds a `bucketize` node and any Python-half node's capabilities list a `row_error_modes` entry (`E:execution/native/_capabilities.py`). The whole decision already declined, so the whole oracle runs and returns every record of the failing chunk in work order (`E:execution/chunked/_oracle_step.py:147`). No new decline code: the whole-table decline records stay as they are. A mixed table whose Python half cannot raise a row error still splits. Native `top_code` emits no row error, so it does not trigger the refusal, and A5a ships without it. The refusal depends on item 10: the declined column reaches the Python half only because the scan found it. AT-A5-4 uses `int64` then `float32`, the order that revision 11 would have missed.
    - A `top_code` or `bucketize` column in the Python half does list `format_error` in its capabilities. So a native `bucketize` beside a declined `top_code` is refused. That is the shape AT-A5-1 named as a success in revision 11. The fixtures are corrected in section 5.

### Placement

| New file | CODEMAP place and role |
|---|---|
| none for source | The numeric predicates are in `E:execution/native/_real_type_admission.py` (366 lines). The `execution/native` package is frozen at 55 modules (`tests/sentry/layout/test_package_fanout.py:36`), so no module is added there. The generalised `metadata_shape_admits` stays in `_faker_deterministic_admission.py` (312 lines). |
| `tests/native/test_numeric_domain.py` | Beside the other native admission tests. `tests/unit/native/` does not exist. |
| `tests/parity/native/test_bucket_topcode_native.py` | Cross-route parity in the existing native parity package. |
| `tests/parity/native/test_bucket_perturb_typed_date.py` (lane B) | Same package. |
| `changelog.d/bucket-topcode-route-reason.md`, `changelog.d/bucket-topcode-native.md`, `changelog.d/bucket-perturb-typed-native.md` | Release fragments. The first names `route/source_type_not_numeric` as `docs/reasons.md:25` requires. |

No new execution, native, strategy or out-of-core package and no new native module. If a line budget blocks a predicate, the builder reports BLOCKED before adding any module.

## 7. Reuse inventory

| Need | Reused | Not reused, and why |
|---|---|---|
| Array arithmetic and labels | `E:kernel/_bucket.py:203` `bucketize_array`, `:276` `top_code_array`, `floor_multiple`, `python_float_str` (S1k) | a second float formatter |
| Settings | `E:execution/_strategies/_bucketize.py:107`, `E:execution/_strategies/_top_code.py:137` | width or bound re-resolution in native code |
| Exact bound | `EXACT_INT_BOUND` in `E:contracts/bucketize_width.py` (S1a) | a local `2**53` |
| Row-error text | `E:contracts/format_error_reasons.py` (S1a) | a new literal per operator |
| Scalar operator shape | `native_truncate`, `native_redact` | a new operator shape |
| Type domain and admission | `NUMERIC_BUCKET_SOURCE_TYPES` in the registry `unified_resident_types` field; `numeric_source_decline` called only from `numeric_bucket_decline`; `bucketize_config_rejection` called only from `config_only_rejection`; `declared_provider_config_items` for the query's config | a branch per dispatcher, a hand list of numeric strategies, a second projection of the declared-integer flag |
| Mixed split | S1's `plan_mixed_route` and the whole-oracle fallback | merging native and Python row errors in A5b |
| Chunk null type | the `bucket_perturb` reconciliation in `_chunk_masking.py`, widened by an explicit parameter-class tuple | the shared `full_frame_assembly` flag, which text operators also carry |
| Metadata identity and stream guarantee | `C5cIiAdmissionContext`, `metadata_shape_admits` and the coded decline in `E:execution/native/_faker_deterministic_admission.py`, generalised by a target type set | a zero-row slice check, a second metadata parser, per-chunk mixed routing |
| Index kernel for offsets (lane B) | `derive_index_batch`, as `bucket_perturb` uses it | a Python derive loop |
| Typed date day arithmetic (lane B) | `perturb_day_dates` (E0b-1), extended; the structure of `shift_typed_days` (#790) | a third day-arithmetic function, the pandas Timestamp path |
| Pandas metadata read | `E:internal/pandas_compat.py::table_to_pandas_exact_ints` path | hand parsing of pandas metadata |

## 8. Overlap with open engine PRs and COLUMN-SHAPE-RULE

Open PRs checked on 2026-11-29, updated 2026-12-05: #790 (DATE-SHIFT-TYPED S1) is stale and will not merge. It is not a dependency, and its ordering and file-budget assumptions are retired. A1, A2 and A3 were built on main.

| Owner | Shared files with this row | Order |
|---|---|---|
| #783 | `E:execution/_chunked_bucket_perturb.py`, `E:execution/_strategies/_date_shift.py`, `E:reasons/route/_part1.py` (retires `WHEN_READS_MASKED_COLUMN`), `scripts/release/reason_manifest_policy.py`, `E:reasons/_registry.py`, `docs/reasons.md`, `tests/native/test_obs2_decline_records.py` | #783 merges before B2. A1 edits `_part1.py` and the reason baseline too: keep both edits on those files (the code list and the manifest rows are ledgers). A1 rebases on #783 if it merges first. |
| COLUMN-SHAPE-RULE E0b-1 to E0b-3 | `E:transforms/bucket_perturb.py`, `E:execution/native/_bucket_perturb_ext.py`, `E:execution/out_of_core/_bucket_native.py`, `E:contracts/format_error_reasons.py` | Lane B starts after E0b-3 merges. Lane A overlaps E0b in three more places, and one is logic, not keep-both. (1) `E:execution/native/_chunked_row_errors.py` and the reason leaf: E0b-3 moves the date reasons into the leaf and keys the lookup by strategy, A3 adds two keys, so A3 comes after E0b-3. (2) `E:execution/_unified_slice_admission.py`: A6 and E0b-2 both edit it. (3) `E:execution/physical/_shadow_operators.py`: A6 and E0b-3 both edit it. A6 comes after E0b-3. |
| COLUMN-SHAPE-RULE C1a, C1b | CLI repin | C1b's repin should carry this row if lane A is done first. See OQ-3. |

If #783 is still open when B2 starts, the Tech lead may build B2 on main and let #783 rebase, as COLUMN-SHAPE-RULE OQ-2 allows.

## 9. Slices

Sizes are builder half-days, one writer per worktree. Test depth: T0 per edit, T1 impact-selected per commit, T2 on the slice head. A slice that adds a reason code, moves a registry snapshot or changes route output also runs the full suite once on its merge head against the saved main baseline (A1, A5a, A5b, A6). A5a and A5b may merge as one train with one full suite on the train head. Mutations run on the recorded head.

A1 and A2 can run beside COLUMN-SHAPE E0b. A3 and everything after it (A5a to A8), and lane B, wait for E0b-3. A6 also waits for E0b-3 because of the shared files in section 8.

| Slice | Repo | Files | Size (code, tests) | Risk | Depends on |
|---|---|---|---|---|---|
| A1. Numeric domain, generalised metadata identity, new route code | engine | `E:execution/native/_real_type_admission.py`, `_faker_deterministic_admission.py` (target type set), `E:execution/_operator_registry.py` (domain field only), `E:reasons/route/_part1.py`, `E:reasons/route/__init__.py` export, reason baseline, `changelog.d/bucket-topcode-route-reason.md`, `tests/native/test_numeric_domain.py` | 0.5 day: about 110, 220 | R2 | #790 merged, or main form after 12-03 |
| A2. Params, config declines, scalar entries (not registered) | engine | `E:execution/native/_kernels_scalar.py`, `_operator_params.py`, `_operator_config_rejections.py`, `tests/native/test_kernels_scalar.py` | 0.5 day: about 110, 200 | R2 | A1 |
| A3. Row-error records (per-operator reason text) and top_code warnings (direct step calls) | engine | `E:execution/native/_operator_step.py`, `E:execution/native/_chunked_row_errors.py`, `E:contracts/format_error_reasons.py` (two keys), `tests/native/test_bucket_topcode_diagnostics.py` | 0.5 day: about 90, 200 | R2 | A2, E0b-3 merged |
| A5a. Numeric source gate, chunk null type, register `top_code`, activate chunked for it | engine | `E:execution/_operator_registry.py` (the `top_code` row, `NUMERIC_BUCKET_STRATEGIES`), `E:execution/native/_real_type_admission.py` (`numeric_bucket_decline`, the `admission` keyword), `E:execution/native/_dispatch.py` (one line), `E:execution/native/_chunk_masking.py` (the tuple), `E:execution/native/_capabilities.py` (remove the `top_code` no-kernel exclusion if one remains), `tests/parity/native/test_bucket_topcode_native.py`, `tests/native/test_numeric_domain.py`, snapshot rows. Tests: AT-A2-4, AT-A5-1 (`top_code` cells), AT-A5-2, AT-A5-3, AT-A5-5, AT-A5-6 (source part), AT-A5-7 (`top_code`), AT-A5-9 | 0.5 day: about 45, 220 | R2 | A1, A2, A3 |
| A5b. Shared config gate, mixed-split refusal, register `bucketize`, activate chunked for it | engine | `E:execution/_operator_registry.py` (the `bucketize` row), `E:execution/native/_operator_config_rejections.py` (`config_only_rejection`), `E:execution/native/_requirements.py` and `_plan.py` (last line of each dispatcher), `E:execution/native/chunked/_mixed_route.py` (the refusal), `E:execution/native/_chunk_masking.py` (add `BucketizeParams`), `tests/parity/native/test_bucket_topcode_native.py`, `tests/native/test_native_plan_config_aware.py`, `tests/native/test_mixed_chunked.py`, snapshot rows. Tests: AT-A5-1 (`bucketize` cells), AT-A5-2, AT-A5-4, AT-A5-6 (config part and `bucketize` source part), AT-A5-7 (`bucketize`), AT-A5-8 | 0.5 day: about 50, 220 | R2 | A5a |
| A6. Activate unified (post-cast snapshot, resident round trip) | engine | `E:execution/_unified_slice_admission.py`, `_unified_slice.py`, `E:execution/physical/_shadow_bindings.py`, `_shadow_operators.py`, `_shadow_assembly.py`, parity tests | 0.5 day: about 90, 200 | R2 | A5b, E0b-3 merged |
| A7. Physical wrapper: per-node `top_code` | engine | `E:execution/physical/_shadow_full_frame.py`, `tests/physical/test_shadow_top_code.py` | 0.5 day: about 50, 120 | R2 | A6 |
| A8. Docs, CODEMAP, route contract, perf record, closeout | engine | `CODEMAP.md`, `docs/execution-backends.md`, `docs/strategies.md`, `docs/compatibility-contract.md`, `changelog.d/bucket-topcode-native.md` | 0.5 day: docs only | R1 | A7 |
| B1. Typed-date day arithmetic: extend `perturb_day_dates`, `_perturb_date` calls it | engine | `E:transforms/date_preserve.py`, `E:transforms/bucket_perturb.py`, `tests/unit/transforms/test_bucket_perturb_typed_days.py` | 0.5 day: about 70, 160 | R2 | E0b-3 merged |
| B2. Native `date32` wrapper and admission on unified, chunked and sequential | engine | `E:execution/native/_bucket_perturb_ext.py`, `E:execution/_operator_registry.py` (`bucket_perturb` domain), `E:execution/_chunked_bucket_perturb.py`, `E:execution/_sequential_native_ops.py` (not `_sequential_native.py`), `E:execution/_unified_slice_admission.py`, `tests/parity/native/test_bucket_perturb_typed_date.py` | 0.5 day: about 120, 260 | R2 | B1, #783, A1 |
| B3. Parity matrix, perf record, docs for lane B | engine | `docs/strategies.md`, `docs/execution-backends.md`, `CODEMAP.md`, `changelog.d/bucket-perturb-typed-native.md`, tests | 0.5 day: docs, 100 | R1 | B2 |
| X1. Roadmap row status | CLI | `C:docs/roadmap/groups/mask.md:24` | 0.25 day: docs only | R1 | A8, and B3 if Q1 is yes |

Total: 11 engine slices in lane A and B (A1 to A3, A5a, A5b, A6 to A8, B1 to B3) and one CLI docs slice, about 6 builder-days. A1, A2 and A3 are merged. Revision 9 left 7.25 days for lane A alone.

Order: A1, A2, then A3 (after E0b-3), A5a, A5b, A6, A7, A8. Lane B after E0b-3: B1, B2, B3. X1 last. The CLI needs no code. It gets the work through the engine pin bump, which COLUMN-SHAPE-RULE C1b already owns.

Each slice leaves main green and better. Before A5a nothing is wired, so nothing changes. After A5a, chunked runs `top_code` natively for admitted shapes and `bucketize` is as on main. After A5b, chunked runs both. After A6, unified does. Each activation slice can be reverted by removing its registry row: the derived strategy set and the kernel-eligible set shrink with it.

Engine-gap deadline is 2026-12-15. Lane A fits if #790 and E0b-3 merge by 2026-12-03.

## 10. Frozen contracts touched

- Plan digest, seed protocol, determinism golden: untouched. A test pins each (AT-A5-3).
- Route decline code enum: one new member, `route/source_type_not_numeric`, `since=UNRELEASED`. Codes are append-only. The reason baseline grows by one row. Revision 9 names the same change.
- Route evidence: no change. There is no mixed-route column, so the scalar `executed_backend` rule and the serialized evidence stay as they are.
- Operator registry snapshot tests: two new rows for lane A. The `bucket_perturb` row gains a date32 domain in lane B.
- `docs/compatibility-contract.md`: add the checklist section 9 entries per slice that touches `execution/_strategies`, `execution/native` and `execution/out_of_core` frozen paths (A2 to A7, B2).
- Byte changes: none beyond B2, B3 and B4 of S1a, already merged in the oracle. A native run that differs from the oracle is a bug in the slice, not a contract change. Any needed golden move is an owner question (OQ-4).

## 11. Recurring defects and design checks

Plan-contract classes (`catalogs/recurring-defects.md` and the vault plan contract):

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | decline details, row-error text, warnings, logs, quarantine file | fixed reason text and codes; detail is strategy, column and type name only | AT-A1-4, AT-A3-3 | write the cell value into the reason |
| 2 | Cleanup missing on an exit path | N/A: native operators open no file, socket or temp resource; the transactional sink already cleans up on a chunk-two failure | N/A: nothing new to close | AT-A5-4 (existing sink exercised) | N/A: no new cleanup code |
| 3 | State machine and concurrency | no per-chunk routing; one decision per stream, per-chunk null handling inside the operator | the admission decides once on the guaranteed schema; schema drift is refused by the existing chunk schema check | AT-A1-5, AT-A1-6, AT-A2-4 | admit without the guarantee |
| 4 | Route parity and silent fallback | unified, chunked, sequential, companion present and absent | every decline is coded in public evidence; one parity matrix across routes | AT-A5-1, AT-A6-1, AT-B3-1 | skip the absent-companion leg |
| 5 | Referential integrity | FK key columns on the three strategies | the chunk dispatcher declines FK relationship tables; sequential FK keeps the handler | AT-A5-5 | admit FK tables |
| 6 | Untrusted producer and identity | raw chunk pandas metadata and dtype from any reader | metadata identity predicate on every chunk; the oracle is the fallback | AT-A1-2, AT-A1-5, AT-A6-2 | admit a masked float |
| 7 | Check then use (TOCTOU) | admission reads the schema, later chunks may differ | the stream guarantee fixes the schema; the existing check refuses drift; the null view is taken on the chunk used | AT-A1-5, AT-A1-6, AT-A2-4 | decide the null view on the first chunk only |
| 8 | Weak tests and overclaimed evidence | parity claims, perf claims, mutations | cell-by-cell equality to the handler; perf is a recorded measurement with the head; mutations recorded on the final head | AT-A2-3, AT-A5-1, AT-A8-1 | change one label rule |
| 9 | Refactor drift and scattered literals | width, bound, reason text, preset values; the numeric admission rules | one owner each: settings classes, `EXACT_INT_BOUND`, the reason leaf, `numeric_bucket_decline`, `config_only_rejection`; AST caller sentries unchanged | AT-A2-1, AT-A5-6, AT-A5-8 | re-resolve the width in native code; call the config predicate from one dispatcher only |
| 10 | Frozen contract drift | plan digest, seed protocol, reason enum, registry snapshots, route evidence | additive code and rows only; golden files untouched | AT-A1-3, AT-A5-3 | rename the code, touch the seed tuple |

Recurring defect classes (`catalogs/recurring-defects.md`): D1 applies, the config and format strings use the existing resolvers with `fullmatch`; D2 N/A: no new persisted model; D3 applies, no `raise ... from None` inside an except block and no caught text in new surfaces; D4 N/A: no new reader of a versioned format; D5 applies, the P10 name-resolution test stays unchanged; D6 applies, kernels use the package API and the validator reads the bound from `contracts`; D7 applies, the full suite exit status is read, not the first "passed"; D8 N/A: one input class per entry point, config and chunk bytes are handled by existing entry points; D9 applies, mutations on the final head; D10 N/A: no sentry helper is allowlisted; D11 applies, no raised caps, ratchets, pins or allowlists.

## 12. Pre-mortem

Assume the row merged and a run produced wrong output or a function break.

- A gate misfired and native output differed from the oracle for one dtype. The parity matrix (AT-A5-1, AT-A6-1) runs every admitted dtype, and the allowlist keeps the set small. A dtype not in the allowlist cannot reach native.
- A later chunk carried different pandas metadata or type. The stream guarantee fixes the schema, and the existing chunk schema check refuses drift (AT-A1-5, AT-A1-6). An int64 chunk with a null prints the exact integer (AT-A2-4).
- The planner admitted a partly-null `bucketize` integer on automatic chunking and the schema changed by chunk. The planner null-count gate stays, and AT-A6-2 pins the unified decline.
- A rule was added in one caller and missed in another (the fault of review rounds 1 and 2). Each numeric decision has one function and the strategy set is derived from the registry, so there is no second place to miss. AT-A5-6 and AT-A5-8 fail if a caller goes around the function.
- A merge with #790 dropped a registry snapshot row. Each slice reruns the operator and decline snapshot tests on the post-#790 head.
- Lane B perturbed a preserved sentinel. AT-B2-4 pins it.
- Lane B changed a date by one day at a year edge. AT-B1-1 and AT-B1-2 sample year 1, year 9999, leap days and week 53.
- E0b changed `transforms/bucket_perturb.py` after B1 was built. B1 starts only after E0b-3, and rebases and reruns its mutations if not.
- A perf claim did not hold on the Dell. AT-A8-1 records the real numbers. If native is not faster than the oracle at 1,000,000 rows, the slice reports it and the row stays open.

## 13. Owner questions

All five were answered by the owner on 2026-11-29. No question is open.

| ID | Decision | Answer |
|---|---|---|
| OQ-1 | Include lane B (`bucket_perturb` on a typed `date32`) in this row? | Yes. Lane B is in. |
| OQ-2 | Accept the allowlist: `float32`, `uint64`, `decimal`, extension floats and non-identity pandas dtypes stay on the pandas path, named by code on the run card. | Yes. Allowlist `int8` to `int64`, `uint8` to `uint32`, `float64`. The widening goes to the V2-LOG. |
| OQ-3 | Should the CLI repin (COLUMN-SHAPE-RULE C1b) wait for lane A? | No. The repin does not wait. A later repin carries this row. |
| OQ-4 | If a native parity test finds the oracle itself is wrong on some input, fix the oracle as a named byte change or decline that shape? | Decline by code, and log the oracle fix in the V2-LOG. Any byte change stays an owner call. |
| OQ-5 | Two revision 9 gates stay: ordinary nullable-integer `top_code` stays full frame on automatic chunking, and null-bearing `bucketize` stays full frame. | Keep for V1. |

## 14. V2-LOG

- Masked pandas integer dtypes (`Int64` and the like) and extension floats: declined by code today. Widening needs their own metadata-identity proof.
- Oracle fixes found by parity tests (OQ-4): none yet. Each one is logged here as a named byte change.
- Sparse NaN labels for extension floats (`Float64`, `double[pyarrow]`). S1k built the code, the route does not use it.
- `float32`, `uint64`, narrow `decimal` `bucketize`, declared integer `bucketize` output: stay on the oracle.
- Out-of-core and sequential native operators for `bucketize` and `top_code`: need their own row-error work.
- Reason leaf consolidation for bucket_perturb and date_shift literals (revision 9 S1d). It edits date_shift files owned by DATE-SHIFT-TYPED.
- Job-level aggregation of chunk-local `top_code` warning counts.
- `bucket_perturb` on a timestamp or zoned timestamp source.
- Broader conditional routing and any reorganization of per-strategy dispatch.
- Pin the float-width label control for the value 20 at width 2.5 per format: lower `20.0`, range `20.0-22.5`, midpoint `21.25`.
- Rust kernels for lane A: the I/O floor makes them a poor trade.
- Fold the per-strategy branches of the two config dispatchers (`_config_gate_rejection` and `_plan._config_rejection`) into the `config_only_rejection` table where a predicate needs the provider config alone. Found while writing revision 12: `_plan._config_rejection` has no `text_mask` branch and `_config_gate_rejection` has one, so check whether the query and the compiler disagree on a `text_mask` column with `ner` set. Not changed in this row.
