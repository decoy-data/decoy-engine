Status: plan

# TYPE-ROUNDTRIP S2: `redact` with a non-string literal writes the literal's type

Owner: Cam. Author: Opus (planner). Date: 2026-12-03. Row: TYPE-ROUNDTRIP (group mask, 1.0). Slice: S2 of S0 to S3. Risk: R2 (output types of non-string `redact` change on the pandas routes and a chunked job that failed now succeeds; no key, seed, vault, plan hash, reason code or route change). Plan review: Dennis (up to 2 rounds), then Codex. Code gate: Codex and Dennis.

Revision: rev 3 (2026-12-03). Rev 1 and rev 2 recorded a `Given` in the S1 store and left the frame as it was. Codex round 2 (NO-GO) showed that later readers of the frame (`group_key`, `derived`) then compute from `0.0` while the output publishes `0`. Rev 3 fixes the type at the source: the handler writes the frame column with a pandas dtype that keeps the literal's type, and the existing frame path publishes it. `Given` is not used (section 11).

Parent plans: the row plan TYPE-ROUNDTRIP rev 6 (dev-loop state `plans/TYPE-ROUNDTRIP.md`, Codex delta GO on rev 6), item G2 and acceptance tests AT-12 to AT-17 and AT-21; and the S1 slice plan `docs/plans/2026-12-03-type-roundtrip-s1.md` (engine PR #942, Codex GO, branch `feat/type-roundtrip-s1`). This file is the S2 slice. Where it differs from rev 6, this file wins for S2 (section 11).

Rules consulted: `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `profiles/local-operations.md`, `bugfix.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `proportionality.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `architecture.md` (placement and fan-out), `workspace-and-vcs.md` (commit messages).

Anchors: a path with no prefix is under `src/decoy_engine/` in decoy-engine. Line numbers were read at the S1 head `7c9eca4be` (`feat/type-roundtrip-s1`, 2026-12-03) in the worktree `wt-plan-type-rt-s2`. If S1 has merged when S2 starts, the slice base is `origin/main` after that merge; if not, it is the S1 head (section 9, Q1). Builders re-measure line numbers at their slice base.

Builders and testers: read `/home/cam/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md` first and fill its section 5 done-state list in the report. Never run pytest or Python on the devbox (.55); every test runs on a node through `vm-run`. Commits: Conventional Commits subject, 72 characters max, short, final line `cam`. Lint own edits (`ruff check`, `ruff format --check`, `mypy`) on a node before each commit.

## 1. Frame

`RedactHandler.run` (`execution/_strategies/_redact.py:55-72`) builds the masked column in Arrow and then writes it to the pandas frame as a Python list:

```python
masked = redact_array(pa.array(col, from_pandas=True), redact_with=redact_with)
df[column] = masked.to_pylist()
```

For a non-string literal the kernel takes its reference path (`kernel/_scalar.py:69-83`), so `masked` already holds the right type: `[0, None]` is `int64`, `[1.5, None]` is `double`, `[True, None]` is `bool`. The loss is at the frame write. pandas turns `[0, None]` into `float64`, so:

- every later reader of the frame sees `0.0`: `group_key` hashes `str(0.0)` = `"0.0"` (`transforms/group_key.py:176`), and a `derived` `concat(c, "!")` gives `"0.0!"` (`expressions/_lark_parser.py:476`);
- the assembler re-infers `double` from the frame, so the output type depends on whether the column holds a null;
- on the chunked oracle leg each chunk is typed on its own, so chunks with and without a null disagree and the job fails with `chunked_schema_mismatch`. An all-null chunk (`[None, None]`, `object`) is typed `null`.

The S0 matrix (`tests/sentry/baselines/type-roundtrip-drift.json`) records 46 `redact[0]` drift rows today:

| Route | Rows | Observed today | Expected |
|---|---|---|---|
| full | 23 (every source type with a null; `c_f32` and `c_f64` also with no null, since their cells hold NaN) | `double` | `int64` |
| chunked | 19 | `chunks:int64\|double` | `int64` |
| chunked | 2 (`c_f32`, `c_f64` with no null: NaN in the first chunk only) | `chunks:double\|int64` | `int64` |
| chunked | 2 (`c_f32`, `c_f64` with a null: a missing cell in both chunks) | `double` | `int64` |

`redact[1.5]`, `redact[True]` and `redact['X']` have no drift rows in the matrix (no all-null chunk shape there), but their all-null chunks are typed `null` today (R1).

The engine already holds nullable integers in the frame. `to_pandas_fk_safe` and `lossless_int_columns` (`execution/_fk_keys.py:350-386`, `396-450`) ingest FK keys, source anchors, `top_code` columns, `group_key` `group_by` siblings, declared integers and `when:`-read integer columns as pandas `Int64` (row PARQUET-CHUNKED-NULLABLE-INT and its siblings). `bucketize` writes `Int64` to the frame (`_strategies/_bucketize.py:83`), and `top_code` cites the same normalization for chunk-invariant `str` (`_strategies/_top_code.py:30-37`). The handlers that read a column with `.str` or `.where` already cast an extension dtype to `object` first (`_redact.py:69`, `_text_redact.py:135`, `_text_mask.py:188`, `_date_shift.py:184`, `nested/_handler.py:284`). `derived` treats `pd.NA` as missing (`transforms/derived.py:261-263`). So an `Int64` frame column is a shape every frame reader already meets; S2 writes the redact output in that shape.

## 2. Guarantee and non-goals

Guarantee G2 (S2). On every pandas route that runs the `redact` handler (full frame, sequential, the chunked oracle leg), an ungated, non-nested `redact` column whose `redact_with` is a plain `int` in the `int64` range, a `float` that is not NaN, or a `bool`:

- is written to the frame with a dtype that holds the literal's type: `Int64` for `int`, `float64` for `float`, `boolean` for `bool`, whatever the nulls and NaNs in the column or the chunk, including an all-null or zero-row chunk;
- leaves with one Arrow type for the whole call, `redact_output_type(redact_with)` (`int64`, `double` or `bool`), with a nullable field;
- holds the literal in every row the frame read as present, and null in every row the frame read as missing (Arrow null, float NaN), as today.

Every later reader of the frame (`group_key`, `derived`, the FK parent map, `joint_mask`) sees the published value: `0`, not `0.0`. A chunked job with such a column no longer fails with `chunked_schema_mismatch` because of it, and a chunked `group_key` on a redacted sibling gives one key per published group.

Supporting guarantees:

- G5. Errors stay coded and value-free. S2 adds no error path.
- G6. A column S2 does not cover keeps today's frame write, unchanged.
- G7. The output-type rule for a redact literal exists once (`redact_output_type`), shared by its three sites: the handler, the out-of-core declaration (`masked_output_type`) and the chunked group-key static type (`_chunked_group_key.py:184`).

Non-goals (follow-ups in section 10):

- N1. A `when:`-gated `redact` keeps today's write. Its rows are stitched into the full column by `stitch_rows` (`work_order/commits.py:33-34`, `iloc` assignment), and an `Int64` array with a missing value written into a NumPy `int64` or `float64` target changes the target dtype in a way that depends on the pandas version.
- N2. A nested call (`ctx.nested_outer_column` set) keeps today's write.
- N3. String `redact` is unchanged, including today's `null` output type for a whole-frame all-null column (ROUTE-OUTPUT-CONTRACT, already documented).
- N4. Literals outside G2 keep today's write: an `int` outside the `int64` range, NaN, `None`, a list or dict, a NumPy scalar, and any other Python type a config can carry.
- N5. The kernel's list fallback (`_redact.py:68-71`, a mixed `object` column Arrow cannot read) is unchanged.
- N6. The chunked source-type gate is unchanged: a non-string `redact` on an int-with-nulls, decimal or binary source still keeps its table on the full frame (`chunked/_source_dtype_gate.py:37,69-70`).
- N7. The chunked output-schema rule (`native/_chunked_schema_rule.py`) is unchanged; it does not pin non-string `redact`.
- N8. The out-of-core route is unchanged in bytes. It already types redact from Arrow; S2 only moves its type rule into the shared function.
- N9. Native routes are unchanged: a non-string `redact_with` is not native-admissible (`native/_requirements.py:503`), so the native mirrors of oracle ingest (`native/_when_mask.py:61`, `native/_faker_null_mask.py:44`, `native/_group_key_kernel.py:173-175`) never see a redacted column.
- N10. The kernel `redact_array`, its frozen reference, the S1 store and the S1 assembler are unchanged.

## 3. Behavior and failure modes

### 3.1 Behavior after S2

| Input | Today | After S2 |
|---|---|---|
| `redact_with: 0` on any source with a null (or NaN), full frame or sequential | frame `float64`, output `double` | frame `Int64`, output `int64`, `0` and nulls in place |
| `redact_with: 0` on a null-free, NaN-free source | frame `int64`, output `int64` | frame `Int64`, output `int64` |
| `redact_with: 0`, chunked oracle leg, chunks differ in nulls | `run_mask_chunked`: chunk types disagree; auto-chunk: `chunked_schema_mismatch` | every chunk `int64`; the job succeeds |
| `redact_with: 0`, a chunk that is all null or has zero rows | `null` or `int64` by chunk | `int64` |
| `redact_with: 1.5` | `double` (all-null chunk: `null`) | `double` |
| `redact_with: true` | `bool` (all-null chunk: `null`) | `bool` |
| `redact_with: 2**53 + 1`, `2**63 - 1` | `double` (rounded) with a null; `int64` without | `int64`, exact |
| `redact_with: 2**63`, NaN, `None`, a list | today's output | unchanged (N4) |
| `group_key(group_by=c)` after `c` redacted with `0` | key of `"0.0"` in a chunk or table with a null, of `"0"` without | key of `"0"` everywhere |
| `derived` `concat(c, "!")` after `c` redacted with `0` | `"0.0!"` with a null in the column | `"0!"` |
| string `redact_with` | `string` (all-null full frame: `null`) | unchanged (N3) |
| `redact` with `when:` | today's write | unchanged (N1) |
| `redact` on an int-with-nulls source, auto-chunk | full frame by the source-type gate, `double` | full frame (N6), now `int64` |
| out-of-core `redact` | literal-typed per batch, `null` for an all-null batch | unchanged (N8) |
| every other strategy | S1 behavior | unchanged |

### 3.2 Failure modes and their guards

Numbers follow S1's list where the failure is the same class; new ones are R-numbered.

| # | Failure mode | Class | Guard |
|---|---|---|---|
| F3 | A gated call writes an `Int64` subset that `stitch_rows` merges into a NumPy target with a pandas-version-dependent dtype | function break | the typed write runs only when `ctx.gate_positions` is None, through the same context rule `record_gather` uses (`exact_outputs.py:169-179`, factored into `writes_whole_column`); AT-17b |
| F3b | A nested call writes a typed array into a leaf frame the nested handler rebuilds | function break | the typed write runs only when `ctx.nested_outer_column` is empty (same helper); AT-8r |
| F4 | REMAP runs the parent's `redact` on an orphan-keys frame inside the FK child's node (`_strategies/_orphan.py:136-152`) and now reads `Int64` parent values | function break or wrong key | REMAP calls are ungated and top-level, so they take the typed write; the child key column is an FK key and already ingests as `Int64` (`_fk_keys.py:350-386`), so the replacement values now have the child's own frame dtype; AT-8r REMAP cells assert values equal by value to today's and pin the output type |
| F7e | A later reader (`group_key`, `derived`, the FK parent map) reads a frame value whose string or type differs from the published one | data loss (inconsistent row), route difference | the frame column is the typed `masked`; the published column is built from that same frame column (`_source_types.py:249-250`, `from_pandas`), so the reader and the output see one value of one type; AT-26, AT-27, AT-28, AT-21 |
| F7c | A non-nullable source field meets a redacted column with nulls (a NaN cell in a required `double` reads as null) | function break (schema contradicts array) | the column is a frame column, so `from_pandas` builds a nullable field, as for every masked column today; AT-15 |
| F8 | The output's pandas metadata names `float64` or `object` for an `int64` or `bool` column, and `to_pandas` on read-back gives the wrong dtype or fails | function break | the frame dtype is `Int64` or `boolean`, so `built.schema.metadata` (`_source_types.py:243,264-270`) names that dtype and `attach_output_metadata` (`safe_output/_file_metadata.py:304-330`) carries it; read-back gives `Int64` or `boolean`; AT-10r |
| F7b | The redacted column carries source field metadata | leak (in-memory result) | unchanged: a frame column is rebuilt with no field metadata (`_file_metadata.py:324-325`); AT-18r (guard) |
| F10 | The literal type is wrong for an odd literal (`True` typed `int64`, `None`, NaN, a list, an int of 2**63 or more) | function break | `redact_keeps_type` admits only `type(v) in (int, float, bool)` whose `redact_output_type` is `int64`, `double` or `bool`, after the int range check; AT-12 |
| F10b | The handler's type, the out-of-core declared type and the chunked group-key static type drift apart | route difference | one function `redact_output_type`, called by the handler, by `out_of_core/_mask.py:244-247` and by `_chunked_group_key.py:184`; AT-12 parity cell |
| F11 | The chunked native leg and the oracle leg disagree on a redact column's type | route difference | a non-string `redact_with` is not native-admissible, so only the oracle leg runs it; AT-13 asserts `native_admitted is False` |
| R1 | An all-null or zero-row chunk gives a `null`-typed `masked`, so chunk types still disagree | function break (chunked) | the handler casts `masked` to `redact_output_type(...)` before the frame write (checked cast; `null` casts to any type), and an `Int64`, `boolean` or `float64` column keeps its type at zero rows and all missing; AT-16 |
| R7 | The frame write aligns on the index instead of position, so rows move when the frame index is not `0..n` | data loss | the write assigns the array (`.array` of the converted column, or a NumPy array), never a Series with its own index; AT-15(d) |
| R8 | A later node writes a non-integer value into the redacted `Int64` column (a `joint_mask` that also covers `c`, or a later gated write) and pandas raises `TypeError` | function break | the frame state is the one `lossless_int_columns` already gives FK keys, declared integers and `group_by` siblings (`_fk_keys.py:323-332` records the same `0.5`-into-`Int64` limit), so S2 adds no new frame shape. Section 9, Q6: the builder enumerates at the slice base the config shapes that let a later node write a column that has its own `redact` entry, and AT-29 pins each reachable shape |
| R9 | `derived` builds its row context with `itertuples` (`_strategies/_derived.py:96-104`); over an `Int64` or `boolean` column the present cells arrive as NumPy `int64` or `bool_` scalars, and the expression evaluator mishandles them: `bounds.max` does not clip, `slice` refuses the index (`derived_evaluation_failed`), `c + c` on `bool_` stays a bool | data loss, function break | one boundary: `_row_cells` in `_derived.py` converts each present NumPy integer or boolean cell to its Python scalar (`.item()`) as the row context is built; missing cells (`pd.NA`, `None`, NaN) pass through unchanged, so `null_propagation` (`transforms/derived.py:192-208`, `261-263`) sees what it sees today. The evaluator is not changed. No other evaluator entry builds a row context from the post-mask frame (section 4.5); AT-30 |
| R6 | A hand-built test context lacks `gate_positions` or `nested_outer_column` | function break (tests) | `writes_whole_column` reads both with `getattr` defaults, as `record_gather` does; existing redact unit tests stay unedited |
| F12 | Values in an error | leak | no new error path. The cast cannot fail for one literal plus nulls; if it did, it would be a programming error whose text holds only the literal (config) and the types |

## 4. Design

### 4.1 Established solutions

The row plan ran the external search on 2026-12-02 (rev 6, section 4.1): Arrow's pandas integration page (https://arrow.apache.org/docs/python/pandas.html: an integer column with a null becomes `float64` under the default conversion; `types_mapper` maps an Arrow type to a pandas extension dtype), the pandas nullable data types guide (https://pandas.pydata.org/docs/user_guide/integer_na.html, https://pandas.pydata.org/docs/user_guide/boolean.html), and the PyArrow guide (https://pandas.pydata.org/docs/user_guide/pyarrow.html). The established pattern for "an integer column with nulls in pandas" is the nullable `Int64` dtype, and for Arrow-to-pandas it is `Array.to_pandas(types_mapper=...)`. The engine already uses both for ingest (`_fk_keys.py`, `_exact_fk_types_mapper`). S2 reuses them for one more writer.

Rejected:

- Rev 1 and rev 2: a `Given` in the S1 store, with the frame left `float64`. The output was right, but later frame readers computed from `0.0` (Codex round 2, V1-1 and V1-2).
- A reader-side fix (normalize `0.0` to `0` in `group_key` and `derived`): one patch per reader, and the next reader repeats the bug.
- A pin in the chunked output-schema rule: fixes only the chunked leg and is a second copy of the type rule (N7).

Custom code left: two small functions and a four-line frame write in `_redact.py`, and one context helper factored out of `record_gather`.

### 4.2 Design notes

- Fix at the source. The frame is the one place every later reader and the assembler read from. Writing it with the right dtype fixes all of them at once.
- One place per fact. The literal's output type is `redact_output_type` (G7). Whether a literal is covered is `redact_keeps_type`. Whether a call writes the whole column is `writes_whole_column` (shared with `record_gather`). The Arrow-to-pandas dtype map for the redact write is one module constant.
- Reuse first. The array written is `masked`, the array the handler already builds. The frame dtypes are the ones ingest already uses.
- No store change. The S1 assembler already publishes a frame column through `from_pandas`, which maps `Int64` to `int64`, `boolean` to `bool` and `float64` to `double`, at any null count and at zero rows. No `Given` is needed (section 9, Q2).

### 4.3 Handler and the shared type rule (`execution/_strategies/_redact.py`)

New, beside `redact_with_is_string`:

- `redact_output_type(redact_with) -> pa.DataType`: today's out-of-core rule moved here unchanged, `pa.array([redact_with], from_pandas=True).type`. Two callers replace their inline copies with it: `out_of_core/_mask.py:244-247` (`masked_output_type`) and `execution/_chunked_group_key.py:184` (the `redact` branch of the static output-type resolver that `group_by_effective_type` reads, line 213). Each "mirrors" comment goes away. Exported through `execution/_strategies/__init__.py`, as `truncate_params` is.
- `redact_keeps_type(redact_with) -> bool`: true only when `type(redact_with) in (int, float, bool)`; for `int` (not `bool`), `-2**63 <= redact_with < 2**63`; and `redact_output_type(redact_with)` is `int64`, `double` or `bool`. The int range is checked before the inference, so an int above 2**64 never reaches it. NaN gives `null` and fails the type check.
- `_FRAME_DTYPES = {pa.int64(): pd.Int64Dtype(), pa.bool_(): pd.BooleanDtype()}`: the `types_mapper` for the write. `double` is not mapped, so it converts to NumPy `float64` with NaN, as today.

`RedactHandler.run`, in an `else:` block of the existing `try`/`except pa.ArrowException`, so an error from the cast or the conversion is never caught and turned into the list fallback:

```python
if redact_keeps_type(redact_with) and writes_whole_column(ctx):
    typed = masked.cast(redact_output_type(redact_with))
    df[column] = typed.to_pandas(types_mapper=_FRAME_DTYPES.get).array
else:
    df[column] = masked.to_pylist()
```

The `try` block then only builds `masked`. The assignment is positional (R7): `.array` drops the converted Series' own `RangeIndex`. The cast is checked (`safe=True`, the default); for a non-empty array it is a no-op, and it types an all-null or zero-row `null` array (R1). A one-line comment says why: a Python list loses the integer type when the column holds a null, and every later reader reads this frame.

`writes_whole_column(ctx) -> bool` moves the two context checks out of `record_gather` (`exact_outputs.py:174-178`) into `execution/work_order/exact_outputs.py`: true when `gate_positions` is None and `nested_outer_column` is empty. `record_gather` calls it. `_redact.py` imports it from the leaf `execution.work_order.exact_outputs`, as `_shuffle.py` imports `record_gather`.

`_row_cells(frame, refs)` in `execution/_strategies/_derived.py` replaces the bare `itertuples` at line 96: it yields one tuple per row and turns each present `np.integer` or `np.bool_` cell into its Python scalar with `.item()`. Missing cells pass through as they are, so the missing-value policy of `apply_derived` is unchanged. This is the one place a post-mask frame becomes an expression row context in the mask path (4.5). A one-line comment says why: the expression evaluator is written for Python scalars, and a nullable column yields NumPy ones. The evaluator (`expressions/`, `transforms/derived.py`) is not changed.

`redact_with_is_string`'s docstring changes: on the pandas routes a literal that `redact_keeps_type` admits now has a fixed type; the native kernels still take strings only, which is why the native requirements, the chunked schema rule and the source-type gate keep using this predicate.

### 4.4 Routes

| Route | Runs the `redact` handler | S2 change |
|---|---|---|
| full frame (`_pandas_adapter.py`) | yes | none outside the handler |
| sequential (`_sequential.py`) | yes | none outside the handler |
| chunked oracle leg (`chunked/_oracle_step.py:107-119`, `state.adapter.run` per chunk) | yes, through the pandas adapter | none; each chunk's frame is `Int64`, so each chunk is `int64` |
| physical shadow full-frame delegation | no: `redact` is not in `ADMITTED_GLOBAL_STRATEGIES` (`physical/_shadow_full_frame.py:118-120`) | none |
| chunked native, unified slice, native | no: non-string `redact_with` is declined (`redact_with_not_string`) | none |
| out-of-core (`out_of_core/_mask.py`) | no handler; `redact_array` per batch | type function moved only (N8) |

### 4.5 Frame readers of a redacted column

| Reader | What it does with an `Int64` (or `boolean`) column | Evidence |
|---|---|---|
| `group_key` sibling | `pd.isna(pd.NA)` is true; `str` of a present value is `"0"` | `transforms/group_key.py:171-176`; AT-27 |
| `derived` | `itertuples` gives NumPy `int64` or `bool_` cells and `pd.NA`; `_row_cells` turns present NumPy integer and boolean cells into Python scalars (R9); `pd.NA` stays missing under `null_propagation` | `_strategies/_derived.py:96-104`, `transforms/derived.py:192-208,261-263`; AT-26, AT-28, AT-30 |
| mask `formula` | reads only its own column (`df[column]`, `_strategies/_formula.py:57-59`); a column has one strategy (`config/_tables.py` `_column_names_unique`), so a formula column is never a redacted column | no row context from another column |
| generation `derived` | builds its row context from generated values, not from a masked frame (`generation/_synthesize_derived.py:55-58`) | not reached by `redact` |
| `when:` predicate | a vectorized pandas `eval` over the frame (`_eval_predicate`, `_when_gate.py:357`), with every `when:`-read column that a node writes swapped for its pre-mask snapshot (`when_source_frame`, `_when_gate.py:460-492`); it builds no row context, and it never reads the redacted values | `_when_gate.py:541`, contract line 1265; AT-26 |
| FK parent map | FK keys already ingest as `Int64` | `_fk_keys.py:350-386`; AT-21 |
| string strategies on the same column | cast an extension dtype to `object` first | `_redact.py:69`, `_text_redact.py:135`, `_text_mask.py:188` |
| the assembler | `from_pandas` publishes the dtype's Arrow type and pandas metadata | `_source_types.py:243,264-270`; AT-10r |

### 4.6 Placement

| New file | Directory | Layout-map line (CODEMAP "Where Things Go") | Sits beside |
|---|---|---|---|
| `test_redact_exact_output.py` | `tests/unit/execution/strategies/` (exists) | "Unit tests mirror `src/`" (`execution/_strategies/_redact.py`) | `test_shuffle_exact_output.py` |
| `test_redact_exact_routes.py` | `tests/unit/execution/strategies/` | same | `test_shuffle_exact_readers.py` |
| `test_redact_derived_reader.py` | `tests/unit/execution/strategies/` | same (`execution/_strategies/_derived.py`) | `test_redact_exact_routes.py` |

No new source module. The S1 test helper `tests/unit/execution/strategies/_shuffle_exact_support.py` is imported, not moved or renamed.

### 4.7 Choke point and guard

The redact output type has one rule (`redact_output_type`) and three sites; the AT-12 parity cell compares all three. The frame write is the one place the handler's output enters the frame; AT-1r2 (the S0 matrix), AT-27 and AT-28 turn red when it writes a Python list again. The S1 guards AT-11 and AT-24 run unedited.

## 5. Acceptance tests

Each test is written first and fails at the slice base unless marked "guard". "Mutation" is the change that must turn it red; the builder runs each once on a node and records the red result in the PR. IDs follow the row plan and S1; S2 cells that extend an S1 test carry an `r` suffix.

### 5.1 Matrix ratchet

AT-1r2 `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` (unedited) with `tests/sentry/baselines/type-roundtrip-drift.json` minus exactly the 46 `redact[0]|*` rows listed in section 1. Expected: all four matrix tests pass. Any other row S2 makes stale is reported in the PR and deleted; any new drift row is a stop. Mutation: write `masked.to_pylist()` again; the 46 cells drift and the test fails as "an unlisted drift".

### 5.2 S2 tests

| AT | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| AT-12 literal types (F10, F10b) | `redact` on a `double` column `[1.5, null, 2.5, NaN]`, full frame, with `redact_with` in `0`, `-7`, `2**53 + 1`, `2**63 - 1`, `-2**63`, `1.5`, `0.0`, `True`, `False`, `"X"`, `float("nan")`, `None`, `2**63`, `2**64`, `["x"]`; unit cells on `redact_keeps_type` and `redact_output_type` for the same literals; parity: for each literal `masked_output_type` accepts, `masked_output_type(<redact seed>)` equals `redact_output_type(literal)`, and `group_by_effective_type` for a `group_key` node whose `group_by` is a `redact` column with that literal (the shape `tests/unit/execution/test_group_key_chunked.py:773` builds) equals `redact_output_type(literal)` | ints: `int64`, values exact (`2**53 + 1` not rounded); `1.5`, `0.0`: `double`; `True`, `False`: `bool`; `"X"`: `string`; NaN, `None`, `2**63`, `2**64`, `["x"]`: today's output (pinned at the slice base, an error code if today's run fails); `redact_keeps_type` true only for the first nine; it never raises | (a) `redact_output_type` returns `int64` for a bool: the bool cells go red; (b) wrap the type in `out_of_core/_mask.py` only, then in `_chunked_group_key.py` only: the parity cell goes red each time; (c) check the int range after the inference: the `2**64` unit cell raises; (d) map `int64` to NumPy in `_FRAME_DTYPES`: the `2**53 + 1` cell is rounded |
| AT-13 chunked redact no longer fails (G2, F11) | (a) `run_mask_chunked` on two chunks of a `double` source, a null only in the second, `redact_with: 0`; (b) `run_pipeline` with auto-chunk (threshold and chunk size forcing two chunks) on a `string` source and on a `double` source, the null only in the second chunk | both succeed; every chunk and the joined output `int64`; nulls in place; route evidence `native_admitted is False` for the table, decline `redact_with_not_string` | write `masked.to_pylist()`: (a) chunk types `int64`, `double`; (b) `chunked_schema_mismatch` |
| AT-15 full frame and sequential (G2, F7c, R7) | `run_pipeline` full frame and sequential (`execution_mode="sequential"`, FK-free), `redact_with: 0`: (a) `int64` column `[5, null, 7]`; (b) non-nullable `double` source `[NaN, 1.5]` (Parquet field `nullable=False`); (c) `redact_with: true` on `[1, null]`; (d) unit call of `RedactHandler.run` on a frame with index `[10, 11, 12]` and `[5, null, 7]` | (a) `int64` `[0, null, 0]`; (b) nullable field, `[null, 0]`, `validate(full=True)` passes; (c) `bool` `[true, null]`; (d) the returned frame's column is `Int64` `[0, <NA>, 0]` at labels `10, 11, 12` | (a) write `masked.to_pylist()`: `double`; (d) assign the converted Series instead of `.array`: all three cells are `<NA>` (index misaligned) |
| AT-16 all-null and zero-row chunks (R1) | `run_mask_chunked` on a `string` source in three chunks: one with values, one all null, one with zero rows (if `run_mask_chunked` takes an empty chunk; else the zero-row case runs as a full-frame cell on an empty table); once with `redact_with: 0`, once with `1.5`, once with `true` | every chunk and the joined output `int64`, `double`, `bool` respectively | drop the cast of `masked`: the all-null chunk is `null` |
| AT-17 string redact unchanged (guard) | string `redact_with` on an all-null `string` column, full frame | `null` type, as today (N3) | admit strings in `redact_keeps_type`: the type becomes `string` |
| AT-17b gated redact unchanged (guard, F3) | `redact_with: 0` with a `when:` that selects every row, on an `int64` column with a null, full frame | output equals today's (pinned at the slice base) | drop the gate check from `writes_whole_column`: the output differs from the pin |
| AT-21 redact FK parent (F7e) | FK parent key `customers.id` (`int64` with a null) redacted with `0`, and in a second case with `2**53 + 1`; child `orders.customer_id` referencing every valid parent row; full frame and sequential. If the plan compiler refuses `redact` on a parent key, the test asserts the coded refusal and AT-26 carries F7e | for each child row, the child's output key equals the published parent key at the referenced row, exactly (`2**53 + 1` included); the parent column is `int64`; the child key's output type is asserted and pinned at the value measured on a node at the S2 head (expected `int64`, since the child map now reads an `Int64` parent; the builder records it in the PR) | write `masked.to_pylist()`: the parent is `double` and the `2**53 + 1` keys differ |
| AT-26 masked-value read and original-value predicate (F7e) | `c` `int64 [0, null, 7]` and `d` `int64 [9, 9, 9]`; `c` redacted with `0`; `d` `derived` `c + 1` gated by `when: c == 0`; full frame and sequential | `c` is `int64` `[0, null, 0]`; `d` is `[1, 9, 9]` (the predicate reads the original `c`, so only row 0 is selected; the expression reads the redacted `c`) | (a) make the predicate read the redacted frame: row 2 is selected and `d` is `[1, 9, 1]`; (b) write `masked.to_pylist()`: `d[0]` is `1.0` and `c` is `double` |
| AT-27 one `group_key` per published group across chunks (V1-1) | `string` source `c` in two chunks `["a", "b"]` and `[null, "c"]`; `c` redacted with `0`; `k` `group_key(group_by=c)`; `run_mask_chunked`, and `run_pipeline` with auto-chunk forcing the same two chunks; compared with a forced full-frame run (the fixture style of `tests/unit/execution/test_group_key_chunked.py:1480`) | the run succeeds; `c` is `int64` `[0, 0, null, 0]`; the three present rows have one key, equal to `group_key` of `"0"`; the null row's key is null; the chunked output equals the full-frame output | write `masked.to_pylist()`: the job fails with `chunked_schema_mismatch`, or (with the join forced) row 3's key is that of `"0.0"` |
| AT-28 representation-sensitive expression (V1-2) | `c` `int64 [5, null, 7]` redacted with `0`; `d` `derived` `concat(c, "!")` with `null_propagation: explicit_null`; full frame and sequential | `d` is `["0!", null, "0!"]` on both routes | write `masked.to_pylist()`: `d` is `["0.0!", null, "0.0!"]` |
| AT-30 `derived` row context gets Python scalars (R9) | full frame and sequential, `null_propagation: explicit_null`, three cases: (a) `c` `int64 [5, null, 7]` redacted with `7`, `d` `derived` `c` with `bounds.max: 3`; (b) `c` `int64 [5, null, 7]` redacted with `1`, `d` `derived` `slice("abc", c)`; (c) `c` `bool [false, null, true]` redacted with `true`, `d` `derived` `c + c`; plus a unit cell on `_row_cells` over an `Int64` and a `boolean` column with a missing cell | (a) `d` is `[3, null, 3]`; (b) `d` is `["bc", null, "bc"]`, no `derived_evaluation_failed`; (c) `d` is `[2, null, 2]`; unit: present cells are `int` and `bool` (`type(v) is int`, `type(v) is bool`), the missing cell is `pd.NA` | skip the conversion in `_row_cells` (yield the `itertuples` tuple as is): (a) gives `[7, null, 7]`, (b) raises `derived_evaluation_failed`, (c) gives `[true, null, true]`; convert missing cells too (`.item()` on every cell): the unit cell raises or changes `pd.NA` |
| AT-8r gated, nested and side-frame calls (F3, F3b, F4) | unit on `writes_whole_column`: `gate_positions` set; `nested_outer_column` set; a context with neither attribute; unit on `RedactHandler.run` with a nested context: the column is written as today. End to end: FK child `orders.customer_id` with orphan policy REMAP to parent `customers.customer_id` whose strategy is `redact` with `redact_with: 0`, orphans present, plus the all-orphan case, full frame and sequential | unit: false, false, true; nested frame column equals today's. End to end: the run succeeds; the child column equals today's REMAP output by value (pinned at the slice base); its type is pinned at the value measured at the S2 head; no `output_assembly_rows_changed` | remove each check from `writes_whole_column` in turn: its unit cell goes red |
| AT-29 later writes into a redacted column (R8) | one cell for each config shape Q6 finds reachable at the slice base, where a later node writes a column that has its own `redact` entry with `redact_with: 0` and a null, gated and ungated; full frame | the run succeeds and the output equals the run with the redact write forced to `masked.to_pylist()` by value | none if Q6 finds no reachable shape (the builder records the search in the PR); a reachable shape that fails is a stop and a plan delta |
| AT-10r read-back (F8) | AT-12, AT-15 and AT-16 full-frame outputs written with the engine's Parquet sink, read with `pq.read_table(path).to_pandas()` | no exception; `pq.read_table(path).schema` equals the in-memory output schema; an `int64` redact column with a null reads back as pandas `Int64`, a `bool` one as `boolean` | write `masked.to_pylist()`: the column reads back as `float64` |
| AT-18r field metadata scrubbed (guard, F7b) | source field metadata canary (a raw sample string) on a column redacted with `0` | no canary in `result.outputs[t].schema` or the column type | a regression guard: the frame path already rebuilds masked fields; the S1 AT-18 mutation still applies |

Guards that must stay green with their files unedited: AT-11 and AT-24 (S1); `tests/native/test_chunked_entry_values_schema.py::test_non_string_redact_with_keeps_the_oracle_value_and_type` and `::test_when_predicate_matches_the_oracle_and_routes_by_admission[redact_zero_numeric]`; `tests/parity/test_nonfk_dtype_matrix_b.py::test_at_b2_a_non_string_redact_with_stays_full_frame`; `tests/unit/kernel/test_scalar_vectorized_parity.py`; the redact cells in `tests/native/test_native_plan_config_aware.py`; `tests/physical/test_shadow_bindings.py::test_redact_with_non_string_value_is_not_slice_bound`; every out-of-core test that calls `masked_output_type`; every existing `test_group_key_chunked.py` cell.

Placement: AT-8r unit cells on `writes_whole_column` in `tests/unit/execution/work_order/test_exact_outputs.py` (349 lines now, about +20); AT-12, AT-15, AT-17, AT-17b, AT-10r and AT-18r in `test_redact_exact_output.py`; AT-13, AT-16, AT-21, AT-26, AT-27, AT-28, AT-29 and the AT-8r REMAP and nested cells in `test_redact_exact_routes.py`; AT-30 in `tests/unit/execution/strategies/test_redact_derived_reader.py` (new, about 90 lines), beside the routes file, so neither passes 600 lines.

Pinned values (AT-12 excluded literals, AT-17b, AT-8r REMAP) are measured on a node at the slice base before any source change and written into the test as literals. The AT-21 and AT-8r child types are measured at the S2 head and recorded in the PR.

### 5.3 Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | no new error or log line | S0 matrix `test_no_source_value_reaches_an_error` | n/a (no new path) |
| 2 | cleanup | no store entry: the frame column replaces the old one in place, and the assembler reads it once | AT-15(d), AT-1r2 | assign a Series with its own index: AT-15(d) |
| 3 | state | the frame column is the single copy every reader and the assembler read | AT-26, AT-27, AT-28 | write a list: all three |
| 4 | route | full frame, sequential and the chunked oracle leg run the same handler write; OOC and the chunked group-key gate use the same type function | AT-13, AT-15, AT-27, AT-12 parity | wrap the OOC type: AT-12 parity |
| 5 | referential | an FK parent redacted with an admitted literal publishes the key the child map read | AT-21; AT-8r REMAP | write a list: AT-21 |
| 6 | untrusted input | the literal comes from config; `redact_keeps_type` admits three exact Python types and the `int64` range | AT-12 | admit `bool` as `int64`: AT-12 |
| 7 | toctou | N/A: single-threaded per run | | |
| 8 | weak tests | exact type and value assertions, pinned literals measured at the base, S0 ratchet fails on a stale or unlisted row | AT-1r2, AT-12, AT-15 | assign a Series: AT-15(d) |
| 9 | refactor | moving the OOC type rule into `redact_output_type` and the context checks into `writes_whole_column` keeps behavior | AT-12 parity; OOC tests and S1 AT-8 unedited | change the moved rule: OOC tests and parity fail |
| 10 | frozen | output types of non-string `redact` on pandas routes (ROUTE-OUTPUT-CONTRACT): class D pre-GA correction; no public symbol, seed, plan hash or reason code moves | testflight fingerprint check | a moved fingerprint on a job with no non-string redact is a stop |

## Enumerations

### Routes

| Route | Where the handler runs | S2 change |
|---|---|---|
| full frame | `_pandas_adapter.py:243` (`WorkOrderRun`), assembler call at `_pandas_adapter.py:335` | none |
| sequential | `_sequential.py:294`, assembler call at `_sequential.py:510` | none |
| chunked oracle leg | `chunked/_oracle_step.py:108` (`state.adapter.run` per chunk) | none |
| physical shadow full-frame delegation | not run: `physical/_shadow_full_frame.py:118-120` admits only `shuffle`, `top_code`, `grouped_series`, `derived_aggregate` | none |
| chunked native, unified slice, native | not run: `native/_requirements.py:503` declines `redact_with_not_string` | none |
| out-of-core | not run; `redact_array` at `out_of_core/_mask.py:181-182`, type at `out_of_core/_mask.py:244-247` | type rule moves to `redact_output_type` |

### Write sites

- `_strategies/_redact.py:66-67`: the frame write that S2 changes.
- `work_order/commits.py:33-34` (`stitch_rows`): the gated write-back; not reached by the typed write (N1).
- `_strategies/_shuffle.py:91` (`record_gather`) and `work_order/commits.py:66-70`: S1, unchanged except that `record_gather` calls `writes_whole_column`.

### Literals (`redact_with`)

| Literal | `redact_output_type` | Frame dtype after S2 |
|---|---|---|
| `str` | `string` | today's (N3) |
| `int` in `[-2**63, 2**63)` | `int64` | `Int64` |
| `int` outside that range | `uint64` or raises | today's (N4); the inference is never called |
| `float`, not NaN (`inf` included) | `double` | `float64` |
| `float` NaN | `null` | today's |
| `bool` | `bool` | `boolean` |
| `None` | `null` | today's |
| list, dict, NumPy scalar, other | inferred or raises | today's |

### Contexts that reach the handler

dispatch call in a scalar node (typed write), gated copy (`gate_positions` set, today's write), nested child (`nested_outer_column` set, today's write), REMAP inside an `fk` node (typed write, F4), hand-built test context without the fields (typed write; R6).

### Chunk shapes on the oracle leg

Values with no null; values with a null; values with NaN; all null; zero rows. All give the literal type after S2 (AT-13, AT-16).

### FK shapes

- Redacted column is an FK parent key: typed write; the child map reads `Int64` (AT-21).
- Redacted column is an FK child key: not a `redact` call (the `fk` node writes it).
- REMAP of orphan child keys through a parent `redact`: typed write on the orphan frame (AT-8r).
- Composite FK keys: same as the single-column cases per key column.

### Exit paths

- Success with the typed frame column for each admitted, ungated, non-nested `redact` column.
- Success with today's write for every other `redact` call.
- `output_assembly_rows_changed` (counts only) on a row mismatch in the assembler (S1). No new reason code.

### Fields

- New `redact_output_type`, `redact_keeps_type` and `_FRAME_DTYPES` in `execution/_strategies/_redact.py`; `redact_output_type` exported through `execution/_strategies/__init__.py` (internal package).
- New `writes_whole_column` in `execution/work_order/exact_outputs.py` (internal).
- New private `_row_cells` in `execution/_strategies/_derived.py`.
- No config, plan, artifact or public field changes.

### Output surfaces

- In-memory output table: type, values, field nullability and metadata (AT-12, AT-15, AT-18r).
- Parquet sink output and its pandas metadata (AT-10r).
- Chunked join and streamed output (AT-13, AT-16, AT-27).
- Derived and group-key columns computed from a redacted column (AT-26, AT-27, AT-28).
- Route evidence, run card, reason codes, quarantine output: unchanged.

## Reuse inventory

- `masked` from `redact_array` (the array the handler already builds).
- pandas `Int64` and `boolean` frame dtypes and Arrow `types_mapper`, as ingest uses them (`_fk_keys.py`).
- The S1 assembler's frame path (`from_pandas`, length check, metadata split), unchanged.
- The OOC rule `pa.array([redact_with], from_pandas=True).type`, moved, not rewritten.
- The `record_gather` context checks, factored into `writes_whole_column`.
- Test helpers: `_shuffle_exact_support.py`; `tests/unit/execution/_auto_chunk_support.py`; `tests/native/_chunked_entry_support.py`; the `test_group_key_chunked.py` route-parity fixture.

## Frozen contracts

- ROUTE-OUTPUT-CONTRACT (`docs/compatibility-contract.md` section 3.4): non-string `redact` output types change on pandas routes. Recorded as a class D pre-GA correction (section 7).
- `when:` predicates read the pre-mask frame (contract line 1265): unchanged and pinned by AT-26.
- Determinism goldens: `redact` has no keying. A `group_key` or `derived` value computed from a redacted int column with a null changes (`"0.0"` to `"0"`); this is part of the same correction. Seed protocol, plan hash, reason codes, routes, vault format: unchanged.
- No public Python symbol or CLI surface changes.

## Slices

S2 is one PR in the engine. Content: sections 4 and 5. Size: about 57 source and 470 test lines (section 6). Test scope: T0, T1, then T3 (full suite on the merge head, diffed against the saved main baseline) because of the contract surface and the sentry baseline edit. Neighbours: S1 (engine #942) carries the assembler; S3 (CLI repin) follows the release that carries S1 and S2.

## Pre-mortem

- The S0 matrix shows a `redact[0]` row that stays `double` after S2 (for example a source whose frame column Arrow cannot read, so the list fallback runs). Report it in the PR with its cause; it stays listed only if it is a documented exclusion (N5); otherwise stop.
- A test elsewhere pins `double` output, a `"0.0"` group key or a `float64` frame for `redact_with: 0` with a null. The builder greps `tests/` for non-string `redact_with` at the base and lists every hit in the PR. A pin of today's value is updated with the reason, never weakened.
- A strategy that reads a redacted column after it calls a NumPy-only operation on `Int64` and raises. Section 4.5 lists the known readers; the builder runs the T1 set and every hit is a stop with its cause.
- Testflight fingerprints move for jobs without a non-string redact: stop (section 7).
- S1 changes in review after this plan. The builder re-reads `exact_outputs.py` and `_source_types.py` at the slice base; a change in kind is a stop and a plan delta.

## 6. Files and size

| File | Change | Estimate |
|---|---|---|
| `execution/_strategies/_redact.py` | `redact_output_type`, `redact_keeps_type`, `_FRAME_DTYPES`, typed frame write, docstring | +28 / -3 |
| `execution/_strategies/__init__.py` | export `redact_output_type` | +2 |
| `execution/work_order/exact_outputs.py` | `writes_whole_column`; `record_gather` calls it | +8 / -4 |
| `execution/_strategies/_derived.py` | `_row_cells`; the row loop calls it | +12 / -1 |
| `execution/out_of_core/_mask.py` | call `redact_output_type` | +2 / -3 |
| `execution/_chunked_group_key.py` | call `redact_output_type` in the `redact` branch (line 184) | +2 / -4 |
| `tests/sentry/baselines/type-roundtrip-drift.json` | delete 46 rows | about -138 |
| `tests/unit/execution/work_order/test_exact_outputs.py` | AT-8r unit | +20 |
| `tests/unit/execution/strategies/test_redact_exact_output.py` (new) | AT-12, AT-15, AT-17, AT-17b, AT-10r, AT-18r | +170 |
| `tests/unit/execution/strategies/test_redact_exact_routes.py` (new) | AT-13, AT-16, AT-21, AT-26, AT-27, AT-28, AT-29, AT-8r REMAP and nested | +190 |
| `tests/unit/execution/strategies/test_redact_derived_reader.py` (new) | AT-30 | +90 |
| `docs/compatibility-contract.md`, `docs/strategies.md` (redact section), `changelog.d/type-roundtrip-s2.md` | text | +14 |

Public names added: none.

Size: about 57 source lines and 470 test lines. Stop rule: S2 above 580 inserted lines (`git diff --stat`, the baseline JSON excluded) stops and reports.

Build order: (A) `redact_output_type` and its two callers, `redact_keeps_type`, AT-12 unit and parity cells; (B) `writes_whole_column`, AT-8r unit; (C) the typed frame write, AT-12 run cells, AT-15, AT-16, AT-13, AT-17, AT-17b, AT-21, AT-26, AT-27, AT-28, AT-8r REMAP and nested, AT-10r, AT-18r, the Q6 search and AT-29, matrix ratchet; then `_row_cells` and AT-30; (D) docs and changelog.

## 7. Frozen surfaces, docs and test depth

- No public symbol or signature changes.
- Output types change: a class D correction (function-break and type-drift fix) under `docs/compatibility-contract.md` section 4.7, allowed any time. Add one "Pre-GA correction (TYPE-ROUNDTRIP S2, <merge date>)" paragraph in section 1, after the S1 paragraph (line 394): `redact` with an `int` in the `int64` range, a non-NaN `float` or a `bool` `redact_with` writes the literal's type into the working frame (`Int64`, `float64`, `boolean`) and so into the output (`int64`, `double`, `bool`, nullable field) on every pandas route and every chunk. Every later strategy that reads the column (`group_key`, `derived`, an FK child map) reads the published value: `0`, not `0.0`. Before, a column with a null or NaN became `double`, values derived from it used `0.0`, an all-null chunk was typed `null`, and a chunked job whose chunks differed in nulls failed with `chunked_schema_mismatch`. Exclusions keep the earlier behavior: a `when:`-gated or nested call, an int outside `int64`, NaN or `None`, a non-scalar literal, and a mixed-type column the kernel reads as a list. A `when:` predicate still reads the original values. The out-of-core route already wrote the literal type and is unchanged. The paragraph states that this is the ROUTE-OUTPUT-CONTRACT rule for non-string `redact`, as the S1 paragraph does for `shuffle`.
- `docs/strategies.md` "redact" section (line 622): "fixed string" becomes "fixed value"; `redact_with` is the replacement value; add the output rule (the literal's type for `int`, `float`, `bool`; the exclusions above).
- `changelog.d/type-roundtrip-s2.md`: one "Fixed" entry with the behavior lines. No `Breaking:` line (pre-GA output correction, precedent S1).
- Testflight goldens: run the testflight fingerprint check on a node at the S2 head. A job whose fingerprint moves because it holds a non-string `redact` column, or a column derived from one, is re-recorded with the reason in the PR. Any other moved job is a stop.
- Test depth: T0 per edit (the touched file's tests). T1 impact set at minimum: `tests/unit/execution/work_order/`, `tests/unit/execution/strategies/`, `tests/unit/execution/pipeline/`, `tests/unit/kernel/test_scalar_vectorized_parity.py`, `tests/unit/execution/test_group_key_chunked.py`, `tests/unit/transforms/` (derived and group_key), every test file that names `DerivedHandler` or the `derived` strategy under `tests/unit/execution/`, `tests/native/test_chunked_entry_values_schema.py`, `tests/native/test_native_plan_config_aware.py`, `tests/parity/test_nonfk_dtype_matrix_b.py`, every test file that names `masked_output_type` (`tests/native/test_o3_passthrough_text_width.py`, `tests/unit/execution/test_bucket_perturb_format_guard.py`, `tests/unit/execution/test_gated_string_on_numeric.py`, `tests/unit/plan/test_check_when_numeric.py`, `tests/unit/execution/strategies/test_faker_computed_routes.py`), the out-of-core tests, `tests/sentry/defects/`, `tests/sentry/layout/`, `tests/physical/` (Linux node, `VMRUN_LINUX=1`). The S0 matrix carries the slow marker and runs at T2 and in the full suite. Full suite: yes. Triggers: a frozen-contract surface (output types in ROUTE-OUTPUT-CONTRACT) and a sentry baseline edit. It diffs against the saved main baseline. If S1 is still open when S2 is gate-ready, the stacked-PR rule applies: one full suite on the stack top merged into main, then merge in order.

## 8. Owner questions

None. For visibility: non-string-redacted columns change output type (for the better) on every pandas route, values computed from them change from `0.0` to `0`, and a chunked job that failed now runs. This is recorded as a pre-GA class D correction.

## 9. Open technical questions (recommended answer in each)

1. Slice base while S1 is open. Recommended: S1 merges first on its own full suite (S1 plan 9.2; it has Codex GO). S2 then rebases on `origin/main` and runs its own T3. If S1 is still open when S2 passes its gates, use the stacked-PR rule (one T3 on the stack top), not two.
2. Is `Given` still needed? Recommended: no. The S1 assembler already publishes a frame column through `from_pandas`, which maps `Int64` to `int64`, `boolean` to `bool` and `float64` to `double` at any null count and at zero rows, so the frame column is enough. S2 does not touch `Given`. It stays declared with no writer, as S1 left it; Q3 covers its removal.
3. Remove the unused `Given` variant? Recommended: yes, but not in S2. Pre-GA, a variant with no writer is dead code. If S1 has not merged, S1 drops it (with `take_arrow_columns`'s skip at `exact_outputs.py:154`) before merge; otherwise a small follow-up drops it. Keeping S2 off the store keeps its diff to the handler.
4. Write `Int64` also when the column has no null? Recommended: yes. One dtype per literal makes the frame identical in every chunk, which is what `group_key` needs across chunks (AT-27), and matches how `lossless_int_columns` ingests exact columns.
5. Use `Float64` for a `float` literal? Recommended: no. NumPy `float64` already holds the literal and its nulls (as NaN), keeps today's frame for float literals, and converts to `double` at zero rows and all missing. `Float64` would change how NaN reads for later readers for no gain.
6. Can a later node write a column that has its own `redact` entry (R8)? Recommended: the builder answers this at the slice base before step (C), by reading the config validators (`config/_tables.py` `_column_names_unique`, the `joint_mask` and `derived` target rules, `group_key` creators). If no shape is reachable, AT-29 records that in the PR and has no cells. If a shape is reachable and an ungated or gated write of a non-integer value into the `Int64` column fails, stop and send a plan delta; do not widen the dtype in `stitch_rows`.
7. Relax the chunked source-type gate for non-string `redact` on int-with-nulls, decimal and binary sources? Recommended: not in S2. It changes routing and the pins in `test_nonfk_dtype_matrix_b.py`; follow-up (section 10).
8. Should `redact_keeps_type` accept NumPy scalar types? Recommended: no. Config literals come from YAML or JSON as plain Python types; a NumPy scalar keeps today's write.
9. Release for S3. Recommended: cut the engine release right after S2 merges (standing pre-GA authority), so S3 repins once to a release carrying S1 and S2.

## 10. Follow-ups (outside S2)

- S3: CLI repin to the engine release that carries S1 and S2 (`engine-repin-checklist`); grep the CLI tests and goldens for non-string `redact_with` output types and for values derived from them first.
- Drop the unused `Given` variant (Q3), in S1 or as a follow-up.
- 1.x: relax `chunked/_source_dtype_gate.py` for non-string `redact` on int-with-nulls, decimal and binary sources (Q7).
- V2-LOG: gated `redact` with a typed write, once `stitch_rows` has one rule for an extension-dtype subset (N1).
- Out-of-core: an all-null batch under a non-string `redact` is still typed `null` (the `out_of_core/_mask.py` docstring caveat). Log as a 1.x consistency item.
- If AT-12 shows that today's `2**64` literal fails the job with an uncoded error, log a follow-up to refuse it at config check with a coded reason.

## 11. Differences from row plan rev 6 and from rev 2 of this plan

- Rev 1 and rev 2 recorded a `Given` in the S1 store and left the frame `float64`. Codex round 2 showed two V1 breaks from that split: a chunked `group_key` gave two keys for one published group, and `concat(c, "!")` gave `"0.0!"`. Rev 3 writes the typed frame column instead; no store change, no `Given`, no `give` or `record_given`.
- The int bound is now the `int64` range, not 2**53: the `Int64` frame holds every `int64` literal exactly. Rev 6's V2-LOG item "int literals above 2**53 with a typed frame copy" is done.
- `bool` writes `boolean` and an all-null `float` chunk writes `float64`, so those literals are fixed in all-null chunks too (rev 6 named only the int drift).
- Final edit after Codex plan round 2 (rev 3): `derived` now converts present NumPy integer and boolean cells to Python scalars where it builds its row context (R9, AT-30). The evaluator is unchanged; `when:` evaluates a vectorized predicate on the pre-mask frame (`_when_gate.py:460-492`) and builds no row context, and no other mask-path evaluator reads a row context from the post-mask frame (4.5).
- New AT-27 (V1-1, one key per group across chunks), AT-28 (V1-2, `concat`), AT-29 (later writers, R8). AT-26 now uses original `c = [0, null, 7]` and `d = [9, 9, 9]`, so it pins the original-value predicate and the masked-value expression together.
- AT-25 (store rules) is gone with `Given`. AT-10r now asserts the `Int64` read-back. AT-18r is a guard (the frame path already scrubs field metadata).
- The physical-shadow route row cites `_shadow_full_frame.py:118-120`: the full-frame delegation does not admit `redact`.
- F8 cites the frame path's own metadata (`_source_types.py:264-270`, `_file_metadata.py:304-330`), not the S1 hint rule for `Gather`.
- Rev 6 sized S2 at about 10 source and 120 test lines, with a stop at 250. This plan has about 57 source and 470 test lines and stops at 580; rev 2 had 60 and 420, stop 550.
- 46 drift rows: only `redact[0]` drifts in the S0 baseline, so the ratchet deletes those rows and no others.
