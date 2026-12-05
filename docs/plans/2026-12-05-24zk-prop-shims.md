# 24zk PROP-SHIMS: the engine shim slices, re-anchored on main (amendment to the PROP batch plan)

Status: plan

Owner: Cam. Date: 2026-12-05. Row: 24zk PROP-SHIMS (CLI `docs/roadmap/groups/health.md`, 1.0 table).
Repo: decoy-engine. Base: engine `origin/main` `a3da041ec` (0.28.11). CLI base for the status
check: `origin/main` `e1ac5913`.
Parent: `docs/plans/2026-11-16-prop-batch.md` revision 7 on branch `docs/plans-prop-reanchor-1125`
(`031a6a63b`), section 4 (items D1 to D13) and section 10 (slices E-S2a1, E-S2a2, E-S2b). This
amendment replaces those three slice rows. It changes no other part of the parent.
Risk: R1 for every slice (private import paths, no intended behavior change). Reviews: this
amendment gets one plan review round; code gate Codex only.
Revision 2 (2026-12-05) folds Codex round 1: the D7 source importers use the public
`decoy_engine.profile` path; E-S2b1 gains the importer at `chunked/_oracle_step.py:26`; D9 is
deleted in E-S2a2 and `_pipeline_routing.py` stays (both decided, section 12).
Rules consulted: dev-rules `README.md`, `00-universal.md`, `risk-and-exceptions.md`,
`development-loop.md`, `proportionality.md`, `testing.md`, `refactoring.md`; engine `CLAUDE.md`;
vault `TEST-RUNBOOK.md` for where tests run.

## 1. Why an amendment

The roadmap row says "the D6 manifest half waits on a plan amendment". That text is stale. The D6
manifest half merged as CLI #416 (`e0a8b6dd0`, 2026-11-28) from the CLI plan
`docs/plans/2026-11-25-prop-shims-d6-manifest.md`, and C-S1b merged as CLI #528 (2026-12-05). No
CLI work is left on row 24zk.

What is left is the engine half, and the parent's anchors for it are ten days old. State of each D
item on the bases above:

