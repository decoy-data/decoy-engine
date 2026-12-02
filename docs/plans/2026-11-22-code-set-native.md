Status: plan (revision 11, 2026-12-02; S1 merged as engine #808, S2 planned in section 14)

# CODE-SET-NATIVE: code_set masks once per distinct value on the handler routes, with a bounded memo

Owner: Cam. Author: Opus (plan author). Date: 2026-11-22, reworked 2026-11-24. Roadmap row: CODE-SET-NATIVE, from the V1 fast-path audit (vault `10_Projects/decoy/v1-fast-path-audit-2026-11-22.md`, line 76). The row is a 1.0 row in the CLI roadmap `docs/roadmap/groups/mask.md`. Engine only.

Source anchor: engine main `9f7bb1f4a`. Every file this plan touches is unchanged between that commit and the plan branch. Paths without a prefix start at `src/decoy_engine/`.

Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`, `development-loop.md` (PLAN), `feature-dev.md`, `reuse-first.md`, `scope-discipline.md`, `proportionality.md`, `testing.md` (test depth), `architecture.md`, `cross-cutting-concerns.md`, `performance.md`, `security.md`, `workspace-and-vcs.md`, `catalogs/recurring-defects.md`; engine `CLAUDE.md` and `CODEMAP.md`.

Risk: R2 (masking output on every handler route). Plan review history: Dennis r1 GO-WITH-FIXES, Codex r1 NO-GO, codex-fix to rev 4, Codex r2 NO-GO, Opus rework to rev 5, Codex r3 NO-GO, owner split to rev 6 (S1 goes ahead, S2 re-plans), Codex S1 review NO-GO (one V1, three test findings), rev 7 applies all four. No further plan round; S1 is build-ready. S1 merged as engine #808 (`eda2cf3d2`, 2026-12-01). Rev 8 planned S2 (section 14); Dennis r1 GO-WITH-FIXES, applied in rev 9; Codex GO-WITH-FIXES, applied in rev 10; build next. Code gate: Codex and Dennis.

## Changes in revision 11

Codex delta on rev 10 (`e38eaf826`): GO-WITH-FIXES. Two fixes, nothing else.

| Codex | Resolution in rev 11 |
|---|---|
| 1 the live `run_pipeline` caller is `_pipeline_routing_signals.py:552`; `_pipeline_routing.py:219` has no `execution_mode` | 14.5 and the 14.8 file table name `:552` as the forced caller; `_pipeline_routing.py` is no longer an allowed file. AT-9b (a) runs through `run_pipeline` forced |
| 2 `stream` becomes `auto` before the `pipeline/_stream.py:215` precheck | that precheck passes `forced=True`. AT-9b adds a stream job on the no-stats null-free file. AT-9c (b) reads its descriptor table through a loader (`_pipeline_sources.py:164`) |

## Changes in revision 10

Codex reviewed rev 9 (`6d372b161`): GO-WITH-FIXES, eight items. This is the last plan round before build, so the fixes are narrow.

| Codex | Resolution in rev 10 |
|---|---|
| 1 V1: a forced run is refused at routing before the scan can prove a no-stats integer null-free | routing takes `forced`; a forced request scans (`scan=True`) at routing as the preflight does. AT-9b (clean file; only null in the last row group), M20 |
| 2 V1: missing facts admit an `auto` job that then fails at preflight | `auto` declines when a code_set column's type or null count is unknown; only a forced run defers to the preflight. AT-9c asserts the `auto` job completes on the fallback route; the forced text-loader case stays. M17 changed |
| 3 V1: the gate must skip FK-child columns the route does not mask | the gate and the preflight check skip nodes with a relationship parent, the same filter as `null_bearing_int_candidates` (`_guards.py:153` to `:156`). AT-15, M21 |
| 4 `execution/` is pinned at 101 direct modules | the module moves to `execution/out_of_core/_code_set_source.py`, exported from `execution.out_of_core` |
| 5 F29: do not touch the four fixtures | the reason is registered with `since=UNRELEASED`; the two explicit raises are the producers; no fixture edits and no line regeneration |
| 6 integer-declared code_set already fails compile | AT-11 keeps the string declaration and asserts the existing compile refusal; M18 is kept only if a binary-input string contract compiles for code_set, else the branch and M18 are dropped |
| 7 name the observable per assertion | 14.6 "Observables" table; `auto` for the shadow plan; byte-estimate routing off for the row-threshold witness |
| 8 existing all-NaN float test and AT-14 | `test_out_of_core_group_c_parity.py:668` is a plan-required test change (14.8); AT-14 puts the null after a staged batch and asserts kernel entry, abort and no commit |

## Changes in revision 9

Dennis reviewed rev 8 (`234cef729`): GO-WITH-FIXES, seven items. Rev 9 applies all seven in section 14.

| Dennis r1 | Resolution in rev 9 |
|---|---|
| 1 why the two alternatives were rejected | 14.3 "Rejected alternatives": changing the oracle key changes existing full-frame bytes; `reject_null_bearing_int` refuses the job on every route |
| 2 HIGH: a second "source must be text" list beside `_SAFE_CODE_SET_SOURCE_CHECKS`; a second facts channel beside `source_types` | one predicate, `code_set_source_admitted` in `execution/_code_set_source.py`, used by the chunked and out-of-core gates; `_SAFE_CODE_SET_SOURCE_CHECKS` is deleted; dictionary of string is declined on both routes; declared columns are read from `plan.declared_casting`, and F06 never casts a non-text source. The out-of-core gate reads the existing `source_types` channel; the null-free set is built in the same function at the same two places, and 14.8 says why it is a separate argument. Capacity and the job estimate stay plan-only like faker, with a 1.x follow-up for both. `build_column_shapes` is no longer touched. AT-13 |
| 3 MEDIUM: null-free integers match yet were declined | admitted when the null count is proven zero (footer or resident stats at routing; plus the existing one-column scan at preflight, from `_null_int_guard`). Only integer-with-null is declined among integers. AT-8 (admit), AT-7 (decline), AT-9 (no-stats case), M19, M20 |
| 4 MEDIUM: end-to-end proof that the backstop leaves no output | AT-14 through `run_fk_out_of_core` with a Parquet sink |
| 5 MEDIUM: one text said "reroutes" where the run is refused | 14.6: a decline text for the gate and a refuse text for preflight and kernel; `{column}` is a bare name; AT-12 checks each |
| 6 LOW: F29 fixtures and the dynamic preflight raise | 14.8 names all four fixtures and states the `_preflight.py:77` dynamic site keeps its codes |
| 7 LOW: `_compat.py` stop rule and `ruff` wrapping | F13 keeps the stop rule and counts lines after `ruff format` |

## Changes in revision 8

S1 merged as engine #808 at `eda2cf3d2`: the handler masks once per distinct value, 31.7x on the Dell. Rev 8 writes the S2 plan in section 14 and leaves sections 1 to 11 as the S1 record.

| Item | Rev 8 |
|---|---|
| Does S1 meet the row? | For speed, yes. The row's V1 fast-path aim was code_set speed. The handler routes now run once per distinct value (#808), and out-of-core already did (B6, `kernel/_code_set.py`). The native operator is 1.x (CS-Q5 default (a)). |
| Is S2 still needed for V1? | Yes, as a small correctness fix. Measured on main `2a3515db3`: an integer code column with a null masks to different codes on out-of-core than on full frame (section 14.1). Same input, same key, different output by route. S2 removes that by sending non-text code columns off out-of-core. |
| Codex r3 findings 1 to 3 | Each has a resolution in 14.14 |
| Design | (superseded by rev 9) One proof function for every consumer, an admit-list of one shape (text), a runtime backstop in the out-of-core kernel. No plan field, no `Plan.column_shapes` change, no new route |
| Close the row | After S2 merges. Section 14.13 says what stays 1.x |

## Changes in revision 7

Codex reviewed rev 6 (S1 only) at `00ac54ac2`: NO-GO with one V1 finding and three test findings. Rev 7 applies all four as Codex wrote them. The owner closed plan review here: S1 is build-ready, and the code gate checks the build against the acceptance tests and mutations below.

| Codex S1 finding | Resolution in rev 7 |
|---|---|
| 1 V1: the local `key` keeps the previous string alive while the next `str(value)` is built. Two rows, each a list holding one 16 MiB ASCII string: base peak 36.01 MiB, planned loop 52.01 MiB, and `MemoryError` on the second row with 56 MiB headroom, though the memo stored zero entries | 5.1 step 6: release `key` after the store decision on both the fresh-success and fresh-failure paths, before the iterator advances or the output column is assigned. AT-5 (b) adds the zero-entry two-16-MiB-keys case; its peak must match the base. New mutation M10 |
| 2 V2-LOG: AT-5 passes the unbounded mutant, because `str(value) is value` for prebuilt strings | AT-5 (a) uses built-in `bytes` cells, so `str(value)` builds a fresh 4 KiB key, and a fresh frame per run, because the handler replaces the column. M9 is an AT-6 (iii) kill only |
| 3 V2-LOG: AT-1 asks for an Arrow schema the base cannot produce on the mixed-object fixture | AT-1 (a) compares pandas values, original object types, dtype, evidence and ordered row errors. Arrow schemas are compared only where the output converts; where the base conversion raises, the test asserts the same exception |
| 4 V2-LOG: AT-6 cannot detect a memo that reopens | AT-6 (v): `a` and `b` stored with spare bytes left, an oversized `c` closes the memo, then a short repeated `d` that would fit the spare bytes; both `d` rows call the scalar function. New mutation M11 |

## Changes in revision 6

The owner split the plan after Codex round 3. This revision covers S1 only. S2 (out-of-core admission) is marked "re-plan" in section 12, and Codex r3 findings 2 to 4 are listed there as its design inputs. This plan does not design the S2 fix.

| Codex r3 item | Resolution in rev 6 |
|---|---|
| 1 V1: the memo keeps every distinct input string alive. 24,000 distinct strings of about 4 KiB each raised `MemoryError` after 21,845 inputs with 24 MiB of headroom, where the base loop completed | The memo has two caps, named constants in `_code_set.py`: `_MEMO_MAX_ENTRIES = 65_536` and `_MEMO_MAX_KEY_BYTES = 8 * 1024 * 1024` (8 MiB of retained key bytes, measured with `sys.getsizeof(key)`). Before an insert, if the insert would pass either cap, the memo stops taking new entries for the rest of the call. Existing entries are still used. A value that is not in the memo gets the scalar call, as today. Output is byte-identical under and over the caps (5.1). Guarantee 1 is qualified (section 3). New AT-5 (the Codex 24k x 4 KiB case completes, and the memo's extra peak stays under the byte cap plus a fixed slack) and AT-6 (equal output under and over both caps, with call counts that prove the fallback). New mutations M8 and M9 |
| 2 to 4 V1: S2 wiring (loader-backed schemas, capacity and estimate, declared casting and staging order) | S2 moved out of this revision. Section 12 marks it "re-plan" and lists the three findings as design inputs. AT-3, M4, M5 and the `pandas_text_columns` design are removed from this plan and go to the re-plan |
| Non-blocking: one row-error producer | 5.1 resolves the reason from the failed memo or from the scalar call, then appends through one `RowError` site |
| Non-blocking: AT-1 fixtures must suit their boundary | AT-1 is split by boundary: mixed-object, surrogate and chapter cases run at `CodeSetHandler.run`; route cases (full frame, chunked oracle, nested, sequential) use only text columns, because the chunked oracle declines numeric, gen and `chapter_preserve` shapes |
| Non-blocking: M2 and M3 fixtures | M2 uses two rows with equal string forms and distinct original types (`1` and `"1"`) on a per-value failure. M3 uses two handler calls in one process with different namespaces and corpora |
| Non-blocking: AT-1 parity passes on base | Stated. AT-2 call counts, AT-4 and AT-6 give the fail-before |
| Non-blocking: attainable fatal-precedence fixture for AT-2 | AT-2 uses a chapter corpus with an absent-chapter row, then a valid draw, under a lone-surrogate namespace |
| Non-blocking: nonempty out-of-core output can be `large_string` under `future.infer_string=True` while out-of-core declares `string` | Added to V2-LOG (existing behavior) |
| Non-blocking: AT-3 placement in `test_ooc_code_set_arrow.py` | Passed to the S2 re-plan |

Title changed to drop the out-of-core clause.

## Changes in revision 5

Revisions 1 to 4 tried to build a new native operator, an Arrow front for the handler and a hoisted, boxed key in one row. Three review rounds kept finding the same class of defect: a native or Arrow route reads the physical Arrow value, while the oracle reads the value pandas reconstructs, and the two can differ in key text, output width and payload size. Revision 5 fixed this at the root by not creating a second interpretation. The handler routes keep the oracle's own loop and add a per-distinct memo. Native routes, the hoisted key and the Arrow front moved to V2-LOG (section 13). Codex r2 findings 5 and 6 (`verify_corpus` projection and customer-file stats) are existing main behavior and went to candidate row CODE-SET-CORPUS-TEXT-HYGIENE in vault `OWNER-QUESTIONS.md`. Rev 5 removed the census rehome, the draw-catalogue re-pin, the operator snapshot and all size moves. This row changes no sentry baseline, census, catalogue digest or size ceiling.

## 1. Frame

`code_set` remaps a code (ICD-10, MCC) to another real code from a pinned corpus. In mask mode the output is a pure function of `str(value)`, the config, the mask key, the namespace and the pinned corpus record (`transforms/code_set.py:262`, `_pick_mask` at `:465`, chapter path `_apply_chapter_preserve`). `row_index` is read only in gen mode.

Today the handler (`execution/_strategies/_code_set.py`, loop at about `:202-239`) calls `apply_code_set(str(value), ...)` once for every non-missing row. Each call re-runs `derive` (HKDF plus HMAC) and the selection. Dell estimate from the earlier microbenchmark: 21 to 23 us per row on the shipped `icd10` corpus. Code columns repeat heavily (a few thousand distinct codes over millions of rows), so most of that work is repeated. The handler serves four routes: pandas full frame, the chunked oracle leg, nested `_nested_leaves` and sequential non-key columns.

Separate problem, not fixed here: out-of-core reads the physical Arrow value and can mask the same input to a different code than the full frame (int64 `[1, null, 2]` gives `[R10.9, None, M17.11]` out-of-core and `[L89.90, None, I10]` full frame, with shipped ICD-10, namespace `cs` and key `bytes([17]) * 8`). That is S2 (section 14).

## 2. Established solutions

Search run: the earlier revisions surveyed Arrow compute, DuckDB, Polars and Parquet for per-distinct evaluation, and NIST SP 800-188 for keyed pseudonymization. Rev 5 and 6 adopt the simplest of those patterns.

- Compute a pure function once per distinct value and expand: Arrow `dictionary_encode`, Parquet dictionary pages, DuckDB dictionary vectors, Polars categorical `map`. In Python the standard form is memoization keyed by the function's exact input. The handler's exact input is `str(value)`, so the memo key is `str(value)`, not the raw object (`1`, `1.0` and `True` hash equal as Python objects but have different string forms).
- Bounded memoization: `functools.lru_cache(maxsize=...)` bounds entries; caches that hold variable-size values also bound total bytes (for example `cachetools` with a `getsizeof` weight). Rev 6 uses the simpler of the two policies that fit a single pass: stop inserting once full, no eviction. Eviction would add ordering state and gives little for a single row-order pass.
- Keyed pseudonymization by HMAC over a fixed domain (NIST SP 800-188; DE-02). The selection formula does not change.

Custom code left: two dicts, two counters and a cap check in the handler loop. A library cache adds a dependency and per-hit overhead for no gain at this size.

### Reuse inventory

- `apply_code_set` and everything under it: unchanged, called by the memo.
- `CodeSetHandler.run`: same loop, record pin, row errors, evidence and assignment.

## 3. Guarantee and non-goals

After this row:

1. In mask mode, on every handler route, `apply_code_set` is never called for a missing cell, and is called in row order. For a `str(value)` that was stored in the memo, it is called once per handler call. A value whose first occurrence came after the memo reached a cap is called once per occurrence, as today. Output values, row errors (index, column, trigger, reason, order), failed original objects, the raised exception for fatal cases, evidence and the pandas dtype equal the base handler's, under and over the caps.
2. The memo's retained key bytes never pass `_MEMO_MAX_KEY_BYTES` and its entries never pass `_MEMO_MAX_ENTRIES`. Extra memory over the base loop is bounded by those caps, whatever the column holds.

Non-goals (V2-LOG or later slices, sections 12 to 14): out-of-core admission (S2, section 14); a native `code_set` operator on the unified slice or chunked step; a hoisted or boxed key; an Arrow front in the handler; a Rust kernel; gen mode (keeps its per-row loop, since `row_index` matters); memo eviction; any change to loader, provenance or error text (candidate row CODE-SET-CORPUS-TEXT-HYGIENE).

## 4. Enumerations

### Exit paths (handler, mask mode)

| # | Condition | Result |
|---|---|---|
| E1 | `source.isna()` marks the cell (`na_mask` at `execution/_strategies/_code_set.py:203`) | append `None`, no call, no memo entry (as today) |
| E2 | `str(value)` in `done` | append the memoized output, set `masked_any` |
| E3 | `str(value)` in `failed` | append this row's own original object, emit a `RowError` for this row with the memoized reason |
| E4 | not in the memo, `apply_code_set` returns | store in `done` if under both caps, append, set `masked_any` |
| E5 | not in the memo, `PlanCompileError` with a code in `_PER_VALUE_CODE_SET_ERRORS` | build the reason; store it in `failed` if under both caps; append the original object; emit the `RowError` |
| E6 | not in the memo, any other exception (re-raise at `execution/_strategies/_code_set.py:222`) (E4 single-row corpus, pin mismatch, lone-surrogate namespace, ...) | propagates unchanged, at the same row as today, because every earlier row had a non-fatal string form |
| E7 | zero rows, or every cell missing | zero calls; existing assignment branches |
| E8 | an insert would pass `_MEMO_MAX_ENTRIES` or `_MEMO_MAX_KEY_BYTES` | no insert, the memo is closed for the rest of the call; this row and later new values follow E4 or E5 without storing; E2 and E3 still apply to stored values |

### Routes

| Route | After |
|---|---|
| pandas full frame | memoized handler |
| chunked oracle leg | memoized handler per chunk; memo and caps reset per call |
| nested `_nested_leaves` | memoized handler |
| sequential non-key column | memoized handler |
| out-of-core | S2 (section 14): text and null-free integer code columns; others reroute |
| unified slice, chunked native | not admitted today; unchanged (V2-LOG) |

### Codes

No new reason code. No message changes.

### FK shapes and `when:`

- code_set on a non-key payload column of an FK-bearing table: handler output per value is unchanged, so codes stay equal across rows, chunks and runs.
- code_set on a key column: not a separate path in the handler; the same per-value output applies, and FK key handling outside the handler is untouched.
- `when:`-gated code_set columns keep today's `run_with_when_gate` path; the memo lives inside `run`, so the gated subset gets its own memo.

### Fields

- Memo key: `str(value)`, the first argument `apply_code_set` receives today (`transforms/code_set.py:262`).
- Stored success: the returned code. Stored failure: the reason text built at `execution/_strategies/_code_set.py:233`.
- Counters: one shared entry count (`len(done) + len(failed)`) and `memo_bytes` (sum of `sys.getsizeof(key)` for stored keys).

### Output surfaces

| Surface | Change |
|---|---|
| masked column, row_errors, raised errors, evidence | none |
| `docs/execution-backends.md` code_set rows | say "once per distinct value, up to a memory cap" for handler routes |
| CHANGELOG | one line for the speed-up |

## 5. Design

Design notes: no new module, class, abstraction or route. Principle in play: memoization of a pure function with a bounded store (section 2).

### 5.1 Bounded handler memo

In `CodeSetHandler.run`, mask mode only, keep the loop `for i, value in enumerate(source)` and the `na_mask` check.

Module constants in `execution/_strategies/_code_set.py`:

- `_MEMO_MAX_ENTRIES = 65_536`
- `_MEMO_MAX_KEY_BYTES = 8 * 1024 * 1024`

Each has a one-line comment that says why it exists (bound extra memory on high-cardinality, long-string columns). Tests change them with `monkeypatch.setattr` on the module, so the loop reads them at call time, not through default arguments.

Locals for one `run` call: `done: dict[str, str]`, `failed: dict[str, str]`, `memo_bytes = 0`, `memo_open = True`.

Per non-missing cell:

1. `key = str(value)`.
2. If `key in done`: append `done[key]`, set `masked_any`, continue.
3. If `key in failed`: `reason = failed[key]`. Otherwise run today's `try` block unchanged with `key` as the first argument. On success: store if open (step 5), append, set `masked_any`, continue. On a `PlanCompileError` with a code not in `_PER_VALUE_CODE_SET_ERRORS`: re-raise, as today. On a per-value code: `reason = f"code_set could not mask this value ({exc.code})"` (verbatim), store it in `failed` if open (step 5).
4. One row-error site for both the memo hit and the fresh failure: append `RowError(column=column, row_index=i, trigger="mask_error", reason=reason)` and append `value` (this row's own object).
5. Store rule: `size = sys.getsizeof(key)`. If `memo_open` and `len(done) + len(failed) < _MEMO_MAX_ENTRIES` and `memo_bytes + size <= _MEMO_MAX_KEY_BYTES`, insert and add `size` to `memo_bytes`. Otherwise set `memo_open = False` and do not insert. Once closed, the memo stays closed for this call, so the check is one boolean test per later new value.
6. Release `key` after the store decision on both the fresh-success and fresh-failure paths (`del key` or rebind it), before the iterator advances or the output column is assigned. The base loop passes `str(value)` straight into the call, so it never holds two keys at once; without this step the loop holds the previous key while the next `str(value)` is built, and a column of keys too large for the memo raises `MemoryError` where the base completes.

The memo stores only keys and the values `apply_code_set` returned or the reason text. Outputs are corpus codes and reasons are short fixed text, so the entry cap bounds them. Keys are the variable-size part, so the byte cap counts keys. Both dicts share one entry count and one byte counter.

The two `exc.code` reads and the reason f-string stay inside `run` (F29 inventory keys are file, function and expression; expected delta zero). Gen mode keeps the current loop untouched. The dicts are locals of one `run` call, so no state outlives the column. They hold string forms and output codes, never key material, so the secret-material census is unaffected.

Cost model: `rows x (iteration + isna + str + dict lookup, about 0.3 us) + stored distinct x (today's 21 us) + occurrences of unstored values x 21 us`. With the default caps, a column of short codes stores up to 65,536 distinct values, which covers every shipped corpus.

Cap sizing: 8 MiB is below the 24 MiB headroom in Codex's reproduction, and at 4 KiB per key it stores about 2,000 keys before closing. A short code key (`sys.getsizeof` about 50 to 60 bytes) reaches the entry cap first at about 3.5 to 4 MiB.

## 6. Placement, size and pinned surfaces

No new file. Public names added: none. Private names added: `_MEMO_MAX_ENTRIES`, `_MEMO_MAX_KEY_BYTES`.

| File | Lines now | Ceiling | Change |
|---|---|---|---|
| `execution/_strategies/_code_set.py` | 283 | 600 | memo, caps and one row-error site in the mask loop, about +35 |
| `docs/execution-backends.md`, `CHANGELOG` | - | - | wording |

Tests go in `tests/unit/execution/test_code_set_strategy.py` or a new sibling `tests/unit/execution/test_code_set_memo.py` if the strategy file would pass 600 lines (AT-1, AT-2, AT-5, AT-6), and a new `tests/perf/test_code_set_memo_perf.py` (AT-4).

Pinned surfaces: secret-material census, draw-site catalogue, F29 reason inventory, reason registry, module size, package fan-out and operator snapshot all have zero planned delta. A builder who sees a nonzero delta in any of them stops and reports. No baseline, census or allowlist refresh is part of this plan.

## 7. Defect classes

| # | Class | Where it applies | Structure that closes it | Proof | Mutation that must turn it red |
|---|---|---|---|---|---|
| 1 | Value-bearing output | memoized `RowError` reasons | the memo stores the existing code-only reason string; no new message. Existing value-bearing loader and E4 text is out of scope (candidate row CODE-SET-CORPUS-TEXT-HYGIENE) | AT-1 (reason equality) | M2 |
| 2 | Cleanup missing on an exit path | none added: the memo is two local dicts and two counters | no handle, file or key parameter; locals are freed on every exit, including a raise | n/a | n/a |
| 3 | State and concurrency | memo dicts and counters | locals of one `run` call; caps are read-only module constants | AT-1 (two calls, two namespaces, two corpora) | M3 |
| 4 | Route parity and silent fallback | four handler routes; the scalar fallback past a cap | every route runs the same loop; the fallback is the base scalar call, so over-cap output is the base output | AT-1, AT-6 | M7, M8 |
| 5 | Referential integrity | code_set payloads on FK-bearing tables | handler output is unchanged per value, so joins across rows and runs keep their codes | AT-1 (repeats split across chunks give equal codes) | M1 |
| 6 | Untrusted producer | customer column contents, including long or many distinct strings | memory added by the memo is capped by named constants; the loop holds at most one unstored key; no customer value reaches a message | AT-5, AT-6 (iii) | M8, M9, M10 |
| 7 | Check then use | the cap check against the insert | check and insert happen in the same step with the same `size`; the counter only grows | AT-6 (byte cap at exact boundary) | M9 |
| 8 | Weak tests | value parity passes before the change | call counts (AT-2, AT-6), the perf ratio (AT-4) and the memory bound (AT-5) carry fail-before or mutation kills | AT-2, AT-4, AT-5, AT-6 | M7, M8 |
| 9 | Refactor drift | the handler loop gains a memo and one row-error site | golden outputs captured on the base head, under three pandas option sets; gen loop untouched | AT-1 | M1, M6 |
| 10 | Frozen contract drift | full-frame handler output and error text (section 10) | the memo returns what the scalar call returned for the same key; the fallback is the scalar call; reason f-string kept verbatim | AT-1, AT-6 | M2, M8 |
| 12 | Error precedence | fatal and per-value errors | first occurrence calls the unchanged scalar function in row order | AT-2 | M7 |
| 11 | Unbounded resource growth | memo size on a high-cardinality column; a key held past its row | entry and byte caps, a memo that stays closed, then scalar fallback; `key` released after the store decision | AT-5, AT-6 | M8 to M11 |

Recurring-defect catalog: no new validation grammar, persisted type or scanner. The new caps are not raised caps: they are new limits on an internal cache, and passing them only falls back to today's path. No exception context is added (the memo stores strings). No value text is added to any log or message. Mutations run on the final head of the slice, head recorded.

## 8. Acceptance tests

AT-1 parity passes on the base head by design. AT-2, AT-4, AT-5 and AT-6 carry the fail-before or the mutation kills.

| ID | Test | Fail-before or kill |
|---|---|---|
| AT-1 | Golden parity against the base handler, captured on the S1 base head. Two boundaries. (a) At `CodeSetHandler.run`: one object column with `"1"`, `1`, `1.0`, `True`, `None`, `NaN`, `pd.NA`, a lone-surrogate string, and repeats of each; a float column; Int64 with NA; boolean extension; category; datetime64 with NaT; non-empty all-null; zero rows; shipped `icd10` plus one more shipped corpus; namespaces `cs`, another, and absent; `chapter_preserve` false and true, with an absent chapter and a sole-member bucket interleaved and repeated, plus a missing row and a success. Two handler calls in one process with different namespaces and corpora (M3). Gen mode on the same columns. (b) Route entries (full frame, chunked oracle with two chunks that split repeats, nested, sequential) with text columns only, `chapter_preserve` false, mask mode, since the chunked oracle declines numeric, gen and `chapter_preserve` shapes. Compare the returned pandas values, the original object type per failed row, pandas dtype, evidence in `ctx.code_set_corpora` and the ordered `RowError` list (index, column, trigger, reason). Compare the `pa.Table.from_pandas` schema only where the base output converts. Where the base conversion raises (the mixed-object chapter fixture keeps both `1` and `"1"` and raises `ArrowTypeError`), assert the memo output raises the same exception. Run under default pandas options, `mode.string_storage="pyarrow"` and `future.infer_string=True` | M1, M2, M3, M6 |
| AT-2 | Spy on `apply_code_set` inside the handler, default caps. Mask mode: exactly one call per distinct `str(value)` of non-missing cells, in first-occurrence order; zero calls for zero rows and for all-missing input. A column whose first non-null value triggers E4 raises the same exception class, code and message as base at the same call. Fatal precedence: a chapter corpus under a lone-surrogate namespace, with an absent-chapter row first and a valid draw second, records the same row errors as base before the same raise. A lone-surrogate namespace with all-missing input succeeds with zero calls (as base). Gen mode: one call per non-missing row (unchanged) | one call per row today; M7 |
| AT-4 | `perf` marker: 200,000 rows, 2,000 distinct codes, object column, `CodeSetHandler.run` end to end, mask mode, base loop and memo in the same process on the same sample. Require a ratio of at least 15x (ratio only, as the default gate runs `perf`). The PR records the measured ratio and the Dell numbers | about 1x today; M7 |
| AT-5 | Memory bound, default caps, mask mode, shipped `icd10`, `chapter_preserve` false, under `tracemalloc`. No process memory limit is set, so the test does not depend on the host. (a) 24,000 distinct built-in `bytes` cells of 4 KiB each in an object column, so `str(value)` builds a fresh 4 KiB key per row. Each run (base and memo) gets a fresh frame, because the handler replaces the column. The handler completes, its output equals the base output, and the memo run's peak minus the base run's peak is at most `_MEMO_MAX_KEY_BYTES` plus 2 MiB slack (dict tables and counters). (b) Zero-entry case: two rows, each a list holding one 16 MiB ASCII string, so neither key fits the byte cap and the memo stores nothing. The memo run's peak matches the base peak (within 1 MiB) and both rows return the base codes | (a) unbounded memo adds about 96 MiB; (b) about +16 MiB without step 6; M8, M10 |
| AT-6 | Equal output under and over the caps, with call counts. Column `[a, b, c, a, b, c, d, d]` with `a` and `c` valid codes, `b` a per-value failure (absent chapter under `chapter_preserve`) and `d` valid, with `a`, `b` and `c` of equal length so their `getsizeof` is equal. (i) Default caps: 4 calls. (ii) `_MEMO_MAX_ENTRIES = 2` by monkeypatch: `a` and `b` stored, the memo closes at `c`; calls are `a, b, c, c, d, d` (6). (iii) `_MEMO_MAX_KEY_BYTES` set to exactly `getsizeof(a) + getsizeof(b)`: same calls as (ii), proving the boundary is inclusive and a failed key counts toward bytes. (iv) Both caps at 0: one call per non-missing row. (v) Spare bytes: column `[a, b, c, d, d]` with `_MEMO_MAX_KEY_BYTES` set to `getsizeof(a) + getsizeof(b) + getsizeof(d)`, so spare bytes remain after `a` and `b`; `c` is an oversized string whose `getsizeof` passes the spare bytes, so the memo closes at `c`; `d` is short and would fit the spare bytes. Both `d` rows call the scalar function (5 calls). In every case the output, the `RowError` list and failed objects equal the base handler's | M8 (calls drop to 4 in ii to iv), M9 (iii calls drop), M11 (v drops to 4 calls) |

Existing code_set tests (pin, swap, mismatch, evidence, quarantine, `when:` preflight) stay green unchanged.

## 9. Named mutations

| ID | Mutation | Must turn red |
|---|---|---|
| M1 | key the memo by the raw object instead of `str(value)` | AT-1 (`1`, `1.0`, `True` collide) |
| M2 | memoize the first failed row's object and reuse it for later rows | AT-1 (`1` and `"1"` both fail with equal string forms; the second row must keep its own `"1"`) |
| M3 | lift the memo to module scope | AT-1 (two calls, different namespaces and corpora) |
| M6 | apply the memo in gen mode | AT-1 gen case |
| M7 | remove the memo hit path (call per row) | AT-2, AT-4 |
| M8 | remove both caps (unbounded memo) | AT-5 (peak), AT-6 (call counts) |
| M9 | drop the byte cap, or stop counting failed keys toward it | AT-6 (iii) |
| M10 | keep `key` bound across iterations (skip step 6) | AT-5 (b) |
| M11 | let the memo reopen after closing (keep trying to store later, smaller keys) | AT-6 (v) |

M4 and M5 belonged to S2 and go to its re-plan.

## 10. Frozen contracts

- The full-frame handler output is the reference and does not change. The memo returns exactly what the scalar call returned for the same key, and the fallback is the scalar call, so output is byte-identical under and over the caps. AT-1 and AT-6 check it.
- Error text is unchanged.

## 11. Pre-mortem

- A builder iterates with `source.tolist()` or `to_numpy()` for speed. String forms can differ from `Series.__iter__` (numpy scalar vs Python scalar boxing). Keep the existing iteration. AT-1's float, Int64, bool, category and datetime columns catch a change.
- A builder binds the caps as default arguments or reads them once at import. AT-6's monkeypatch then has no effect and (ii) to (iv) fail.
- A builder adds eviction to "use the cap better". Out of scope; the stop-inserting rule keeps the loop simple and the output is the same either way.
- A high-cardinality column with long values closes the memo early and runs at today's speed. That is the intended trade.
- `sys.getsizeof` differs by Python build. The AT-5 bound uses the same measure as the code, plus slack for dict overhead, so it holds on every supported version.

## 12. Slices

| Slice | Content | Size | Risk | Gate |
|---|---|---|---|---|
| S1 (merged, engine #808) | Bounded handler memo (5.1), AT-1, AT-2, AT-4, AT-5, AT-6, M1 to M3, M6 to M11. Docs and CHANGELOG line | half a builder-day plus gate | R2 | Codex and Dennis; T1 code_set tests plus F29 and census sentries (expected zero delta) |
| S2 | Out-of-core admits code_set only where its key matches the oracle's (section 14) | about one builder-day plus gate | R2 | Codex and Dennis; T1 per 14.12; T3 full suite at merge (reason registry is a frozen surface) |

S1 build evidence: the S1 build PR must show each acceptance test red, then green (AT-1 by its mutations, since its parity passes on base), and must show M8 and M9 red. Codex reviews the code against those gates.

### S2 inputs (kept as the record; the plan is section 14)

Rev 6 left S2 for a fresh plan. The re-plan must start from these Codex r3 findings, verified at plan head `8873326ee`:

1. Loader-backed sources. Route selection sees `ctx.caller_sources` only (`_pipeline_context.py:519`), so a job with `source_loader` and `source_loader_schemas` gets an empty proof, and a forced run (loader path at `_pipeline_route_exec.py:294`) refuses a supported text job. The schemas exist in `SourceFacts.schemas` (`pipeline/_routing_facts.py:104`).
2. One proof for every consumer. Capacity (`capacity.py:362`, `:430`), the job estimate (`_job_estimate.py:164`) and transform admission (`_transforms_admission.py:382`) call `out_of_core_admission` without the proof, so capacity and estimates can disagree with execution.
3. Prove on the schema pandas actually sees, before staging. Declared casting runs `pre_mask` before pandas (`_pipeline_full_frame.py:164`) and rebuilds the table, dropping metadata (`declared_casting/_boundary.py:263`), so a raw-schema proof can refuse a valid job. The public out-of-core runner calls `run_staged` before `run_preflight` (`_runner.py:194`, `declared_casting/_stream.py:288`), so staging can start before a refusal.

Also carried to the re-plan from rev 5: the section 1 int64 witness and the Codex r2 `double[pyarrow]` reproduction as acceptance cases; AT-3 placement in `tests/parity/test_ooc_code_set_arrow.py` (238 lines) rather than `test_out_of_core_group_c_parity.py` (825 lines); the `_compat.py` size limit (585 of 600).

Until S2 lands, the route-dependent out-of-core output in section 1 stays as it is on main. Section 14 is the S2 plan.

## 13. Owner questions and deferred items

In vault `OWNER-QUESTIONS.md`:

- CS-Q1 (Arrow per distinct vs Rust kernel): superseded. The Python memo keeps byte-identical output; no Rust kernel.
- CS-Q3 (gen mode per row in V1): unchanged, recommended yes.
- CS-Q4 (F29 keys): withdrawn; no F29 delta.
- CS-Q5 (kind default): the native code_set operator moves to 1.x, and code_set is a named exception on the run card. Recommended yes.
- Candidate row CODE-SET-CORPUS-TEXT-HYGIENE under "V1 candidate rows" (Codex r2 findings 5 and 6, plus the rev 4 loader and message items).

V2-LOG:

- Native `code_set` operator on the unified slice and chunked step. Preconditions found in the rev 1 to 4 reviews: prove the pandas interpretation per column and per later manual chunk; match pandas string storage width (`large_string` under `mode.string_storage="pyarrow"` or `future.infer_string`); share distinct selections across bounded chunks and size the mapped output against the 32-bit offset limit; a typed fatal path past unified retry; F29 producer review for any rebuilt `PlanCompileError`; strategy-specific chunked veto tests.
- Hoisted, boxed key per handler call or batch (cuts about 15 us per distinct). Requires lazy derivation on the first draw, plus a census rehome and draw-catalogue re-pin.
- Arrow front for Arrow-backed text Series in the handler.
- Memo eviction (LRU or frequency) for columns that close the memo early.
- Out-of-core admission of null-free integer code columns (with or after the S2 re-plan).
- Out-of-core output type: an all-missing string payload is fixed `string` while the full frame gives Arrow null; a nonempty payload can serialize as `large_string` under `future.infer_string=True` while out-of-core declares `string` (existing).
- Out-of-core `code_set_map` builds one `pa.string()` array per batch; payloads are bounded by `batch_rows` (existing).
- One corpus resolution per run for `when:`-gated and nested code_set: `preflight` resolves and discards, then `run` resolves again (existing).
- Chunked oracle leg: per-chunk pandas metadata is not checked against the first chunk (existing).
- A native code_set tenant on the sequential FK route.
- Merge the two `code_set_corpora` aggregators (`execution/_chunked_code_set.py`, `execution/_chunked_output_sink.py`).

## 14. S2: out-of-core admits code_set only where its key matches the oracle's (rev 11)

Source anchor for this section: engine main `2a3515db3` (2026-12-02). Line counts and paths below are from that commit. Paths without a prefix start at `src/decoy_engine/`.

### 14.1 Frame and evidence

Out-of-core masks code_set in `execution/out_of_core/_mask_group_c._code_set_array` through `kernel/_code_set.code_set_map`. It builds the key from the physical Arrow value: `str(value)` of `_array_to_pylist`. The full-frame oracle builds the key from the value pandas reconstructs. The two keys differ when pandas changes the value on conversion.

Probe, engine main `2a3515db3`, Mac node, default pandas options, shipped `icd10`, namespace `cs`, an FK job (hash key, code_set payload on parent and child), `PandasExecutionAdapter.run` against `run_fk_out_of_core`. The gate admitted every case.

| Payload Arrow type | Full frame | Out-of-core | Same |
|---|---|---|---|
| int64 `[1, null, 2, 1]` | `B34.9, None, P07.30, B34.9` | `N39.0, None, E11.65, N39.0` | no |
| int64 `[1, 3, 2, 1]` | `N39.0, R51.9, E11.65, N39.0` | same | yes |
| float64, bool with null, string, large_string, dictionary of string, date32, timestamp(us), decimal128(5,2) | | | yes |

The cause is the pandas conversion. pyarrow's pandas integration guide says `to_pandas` turns an integer column that holds a null into float64, unless a types mapper asks for a nullable dtype. So the oracle key is `"1.0"` and the out-of-core key is `"1"`. A null-free integer column stays int64 in pandas, so both keys are `"1"`. The engine already treats the same ambiguity as a defect class: `execution/_guards.reject_null_bearing_int` refuses integer-with-null under `truncate` and `categorical`, and the chunked code_set gate (`execution/_chunked_code_set.py:80` to `:88`) admits string sources only for the same reason.

### 14.2 Is S2 needed for V1

The row asks for speed. S1 gives it on the handler routes, and out-of-core was already once per distinct value (B6). On speed alone the row is met.

S2 is still a V1 fix under the "function break" bar. The out-of-core gate says code_set is admitted only for shapes it "reproduces byte-for-byte" (`out_of_core/_compat.py:47`). For an integer code column with a null, it does not. A large FK job auto-routes to out-of-core; the same job on a smaller extract runs full frame. The same source code, under the same key, then masks to two different codes, and extracts masked on different days stop joining on that column. Nothing leaks: both outputs are corpus codes. The fix is small. If the owner rules this is not V1, close the row now and move S2 to 1.x as written (S2-Q1).

### 14.3 Established solutions

- Admit by proven type before execution. Query engines check types in the analyzer or binder, before a physical plan is chosen (Spark Catalyst analyzer, DuckDB binder). The engine does this for out-of-core `faker`: a source-type gate on the `source_types` channel at routing and preflight (`_compat._faker_conditional_rejection`), with a fail-closed backstop in the kernel (`out_of_core/_faker_native.decide_table`). S2 uses the same channel and the same pattern.
- Prove null-freedom from metadata, then scan only where metadata is missing. `out_of_core/_null_int_guard` already reads Parquet footer null counts and streams one column only when a footer has no count. S2 reuses it.
- No second interpretation. Rev 5 showed that teaching out-of-core to reproduce pandas key text fails in many small ways. S2 does not change the key. It sends a column whose key could differ to a route that runs the oracle.

Rejected alternatives:

- Change the oracle key (for example, key on the Arrow value on every route). That changes the bytes of existing full-frame output for every integer-with-null code column. Full frame is the reference (section 10).
- Add code_set to `reject_null_bearing_int`. That refuses the job on every route, full frame too, where it runs correctly today.

### 14.4 Guarantee and non-goals

After S2:

1. One predicate decides which code_set sources a route may read by Arrow value: `code_set_source_admitted` in the new module `execution/out_of_core/_code_set_source.py`, exported from `execution.out_of_core`. The chunked gate and the out-of-core gate both call it.
2. Out-of-core masks a code_set column only when the predicate admits it: an Arrow `string` or `large_string` source, or an integer source whose null count is proven zero. For such a column the out-of-core output values equal the full-frame output values.
3. Any other code_set column that out-of-core masks is declined with `out_of_core_code_set_source_not_text`. A column whose type or null count is unknown is declined for an `auto` job. An `auto` job reroutes to sequential or full frame, which run the oracle handler. A forced out-of-core job is refused with that code, after a scan has had the chance to prove null-freedom. An FK-child column that the join resolves is not masked by the code_set kernel, so it is not checked (as `null_bearing_int_candidates` does today).
4. If a batch reaching the out-of-core kernel is not admitted by the same predicate (a non-text, non-integer batch, or an integer batch holding a null), the run aborts with the same code and the sink commits no output.

Non-goals: admitting other shapes (float64, date32, timestamp, decimal, bool and dictionary of string all matched in 14.1, but each needs its own proof under every pandas option set); widening the chunked route (its behaviour does not change); out-of-core output type differences (V2-LOG, section 13); refusing before declared-casting staging (14.13); capacity and job-estimate source facts (14.13); any change to full-frame, sequential or handler output; any change to `Plan`, `Plan.column_shapes` or plan serialization.

### 14.5 Behaviour

The predicate:

```
code_set_source_admitted(arrow_type, *, null_free: bool) -> bool
    pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type)
    or (pa.types.is_integer(arrow_type) and null_free)
```

Dictionary of string is not admitted. The chunked gate already declines it, and it stays declined on both routes (V2).

Declared columns (F06). For code_set, compile accepts only `logical_type: string` (`plan/_checks_declared_casting.py:66`); any other declared type fails compile with `declared_type_strategy_incompatible` before a route is chosen. So a declared code_set column reaches the gate as a string after the cast, and the gate admits it from `plan.declared_casting` whatever its raw source type. This matters only for a raw type that is not text, which is a binary-input string contract. The builder checks whether such a contract compiles for code_set. If yes, AT-11 covers it and M18 stays. If no, the declaration branch is dead: the builder drops it and M18, and says so in the PR.

Out-of-core gate, in `_group_c_conditional_rejection`, after the existing mode and `chapter_preserve` check. It skips a node that has a relationship parent (`relationship_graph.parents_of(node.table, node.columns)`): the join resolves that column and `mask_batch` skips it (`out_of_core/_mask.py:421` to `:423`). For each other code_set node:

| Fact | Gate result |
|---|---|
| declared in `plan.declared_casting` | admit (compile allows only `string`) |
| `source_types` has the column | `code_set_source_admitted(type, null_free=(table, column) in null_free_columns)`; reject when false |
| `source_types` is None (the caller passes no source facts: capacity, job estimate, transforms note) | admit; these are reports, the run decides (14.13) |
| `source_types` is given but lacks the column (a `source_loader` table, or a descriptor table absent from `caller_sources`) | `unknown="decline"` (routing, `auto`): reject. `unknown="defer"` (routing, forced): admit; the preflight decides with the loaded schema |

Where the facts come from. S2 adds no second channel. `null_free_columns` is built in the same two places as `source_types`, by one helper next to the existing stats code:

| Place | `source_types` (existing) | `null_free_columns` (new) |
|---|---|---|
| routing, `_pipeline_routing_signals.out_of_core_routing_signals` (`:271`), used by all five routing callers | `_source_arrow_types(caller_sources)` | `null_free_int_columns(work, caller_sources, scan=forced)`: resident `pa.Table` null count, or `LazySource.column_null_counts()` from the footer; with `scan=True` also the one-column stream `_lazy_has_null` uses when a footer has no count |
| runner preflight, `_preflight.run_preflight` (`:71`) | schema read | `null_free_int_columns(work, sources, scan=True)` |

`out_of_core_routing_signals` and `out_of_core_admission` gain a keyword `forced: bool = False`. Callers that pass it: `_pipeline_routing_signals.resolve_execution_route` (the live `run_pipeline` caller at `:552`) passes `forced=(execution_mode == "out_of_core")`. The stream precheck at `pipeline/_stream.py:215` passes `forced=True`: `_pipeline.py:285` to `:286` turns `stream` into `auto`, and the forced override at `:235` comes after the precheck, so the precheck itself must scan. The physical callers pass it when they compile for a forced request. `_pipeline_routing.py:219` has no `execution_mode` and keeps the default. `forced=True` sets `scan=True` and `unknown="defer"`. Every other call keeps the default: no scan, decline on unknown. So an `auto` job is admitted only on proven facts, and a forced job is not refused at routing (`_pipeline_routing.py:375`) over a fact the scan could prove. The scan costs one column read, only for a forced run, only for an integer code_set column whose footer has no null count.

`null_free_int_columns` lives in `out_of_core/_null_int_guard.py` and reuses `_lazy_has_null` and its per-table footer cache. It looks only at masked code_set columns (same parent filter) whose source type is an integer.

Routing and preflight can differ in one direction only: an `auto` routing call declines what the preflight could prove. That never turns an admitted job into a refusal.

Kernel backstop, first line of the `_code_set_array` try block: `code_set_source_admitted(values.type, null_free=values.null_count == 0)`. If false, raise `ExecutionError(out_of_core_code_set_source_not_text)`. A column whose footer said zero nulls but which holds one makes that batch raise, so the whole run aborts and nothing is published.

Chunked: `_chunked_code_set._unsafe_cols_in_schema` calls `code_set_source_admitted(type, null_free=False)` in place of `_SAFE_CODE_SET_SOURCE_CHECKS`, which is deleted. It imports from `decoy_engine.execution.out_of_core`; if that import makes a cycle at load, the import goes inside the function. The existing missing-field check stays. Chunked behaviour is unchanged (string and large_string admitted, all else declined). Admitting null-free integers on chunked needs per-chunk stats and is V2.

### 14.6 Decline and error codes

| Code | Where | Status |
|---|---|---|
| `out_of_core_code_set_shape_unsupported` | gate and kernel, gen mode or `chapter_preserve` | unchanged |
| `out_of_core_code_set_source_not_text` | gate (routing, physical shadow, stream route, preflight) and kernel backstop | new, `reasons.runtime.OUT_OF_CORE_CODE_SET_SOURCE_NOT_TEXT` |
| `out_of_core_code_set_row_error_unreachable` | kernel | unchanged |

Two fixed texts, both in `_code_set_source.py`. `{column}` is the column name string (`node.columns[0]`), never a tuple repr. `{kind}` is the Arrow type, or `declared <logical_type>`, or `integer with nulls`.

- Decline text, carried by the gate's `OutOfCoreRejection`: `"code_set column {column} in table {table} is {kind}; out-of-core reads text and null-free integer code columns only. An auto run masks it on the sequential or full-frame route."` It is true wherever it is shown, including a forced run that prints the gate message.
- Refuse text, raised by the preflight's code_set check and the kernel backstop: `"code_set column {column} in table {table} is {kind}; this out-of-core run is refused before any output is written. Run it in auto mode, or store the column as text."`

So the preflight raises the refuse text, not the generic `compat.message()`, it runs the code_set check before the generic compat raise at `_preflight.py:77` to `:81`: a code_set rejection raises `ExecutionError(OUT_OF_CORE_CODE_SET_SOURCE_NOT_TEXT, refuse text)` itself. No cell value, corpus value or key appears in either text.

Observables. Each AT asserts through one of these, never through a field the code does not have:

| Path | What the test reads |
|---|---|
| routing admission | `out_of_core_admission(...)` returns `(accepted, primary_code)`: assert `accepted is False` and `primary_code == "out_of_core_code_set_source_not_text"` |
| decline text | `check_out_of_core_compatibility(...)` with the source facts: the `OutOfCoreRejection.message` of that code |
| forced `run_pipeline` refused at routing | `ConfigError` code `out_of_core_ineligible`; its message names the reject code, not the column (`_pipeline_routing.py:375`) |
| `auto` fallback | the route taken (`sequential` or `full_frame`) and the output equal to forced `full_frame`. Run telemetry is not used: it records only a transforms decline |
| physical shadow | `compile_physical_plan` in `auto`: the plan is not out-of-core. A forced compile raises before `_assert_ooc_rejected` gets a plan, so it is not used |
| preflight and kernel | `ExecutionError` code `out_of_core_code_set_source_not_text` with the refuse text |

The row-threshold witnesses (AT-7, AT-9c) turn byte-estimate routing off, so only `out_of_core_threshold_rows` picks the route.

### 14.7 Failure modes

| # | Case | Result |
|---|---|---|
| F1 | integer column with a null (the 14.1 witness) | declined; the output is the oracle's |
| F2 | null-free integer column, footer or resident stats prove zero nulls | admitted; runs out-of-core as today; output equals the oracle (AT-8) |
| F3 | integer column whose footer has no null count | `auto`: declined at routing (reroute). Forced: scanned at routing and at preflight; runs if null-free, refused with the code if a null is found (AT-9b) |
| F4 | footer says zero nulls but the data holds one (a lying or stale footer) | kernel backstop aborts the run with the code; no output is committed (AT-14) |
| F5 | other typed shapes (float, bool, date, timestamp, decimal, `null`, nested, dictionary of string) | declined; slower route, oracle output; widening is V2 |
| F6 | `source_types` lacks the column at routing (a `source_loader` table, or a descriptor table absent from `caller_sources`) | `auto`: declined, so the job reroutes and completes (AT-9c). Forced: admitted at routing; the preflight decides with the loaded schema and refuses a non-admitted column before any sink write. An `auto` loader text job loses out-of-core; using loader schemas at routing is 1.x (14.13) |
| F7 | F06 declaration | judged by the declared type from the plan, at every consumer that has the plan; `string` admits, others decline |
| F8 | capacity or job estimate pass no source facts | they admit a code_set column on plan shape alone, as they do for faker today. They are reports; the run's routing and preflight decide. 1.x follow-up (14.13) |
| F9 | a batch type differs from the proven type (file schema drift) | kernel backstop aborts; no output. `auto` jobs with per-table transforms already skip out-of-core (`_transforms_admission`) |
| F10 | text from a CSV source | CSV is read resident, never by `LazySource` (Parquet only), and the CSV reader builds text columns |
| F11 | a large FK job that only out-of-core could hold, with an integer-with-null code column | declined; the existing size gates then pick sequential or reject before read, naming the decline. Today that job runs with route-dependent codes. S2-Q2 |
| F14 | a single-column FK-child code_set column holding a null (resolved by the join, not masked) | skipped by the gate and the preflight check, as by the null-int guard today; a forced job that works today keeps working (AT-15) |
| F12 | message carries a value | fixed texts only (AT-12) |
| F13 | `_compat.py` passes its 600-line limit (595 now) | the change there is a keyword and a call, at most 5 lines; the logic lives in the new module. `ruff format` can wrap a long call or signature onto extra lines, so the builder counts lines after formatting. If it does not fit, the builder stops and reports. No census entry, no trimming of unrelated lines |

### 14.8 Design and placement

New module `execution/out_of_core/_code_set_source.py`, about 70 lines, at most 150, exported from `execution/out_of_core/__init__.py`. It is not a direct `execution/` module because that package is pinned at 101 direct modules (`tests/sentry/layout/test_package_fanout.py:32` to `:34`).

- `code_set_source_admitted(arrow_type, *, null_free)`: the one predicate (14.5).
- `code_set_source_rejection(node, plan, source_types, null_free_columns)`: `None`, or the `OutOfCoreRejection` with the decline text. It imports `OutOfCoreRejection` inside the function, so `_compat` and this module do not import each other at module load.
- `refuse_text(...)`, `decline_text(...)`: the two texts of 14.6.

The docstring cites 14.3 (analyzer-time type admission; the faker B4 gate; the null-int guard), as the engine CLAUDE.md rule asks.

Why `null_free_columns` is a second argument and not part of `source_types`: `source_types` is a schema read and its values are Arrow types, which faker reads too. A null count is a data fact with a different cost (a footer read, and at preflight possibly a column scan). Folding it into the type map would change faker's channel. It is built in the same function, at the same two call sites, from the same sources, so there is still one place per consumer that holds source facts.

| File | Lines now | Ceiling | Change |
|---|---|---|---|
| `execution/out_of_core/_code_set_source.py` | new | 600 | about +70 |
| `execution/out_of_core/__init__.py` | - | 600 | one export |
| `execution/_chunked_code_set.py` | 315 | 600 | the predicate replaces `_SAFE_CODE_SET_SOURCE_CHECKS`; about 0 net |
| `execution/out_of_core/_compat.py` | 595 | 600 | `null_free_columns` keyword, passed to `_group_c_conditional_rejection`, one call; at most +5 after `ruff format` |
| `execution/out_of_core/_null_int_guard.py` | 60 | 600 | `null_free_int_columns`; about +20 |
| `execution/out_of_core/_mask_group_c.py` | 546 | 600 | backstop; `_code_set_array` gains `table` and `column` keywords for the text; about +8 |
| `execution/out_of_core/_preflight.py` | 94 | 600 | build `null_free_columns`, code_set check before the generic raise; about +10 |
| `execution/_pipeline_routing_signals.py` | 613 | 633 (census) | `null_free_columns` and `forced` keywords, facts built next to `_source_arrow_types`; about +10 |
| `execution/pipeline/_stream.py`, `execution/physical/_live_inputs.py`, `execution/physical/_snapshot.py` | - | - | pass `forced` (14.5); one argument each. `_pipeline_routing_signals.py:552` is in the row above |
| `reasons/runtime/_part1.py` | 447 | 600 | one reason, about +4 |
| F29 | - | - | no fixture edits (see below) |
| `docs/execution-backends.md`, `CHANGELOG` | - | - | code_set out-of-core row: text and null-free integer; Changed line |

F29. The new reason is registered with `since=UNRELEASED` (`reasons/_types.py:23`), as other unreleased codes are. The builder edits none of the four fixtures (`reason-baseline.json`, `reason-manifest-v1.json`, `producer-inventory.json`, `reason-registry-release.json`): the baseline is SHA-pinned (`tests/unit/test_reason_registry.py:232` to `:237`) and the other files are release snapshots. The producers are the two explicit raises: the preflight code_set raise and the kernel backstop. The generic dynamic raise at `_preflight.py:77` is unchanged. No line-number regeneration (`tests/sentry/_reason_baseline.py:233` to `:243`). If a sentry still asks for a fixture edit: stop and report.

Tests:

- `tests/parity/test_ooc_code_set_source.py` (new): AT-7, AT-8, AT-9, AT-11, AT-14, AT-15.
- `tests/parity/test_ooc_code_set_arrow.py` (238 lines): AT-10, AT-12.
- `tests/unit/execution/test_code_set_source.py` (new): AT-13.
- Plan-required change to an existing test: `tests/parity/test_out_of_core_group_c_parity.py:668` (`test_ooc_withholds_stamp_for_all_nan_float_column_matching_oracle`) forces out-of-core on an all-NaN float64 code_set column. After S2 that column is declined. The test changes to: the forced run is refused with the code, and an `auto` run on the fallback route keeps the evidence assertion (no stamp, equal to the oracle). No other existing test assertion changes.

Pinned surfaces: secret census, draw-site catalogue, operator snapshot, package fan-out (`execution/` stays at 101 direct modules), the four F29 fixtures and `Plan` serialization have zero planned delta.

### 14.9 Byte-identity rule against the oracle

For every job the gate admits, each code_set column's out-of-core output values equal `PandasExecutionAdapter.run` output values for the same plan, sources and key. Compare with the existing `_assert_value_equal` fold (NaN to None), at `batch_rows` None, 2 and 1, under default pandas options, `mode.string_storage="pyarrow"` and `future.infer_string=True`. Output Arrow types are compared only where they match on base today; the known type differences stay in V2-LOG.

For every job the gate declines, the route that runs is sequential or full frame, which call the oracle handler. AT-7 checks the output equals forced full frame.

### 14.10 Acceptance tests

| ID | Test | Proves | How it can fail |
|---|---|---|---|
| AT-7 | The 14.1 witness (int64 with a null) through `run_pipeline`, `auto`, with `out_of_core_threshold_rows` low enough to want out-of-core and byte-estimate routing off. Two sources: resident `pa.Table`, and Parquet through a config descriptor (lazy, footer stats on). Assert the route is not out-of-core, `out_of_core_admission` returns `(False, "out_of_core_code_set_source_not_text")`, and the code_set output equals the forced `full_frame` run | the defect is gone end to end, on resident and lazy sources | red on base (routes out-of-core, `N39.0` where full frame gives `B34.9`). M12 |
| AT-8 | Admitted sources: `string`, `large_string`, and null-free int64 (resident, and lazy Parquet with footer stats), under the 14.9 grid: gate admits, out-of-core runs, values equal the oracle | no regression; null-free integer jobs keep out-of-core | passes on base by design; M13 and M19 turn it red |
| AT-9 | Consumers agree. For int64-with-null, null-free int64 and string jobs: `out_of_core_admission`, `compile_physical_plan` in `auto`, the `pipeline/_stream` force check and `run_preflight` agree (decline, admit, admit), read through the 14.6 observables. Forced loader case: `source_loader` plus `source_loader_schemas`, forced `out_of_core`: a string code column runs and matches full frame (Codex r3 #1); an int64-with-null column is refused at preflight with the code and the refuse text, and the sink has no committed output | routing, shadow and preflight cannot disagree on a job they all see; a forced loader text job is not refused | M17 (the forced loader text job is refused) |
| AT-9b | Forced, no footer stats. Two Parquet files written without statistics, several row groups each: (a) null-free int64 code column; (b) the only null in the last row group. `auto`: both declined at routing. Forced `run_pipeline` (through `resolve_execution_route`): (a) runs out-of-core and equals full frame; (b) is refused with the code before any sink write. Stream: a valid FK `stream` job on file (a) passes the `pipeline/_stream.py:215` precheck, runs out-of-core and equals full frame | a forced run can prove an unknown null count, and the scan reads to the end | M20 (no scan when forced: (a) is refused at routing, and the stream job is refused at the precheck); a scan that stops early: (b) runs |
| AT-9c | `auto` with unknown facts completes. A large resident FK parent table that wants out-of-core by rows, plus (a) a `source_loader` child with an int64-with-null code column, and (b) a descriptor table given profile rows but absent from `caller_sources`, read through a `source_loader` (needed when the table is not in `caller_sources`, `_pipeline_sources.py:164`), with an int64-with-null code column. Assert `out_of_core_admission` declines with the code, the job completes on the fallback route, and output equals full frame | `auto` admission is conservative; no `auto` job fails at preflight over code_set | M17' (unknown admits in `auto`: the job fails at preflight) |
| AT-10 | `_code_set_array` on int64 with a null, float64, `null` and dictionary-of-string arrays raises `ExecutionError` with the code and refuse text; on `string`, `large_string` and null-free int64 it returns the B6 output | the backstop holds when the gate is skipped | M14 |
| AT-11 | Declarations. A text code column with `logical_type: string` is admitted and equals full frame. A code_set column with `logical_type: integer` fails compile with `declared_type_strategy_incompatible`, as on base. If a binary-input string contract compiles for code_set: a binary source with that declaration is admitted and equals full frame | the proof uses the type pandas sees after casting (Codex r3 #3) | M18, only when the binary case exists (14.5) |
| AT-12 | Value-free texts. An int64 payload holding `94310417` and a null. The `OutOfCoreRejection.message` from `check_out_of_core_compatibility` is the decline text; the preflight and kernel `ExecutionError` messages are the refuse text. Each contains no `94310417` and names the column as a bare string (no `(` `'` tuple repr). The forced routing `ConfigError` contains no `94310417` | no value in a message; each text is true where it is shown | a builder adds the value, a tuple repr, or one text for both |
| AT-13 | One predicate. Table-driven over string, large_string, dictionary of string, int64 (`null_free` true and false), uint8, float64, bool, date32, decimal and `null`: `code_set_source_admitted` gives the 14.5 answer; `_chunked_code_set.unsafe_code_set_source_columns` gives the same answer as `code_set_source_admitted(..., null_free=False)` for every type; `_SAFE_CODE_SET_SOURCE_CHECKS` no longer exists | both routes judge a source type the same way | a second list is kept or reintroduced; chunked starts admitting integers |
| AT-14 | Backstop end to end. A Parquet FK job, int64 code column, the only null in a row after the first batch, `batch_rows` small enough for several batches, through `run_fk_out_of_core` with a `ParquetTransactionalSink`. The gate and preflight are made to admit (monkeypatch `null_free_int_columns` to report the column null-free, which stands for a stale footer). Assert, with a spy on `_code_set_array`: the kernel ran at least one batch before the raise; `ExecutionError` with the code; the sink target holds no committed file | a gate gap aborts the run with nothing written, and the abort is the kernel's, not an early preflight refusal | M14; a backstop placed after the first sink write |
| AT-15 | FK-child exemption. A single-column FK child whose code_set column is also the FK column, holding an int64 null, resolved by the join. Forced out-of-core runs as on base and equals full frame; `out_of_core_admission` admits | S2 does not refuse a working forced job over a column the kernel never reads | M21 |

Existing code_set out-of-core tests (`test_ooc_code_set_arrow.py`, `test_out_of_core_group_c_parity.py` except the one change in 14.8, `tests/physical/test_shadow_ooc_groupbc.py`) and chunked code_set tests stay green unchanged. The out-of-core ones pass no source facts and use string payloads, so the gate admits and the backstop passes.

### 14.11 Named mutations

| ID | Mutation | Must turn red |
|---|---|---|
| M12 | admit every type (drop the predicate call in the gate) | AT-7, AT-9 |
| M13 | decline every code_set column | AT-8 |
| M14 | remove the kernel backstop | AT-10, AT-14 |
| M17 | treat a missing `source_types` entry as a decline when forced | AT-9 loader text case |
| M18 | ignore `plan.declared_casting` (kept only if the binary case exists) | AT-11 |
| M19 | admit integers only when text (drop the `null_free` branch) | AT-8 null-free int64 |
| M20 | routing ignores `forced` (no scan, decline on unknown) | AT-9b (a) |
| M17' | `unknown` admits in `auto` | AT-9c |
| M21 | drop the FK-child skip in the gate | AT-15 |

M15 and M16 from rev 8 are withdrawn: S2 no longer touches `build_column_shapes`, capacity or the job estimate. Mutations run on the final head of the slice, head recorded.

### 14.12 Slice

| Slice | Content | Allowed files | Size | Risk | Gate |
|---|---|---|---|---|---|
| S2 | 14.5 to 14.8 | the table in 14.8, the three test files, and the one change in `tests/parity/test_out_of_core_group_c_parity.py` | about +150 source lines, +500 test lines; about one builder-day | R2 | Dennis, then Codex. T1: `pytest -q tests/parity/test_ooc_code_set_source.py tests/parity/test_ooc_code_set_arrow.py tests/parity/test_out_of_core_group_c_parity.py tests/unit/execution/test_code_set_source.py tests/physical/test_shadow_ooc_groupbc.py tests/sentry/layout/test_package_fanout.py tests/sentry/test_module_size.py tests/unit/test_reason_registry.py tests/unit/test_reason_release_pin.py`, plus the chunked code_set tests and `tests/unit/execution/test_pipeline_routing.py`. T3 full suite before merge: the reason registry is a frozen surface (testing.md escalation) |

Build evidence in the PR: AT-7, AT-9 (int-with-null and loader cases), AT-9b (b), AT-9c, AT-10, AT-12 and AT-14 red on base, then green; AT-8 and AT-13 green on base where they can be (AT-13's no-second-list check is red on base) and red under M13 and M19; every listed mutation red; the 14.1 probe re-run at the head.

### 14.13 What stays V2 (1.x)

- Admitting the other shapes that matched in 14.1: float64, bool, date32, timestamp, decimal, dictionary of string. Each needs the 14.9 grid and its own AT. Chunked admission of null-free integers needs per-chunk stats.
- Capacity, job estimate and transforms decline note pass no source facts, for faker and code_set alike. Give them the same `source_types` and `null_free_columns` from the profile in one follow-up for both strategies (it also closes the faker gap).
- Loader schemas at routing. Routing sees `caller_sources` only, so an `auto` loader code_set column is declined even when it is text (F6).
- Refusal before declared-casting staging. `run_fk_out_of_core` stages declared sources before `run_preflight` (`_runner.py:194` to `:202`). This holds for every preflight refusal (faker too), not only code_set. The staged copy is in a `ScratchArena` that `run_staged` removes on every exit (`declared_casting/_stream.py:285`), so a refusal leaves no copy. The cost is wasted work.
- The native code_set operator and the rest of section 13's V2-LOG.

### 14.14 Codex r3 findings, resolved

| Codex r3 | Resolution |
|---|---|
| 1 loader-backed sources get an empty proof; a forced text loader job is refused | rev 10: a missing `source_types` entry admits at routing only for a forced run; the preflight proves with the loaded schema (AT-9). `auto` declines on unknown facts (AT-9c, F6) |
| 2 capacity, estimate and transforms admission call the gate without the proof | routing, the physical shadow, the stream route and the preflight share one proof on one channel (AT-9). Capacity, estimate and the transforms note stay plan-only, like faker today; they are reports, not execution. 1.x follow-up for both strategies (14.13). This is a narrower resolution than rev 8's and is stated as such |
| 3a prove on the schema pandas sees, after declared casting | compile admits only `logical_type: string` for code_set; the gate admits a declared column from `plan.declared_casting`; AT-11 |
| 3b staging starts before a refusal | not code_set specific; the arena is removed on every exit; 14.13 |
| rev 5 carry-overs: int64 witness, `double[pyarrow]` reproduction | the int64 witness is AT-7. The `double[pyarrow]` case is a float column: declined, so it runs on the oracle route |
| AT placement in `test_ooc_code_set_arrow.py`; `_compat.py` size | 14.8, F13 |

### 14.15 Owner questions

- S2-Q1. Is a route-dependent code for an integer code column with nulls a V1 defect? Recommended yes, and build S2 (about one builder-day). If no: close CODE-SET-NATIVE now on S1 and move section 14 to 1.x unchanged.
- S2-Q2. After S2, only a code_set column that is an integer with nulls (or a float, date, decimal, bool or dictionary column) loses the out-of-core route. Text and null-free integer code columns keep it. A very large FK job with such a column runs sequential, or is refused before read with a message that names the column and says to store it as text. Today that job runs, with codes that differ from the full-frame route. Recommended: accept for V1.

After S2 merges, close the CODE-SET-NATIVE row.
