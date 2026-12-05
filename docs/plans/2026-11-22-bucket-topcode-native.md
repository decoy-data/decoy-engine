Status: plan (revision 10, 2026-11-29). Re-anchor of revision 9 to engine `origin/main` `a0df81d9c` (`v0.28.5-64`) and CLI `origin/main`. S1a and S1k are merged. The rest is re-cut into half-day slices on an allowlist of shapes.

Revision 1a (2026-11-29, after Dennis round 1, GO-WITH-FIXES): H1 native `top_code` on an int64 chunk with a null takes the float64 view of the whole column, as the oracle does (hostile cell added). H2 chunked has no quarantine and keeps chunk-local row indexes: AT-A5-4, AT-A3-1 and section 3 rewritten. H3 chunked reason text is per operator, keyed through the reason leaf; A3 and A6 now come after E0b-3, and the section 8 overlap claim is corrected. H4 AT-B2-4 added (`preserve_values` on `date32`); B1 extends E0b's `perturb_day_dates` and adds no third copy. M1 the metadata check reuses and generalises `metadata_shape_admits` with the `C5cIiAdmissionContext` stream guarantee; slices A4a and A4b and the mixed-route evidence change are dropped. M2 the new predicates go in `_real_type_admission.py`; test paths fixed. Also: #783 overlap, the A1 fallback on main, landing files for B2 and the A5 wiring, route parity cells per admitted family, masked ints and an all-NaN chunk, and the `_STRING_ONLY` line. Owner answers of 2026-11-29 are written in as answered (section 13).

# BUCKET-TOPCODE-NATIVE: `bucketize`, `bucket_perturb` and `top_code` run natively (roadmap row, group mask)

Owner: Cam. Author: Opus (Architect). Date: 2026-11-29. Roadmap row text (CLI `docs/roadmap/groups/mask.md:24`): "`bucketize`, `bucket_perturb` and `top_code` run natively. Owner 2026-11-22 (V1 fast path)". Depends on COLUMN-SHAPE-RULE.

