Status: plan

# TYPE-ROUNDTRIP S2: `redact` with a non-string literal writes the literal's type

Owner: Cam. Author: Opus (planner). Date: 2026-12-03. Row: TYPE-ROUNDTRIP (group mask, 1.0). Slice: S2 of S0 to S3. Risk: R2 (output types of non-string `redact` change on the pandas routes and a chunked job that failed now succeeds; no key, seed, vault, plan hash, reason code or route change). Plan review: Dennis (up to 2 rounds), then Codex. Code gate: Codex and Dennis.

Parent plans: the row plan TYPE-ROUNDTRIP rev 6 (dev-loop state `plans/TYPE-ROUNDTRIP.md`, Codex delta GO on rev 6), item G2 and acceptance tests AT-12 to AT-17 and AT-21; and the S1 slice plan `docs/plans/2026-12-03-type-roundtrip-s1.md` (engine PR #942, Codex GO, branch `feat/type-roundtrip-s1`). This file is the S2 slice. Where it differs from rev 6, this file wins for S2 (section 11).

Rules consulted: `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `profiles/local-operations.md`, `bugfix.md`, `cross-cutting-concerns.md`, `reuse-first.md`, `proportionality.md`, `testing.md` (Test depth), `api-and-compatibility.md`, `architecture.md` (placement and fan-out), `workspace-and-vcs.md` (commit messages).

Anchors: a path with no prefix is under `src/decoy_engine/` in decoy-engine. Line numbers were read at the S1 head `7c9eca4be` (`feat/type-roundtrip-s1`, 2026-12-03) in the worktree `wt-plan-type-rt-s2`. S2 is built on S1. If S1 has merged when S2 starts, the slice base is `origin/main` after that merge; if not, it is the S1 head (section 9, Q1). Builders re-measure line numbers at their slice base.

Builders and testers: read `/home/cam/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md` first and fill its section 5 done-state list in the report. Never run pytest or Python on the devbox (.55); every test runs on a node through `vm-run`. Commits: Conventional Commits subject, 72 characters max, short, final line `cam`. Lint own edits (`ruff check`, `ruff format --check`, `mypy`) on a node before each commit.

## 1. Frame

`RedactHandler.run` (`execution/_strategies/_redact.py:55-72`) builds the masked column in Arrow and then writes it to the pandas frame as a Python list:

```python
masked = redact_array(pa.array(col, from_pandas=True), redact_with=redact_with)
df[column] = masked.to_pylist()
```

For a non-string literal the kernel takes its reference path (`kernel/_scalar.py:69-83`, `pa.array([... None or literal ...])`), so `masked` already holds the right type: `[0, None]` is `int64`, `[1.5, None]` is `double`, `[True, None]` is `bool`. The loss is at the frame write: pandas turns `[0, None]` into `float64`, and the assembler re-infers `double` from it. A column with no missing cell stays `int64`, so the output type depends on the data. On the chunked oracle leg each chunk is typed on its own, so chunks with and without a null disagree and the job fails with `chunked_schema_mismatch`.

The S0 matrix (`tests/sentry/baselines/type-roundtrip-drift.json`) records 46 `redact[0]` drift rows today:

| Route | Rows | Observed today | Expected |
|---|---|---|---|
| full | 23 (every source type with a null; `c_f32` and `c_f64` also with no null, since their cells hold NaN) | `double` | `int64` |
| chunked | 19 | `chunks:int64\|double` | `int64` |
| chunked | 2 (`c_f32`, `c_f64` with no null: NaN in the first chunk only) | `chunks:double\|int64` | `int64` |
| chunked | 2 (`c_f32`, `c_f64` with a null: a missing cell in both chunks) | `double` | `int64` |

`redact[1.5]`, `redact[True]` and `redact['X']` have no drift rows: `double` and `bool` survive the frame, and strings take the fast path.

S1 built the store this slice writes to (`execution/work_order/exact_outputs.py`): `ExactOutput = Gather | Given`, the per-node choke point in `WorkOrderRun.dispatch`, and `arrow_columns=store.take_arrow_columns(...)` on both handler routes. `Given` is declared there with no writer, and `take_arrow_columns` skips it today (`exact_outputs.py:154`, `if not isinstance(output, Gather) ...: continue`). S2 adds the writer and the resolution.

## 2. Guarantee and non-goals

Guarantee G2 (S2). On every pandas route that runs handlers (full frame, sequential, the chunked oracle leg, and the physical shadow that delegates to the pandas adapter), an ungated, non-nested `redact` column whose `redact_with` is a plain `int` with absolute value up to 2**53, a `float` that is not NaN, or a `bool` leaves with:

- one Arrow type for the whole call, `redact_output_type(redact_with)` (`int64`, `double` or `bool`), whatever the nulls and NaNs in the column or the chunk, including an all-null or zero-row chunk;
- the literal in every row the frame reads as present, and null in every row the frame reads as missing (Arrow null, float NaN), as today;
- a nullable output field.

A chunked job with such a column no longer fails with `chunked_schema_mismatch` because of it.

Supporting guarantees (from S1, unchanged in kind):

- G3. A `Given` is the handler's own output, built from the frame the handler read, so it never brings back a source value. A later write to the column drops it.
- G5. Errors stay coded and value-free. S2 adds no error path.
- G6. A column S2 does not cover takes today's frame path, unchanged. S2 is never worse than today for any column.
- G7. The output-type rule for a redact literal exists once (`redact_output_type`), shared by its three sites: the handler record, the out-of-core declaration (`masked_output_type`) and the chunked group-key static type (`_chunked_group_key.py:184`).

Non-goals (follow-ups in section 10):

- N1. A `when:`-gated `redact` keeps today's path (its unselected rows went through pandas).
- N2. A nested call (`ctx.nested_outer_column` set) keeps today's path.
- N3. String `redact` is unchanged, including today's `null` output type for a whole-frame all-null column (ROUTE-OUTPUT-CONTRACT, already documented).
- N4. Literals outside G2 keep today's path: an `int` with absolute value above 2**53 (the frame's `float64` copy cannot hold it, so a later reader would see a different value), NaN, `None`, a list or dict, and any other Python type a config can carry.
- N5. The kernel's list fallback (`_redact.py:68-71`, a mixed `object` column Arrow cannot read) records nothing.
- N6. The chunked source-type gate is unchanged: a non-string `redact` on an int-with-nulls, decimal or binary source still keeps its table on the full frame (`chunked/_source_dtype_gate.py:37,69-70`).
- N7. The chunked output-schema rule (`native/_chunked_schema_rule.py`) is unchanged; it does not pin non-string `redact`.
- N8. The out-of-core route is unchanged in bytes. It already types redact from Arrow, not pandas; S2 only moves its type rule into the shared function.
- N9. Native routes are unchanged: a non-string `redact_with` is not native-admissible (`native/_requirements.py:503`).
- N10. The kernel `redact_array` and its frozen reference are unchanged.

## 3. Behavior and failure modes

### 3.1 Behavior after S2

| Input | Today | After S2 |
|---|---|---|
| `redact_with: 0` on any source with a null (or NaN), full frame or sequential | `double` | `int64`, `0` and nulls in place |
| `redact_with: 0` on a null-free, NaN-free source | `int64` | `int64` (no change) |
| `redact_with: 0`, chunked oracle leg, chunks differ in nulls | `run_mask_chunked`: chunk types disagree; `run_pipeline` auto-chunk: job fails `chunked_schema_mismatch` | every chunk `int64`; the job succeeds |
| `redact_with: 0`, a chunk that is all null or has zero rows | `null` or `int64` by chunk | `int64` |
| `redact_with: 1.5` | `double` (all-null chunk: `null`) | `double` |
| `redact_with: true` | `bool` (all-null chunk: `null`) | `bool` |
| `redact_with: 9007199254740993` (2**53+1) or `2**63` | `double` rounded, or another inferred type | unchanged (N4) |
| `redact_with: NaN`, `None`, a list | today's output | unchanged (N4) |
| string `redact_with` | `string` (all-null full frame: `null`) | unchanged (N3) |
| `redact` with `when:` | frame path | unchanged (N1) |
| `redact` on an int-with-nulls source, `run_pipeline` with auto-chunk | full frame by the source-type gate, `double` | full frame (N6), now `int64` |
| out-of-core `redact` | literal-typed per batch, `null` for an all-null batch | unchanged (N8) |
| every other strategy, `shuffle` included | S1 behavior | unchanged |

### 3.2 Failure modes and their guards

Numbers follow S1's list where the failure is the same class; new ones are R-numbered.

| # | Failure mode | Class | Guard |
|---|---|---|---|
| F3 | A gated call records a `Given` that covers only the selected rows | data loss | `record_given` ignores calls with `ctx.gate_positions` set (the same helper rule as `record_gather`); AT-8r, AT-17b |
| F3b | A nested call records against the outer column | function break | `record_given` ignores calls with `nested_outer_column` set; AT-8r |
| F4 | REMAP runs the parent's `redact` on an orphan-keys frame inside the FK child's node (`_strategies/_orphan.py:136-152`, `ctx.current_table` set to the parent) | leak or function break | `give` uses S1's open-node rules: only inside a `scalar` node, only for the open table, only at its row count; AT-8r unit cells and the REMAP end-to-end cell |
| F7b | A `Given` field carries source field metadata | leak (in-memory result) | the `Given` field is built fresh (`pa.field(c, array.type, nullable=True)`, no metadata) and goes to `attach_output_metadata` as `hinted`, as S1 does for exact columns; AT-18r |
| F7c | A non-nullable source field meets a `Given` with nulls (a NaN cell in a required `double` reads as null) | function break (schema contradicts array, Parquet refuses) | a `Given` field is always nullable; AT-10r, AT-15 |
| F7e | A later reader (a `derived`, a `when:` predicate, the FK parent map) reads the frame value, which differs from the published one | data loss (inconsistent row) | `redact_records_exact` admits only literals the frame's `float64` or `object` copy holds at the same value (int up to 2**53, float, bool), and the `Given` is the same `masked` array the frame is written from, so frame and published values are equal by value (numeric comparison: `0.0 == 0`) in every row, though not by type (the frame copy can be `float64` or `object` where the output is `int64` or `bool`); the `Given` survives later named reads by design (4.3 rule 3); AT-21, AT-26 |
| F8 | The pandas metadata blob names `float64` for an `int64` given column and `to_pandas` fails on read-back | function break | AT-10r; S1's pre-decided resolution (S1 4.4, hint from the Arrow type) applies to `Given` too |
| F10 | The literal type is wrong for an odd literal (`True` typed `int64`, `None`, NaN, a list, an int of 2**63 or more) | function break | `redact_records_exact` admits only `type(v) in (int, float, bool)` whose `redact_output_type` is `int64`, `double` or `bool`, after the int bound; AT-12 |
| F10b | The handler's type, the out-of-core declared type and the chunked group-key static type drift apart | route difference | one function `redact_output_type`, called by the handler, by `out_of_core/_mask.py:244-247` and by `_chunked_group_key.py:184`; AT-12 parity cell |
| F11 | The chunked native leg and the oracle leg disagree on a redact column's type | route difference | a non-string `redact_with` is not native-admissible, so only the oracle leg runs it; AT-13 asserts `native_admitted is False` |
| R1 | An all-null or zero-row chunk gives a `null`-typed `masked`, so chunk types still disagree | function break (chunked) | the handler casts `masked` to `redact_output_type(...)` (checked cast; `null` casts to any type); AT-16 |
| R2 | `give` refuses a column an earlier node wrote, so a chain such as `derived` then `redact` keeps the drift | type drift (not a leak) | `give` does not read the written set: a `Given` is built from the current frame, so it carries no source value (G3); AT-25(b) |
| R3 | A later write to a redacted column leaves the `Given` in place and publishes the literal over the later rule's output | stale value, function break | S1 rule 1: `begin_node` drops every output (any kind) for each column in the next node's `writes`, and every output of the table for a wildcard node; AT-25(c), AT-25(e) |
| R4 | A `Given` for a column the source does not hold (a created target) reaches the assembler with no place to go | function break | `take_arrow_columns` resolves a `Given` only for a column in `source.schema.names`, the same test as for a `Gather`; any other `Given` is dropped and the frame path stays; AT-25(f) |
| R5 | `redact_records_exact` calls the type inference on an int above 2**64, which raises inside the handler | function break | the predicate checks the Python type and the int bound before it calls `redact_output_type`; AT-12 `2**64` cell |
| R6 | A hand-built test context has no store | function break (tests) | `record_given` does nothing when `getattr(ctx, "exact_outputs", None) is None`, like `record_gather`; existing redact unit tests stay unedited |
| F12 | Values in an error | leak | no new error path. The cast cannot fail for one literal plus nulls; if it did, it would be a programming error whose text holds only the literal (config) and the types |

## 4. Design

### 4.1 Established solutions

The row plan ran the external search on 2026-12-02 (rev 6, section 4.1): Arrow's pandas integration page (https://arrow.apache.org/docs/python/pandas.html: an integer column with a null becomes `float64` under the default conversion), the pandas PyArrow guide (https://pandas.pydata.org/docs/user_guide/pyarrow.html), and Arrow's typed array construction. S1 reused it on 2026-12-03. Nothing new applies to S2: the established pattern is to keep the typed Arrow array the strategy already builds and hand it to the writer, instead of letting pandas re-infer it. The engine already does this for the S1 gather and keeps `hash` input exact the same way (`execution/_exact_int_sources.py`). S2 reuses the search.

Rejected, again: a cast to the literal type at write (a second, per-route type rule, and the frame copy still drifts), and a pin in the chunked output-schema rule (it fixes only the chunked leg and would be a second copy of the type rule, N7).

Custom code left: two small functions in `_redact.py` and one store method plus its helper (about 50 lines). Nothing outside the engine knows the node's write sets or the redact literal.

### 4.2 Design notes

- One place per fact. The literal's output type is `redact_output_type` (G7). When the handler may record is `redact_records_exact`. Where an exact output reaches the output is still `take_arrow_columns` and the assembler (S1 4.7).
- Single choke point. `give` goes through the same open-node state that `WorkOrderRun.dispatch` sets with `begin_node`; no new hook.
- Closed variants. `Given` is the second and last variant S1 declared. S2 adds its writer and its resolution. No callable, no flag argument.
- Reuse first. The array recorded is `masked`, the array the handler already builds. No second computation of the output.
- Proportionality: S1 declared `Given` with S2 named as its consumer; S2 is that consumer.

### 4.3 Store changes (`execution/work_order/exact_outputs.py`)

```python
class ExactOutputs:
    def give(self, table: str, column: str, array: pa.Array) -> None: ...

def record_given(ctx: object, column: str, array: pa.Array) -> None: ...
```

Rules (S1 rule numbers stay; these add to them):

1. `give(table, column, array)` records `Given(array)` only when S1 rule 2's open-node conditions all hold: recording is open; `table` equals the open table; `column` is in the open write set; `len(array)` equals the open `n_rows`. It does not read the written set or the all-written set (R2). One private method `_may_record(table, column, n)` holds the four shared conditions so `gather` and `give` cannot drift; `gather` adds its written-set check after it.
2. `record_given(ctx, column, array)` has the same guards as `record_gather` (store `None`, `gate_positions` set, `nested_outer_column` set) and then calls `store.give(ctx.current_table, column, array)`. One private function `_store_for(ctx)` returns the store or `None` for both helpers.
3. `begin_node` is unchanged. A `Given` is dropped by a later write (`op.writes`) and by a wildcard node; it is not dropped by `named_reads` or `reads_unknown` (that drop stays `Gather`-only), because a later reader sees the same value in the frame (F7e). This is the existing S1 code; S2 adds tests that pin it (AT-25(c), (d), (e)).
4. `take_arrow_columns` resolves a `Given` for a column in `source.schema.names` to `ExactColumn(pa.field(column, output.array.type, nullable=True), output.array)` (F7b, F7c, R4). The `_gatherable` and dictionary checks stay `Gather`-only: a `Given` is always `int64`, `double` or `bool` by `redact_records_exact`.
5. The `Given` docstring drops "nothing records one yet"; the module docstring names `redact` as the second writer. `__all__` and the `work_order/__init__.py` lazy exports gain `record_given`.

Size: `exact_outputs.py` is 182 lines; S2 adds about 25.

### 4.4 Handler and the shared type rule (`execution/_strategies/_redact.py`)

Two functions beside `redact_with_is_string`:

- `redact_output_type(redact_with) -> pa.DataType`: today's out-of-core rule moved here unchanged, `pa.array([redact_with], from_pandas=True).type`. Two callers replace their inline copies of that expression with it: `out_of_core/_mask.py:244-247` (`masked_output_type`) and `execution/_chunked_group_key.py:184` (the `redact` branch of the static output-type resolver that `group_by_effective_type` reads). Each comment that says "mirrors" the other copy goes away. It is exported through `execution/_strategies/__init__.py`, as `truncate_params` is.
- `redact_records_exact(redact_with) -> bool`: true only when `type(redact_with) in (int, float, bool)`; for `int` (not `bool`), `abs(redact_with) <= 2**53`; and `redact_output_type(redact_with)` is `int64`, `double` or `bool`. The int bound is checked before the inference, so an int above 2**64 never reaches it (R5). NaN gives `null` and fails the type check.

`RedactHandler.run`: after the Arrow path builds `masked` and writes the frame as today, when `redact_records_exact(redact_with)` holds, call `record_given(ctx, column, masked.cast(redact_output_type(redact_with)))`. The call sits outside the `try` scope, in an `else:` block of the existing `try`/`except pa.ArrowException`, so an Arrow error raised by the record or the cast is never caught and turned into the list fallback. The list fallback (`except pa.ArrowException`) records nothing (N5). The cast is checked (`safe=True`, the default). For a non-empty array it is a no-op; it turns a `null`-typed all-null or zero-row array into the literal type (R1). The frame write does not change, so every later reader sees what it sees today. A comment says why: the frame copy cannot hold an integer column with a null, so the typed array goes to the assembler.

Update `redact_with_is_string`'s docstring: on the pandas routes a non-string literal that `redact_records_exact` admits now has a fixed output type; the native kernels still take strings only, which is why the native requirements, the chunked schema rule and the source-type gate keep using this predicate.

Imports: `_redact.py` imports `record_given` from the leaf `execution.work_order.exact_outputs`, as `_shuffle.py` does for `record_gather`. `out_of_core/_mask.py` already imports from `execution._strategies`. `_chunked_group_key.py` imports `redact_output_type` from `execution._strategies._redact`, the module the chunked schema rule and the source-type gate already import `redact_with_is_string` from.

### 4.5 Routes

| Route | Runs the `redact` handler | S2 change |
|---|---|---|
| full frame (`_pandas_adapter.py`) | yes | none (S1 wiring passes `take_arrow_columns`) |
| sequential (`_sequential.py`) | yes | none (same) |
| chunked oracle leg (`chunked/_oracle_step.py:107-119`, `state.adapter.run` per chunk) | yes, through the pandas adapter, a fresh store per chunk | none; S1 4.5 noted S2 relies on this |
| physical shadow | through the pandas adapter | none |
| chunked native, unified slice, native | no: non-string `redact_with` is declined (`redact_with_not_string`) | none |
| out-of-core (`out_of_core/_mask.py`) | no handler; `redact_array` per batch | type function moved only (N8) |

The assembler (`execution/pipeline/_source_types.py`) does not change in S2: S1 already checks length, applies the field-metadata type guard, the O3 text rule (not reached for these types) and `hinted=exact`.

### 4.6 Placement

| New file | Directory | Layout-map line (CODEMAP "Where Things Go") | Sits beside |
|---|---|---|---|
| `test_redact_exact_output.py` | `tests/unit/execution/strategies/` (exists) | "Unit tests mirror `src/`" (`execution/_strategies/_redact.py`) | `test_shuffle_exact_output.py` |
| `test_redact_exact_routes.py` | `tests/unit/execution/strategies/` | same | `test_shuffle_exact_readers.py` |

No new source module. `exact_outputs.py` and `_redact.py` grow in place. The S1 test helper `tests/unit/execution/strategies/_shuffle_exact_support.py` is imported, not moved or renamed (a move is a full-suite trigger).

### 4.7 Choke point and guard

Unchanged from S1: an exact output reaches an output table only through `ExactOutputs.take_arrow_columns` and the assembler, guarded by AT-11 (AST walk over every assembler call). The new writer goes through the same open-node state. AT-11 and AT-24 run unedited as guards. The one new shared rule, the literal type, has three sites (the handler, `out_of_core/_mask.py` and `_chunked_group_key.py`) and one function. Its guard is the AT-12 parity cell, which compares all three against `redact_output_type`. The mutations that turn it red are a local wrap of the type in `out_of_core/_mask.py`, and a local wrap in `_chunked_group_key.py`.

## 5. Acceptance tests

Each test is written first and fails at the slice base unless marked "guard". "Mutation" is the change that must turn it red; the builder runs each once on a node and records the red result in the PR. IDs follow the row plan and S1; S2 cells that extend an S1 test carry an `r` suffix.

### 5.1 Matrix ratchet

AT-1r2 `tests/parity/type_roundtrip/test_type_roundtrip_matrix.py` (unedited) with `tests/sentry/baselines/type-roundtrip-drift.json` minus exactly the 46 `redact[0]|*` rows listed in section 1. Expected: all four matrix tests pass. Any other row S2 makes stale is reported in the PR and deleted; any new drift row is a stop. Mutation: remove the `record_given` call; the 46 cells drift again and the test fails as "an unlisted drift".

### 5.2 S2 tests

| AT | Input | Expected | Mutation that turns it red |
|---|---|---|---|
| AT-12 literal types (F10, F10b, R5) | `redact` on a `double` column `[1.5, null, 2.5, NaN]`, full frame, with `redact_with` in `0`, `-7`, `2**53`, `1.5`, `0.0`, `True`, `False`, `"X"`, `float("nan")`, `None`, `2**53 + 1`, `2**63`, `2**64`, `["x"]`; plus unit cells on `redact_records_exact` and `redact_output_type` for the same literals; plus parity: for each literal that `masked_output_type` accepts, `masked_output_type(<redact seed>)` equals `redact_output_type(literal)`, and `group_by_effective_type` for a `group_key` node whose `group_by` column is a `redact` node with that literal (on an `int64` source, the shape `tests/unit/execution/test_group_key_chunked.py:773` builds) equals `redact_output_type(literal)` | `0`, `-7`, `2**53`: `int64`; `1.5`, `0.0`: `double`; `True`, `False`: `bool`; `"X"`: `string`; NaN, `None`, `2**53 + 1`, `2**63`, `2**64`, `["x"]`: today's output (pinned at the slice base, an error code if today's run fails); `redact_records_exact` is true only for the first seven; it never raises | (a) `redact_output_type` returns `int64` for a bool: the bool cells go red; (b) wrap the type in `out_of_core/_mask.py` only, and separately in `_chunked_group_key.py` only: the parity cell goes red each time; (c) drop the 2**53 bound: the `2**53 + 1` cell publishes `int64` and fails; (d) check the bound after the inference: the `2**64` unit cell raises |
| AT-13 chunked redact no longer fails (G2, F11) | (a) `run_mask_chunked` on two chunks of a `double` source, a null only in the second, `redact_with: 0`; (b) `run_pipeline` with auto-chunk (threshold and chunk size forcing two chunks) on a `string` source and on a `double` source, the null only in the second chunk | both succeed; every chunk and the joined output `int64`; nulls in place; route evidence `native_admitted is False` for that table with decline `redact_with_not_string` | remove the `record_given` call: (a) chunk types `int64`, `double`; (b) `chunked_schema_mismatch` |
| AT-15 full frame and sequential type and values (G2, F7c) | `run_pipeline` full frame and sequential (`execution_mode="sequential"`, FK-free), `redact_with: 0`, an `int64` column `[5, null, 7]`; a non-nullable `double` source `[NaN, 1.5]` (Parquet field `nullable=False`) | `int64`; every present cell `0`; nulls in place; the non-nullable source gives a nullable output field `[null, 0]`; `validate(full=True)` passes | (a) remove `record_given`: `double`; (b) record the source array cast to `int64` instead of `masked`: cells differ from `0`; (c) copy the source field's nullability: the field is not nullable and validation or the write fails |
| AT-16 all-null and zero-row chunks (R1) | `run_mask_chunked`, `redact_with: 0`, on a `string` source in three chunks: one with values, one all null, one with zero rows (if `run_mask_chunked` takes an empty chunk; else the zero-row case runs as a full-frame cell on an empty table) | every chunk `int64`, the joined output `int64` | drop the cast of `masked`: the all-null chunk is `null` |
| AT-17 string redact unchanged (guard) | string `redact_with` on an all-null `string` column, full frame | `null` type, as today (N3) | admit strings in `redact_records_exact`: the type becomes `string` |
| AT-17b gated redact unchanged (guard, F3) | `redact_with: 0` with a `when:` that selects every row, on an `int64` column with a null, full frame | output equals today's (pinned at the slice base) | drop only the gate check in `record_given`: the output becomes `int64` and differs from the pin |
| AT-21 redact FK parent (F7e) | FK parent key `customers.id` (`int64` holding a null, so the frame copy is `float64`) redacted with `0`, and in a second case with `2**53 + 1`; child `orders.customer_id` referencing every valid parent row; full frame and sequential. If the plan compiler refuses `redact` on a parent key, the test asserts the coded refusal and AT-26 carries F7e | `0`: for each child row, the child's output key equals by value (numeric comparison) the published parent key at the referenced row; the parent column is `int64`; the child key column's output type is asserted and pinned at the value measured at the slice base (expected `double`, since the child map writes the parent's `float64` frame value; the builder records the measured type in the PR); `2**53 + 1`: output unchanged from the slice base (pinned) | drop the 2**53 bound: the second case publishes a parent value that differs from the child's |
| AT-26 a later reader sees the published value (F7e, rule 3) | `c` `int64 [5, null, 7]` redacted with `0`; `d` `derived` `c + 1`; and a second case where `d` is gated by `when: c == 0`; full frame and sequential | `c` is `int64` `[0, null, 0]`; row by row, `d` equals the expression on the published `c` | make `begin_node` drop a `Given` on `named_reads`: `c` leaves as `double` and the type assertion fails |
| AT-8r gated, nested and side-frame calls record nothing (F3, F3b, F4) | unit through `record_given`, one isolated cell each for its own guards: `gate_positions` set; `nested_outer_column` set; a `ctx` with no `exact_outputs` attribute; plus one `give` cell with an `fk` node open (the open-node conditions are shared with `gather` through `_may_record` and S1 AT-8 already kills each of them). End to end: FK child `orders.customer_id` with orphan policy REMAP to parent `customers.customer_id` whose strategy is `redact` with `redact_with: 0`, same column name, orphans present, plus the all-orphan case, full frame and sequential | unit: nothing recorded, no exception; end to end: the run succeeds, the child column equals today's REMAP output (pinned at the slice base), no `output_assembly_rows_changed` | remove each condition in turn: its isolated unit cell records. The REMAP cells are regression guards |
| AT-25 store rules for `Given` (R2, R3, R4) | unit on `ExactOutputs`: (a) a scalar node writing `c`, `give`, `end_node`, `take_arrow_columns`; (b) a node writing `c`, then a second scalar node writing `c` that calls `give`; (c) `give` for `c`, then a later node writing `c`; (d) `give` for `c`, then a later node with `c` in `named_reads`, and another with `reads_unknown`; (e) `give` for `c`, then a later wildcard node writing only `d`; (f) `give` for a column the source does not hold; (g) a `Gather` on `a` and a `Given` on `c` in one table, `take_arrow_columns` twice | (a) one `ExactColumn` whose field is `pa.field("c", array.type, nullable=True)` with no metadata and whose array is the given array; (b) recorded; (c), (e) `c` absent; (d) `c` present; (f) absent; (g) both resolve on the first call, the second call is empty | (a) take nullability from the array or source: the field check fails; skip `Given` in `take_arrow_columns`: (a) empty; (b) add the written-set check to `give`: (b) empty; (c) exclude `Given` from the writes drop: (c) present; (d) drop all outputs on reads: (d) absent; (f) resolve a `Given` without the source-name test: (f) present |
| AT-10r read-back (F8) | every AT-12 and AT-15 full-frame output written with the engine's Parquet sink to a temp dir, read with `pq.read_table(path).to_pandas()` | no exception; `pq.read_table(path).schema` equals the in-memory output schema; the non-nullable `[NaN, 1.5]` source reads back as nullable `int64` `[null, 0]`; an `int64` redact column with a null reads back although the frame hint is `float64` | record the result at the slice base; if any read fails after the change, apply S1's pre-decided hint resolution to `Given` columns and keep this test as its red proof |
| AT-18r field metadata scrubbed (F7b) | source field metadata canary (a raw sample string) on a column redacted with `0` | no canary in `result.outputs[t].schema` or the column type; the pandas blob still names the column | pass `Given` columns as `carried`: the canary shows |

Guards that must stay green with their files unedited: AT-11 and AT-24 (S1); `tests/native/test_chunked_entry_values_schema.py::test_non_string_redact_with_keeps_the_oracle_value_and_type` and `::test_when_predicate_matches_the_oracle_and_routes_by_admission[redact_zero_numeric]`; `tests/parity/test_nonfk_dtype_matrix_b.py::test_at_b2_a_non_string_redact_with_stays_full_frame`; `tests/unit/kernel/test_scalar_vectorized_parity.py`; the redact cells in `tests/native/test_native_plan_config_aware.py`; `tests/physical/test_shadow_bindings.py::test_redact_with_non_string_value_is_not_slice_bound`; every out-of-core test that calls `masked_output_type`.

Placement: AT-8r unit cells and AT-25 in `tests/unit/execution/work_order/test_exact_outputs.py` (349 lines now, about +90); AT-12, AT-15, AT-17, AT-17b, AT-10r and AT-18r in `tests/unit/execution/strategies/test_redact_exact_output.py`; AT-13, AT-16, AT-21, AT-26 and the AT-8r REMAP cells in `tests/unit/execution/strategies/test_redact_exact_routes.py`. Each file under 600 lines.

Pinned "today's output" values (AT-12 excluded literals, AT-17b, AT-21 second case, AT-8r REMAP) are measured on a node at the slice base before any source change and written into the test as literals.

### 5.3 Class table

| Class | Topic | Closing structure | Sentry or property test | Mutation |
|---|---|---|---|---|
| 1 | value-free errors and logs | no new error or log line | S0 matrix `test_no_source_value_reaches_an_error` | n/a (no new path) |
| 2 | cleanup | `take_arrow_columns` pops `Given` entries with the table's other outputs | AT-25(g) | read without popping: the second call is not empty |
| 3 | state | per-run store; a `Given` is dropped by a later write or wildcard and kept by reads | AT-25, AT-26 | exclude `Given` from the writes drop: AT-25(c) |
| 4 | route | full frame, sequential and the chunked oracle leg all pass `take_arrow_columns` (S1); OOC uses the same type function | AT-11, AT-13, AT-15, AT-12 parity | wrap the OOC type: AT-12 parity |
| 5 | referential | an FK parent redacted with an admitted literal publishes a key equal to the frame value the child map read | AT-21; AT-8r REMAP | drop the 2**53 bound: AT-21 |
| 6 | untrusted input | the literal comes from config; `redact_records_exact` admits three exact Python types and an int range, everything else keeps today's path | AT-12 | admit `bool` as `int64`: AT-12 |
| 7 | toctou | N/A: single-threaded per run; the open node is set and read in the same `dispatch` call | | |
| 8 | weak tests | exact type and value assertions, pinned literals measured at the base, S0 ratchet fails on a stale or unlisted row | AT-1r2, AT-12, AT-15 | record the source array instead of `masked`: AT-15 |
| 9 | refactor | moving the OOC type rule into `redact_output_type` keeps behavior | AT-12 parity; OOC tests unedited | change the moved rule: OOC tests and parity fail |
| 10 | frozen | output types of non-string `redact` on pandas routes (ROUTE-OUTPUT-CONTRACT): class D pre-GA correction; no public symbol, seed, plan hash or reason code moves | testflight fingerprint check | a moved fingerprint on a job with no non-string redact is a stop |

## Enumerations

### Routes

| Route | Where the handler runs | S2 change |
|---|---|---|
| full frame | `_pandas_adapter.py:243` (`WorkOrderRun(order, exact)`), assembler call with `arrow_columns=` at `_pandas_adapter.py:335` | none |
| sequential | `_sequential.py:294`, assembler call at `_sequential.py:510` | none |
| chunked oracle leg | `chunked/_oracle_step.py:108` (`state.adapter.run` per chunk, a fresh store per call) | none |
| physical shadow | through the pandas adapter (`physical/_shadow_assembly.py`) | none |
| chunked native, unified slice, native | not run: `native/_requirements.py:503` declines `redact_with_not_string` | none |
| out-of-core | not run; `redact_array` at `out_of_core/_mask.py:181-182`, type at `out_of_core/_mask.py:244-247` | type rule moves to `redact_output_type` |

### Record sites

- `_strategies/_shuffle.py:91` calls `record_gather` (S1).
- `_strategies/_redact.py:66-67` gains the `record_given` call (S2).
- `work_order/commits.py:66-70` opens and closes each node (S1).

### Literals (`redact_with`)

| Literal | `redact_output_type` | Records a `Given` |
|---|---|---|
| `str` | `string` | no (N3) |
| `int`, absolute value up to 2**53 | `int64` | yes |
| `int`, absolute value above 2**53 | `int64`, `uint64`, or raises (above 2**64) | no (N4); the predicate never calls the inference for these |
| `float`, not NaN (`inf` included) | `double` | yes |
| `float` NaN | `null` | no |
| `bool` | `bool` | yes |
| `None` | `null` | no |
| list, dict, other | inferred or raises | no |

### Contexts that reach `record_given`

dispatch call in a scalar node (records), gated copy (`gate_positions` set, no record), nested child (`nested_outer_column` set, no record), REMAP inside an `fk` node (no record), hand-built test context without the field (no record).

### Node kinds at `begin_node`

Unchanged from S1: only a non-wildcard `scalar` node opens recording.

### Chunk shapes on the oracle leg

Values with no null; values with a null; values with NaN; all null; zero rows. All give the literal type after S2 (AT-13, AT-16).

### FK shapes

- Redacted column is an FK parent key: the parent's node is scalar; it records when the literal is admitted (AT-21).
- Redacted column is an FK child key: the node is `fk` kind; nothing records.
- REMAP of orphan child keys through a parent `redact`: inside the `fk` node; nothing records (AT-8r).
- Composite FK keys: `fk` or `composite` kind; nothing records.

### Exit paths

- Success with a `Given` for each admitted, ungated, non-nested `redact` column.
- Success with no recorded output: today's frame path for that column.
- `output_assembly_rows_changed` (counts only) on a length mismatch in the assembler (S1). No new reason code.

### Fields

- New `ExactOutputs.give` and `record_given` (private to `execution/work_order/`).
- New `redact_output_type` and `redact_records_exact` in `execution/_strategies/_redact.py`; `redact_output_type` is exported through `execution/_strategies/__init__.py` (internal package).
- No config, plan, artifact or public field changes.

### Output surfaces

- In-memory output table: type, values, field nullability and metadata (AT-12, AT-15, AT-18r).
- Parquet sink output and its pandas metadata blob (AT-10r).
- Chunked join and streamed output (AT-13, AT-16).
- Route evidence, run card, reason codes, quarantine output: unchanged.

## Reuse inventory

- S1 store: `ExactOutputs`, `Given`, `ExactColumn`, the open-node rules, `take_arrow_columns`, the `dispatch` hooks and both routes' `arrow_columns=` wiring.
- S1 assembler: length check, type guard, `hinted=` metadata split.
- `masked` from `redact_array` (the array the handler already builds).
- The OOC rule `pa.array([redact_with], from_pandas=True).type`, moved, not rewritten.
- S1 test helpers in `_shuffle_exact_support.py`; `tests/unit/execution/_auto_chunk_support.py`; `tests/native/_chunked_entry_support.py`.

## Frozen contracts

- ROUTE-OUTPUT-CONTRACT (`docs/compatibility-contract.md` section 3.4): non-string `redact` output types change on pandas routes. Recorded as a class D pre-GA correction (section 7).
- Determinism goldens: `redact` has no keying; unchanged. Seed protocol, plan hash, reason codes, routes, vault format: unchanged.
- No public Python symbol or CLI surface changes.

## Slices

S2 is one PR in the engine. Content: sections 4 and 5. Size: about 60 source and 420 test lines (section 6). Test scope: T0, T1, then T3 (full suite on the merge head, diffed against the saved main baseline) because of the contract surface and the sentry baseline edit. Neighbours: S1 (engine #942) carries the store; S3 (CLI repin) follows the release that carries S1 and S2.

## Pre-mortem

- The S0 matrix shows a `redact[0]` row that stays `double` after S2 (for example a source whose frame column Arrow cannot read, so the list fallback runs). Report it in the PR with its cause; it stays listed only if it is a documented exclusion (N5); otherwise stop.
- A test elsewhere pins `double` output for `redact_with: 0` with a null. The builder greps `tests/` for non-string `redact_with` at the base and lists every hit in the PR. A pin of today's `double` is updated with the reason, never weakened.
- The chunked join reads pandas metadata from chunk outputs and disagrees with an `int64` column whose hint says `float64`. AT-13(b) catches it; the resolution is the S1 hint rule.
- Testflight fingerprints move for jobs without a non-string redact: stop (section 7).
- S1 changes in review after this plan (for example the open-node rule). The builder re-reads `exact_outputs.py` at the slice base and maps 4.3 onto it; a change in kind is a stop and a plan delta.

## 6. Files and size

| File | Change | Estimate |
|---|---|---|
| `execution/work_order/exact_outputs.py` | `give`, `record_given`, shared `_may_record` and `_store_for`, `Given` resolution, docstrings | +28 / -6 |
| `execution/work_order/__init__.py` | lazy export `record_given` | +3 |
| `execution/_strategies/_redact.py` | `redact_output_type`, `redact_records_exact`, `record_given` call, docstring | +25 / -2 |
| `execution/_strategies/__init__.py` | export `redact_output_type` | +2 |
| `execution/out_of_core/_mask.py` | call `redact_output_type` | +2 / -3 |
| `execution/_chunked_group_key.py` | call `redact_output_type` in the `redact` branch (line 184) | +2 / -4 |
| `tests/sentry/baselines/type-roundtrip-drift.json` | delete 46 rows | about -138 |
| `tests/unit/execution/work_order/test_exact_outputs.py` | AT-8r unit, AT-25 | +90 |
| `tests/unit/execution/strategies/test_redact_exact_output.py` (new) | AT-12, AT-15, AT-17, AT-17b, AT-10r, AT-18r | +190 |
| `tests/unit/execution/strategies/test_redact_exact_routes.py` (new) | AT-13, AT-16, AT-21, AT-26, AT-8r REMAP | +140 |
| `docs/compatibility-contract.md`, `docs/strategies.md` (redact section), `changelog.d/type-roundtrip-s2.md` | text | +12 |

Public names added: none.

Size: about 60 source lines and 420 test lines. Stop rule: S2 above 550 inserted lines (`git diff --stat`, the baseline JSON excluded) stops and reports.

Build order: (A) `redact_output_type` and the OOC call, `redact_records_exact`, AT-12 unit and parity cells; (B) `give`, `record_given`, `Given` resolution, AT-25, AT-8r unit; (C) the handler call, AT-12 run cells, AT-15, AT-16, AT-13, AT-17, AT-17b, AT-21, AT-26, AT-8r REMAP, AT-10r, AT-18r, matrix ratchet; (D) docs and changelog.

## 7. Frozen surfaces, docs and test depth

- No public symbol or signature changes.
- Output types change: a class D correction (function-break and type-drift fix) under `docs/compatibility-contract.md` section 4.7, allowed any time. Add one "Pre-GA correction (TYPE-ROUNDTRIP S2, <merge date>)" paragraph in section 1, after the S1 paragraph (line 394): `redact` with an `int` (absolute value up to 2**53), a non-NaN `float` or a `bool` `redact_with` writes the literal's Arrow type (`int64`, `double`, `bool`) on every pandas route and every chunk, with a nullable field. Before, a column with a null or NaN became `double`, an all-null chunk was typed `null`, and a chunked job whose chunks differed in nulls failed with `chunked_schema_mismatch`. Exclusions keep the earlier output: a `when:`-gated or nested call, a larger int, NaN or `None`, a non-scalar literal, and a mixed-type column the kernel reads as a list. The out-of-core route already wrote the literal type and is unchanged. An FK child key that references a redacted parent key keeps the type its own path gives: when the parent has a null, the parent can now leave as `int64` while the child leaves as `double`, with equal values (the type measured in AT-21 is the one named). No plan hash, seed protocol, route or reason code moves. The paragraph states that this is the ROUTE-OUTPUT-CONTRACT rule for non-string `redact`, as the S1 paragraph does for `shuffle`.
- `docs/strategies.md` "redact" section (line 622): "fixed string" becomes "fixed value"; `redact_with` is the replacement value; add the output rule (the literal's type for `int`, `float`, `bool`; the exclusions above).
- `changelog.d/type-roundtrip-s2.md`: one "Fixed" entry with the behavior lines. No `Breaking:` line (pre-GA output correction, precedent S1).
- Testflight goldens: run the testflight fingerprint check on a node at the S2 head. A job whose fingerprint moves because it holds a non-string `redact` column is re-recorded with the reason in the PR. Any other moved job is a stop.
- Test depth: T0 per edit (the touched file's tests). T1 impact set at minimum: `tests/unit/execution/work_order/`, `tests/unit/execution/strategies/`, `tests/unit/execution/pipeline/`, `tests/unit/kernel/test_scalar_vectorized_parity.py`, `tests/unit/execution/test_group_key_chunked.py`, `tests/native/test_chunked_entry_values_schema.py`, `tests/native/test_native_plan_config_aware.py`, `tests/parity/test_nonfk_dtype_matrix_b.py`, every test file that names `masked_output_type` (`tests/native/test_o3_passthrough_text_width.py`, `tests/unit/execution/test_bucket_perturb_format_guard.py`, `tests/unit/execution/test_gated_string_on_numeric.py`, `tests/unit/plan/test_check_when_numeric.py`, `tests/unit/execution/strategies/test_faker_computed_routes.py`), the out-of-core tests, `tests/sentry/defects/`, `tests/sentry/layout/`, `tests/physical/` (Linux node, `VMRUN_LINUX=1`). The S0 matrix carries the slow marker and runs at T2 and in the full suite. Full suite: yes. Triggers: a frozen-contract surface (output types in ROUTE-OUTPUT-CONTRACT) and a sentry baseline edit. It diffs against the saved main baseline. If S1 is still open when S2 is gate-ready, the stacked-PR rule applies: one full suite on the stack top merged into main, then merge in order.

## 8. Owner questions

None. For visibility: non-string-redacted columns change output type (for the better) on every pandas route, and a chunked job that failed now runs. This is recorded as a pre-GA class D correction.

## 9. Open technical questions (recommended answer in each)

1. Slice base while S1 is open. Recommended: S1 merges first on its own full suite (S1 plan 9.2; it has Codex GO). S2 then rebases on `origin/main` and runs its own T3. If S1 is still open when S2 passes its gates, use the stacked-PR rule (one T3 on the stack top), not two.
2. Should `give` refuse a column an earlier node wrote, as `gather` does? Recommended: no. A `Given` is built from the current frame, so it cannot bring back a source value (G3); refusing would leave a `derived`-then-`redact` chain with today's drift (R2, AT-25(b)).
3. Should a later named read drop a `Given`, as it drops a `Gather`? Recommended: no. With the 2**53 bound the frame copy holds a value equal by value (numeric comparison) to the published one, so the later reader and the published column agree in value, though the frame type can differ (`float64` for an `int64` output) (F7e, AT-26). Dropping would narrow G2 for no safety gain.
4. Also pin non-string `redact` in the chunked output-schema rule? Recommended: no. It would be a second copy of the type rule and would fix only the chunked leg; the `Given` fixes every pandas route at the source (N7).
5. Relax the chunked source-type gate for non-string `redact` on int-with-nulls, decimal and binary sources, now that the output type is fixed? Recommended: not in S2. It changes routing and the pins in `test_nonfk_dtype_matrix_b.py`; log it as a follow-up (section 10).
6. Int bound for `int` literals: 2**53 or the full `int64` range? Recommended: 2**53 (row plan F7e). Above it the frame's `float64` copy rounds the literal, and a later reader would see a different value from the published one.
7. Should `redact_records_exact` accept NumPy scalar types (`np.int64`)? Recommended: no. Config literals come from YAML or JSON as plain Python types; a NumPy scalar keeps today's path, which is never worse.
8. Release for S3. Recommended: cut the engine release right after S2 merges (standing pre-GA authority to cut engine releases), so S3 repins once to a release carrying S1 and S2.

## 10. Follow-ups (outside S2)

- S3: CLI repin to the engine release that carries S1 and S2 (`engine-repin-checklist`); grep the CLI tests and goldens for non-string `redact_with` output types first.
- Pre-existing, not made worse by S2: a `group_key` whose `group_by` is a column redacted with an int literal on an int-with-null source reads the frame's `float64` value (`"0.0"`), while `_chunked_group_key.py` declares the redact output `int64` for its sibling-type check. S2 changes neither the frame nor the declaration. Log it for 1.x.
- 1.x: relax `chunked/_source_dtype_gate.py` for non-string `redact` on int-with-nulls, decimal and binary sources (9.5).
- V2-LOG (row plan, unchanged): gated `redact` stitched into a typed column; int literals above 2**53 with a typed frame copy.
- Out-of-core: an all-null batch under a non-string `redact` is still typed `null` (the `out_of_core/_mask.py` module docstring caveat). Per-batch consumers reconcile it today; a typed all-null batch would match the pandas routes after S2. Log as a 1.x consistency item.
- If AT-12 shows that today's `2**64` literal fails the job with an uncoded error, log a follow-up to refuse it at config check with a coded reason.

## 11. Differences from row plan rev 6

- Rev 6 sized S2 at about 10 source and 120 test lines, with a stop at 250. This plan has about 60 source and 420 test lines (AT-25, AT-26, AT-8r and AT-17b are new or follow S1's structure) and stops at 550.
- New AT-25 (`Given` store rules) and AT-26 (a later reader of a redacted column), which rev 6 stated in prose only (4.3 rule 1 and F7e).
- New AT-17b: the gated `redact` guard (rev 6 had only the shuffle one, AT-14).
- `give` does not check the written set (9.2), and a `Given` survives later named reads (9.3); rev 6 implied both without a test.
- `gather` and `give` share one open-node method, so the two record rules cannot drift.
- 46 drift rows: only `redact[0]` drifts in the S0 baseline, so the ratchet deletes those rows and no others.
- Line anchors re-measured at the S1 head `7c9eca4be`: `_redact.py:55-72`, `out_of_core/_mask.py:244-247`, `exact_outputs.py:148-162` (`take_arrow_columns`), `_orphan.py:136-152`.