| Item | State | Owner |
|---|---|---|
| D1, D3, D4 | Merged (CLI #312) | done |
| D2, D3 `exit_codes.py` site | Merged (CLI #528) | done |
| D5 | The older-engine comment is gone; `_report_kwargs` is a plain dict (CLI `src/decoy/cli/run/_execute.py:482`) | done with row 24zi C-F1a1 (CLI #495) |
| D6 | Both halves merged (CLI #313, CLI #416) | done |
| D7 | Open. The shim module and 24 old-path importers exist | this plan, E-S2a1 |
| D8 | Open in four modules | this plan, E-S2b1 and E-S2b2 |
| D9 | Open. The alias warns and names "Removal: v0.30" (`src/decoy_engine/quality/dp_budget.py:499`), and a test pins the warning (`tests/unit/quality/test_dp_budget_deprecated_path.py:25`) | this plan, E-S2a2 (decided: delete now) |
| D10, D11 | Open. Both modules exist | this plan, E-S2a2 |
| D12 | Done. `_dispatch_sink` calls a sink once and does not retry on `TypeError` (`src/decoy_engine/context.py:103`) | done with row 24zj |
| D13 | Out of scope in the parent | none |

## 2. Guarantee and non-goals

Guarantee: after the four slices, the three shim modules are gone, no file under `src/`, `tests/`
or `scripts/` imports a name through the old paths listed in section 5, and the engine gives the
same output on every route as before. Each slice changes import statements and deletes dead code
only.

Non-goals:

- No new sentry and no new baseline. The parent gave E-S2a2 a "re-export sentry". It is dropped
  here: 37 `# noqa: F401` re-export lines exist in 16 non-`__init__` modules under
  `src/decoy_engine/`, and this plan removes 10 of them. A sentry over the rest would need a new
  baseline with about 27 rows. That is ratchet growth and needs an owner sign-off. It goes to
  V2-LOG (section 15).
- No test that pins the absence of a deleted module. Ruff (`F401`), the import check and the
  searches in section 7 are the evidence; a pin of an incidental fact is not added.
- No change to `execution/_pipeline_routing.py`. It stays as the routing patch surface
  (decided, section 12).
- No public name moves. `decoy_engine.profile.LazySource` and
  `decoy_engine.execution.out_of_core.LazySource` both stay.
- No module-size ceiling is raised and no census row is added.

## 3. Established solutions

Search run: the parent plan's D rules, and how `execution/` imports `LazySource` today. Found:
the public export `decoy_engine.profile.LazySource` (`src/decoy_engine/profile/__init__.py:45`) is
the same class as `profile._readers.LazySource`, and `execution/` already imports from the public
package at module scope (`src/decoy_engine/execution/pipeline/_subset_stage.py:28`). So every
importer, source and test, takes the public line `from decoy_engine.profile import LazySource`,
as the parent says. Nine new dependencies on the private `_readers` module are not added. The
shim already runs the `decoy_engine.profile` package import (it imports a submodule of it), so
the import order at run time does not change.

The refactorings are from Fowler's catalog: Remove Middle Man (D7, D10, the D8 re-exports) and
Inline Function (D11). No outside research applies beyond that.

## 4. Behavior

| # | Input | Result |
|---|---|---|
| B1 | Any run on any route | Same output, same route labels, same errors as on the base |
| B2 | `import decoy_engine.execution.out_of_core._source` | `ModuleNotFoundError` (after E-S2a1) |
| B3 | `import decoy_engine.execution._fk_key_compat` or `._chunked_adapter_gate` | `ModuleNotFoundError` (after E-S2a2) |
| B3a | `from decoy_engine.quality.dp_budget import OpenDpReleaseSession` | `ImportError` (after E-S2a2); the class is at `decoy_engine.quality.dp_session` |
| B4 | `from decoy_engine.execution._chunked_fk import CHUNK_SAFE_STRATEGIES` (and the other pure re-exports in section 5) | `ImportError` (after E-S2b1, E-S2b2) |
| B5 | A chunked run with a passthrough FK that would lose precision in pandas | Refused with the same code as today, for any adapter passed in |

## 5. The sites (read at `a3da041ec`)

### D7, slice E-S2a1

Delete `src/decoy_engine/execution/out_of_core/_source.py` (16 lines).

Source importers. Each changes one line to `from decoy_engine.profile import LazySource`
and keeps its place (module level, inside a function, or under `TYPE_CHECKING`). All paths are
under `src/decoy_engine/execution/`: `out_of_core/__init__.py:33`, `out_of_core/_preflight.py:28`,
`out_of_core/_relation.py:24`, `out_of_core/_rewrite_pass.py:44`, `out_of_core/_route_policy.py:42`,
`out_of_core/_runner.py:89`, `out_of_core/_stage.py:27`, `out_of_core/_stream_driver.py:90`,
`out_of_core/_stream_driver_support.py:26`.

Script. Changes to `from decoy_engine.profile import LazySource`:
`scripts/build_floor_probe.py:56` (keep its `# noqa: E402`).

Tests. Each changes one line to `from decoy_engine.profile import LazySource`:
`tests/fileaccess/scratch/test_scratch_plain_host.py:24`,
`tests/fileaccess/test_x4_scratch_and_names.py:19`, `tests/parity/_d1a_hash_data.py:29`,
`tests/parity/_dcomp_ooc_shapes.py:30`, `tests/parity/_ooc_temporal_fk.py:26`,
`tests/parity/test_out_of_core_route_seam_parity.py:40`,
`tests/perf/test_out_of_core_reorder_multi_edge_memory.py:124`,
`tests/perf/test_out_of_core_reorder_wide_raw_memory.py:75`,
`tests/perf_fixtures/fk_relational.py:34`, `tests/unit/execution/_stream_driver_harness.py:28`,
`tests/unit/execution/test_pipeline_route_exec_ooc_memory_preflight.py:20`,
`tests/unit/execution/test_route_policy_wide_key_fallback.py:40`,
`tests/unit/execution/test_stream_driver_lifecycle.py:25`.

`tests/unit/execution/test_out_of_core_source.py:20` imports the shim as `LazySourcePrivate`, and
`test_lazy_source_is_public_export` (`:33`) compares it with the package export. See AT-1.

### D10 and D11, slice E-S2a2

D10. Delete `src/decoy_engine/execution/_fk_key_compat.py` (23 lines). In
`src/decoy_engine/execution/_pandas_adapter.py` the import at `:54` becomes
`from decoy_engine.execution._fk_keys import fk_key_value`, and the two calls at `:580` and `:686`
call `fk_key_value`. The file stays at 695 lines (ceiling 700 at
`tests/sentry/test_module_size.py:119`). The comment at `tests/sentry/test_module_size.py:118`
loses its sentence about the compat wrapper. In
`tests/unit/execution/test_pandas_adapter_helper_kills.py` the import at `:14`, the docstring
clause at `:3` and `TestFkKeyValueWrapper` (`:38-45`) go. That class grades the wrapper only, so
it is obsolete once the wrapper is gone; `fk_key_value` keeps its own tests.

D11. Delete `src/decoy_engine/execution/_chunked_adapter_gate.py` (29 lines). In
`src/decoy_engine/execution/_chunked_oracle.py` (585 lines) remove the import at `:33` and replace
the conditional at `:345-349` with `guard_passthrough_fk_columns = passthrough_fk_columns`. The
comment at `:342-344` becomes one line: the chunked route always ingests through pandas, so the
guard always applies. The subtraction at `:352` builds a new set, so `passthrough_fk_columns` is
not mutated. In `tests/unit/execution/test_de10_chunked_fk_passthrough.py` the banner and the test
at `:355-376` go (obsolete: they call the deleted predicate), and AT-2 is added in their place.

D9. In `src/decoy_engine/quality/dp_budget.py` delete the module `__getattr__` (`:499-517`, to
the end of the file). Delete `tests/unit/quality/test_dp_budget_deprecated_path.py` (39 lines):
it tests the alias only. The docstring at `src/decoy_engine/quality/dp_session.py:15` already
says the class is imported from `dp_session`; it stays. The slice adds a changelog fragment
`changelog.d/prop-shims-d9.md` with a `Breaking:` line that names
`decoy_engine.quality.dp_budget.OpenDpReleaseSession` and the new path. Codex found no old-path
caller on CLI or platform `origin/main`; engine code imports from `quality.dp_session`
(`src/decoy_engine/quality/dp.py:98`).

### D8 part 1, slice E-S2b1: `_chunked_fk.py` and `_mem_estimate.py`

`src/decoy_engine/execution/_chunked_fk.py:22-34` re-exports eight names it does not use:
`fk_hash_strategy_columns_for_table`, `fk_passthrough_columns_for_table`,
`reject_lossy_chunked_fk_passthrough` (owner `_chunked_fk_runtime.py`) and
`_DECIMAL_UNPROVABLE_FAMILY`, `CHUNK_SAFE_STRATEGIES`, `DTYPE_INVARIANT_STRATEGIES`,
`NAMESPACE_REQUIRING_STRATEGIES`, `_dtype_family` (owner `_chunked_fk_vocab.py`). Delete both
import blocks and the sentence at `:8-9` that says the module re-exports both. If ruff then
reports a name the module body does use, keep that one import without the `noqa`.

Known old-path importers. Each retargets the moved names to the owner module and keeps
`gate_fk_child_edges`, `EDGE_CHECKS`, `FkEdge` and `_col_index_from_config` on `_chunked_fk`:
`src/decoy_engine/execution/_chunked.py:191`, `src/decoy_engine/execution/_chunked_oracle.py:35`,
`src/decoy_engine/execution/_chunked_fk_dtype.py:40`,
`src/decoy_engine/execution/chunked/_oracle_step.py:26` (a module-level import of
`reject_lossy_chunked_fk_passthrough`; it moves to `_chunked_fk_runtime`, or
`decoy_engine.execution.chunked` fails to import), `tests/native/test_native_dispatch.py:19`,
`tests/unit/execution/test_dgrn_windowed_date.py:37`,
`tests/unit/execution/test_group_key_chunked.py:37`,
`tests/unit/execution/test_text_mask_chunked.py:61`,
`tests/unit/execution/test_chunked_fk_helper_kills.py:16`. Comments that name
`_chunked_fk.<name>` (`src/decoy_engine/config/_tables.py:124`,
`src/decoy_engine/execution/_chunked.py:157`, `src/decoy_engine/execution/_chunked_fk_dtype.py:163`,
`src/decoy_engine/execution/_chunked_fk_dtype_safety.py:47`) change to the owner module's name.

`src/decoy_engine/execution/_mem_estimate.py:87-89` holds one explicit re-export,
`_FIXED_WIDTH_DTYPE_BYTES as _FIXED_WIDTH_DTYPE_BYTES`. The module uses the dtype names itself
(`:129`, `:191`, `:201`), so the import stays as one plain import. The `as` alias, the comment at
`:81-86` and the `"is_fixed_width_dtype"` entry in `__all__` (`:595`) go. Old-path importers
retarget to `decoy_engine.execution._mem_estimate_dtypes`:
`src/decoy_engine/execution/out_of_core/_spill_estimate.py:160` (665-line ceiling at
`tests/sentry/test_module_size.py:103`; one line changes, none added),
`src/decoy_engine/execution/_mem_estimate_schema.py:27` (only `is_fixed_width_dtype` moves),
`tests/unit/execution/test_mem_estimate_nullable_metadata.py:17`,
`tests/unit/execution/test_out_of_core_spill_preflight.py:886`.

### D8 part 2, slice E-S2b2: `native/_dispatch.py`, `_sequential.py`, `_planner.py`

`src/decoy_engine/execution/native/_dispatch.py:53` and `:82` re-export `_mask_chunk_native`,
`_resolve_faker_pools` (owner `native/_chunk_masking.py`) and `_resolve_truncate_keep` (owner
`native/_operator_params.py`) "for tests". Delete both imports. Known importers:
`tests/native/test_dispatch_faker.py:601`, `:1006`, `:1047`, `:1084`,
`tests/native/test_native_dispatch.py:558`, `tests/parity/native/test_phase3_c1_gate.py:73`.

`table_topo_order` is owned by `_sequential_order.py`. `_sequential.py:166` uses it and keeps its
import. Four files import it through `_sequential` and retarget:
`src/decoy_engine/execution/_mixed_static.py:307`,
`src/decoy_engine/execution/_pipeline_route_exec.py:309`,
`tests/parity/test_out_of_core_group_b_routing.py:26`,
`tests/unit/execution/test_sequential_helper_kills.py:17`.

`_bucketize_columns`, `_fpe_join_group_columns` and `_table_column_entries` are owned by
`_planner_columns.py`. `_planner.py:73` uses them and keeps its import. One file imports them
through `_planner` and retargets: `tests/unit/execution/test_planner_mutation_kills.py:24`.

### Importer inventory (first step of E-S2b1 and E-S2b2)

The lists above come from text searches and can miss an `alias.name` use or a string passed to
`monkeypatch.setattr`. Before editing, the builder runs, per (module, name) pair,
`git grep -nE "\b<name>\b" -- src tests scripts benchmarks` and keeps every hit that resolves the
name through the old module. The full list goes in the PR body. A hit that patches a name on the
old module with `monkeypatch.setattr` is not retargeted blindly: the builder finds the module that
reads the name at call time and patches that one. If a hit cannot move without changing what a
test proves, the builder stops and reports it.

## 6. Failure modes

- F1: a missed importer. A module-level miss fails at import or at collection. A miss inside a
  function or under `TYPE_CHECKING` does not, so each slice ends with the searches in section 7
  (AT-3), which must print nothing.
- F2: an import cycle from a new import line. Not expected in E-S2a1: the shim already imports
  the `decoy_engine.profile` package, and `execution/pipeline/_subset_stage.py:28` uses the same
  public line at module scope. If AT-4 still shows a cycle at one site, that site alone takes
  `from decoy_engine.profile._readers import LazySource`, and the PR body names it. In E-S2b the owner modules (`_chunked_fk_runtime.py`, `_chunked_fk_vocab.py`,
  `_mem_estimate_dtypes.py`, `_sequential_order.py`, `_planner_columns.py`) are modules the old
  module already imports, so nothing new is loaded. AT-4 imports the package in a fresh process.
- F3: D11 changes the guard set. The fold must keep `guard = passthrough_fk_columns`, then minus
  the carried columns. Writing `set()` or dropping the carry subtraction changes behavior. AT-2
  and mutation M-1 cover it.
- F4: a test is deleted where it should move. Only two tests have no subject left
  (`TestFkKeyValueWrapper` and the predicate test at
  `tests/unit/execution/test_de10_chunked_fk_passthrough.py:364`). Every other test keeps its
  assertions and changes one import line.
- F5: a module-size ceiling is hit. No slice adds a line to a pinned file. The builder records
  `wc -l` for `_pandas_adapter.py`, `_chunked_oracle.py`, `_spill_estimate.py` and `_dispatch.py`
  before and after.

## 7. Acceptance tests and checks

A fail-before test has little meaning for an import move, so the evidence is characterization:
the existing suites with no assertion change, plus the checks below. AT-1 is red on the base in a
tree where `_source.py` is already deleted, which is how the builder writes it first.

- AT-1 (E-S2a1, `tests/unit/execution/test_out_of_core_source.py:33`):
  `test_lazy_source_is_public_export` keeps its name and asserts
  `decoy_engine.execution.out_of_core.LazySource is decoy_engine.profile.LazySource`. The
  `LazySourcePrivate` import at `:20` goes.
- AT-2 (E-S2a2, pin, `tests/unit/execution/test_de10_chunked_fk_passthrough.py:305`):
  `test_chunked_passthrough_parent_null_bearing_big_int_fk_raises_coded_error` is parametrized
  over two adapters: none (as today) and an instance of a `PandasExecutionAdapter` subclass,
  passed through the `adapter` keyword of `run_mask_pipeline_chunked`
  (`src/decoy_engine/execution/_chunked.py:400`). Both expect `FK_KEY_DTYPE_UNSUPPORTED_CODE`.
  Green before and after; it is the oracle for M-1 and is not offered as red evidence.
- AT-3 (every slice, search): `git grep -n` for each old path of the slice prints nothing under
  `src`, `tests`, `scripts` and `benchmarks`. For E-S2a1 the pattern is `out_of_core\._source`;
  for E-S2a2 `_fk_key_compat|_chunked_adapter_gate`; for E-S2b1 and E-S2b2 the patterns come from
  the PR inventory.
- AT-4 (every slice, on the test node): `python -c "import decoy_engine, decoy_engine.execution,
  decoy_engine.execution.out_of_core, decoy_engine.execution.native,
  decoy_engine.execution.chunked"` exits 0 in a fresh
  interpreter, `pytest --collect-only -q tests` reports no collection error, and `ruff check`
  and `mypy` pass with no new `noqa` or `type: ignore`.
- Existing cover that stays green with no assertion change:
  `tests/unit/execution/test_orphan_fk.py` (int and float FK keys match, `:264`), the FK
  companion suite, `tests/parity/` for the out-of-core routes, `tests/sentry/test_module_size.py`.

## 8. Mutations

Only D11 touches logic, so only it gets a mutation (testing rule: mutate core logic, not wiring).

- M-1 (E-S2a2): write `guard_passthrough_fk_columns = set()` in `_chunked_oracle.py`. AT-2 red.

## 9. Enumerations

### Exit paths

No exit path is added or changed. The paths that pass through touched lines:

- The lossy passthrough FK refusal on the chunked route: unchanged code and exit, raised from the
  guard set built at `src/decoy_engine/execution/_chunked_oracle.py:345`.
- The orphan FK policy outcomes in the pandas adapter: unchanged, keys still normalized at
  `src/decoy_engine/execution/_pandas_adapter.py:580` and `:686`.
- A wrong import: fails at import time with `ImportError` or `ModuleNotFoundError` naming the
  module, which is the right failure for a private path.

### Routes

Every route imports at least one touched module. None changes what it computes.

- Full-frame and sequential: `src/decoy_engine/execution/_pandas_adapter.py:54`,
  `src/decoy_engine/execution/_sequential.py:166`.
- Chunked oracle: `src/decoy_engine/execution/_chunked.py:191`,
  `src/decoy_engine/execution/_chunked_oracle.py:33`.
- Native chunked: `src/decoy_engine/execution/native/_dispatch.py:53`.
- Out-of-core: the nine `out_of_core/` importers, for example
  `src/decoy_engine/execution/out_of_core/_runner.py:89`.
- Mixed: `src/decoy_engine/execution/_mixed_static.py:307`,
  `src/decoy_engine/execution/_pipeline_route_exec.py:309`.

### FK shapes

N/A for new handling: no FK logic changes. D10 and D11 sit on the FK path (key normalization at
`_pandas_adapter.py:580` and `:686`, the passthrough guard at `_chunked_oracle.py:345`), so
E-S2a2 runs the FK companion suite and AT-2.

### Fields

N/A: no config field, plan field, manifest field or reason code is added, removed or renamed.

### Output surfaces

N/A: no log line, error text, report or file output changes. The docstrings and comments named
in section 5 change wording only.

## 10. Class table

| # | Class | Status | Closing structure | Proof | Mutation |
|---|---|---|---|---|---|
| 1 | Value-bearing output | N/A: no output, log or error text is added | | | |
| 2 | Cleanup on an exit path | N/A: no file, handle or temp state is touched | | | |
| 3 | State and concurrency | N/A: no shared state; imports only | | | |
| 4 | Route parity and silent fallback | Applies | D11 keeps the guard set equal for every adapter | AT-2, FK companion suite | M-1 |
| 5 | Referential integrity | Applies | D10 calls the one `fk_key_value` directly | `tests/unit/execution/test_orphan_fk.py`, FK companion suite | N/A: the call is a rename, the existing tests are the oracle |
| 6 | Untrusted input | N/A: no input is parsed | | | |
| 7 | TOCTOU / check-then-use | N/A: no path or file check | | | |
| 8 | Weak test | Applies | AT-2 is marked pin; no absence pins are added; deleted tests are named and obsolete | Section 6 F4, review of the test diff | M-1 |
| 9 | Refactor drift | Applies | One owner module per name; the old path is deleted, not kept | AT-3, AT-4, the PR inventory | N/A: a kept re-export fails ruff `F401` once its `noqa` is gone |
| 10 | Frozen contract | Applies | No name in `docs/frozen-surfaces.md` or the root `__all__` moves; D9 removes one deprecated module path with a `Breaking:` line | `tests/unit/test_public_api.py` and `tests/sentry/release/test_public_signatures.py` stay green | N/A: nothing frozen is edited |

## 11. Reuse inventory

- `decoy_engine.profile.LazySource` (`src/decoy_engine/profile/__init__.py:45`): reused; no new
  reader.
- `decoy_engine.execution._fk_keys.fk_key_value`: reused; the wrapper is deleted.
- Owner modules `_chunked_fk_runtime.py`, `_chunked_fk_vocab.py`, `_mem_estimate_dtypes.py`,
  `_sequential_order.py`, `_planner_columns.py`, `native/_chunk_masking.py`,
  `native/_operator_params.py`: importers point at them; nothing is copied.
- New code: none. No new file, so no placement table.

## Frozen contracts

One deprecated path goes: `decoy_engine.quality.dp_budget.OpenDpReleaseSession` (D9), with a
`Breaking:` changelog line; the builder checks it is not listed in `docs/frozen-surfaces.md` and
stops if it is. All other moved names are private (an underscore module or an underscore name).
`decoy_engine.execution.out_of_core.LazySource` stays exported. A private import move needs no
changelog fragment.

## 12. Decisions (taken 2026-12-05, Codex round 1 agrees with both)

1. `execution/_pipeline_routing.py` stays. The parent lists it under D8, but on main it is the
   named call surface for the routing seam: `run_pipeline` reads `_pipeline_routing.<name>` at
   call time so a test can patch one value for every reader
   (`src/decoy_engine/execution/_pipeline_routing.py:21` and `:51`), and the names are in its
   `__all__` (`:58`). Row 24zk closes without it; it is recorded in V2-LOG.
2. D9 is deleted now, in E-S2a2, under the pre-GA hard-delete rule. The "Removal: v0.30" warning
   period is not kept.

## 13. Slices

Each slice branches from engine `origin/main` after the slice before it merges, in its own
worktree with one writer. No slice is over 300 source lines.

| Slice | Items | Source files | Source lines | Test files | Risk | Starts after |
|---|---|---|---|---|---|---|
| E-S2a1 | D7 | 9 `out_of_core/` importers, `scripts/build_floor_probe.py`, delete `out_of_core/_source.py` | about 10 changed, 16 deleted | 14 (13 one-line retargets, AT-1) | R1 | now |
| E-S2a2 | D9, D10, D11 | `_pandas_adapter.py`, `_chunked_oracle.py`, `quality/dp_budget.py`, delete `_fk_key_compat.py` and `_chunked_adapter_gate.py`, new `changelog.d/prop-shims-d9.md` | about 8 changed, 71 deleted | 4 (`test_pandas_adapter_helper_kills.py`, `test_de10_chunked_fk_passthrough.py`, the comment in `tests/sentry/test_module_size.py`, delete `test_dp_budget_deprecated_path.py`) | R1 (D9 removes a deprecated import path; pre-GA) | `train/engine-1205d` merges |
| E-S2b1 | D8: `_chunked_fk.py`, `_mem_estimate.py` | `_chunked_fk.py`, `_chunked.py`, `_chunked_oracle.py`, `_chunked_fk_dtype.py`, `_chunked_fk_dtype_safety.py`, `chunked/_oracle_step.py`, `config/_tables.py`, `_mem_estimate.py`, `_mem_estimate_schema.py`, `out_of_core/_spill_estimate.py` | about 30 changed, 20 deleted | 7 one-line retargets | R1 | E-S2a2 (same `_chunked_oracle.py`) |
| E-S2b2 | D8: `native/_dispatch.py`, `_sequential` and `_planner` importers | `native/_dispatch.py`, `_mixed_static.py`, `_pipeline_route_exec.py` | about 6 changed, 6 deleted | 5 retargets | R1 | E-S2b1; `train/engine-1205d` and engine #978 merged |

Overlap with open work, checked on 2026-12-05 against `gh pr list --state open` in both repos and
the named branches:

- E-S2a1: no overlap. None of its files is changed by `feat/24zj-w7-root-cut`,
  `train/engine-1205d`, `feat/f31-ae1a2` or engine #977, #978, #979. It can start now.
- E-S2a2: `_pandas_adapter.py` is changed by `train/engine-1205d`. Start after that train merges.
- E-S2b1: no overlap on the named branches. It follows E-S2a2 only because both edit
  `_chunked_oracle.py`.
- E-S2b2: `native/_dispatch.py` is changed by `train/engine-1205d` and by engine #978
  (`feat/trs-s1c`). Start after both merge. `_dispatch.py` is at 642 lines with a 651 ceiling;
  the slice only removes lines.
- CLI branches `feat/rs-s1b3-sink-surface` and `fix/f31-ac2-cli-log-filter`: no overlap, this
  plan has no CLI file.

Ratchet effect: no allowlist, baseline, census or sentry grows. The deleted modules have no
baseline row (no file under `tests/sentry/` and no JSON baseline names them). No
`approved_growth` row is needed.

Test scope for every brief:

```text
Tiers:        T0, T1; T3 once on the stack top because tests are deleted
Named tests:  AT-1, AT-2 and the retargeted test files of the slice
Selection:    changed test files plus every test file that imports a changed module
Guards:       tests/sentry/test_module_size.py, tests/unit/test_public_api.py
Triggers:     deleted tests (E-S2a2)
Mutations:    M-1 -> AT-2 (E-S2a2 only)
Full suite:   one run on the stack top merged into main, diffed against the saved main baseline
```

The four slices form one stack. One full suite runs on the stack top; the parts then merge in
order. E-S2a2 also runs the FK companion suite. Builders follow the vault `TEST-RUNBOOK.md`, run
nothing on the devbox and do not run t1.

Commit rules for builders: Conventional Commits subject of at most 72 characters, no body unless
it explains why, final line `cam`. Suggested subjects: `refactor(ooc): import LazySource from
profile readers`, `refactor(execution): drop the FK key and adapter gate shims`,
`refactor(execution): import chunked FK names from their owners`, `refactor(native): drop
test-only re-exports from dispatch`.

## 14. Pre-mortem

- A builder keeps a shim "for tests". Proportionality forbids it, and AT-3 prints the leftover.
- A builder changes the D11 fold to an empty set because the old `else` branch returned one. M-1
  and AT-2 exist for this.
- A lazy import inside a perf test is missed, and the perf test fails weeks later. AT-3 is a
  search, not an import, so it sees lazy imports.
- A train merges between slices and brings back an old-path import. The next slice's AT-4
  collection check fails on it; the fix is one line.
- A builder adds a `find_spec(...) is None` test to "prove" the deletion. The plan lists it as a
  non-goal; review removes it.

## 15. V2-LOG

- A zero-baseline sentry for `# noqa: F401` re-exports in non-`__init__` engine modules. About 27
  lines are left after this plan in 14 modules (for example `native/_draw_site_providers.py`,
  `transforms/code_set.py`, `out_of_core/_runner.py`). It belongs with row RATCHET-BURNDOWN.
- `execution/_pipeline_routing.py` as a patch surface (decision 1).

## 16. Done when

- [ ] `_source.py`, `_fk_key_compat.py`, `_chunked_adapter_gate.py` and the `dp_budget` alias are
  gone.
- [ ] AT-1 and AT-2 are green; M-1 turns AT-2 red.
- [ ] AT-3 prints nothing for every old path; AT-4 passes on the test node.
- [ ] No module-size ceiling moved; no baseline or allowlist file changed.
- [ ] The stack-top full suite shows no new failing id against the main baseline.
- [ ] Roadmap row 24zk: state updated to the merged slices, the stale "manifest half waits on a
  plan amendment" text removed, and the row closed when E-S2b2 merges.
