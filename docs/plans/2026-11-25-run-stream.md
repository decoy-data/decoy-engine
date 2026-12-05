Status: plan (revision 5.3, 2026-12-05: S2 re-based in section 17, Dennis R1 and Codex R1/R2 folded (17.14 and 17.15 override 17.3 to 17.9 where they differ); S2 part NOT passed, needs one scoped confirm of 17.15; S1b-3 unchanged in 16.6)

# RUN-STREAM (row 63a): what is left, re-planned on current code

Rules consulted: 00-universal, risk-and-exceptions, development-loop, architecture, testing, cross-cutting-concerns, reuse-first, proportionality, documentation, profiles/local-operations, catalogs/recurring-defects; LOCAL-BUILDER-BRIEF; engine CLAUDE.md (established methodology, 600/700 module rule, pre-GA hard delete); CLI CODEMAP "Where Things Go" (`CODEMAP.md:44-85`), CLI module-size sentry (800 lines, `tests/sentry/layout/test_module_size.py`), `cli/run/` 600-line cap (`tests/sentry/layout/test_run_package_shape.py`), package fan-out cap 25 (`tests/sentry/layout/test_package_fanout.py`).

Risk: R2 (runtime and out-of-core path; the publish step of `decoy run`). Release: CLI 1.0.0 (V1), with 1.0.0-rc.1 if it ships in mid-December. Engine half: E6, merged (engine #827, `eb6c6a986`) and released in engine 0.28.6, which CLI main pins (`pyproject.toml:158`, `decoy-engine==0.28.6`). Author: architect worker, 2026-11-25; revision 3 by the Decoy planner, 2026-12-02.

Bases. Revision 3 (S1 sections 4.1, 4.2, 4.4, 7 S1 rows, 12 S1 rows, 14 S1 row, and the parts of 1, 5, 6, 8, 10, 13, 15 that S1 touches): CLI `origin/main` `8e497d4c`, engine tag `v0.28.6` (`a17827133`). Sections that only S2 or M1 use keep the round 2 bases (engine `393f0d47c`, CLI `3df9c13a`) and are re-checked when S2 starts (16, "S2 re-base").

## Changes in revision 3 (S1 re-based on DELIV)

Why: the round 2 plan (sha `62f39e88`) built `TargetSink` on `write_chunked_output(..., defer=stack)` and its own `ExitStack`. DELIV has since merged on CLI main (#435, #443, #452, #459, #472). `execute` now opens one `DeliverySink` (`src/decoy/cli/io/_delivery.py`, 800 lines, at the module cap) before the first write, and every pipeline output reaches its destination through it: `write_outputs` (`_delivery.py:502-518`), `write_chunked(..., into=slot)` (`:520-571`) and `deliver(decision, ledger)` (`:627-655`). A sink that published from its own stack would bypass the journal, the strict stage and the delivery decision. The S1 builder stopped on that (stop report, 2026-12-02).

1. G2 and 4.1 restated over `DeliverySink`. `TargetSink` is an adapter: every write goes through `DeliverySink.write_chunked(...)`, which fills a reserved slot (strict run folder, `_Reserved`), a staged name (fixed folder, `StagedPlacer`) or, on the pass-through only, today's deferred temp (`_Direct`). `commit()` and `abort()` do no I/O. `DeliverySink.deliver` stays the only publish on the staged kinds; the pass-through keeps its documented `in_place` contract (no strict claim, `_delivery.py:217-240`). The existing sentry G-ONE-DELIVERY-SINK (`tests/sentry/io_policy/test_delivery_sink.py`) already refuses a direct `write_chunked_output` call outside `_delivery.py`, so the seam is held by construction.
2. 4.4 restated against today's order in `execute`: `open_sink` (journal recovery or refusal) then the sink decision, `run_pipeline(sink=...)`, `post_run_verify`, vault attach, `settle_quarantine`, staging of resident tables, then `_deliver` (decision, withhold, deliver). The `ExitStack` closes before `_deliver`.
3. `spill_parent`, `committed_table_path` and AT-S1c, d, l re-checked per stage kind. `spill_parent` is now the stage's own scratch: `DeliveryStage.stage_dir()` on the strict kind (engine `publication/_stage.py:385-388`, "for spill and temporary files: it is always discarded"), the batch folder on the fixed-folder kind, the run folder or base on the pass-through. `committed_table_path` returns the final placed path; on the staged kinds the aliasing case is refused before the guard by the CLI collision rule (and on the strict kind again by `DeliveryStage.reserve`). "Nothing published" is now stated per kind. New AT-S1m (each kind delivers a streamed table through the decision) and AT-S1n (a withheld sink run delivers nothing). #472 changes AT-S1e: dropping the `post_scan` arm now withholds a clean relationship run (exit 4), so AT-S1e gains a clean-run cell, which is the cell the mutation turns red.
4. Placement re-based. `TargetSink` moves to the new `src/decoy/cli/io/delivery/_engine_sink.py` (`_sink.py` would read as the delivery sink). `_delivery.py` gives up its placers (`_Placer`, `_Direct`, `_Reserved`, about 105 lines) to the new `src/decoy/cli/io/delivery/_placers.py`: the move is unchanged code with the old names re-bound in `_delivery.py`, plus one new `spill_dir()` per placer (mypy holds all three placers to the `_Placer` protocol), so `_delivery.py` has room for one `spill_dir()` method. `_execute.py` (567, cap 600) moves its row-count block into `run/_sink_policy.py`, so it ends at or below 580.

Also: RS-Q1 is closed by events (DELIV C2a's sink exists, S1 builds on it); the four DELIV plan amendments of round 2 (10.1) are dropped, because the seam they described no longer exists; the pin bump leaves S1 (0.28.6 is pinned), so S1 does not change `uv.lock`; the E6 release fallback in 15 is retired.

Codex round 1 (review-low, NO-GO: 1 BLOCKER, 4 HIGH, 3 MEDIUM) applied: new reason `run.sink_unused.large_text` keeps the Parquet schema (G4) and AT-S1a/f compare Arrow schemas; `_Direct` `write_chunked` makes the target's parent; G1 restated as size-independence with the engine's full bound, AT-S1b at two sizes; AT-S1g reaches `post_run_verify` after an engine commit; S1 drops the streamed-generation claim, AT-S1k tests the marker against the writer; AT-S1e uses a streaming relationship route and runs the arm's mutation as a cell; AT-S1j/l witness the real `_decoy_hold_` stage and its exact parent; new modules go in the sub-package `cli/io/delivery/`, `_sink_policy` joins the run-package `ORDER`; pass-through withhold scoped.

Codex round 2 (review-low, NO-GO: 3 HIGH, 4 MEDIUM) applied: `record_rows` also feeds the sink's per-table counts into the `/result/tables[]` projection (`_result.py` passes `project_tables` a count-only output view), so a streamed table the progress collector declines is `succeeded` with its count, not `not_run` (AT-S1m); AT-S1e uses the existing out-of-core text-key relationship fixture and the CLI's output-orphan seam; AT-S1j/l force the spill with the engine's late-typed `bucket_perturb` column, and the fault cell asserts cleanup, not empty outputs; the streaming precondition uses the existing `install_probe(chunk_rows=...)` seam, and AT-S1b has a fixed RSS-growth bound plus resident no-sink controls; AT-S1f gains overlapping cells and the registry sentry covers reachable members, with `cloud` asserted as the early refusal; AT-S1a's two-batch rule applies to nonempty CSV cells, AT-S1h asserts one header and zero rows, AT-S1m's pass-through cell has an absent nested folder and asserts the envelope paths and `Files`; one per-entry target reader `declared_file_path` (in `_layout.py`) serves the resident writer, placement and `TargetSink`.

Codex round 3 (review-low, final allowed round, NO-GO: 1 HIGH, 2 MEDIUM) applied, not re-reviewed: a missing `--out-dir` that is the layout's `contained_base` is created `0700` through the layout's private-directory path before spill (AT-S1j mode cell); the sink counts reach `project_tables` as a count-only output view so `rows_source` is `outputs`; AT-S1m compares envelope paths relative to each run folder.

Dennis round 2 (GO, 1 MEDIUM, 1 LOW) applied: AT-S1c precondition form; class row 9 wording.

Dennis round 1 (2026-12-02, NO-GO: 1 HIGH, 5 MEDIUM, 6 LOW) applied in this revision: records built after the stack closes (H1, AT-S1m paths cell); `place_target` scoped in the no-I/O sentry (M1); `stage_resident` state rows and the engine commit rule cited (M2); fixed-folder alias claim corrected (M3); streaming precondition for the streaming ATs (M4); interrupt rows and AT-S1d hook split per stack exit (M5); `target_format` arm reuses `target_format_issues` (M6); L1 to L6 taken.

## Changes in round 2 (kept for the record)

Fix round 1 for the Senior review (5 HIGH, 8 MEDIUM, 6 LOW). Each item says whether it took the reviewer's remediation (R) or a different root-cause fix (B).

- H1 (R, extended). `spill_parent` and `committed_table_path` never return None. Revision 3 restates the rule per stage kind (4.1).
- H2 (R). `runtime.streaming_unavailable` exits 1 through one code-keyed rule in `exit_code_for` (S2).
- H3 (B: both halves). Engine E6 made compressed CSV lazy (merged, 0.28.6). The CLI loads `--chunked` sources lazy-only (S2).
- H4 (R). Only the `--explain-plan` part of `_ChunkedReportFlagError` is lifted (S2).
- H5 (R). `sink_unused_reason` and `SINK_UNUSED_CODES` live in `run/_sink_policy.py`; `TargetSink` in `cli/io` with plain arguments; `cli/io` never imports `cli/run`.
- M1 (R). `TargetSink.bounded_write_batches = True`; AT-S1k.
- M2 (R). AT-S1i is a unit test against the engine alias guard.
- M3 (R). G1 is the row-group cap plus one chunk; AT-S1b uses 8M rows.
- M4 (R). Sentries allowlist by exact `(path, function)`.
- M5 (R). DELIV plan amendments: dropped in revision 3 (see above).
- M6 (B). `/result/route/sink` (engine-owned `Route.sink`, shipped in E6).
- M7 (R). S2 waits on CLI #387.
- M8 (R). Empty CSV under `--chunked` writes a header-only CSV (S2).
- L1 to L6 as recorded; L5 in 16.

This plan replaces sections 5.2, 5.6 and 14 of the revision 6.5 plan (`C:plan/run-stream-r6-5` `61826004`, `docs/plans/2026-11-08-run-stream.md`) for the slices that are not built. Everything that plan records as merged stays as it is.

## 0. What already shipped (evidence)

| Slice | Repo | State | Evidence |
|---|---|---|---|
| E2 CSV lazy source | engine | merged | #437 |
| E1a strict `execution_mode="stream"` | engine | merged, in 0.20.0 | #439 |
| E1b CPU probe, DuckDB thread cap, auto budget | engine | merged, in 0.20.0 | #442 |
| E3 `route_summary` | engine | merged, in 0.21.0 | #459 |
| E4 one lazy format table | engine | merged | #598 |
| E5 resident fallback for lazy input | engine | merged | #601 |
| E5a no-sink lazy input through the collector | engine | merged | #604 |
| E5b collector scratch on first spill | engine | merged | #605 |
| E6 lazy compressed CSV, `Route.sink`, optional sink members in the contract | engine | merged, in 0.28.6 | #827; `run_result/_model.py:282` (`Route.sink`), `run_result/_build.py:226` (`build_run_result(sink=)`), `docs/compatibility-contract.md:1281-1290` |
| C3 `--max-memory`, `--threads`, settings, doctor | CLI | merged | #165 |
| C1l plain run hands sources lazily | CLI | merged | #372; `src/decoy/cli/run/_execute.py:488` passes `resident_fallback=True` |
| DELIV on `decoy run` (strict stage, journal recovery, `--chunked` through the sink, other callers, post-scan gate on the engine predicate) | CLI | merged | #435, #443, #452, #459, #472 |

No open or merged PR builds S1 (`gh pr list --search RUN-STREAM`, 2026-12-02). No `TargetSink` and no `run_pipeline(..., sink=...)` call exists on CLI main.

Not duplicated: GEN-STREAM-ALL (engine #813) streams generate columns inside the engine and writes into the sink the caller passes (`generation/_streamed.py:527`); S1 supplies that sink. NONFK-OOM S5 (engine #816) gives M1 its bench verb. F25 G7-1 (engine #789) is cloud reads; cloud stays out of scope (row 64).

## 1. FRAME

### Problem

A plain `decoy run` reads large sources lazily (C1l), but every output table still comes back resident in `result.outputs` and is written after the run by `sink.write_outputs(...)` (`_execute.py:526`), because the CLI passes no engine `sink`. The no-sink collector bounds input and hold-back, not output (engine `execution/_pipeline_auto_chunk.py:488-525`). So a 16M-row single table still needs its whole masked output in memory. `--chunked` streams output, but on its own call path (`_run_chunked_mask`, `_execute.py:86-172`) with its own refusals and no `ExecutionResult` (S2).

### Pinned guarantee (V1)

- G1. A plain `decoy run` passes one engine sink, `TargetSink`, to `run_pipeline` when `sink_unused_reason` returns None (4.2). Tables the engine streams reach their slots batch by batch. Output memory for an auto-chunk table does not grow with table size. The engine's buffer is at most one row group's cap (`ROW_GROUP_ROWS` = 1,048,576 rows or `ROW_GROUP_BYTES` = 256 MiB, whichever comes first, `_chunked_output_sink.py:69-71`) plus one chunk plus the copy of the group being written (the engine's own bound, `_chunked_output_sink.py:22-24`); the CLI writer adds the batch it is writing and the first chunk it keeps for the schema (`_targets.py:752-760`). G1 promises the size-independence, measured end to end, not a byte figure. A table below about 1M rows sees little gain; the AT measures at 8M rows.
- G2. One delivery seam. Every output table of a sink run, streamed or resident, is written through the run's one `DeliverySink` (`ctx._sink`, opened by `open_sink`, `run/_deliver.py:65-78`) with `DeliverySink.write_chunked`. `TargetSink` writes no file itself, opens no stage and publishes nothing; its `commit()` and `abort()` change state only. What becomes visible, and when, is decided only by `_deliver` (`run/_deliver.py:213-250`) through `DeliverySink.deliver`, exactly as for a no-sink run:
  - strict run folder (`_Reserved`, engine `DeliveryStage`): each table fills a reserved member; nothing is visible until the bind; a withheld decision, an exception or an interrupt before the bind leaves the previous run current.
  - fixed folder (`StagedPlacer`, `BatchStage`): each table fills a staged name; `deliver` replaces them together (journalled where the folder lock exists).
  - pass-through (`_Direct`; a run with no local file output, or a run folder on a host with no engine pointer): `in_place` by DELIV's own contract. Each table is staged on the `ExitStack` that `execute` owns and published when the stack closes cleanly, after `post_run_verify` and before `_deliver`; an exception before then unwinds the stack and publishes nothing. This is today's `--chunked` behavior on that kind (`_delivery.py:534-544`).
- G3 (S2). `--chunked` is `run_pipeline(execution_mode="stream", chunk_size_rows=..., sink=TargetSink)` over sources loaded lazy-only. See 4.3.
- G4. Output values and types do not change. A sink run writes the same CSV bytes (decompressed bytes for a compressed CSV target) and the same Parquet schema and values as the same config without a sink. An empty table follows the plain-run rule: a header-only CSV, a zero-row Parquet file with the schema.
- G5. The run summary and `--json` (`/result/route/sink`) say whether the sink was used and, when not, the one registered reason code. The route label comes from `route_summary` as today.

### Non-goals (V1)

- A sink on a run where `post_scan_gate_applies(config)` is true (a relationship or `post_scan.integrity`). The engine post-scan gate cannot read a caller's sink (`config/_post_scan.py`, `_READABLE_SINK_KINDS`), so it emits no report, and since #472 `_deliver` withholds every plain run the gate applies to that has no report (`run/_deliver.py:169-193`): a sink would turn every relationship run into exit 4. Those runs keep today's no-sink path. The `--chunked` relationship-only exception is S2 (4.3).
- A sink with `--vault` (engine B0 refuses the pair; V2 VAULT-STREAM).
- Streaming `fixed_width` and archive CSV targets (`write_chunked_output` refuses them, `_targets.py:751-752`). A run with one takes no sink.
- Atomic multi-file publish on the pass-through kind. That kind is `in_place` by DELIV's design; S1 does not change it.
- Any change to `_deliver`, the delivery decision, the journal, recovery or the receipt.
- `--chunked` changes: S2.
- Cloud sources and targets (row 64). Platform P1 (parked).

### Failure modes

"Nothing visible" below means: on the strict kind no target in the run folder and `LATEST` unchanged; on the fixed-folder kind every pre-existing target unchanged byte for byte and no staged name or journal left; on the pass-through no target created or changed and no temp left beside a target.

| Failure | Behavior |
|---|---|
| Engine raises after streaming table 1 of 2 | the engine calls `TargetSink.abort()` (state only) and re-raises; the `with ExitStack` in `execute` unwinds (pass-through temps removed, `_atomic.py` staged target); `_flow.py:242-245` calls `layout.abandon()`, which runs `DeliverySink.abort()` (`_delivery.py:766-774`, registered at `:412`), so the slots or staged names are removed; nothing visible; exit 3 |
| `post_run_verify` refuses after the engine committed | raises inside the `with`; same unwind and abort; nothing visible |
| `KeyboardInterrupt` after engine `commit()`, before the `with` exits (4.4 step 9) | the stack unwinds on `BaseException`; `abandon()` aborts the sink; nothing visible |
| `KeyboardInterrupt` after the `with` exits, before `_deliver` | staged kinds: nothing visible (the slots are aborted). Pass-through: the outputs are already in place, DELIV's documented `in_place` behavior, as on today's `--chunked` and no-sink runs on that kind |
| `KeyboardInterrupt` inside `deliver` | DELIV's own rules (receipt, `reconcile`), unchanged by S1 |
| Decision withholds (`--post-validate-enforce` with failed checks in a run folder; a blocked sample) | strict kind and a discarded sample: `deliver` aborts the stage, the streamed slots are discarded, nothing visible, exit 4 (`blocking_failed`). Pass-through: the outputs were published when the stack closed and the `in_place` receipt cannot withdraw them, as for a no-sink run on that kind today; exit 4 |
| Engine calls `write`/`write_batches` twice for one table, or after `commit()`/`abort()` | `TargetSink` raises `RuntimeError` with fixed text, no table name and no value, outside any `except` block; the run fails; nothing visible |
| A table with no declared file target | batches consumed and counted, never written (the same skip `write_outputs` makes through `file_targets`) |
| Hold-back must spill | the engine makes a private `_hold` stage under `TargetSink.spill_parent` (engine `_chunked_output_sink.py:476-496`) and removes it at close; `spill_parent` is never None on any kind (4.1), so `hold_back_spill_unavailable` cannot fire for a CLI run; on the strict kind the spill is inside the slots stage, which the stage discards whatever happens |
| Quarantine path equals a target path | the CLI collision rule refuses first (`io/_placement.py:360-404`) on every kind; on the strict kind `DeliveryStage.reserve` refuses again (`check_member_paths`); `BatchStage.reserve` returns the existing slot for the same final path, so the fixed kind has the collision rule only; behind these the engine alias guard reads `TargetSink.committed_table_path` (engine `quarantine.py:546-556`), which is never None |
| Bind or batch publish fails | DELIV's existing receipt path: `DeliveryRefusal` with the cause, previous run current (strict), journal rollback (fixed folder) |
| Disk full while writing a slot | `OSError` propagates through `write_chunked` (which marks the member failed), stack unwinds, sink aborted, exit 3 |
| Empty streamed CSV table | `TargetSink` hands `write_chunked` one zero-row chunk with the schema, so a slot is reserved and the header is written (G4) |

## 2. Established solutions

- Two-phase output commit: Hadoop/Spark `FileOutputCommitter` (task output staged privately, job commit publishes, abort deletes); Git's write-objects-then-update-ref, which DELIV already follows (`_delivery.py:1-15`). The engine's `commit()` on a caller sink means "producer finished", not "publish"; the CLI's `deliver` is the job commit.
- Adapter at a library boundary (GoF Adapter over a Strategy protocol; Python DB-API style duck-typed members): the engine owns `TransactionalSink` (`execution/_transactional_sink.py:75-110`), the CLI supplies one implementation that adapts the push calls onto its existing delivery sink. The optional members `spill_parent`, `committed_table_path` and `bounded_write_batches` are documented by the engine (`docs/compatibility-contract.md:1281-1290`).
- Spill beside the stage: the engine's own `DeliveryStage.stage_dir()` exists for "spill and temporary files" and is always discarded (`publication/_stage.py:385-388`). S1 uses it; it adds no scratch scheme. On the fixed folder it follows the reference sink (`ParquetTransactionalSink.spill_parent` is the target's parent).
- Push-to-file batch writers: Arrow `ParquetWriter` and `pyarrow.csv.CSVWriter` inside `write_chunked_output` (`_targets.py:720-778`). No new writer.
- Benchmarks: M1 reuses engine `scripts/bench-auto-chunk/` and records RSS by `/usr/bin/time -v` (Linux) and `-l` (macOS), the method of revision 6.5 section 1.

## 3. Sameness questions

1. Does `TargetSink` do what another module already does? `DeliverySink` stages and delivers; it does not implement the engine's push protocol. The engine's `ParquetTransactionalSink` publishes on its own and writes no CSV. `TargetSink` adds no writer, stage or publish: it turns `write_batches` into one `DeliverySink.write_chunked` call per table. A second writer, stage, ExitStack-owned publish on a staged kind, or a second `deliver` is a STOP.
2. Could it live in one central place? `src/decoy/cli/io/delivery/_engine_sink.py` is the only CLI implementation of `TransactionalSink`; `sink_unused_reason` in `src/decoy/cli/run/_sink_policy.py` is the only place a run decides to pass a sink. The spill folder per stage kind is a fact of the placer, so it lives on each placer (`delivery/_placers.py`, `_batch.py`) behind one `DeliverySink.spill_dir()`.
3. Does S1 add a second rule for which entries are local file targets? No. Today `file_targets` (`_targets.py:654-671`) and `relative_outputs` (`_layout.py:730-747`) each repeat the predicate (a dict entry whose `type` is missing, `None` or `file`, with a string `path`). S1 extracts it once as `declared_file_path(entry) -> str | None` in `_layout.py` (missing `type` and `type: null` still count as file; a non-string path still yields nothing) and uses it in both readers and in `TargetSink`. A table therefore has one destination for writing, placement and the alias check. Guard: `test_target_sink.py::test_one_file_target_reader`, parametrized over dict and non-dict entries, missing, null, `file` and `s3` types, and string, empty, `None` and integer paths, asserts `file_targets`, `relative_outputs` and `TargetSink` select the same tables and paths.

## 4. Behavior

### 4.1 `TargetSink` (`src/decoy/cli/io/delivery/_engine_sink.py`)

Constructed by `run/_sink_policy.py::open_target_sink` with plain arguments `(delivery, config_dict, layout, stack, ledger)`: the run's `DeliverySink`, a dict, the `RunLayout`, the `ExitStack` `execute` owns and the publication ledger (`ctx._published`). It takes no `RunContext`, and `cli/io/delivery/_engine_sink.py` imports nothing from `decoy.cli.run` (H5). States `open -> committed | aborted`. Class attribute `bounded_write_batches = True`: `write_chunked_output` pulls one chunk at a time and never concatenates, so the engine's marker (`generation/_streamed.py:101-104`) is true. S1 makes no claim that `decoy run` streams generation: `run_pipeline` generates resident tables (`_pipeline_generate_mask.py:125-145`) and the mixed route hands them to `sink.write`. The marker is set so the contract is honest for a later caller.

- `write_batches(table, batches, *, schema)`: refuses a second call for one table and any call after `commit`/`abort`. For a table with a local file target (`declared_file_path(targets.get(table))` is not None, the one reader of section 3): `delivery.write_chunked((pa.Table.from_batches([b], schema=schema) for b in batches), fmt, raw_path, table, empty_schema=lambda: schema, ledger=ledger, defer=stack)`, with `fmt` from `resolve_target_format`. The generator counts rows as it yields. When the stream is empty and `fmt == "csv"`, it passes one `schema.empty_table()` chunk so a slot is reserved and the header is written (G4). For a table without a file target: consumes the iterator and counts rows. Records the count.
- `write(table, data)`: `write_batches(table, data.to_batches(), schema=data.schema)`.
- `commit()`: `open -> committed`; no I/O; returns `None`.
- `abort()`: sets `aborted`; no I/O; never raises (protocol rule, `_transactional_sink.py:84-91`). The stage is aborted by `DeliverySink.abort()` through `layout.abandon()`, never by `TargetSink`.
- `stage_resident(outputs)`: after `run_pipeline` returns, writes each table in `result.outputs` that the engine did not write, through `write` (so the same `write_chunked` seam). A table already written is skipped. Engine rule it relies on: a run that streams into the sink calls `commit()` and returns empty `outputs` (`_chunked_output_sink.py:120`, `OutputPublish.commit` `:156-161`; mixed route `outputs = {} if streamed`, `_pipeline_mixed_route.py:294`), and a run that stays resident never calls `commit()`. So `stage_resident` in state `open` writes; in `committed` with empty `outputs` it is a no-op; in `committed` with non-empty `outputs` it raises a fixed-text `RuntimeError` (the rule broke, fail closed); in `aborted` it is refused. `test_state_table` has these four rows.
- `rows_written() -> dict[str, int]`: per-table counts for every table the sink saw, targeted or not, because a streamed table is absent from `result.outputs`.
- `spill_parent` (property, never None): `delivery.spill_dir()`, defined per placer:
  - `_Reserved` (strict run folder): `DeliveryStage.stage_dir()`, the slots stage root, on the output's filesystem and discarded at `deliver` and `abort`. The spill never enters the bound run folder.
  - `StagedPlacer` (fixed folder, both `BatchStage` modes): the batch folder (`BatchStage.folder`), made first through the same creation `reserve` uses (`_batch.py:316-330`), so an `--out-dir` or absolute folder that does not exist yet works. When the batch folder is the layout's `contained_base` it is created through the layout's private-directory path (`_layout.py:485`, mode `0700`), as first relative placement does today; `make_folder` alone would create it `0755` under umask `022` when `--integrity-out` places nothing first and the engine spills before the first target write.
  - `_Direct` (pass-through): `layout.output_dir()` when it is not None (a run folder on a host with no engine pointer), else `layout.base` (a fixed layout with no local file output: the YAML's folder, which exists). `_Direct` never holds an `--out-dir` layout: `delivery_root` returns `Fixed` for every `--out-dir` run (`_placement.py:250-278`), so the missing-folder case is the fixed kind's.
- `committed_table_path(table)` (never None): `layout.place_target(raw)` for a targeted table: the final destination, the path the contract names ("the path the table is published to"). On the pass-through the engine's `quarantine_path` is in the same space, so the guard can fire there. On the staged kinds the engine's `quarantine_path` is a slot or staged name, so the guard cannot match; the aliasing case is refused before the run by the collision rule on every kind, and again by `DeliveryStage.reserve` on the strict kind (failure table). For a targetless table: `spill_parent`, a directory, never a file destination, so the guard never calls `os.path.abspath(None)` and cannot match a sidecar file.
- Errors: every `TargetSink` error is raised after any `except` block closes, with fixed text, no table name and no value (catalog class 3; `__cause__` and `__context__` asserted None).
- Double write: refused rather than replaced (the reference sink replaces, `_transactional_sink.py:188`, `:313`), because a second `write_chunked` for one table would re-ask the same member on the strict kind and stage a second temp on the pass-through. No engine route writes a table twice (round 2, L6: `_chunked_output_sink.py:591` or `:597`; `_sequential.py:565`; `out_of_core/_emit.py:106` or `:128`; `_pipeline_mixed_route.py:223`; `generation/_streamed.py:527`).

`DeliverySink` gains one method, `spill_dir() -> Path`, which returns `self._placer.spill_dir()`, and one fix in the `_Direct` branch of `write_chunked`: it makes the placed target's parent folder (`mkdir(parents=True, exist_ok=True)`, as `write_target` does for a resident table, `_targets.py:699`) before `write_chunked_output` opens its temp, because the atomic temp is created in that folder without making it (`_private_file.py:156`). Without it a nested relative target (`exports/customers.csv`) fails on a pass-through host where a no-sink run succeeds. Nothing else in `DeliverySink`, `_deliver` or the stages changes.

### 4.2 `sink_unused_reason(ctx) -> str | None` (`src/decoy/cli/run/_sink_policy.py`)

The one predicate, beside `SINK_UNUSED_CODES` in the same module. `None` means pass the sink. Otherwise one code, checked in this order:

| Code | Condition |
|---|---|
| `run.sink_unused.vault` | `--vault` given (`ctx.vault_writer is not None`) |
| `run.sink_unused.post_scan` | `post_scan_gate_applies(config)` and not `--chunked`. Since #472 this arm is what keeps a clean relationship run delivering: with a sink the engine writes no post-scan report and `_deliver` withholds the run (exit 4) |
| `run.sink_unused.target_format` | `target_format_issues(config, chunked=True)` (`_targets.py:183-214`) reports a `STREAMING_UNSUPPORTED` issue (a `fixed_width` or archive CSV target). The existing predicate, reused; no second copy of the format rule |
| `run.sink_unused.large_text` | a table with a Parquet file target has a Parquet source whose footer schema holds a `large_string` field. The no-sink collector narrows such a column to `string` when every chunk fits (engine `_pipeline_auto_chunk.py:397-410`, `narrow_text_columns`), but a caller sink receives the source `large_string` on every chunk and the Parquet writer fixes its schema on the first one (`_targets.py:760`), so the delivered schema would change (G4). The check reads the schema the CLI's lazy source already holds (no data row). A CSV target or a CSV source is unaffected (CSV carries no width) |
| `run.sink_unused.cloud` | never reached today (`_require_local_io_endpoints` refuses first); listed so the registry is complete once row 64 lifts the refusal |

It never refuses a run and is not a warning. `decoy run` and `--sample` both reach `execute` and use it; `execute_preview`, `tokenize`, `api.mask()` and `demo` never call it.

The same module holds `open_target_sink(ctx, stack) -> TargetSink | None` (sets `ctx._sink_fact` to `"used"` or the code, builds the sink when the code is None) and `record_rows(ctx, result, target)` (fills `ctx._table_records`, `_ev_row_counts` and `_notify_row_count` from `target.rows_written()` on a sink run and from `result.outputs` otherwise, with paths from `ctx._sink.final_paths() or ctx._published` as today, `_execute.py:527-541`). On a sink run it also stores `target.rows_written()` as `ctx._sink_rows`. `_result._build` feeds those counts to the one table projector: when `ctx._sink_rows` is set it passes `project_tables` a count-only output view (each completed table's `num_rows` from `_sink_rows`, plus the execution's own `row_errors`) as `execution_result`, and keeps the real execution object for `build_run_result`, so `rows_source` stays `"outputs"` (true provenance: the rows were written as outputs) and a table the collector declined (its name fails `approve_name`, engine `run_result/_collect.py:67-69`, for example `sales@west`) still gets `rows_out` and `outcome: succeeded` from the sink (engine `_project.py:106-128`). The keys are config names, which `project_tables` looks up, and the output name still goes through `approve_name` there, so the existing name filtering is unchanged. A failed run keeps today's projection: `_sink_rows` is set only after `stage_resident` returns. `RunContext` gains `_sink_fact: str | None = None` (None means no sink decision was made, a refusal before `execute`) and `_sink_rows: dict[str, int] | None = None`.

### 4.3 `--chunked` (S2; not re-based in revision 3)

`execute` has one branch. `ctx.chunked` adds `execution_mode="stream"` and `chunk_size_rows=ctx.chunk_size or DEFAULT_CHUNK_SIZE` to the same `run_pipeline` call, and always passes the sink, because strict stream needs streamed output. `sink_unused_reason` under `--chunked` can only return `vault` or `target_format`, and both are refused earlier.

Source loading (H3). S2 loads `--chunked` sources through `_load_sources_from_config(..., lazy=True, lazy_only=True)`. With `lazy_only`, a materialized source that `lazy_sources` does not return is refused with `UsageRefusal(..., code="chunked_source_not_lazy")` before `read_source` is called for any table. After E6 no format base `--chunked` reads hits this refusal. `UsageRefusal` is already in `usage_error_types()`, so exit 1.

On CLI main only the chunked factory calls `_value_free_failure` and `_value_free` (`run/_execute.py:192-241`). S2 keeps `run/_value_free.py::_value_free_failure(exc, reading=True)` at the source-read boundary used by the shared `run_pipeline` path, covering source setup, facts, resident fallback reads and batch iteration in both modes. Limit translation to read operations so sink and execution failures keep their classifications. Raise a replacement after leaving the handler, with no cause or context. Propagate capacity failures to exit 5.

Kept refusals: generate tables, `--vault`, quarantine, integrity, subset, `--fidelity`, `--post-validate`, `--post-validate-enforce`, and the engine compatibility check (now inside the engine's strict preflight). `_ChunkedReportFlagError` stays; its condition drops `--explain-plan` (H4). Deleted: `_ChunkedFixedWidthError` and its exit row. Lifted: `--explain-plan`. `--no-native --chunked` maps through `_native_gate.run_pipeline_kwargs`; AT-S2c.

Exit code (H2). S2 adds one code-keyed rule in `exit_code_for`: `getattr(exc, "code", None) == reasons_runtime.STREAMING_UNAVAILABLE` returns `EXIT_USAGE`. Row in `tests/unit/test_exit_code_for.py`.

Relationships without integrity under `--chunked`: the sink is passed, the engine defers the gate with `warning.post_scan_output_unreadable`, the CLI keeps `chunked_key_check_not_run`, and `_report_missing` already returns False for a chunked run (`run/_deliver.py:178`), so #472 does not withhold it. AT-S2b.

S2 re-base before S2 starts: the chunked branch now delivers through `DeliverySink.write_chunked` (#452); S2 deletes `_run_chunked_mask` and its stack, and the chunked branch takes 4.4 unchanged.

### 4.4 Order in `execute` (plain branch, S1)

Today (`_execute.py:425-542`): layout, `open_sink`, `run_pipeline`, fallback notice, `run_report`, `classify_route`, `post_run_verify`, vault attach, `_require_local_io_endpoints`, `settle_quarantine`, `write_outputs`, row counts, `_deliver`. After S1:

1. Layout opened as today; `ctx.execution_started = True`.
2. `sink = ctx._sink = open_sink(ctx)` as today: journal recovery or refusal, stage opened, before any write.
3. `with ExitStack() as stack:` `target = open_target_sink(ctx, stack)` (sets `ctx._sink_fact`; `TargetSink` or None).
4. `run_pipeline(..., quarantine_path=sink.place_quarantine(ctx.config_dict), sink=target, ...)` with every other argument unchanged. `sink=` is passed only when `target` is not None, so the no-sink call shape is today's.
5. Fallback notice, `ctx._subset_metrics`, `ctx._post_scan = run_report(...)`, `classify_route`, `post_run_verify`: unchanged, inside the `with`.
6. Vault attach: unchanged (a sink run never has a vault: `run.sink_unused.vault`). The vault stays durable before any output is visible.
7. `_require_local_io_endpoints`, `sink.settle_quarantine(...)`: unchanged.
8. Sink run: `target.stage_resident(result.outputs)`. No-sink run: `sink.write_outputs(...)` as today.
9. Leave the `with`. Staged kinds: nothing happens (the stack holds no publish). Pass-through: the deferred temps publish here, after `post_run_verify`, as `--chunked` does today on that kind, and the ledger entries are written as each deferred publish runs (`_targets.py:644-651`, `:714-717`).
10. `record_rows(ctx, result, target)`, after the stack closed, so the pass-through ledger (`ctx._published`) holds the paths (today's `--chunked` builds its records after its stack closes for the same reason, `_execute.py:438-450`); report-metric capture, timings and warnings as today.
11. `_deliver(ctx)` unchanged: withhold decision (`_gate_withholds`), report staging, `plan_delivery`, `StageDecision` built from `sink.final_paths()`, `sink.deliver(...)`.

## 4.5 Engine slice E6 (merged, engine #827, released in 0.28.6)

Lazy compressed CSV (E6a), `Route.sink` and `build_run_result(sink=)` (E6b), and the contract text for the three optional sink members (E6c) are on engine main and in the pinned release. AT-E6a to c are engine tests in #827. Nothing is left on the engine side for S1.

## 5. Enumerations

### 5.1 Exit paths

- exit 0: run completes; `_deliver` delivers (`run/_flow.py` success tail).
- exit 1 (S2): `--chunked` refusals, `chunked_source_not_lazy`, `runtime.streaming_unavailable`.
- exit 3: engine failure, sink misuse, disk error, `post_run_verify` refusal; stack unwinds, sink aborted, nothing visible.
- exit 4: post-scan block on a no-sink run (the sink is never passed when the gate applies outside `--chunked`); a withheld sink run (`--post-validate-enforce` with failed checks in a run folder, a blocked sample).
- exit 5: engine capacity refusals before the read; no slot written.
- `KeyboardInterrupt`: stack unwinds; `abandon()` aborts the sink.

### 5.2 Routes

- auto-chunk lane with sink: streamed output (`execution/_chunked_output_sink.py:564-597`).
- full-frame or sequential with sink: one `write` per table (`execution/_sequential.py:565`).
- mixed generate and mask with sink (`_pipeline_mixed_route.py:223`): generated tables arrive resident through `write`. Streamed generation (`generation/_streamed.py:527`) is not reached from `decoy run` on 0.28.6.
- out-of-core on a plain run: never gets the sink in V1 (it needs relationships, so `post_scan`).
- no sink: today's collector or resident result.
- strict stream (`--chunked`, S2).

### 5.3 Stage kinds (new in revision 3)

| Kind | Placer | When (`DeliverySink.open`, `_delivery.py:426-463`) | Where `write_chunked` writes | Spill | Visible when |
|---|---|---|---|---|---|
| strict run folder | `_Reserved` | every output relative, host with engine pointer | reserved member slot | `DeliveryStage.stage_dir()` | the bind in `deliver` |
| fixed folder | `StagedPlacer` | `--out-dir`, or every output in one absolute folder | staged name beside the target | the batch folder | `BatchStage.deliver` |
| pass-through | `_Direct` | no local file output, or a run folder on a host with no engine pointer | deferred temp beside the target | `output_dir()` or `layout.base` | `ExitStack` close in `execute` |

### 5.4 FK shapes

- No relationships: sink applies.
- Relationships, plain run: no sink (`post_scan`), today's path; the gate runs, blocks or delivers.
- Relationships under `--chunked`: S2.

### 5.5 Fields

- `--json` `/result/route/sink`: `"used"`, one `SINK_UNUSED_CODES` member, or absent when no sink decision was made. `src/decoy/cli/run/_result.py` passes `sink=ctx._sink_fact` to `build_run_result` (the one result builder, `_result.py:243-262`); `Route.sink` is excluded from the dump when None (engine `_model.py:282`), so a refusal before `execute` keeps today's wire form. Shape snapshot `tests/fixtures/release_freeze/json-shapes.json` gains `"/result/route/sink": "string"` beside `:495-499`; `scripts/release/check_shape_changelog.py` then requires the CHANGELOG line in the same PR.
- The `--json` envelope gains no top-level key.
- Human summary: a `Sink` fact beside the `Route` fact (`src/decoy/cli/run/_render.py:184-185`): `used` or the code; no fact when `_sink_fact` is None.
- `table_records` rows, evidence row counts and notify row count: from `rows_written()` on a sink run (`record_rows`).

### 5.6 Output surfaces

- Target files (CSV, compressed CSV, Parquet): same bytes and schema as without a sink, delivered by the same `deliver`.
- Engine hold-back spill: a private `_decoy_hold_*` stage under `spill_parent`, removed at close; on the strict kind inside the discarded slots stage.
- Quarantine sidecar: unchanged (`sink.place_quarantine`, `settle_quarantine`).
- Post-scan report, evidence, `LATEST`, `current`: unchanged (DELIV owns them).
- stderr warnings: no new warning.

## 6. Class table

| # | Class | Closing structure | Guard test | Mutation |
|---|---|---|---|---|
| 1 | value-bearing output | `TargetSink` errors use fixed text with no table name and no value | `tests/unit/run_stream/test_target_sink.py::test_errors_carry_no_values` with a canary cell value and a canary table name | put the batch repr in the double-write error |
| 2 | cleanup on every exit path | `TargetSink` holds no stage; the one `DeliverySink` is aborted by `layout.abandon()`; the `ExitStack` holds only pass-through temps; `spill_parent` never None | AT-S1c, AT-S1d, AT-S1n per stage kind; AT-S1j, AT-S1l | make `TargetSink.abort()` close the stack (publishes on the pass-through): AT-S1c pass-through cell red |
| 3 | state machine | `open -> committed or aborted`; writes refused after either; errors raised outside `except` | `test_target_sink.py::test_state_table` over every (state, call) pair, asserting `__cause__` and `__context__` are None | allow `write_batches` after `commit` |
| 4 | route parity and silent fallback | `sink_unused_reason` is the one predicate; reason code always recorded; `bounded_write_batches` set and true to the writer | AT-S1a; AT-S1k; `tests/sentry/run/test_one_sink_choke_point.py` | return `None` for `--vault`: AT-S1f red (engine B0 refusal); buffer batches in `write_batches`: AT-S1k unit cell red |
| 5 | referential integrity and the delivery gate | no sink when `post_scan_gate_applies`, so the engine gate reads the output and #472's withhold rule sees a report | AT-S1e (orphan blocks; clean relationship run delivers) | drop the `post_scan` arm: the clean cell exits 4 |
| 6 | untrusted input | table names from the engine are looked up in declared targets; paths only through `layout.place_target` inside `DeliverySink` | `test_target_sink.py::test_unknown_table_is_counted_not_written` | write a file for an undeclared table name |
| 7 | toctou check-then-use | lazy source identity checked by the engine (E2a, E6a); the CLI adds no stat-then-open | engine tests (merged) | none in CLI code |
| 8 | weak test | every AT names a mutation; parity compares bytes; "nothing visible" is asserted per stage kind | mutation list in 7 | narrow AT-S1a to row counts |
| 9 | refactor drift | `_placers.py` holds the placers' unchanged code plus one `spill_dir()` per placer; the old private names stay bound in `_delivery.py`, so the existing tests that patch `_delivery._Reserved.place` and build `_delivery._Direct` (`tests/e2e/delivery_sink/test_sink_chunked.py:160-166`, `test_sink_kind_a.py:103-124`, `test_sink_round2.py:241-261`) run unchanged | those tests, unedited | rename `_Reserved` in `_delivery.py`: those tests fail |
| 10 | frozen contract | `--json` gains `/result/route/sink` (additive optional engine field) | `tests/sentry/release/test_frozen_surface_map.py`, the shape snapshot | rename the pointer without a snapshot update |
| 11 | publish bypass (new) | `TargetSink` writes only through `DeliverySink.write_chunked`; publishes nothing | existing G-ONE-DELIVERY-SINK (`tests/sentry/io_policy/test_delivery_sink.py`); AT-S1m; AT-S1n | call `write_chunked_output(..., defer=stack)` from `delivery/_engine_sink.py`: sentry red; write to `layout.place_target(raw)` directly: AT-S1n strict cell red (file visible though withheld) |

## 7. Acceptance tests (red first)

All S1 rows land in the CLI repo before the code that turns them green. "Per kind" means three parametrized cells: strict run folder (project YAML with relative targets, POSIX), fixed folder (`--out-dir`), pass-through (the same project run with `decoy.cli.io._pointer.pointer_supported` patched to False, the seam `test_sink_kind_a.py` already uses for kind A). Strict cells carry the POSIX skip mark of `tests/e2e/delivery_sink/test_sink_postscan_gate.py:23`.

Streaming precondition (catalog class 8). AT-S1b, c, d, j, l and m only count when the tables involved really stream. Their configs are mask-only, no relationships, with the engine's auto-chunk route forced by the existing test seam `tests/e2e/run_stream/_support.py::install_probe(monkeypatch, chunk_rows=n)`, which sets `chunk_size_rows=n` and `auto_chunk_threshold_rows=1` on the `run_pipeline` call (`--max-memory` sets only the out-of-core budget, not the auto-chunk threshold or the chunk size, `_resources.py:114`), with `n` well below the table size; two-table cells use a config the engine splits per table. Each cell asserts first, through a spy on `TargetSink`, that `write_batches` ran for every table the cell names and that `result.outputs` came back empty; a cell whose precondition fails is a test failure, never a skip. AT-S1c is the exception to the form: its engine fault stops table 2 and `run_pipeline` never returns, so its precondition is that `write_batches` ran for table 1, the fault hook fired inside the streaming lane, and `run_pipeline` raised. The builder records the route label (`route_summary`) of each cell in the S1 report.

| AT | Slice | Input | Expect | Mutation that turns it red |
|---|---|---|---|---|
| AT-S1a | S1 | the CLI format fixture set (CSV, `.csv.gz`, Parquet; nullable int, decimal, dictionary, empty source; a Parquet source with a passthrough `large_string` column whose values fit `string`, to a CSV target only, since a Parquet target takes `large_text`; every nonempty CSV cell emits at least two batches so a per-batch header is visible; the empty source is AT-S1h's) to CSV, `.csv.gz` and Parquet targets, with and without the sink (sink forced off by patching `sink_unused_reason`), strict kind | identical CSV bytes (decompressed for `.csv.gz`) and identical Parquet Arrow schema (field types compared exactly) plus values per target | write each batch through `write_table` (CSV gets a header per batch) |
| AT-S1b | S1 | (VM evidence, not a CI lane: Linux marker, run by the builder on a Linux node and recorded in the S1 report with host and head) single Parquet table at 4M and 8M rows, same chunk size (100k) and caps, run in a subprocess under RSS sampling (Linux VM), strict kind, with and without the sink | preconditions: each sink run shows `write_batches` for the table and empty `result.outputs`; each no-sink control returns a resident output with exactly the expected row count. Bound: sink peak RSS at 8M minus peak at 4M is at most a fixed tolerance `RSS_GROWTH_MAX`, a constant in the test calibrated once on the Linux node at the unchanged chunk size and row-group caps (the builder records the calibration runs) and kept well below the 4M rows' Arrow size; the row width is chosen so those 4M rows are at least 8 times `RSS_GROWTH_MAX`, and the no-sink control's growth must exceed that size (sanity). `/result/route/sink == "used"`; all four peaks recorded in the S1 report | stage via `pa.concat_tables` in `write_batches`: growth exceeds `RSS_GROWTH_MAX` (the builder runs this mutation on the node and records the peak) |
| AT-S1c | S1 | fault hook raising inside the engine after table 1 of 2 streamed; per kind; the fixed-folder cell has both targets present from an earlier run | exit 3; nothing visible (definition in 1); no `_hold` left; strict: no stage folder left beside the run folder | `TargetSink.abort()` closes the stack: the pass-through cell finds table 1 published; `TargetSink` writes straight to `layout.place_target(raw)`: the strict cell finds table 1 in the run folder |
| AT-S1d | S1 | `KeyboardInterrupt` hook after engine `commit()`, raised from `stage_resident` (inside the `with`, before it exits); per kind. Plus one strict and one fixed-folder cell with the hook after the `with` exits, before `_deliver` | nothing visible in every cell; strict: `LATEST` unchanged | publish in `commit()` |
| AT-S1e | S1 | relationship config, `post_scan` unset, strict kind (relative targets in a project run folder). A plain run with FK edges does not take the multi-table auto-chunk split (engine `_pipeline_multi_table.py:148`); it takes the out-of-core relationship route, so the cells adapt the existing out-of-core text-key fixture (`tests/e2e/run_stream/test_lazy_relationship_failures.py:73`) to relative targets. (1) clean source; (2) the same clean source with a test seam that makes `sink_unused_reason` return None (the arm's mutation, run as a cell); (3) matched keys in the source and an orphan introduced into the masked output at the post-scan gate input, by the seam the CLI's existing test uses (the gate blocks an increase in orphan rows, engine `verification/postmask/_keys.py:403`, so a source orphan proves nothing) | (1) exit 0, delivered, `/result/route/sink == "run.sink_unused.post_scan"`, `run_pipeline` called without `sink` (spy); (2) precondition: `write_batches` ran for both tables and `result.outputs` is empty; then no post-scan report, exit 4, `LATEST` unchanged, no delivered table; (3) exit 4, nothing visible, `LATEST` unchanged. Cell (2) proves the arm is what keeps (1) green | drop the `post_scan` arm: cell (1) behaves as cell (2) and exits 4 |
| AT-S1f | S1 | one cell per `SINK_UNUSED_CODES` member that can fire (`vault`, `post_scan`, `target_format`, `large_text`; the `large_text` cell also checks the delivered Parquet schema equals the no-sink run's), plus `used`, plus a refusal before `execute`; plus three overlap cells where two conditions hold at once: vault and post-scan, post-scan and an unsupported target format, unsupported target format and large text; plus a `cloud` cell: a config with a cloud target | each cell: the first applicable code in the order of 4.2, in both the human summary and `--json`; the pre-execute refusal and the `cloud` cell (refused by `_require_local_io_endpoints` before `execute`, its existing code) have no `/result/route/sink` and no `Sink` fact | swap any two adjacent arms: the overlap cell for that pair reports the later code |
| AT-S1g | S1 | `--native` sink run, strict kind: (1) companion installed (Dell), real route; (2) preflight passes (companion present) and the engine streams and commits, then the route evidence is replaced by a test seam with no compiled kernel executed, so `post_run_verify` refuses after the engine wrote to the sink. The companion-absent case is a preflight refusal (`_native_gate.py:356`) before `execute` and stays in the existing native tests | (1) exit 0 and a native label; (2) precondition: `write_batches` ran and `commit()` was called; then code `native_require_no_evidence` (`_native_gate.py:509`), no target at its final path, `LATEST` unchanged | `TargetSink` writes straight to `layout.place_target(raw)`: cell (2) finds the target |
| AT-S1h | S1 | empty CSV source to CSV and Parquet targets, sink on, strict kind | the CSV holds exactly one header line and zero data rows, and a zero-row Parquet file; both equal the no-sink run and are delivered | drop the empty-CSV chunk (no slot, CSV missing) |
| AT-S1i | S1 (unit, `test_target_sink.py`) | `TargetSink` over a `DeliverySink` of each kind, one targeted and one targetless table; call `decoy_engine.quarantine.guard_quarantine_not_aliasing_committed_table(sink, ["t", "untargeted"], output_path)` with `output_path` equal to the placed target, then distinct | equal path: `ValueError`; distinct: returns; the targetless table never raises `TypeError`. The e2e path cannot reach the guard: the collision rule refuses first | return `None` from `committed_table_path` |
| AT-S1j | S1 | hold-back spill forced with the pinned engine's late-typed fixture shape (engine `tests/unit/execution/test_b6a_output.py:266-300`, `_late_typed_job`): a `bucket_perturb` date column whose first 4 chunks are all null, so the *output* stays unresolved across several chunks (a passthrough column cannot do this: the engine puts passthrough fields in `fixed_columns`, `_pipeline_auto_chunk.py:405`, and they resolve on the first chunk), with `ROW_GROUP_ROWS` lowered by monkeypatch as that test does; per kind. A spy on the engine's spill-stage creation captures the real stage path (a private stage with the prefix `_decoy_hold_` beside the requested `_hold` leaf, engine `fileaccess/_fdtree.py:48`). Plus a fault cell on the fixed and pass-through kinds: a hook raises after a spill write has completed. Plus a fixed-folder mode cell: `--out-dir` absent before the run, relative targets, an explicit `--integrity-out`, spill forced | success cells: precondition `spilled_chunks > 0` and `held_back_chunks == 4` in the route metrics and a captured stage path; the stage's parent is exactly `spill_parent` for that kind (strict: the slots stage dir); the stage is gone after the run; same bytes as the no-sink run; strict: the delivered descriptor lists no hold member. Fault cells: precondition a captured stage path and at least one completed spill write before the raise; then exit 3, the captured stage is gone, nothing visible (no claim about `run_pipeline` outputs: it raised). Mode cell: the created `--out-dir` has mode `0700` | `_Reserved.spill_dir` returns the run folder: the captured parent is not the slots stage dir; `StagedPlacer.spill_dir` calls `make_folder` alone: mode cell sees `0755` |
| AT-S1k | S1 | plain run of a generate table and a mixed generate-and-mask config, with and without the sink; plus unit cell `test_target_sink.py::test_write_batches_is_bounded`: a counting batch generator records how many batches were pulled before each write returns | e2e: target bytes equal the no-sink run, `/result/route/sink == "used"`; unit: `bounded_write_batches is True` and batch n+1 is pulled only after batch n was handed to the writer | e2e: route generate outputs around the sink (skip `stage_resident` for them): target missing; unit: buffer the batches into a list before writing |
| AT-S1l | S1 | every target an absolute path in one folder (fixed-folder kind), hold-back spill forced with the AT-S1j late-typed column and witnessed as there: (1) the folder exists, (2) it does not exist yet | exit 0, same bytes as the no-sink run, the captured stage parent is exactly that folder, no `_decoy_hold_` entry and no staged name left in the folder, nothing written to the YAML's folder | `spill_parent` returns `layout.output_dir()` (None here): `hold_back_spill_unavailable` |
| AT-S1m | S1 | two-table streamed sink run per kind (streaming precondition above). One table is named so `approve_name` declines it (for example `sales@west`). The pass-through cell's targets are nested (`exports/customers.csv`) with `exports/` absent before the run | exit 0; receipt `delivered`; both targets at their final paths; each envelope `/tables[]/path` names the delivered file inside its own run, and the paths relative to each run's directory equal the no-sink run's by table name (strict and pass-through runs get fresh run folders, so absolute paths differ); the human summary's `Files` count is 2 (these come from `ctx._table_records`; the nested `/result/tables[]/delivery/output` is built from the publication ledger and is not the check); `/result/tables[]` gives the declined-name table `outcome: succeeded`, `rows_source: "outputs"` and `rows_out` equal to its exact row count; strict: both are members of the bound unit and `LATEST` names the run; fixed: no journal left | `TargetSink` skips `write_chunked` for the second table and counts it as targetless; `record_rows` called inside the `with` (pass-through cell: envelope paths null, `Files 0`); drop the count-only view in `_result._build` (declined-name table `not_run`, `rows_out` null); drop the `_Direct` parent `mkdir` (pass-through cell fails to write) |
| AT-S1n | S1 | `--post-validate-enforce` with a failing check on a sink run: strict kind, and fixed-folder kind; and a `--sample` run with the same failure | strict: exit 4, nothing visible, `LATEST` unchanged; fixed folder: exit 4 and the outputs kept (DELIV's documented fixed-folder rule, `_deliver.py:184-193`); sample: exit 4, scratch removed | `TargetSink` writes to `layout.place_target(raw)` directly: the strict cell finds the target though the run was withheld |
| Unit sentry | S1 | `test_target_sink.py::test_paths_never_none`, parametrized over the three placers and their layouts (`open`; `out_dir` with the folder present and absent; `fixed` with absolute targets whose folder exists and does not; `fixed` with no file target) | `spill_parent` and `committed_table_path(t)` for a targeted and a targetless table are never None; `spill_parent` is a directory after the call and is exactly the expected folder per kind (strict: `DeliveryStage.stage_dir()`; fixed: the batch folder; pass-through: `output_dir()` or `layout.base`), compared by identity of the resolved path, since the wrong folder is also a directory | same mutation as AT-S1l |
| AT-S2a | S2 | every config under `tests/e2e` that base `--chunked` runs, computed at the S2 head (chunked fixture set, FK shapes of 5.4, nullable-int and decimal Parquet from CLI #399, CLI #387's nested-passthrough Parquet fixtures in `tests/e2e/test_run_chunked_parquet.py`, `.csv.gz` sources) | same exit code and same target bytes for the same chunk size as base, with two named exceptions: an empty CSV source now writes a header-only CSV (G4); configs with `validators:` or declared casting are refused (AT-S2g). The list of configs base runs and S2 refuses equals exactly the second exception's set | let the engine regroup row groups (plain `auto` caps) |
| AT-S2b | S2 | `--chunked` with relationships, no integrity | exit 0, `chunked_key_check_not_run` and `post_scan_output_unreadable` both reported | drop the CLI warning |
| AT-S2c | S2 | `--no-native --chunked` with a companion installed | route evidence shows no compiled backend executed | omit `_native_gate.run_pipeline_kwargs` on the chunked branch |
| AT-S2d | S2 | `--chunked` on a fixed-width source, and with `--explain-plan` | both run (refusals removed) and the report renders | keep the old refusal |
| AT-S2e | S2 | `--chunked` on a config with a strategy the lane declines and no FK route | exit 1 (code-keyed rule), reason `streaming_unavailable` and the blocking fact; no source data row read (reader spy) | catch the engine error and fall back to `auto`; or drop the `exit_code_for` rule (exit 3) |
| AT-S2f | S2 | `--chunked` with each of `--fidelity`, `--post-validate`, `--post-validate-enforce` | exit 1, `_ChunkedReportFlagError` naming the flag; no source opened | delete the class (generic `streaming_unavailable` instead) |
| AT-S2g | S2 | `--chunked` on a config with `validators:`, and on one with declared casting | exit 1, `streaming_unavailable` with fact `validators_present` or `declared_casting`; no source data row read | let the CLI skip `validators:` as base did |
| AT-S2h | S2 | `--chunked` with a test seam that makes `lazy_sources` omit one table | exit 1, `chunked_source_not_lazy`, `read_source` never called (spy) | fall back to `read_source` for the missing table |
| AT-S2i | S2 | Re-point `tests/e2e/chunked_route/test_chunked_read_failures.py` to the shared read path. Run every existing case with and without `--chunked`, including late invalid UTF-8, a gzip plaintext tail, corrupt Snappy row group and xz tail. Move the capacity injection from `run_mask_chunked` to actual reader creation and iterator advancement inside the unified run | The file must stay green with every existing assertion unchanged, including JSON and verbose output, exit 3 with the coded refusal, and exit 5 with capacity kind for all three memory exceptions at both stages | bypass the classifier on a late read, or translate a capacity exception into the read refusal |
| AT-M1 | M1 | section 1 sweep of revision 6.5 through 16M rows on the Mac and one Linux VM; 10M-row end-to-end `decoy run`; SEQ against OOC for FK jobs at 10k, 100k and 1M | record with numbers, commands, host, engine and CLI versions; no gate threshold | evidence only |

The AT-S2 rows are as approved in round 2; their cited lines are re-checked at the S2 re-base (16).

Builder rules for every slice: write the generated tests first and show them red on an assertion; attack your own diff with the mutations above and record the head each ran on; compare against a baseline from the same environment and `uv.lock`; never widen a threshold, loosen a comparison or skip a test; stop and report if a catalogued class repeats. The existing `tests/e2e/delivery_sink/` suite must pass unedited.

## 8. Choke points, guard tests and mutations

| Rule | Choke point | Guard test | Seeded mutation |
|---|---|---|---|
| One CLI implementation of `TransactionalSink` and one place a run decides on a sink | `src/decoy/cli/io/delivery/_engine_sink.py` (`TargetSink`); `src/decoy/cli/run/_sink_policy.py` (`sink_unused_reason`) | new `tests/sentry/run/test_one_sink_choke_point.py`: AST walk over `src/decoy/` finds every `run_pipeline(...)` call with a `sink=` keyword, every class defining `write_batches`, every definition of `sink_unused_reason`. Exact `(path, name)` allowlist, size 3: (`src/decoy/cli/run/_execute.py`, `execute`), (`src/decoy/cli/io/delivery/_engine_sink.py`, `TargetSink`), (`src/decoy/cli/run/_sink_policy.py`, `sink_unused_reason`) | a second `sink=` call in `run/_sample.py` |
| `cli/io` never imports `cli/run` (H5) | `src/decoy/cli/io/` | same sentry: no module under `src/decoy/cli/io/` imports `decoy.cli.run` in any shape (`import decoy.cli.run`, `import decoy.cli.run._x as y`, `from decoy.cli.run import x`, `from decoy.cli import run`, relative `from ..run import x`), function-local imports included | a function-local `from decoy.cli.run._context import RunContext` in `io/delivery/_engine_sink.py` |
| A pipeline output reaches its destination only through the delivery sink | `DeliverySink.write_chunked` / `write_outputs` | existing G-ONE-DELIVERY-SINK, `tests/sentry/io_policy/test_delivery_sink.py` (no edit: `delivery/_engine_sink.py` calls a method on the sink) | `from decoy.cli.io._targets import write_chunked_output` in `delivery/_engine_sink.py` |
| `TargetSink` does no I/O of its own | `delivery/_engine_sink.py` | the sentry above also asserts `delivery/_engine_sink.py` names none of `open`, `Path.write_*`, `os.replace`, `staged_local_target`, `write_table`, `write_target`, `write_targets`, `write_chunked_output`, `ExitStack(` (it receives the stack; it never makes one); `place_target` is allowed only inside the exact scope (`src/decoy/cli/io/delivery/_engine_sink.py`, `TargetSink.committed_table_path`), which reads a path and writes nothing | `self._stack.enter_context(staged_local_target(...))` in `commit()` |
| One chunked writer | `write_chunked_output` | existing `tests/sentry/io_policy/test_target_writes.py` | a `pq.ParquetWriter` in `delivery/_engine_sink.py` |
| Sink-unused codes registered | `SINK_UNUSED_CODES` frozenset in `run/_sink_policy.py` | `test_one_sink_choke_point.py` checks every string `sink_unused_reason` returns is a member and every member except `cloud` is reached by an AT-S1f cell; `cloud` is asserted unreachable from `execute` by AT-S1f's cloud cell (the early refusal) | return a literal not in the set |
| Every sink decision reads the engine's one post-scan predicate | `post_scan_gate_applies` | existing `tests/sentry/run/test_one_post_scan_predicate.py`: add (`_sink_policy.py`, `sink_unused_reason`) to its `CALLERS` | `sink_unused_reason` checks `config.get("relationships")` instead |
| Spill folder per kind | each placer's `spill_dir()` behind `DeliverySink.spill_dir()` | unit sentry `test_paths_never_none` | `_Reserved.spill_dir` returns the run folder |
| One `run_pipeline` call per CLI run entry, no `run_mask_chunked` in the CLI | `run/_execute.py::execute` | `tests/sentry/run/test_one_run_pipeline.py` (new in S2): AST walk over `src/decoy/cli/run/`. `run_pipeline` calls allowed only at exact `(path, function)`: (`src/decoy/cli/run/_execute.py`, `execute`) and (`src/decoy/cli/run/_execute.py`, `execute_preview`) (`_execute.py:518-530`), ratchet size 2. `run_mask_chunked` banned everywhere under `src/decoy/`. Shapes: direct call, `from decoy_engine import run_mask_chunked as x`, `import decoy_engine as de; de.run_mask_chunked(...)`, `getattr(decoy_engine, "run_mask_chunked")` with a literal name | re-add `run_mask_chunked` under an alias; a third `run_pipeline` call in `execute` |
| Every chunked read-failure cell has a plain-run twin | AT-S2i uses the same parametrized test bodies for both invocations | `tests/sentry/run/test_one_run_pipeline.py::test_read_failure_cells_have_plain_twins` collects the read-failure module in full and groups collected cases by test and all non-route parameters. Require each group to have runnable plain and chunked cases. Fail on collection errors or an empty set | remove only the plain verbose xz case and keep its chunked case |
| `streaming_unavailable` exits 1 | `exit_code_for` (`src/decoy/cli/exit_codes.py:226-286`), the one exit map | new row in `tests/unit/test_exit_code_for.py` | delete the code-keyed rule: the row expects 1, gets 3 |

Scanner scope (catalog class 5): the shapes listed are the covered ones. `eval`, `importlib.import_module` with a computed name, and a `getattr` with a non-literal name are deliberate evasion and V2-LOG.

## 9. Hostile corpus

- Engine calls `write` for a table whose target is `fixed_width`: cannot happen (`target_format`); the unit cell forces the call and expects `write_chunked_output`'s `streaming_unsupported` refusal, value-free.
- A table name containing a path separator: the engine validates names; `TargetSink` only looks names up in `targets`.
- Two tables targeting the same path: the gate collision rule refuses before execute; on the strict kind `DeliveryStage.reserve` refuses again.
- `--out-dir` on a path that does not exist yet: `StagedPlacer.spill_dir` makes it the way `reserve` does (AT-S1l cell 2, unit sentry).
- Every target an absolute path in one folder: fixed-folder kind; spill in that folder (AT-S1l).
- Absolute targets in two folders: `DELIVERY_ROOT_SPLIT` at `DeliverySink.open`, before the sink decision; unchanged.
- A Parquet chunk whose schema drifts: `write_chunked_output` writes with the first schema and `ParquetWriter` raises; the member is marked failed; the run fails, nothing visible.

## 10. Owner and Tech lead questions

- RS-Q1: closed 2026-12-02. DELIV's `DeliverySink` merged first; S1 builds on it. No DELIV amendments are needed.
- RS-Q8 (owner, default kind). Sink on relationship runs? (a) No sink when `post_scan_gate_applies`. **Recommended**, and since #472 required for a clean relationship run to deliver. (b) An engine slice teaches the post-scan gate to read a caller sink. Applied by default when S1 starts if unanswered.
- RS-Q9 (owner, S2). Unchanged from round 2.

All open questions are in `10_Projects/decoy/OWNER-QUESTIONS.md`; the builder updates RS-Q1 there to "closed".

## 11. Reuse inventory

| Need | Reused | Where |
|---|---|---|
| stage, slot, deferred temp, deliver, abort | `DeliverySink.write_chunked`, `deliver`, `abort` | `src/decoy/cli/io/_delivery.py:520-571`, `:627-655`, `:766-774` |
| batch writer | `write_chunked_output` | `src/decoy/cli/io/_targets.py:720-778` |
| spill folder on the strict kind | `DeliveryStage.stage_dir()` | engine `publication/_stage.py:385-388` |
| folder making on the fixed kind | `BatchStage.make_folder` | `src/decoy/cli/io/_batch.py:316-330` |
| path placement | `RunLayout.place_target`, `output_dir`, `base` | `src/decoy/cli/io/_layout.py:551`, `:599`, `:533` |
| delivery decision | `_deliver.deliver` | `src/decoy/cli/run/_deliver.py:213-250` |
| sink protocol | `TransactionalSink` | engine `execution/_transactional_sink.py:75` |
| relationship decision | `post_scan_gate_applies` | engine `config/_post_scan.py` |
| native evidence check | `post_run_verify`, `classify_route` | `src/decoy/_native_gate.py` |
| run result builder | `build_run_result(sink=)` | engine `run_result/_build.py:226` |
| alias guard (unit test target) | `guard_quarantine_not_aliasing_committed_table` | engine `quarantine.py` |

## 12. Placement (CLI CODEMAP "Where Things Go")

S1 rows re-based on CLI `8e497d4c`. Line counts are `wc -l` at that base.

| File | Kind | CODEMAP row | Slice | Lines (base to after) |
|---|---|---|---|---|
| `src/decoy/cli/io/delivery/_placers.py` | new: `Placer` protocol, `Direct`, `Reserved` moved from `_delivery.py:243-253`, `:285-377`, each with `spill_dir()` | "Source readers and target writers" (`CODEMAP.md:55`), beside `_delivery.py` and `_batch.py` | S1 | new, about 125 |
| `src/decoy/cli/io/_delivery.py` | placers moved out and re-bound as `_Placer`, `_Direct`, `_Reserved`; `DeliverySink.spill_dir()` added | same | S1 | 800 to about 705 |
| `src/decoy/cli/io/_batch.py` | `StagedPlacer.spill_dir()` | same | S1 | 478 to about 486 |
| `src/decoy/cli/io/delivery/_engine_sink.py` | new: `TargetSink` (plain arguments, no `cli.run` import) | same | S1 | new, about 190 |
| `src/decoy/cli/io/delivery/__init__.py` | new sub-package; exports `TargetSink` only | CODEMAP map change in S1 (row below) | S1 | new, about 10 |
| `src/decoy/cli/io/__init__.py` | export `TargetSink` from `decoy.cli.io.delivery` | same | S1 | 388 to about 390 |
| `CODEMAP.md` | "Source readers and target writers" row (`CODEMAP.md:56`) names the sub-package `src/decoy/cli/io/delivery/` for new delivery modules (the engine-facing sink, the placers) | map change | S1 | plus 1 line |
| `tests/sentry/layout/test_run_package_shape.py` | add `_sink_policy` to `ORDER` before `_execute` (the census fails on an unlisted module) | existing | S1 | plus 1 |
| `src/decoy/cli/run/_sink_policy.py` | new: `sink_unused_reason`, `SINK_UNUSED_CODES`, `open_target_sink`, `record_rows` | "`decoy run` internals" (`CODEMAP.md:53`) | S1 | new, about 120 |
| `src/decoy/cli/run/_execute.py` | `with ExitStack`, `sink=target`, `stage_resident`, row block replaced by `record_rows` | same (600-line cap) | S1 | 567 to at most 580 |
| `src/decoy/cli/run/_context.py` | `_sink_fact` and `_sink_rows` fields | same | S1 | 436 to about 439 |
| `src/decoy/cli/run/_result.py` | `sink=ctx._sink_fact` to `build_run_result`; `_sink_rows` merged into the facts' `finished` before `project_tables` | same | S1 | 550 to about 560 |
| `src/decoy/cli/io/_layout.py` | new `declared_file_path(entry)`; `relative_outputs` uses it | same | S1 | 773 to about 778 |
| `src/decoy/cli/io/_targets.py` | `file_targets` uses `declared_file_path` | same | S1 | 799 to about 794 |
| `src/decoy/cli/run/_render.py` | `Sink` fact beside `Route` | same | S1 | 250 to about 253 |
| `tests/fixtures/release_freeze/json-shapes.json` | `/result/route/sink` | existing | S1 | plus 1 |
| `tests/unit/run_stream/test_target_sink.py` | new: state table, errors, unknown table, paths-never-None sentry, one-file-target-reader guard, AT-S1i | `tests/unit/run_stream/` | S1 | about 360 |
| `tests/e2e/run_stream/test_sink_run.py` | new: AT-S1a, e to h, k, m | `tests/e2e/run_stream/` | S1 | about 360 |
| `tests/e2e/run_stream/test_sink_failures.py` | new: AT-S1c, d, j, l, n (per-kind cells) | same | S1 | about 300 |
| `tests/e2e/run_stream/test_sink_rss.py` | new: AT-S1b, Linux marker | same | S1 | about 90 |
| `tests/sentry/run/test_one_sink_choke_point.py` | new, with the H5 rule and the no-I/O rule | `tests/sentry/run/` (`CODEMAP.md:74`) | S1 | about 190 |
| `CHANGELOG.md`, `docs/cli-reference.md` | `/result/route/sink`, `Sink` fact; the text says `used` means the CLI passed the sink, not that every table streamed (the engine stays resident for quarantine, post-validation, fidelity and declared casting, `_chunked_output_sink.py:111-121`) | existing | S1 | small |

Fan-out: `src/decoy/cli/io/` holds 22 modules (not counting `__init__.py`) and stays at 22: the two new modules go in the named sub-package `src/decoy/cli/io/delivery/` (owner rule: a flat package of 20 or more takes no new modules), which the fan-out sentry counts on its own (2 modules). `_delivery.py` keeps `_Placer`, `_Direct` and `_Reserved` bound as aliases to the moved classes, so `tests/e2e/delivery_sink/` that patches `_delivery._Reserved.place` patches the real class. `src/decoy/cli/run/` holds 15, 16 after S1. `_delivery.py` and `_targets.py` must end below 800 (the builder records both counts; `_targets.py` already imports from `_layout.py`, so the new reader adds no import cycle); `_execute.py` at most 580 under the 600 cap. If `_execute.py` would pass 580, more of the plain branch (the report-kwargs block) moves into `_sink_policy.py`'s neighbor rather than raising a cap. No `uv.lock` change in S1. The frozen `--json` shape change is a full-suite trigger (testing.md escalation: serialization or frozen contract).

S2 and M1 placement rows, from round 2 (base `3df9c13a`; line counts re-measured at the S2 re-base):

| File | Kind | CODEMAP row | Slice | Expected lines |
|---|---|---|---|---|
| `src/decoy/cli/run/_prepare.py` | fixed-width refusal deleted; report-flag refusal narrowed; `--chunked` loads sources lazy-only (`:577-581`) | same | S2 | 592 to about 575 |
| `src/decoy/cli/_sources.py` | `iter_source_chunks`, `source_schema_and_chunks` deleted | today's exception, moving under H-1 | S2 | 578 to about 500 |
| `src/decoy/cli/exit_codes.py` | `_ChunkedFixedWidthError` row removed; code-keyed `streaming_unavailable` rule added | existing | S2 | 374 to about 373 |
| `tests/unit/test_exit_code_for.py` | one row | existing | S2 | plus about 8 |
| `tests/e2e/run_stream/test_chunked_unified.py` | new: AT-S2a to h | `tests/e2e/run_stream/` | S2 | about 420 |
| `tests/e2e/chunked_route/test_chunked_read_failures.py` | AT-S2i, both route variants and re-pointed fault injection | existing read-failure suite | S2 | small |
| `tests/sentry/run/test_one_run_pipeline.py` | new, includes the AT-S2i twin guard | `tests/sentry/run/` | S2 | about 110 |
| `docs/records/2026-12-xx-run-stream-m1.md` | new: AT-M1 record | `docs/records/` (`CODEMAP.md:84`) | M1 | about 150 |

## 13. Frozen contracts touched

- `--json`: additive optional `/result/route/sink` in `decoy-run-result/v1` (engine field shipped in 0.28.6); the shape snapshot and CHANGELOG line in S1. The envelope gets no new top-level key.
- No exit code changes in S1.
- `decoy run --chunked`, kept: same flags and exit codes for the kept refusals, including `_ChunkedReportFlagError` for `--fidelity`, `--post-validate` and `--post-validate-enforce` (its message drops `--explain-plan`). Route label now from `route_summary` like a plain run.
- `decoy run --chunked`, changed (pre-GA, CHANGELOG "Breaking" lines, each pinned by an AT):
  - fixed-width sources run (refusal removed; AT-S2d);
  - `--explain-plan` runs (AT-S2d);
  - `validators:` configs are refused with `streaming_unavailable` and fact `validators_present`; base `--chunked` ran them and skipped the validators (AT-S2g, RS-Q9);
  - declared-casting configs are refused with fact `declared_casting`; base `--chunked` ran those its compatibility check admitted (AT-S2g, RS-Q9);
  - a config no streaming route takes exits 1 with `streaming_unavailable` instead of a CLI refusal or a compatibility `PlanCompileError` (AT-S2e);
  - an empty CSV source writes a header-only CSV; base wrote no file (AT-S2a);
  - `chunked_source_not_lazy` is a new refusal code; no base-supported format reaches it after E6 (AT-S2h).
- Exit-code map (S2): one exception row removed (`_ChunkedFixedWidthError`); one code-keyed rule added so `runtime.streaming_unavailable` exits 1.
- Engine contract: read, not changed (`TransactionalSink`, the three optional members, `DeliveryStage.stage_dir`).

## 14. Slices

One PR per slice.

| Slice | Repo | Replaces | Contents | Files max | Lines max | Waits on | Gate |
|---|---|---|---|---:|---:|---|---|
| E6 LAZY-GZ-AND-ROUTE-SINK | engine | new (round 2) | done: engine #827, in 0.28.6 | | | | |
| S1 TARGET-SINK | CLI | old C1a and C1b | `io/delivery/_placers.py` (move), `io/delivery/_engine_sink.py`, `run/_sink_policy.py`, `spill_dir()` on the three placers and `DeliverySink`, sink in the plain branch, `_result.py` and summary, shape snapshot, AT-S1a to n and the unit sentry, choke-point sentry, CHANGELOG | 20 | 1980 (about 770 source incl. a 105-line move, about 1210 tests) | RS-Q8 (a) or its default | Dennis, then Codex; full suite (frozen `--json` shape) |
| S2 STRICT-CHUNKED | CLI | old C2 | re-based in revision 5: now S2-0, S2a and S2b (section 17) | see 17.9 | see 17.9 | S1b-3 merged; RS-Q9 answered (2026-11-30) | see 17.9 |
| M1 MEASURE | CLI evidence | old M1 | AT-M1 | 2 | 200 | S2b merged | Codex (record review) |

## 15. Pre-mortem

- The sink changes CSV bytes at batch boundaries. Guard: AT-S1a.
- `TargetSink` publishes on its own (a stack close or a direct write) and bypasses the decision. Guard: G-ONE-DELIVERY-SINK, the no-I/O sentry rule, AT-S1n strict cell, AT-S1c pass-through cell.
- A relationship run loses its orphan block, or a clean one is withheld. Guard: AT-S1e both cells.
- A spill lands in the bound run folder. Guard: AT-S1j strict cell, `_Reserved.spill_dir` is the stage dir.
- The engine's file policy refuses the slots stage as a spill parent (`fileaccess.current().output_dir(...)` on `stage_dir()/_hold`). Guard: AT-S1j strict cell. If it is refused, the builder stops and reports; the plan does not fall back to the run folder.
- A fixed-layout run fails on a spill that passes on main. Guard: AT-S1l and the unit sentry.
- The placer move breaks the DELIV tests that patch `_delivery._Reserved`. Guard: the re-bound names; class 9.
- `_execute.py` passes its 600 cap. Guard: the run package shape sentry; `record_rows` moves the row block out.
- RSS test flakes on shared VMs. Guard: Linux-only marker, ratio against the same-host no-sink run.

## 16. Follow-ups (not V1)

- S2 re-base: re-check 4.3, AT-S2a to i, 8 (one-pipeline sentry), 12 and 13 against CLI main at S2 start (the chunked branch now delivers through `DeliverySink`, #452).
- `--chunked` for generate tables once GEN-STREAM-ALL lands.
- Sink on relationship runs (RS-Q8 (b)).
- Atomic multi-file publish on the pass-through kind.
- Streaming `validators:` and declared casting under `--chunked` (RS-Q9 (b)).

### V2-LOG candidates

- Engine-side `large_string` narrowing for a caller sink (fix the width at the first chunk from the source footer), so `run.sink_unused.large_text` can go.
- Streamed generation from `decoy run` (the CLI sink already sets the marker).

- After a SIGKILL the engine's `_hold` stage can stay in a fixed folder or a pass-through run folder (masked data only, not a leak). Cleanup on the next run is V2.

- L5: `TargetSink` has no `publication_evidence`, so the engine records sink failures with publication state `unknown`. `DeliverySink`'s receipt still records what was delivered; a typed bridge from the receipt to the engine's evidence is V2.
- Spill under the engine scratch root (`open_spill_scratch`) for the pass-through kind instead of the run folder or YAML folder.
- Scanner evasion shapes (computed `importlib`, non-literal `getattr`) in the choke-point sentries.

## 16. Revision 4 (2026-12-04): S1a merged, S1b re-anchored and split

Author: Opus planner, 2026-12-04. Base: CLI `origin/main` `c4467413`, pin `decoy-engine==0.28.8` (`pyproject.toml:163`; carries E6 from 0.28.6). This file now holds revision 3 exactly as it passed (store copy, sha256 `d0f15533cf23...`); the repo copy was round 2. Sections 1 to 15 stay the contract. This section only re-anchors what is left of S1 and splits it into three PRs under the 650-line limit.

### 16.1 What S1a shipped (CLI #481, `4ccf6c87`, merged 2026-12-02)

- `src/decoy/cli/io/delivery/_placers.py`, `_engine_sink.py` (`TargetSink`, every method in 4.1), `delivery/__init__.py`.
- `DeliverySink.spill_dir()` and the `_Direct` parent-folder fix (`_delivery.py:471`).
- `src/decoy/cli/run/_sink_policy.py`: `SINK_UNUSED_CODES`, `sink_unused_reason`, `open_target_sink`, `record_rows` (4.2).
- `RunContext._sink_fact` and `_sink_rows`; `_sink_policy` in the run-package `ORDER`; `declared_file_path`.
- Unit tests: `tests/unit/run_stream/test_target_sink.py` (state table, errors, unknown table, paths never None, AT-S1i, bounded batches) and `test_sink_policy.py`.

Nothing calls `open_target_sink` yet. `execute` still runs the no-sink path (`_execute.py:451-554`). No e2e AT, no `--json` field, no summary fact, no choke-point sentry.

### 16.2 Re-anchor: changes on CLI main since revision 3

| Change | Effect on S1b |
|---|---|
| #496 `refuse_missing_targets(config_dict, result.outputs)` at `_execute.py:510`, before vault and quarantine | On a sink run a streamed table is absent from `result.outputs`, so this call refuses every streamed run (exit 3). S1b must pass the tables the sink saw. Fix in the one predicate: `missing_target_tables(config_dict, outputs, written=())` (`io/resident/_target_set.py:35`, used by `refuse_missing_targets` at `:47`); a name in `written` counts as returned. `execute` passes `target.rows_written().keys()` on a sink run. No second copy of the rule |
| #498 quarantine staged until the tables are written: `write_outputs` on `_Direct` calls `self._placer.publish_quarantine()` after `write_targets` (`_delivery.py:402-405`) | A sink run skips `write_outputs`, so on the pass-through kind the quarantine file would never be published. Fix: see 16.3 item 1 (one publish after the stack exits, on both paths) |
| `write_outputs` also runs `check_target_formats(config_dict, chunked=False)` and `preflight_csv_targets(...)` (`_delivery.py:401,406`) | The sink path skips both. The builder confirms `check_target_formats` already ran in prepare. `preflight_csv_targets` checks a CSV target against a resident table; `write_chunked_output` refuses an unwritable chunk itself. AT-S1a covers parity on the fixture set. If either check has no streamed twin, the builder stops and reports; no new check is invented in S1b |
| #492 expect card, #495 report keywords | No change to the S1b order; `_report_kwargs` stay as they are |
| `_execute.py` is 579 lines; cap 600 | The wiring is about +14 lines and `record_rows` removes about 12 (`_execute.py:539-552`). End at or below 585. The run-package shape sentry guards it |
| `_delivery.py` 704, `_targets.py` 785, `_result.py` 550, `_render.py` 259 | All stay below 800 |

### 16.3 Changes after Codex plan review R1 of revision 4 (NO-GO, 4 findings)

1. Quarantine publishes after the tables, on both paths. Revision 4 called a new method inside the `ExitStack`, before the pass-through's deferred table replace. A failed replace would leave a new quarantine file visible. Now `write_outputs` no longer calls `self._placer.publish_quarantine()` (`_delivery.py:404`). One method, `DeliverySink.publish_quarantine_after_tables()`, makes the `_Direct` decision for both paths: on `_Direct` it calls `Direct.publish_quarantine()` (`_placers.py:74`); on the staged kinds it does nothing. `execute` calls it once, right after the `with ExitStack()` block exits without an exception (step 9 of 4.4), for sink and no-sink runs alike. On an exception the stack unwinds, `layout.abandon()` runs `DeliverySink.abort()`, and `Direct.abort()` drops the staged quarantine rows. AT-S1p tests the fault case. `decoy tokenize` also delivers through this sink: `deliver_outputs()` (`_delivery.py:491`) calls `self.write_outputs(...)` and then `self.publish_quarantine_after_tables()` right after it, so a pass-through tokenize run still publishes its staged quarantine rows. AT-S1p3 tests it.
2. The `_result.py` count projection and a compact `--json` check stay in S1b-1 with the wiring. They do not move under any size fallback.
3. Existing delivery tests that hook the resident writer are moved to the active writer in S1b-1 (budgeted), and a two-target missing-table case is added.
4. AT-S1e's `/result/route/sink` wire value moves to S1b-3 (AT-S1f), where the field is first passed to `build_run_result`.
5. Size. S1b is now three slices. S1b-1 and S1b-2 merge as one stack (one full suite on the stack top, then merge in order), so main never holds the wiring without its coverage.

### 16.4 S1b-1 SINK-WIRING (CLI, R2)

Goal: a plain `decoy run` passes `TargetSink` when `sink_unused_reason` returns None. Nothing becomes visible on a failure. `--json` table rows are right for streamed tables.

Files:
- `src/decoy/cli/run/_execute.py`: steps 3 to 10 of 4.4. `with ExitStack() as stack:` around `run_pipeline` through staging; `sink=target` only when `target` is not None; `refuse_missing_targets(..., written=...)`; sink run: `target.stage_resident(result.outputs)`; no-sink run: `write_outputs` as today. After the block: `sink.publish_quarantine_after_tables()`, then `record_rows(ctx, result, target)`. About +20, -12.
- `src/decoy/cli/io/resident/_target_set.py`: `missing_target_tables(config_dict, outputs, written=())` (`:35`); `refuse_missing_targets` (`:47`) passes it through. A name in `written` counts as returned. About +6.
- `src/decoy/cli/io/_delivery.py`: `publish_quarantine_after_tables()`; `write_outputs` drops its own call at `:404`; `deliver_outputs()` (`:491`) calls `publish_quarantine_after_tables()` right after `self.write_outputs(...)`. About +9, -1.
- `src/decoy/cli/run/_result.py`: when `ctx._sink_rows` is set, pass `project_tables` the count-only output view of 4.2 and keep the real execution for `build_run_result`. About +15.
- Existing tests moved to the active writer (about +80):
  - `tests/e2e/delivery_sink/test_sink_kind_r.py:52-74` (AT-15): the second-table fault moves from `_delivery.write_target` to `DeliverySink.write_chunked`; assert the fault fired. Add a resident-path control cell with the sink forced off (patch `sink_unused_reason`), keeping the `write_target` hook.
  - `tests/e2e/delivery_sink/test_sink_round3.py:173` (AT-83): observe `write_chunked` or `write_outputs`, whichever the run used; assert at least one write call ran before `deliver`.
  - `tests/e2e/delivery_sink/test_sink_round2.py:296-305` (writer canary): the canary covers `write_chunked` too; the cell asserts the canary was reached.
  - `tests/unit/cli_fmt/test_write_targets_missing_table.py:531` (quarantine fault hook): follow the publish to `publish_quarantine_after_tables`.
- `tests/e2e/run_stream/_support.py`: the `TargetSink` spy helper for the streaming precondition (about +30).
- `tests/e2e/run_stream/test_sink_wiring.py` (new): AT-S1a, c, n, o, o2, p, m-lite.
- `CHANGELOG.md`: one "Changed" line.

Behavior and failure modes: section 1 failure table and 4.4, with these changes:

| Failure | Behavior |
|---|---|
| A declared table neither streamed nor returned | `TargetTableMissingError` (`target.table_missing`) before vault, quarantine and staging; nothing visible; exit 3 |
| Pass-through: the deferred table replace fails at stack exit | the exception leaves the `with`; `publish_quarantine_after_tables` is never called; `Direct.abort()` drops the staged rows; the old quarantine file keeps its bytes; exit 3 |
| Quarantine rows on a successful pass-through run | the file is published after every table, sink or no sink |

Acceptance tests (red first):

| AT | Red on main | Green after |
|---|---|---|
| AT-S1a, c, n | as section 7 (the spy finds no `write_batches` call) | as section 7 |
| AT-S1o `test_streamed_table_is_not_missing`: one-table auto-chunk run, strict kind | precondition red; with wiring but no `written`, exit 3 `target.table_missing` | exit 0, delivered. Mutation: drop `written` |
| AT-S1o2 `test_table_missing_from_sink_and_outputs_refuses`: two targets, one streams, the other is absent from both `rows_written()` and `result.outputs` (engine hook drops it) | n/a on main (sink not passed); with `written` taken as "all declared", exit 0 | exit 3, `target.table_missing`, nothing visible on the strict kind, no `LATEST` change. Mutation: treat `written` as every declared table |
| AT-S1p `test_pass_through_quarantine_after_tables`, pass-through kind, sink used. (1) one row quarantined, clean run. (2) an earlier run's quarantine sidecar seeded at the path; a fault hook at the final deferred table replace (`_targets.py:695`) | (1) with wiring and no publish call, no quarantine file. (2) with the publish inside the `with`, the new sidecar is visible | (1) quarantine file present with the engine's row count. (2) the hook fired; exit 3; the sidecar bytes equal the seeded bytes; no temp or staged name left in the folder. Mutation: call the publish inside the `with` |
| AT-S1p3 `test_tokenize_pass_through_publishes_quarantine`, beside the direct-tokenize refusal test in `tests/unit/cli_fmt/test_write_targets_missing_table.py:482`. `pointer_supported=False`, relative targets, one quarantined row | with `write_outputs` no longer publishing and no call in `deliver_outputs`, the sidecar is missing | exit 0; the final sidecar bytes equal the engine's emitted quarantine bytes. Mutation: drop the call in `deliver_outputs` |
| AT-S1m-lite `test_streamed_table_counts_in_json`: strict kind, one streamed table named `sales@west` | precondition red; with wiring but no count view, `outcome: not_run`, `rows_out: null` | `outcome: succeeded`, `rows_source: "outputs"`, `rows_out` equal to the row count. Mutation: drop the count view |
| Moved AT-15, AT-83, writer canary, quarantine hook | n/a (existing) | each asserts its fault or hook fired on the sink path; the AT-15 resident control passes unchanged |

Size: source about 50 net, existing-test moves about 80, `_support.py` 30, new tests about 380 (a 100, c 80, n 60, o and o2 50, p 60, m-lite 30), CHANGELOG 2. Total about 545.

Repo: CLI. Full suite: yes (shared e2e fixtures, the delivery path every run uses). Gate: Dennis, then Codex. Stacked with S1b-2: one `gates.sh --full` on the S1b-2 head, then merge S1b-1 and S1b-2 in order.

### 16.5 S1b-2 SINK-COVERAGE (CLI, R2, tests only)

Built on the S1b-1 branch; merges right after it.

Files:
- `tests/e2e/run_stream/test_sink_failures.py` (new): AT-S1d, j, l (per kind).
- `tests/e2e/run_stream/test_sink_run.py` (new): AT-S1e, h, and AT-S1m in full (per kind, nested pass-through folder, `Files` count, envelope paths).

Behavior: none new; S1b-2 only proves S1b-1 per kind.

Acceptance tests: as section 7, with one change. AT-S1e in this slice asserts the `run_pipeline` call spy (no `sink=` on the relationship run), the exit code, delivery, and the orphan withhold. It does not assert `/result/route/sink`; that value is asserted in S1b-3 (AT-S1f). Red-first: each AT is red on CLI main (spy precondition) and green on the S1b-1 head; the builder records one mutation run per AT from section 7.

Size: d 80, e 110, h 50, j 130, l 80, m 90. Total about 540.

Repo: CLI. Full suite: the stack run above. Gate: Codex.

### 16.6 S1b-3 SINK-SURFACE (CLI, R1)

Starts after S1b-2 merges.

Files:
- `src/decoy/cli/run/_result.py`: `sink=ctx._sink_fact` to `build_run_result` (5.5).
- `src/decoy/cli/run/_render.py`: `Sink` fact beside `Route` (5.5).
- `tests/fixtures/release_freeze/json-shapes.json`: `"/result/route/sink": "string"`.
- `CHANGELOG.md`, `docs/cli-reference.md`: the field and the fact, with the note that `used` means the CLI passed the sink, not that every table streamed.
- `tests/e2e/run_stream/test_sink_surface.py` (new): AT-S1f (now also the `post_scan` wire value on the clean relationship run from AT-S1e), g, k.
- `tests/sentry/run/test_one_sink_choke_point.py` (new): class 4 row, H5 rule, no-I/O rule (section 6).
- `tests/e2e/run_stream/test_sink_rss.py` (new): AT-S1b.

Behavior: G5 and 5.5. A refusal before `execute` keeps today's wire form (field absent).

Acceptance tests: AT-S1b, f, g, k as section 7. Red on main: `/result/route/sink` is absent and no `Sink` fact renders; the choke-point sentry fails on a second `run_pipeline(..., sink=` site seeded in its scratch case.

Size: source about 30, snapshot 1, docs about 15, tests about 210 + 190 + 90. Total about 540.

Repo: CLI. Full suite: yes (frozen `--json` shape). Gate: Codex; `gates.sh --full` once at merge.

### 16.7 Notes

- AT-S1b (RSS at 4M and 8M rows) uses the existing opt-in of `tests/e2e/run_stream/test_lazy_perf.py:28`: it runs only with `DECOY_RUN_STREAM_PERF=1`, carries the `serial` marker, and skips off Linux. The ordinary Linux gate skips it. The builder runs it on the Dell and records host, head and the four peaks in the PR body.
- Target format checks: CLI prepare already checks target formats (`_execute.py:390`), and the chunked CSV writer checks the first schema and each later chunk (`_targets.py:744`). The sink path needs no new check.
- S2 and M1 (sections 4.3, 12, 14) stay as written and start after S1b-3. RS-Q8 used its default. No allowlist, baseline or inventory grows: the choke-point sentry is a new rule with no baseline file.

## 17. Revision 5 (2026-12-05): S2 re-based on CLI main

Author: Opus planner, 2026-12-05. Bases: CLI `origin/main` `b62148be` (pin `decoy-engine==0.28.11`, `pyproject.toml:164`), engine tag `v0.28.11`. This section replaces section 4.3, the AT-S2 rows of section 7, the S2 rows of sections 8, 12 and 13 and the S2 row of section 14. Sections 1 to 3 (guarantees G3 and G4, non-goals, failure modes) stay the contract, with the changes in 17.2. S1b-3 (16.6) is not changed by this revision and is still the next slice.

### 17.1 What changed on CLI main since round 2

| Change | Effect on S2 |
|---|---|
| #452: `--chunked` delivers through `DeliverySink.write_chunked` and `publish_tables` (`_execute.py:88-176`) | S2a deletes `_run_chunked_mask` and its `ExitStack`; the chunked branch uses the S1 path (4.4) and `TargetSink`, which already stages through `DeliverySink.write_chunked` (`io/delivery/_engine_sink.py:85`). |
| #481, #511, #514: S1a and S1b merged; `execute` has one `run_pipeline` call (`_execute.py:491-512`) | S2a adds the chunked kwargs to that call. No second call site. |
| `_refuse_chunked_validators` (`_execute.py:301-311`) refuses `validators:` under `--chunked` with `UsageRefusal`, exit 1 | Base `--chunked` no longer runs `validators:` configs. RS-Q9 now covers declared casting only (17.2). |
| #387 merged (2026-11-29) | Its nested-passthrough fixtures (`tests/e2e/test_run_chunked_parquet.py`) are in the S2-0 digest set. The wait on #387 is gone. |
| The chunked route label comes from the engine's `route_evidence_sink` (`_execute.py:235`, `_native_gate.py:308-340`; mixed tables since engine 0.28.11) | `run_pipeline` takes no evidence sink. S2a reads the label from `route_summary(...).backend_mix` (17.4). |
| `_sink_policy.sink_unused_reason` returns `run.sink_unused.large_text` for a lazy Parquet source with a `large_string` column (`_sink_policy.py:55-56`, `:65-87`) | Under `--chunked` that drops the sink and strict stream refuses the run. Base `--chunked` runs such a source. S2a skips that rule under `--chunked` (17.3). |
| 30 test files hook `run_mask_chunked`, `_run_chunked_mask`, `_masked_chunks`, `iter_source_chunks` or `source_schema_and_chunks` (list in 17.7) | Round 2 budgeted 14 files. S2 is now three slices (17.9). |
| `_execute.py` 585 lines, `_prepare.py` 598 lines (run package cap 600), `_native_gate.py` 445, `_sources.py` 581, `exit_codes.py` 392 | S2a is net negative in each. `_prepare.py` must not grow: the fixed-width refusal (-15) pays for the loader call. |

Engine facts at `v0.28.11` that S2 relies on (checked):

- Strict stream refuses with `runtime.streaming_unavailable` before any source row is read (`execution/pipeline/_stream.py:65-69`, `:170-190`): generate tables, no sink, a non-lazy non-empty source, a compatibility decline, and any reason `decide_output_mode` keeps resident (`execution/_chunked_output_sink.py:78-122`): declared casting (`lexeme_columns_by_table`), quarantine, `fidelity_report`, `post_validation`, post-scan models.
- `validators:` no longer keeps a run resident (engine #855). The CLI refusal stays (17.2).
- A relationship config with no integrity and no model check streams; the gate is deferred (`config/_post_scan.py:243-252`). AT-S2b holds.
- `fixed_width` has a lazy backend (`profile/_lazy_build.py:105-114`), and compressed CSV has one since E6. With `--chunked`, every format base `--chunked` reads loads lazily.
- `run_pipeline` keeps `chunked_dispatcher_enabled=True` when `unified_slice_enabled=False` (`execution/_pipeline.py:141`, `:151`), so `--no-native --chunked` still streams. But the chunked lane does not honour `unified_slice_enabled=False`: the flag is read only in `_unified_slice.py:491`, `:502`, and native admission downgrades only for a non-exact adapter (`native/_dispatch.py:406-415`), while the stream path always passes the stock `PandasExecutionAdapter` (`execution/_substrate.py:60-71`). Base `--chunked` turns native off with its own adapter subclass (`_execute.py:178-192`). So `--no-native --chunked` on the S2 path would run compiled kernels (Dennis R1, V1). Engine slice E7 (17.9) fixes this first. The plain `--no-native` run on the auto-chunk lane likely has the same gap today; E7 fixes both, and AT-E7b pins the plain case.

### 17.2 Guarantee and non-goal changes

- G3 holds. The CLI refusals that stay under `--chunked`: generate tables, `--vault`, quarantine, integrity, subset, post-scan models, `validators:` (CLI `UsageRefusal`, unchanged), `--fidelity`, `--post-validate`, `--post-validate-enforce`. Lifted: `fixed_width` sources and `--explain-plan`.
- RS-Q9 (answered 2026-11-30, option a): `--chunked` with declared casting is refused with `runtime.streaming_unavailable`, exit 1, before any source row is read. This is the one declared Breaking change. `validators:` is already refused on main, so it is not a change.
- New, gained by the move (all visible, none changes a value): `--chunked` runs report progress events, a route summary, `/result/route/sink` and per-table `rows_out` in `--json`; a relationship run also reports the deferred post-scan block. `--threads` now applies to `--chunked` (base forced one native thread, `_execute.py:237`; output bytes do not depend on the thread count, engine `native/_chunked_entry.py:569`).
- Non-goal, recorded as a follow-up: lifting the `validators:` refusal under `--chunked` now that the engine runs validators on streamed routes. It needs its own acceptance tests (a failing validator publishes nothing) and is not V1.

### 17.3 Behavior (replaces 4.3)

One branch in `execute`. `ctx.chunked` adds `execution_mode="stream"` and `chunk_size_rows=ctx.chunk_size or DEFAULT_CHUNK_SIZE` to the one `run_pipeline` call. Everything else in 4.4 runs unchanged on both kinds of run.

Sink. `sink_unused_reason` under `--chunked` returns None or `VAULT`, `TARGET_FORMAT` or `CLOUD`, and all three are refused before `execute` (`_prepare.py:510`, `check_target_formats(chunked=True)`, `_require_local_io_endpoints`). The `POST_SCAN` and `LARGE_TEXT` checks apply to plain runs only. Why `LARGE_TEXT` does not apply: its job is to keep a plain sink run's Parquet schema equal to the no-sink run's. The reference for `--chunked` is base `--chunked`, which also writes each chunk's own type. AT-S2j pins this.

Source loading. `check_before_read(..., chunked=True)` runs `_check_chunked_tables` and then returns `prepared_sources(...)` as the plain branch does, so the declared-source check runs once before any reader exists (G-ONE-DECLARED-READ). `_prepare.py` then calls a new `_load_chunked_sources(config_dict, base_dir, prepared)` in `_execute.py` (no flag argument on `_load_sources_from_config`). It returns `lazy_sources(...)` for every materialized source, and raises `UsageRefusal(text, code="chunked_source_not_lazy")` for the first materialized source that has no lazy candidate, before `read_source` is called for any table. Exit 1.

Value-free errors. Base `--chunked` wraps its own reader with `_value_free` and `_value_free_failure(..., reading=True)` (`_execute.py:195-246`). Under S2 the engine reads the lazy sources. S2a step 0, before any code change: run `tests/e2e/chunked_route/test_chunked_read_failures.py` cases on CLI main as a plain run (no `--chunked`), on the companion node. Step 0 also runs, as plain runs with `--verbose` and with `--json`, the masking-time value cases of `tests/e2e/test_run_chunked_parquet.py`: AT-C12 (`:648-685`, which holds the only `__cause__ is None` assertion), AT-C14 and `TestLateRefusedValue` (`:687-698`, `:738-758`). Base strips the cause of `chunked_passthrough_value_unrepresentable` (`_value_free.py:57-60`, applied at `_execute.py:240-246`); after S2 that error leaves `run_pipeline`, and the run handler prints the chained traceback under `--verbose` (`_errors.py:407`, `ui/output.py:96-114`). The fix is planned, not conditional: S2a adds one rule in `cli/run/_errors.py`, before any traceback or envelope is built: an engine error whose code is a value-carrying code (`chunked_passthrough_value_unrepresentable` and the coded read refusals that `_value_free_failure` handles today) is replaced by a fresh error of the same code and fixed text, with no `__cause__` and no `__context__`, by moving `_value_free_failure`'s classification there. If step 0 finds a plain-run case that leaks today, the same rule fixes it, and the builder reports it as a plain-run V1 fix. `_value_free`, `_no_close` and any part of `_value_free_failure` the new rule does not use are deleted; `is_out_of_memory` stays.

Route label. `classify_route(chunked=True, ...)` reads `route_summary(quality_metrics)`: `compiled_kernel_ran` true and `backend_mix == "compiled"` gives `chunked stream (native)`; `compiled_kernel_ran` true and any other mix gives `chunked stream (mixed)`; `compiled_kernel_ran` false gives `chunked stream (pandas)`, whatever the mix (an Arrow-plus-Python table counts as pandas, as base does at `_native_gate.py:329-337`; Dennis R1 V2-LOG 6). The labels are unchanged strings. `_chunked_route_label`, `_table_state` and the `chunked_evidence` parameter are deleted. If a fixture in `tests/e2e/chunked_route/test_chunked_route_labels.py` gets a different label under this rule, the builder stops and reports; the rule is not tuned per fixture.

Exit code. One code-keyed rule in `exit_code_for`: `getattr(exc, "code", None) == reasons.runtime.STREAMING_UNAVAILABLE` gives `EXIT_USAGE` (1). A row in `tests/unit/test_exit_code_for.py`.

Refusal edits. `_ChunkedFixedWidthError`, its `_prepare.py:513-527` block and its two `exit_codes.py` rows are deleted. `_ChunkedReportFlagError` drops `--explain-plan` from its condition and message (`_prepare.py:493-508`). `_ChunkedGenerateError`, `_ChunkedQuarantineError`, `_ChunkedIntegrityError`, `_ChunkedVaultError`, `_refuse_chunked_subset`, `_refuse_chunked_validators`, `refuse_unchecked_chunked` and `_check_chunked_tables` (with its `check_chunked_compatibility` loop, which keeps today's refusal text and exit for a declined strategy) stay as they are.

Deleted (pre-GA hard delete): `_run_chunked_mask`, `_pandas_only_adapter_type`, `_masked_chunks` (`_execute.py:88-246`), the chunked branch of `execute` (`:454-479`), `iter_source_chunks`, `source_schema_and_chunks`, `_all_string_schema` and `_parquet_chunks` (`cli/_sources.py:502-581`, `parquet_schema` at `:566` kept) and their `cli/io` exports. `parquet_schema` stays (`io/_source_facts.py:52`).

Relationships without integrity under `--chunked`: as 4.3 of round 2. The sink is passed, the engine defers the gate, `_note_chunked_key_check_skipped` still warns, and `_deliver.py:179` still does not withhold.

### 17.4 Failure modes (S2 rows; the section 1 table holds for the rest)

| Failure | Behavior |
|---|---|
| A source format with no lazy backend under `--chunked` | `chunked_source_not_lazy`, exit 1, no source row read (AT-S2h) |
| A config strict stream cannot take (declared casting, a strategy the chunked lane declines) | `runtime.streaming_unavailable`, exit 1, no source row read (AT-S2e, AT-S2g) |
| A late bad byte or a corrupt block in a lazy source | coded read refusal, exit 3, no source value in `--json` or `--verbose` (AT-S2i) |
| Out of memory at reader creation or iteration | capacity, exit 5 (AT-S2i) |
| A fault in the second table after the first is staged | nothing published (S1 rule, AT-S1c covers the shared path; S2-0 digest cell for a two-table config) |
| A `large_string` Parquet source | runs with the sink; schema and bytes equal base (AT-S2j) |
| The engine dispatcher runs a compiled kernel under `--no-native` | prevented by E7 before S2a; AT-S2c and AT-E7a pin it |
| A masking-time engine error carries a source value in its cause | the `_errors.py` rule replaces it with a fixed-text error of the same code, no cause or context (AT-S2m) |

### 17.5 Acceptance tests (replaces the AT-S2 rows of section 7)

S2-0 adds the digest pins on main. S2a must keep them green, with only the named exceptions.

| AT | Slice | Test | Red before | Green after | Mutation |
|---|---|---|---|---|---|
| AT-S2a | S2-0 (pins), S2a (holds) | `tests/e2e/run_stream/test_chunked_unified.py::test_chunked_digests`: each config of the digest set runs `--chunked --chunk-size 2` (and 3 for the multi-chunk Parquet cases). Compare exit code, the set of published files, the sha256 of every target file and the Parquet schema (metadata included) with `tests/e2e/run_stream/chunked_digests.json`. Digest set: every config in `tests/e2e/test_run_chunked.py` and `tests/e2e/test_run_chunked_parquet.py` that exits 0 today (including #387's nested passthrough, nullable int and decimal), a `.csv.gz` source, a two-table config, a relationship config with no integrity (FK shapes of 5.4), a `large_string` Parquet source, a header-only CSV source (main writes `"email"\n`, AT-C8 `test_run_chunked_parquet.py:493-510`), a zero-byte CSV source and an empty Parquet source | S2-0 is green on main by construction; the builder records the digests on main with the module's `__main__` block (`python -m tests.e2e.run_stream.test_chunked_unified --record`, no environment variable) and commits them | S2a: every entry equal. No exception is planned: main already writes a header for a header-only CSV. If an entry differs (for example the zero-byte CSV), the builder stops; a change is accepted only as a named exception in the S2a PR with the Tech lead's ruling, never by re-recording | let the engine regroup rows into its own row-group size (drop `chunk_size_rows`): Parquet digests go red |
| AT-S2b | S2a | `--chunked` with relationships, no integrity | n/a on main (sink not passed) | exit 0; `chunked_key_check_not_run` and the engine's deferred post-scan warning both reported | drop the CLI warning |
| AT-S2c | S2a | `--no-native --chunked` with the companion installed; and the `--no-native` cells of `TestValuesPandasRefuses` and `TestLateRefusedValue` (`test_run_chunked_parquet.py:648-685`, `:749-758`) unchanged | without the E7 pin: compiled kernels run and the refusal cells flip to exit 0 | `compiled_kernel_ran` is False; digest equal to the S2-0 entry; the refusal cells keep exit 3 | drop `_native_gate.run_pipeline_kwargs` from the call (valid once E7 makes the flag reach the lane) |
| AT-S2d | S2a | `--chunked` on a `fixed_width` source, and `--chunked --explain-plan` | exit 1 with `_ChunkedFixedWidthError` and `_ChunkedReportFlagError` | both exit 0; the explain-plan section renders | keep either refusal |
| AT-S2e | S2a | `--chunked` on a config with a strategy the chunked lane declines and no other route | today: the CLI compatibility refusal fires first; the test seeds a decline the CLI check does not see (patch the engine's `_compat_failure` to return one fact) | exit 1, `runtime.streaming_unavailable`, reader spy shows no data row read | drop the `exit_code_for` rule (exit 3) |
| AT-S2f | S2a | `--chunked` with each of `--fidelity`, `--post-validate`, `--post-validate-enforce` | n/a (unchanged refusal) | exit 1, `_ChunkedReportFlagError` naming the flag, no source opened | delete the class |
| AT-S2g | S2a | `--chunked` on a declared-casting config | today it runs | exit 1, code `runtime.streaming_unavailable`, no source row read (the run handler shows the code's fixed text, `_errors.py:108-135`; the test does not assert a fact in the message) | let the CLI pass it through without stream mode |
| AT-S2h | S2a | `--chunked` with a seam that makes `lazy_sources` omit one table | n/a | exit 1, `chunked_source_not_lazy`, `read_source` never called (spy) | fall back to `read_source` |
| AT-S2i | S2a | `tests/e2e/chunked_route/test_chunked_read_failures.py`: every existing case parametrized over `route` in (`chunked`, `plain`); capacity injection moved from `decoy_engine.run_mask_chunked` to the lazy reader's creation and its batch iterator (the `LazySource` the engine is handed) | the plain cells per the 17.3 step 0 result | every existing assertion unchanged for both routes: no source value in JSON or verbose output, exit 3 with the coded refusal, exit 5 with the capacity kind for all three memory exceptions at both stages | translate a capacity error into the read refusal |
| AT-S2j | S2a | the `large_string` Parquet entry of AT-S2a, plus a `run_pipeline` spy | today: base path, no sink | the spy sees `sink=TargetSink` and `execution_mode="stream"`; digest equal | apply `LARGE_TEXT` under `--chunked`: exit 1 |
| AT-S2k | S2a | `tests/e2e/run_progress/test_run_progress_events.py::test_the_chunked_route_feeds_the_sink` unskipped; `test_the_chunked_engine_api_still_takes_no_sink` deleted | skipped | a `phase` event arrives on a `--chunked` run | drop the progress kwargs on the chunked call |
| AT-S2l | S2a | `tests/e2e/chunked_route/test_chunked_route_labels.py` re-pointed to the route summary; `tests/unit/test_native_gate.py:146` moves from `chunked_evidence=` to a route-summary fixture, with an Arrow-plus-Python cell | n/a | every existing label unchanged; Arrow plus Python labels `pandas` | map `mixed` to `native` |
| AT-S2m | S2a | AT-C12, AT-C14 and `TestLateRefusedValue`, each run through the CLI on both routes with `--verbose` and with `--json` | after the route move without the `_errors.py` rule: the cause text reaches `--verbose` | exit 3, coded refusal, no value marker in stdout or stderr, the surfaced error has `__cause__ is None` and `__context__ is None` (asserted through the run-handler seam) | drop the cause-stripping in the `_errors.py` rule |

### 17.6 Choke points (replaces the S2 rows of section 8)

- One `run_pipeline` call site per run entry: as section 8 round 2 (`tests/sentry/run/test_one_run_pipeline.py`, allowed at `(src/decoy/cli/run/_execute.py, execute)` and `(..., execute_preview)`, `run_mask_chunked` banned under `src/decoy/` in all four import shapes). S2b adds it. If S1b-3's `tests/sentry/run/test_one_sink_choke_point.py` already pins the `execute` site, S2b extends that file instead of adding a second one.
- The plain-twin guard for AT-S2i (`test_read_failure_cells_have_plain_twins`): as round 2, in the same sentry file.
- `tests/sentry/io_policy/test_csv_writer_guards.py` today guards `_run_chunked_mask` and `_masked_chunks` (one stream factory, no `next()`, every target staged). Those functions go. S2a deletes that guard's chunked half; the rule it guarded (one writer, staged, publish after every table) is now held by S1's `TargetSink` tests and choke-point sentry. The CSV-writer half of the file stays.
- `tests/sentry/io_policy/test_declared_read_choke_point.py` and `test_target_writes.py` list `(cli/run/_execute.py, _run_chunked_mask)` as an allowed site. S2a removes the entries (shrink only). `tests/sentry/allowlist-before.json` and `tests/sentry/baselines/output-placement-allow.json` lose their `_execute.py` chunked entry (shrink only). No baseline, allowlist or ceiling grows.

### 17.7 Existing tests S2a moves in place

Each move keeps its assertions. A hook on a deleted name moves to the seam that does the same job on the shared path. The builder lists any test that needed more than a re-point.

| Files | Hook today | Moves to |
|---|---|---|
| `tests/e2e/delivery_sink/test_sink_chunked.py`, `tests/e2e/cli_fmt/test_csv_run_wide_preflight.py`, `tests/sentry/io_policy/run_outputs/test_run_output_inventory.py`, `tests/e2e/test_source_csv_dialect.py`, `tests/e2e/test_atomic_output.py`, `tests/e2e/project_layout/test_run_placement.py` | wrap or replace `decoy_engine.run_mask_chunked` to inject a fault or count calls | wrap `TargetSink.write_batches` (fault after the first batch) or `decoy_engine.run_pipeline` (call count). Assert the hook fired |
| `tests/e2e/test_run_native.py`, `tests/e2e/test_run_validate_always.py`, `tests/e2e/test_run_missing_extras.py`, `tests/e2e/project_layout/test_layout_gate.py`, `tests/e2e/project_layout/test_run_surfaces.py`, `tests/e2e/integrity/test_run_models.py`, `tests/e2e/run_native/test_companion_required.py` | "must not be called" spies on `run_mask_chunked`, `_run_chunked_mask`, `iter_source_chunks`, `source_schema_and_chunks` | the same spy on `decoy_engine.run_pipeline` and `decoy.cli.io.lazy_sources` (not called on a refused run) |
| `tests/e2e/test_run_chunked_parquet.py` (AT-C17 calls `_run_chunked_mask` directly), `tests/e2e/cli_fmt/test_run_chunked_csv_schema.py`, `tests/e2e/cli_fmt/test_chunked_null_text_chunk.py`, `tests/e2e/cli_fmt/test_target_format_dispatch.py`, `tests/e2e/dup_defects/test_dup_defects_e2e.py`, `tests/e2e/first_user/test_items_run.py`, `tests/e2e/test_run_chunked.py` | direct calls or name references | drive `decoy run --chunked` through the CLI runner; a direct call becomes a run on a two-row config, and every converted value-refusal test runs with `--verbose` and with `--json` and asserts the value markers are absent (AT-S2m) |
| `tests/unit/test_sources_dialect.py` (`iter_source_chunks` cases) | the deleted reader | delete the chunk-reader cases; the dialect cases for `read_source` stay |
| `tests/e2e/test_run_reason_envelope.py:207`, `tests/unit/test_exit_code_for.py:127` | `_ChunkedFixedWidthError` and its exit row | drop the row; add the `streaming_unavailable` row |
| `tests/unit/test_native_gate.py:146` | `chunked_evidence=` | AT-S2l |
| `tests/e2e/chunked_route/test_chunked_read_failures.py`, `test_chunked_route_labels.py`, `tests/e2e/run_progress/test_run_progress_events.py` | as AT-S2i, AT-S2l, AT-S2k | as those ATs |
| `tests/sentry/io_policy/test_csv_writer_guards.py`, `test_declared_read_choke_point.py`, `test_target_writes.py`, `tests/sentry/allowlist-before.json`, `tests/sentry/baselines/output-placement-allow.json` | the deleted functions | 17.6 |
| `tests/e2e/test_explain_command.py` | asserts the `explain chunked` text names `run_mask_chunked` | S2b, with the text |

### 17.8 Placement and design notes

New files, all tests: `tests/e2e/run_stream/test_chunked_unified.py` and `tests/e2e/run_stream/chunked_digests.json` (beside the S1 run-stream e2e tests), `tests/sentry/run/test_one_run_pipeline.py` (beside S1b-3's sentry, or folded into it, 17.6). No new source module. `_load_chunked_sources` goes in `cli/run/_execute.py` beside `_load_sources_from_config`, because the refusal is a run refusal and `cli/io` must not import `decoy.cli.run` (section 8, H5).

Design notes: no new structure. The change removes the second execution path, so one rule (strict stream plus the one sink) serves both kinds of run. `_load_chunked_sources` is a separate function, not a `lazy_only` flag on the shared loader (house style: no flag arguments). The route label reads the engine's `backend_mix`, the one fact the engine already computes for every route, instead of a CLI copy of per-table evidence rules.

Established solutions: unchanged from round 2 (section 2). The digest pin in S2-0 is the characterization-test pattern (Feathers, *Working Effectively with Legacy Code*, ch. 13): record what the old path produces, then change the path under that record.

### 17.9 Slices (replaces the S2 row of section 14)

| Slice | Repo | Contents | Size | Waits on | Gate | Full suite |
|---|---|---|---|---|---|---|
| S2-0 CHUNKED-PINS | CLI | AT-S2a harness and digests recorded on CLI main; the two-table, relationship, `.csv.gz`, `large_string`, empty-CSV and empty-Parquet fixtures it needs. Tests only | 3 files, about 350 lines | none (may build beside S1b-3) | Codex | no (new tests only); T1 plus the new file |
| E7 NO-NATIVE-ON-LANE | engine | `run_pipeline(unified_slice_enabled=False)` reaches the chunked lane's native preflight: `native/_dispatch.py` downgrades a native admission to the oracle with one new coded decline (registered reason, value-free), at the same place as the adapter check (`:406-415`), so the stream path and the auto-chunk lane both honour it. AT-E7a: strict stream with the flag off and the companion installed records `compiled_kernel_ran` False and the oracle's bytes. AT-E7b: the plain auto-chunk run with the flag off, same assertions. Mutation: drop the new check. CHANGELOG line | about 4 files, about 150 lines | none | Codex (R2: Dennis then Codex if the decline touches the frozen reason catalog) | no, unless the reason catalog is frozen-contract; then yes |
| S2a CHUNKED-ON-PIPELINE | CLI | 17.3 source changes in `_execute.py`, `_prepare.py`, `_native_gate.py`, `exit_codes.py`, `_sink_policy.py`, `cli/_sources.py`, `cli/io/__init__.py`, `run/_value_free.py`; the empty-CSV digest change; AT-S2b to S2l; the moves of 17.7 except the explain text; the sentry and baseline shrinks of 17.6; the `--json` shape snapshot if a chunked case is in it; CHANGELOG "Changed" and "Breaking" lines | source about +90 and -330; tests about +450 changed or added, about 30 files (most are re-points of 2 to 10 lines) | S1b-3 merged; S2-0 merged; an engine release carrying E7 and the CLI repin to it (the repin may ride in S2a) | Dennis, then Codex | yes: moves and deletes tests, edits baselines, frozen `--json` shape. One `gates.sh --full` on the S2b stack top |
| S2b CHUNKED-SURFACE | CLI | the one-pipeline sentry and plain-twin guard (17.6); `decoy explain chunked` (`explain.py:384`) and `docs/cli-reference.md` text; the docstrings that name `run_mask_chunked` (`api.py:547`, `extras.py:129`, `cli/run/__init__.py:7`); `tests/e2e/test_explain_command.py`; `docs/` pages that say `--chunked` refuses `fixed_width` or `--explain-plan` | about 8 files, about 280 lines | stacked on S2a; merges right after it | Codex | the stack run above |

S2a is above the 650-line guide on file count, not on added lines. The extra files are re-points that cannot leave S2a: each one breaks or turns vacuous the moment the chunked branch moves. If the S2a build passes 650 added lines, the builder splits the 17.7 "must not be called" spy row into a follow-up tests-only slice stacked on S2a (those spies pass vacuously, they do not go red) and reports it.

### 17.10 Frozen contracts (S2 rows, replaces the S2 rows of section 13)

- `decoy run --chunked`: fixed-width sources and `--explain-plan` now run; declared-casting configs exit 1 with `runtime.streaming_unavailable` (RS-Q9). CHANGELOG "Breaking" names the declared-casting change. (Revision 5 round 0 also named an empty-CSV change; main already writes the header, so it is dropped, Dennis R1.)
- `--json` of a `--chunked` run gains `/result/route/*` (route summary, `sink`), per-table `rows_out` and, on a relationship run, the deferred post-scan block. Additive. The shape snapshot moves only if it has a chunked case.
- Exit codes: `runtime.streaming_unavailable` and `chunked_source_not_lazy` are 1. The `_ChunkedFixedWidthError` row leaves `exit_codes.py`.

### 17.11 Owner and Tech lead questions

None new. RS-Q9 was answered (a) on 2026-11-30; this revision narrows it to declared casting, because `validators:` is already refused on main. Tech choices taken on the recommended option, no reply needed: keep the CLI `validators:` refusal under `--chunked` (follow-up to lift it); `--threads` applies to `--chunked`; `LARGE_TEXT` applies to plain runs only.

### 17.12 Pre-mortem (S2 additions)

- The digests are tied to the pinned pyarrow. A pyarrow bump between S2-0 and S2a turns AT-S2a red with no behavior change. Guard: S2a re-records only if `uv.lock` changed pyarrow, on CLI main first, and says so in the PR.
- A test move hides a lost assertion. Guard: 17.7 requires each moved test to assert its hook fired; the Dennis gate checks the moves file by file.
- The plain run leaks a value on a late read error (17.3 step 0). Guard: AT-S2i plain cells; the fix goes in the one classification site.

### 17.13 Review record

- Dennis R1 (2026-12-05, head `29121748d`): GO-WITH-FIXES, 2 V1 and 5 V2-LOG. Gate record `/home/cam/.config/harness/gate/verdicts/21a80e594fb2.dennis.json`. Folded: V1-1 (`--no-native` does not reach the chunked lane: new engine slice E7, S2a waits on its release); V1-2 (masking-time value causes: the `_errors.py` rule is planned, AT-S2m); V2-LOG 3 (AT-S2g asserts the code only); 4 (no empty-CSV change: main already writes the header); 5 (missing test files and docstrings added to 17.7 and S2b; `_value_free` leftovers deleted); 6 (label mapping fixed in 17.3); 7 (CLI main moved one docs-only commit to `5a84adf1`, no cited file changed).

### 17.14 Codex R1 folds (revision 5.2; overrides 17.3 to 17.9 where they differ)

Codex R1 (review-low, head `e5af83770`): NO-GO, 10 V1 and 2 V2-LOG, output `/home/cam/scratch/rs-s2-plan/codex-r1.out`. Each V1 is a place where the strict stream path differs from base `--chunked`. The rule for all of them: S2 keeps base `--chunked` output and refusals, except the declared changes of 17.2 and 17.10. Engine-side fixes go into E7 (widened) and a new engine slice E8; CLI-side fixes go into S2a. Every case below gets an S2-0 pin recorded on main first, so a gap shows as a digest or exit-code diff, not a review argument.

| # | Gap (base vs S2 path) | Fix and place | Pin |
|---|---|---|---|
| C1 | Empty Parquet source to a CSV target: base writes nothing (`cli/io/_targets.py:724-727`); `TargetSink` writes a header (`_engine_sink.py:76`, `csv_header_only`) and can replace an existing file | S2a, `_engine_sink.py`: `csv_header_only` is true only when the source format is CSV (the header-only CSV case of AT-C8); a non-CSV source that yields no batch publishes nothing, as base | S2-0: empty Parquet to CSV with an existing target file; bytes unchanged after the run |
| C2 | `large_string` passthrough with short values: base narrows (`native/_chunked_schema_rule.py:330`); the auto-chunk lane widens before the sink (`_pipeline_auto_chunk.py:397`) | E8: on the strict stream with a sink, the lane applies the base width rule to passthrough columns before the sink; one function, called from the place that widens today | S2-0 and AT-S2j: a passthrough `large_string` column with short values, Parquet target, schema equal to base |
| C3 | Empty Parquet source: base keeps allowed footer metadata through `output_schema` (`_targets.py:729`); the engine strips metadata before the sink (`_chunked_output_sink.py:566`) | E8: the empty-table schema handed to the sink goes through `output_schema` (the existing sanitizer), not a full strip | S2-0: an empty pandas-authored Parquet file; output schema metadata equal to base |
| C4 | `--no-native` under E7: oracle preflight picks passthrough carry with the stock adapter (`_chunked_oracle.py:244`), so an unread `time64[ns]` value can pass where base exits 3 | E7 widened: the native-off intent is applied before carry selection and before mixed-route admission, not only at native admission | E7 gate runs the early and late refusal cases (`test_run_chunked_parquet.py:648-685`, `:749-758` engine twins); AT-S2c |
| C5 | Strict routing applies auto-route vetoes such as `fpe_join_group` (`execution/_planner.py:377`); base calls `run_mask_chunked` and runs the job | E8: in `execution_mode="stream"`, the planner applies only the stream-capability checks (`decide_output_mode`, `_shape_failure`, `_compat_failure`, `_source_failure`), not the auto-route preference vetoes. A veto that marks a real stream incapacity becomes a coded `streaming_unavailable` fact instead | S2-0: a passing FPE join-group fixture; digest equal |
| C6 | A table with no target: base skips it before masking (`_execute.py:148`); the shared sink consumes it, so a late bad value there blocks a healthy sibling | S2a: `_execute.py` hands `run_pipeline` the config narrowed to targeted tables, the same set base masks (one helper, reused from the base skip) | S2-0: two tables, one targetless with a late bad value; the targeted table publishes, exit as base |
| C7 | The `_errors.py` rule replaces the error, but `print_traceback` builds Rich `Traceback()` from the active exception (`ui/output.py:106`) | S2a: for value-carrying codes the handler prints the code and fixed text only and never calls `print_traceback`; the replaced error is built outside any `except` block | AT-S2m keeps the stderr marker assertion under `--verbose` |
| C8 | Raw Parquet decoder errors (`OSError`, `ArrowInvalid`) leave the engine uncoded (`fileaccess/_errors.py:391`); base translates them at the read boundary (`cli/run/_value_free.py:63`) | S2a: `_load_chunked_sources` wraps each lazy source so creation and every batch advance go through the kept `_value_free` translation; capacity errors pass through (`is_out_of_memory`). `_value_free.py` stays with that one job; only the dead parts go | AT-S2i: corrupt Parquet footer and corrupt row group; coded refusal, no value markers, `--verbose` and `--json` |
| C9 | Declared casting: CLI pre-scan (`_prepare.py:581`) and engine profiling (`_pipeline_context.py:343`, `:509`) read rows before the strict refusal | E8 exports one value-free precheck, `stream_precheck(config) -> reason | None`, built from the existing casting predicate, that reads no data. S2a calls it in `check_before_read(chunked=True)` before pre-scan and before `run_pipeline`; the engine calls the same function before profiling on the stream path | AT-S2g: spies on descriptor profiling, pre-scan and lazy batch reads; none called |
| C10 | `backend_mix` is run-wide: compiled plus Arrow gives `compiled` (`_route_summary.py:327`); base labels a compiled table beside an Arrow-only table `mixed` (`_native_gate.py:320`) | S2a: the label is computed per table from each table's `executed_backend` entries in `quality_metrics` (the same entries `route_summary` reads), with base's rule from `_native_gate.py:320-337`; 17.3's `backend_mix` mapping is withdrawn | AT-S2l keeps the two-table assertion at `test_chunked_route_labels.py:83` |

V2-LOG folds: (11) S2a also updates `tests/unit/test_source_format_dispatch.py:311`, `:319` and `tests/e2e/test_run_flags.py:338`; spies on deleted names move in the same slice (`monkeypatch.setattr` raises on a missing name, `test_run_validate_always.py:91`); `lazy_sources` is patched where `_execute` looks it up; AT-S2f tells a data read apart from the zero-byte readability check (`preflight/_checks.py:71`). (12) The S2a row now lists `cli/run/_errors.py`, AT-S2m and the kept `_value_free.py`; its digest instruction is "every entry equal", as 17.5 says.

Slices after this fold (replace the E7 and S2a rows of 17.9 where they differ):

| Slice | Repo | Scope | Waits on | Review | Full suite |
|---|---|---|---|---|---|
| E7 NO-NATIVE-ON-LANE | engine | as 17.9, plus C4: native-off applied before carry selection and mixed-route admission | none | Codex | no |
| E8 STREAM-PARITY | engine | C2, C3, C5, C9 (engine half: `stream_precheck` exported and called before profiling). About 6 files, about 350 lines. CHANGELOG | none (may run beside E7) | Dennis, then Codex (touches the planner) | yes |
| S2-0 CHUNKED-PINS | CLI | as 17.9, plus the C1, C2, C3, C5, C6 and C8 fixtures | none | Codex | no |
| S2a CHUNKED-ON-PIPELINE | CLI | as 17.9, plus C1, C6, C7, C8, C9 (CLI half), C10, and the V2-LOG 11 and 12 files | S1b-3, S2-0, an engine release with E7 and E8, CLI repin | Dennis, then Codex | yes |

Technical choices taken (recommended option, no owner question): keep base behavior for every C row rather than declare new Breaking changes; put engine parity fixes in the engine, not as CLI workarounds.

### 17.15 Codex R2 folds (revision 5.3; overrides C6 and C9 of 17.14)

Codex R2 (scoped, review-low, head `c9ac3f68e`): NO-GO, output `/home/cam/scratch/rs-s2-plan/codex-r2.out`. Findings 1 to 5, 7, 8, 10, 11 and 12 ADDRESSED. Two NOT ADDRESSED and one new V1, all folded here. The two-round Codex cap is reached; this fold needs one scoped confirm (Codex, 17.15 only) before S2a starts. S2-0, E7 and the S1b-3 slice are not affected by these folds.

- C6 replaced (R2 findings 6 and new V1). Narrowing the config breaks two cases: the engine checks every supplied source schema against the table list (`profile/_declared_columns.py:192`, `:342`), and an FK child needs its targetless parent's column declarations (`execution/_chunked_fk_edge_checks.py:66`, `:435`). New rule: S2a passes the full config; E8 adds one optional strict-stream parameter, `stream_tables: frozenset[str] | None`. Admission, declared-column checks and FK edge checks use the full config. Only the listed tables are read, masked and handed to the sink, as base does at `_execute.py:148`. The CLI passes the targeted set and supplies lazy sources for that set only. Pins in S2-0: the two-table late-bad-value case of 17.14, plus a targeted FK child with a targetless parent (digest equal to base). Technical choice taken (recommended): a named engine parameter, not a CLI config rewrite.
- C9 amended (R2 finding 9). `check_before_read(chunked=True)` is too late: DuckDB acquisition reads rows at `cli/run/_prepare.py:426`, and `check_before_run` at `:449` can profile local sources. S2a calls `stream_precheck(config)` as the first step of the `--chunked` prepare path, before acquisition and before `check_before_run`. AT-S2g adds spies on DuckDB acquisition and the capacity profile; none is called.

Slice change: E8 scope adds `stream_tables` (about 60 more lines, still Dennis then Codex, full suite). S2a scope adds the earlier precheck call site.

## 18. Revision 6 (2026-12-05): the tail slices re-checked (old names C1b, C2, M1)

Author: Opus planner, 2026-12-05. Bases: CLI `origin/main` `09156ece` (pin `decoy-engine==0.28.11`, `pyproject.toml:164`), engine `origin/main` `cb8036513` (`v0.28.11`). This copy of the file is revision 5.3 from `plan/run-stream` (`4eec663a8`) plus this section. Sections 1 to 17 stay the contract. This section maps the old slice names to the current ones, re-anchors S2a and S2b, and replaces the M1 rows of sections 7, 12 and 14.

### 18.1 Name map and what is left

The roadmap row and the slice ledger still say "C1a, C1b, C2, M1". Those names are from revision 6.5 of the old CLI plan. Round 2 of this plan renamed them (section 14).

| Old name | Current slices | State on 2026-12-05 | Left to build |
|---|---|---|---|
| C1a (target sink, run folder) | S1a, S1b-1, S1b-2, S1b-3 | S1a CLI #481, S1b-1 CLI #511, S1b-2 CLI #514 merged; S1b-3 in development (`feat/rs-s1b3-sink-surface`) | S1b-3 only |
| C1b (target sink, fixed folder) | the same S1 slices | done. The sink is passed on every delivery kind: `sink_unused_reason` has no fixed-folder code (`src/decoy/cli/run/_sink_policy.py:27-31`), and S1b-2 runs each AT per kind, the fixed folder included (`tests/e2e/run_stream/test_sink_run.py:159-175`, `KINDS`) | nothing. Close the ledger slice; do not start a builder |
| C2 (strict `--chunked`) | S2-0, E7, E8, S2a, S2b | S2-0 at the gate (`test/rs-s2-0-chunked-pins`); E7 (`feat/rs-e7-no-native-on-lane`) and E8 (`feat/rs-e8-stream-parity`) in the engine merge train | S2a, then S2b |
| M1 (measurement) | M1a, M1b (18.4) | not started | both |

Ledger change for the Tech lead: drop C1a and C1b, replace C2 with S2a and S2b, replace M1 with M1a and M1b. The roadmap row text changes in the PR that merges this plan to engine main, not here.

### 18.2 S2a and S2b: still needed, and why they are V1

Still needed. On CLI main `--chunked` is a second run path: `_run_chunked_mask` and `_masked_chunks` call `decoy_engine.run_mask_chunked` (`src/decoy/cli/run/_execute.py:88-246`), and `execute` forks on `ctx.chunked` (`:454`). Row 63a promises one code path with `--chunked` as a strict switch. Nothing merged or in flight removes the fork: S2-0 only pins base output, E7 and E8 only make the engine lane equal to base.

The plan text is sections 17.3 to 17.15, with 17.14 and 17.15 overriding where they differ. It passed Dennis R1, Codex R1 and R2, and the scoped Codex confirm on 17.15. No behavior or acceptance test changes in this revision.

### 18.3 S2a and S2b: re-anchor on today's main

Line numbers that moved since the revision 5 base (`b62148be`). CLI #528 (`b01d73e9`) deleted 13 lines of `_prepare.py` just after old `:459` and 8 lines of `_errors.py` just after old `:238`.

| Cited in section 17 | On `09156ece` |
|---|---|
| `_prepare.py:426` (DuckDB acquisition), `:449` (`check_before_run`) | unchanged |
| `_prepare.py:493-508` (`_ChunkedReportFlagError`) | `:480-496` (the raise closes at `:496`) |
| `_prepare.py:510` (vault refusal) | `:497-498` |
| `_prepare.py:513-527` (`_ChunkedFixedWidthError` block) | `:500-514` |
| `_prepare.py:581` (pre-scan) | `:568`; `check_before_read` is called at `:567` |
| `_prepare.py` length 598 | 585. The cap is 600, so the 17.1 rule "must not grow" now has 15 lines of room. The rule stays: S2a is net negative in this file |
| `_errors.py:407` (traceback print) | `:399`. `:108-135` is unchanged |
| `exit_codes.py` | the file is `src/decoy/cli/exit_codes.py` |
| `_execute.py` (every cite) | unchanged on main, 585 lines. The S1b-3 branch diff does not touch this file today; S2a still re-reads every `_execute.py` cite by function name after S1b-3 merges, in case its review rounds change that |

Changes that land with the open slices. The S2a builder checks each one on its own base before the first edit.

- S2-0 as built moves the chunked fixtures into `tests/e2e/run_stream/_chunked_cases.py` and cuts about 400 lines from `tests/e2e/test_run_chunked_parquet.py` and about 90 from `tests/e2e/test_run_chunked.py`. Every line cite into those two files in 17.3, 17.5 and 17.7 is dead after S2-0 merges. Use the names: `TestValuesPandasRefuses` (AT-C12), `TestLateRefusedValue`, `TestFarDateRefused`, `TestChunkedKeepsSourceTypes`, and the AT-C17 test that imports `_run_chunked_mask`. S2-0 also adds `tests/native_waiver.py`; a converted test that needs the companion waiver uses it and adds no second waiver.
- E7 as built: the decline is `reasons.route.NATIVE_OFF_REQUESTED`. AT-S2c asserts `compiled_kernel_ran` is False and may also assert this code.
- E8 as built: `stream_precheck(config) -> str | None` is exported from `decoy_engine.execution` (`execution/__init__.py`), and `run_pipeline` takes `stream_tables: frozenset[str] | None`. E8 does not add `stream_precheck` to the top-level `decoy_engine` package. The CLI imports engine names from the top level. First step of S2a, before any code: check the import the CLI may use against `tests/sentry/test_engine_import_surface.py` and `tests/sentry/test_engine_internal_boundary.py`. If the top-level name is needed, it is a one-line engine export that rides the same engine release; the builder reports it to the Tech lead and does not add an allowlist entry.
- S1b-3 adds `tests/sentry/run/test_one_sink_choke_point.py`. Rule 17.6 holds: S2b extends that file and adds no second sentry file.

Waits, unchanged from 17.14: S2a starts when S1b-3 and S2-0 are merged, an engine release carries E7 and E8, and the CLI is repinned to it (the repin may ride in S2a). S2b is stacked on S2a.

File overlap with open work. S2a cannot build beside any of them.

| Open slice | Files S2a or S2b also edit |
|---|---|
| S1b-3 (CLI) | `src/decoy/cli/run/_execute.py`, `src/decoy/cli/run/__init__.py`, `CHANGELOG.md`, `docs/cli-reference.md`, `tests/fixtures/release_freeze/json-shapes.json`, `tests/sentry/run/test_one_sink_choke_point.py` |
| S2-0 (CLI) | `tests/e2e/test_run_chunked.py`, `tests/e2e/test_run_chunked_parquet.py`, `tests/e2e/chunked_route/test_chunked_read_failures.py`, `tests/e2e/run_stream/test_chunked_unified.py`, `tests/e2e/run_stream/chunked_digests.json` |
| E7, E8 (engine) | no shared file. S2a needs their release |

### 18.4 M1 re-planned (replaces the AT-M1 row of section 7, the M1 row of section 12 and the M1 row of section 14)

Still needed. The owner put the measurement in V1 (row 63a, 2026-11-06 and 2026-11-19): how far plain `decoy run` streams Parquet and CSV, the gain from threads, one end-to-end `decoy run` at 10M rows, and SEQ against OOC for FK jobs from 10k to 1M rows. No record on either main holds these numbers for the current run path (`E:docs/records/2026-11-19-engine-speed-and-route-completeness.md:201`).

Why the old M1 rows cannot be built as written:

- "The section 1 sweep of revision 6.5" is not in this file. It is in `docs/plans/2026-11-08-run-stream.md` on the CLI branch `plan/run-stream-r6-5`. Its harness (`docs/plans/run-stream-evidence/drive.py`, `gen.py`, `engine_cell.py`) is on that branch only, and its config form and route labels are from 2026-11-08.
- "One Linux VM" meant a GCP VM. GCP is off since 2026-12-01. The Linux host is the Dell (WSL2).
- The row names no test, no file and no command.

#### Behavior

M1 changes no product code. It adds one benchmark driver and one record.

Driver: `scripts/bench/run_stream_m1.py` (CLI; CODEMAP "Benchmark tooling", `CODEMAP.md:80`; it imports no private product module). Three verbs:

- `prepare --rows N --dir D`: writes the `customers` Parquet fixture with `scripts/bench/fixtures.py` (`write_fixture`, the seeded chunked writer; no second fixture writer), then writes the same rows as `customers.csv` one row group at a time with `pyarrow.csv`, so `prepare` stays bounded in memory.
- `cell --rows N --source parquet|csv --mode plain|chunked --native-mode default|no_native [--threads T] --dir D`: runs one `decoy run` in a fresh process and prints one JSON line. The run is launched as `python -m decoy run ... --json` through `/usr/bin/time` (`-v` on Linux, `-l` on macOS). `--native-mode no_native` adds `--no-native` to the launch; `default` adds no native flag.
- `sweep --sizes 1M,4M,10M,16M --dir D --out FILE [--rounds 3]`: probes the companion (rule below), then runs the cell matrix, each cell `--rounds` times, and appends one JSON line per run to `FILE`. There is no flag that states the companion state.

Pipeline. One `.decoy` text in the driver, over the `customers` fixture:

```
decoy 1

pipeline run_stream_m1 {
  seed 42
  secret ref("env:DECOY_BENCH_MASK_KEY")
  mask customers from <source> to parquet("out/customers.parquet") {
    email  : hash in customer_email
    ssn    : redact
    street : redact
    keep customer_id, first_name, last_name, phone, city, postcode, birth_date, balance, status
  }
}
```

`<source>` is `parquet("<dir>/customers.parquet")` or `csv("<dir>/customers.csv", header: true)`. `hash` names its namespace (`in customer_email`); the engine refuses `hash` without one. The secret is a reference to the environment variable `scenarios.KEY_ENV` (`DECOY_BENCH_MASK_KEY`, `scripts/bench/scenarios.py:28`). `cell` makes the key itself: `secrets.token_hex(scenarios.KEY_BYTES)` per call, held in memory, passed to the child through that one variable only (the pattern of `scripts/bench/_attempt.py:360-361`). The key is never written to the JSON line, the output file or the record. This is the workload class of revision 6.5 (chunk-safe scalar strategies, no declared casting), so the same text runs plain and under `--chunked` on both source formats. The `MASK` scenario of `scripts/bench/scenarios.py` is not used: its `faker`, `date_shift` and `bucketize` rules need typed columns that a CSV source does not give, and the sweep must compare the same job across all four cells.

Step 0 of M1a, before the driver is written: on a test node with the S1b-3 CLI head, run this pipeline by hand at 2,000 rows in the four cells (Parquet and CSV, plain and `--chunked`), with the key variable set and `--json`. All four must exit 0. Save the plain Parquet document and the `--chunked` Parquet document; they become the two golden files of AT-M1b. If a cell does not exit 0, the builder stops and reports; the pipeline is not changed to make it pass.

The JSON line. Every field comes from the launch arguments, the child process or the run's `--json` envelope as the S1b-3 CLI writes it. Nothing is parsed from the summary card.

Envelope paths: one table, and the golden files are the authority. The driver holds one constant, `ENVELOPE_PATHS`, that maps each envelope-read field to its path and says whether the path is required on a successful run. The line builder reads the envelope only through that constant. AT-M1b walks the same constant over the two golden envelopes of step 0. So a path is written once, and a wrong path fails on the real files, not in review. The paths below are what the S1b-3 code says today (`src/decoy/cli/run/_result.py:476-481` puts the engine document under `result`; `tests/fixtures/release_freeze/json-shapes.json` lists `/result/producer/*`, `/result/route/*` and `/native_route`). If a required path does not resolve in a golden envelope at step 0, the builder corrects that row of `ENVELOPE_PATHS` from the golden file and names the change in the PR. That is a correction of this table, not a plan change, and needs no new plan review. The builder never edits a golden file to fit the table.

| Field | Envelope path | Required on a successful run |
|---|---|---|
| `route_mode` | `result.route.execution_mode` | yes |
| `sink` | `result.route.sink` | no (absent on a pre-S2a `--chunked` run) |
| `route_label` | `native_route.label` | yes |
| `decoy_version` | `result.producer.cli_version` | yes |
| `engine_version` | `result.producer.engine_version` | yes |
| `delivery_state` | `result.tables[name=customers].delivery.state` | yes |
| `delivery_output` | `result.tables[name=customers].delivery.output` | yes |

The full line:

| Field | Source | Rule |
|---|---|---|
| `rows`, `source`, `mode`, `threads`, `round` | launch arguments | `threads` is null when `--threads` was not passed |
| `native_mode` | launch arguments | `default` or `no_native`: what the driver asked for |
| `companion` | the probe of the companion rule | `healthy` or `absent`: what `sweep` found in the cell interpreter; null on a bare `cell` call |
| `exit` | child exit code | kept as is, also when the document is missing |
| `wall_s`, `peak_rss_bytes` | `/usr/bin/time` | bytes on both platforms (`parse_peak_rss`) |
| `route_mode` | `result.route.execution_mode` | string or null |
| `sink` | `result.route.sink` | the string when the key is present; null when the key is absent. The S1b-3 CLI omits the key on every `--chunked` run and on a refusal before `execute` (`tests/e2e/run_stream/test_sink_surface.py`, the `"sink" not in` cells). After S2a a `--chunked` run carries it |
| `route_label` | top-level `native_route.label` | the string as written; null when `native_route` is absent |
| `native` | derived from `route_label` by one table | `native (compiled kernel)` and `chunked stream (native)` give `native`; `chunked stream (mixed)` gives `mixed`; `pandas (streamed lane)`, `pandas (legacy adapter)`, `chunked stream (pandas)` and `unified slice (no compiled kernel)` give `pandas`; any other label gives null. There is no `native_executed` boolean in the document, and `native_route.state` is null on every chunked run, so the label is the one fact that covers both modes |
| `rows_out` | the Parquet footer of the delivered target | `pq.ParquetFile(target).metadata.num_rows`, the rule of `scripts/bench/_attempt.py:152-159`. The document's `tables[].rows_out` can be null and is not used |
| `streamed` | derived | true only when `route_mode == "chunked"` and `sink == "used"` |
| `usable` | derived | false when `exit` is not 0, or the document has no `result` object (the CLI can exit 0 after `run_result_build_failed`, `src/decoy/cli/run/_result.py:343-351`), or the `customers` table's `delivery.state` is not `delivered`, or the target is missing, or `rows_out` differs from `rows`. A line with `usable: false` is never a number in the record |
| `decoy_version`, `engine_version` | `ENVELOPE_PATHS` (`result.producer.cli_version`, `result.producer.engine_version`) | null when the envelope has no `result` |
| `host`, `platform` | this machine | |

Companion rule: detected, not declared. The CLI requires a healthy companion before it reads a row unless `--no-native` is passed (`_native_gate.require_companion`, `src/decoy/cli/run/_prepare.py:365-366`). So a default run on a host without the companion is refused, not slow. Before any cell, `sweep` asks the engine's public probe, in a child process of the same interpreter that runs the cells: `python -c` calling `decoy_engine.native_companion_status()` and printing `ok`, `present` and the `reason` token. This is the probe the CLI gate itself uses (`src/decoy/_native_gate.py:113-116`, `:198-201`), so the driver and the CLI cannot disagree. The driver adds no detection of its own.

- `ok` is true (`companion: "healthy"`): two passes over the same matrix. Pass 1 is `native_mode: "default"`, pass 2 is `native_mode: "no_native"`. The two passes differ in the `native_mode` field, so a default run that fell back to pandas (`native: "pandas"`, `native_mode: "default"`) cannot be mistaken for the `--no-native` comparison. A healthy host can never lose its default pass, because nothing an operator types selects the passes.
- `present` is false (`companion: "absent"`): one pass, every cell with `native_mode: "no_native"`. The record says the host has no companion and that its numbers are the Python path.
- `present` is true and `ok` is false (a broken install): `sweep` prints the reason token, measures nothing and exits 1. A broken companion is fixed or removed first; it is not benchmark evidence.
- The probe process fails or prints something else: `sweep` measures nothing and exits 1.
- Then `sweep` runs one 2,000-row plain Parquet cell in the first pass's mode. If that line is not `usable`, `sweep` writes the line, measures nothing more and exits 1.

AT-C2d (the installed companion wheel takes `--threads`) stays with the release gate (section 14 note).

Cell matrix per host and per pass: sizes 1M, 4M, 10M and 16M; source Parquet and CSV; mode `plain` and `chunked`; three rounds each. Thread cells: Parquet, `plain`, 4M and 16M, `--threads 1` and `--threads 8`. The 10M Parquet `plain` cell is the owner's end-to-end 10M run.

FK cells (engine, no new code): `scripts/fk_memory_probe.py --mode sequential` and `--mode out_of_core` with `--sweep 10000,100000,1000000 --json`, three rounds, on the Dell.

Hosts: the Mac mini (macOS arm64, 16 GB) and the Dell (Linux, WSL2). One run at a time on each host, under the box-wide lock.

Record: `docs/records/2026-12-xx-run-stream-m1.md` (CLI), `Status: record`. One table per host and pass with the median and the min to max of wall time and peak RSS per cell, and each cell's `route_mode`, `sink`, `streamed`, `route_label`, `native` and `native_mode`; then the commands, host, CPU count, memory, CLI head, engine version and companion state. A short "what this shows" list answers the three owner questions. It gives the earlier numbers of revision 6.5 section 1 beside the new ones where the cell is the same (16M Parquet and CSV, plain and `--chunked`).

#### Failure modes

| Failure | Behavior |
|---|---|
| `/usr/bin/time` prints kilobytes on Linux and bytes on macOS | one parser, `parse_peak_rss(text, platform) -> int` bytes; AT-M1a |
| The key variable is not set for the child | cannot happen through the driver: `cell` builds the child environment and always sets `DECOY_BENCH_MASK_KEY`; AT-M1d asserts it on the launch |
| The host has no companion | the probe says `present: false`; every cell runs with `--no-native`, one pass; AT-M1e |
| The companion is installed but broken, or the probe fails | `sweep` exits 1 before any measured cell; AT-M1e |
| A cell exits non-zero | the line keeps `exit`, has `usable: false` and null document fields; `sweep` goes on and exits 1 at the end; the record lists the cell as failed |
| A cell exits 0 but the document has no `result`, or the table was not delivered, or the footer row count is wrong | `exit` stays 0, `usable: false`; `sweep` goes on and exits 1 at the end; AT-M1b2 |
| A cell that should stream ran resident with the sink passed | `sink` is `used` but `route_mode` is not `chunked`, so `streamed` is false. `sink: used` alone means only that the CLI passed the sink (`_sink_policy.py:90`); the engine can still take a resident route. AT-M1c fails the record review on such a cell |
| The fixture does not fit on disk | `scripts/bench/fixtures.py` `check_disk` refuses before writing (`DiskShort`); the driver passes it through, exit 1 |
| A noisy host | three rounds; the record gives min and max; a cell whose max is more than 1.5 times its min is marked high variance (the rule of `scenarios.HIGH_VARIANCE_RATIO`), not dropped |
| The 16M CSV cells do not fit the Mac's 16 GB | the cell is recorded as failed with its exit code and peak; that is a finding, not a harness fault |

#### Acceptance tests (red first)

All unit tests are in `tests/unit/bench/test_run_stream_m1.py`. Before M1a every one is red because the module does not exist.

| AT | Slice | Test | Green after | Mutation |
|---|---|---|---|---|
| AT-M1a | M1a | `test_peak_rss_is_bytes_on_both_platforms`: a saved `time -v` text and a saved `time -l` text for the same peak | both parse to the same byte count | drop the Linux `* 1024` |
| AT-M1b | M1a | `test_cell_line_matches_the_real_run_documents`: the two golden documents from step 0, `tests/unit/bench/golden/run_stream_m1_plain.json` and `run_stream_m1_chunked.json`, written by the real S1b-3 CLI and committed unedited except for paths made relative. The test feeds each to the line builder with a two-group Parquet target of 2,000 rows | plain: `route_mode` and `sink` equal `result.route.execution_mode` and `result.route.sink` of the file, `route_label` equals `native_route.label`, `native` follows the label table, `rows_out` is 2,000 from the footer, `usable` true. Chunked (pre-S2 form): the file has no `result.route.sink` key and the line has `sink: null`, `streamed: false`, `route_label` starting `chunked stream`, `native` from the label though `native_route.state` is null, `rows_out` 2,000 from the footer though `tables[].rows_out` may be null, `usable` true. A third case adds `"sink": "used"` and `"execution_mode": "chunked"` to a copy of the chunked file (the post-S2a form) and gets `streamed: true`. The test walks `ENVELOPE_PATHS`, the constant the line builder reads through: every required path resolves in both golden files, and each line field equals the value at its path, so `decoy_version` and `engine_version` equal `result.producer.cli_version` and `result.producer.engine_version` of each file. The test names no path of its own. A hand-made stub cannot stand in, and a wrong path fails here on the real files | read `rows_out` from the document; or map an unknown label to `pandas`; or change one path in `ENVELOPE_PATHS` |
| AT-M1b1 | M1a | `test_every_known_route_label_maps_to_one_native_value`: the seven labels of the table, plus one unknown label | the seven map as the table says; the unknown gives null | map `chunked stream (mixed)` to `native` |
| AT-M1b2 | M1a | `test_sweep_goes_on_after_unusable_cells_and_exits_1`: a stub launcher (process control only; it replays the golden documents) makes cell 2 exit 3 with no document, and cell 3 exit 0 with a document that has no `result` object | cell 2 has `exit: 3`, `usable: false`; cell 3 has `exit: 0`, `usable: false`; every later cell has a line; `sweep` returns 1 | stop at the first failure; or treat exit 0 as usable |
| AT-M1b3 | M1a | `test_csv_twin_has_the_same_rows`: `prepare --rows 2000` with `row_group_rows=1000` in a temp folder; the test asserts the Parquet file has two row groups | the CSV row count is 2,000 and the first and last `customer_id` equal the Parquet file's | write only the first row group |
| AT-M1d | M1a | `test_cell_launch_carries_the_key_and_the_namespace`: a recording launcher | the child environment holds `DECOY_BENCH_MASK_KEY` as 64 hex characters, two `cell` calls get different keys, the pipeline text holds `secret ref("env:DECOY_BENCH_MASK_KEY")` and `hash in customer_email`, and the key is in neither the JSON line nor the pipeline file | pass the key on the command line; or drop `in customer_email` |
| AT-M1e | M1a | `test_passes_follow_the_probed_companion_state`: a recording launcher and a stub for the probe child only (the probe call itself is one line and is run for real in step 0 and the smoke). Four cases: probe healthy, probe absent, probe broken (`present` true, `ok` false), probe process fails | Healthy: pass 1 launches have no native flag and `native_mode: "default"`, pass 2 launches have `--no-native` and `native_mode: "no_native"`, every line has `companion: "healthy"`. Absent: every launch has `--no-native`, every line has `native_mode: "no_native"` and `companion: "absent"`, one pass. Broken and failed probe: exit 1 and zero cell launches. The `sweep` parser has no argument that states the companion state. A preflight line with `usable: false` gives exit 1 and no measured launch | skip the default pass when the probe is healthy; or run cells when the probe is broken; or drop `native_mode` from the line |
| AT-M1c | M1a (smoke), M1b (full) | evidence, checked by the record reviewer against the JSON lines. M1a attaches to its PR the lines of `sweep --sizes 1M --rounds 1` from the Mac. M1b commits the record with every cell of the matrix from both hosts and the FK cells from the Dell | Rules on the lines. (1) Every number in the record comes from a line with `usable: true`. (2) M1b, each plain Parquet cell at 4M rows or more: `streamed: true`, that is `result.route.execution_mode == "chunked"` and `result.route.sink == "used"` in the run's document. `sink: used` with any other `execution_mode` fails the review. (3) M1b, each `chunked` cell, both formats: the same rule, `streamed: true` (S2a puts `--chunked` on the sink path). (4) M1a smoke, which runs before S2a: each `chunked` cell has `route_label` starting `chunked stream` and `sink: null`; rule 3 does not apply yet. (5) A plain CSV cell that is not `streamed` is reported as a finding with its `route_mode`; it does not fail the review. (6) Every line carries `native_mode`, and a host whose lines say `companion: "healthy"` has both passes, and the record states the probe output per host | none (evidence only, no time or memory threshold) |

The unit tests run on a test node through the runbook (`/home/cam/obsidian-vault/10_Projects/decoy/TEST-RUNBOOK.md`), not on the devbox: `pytest -q tests/unit/bench/test_run_stream_m1.py`. The builder does not run T1. Done state for M1a: that file passes, the four step 0 cells exit 0, and the Mac 1M smoke lines are in the PR body with `native_mode` on every line and `usable: true` on every successful cell.

#### Slices (replace the M1 row of section 14)

| Slice | Repo | Contents | Files | Size | Waits on | Gate | Full suite |
|---|---|---|---|---|---|---|---|
| M1a MEASURE-DRIVER | CLI | `scripts/bench/run_stream_m1.py`, `tests/unit/bench/test_run_stream_m1.py`, the two golden documents under `tests/unit/bench/golden/`, AT-M1a to M1e, step 0, the 1M smoke on the Mac in the PR body | 4 new | about 260 source, about 280 tests, plus the two captured documents | S1b-3 merged (the `sink` field in `--json`). No wait on S2 | Codex | no (new files only); T1 plus the new test file |
| M1b MEASURE-RECORD | CLI | the full sweep on the Mac and the Dell on the S2b head or later, the FK cells on the Dell with the pinned engine, `docs/records/2026-12-xx-run-stream-m1.md`, the row 63a text in `docs/roadmap/groups/run.md` | 2 | about 180 | S2b merged and the CLI repinned to the engine release with E7 and E8 | Codex (record review, AT-M1c) | no (docs only) |

Why two slices: the driver needs no S2 code, so it can be built and reviewed while S2a waits on the engine release. The numbers must come from the final run path, so the record waits for S2b. M1a must not run the full sweep; numbers taken before S2a do not go in the record.

File overlap with open work: none for M1a (four new files; it edits no file under `scripts/bench/`, so PERF-GUIDE work in that folder is not touched). M1b edits `docs/roadmap/groups/run.md`, which every roadmap PR touches; it rebases at merge.

Reuse: fixture writer, disk check and the variance rule from `scripts/bench/`; `scripts/fk_memory_probe.py` in the engine. Not reused: `scripts.bench.run` itself. Its machine classes are the GCP shapes and the Mac (`scenarios.CLASSES`), it has no CSV source, no `--chunked` and no thread cells, and its records feed the public performance page. M1 evidence must not enter that record set. `tests/e2e/run_stream/_perf_driver.py` is a test helper that patches a private name; M1 does not use it.

### 18.5 Build order

1. Now: nothing in this tail edits files that are free today except M1a, and M1a waits on S1b-3 for the `sink` field. If the Tech lead wants a builder started before S1b-3 merges, M1a can be built on the S1b-3 branch head and rebased; it shares no file with S1b-3.
2. After S1b-3 and S2-0 merge and the engine release with E7 and E8 is pinned: S2a, then S2b on top.
3. After S2b merges: M1b.

### 18.6 Review record

- Codex R1 (2026-12-05, head `608845cb2`, output `/home/cam/scratch/prs/codex-rs-tail-plan.out`): 18.3 passes, every anchor resolves. 18.4 M1a NO-GO, 4 V1 and 2 V2-LOG. All six are folded in this revision (M1 rev 2):
  1. V1, the hash workload had no namespace and no key: the pipeline text is now written out with `hash in customer_email` and `secret ref("env:DECOY_BENCH_MASK_KEY")`; `cell` makes a key per call and passes it by that one variable; AT-M1d.
  2. V1, a host without the companion refuses the default matrix, and the line did not say which native mode was asked for: `sweep --companion present|absent` is required; absent runs every cell with `--no-native`; present runs a `default` pass and a `no_native` pass; `native_mode` and `companion` are fields on every line; a 2,000-row preflight catches a wrong value; AT-M1e.
  3. V1, AT-M1b could pass on a stub the CLI never writes: it now reads two documents captured from the real S1b-3 CLI in step 0; the field table gives the absent-sink rule, the label-to-`native` mapping (no `native_executed`), `rows_out` from the Parquet footer, and `usable`; AT-M1b2 adds exit 0 with no `result` object.
  4. V1, AT-M1c took `sink: used` as streaming evidence: a cell is `streamed` only when `result.route.execution_mode == "chunked"` and `result.route.sink == "used"`; a resident run with `sink: used` fails the review.
  5. V2-LOG, anchors: the report refusal is `_prepare.py:480-496`, the vault refusal `:497-498`, the fixed-width block `:500-514`; the `_execute.py` row says the S1b-3 diff does not touch it today.
  6. V2-LOG, the AT-M1b3 mutation survived: the test uses `row_group_rows=1000` and asserts two row groups.
- Codex R2 (2026-12-05, head `91489a36c`, output `/home/cam/scratch/prs/codex-rs-tail-plan-r2.out`): the six round 1 items closed; NO-GO on 2 new V1 in the evidence contract. The two-round cap is reached, so this fold (M1 rev 3) is the advisor's change of approach, not a third patch round. It replaces the declared `--companion` flag of item 2 above:
  1. V1, AT-M1b asserted a top-level `producer`; the real envelope has `result.producer.*`. Root cause: the plan and the test each spelled envelope paths by hand. Now one constant, `ENVELOPE_PATHS`, is read by the line builder and walked by AT-M1b over the step 0 golden envelopes; the golden files are the authority and the builder corrects a table row from them without a new plan review. The producer rows are `result.producer.cli_version` and `result.producer.engine_version`.
  2. V1, a healthy host declared `absent` lost its default pass. Root cause: the state was declared. The flag is removed; `sweep` detects the state with the public `decoy_engine.native_companion_status()` in the cell interpreter, the probe the CLI gate uses. Healthy always gets both passes, absent gets the `--no-native` pass, broken or a failed probe exits 1 with zero launches; AT-M1e covers the four cases.
- Next step: one scoped Codex confirm on 18.4 (these two folds only) before M1a starts. This section changes no S2 behavior, so S2a and S2b need no new plan gate.