Rules consulted: `/home/cam/dev-rules/00-universal.md`, `development-loop.md` (PLAN), `risk-and-exceptions.md`, `catalogs/recurring-defects.md`, `testing.md` (Test depth), `reuse-first.md`, `scope-discipline.md`, `proportionality.md`, `architecture.md`, `cross-cutting-concerns.md`, `api-and-compatibility.md`, `performance.md`, `documentation.md`, `workspace-and-vcs.md`; vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`; engine `CLAUDE.md` and `CODEMAP.md`.

Risk: R2. Two anonymisation strategies move off pandas on two routes. Output must not change for any input the oracle accepts. Plan review: Dennis, then Codex. Code gate: Codex.

Paths with prefix `E:` are in `/home/cam/vscode/decoy-engine` under `src/decoy_engine/` unless they start with `tests/`, `docs/` or `changelog.d/`. Paths with prefix `C:` are in `/home/cam/vscode/decoy`. Line numbers were read at engine `a0df81d9c`. Builders re-anchor them on the merge head.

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

### What still declines

| Strategy | Route | Today | Evidence |
|---|---|---|---|
| `top_code` | unified, chunked | no operator; the unified slice sends it to full frame pandas | `E:execution/native/_capabilities.py:281`, `E:execution/physical/_shadow_full_frame.py:119` |
| `bucketize` | unified, chunked | no operator; chunked pandas for a null-free numeric source, full frame otherwise | `E:execution/native/_capabilities.py:273` |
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
- `top_code`: `over_label` above `cap`, `under_label` below `floor` when both are set, else the integer text or the float text. No row error on typed input. An `int64` chunk with a null takes the float64 view of the whole column before compare and print, because the oracle's `to_pandas` widens that chunk to float64 (H1). A chunk with no null stays exact. One `top_code_generalized` warning per chunk or frame with `over_count` and `under_count`.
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
- Chunked (H2): there is no quarantine channel. A row error stops the run at the first chunk that has one, under every policy, and nothing publishes. `row_index` is chunk-local; the oracle never adds the chunk offset (`E:execution/native/_chunked_row_errors.py:9-11`). Because the run stops at the first erroring chunk, nothing accumulates across chunks.

### Routes

- Unified slice (`E:execution/_unified_slice_admission.py:159` admitted formats `parquet`, `csv`, `fixed_width`): activated in A6 and B2.
- Chunked, explicit and automatic: activated in A5. The planner keeps its two gates: `bucketize` needs a null-free numeric source (`E:execution/_planner.py:508`), ordinary nullable-integer `top_code` stays full frame.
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
- Output Arrow types: `string` for both numeric strategies, `date32` for a typed bucket_perturb column. Degenerate chunks: empty and all-null columns give `null`, as the oracle does.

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
| `int64` chunk with a null, value below -2**53, no floor, explicit chunked | native equals the oracle's float64 view | AT-A2-4 |
| All-NaN `float64` chunk (NaN values, null_count 0) | typed and labelled as the oracle does | AT-A5-1 |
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
| AT-A2-4 | hostile cell: `int64` chunk `[None, -2**53-1, 5]`, no floor, explicit chunked, output equals the oracle (`-9007199254740992`); a null-free int64 chunk with `-2**53-1` keeps the exact text on both routes; a cap compare at `2**53+1` against cap `2**53` agrees with the oracle | print from the exact int64 source |
| AT-A3-1 | exit positions become records with the exact text `value is out of range under bucketize`, the column, and the chunk-local `row_index` on chunked (the frame index on unified); the cell is null. `top_code` records carry its own text. Both come from the reason leaf keyed by strategy | add the chunk offset; fall back to the date_shift text |
| AT-A3-2 | `top_code` warning counts equal `top_code_warning` for the same frame and chunk; NaN is not counted over | count a NaN as over |
| AT-A3-3 | records, warnings and exception text carry no value | write the value into the reason |
| AT-A5-1 | chunked parity, one route cell per admitted family (`int8`, `int16`, `int32`, `int64`, `uint8`, `uint16`, `uint32`, `float64`): `bucketize` (null-free ints, float64 with NaN) and `top_code` (ints, float64, `hipaa_age`) over chunk sizes 1, 3, 1000; a masked-integer source (`Int64`) declines by code with output equal; an all-NaN `float64` chunk (null_count 0) types as the oracle does; table equal to the oracle, schema included; empty and all-null chunk types equal | change the odd-width midpoint |
| AT-A5-2 | executed backend is `arrow_python`; the registry rows name no kernel | label the backend `rust_companion` |
| AT-A5-3 | seeds: same seed gives the same bytes on native and oracle; the existing determinism golden file is untouched | touch the seed tuple |
| AT-A5-4 | row error in chunk two on chunked: the run fails under fail, quarantine and any other policy, nothing is published, and no quarantine split happens (the split is unified and full frame only) | add a quarantine route on chunked |
| AT-A5-5 | an FK key column and a table with `when:` stay on the handler | admit FK tables |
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

Hostile corpus for the numeric gates: `-2**53-1` in an int64 chunk with a null, `2**53`, `2**53 + 1`, `2**63 - 1`, `-2**63`, `inf`, `-inf`, `nan`, `-0.0`, `1e300`, `0`, empty column, all-null column, a one-row chunk. For lane B: `0001-01-01`, `9999-12-31`, `1677-09-21`, `2262-04-11`, a leap day, an ISO week 53 date.

## 6. Design

Revision 9 sections 4 and 5 stand except where this section cuts them. Builders read them with this file.

1. Shared settings and array code exist (S1k). The native entry points call them. They do not copy the width or bound rules.
2. Add `native_bucketize` and `native_top_code` to `E:execution/native/_kernels_scalar.py` beside `native_truncate`. Params come from `E:execution/native/_operator_params.py`. Config declines go in `E:execution/native/_operator_config_rejections.py`, so `E:execution/native/_requirements.py` does not grow.
3. Add the numeric domain to the operator registry through the existing `ResidentTypeDomain` that PR #790 adds, and the new route code `SOURCE_TYPE_NOT_NUMERIC` beside `SOURCE_TYPE_NOT_STRING` in `E:reasons/route/_part1.py`. If #790 is not merged by 2026-12-03, A1 uses the form main has today: the `unified_resident_types` frozenset on the registry row (`E:execution/_operator_registry.py:77`), with the numeric set in it. #790 then rebases onto that form. A1 adds no parallel helper.
4. Pandas metadata identity reuses the Faker mechanism. `E:execution/native/_faker_deterministic_admission.py` already holds `C5cIiAdmissionContext` (the chunk stream guarantee: a fixed, metadata-inclusive schema), `metadata_shape_admits` (a closed strict-JSON allowlist over `PLAIN_PAIRS`) and the coded decline. A1 generalises `metadata_shape_admits` to take the target type set (default stays the Faker set, so Faker is unchanged). The numeric predicate in `E:execution/native/_real_type_admission.py` calls it with the numeric set and the same context. Unified passes the resident table schema as the context. No stream guarantee means decline `chunk_schema_not_guaranteed`. No zero-row slice and no new metadata parser. A later chunk cannot change the Arrow type, because `native/_chunk_schema.py:84-139` refuses drift. Null presence is per chunk, which is why A2 takes the float64 view per chunk (H1).
5. There is no per-chunk routing and no change to chunk evidence. The gates decide once on the guaranteed schema. A declined column runs the oracle for the stream, as the Faker admission does today. The scalar `executed_backend` rule stays.
6. Row errors use the existing chunked format-error channel and the unified coordinator's routed diagnostics. Reason text comes from `E:contracts/format_error_reasons.py`, keyed by strategy. `format_error_records` (`E:execution/native/_chunked_row_errors.py:24-44`) gives every non-bucket_perturb column the date_shift text today. E0b-3 moves the date reasons into the leaf and keys the lookup by strategy. A3 then adds the `bucketize` and `top_code` keys. A3 is built after E0b-3. Moving the bucket_perturb and date_shift literals into that leaf (revision 9 S1d) is cut. It edits two date_shift files that PR #790 and DATE-SHIFT-TYPED own. It goes to the V2-LOG.
7. The registry rows for `bucketize` and `top_code` use `full_frame_assembly="null_on_empty"` so degenerate chunks type like the oracle. The top_code warning joins `per_node_warnings`.
8. Lane B reuses `E:transforms/bucket_perturb.py` `apply_bucket_perturb_dates` as the oracle. The day arithmetic has one owner: `perturb_day_dates` in `E:transforms/date_preserve.py`, which E0b-1 builds. B1 extends or vectorises it, and makes `_perturb_date` (`E:transforms/bucket_perturb.py:117`) call it. B1 adds no third copy. The native wrapper calls it too. The wrapper applies the `preserve_values` mask as the text wrapper does (`E:execution/native/_bucket_perturb_ext.py:225-268`). The native wrapper builds the ISO text keys with an Arrow cast, calls the index kernel for offsets, does integer-day arithmetic, and returns `date32`. It follows the structure `date_shift` gets in #790 (`shift_typed_days`). It does not call the string parse path.
9. File budgets. After #790 lands, `_dispatch.py` is 686 lines, `_chunked_entry.py` 688 and `_sequential_native.py` 700 (its MAX). Landing files: A5 wiring goes in `E:execution/native/chunked/` (for example `_core.py`); any edit to `_dispatch.py` or `_chunked_entry.py` stays a few lines or moves into that package. B2 goes in `E:execution/_sequential_native_ops.py` (572 lines, the `NativeOp` descriptor is the existing way to register a sequential op) and, if it needs a decision, `_sequential_native_decisions.py` (112). B2 does not edit `_sequential_native.py`. Builders check the line count of every touched file before and after. No file may cross its current ceiling and no ceiling, census, allowlist, baseline or pin moves. If a budget cannot be met, stop and report BLOCKED. Run `tests/sentry/test_module_size.py`, the fan-out, import-layer and registry-import sentries per slice. Keep new plumbing in the existing owners. Do not move unrelated code to buy space.

### Placement

| New file | CODEMAP place and role |
|---|---|
| none for source | The numeric predicates go in `E:execution/native/_real_type_admission.py` (283 lines; 267 after #790). The `execution/native` package is frozen at 55 modules (`tests/sentry/layout/test_package_fanout.py:36`), so no module is added there. The generalised `metadata_shape_admits` stays in `_faker_deterministic_admission.py` (312 lines). |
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
| Type domain and policy decline | `ResidentTypeDomain.admits`, `policy_decline` from #790 (the `unified_resident_types` frozenset on main until then) | a parallel helper |
| Metadata identity and stream guarantee | `C5cIiAdmissionContext`, `metadata_shape_admits` and the coded decline in `E:execution/native/_faker_deterministic_admission.py`, generalised by a target type set | a zero-row slice check, a second metadata parser, per-chunk mixed routing |
| Index kernel for offsets (lane B) | `derive_index_batch`, as `bucket_perturb` uses it | a Python derive loop |
| Typed date day arithmetic (lane B) | `perturb_day_dates` (E0b-1), extended; the structure of `shift_typed_days` (#790) | a third day-arithmetic function, the pandas Timestamp path |
| Pandas metadata read | `E:internal/pandas_compat.py::table_to_pandas_exact_ints` path | hand parsing of pandas metadata |

## 8. Overlap with open engine PRs and COLUMN-SHAPE-RULE

Open PRs checked on 2026-11-29: #790 (DATE-SHIFT-TYPED S1, open since 2026-11-24), #783 (WHEN-READS-SOURCE S2), #849 (a DATE-SHIFT-TYPED follow-up: sentry and source-read files only), #808 (CODE-SET-NATIVE, no shared file with this row).

| Owner | Shared files with this row | Order |
|---|---|---|
| #790 | `E:execution/_operator_registry.py`, `E:execution/native/_real_type_admission.py`, `_operator_config_rejections.py`, `_operator_params.py`, `_operator_step.py`, `_plan.py`, `_requirements.py`, `_dispatch.py`, `_chunked_entry.py`, `E:execution/physical/_shadow_bindings.py`, `_shadow_operators.py`, `_shadow_assembly.py`, `E:execution/_unified_slice_admission.py`, `E:reasons/route/_part1.py`, `E:execution/_chunked_bucket_perturb.py`, `E:execution/_sequential_native.py` | #790 merges first. A1 to A8 and B2 branch from main after it. |
| #783 | `E:execution/_chunked_bucket_perturb.py`, `E:execution/_strategies/_date_shift.py`, `E:reasons/route/_part1.py` (retires `WHEN_READS_MASKED_COLUMN`), `scripts/release/reason_manifest_policy.py`, `E:reasons/_registry.py`, `docs/reasons.md`, `tests/native/test_obs2_decline_records.py` | #783 merges before B2. A1 edits `_part1.py` and the reason baseline too: keep both edits on those files (the code list and the manifest rows are ledgers). A1 rebases on #783 if it merges first. |
| COLUMN-SHAPE-RULE E0b-1 to E0b-3 | `E:transforms/bucket_perturb.py`, `E:execution/native/_bucket_perturb_ext.py`, `E:execution/out_of_core/_bucket_native.py`, `E:contracts/format_error_reasons.py` | Lane B starts after E0b-3 merges. Lane A overlaps E0b in three more places, and one is logic, not keep-both. (1) `E:execution/native/_chunked_row_errors.py` and the reason leaf: E0b-3 moves the date reasons into the leaf and keys the lookup by strategy, A3 adds two keys, so A3 comes after E0b-3. (2) `E:execution/_unified_slice_admission.py`: A6 and E0b-2 both edit it. (3) `E:execution/physical/_shadow_operators.py`: A6 and E0b-3 both edit it. A6 comes after E0b-3. |
| COLUMN-SHAPE-RULE C1a, C1b | CLI repin | C1b's repin should carry this row if lane A is done first. See OQ-3. |

If #790 or #783 is still open on 2026-12-03, the Tech lead may build A1 on main and let the later PR rebase, as COLUMN-SHAPE-RULE OQ-2 allows. On main A1 uses the `unified_resident_types` frozenset form (section 6 item 3), and #790 rebases onto it. The shared registry and admission files conflict by line, not by logic.

Both `docs/compatibility-contract.md` entries (S1a's and #790's) stay on whichever lands second.

## 9. Slices

Sizes are builder half-days, one writer per worktree. Test depth: T0 per edit, T1 impact-selected per commit, T2 on the slice head. A slice that adds a reason code, moves a registry snapshot or changes route output also runs the full suite once on its merge head against the saved main baseline (A1, A5, A6). Mutations run on the recorded head.

A1 and A2 can run beside COLUMN-SHAPE E0b. A3 and everything after it (A5 to A8), and lane B, wait for E0b-3. A6 also waits for E0b-3 because of the shared files in section 8.

| Slice | Repo | Files | Size (code, tests) | Risk | Depends on |
|---|---|---|---|---|---|
| A1. Numeric domain, generalised metadata identity, new route code | engine | `E:execution/native/_real_type_admission.py`, `_faker_deterministic_admission.py` (target type set), `E:execution/_operator_registry.py` (domain field only), `E:reasons/route/_part1.py`, `E:reasons/route/__init__.py` export, reason baseline, `changelog.d/bucket-topcode-route-reason.md`, `tests/native/test_numeric_domain.py` | 0.5 day: about 110, 220 | R2 | #790 merged, or main form after 12-03 |
| A2. Params, config declines, scalar entries (not registered) | engine | `E:execution/native/_kernels_scalar.py`, `_operator_params.py`, `_operator_config_rejections.py`, `tests/native/test_kernels_scalar.py` | 0.5 day: about 110, 200 | R2 | A1 |
| A3. Row-error records (per-operator reason text) and top_code warnings (direct step calls) | engine | `E:execution/native/_operator_step.py`, `E:execution/native/_chunked_row_errors.py`, `E:contracts/format_error_reasons.py` (two keys), `tests/native/test_bucket_topcode_diagnostics.py` | 0.5 day: about 90, 200 | R2 | A2, E0b-3 merged |
| A5. Register both operators and activate chunked | engine | `E:execution/_operator_registry.py` (two rows), `E:execution/native/_capabilities.py` (remove the no-kernel exclusion), `_plan.py`, wiring in `E:execution/native/chunked/` (a few lines at most in `_dispatch.py` and `_chunked_entry.py`), `tests/parity/native/test_bucket_topcode_native.py`, snapshot rows | 0.5 day: about 80, 280 | R2 | A1, A2, A3 |
| A6. Activate unified (post-cast snapshot, resident round trip) | engine | `E:execution/_unified_slice_admission.py`, `_unified_slice.py`, `E:execution/physical/_shadow_bindings.py`, `_shadow_operators.py`, `_shadow_assembly.py`, parity tests | 0.5 day: about 90, 200 | R2 | A5, E0b-3 merged |
| A7. Physical wrapper: per-node `top_code` | engine | `E:execution/physical/_shadow_full_frame.py`, `tests/physical/test_shadow_top_code.py` | 0.5 day: about 50, 120 | R2 | A6 |
| A8. Docs, CODEMAP, route contract, perf record, closeout | engine | `CODEMAP.md`, `docs/execution-backends.md`, `docs/strategies.md`, `docs/compatibility-contract.md`, `changelog.d/bucket-topcode-native.md` | 0.5 day: docs only | R1 | A7 |
| B1. Typed-date day arithmetic: extend `perturb_day_dates`, `_perturb_date` calls it | engine | `E:transforms/date_preserve.py`, `E:transforms/bucket_perturb.py`, `tests/unit/transforms/test_bucket_perturb_typed_days.py` | 0.5 day: about 70, 160 | R2 | E0b-3 merged |
| B2. Native `date32` wrapper and admission on unified, chunked and sequential | engine | `E:execution/native/_bucket_perturb_ext.py`, `E:execution/_operator_registry.py` (`bucket_perturb` domain), `E:execution/_chunked_bucket_perturb.py`, `E:execution/_sequential_native_ops.py` (not `_sequential_native.py`), `E:execution/_unified_slice_admission.py`, `tests/parity/native/test_bucket_perturb_typed_date.py` | 0.5 day: about 120, 260 | R2 | B1, #783, A1 |
| B3. Parity matrix, perf record, docs for lane B | engine | `docs/strategies.md`, `docs/execution-backends.md`, `CODEMAP.md`, `changelog.d/bucket-perturb-typed-native.md`, tests | 0.5 day: docs, 100 | R1 | B2 |
| X1. Roadmap row status | CLI | `C:docs/roadmap/groups/mask.md:24` | 0.25 day: docs only | R1 | A8, and B3 if Q1 is yes |

Total: 10 engine slices in lane A and B (A1 to A3, A5 to A8, B1 to B3) and one CLI docs slice, about 5.5 builder-days. Revision 9 left 7.25 days for lane A alone.

Order: A1, A2, then A3 (after E0b-3), A5, A6, A7, A8. Lane B after E0b-3: B1, B2, B3. X1 last. The CLI needs no code. It gets the work through the engine pin bump, which COLUMN-SHAPE-RULE C1b already owns.

Each slice leaves main green and better. Before A5 nothing is wired, so nothing changes. After A5, chunked runs native for admitted shapes. After A6, unified does. Each activation slice can be reverted by removing the registry rows.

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
| 9 | Refactor drift and scattered literals | width, bound, reason text, preset values | one owner each: settings classes, `EXACT_INT_BOUND`, the reason leaf; AST caller sentries unchanged | AT-A2-1 | re-resolve the width in native code |
| 10 | Frozen contract drift | plan digest, seed protocol, reason enum, registry snapshots, route evidence | additive code and rows only; golden files untouched | AT-A1-3, AT-A5-3 | rename the code, touch the seed tuple |

Recurring defect classes (`catalogs/recurring-defects.md`): D1 applies, the config and format strings use the existing resolvers with `fullmatch`; D2 N/A: no new persisted model; D3 applies, no `raise ... from None` inside an except block and no caught text in new surfaces; D4 N/A: no new reader of a versioned format; D5 applies, the P10 name-resolution test stays unchanged; D6 applies, kernels use the package API and the validator reads the bound from `contracts`; D7 applies, the full suite exit status is read, not the first "passed"; D8 N/A: one input class per entry point, config and chunk bytes are handled by existing entry points; D9 applies, mutations on the final head; D10 N/A: no sentry helper is allowlisted; D11 applies, no raised caps, ratchets, pins or allowlists.

## 12. Pre-mortem

Assume the row merged and a run produced wrong output or a function break.

- A gate misfired and native output differed from the oracle for one dtype. The parity matrix (AT-A5-1, AT-A6-1) runs every admitted dtype, and the allowlist keeps the set small. A dtype not in the allowlist cannot reach native.
- A later chunk carried different pandas metadata or type. The stream guarantee fixes the schema, and the existing chunk schema check refuses drift (AT-A1-5, AT-A1-6). An int64 chunk with a null prints from the float64 view (AT-A2-4).
- The planner admitted a partly-null `bucketize` integer on automatic chunking and the schema changed by chunk. The planner null-count gate stays, and AT-A6-2 pins the unified decline.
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
