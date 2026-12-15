# Python 3.12.16 compare with the native companion (PF-1)

Status: record

Date: 2026-12-13. Branch `test/pf-1-py312-compare`, from engine main `0449bb3dd`. Run on the Dell (WSL2, x86_64).

## Stacks

Both stacks have the native companion built from this checkout (`decoy-engine-native` 0.2.0, ABI 5) and loaded (`native_companion_status` is `present-ok`).

| | 3.12 stack | 3.10 stack |
|---|---|---|
| CPython | 3.12.16 | 3.10.20 |
| numpy | 2.5.5 | 2.2.6 |
| pyarrow | 26.0.1 | 24.0.0 |
| pandas | 2.3.3 | 2.3.3 |
| pytz | 2026.6 | 2026.2 |

The 3.12 stack is the bundle pin set (`runtime-linux-x86_64.lock`). The 3.10 stack is the lock venv of main.

## What was run

The A, B and C groups of the first compare (`run.sh`), `tests/native/`, and the `core-companion-present` selection of `native-companion.yml`, each on both stacks. The group counts below come from earlier runs on the working tree; the final counts are in the section after the acceptance table.

| Group | 3.12 stack | 3.10 stack |
|---|---|---|
| C (`faker_output_lock`, `determinism_harness`) | 32 passed | 32 passed |
| B (`scripts/test_flight.py`) | verdict PASS, 68 checks, 0 failed | verdict PASS, 68 checks, 0 failed |
| B2 (`testflight -m testflight`) | 168 passed, 2 skipped | 168 passed, 2 skipped |
| `tests/native/` (not serial, `-n 4`) | 8483 passed, 4 failed (list views, since fixed), 9 skipped, 8 xfailed | 8479 passed, 9 skipped, 8 xfailed |
| `tests/native/` (serial) | 3 passed | 3 passed |
| A | 33 failed, 3184 passed | 29 failed, 3188 passed |
| `core-companion-present` (21 steps) | 19 steps green; the `tests/native` step had the 4 list view failures (since fixed); the Mimesis step fails | 20 steps green; the Mimesis step fails |

The two named acceptance files, `tests/native/test_unconfigured_passthrough_types.py` and `tests/native/test_chunked_entry_rev9_shapes.py`, were run first on the unchanged tree: 44 failed and 874 passed on the 3.12 stack, 910 passed on the 3.10 stack. After the fixes below they pass on both stacks. The group A and `tests/native` counts above were taken before the list view, `take_move` and error text fixes (differences 3 to 5).

## Differences and their class

1. Zoned nanosecond timestamps near the 1677 and 2262 edges (36 of the 44 failures: `ts_ns_Europe/London_edge`, `ts_ns_America/New_York_edge`, in four tests). Class (b). Cause: `source_dates._resolve_zone` asked pyarrow for the tzinfo. pyarrow 24 returns a pytz zone and pyarrow 26 returns a zoneinfo zone. Before a zone's first rule the two disagree on the offset (New York local mean time is -4:56 in pytz and -4:56:02 in zoneinfo, London is -0:01 and -0:01:15). The rule keeps the local time inside the nanosecond span, so a cell two seconds inside the edge was refused on 3.12 as `source_date_unrepresentable`. pandas converts the column on both stacks (it resolves an IANA name to the same pytz zone on both stacks, and a fixed offset such as `+05:30` to `datetime.timezone`, with the same offset as pytz's fixed offset). Fix: accept a zone string only when pyarrow itself accepts it (`pa.lib.string_to_tzinfo`), then ask pandas for the offset (`pd.DatetimeTZDtype(unit="ns", tz=zone).tz`). A string pyarrow refuses (`+0530`, `-0800`, `tzlocal()`, `dateutil/Nope`) keeps the coded `source_date_unrepresentable` refusal it had on main; pandas alone would read `+0530` as +05:00 and raise `TypeError` for `dateutil/Nope`. A probe of 80 cells at each edge, 7 zones and the units `us` and `ns` showed the model equals the real pandas conversion on both stacks (560 of 560 in each unit and stack); the old model disagreed on 3 cells on 3.12 (Sydney, London). The existing hold-rule unit tests `test_new_york_local_mean_time_at_the_low_edge` and `test_band_values_agree_with_the_real_conversion[Australia/Sydney-ns, Europe/London-ns]` were red on 3.12 before the fix and are green on both stacks after it.
2. A dictionary column with unsigned 64-bit indices (4 of the 44: `dict_uint64_indices`). Class (b), resolved toward the 3.12 result. Cause: pyarrow 24 raised `ArrowTypeError` from its categorical writer in `to_pandas` and the source read turned that into the coded `source_column_unrepresentable`; pyarrow 26 converts the column. Two earlier fixes tried to keep the refusal on both stacks (a guard, then a guard narrowed to the categorical writer). Both mirrored pyarrow's rules for choosing a writer and review found cases they missed (a stored pandas index column, a mapper that claims a different dtype, the widening probe). Fix: `internal/pandas_compat._signed_dictionary_indices` recasts each top-level uint64 dictionary index to int64 (a safe cast, so an index of 2**63 or more is refused as a conversion failure) before every `to_pandas` call, except for a column whose `types_mapper` claim is a `pd.ArrowDtype` for the source type, which keeps its own conversion. For such a column the mapper must return `None` or a `pd.ArrowDtype`: any other claim (a categorical, sparse or other non-Arrow dtype) raises `TypeError` with fixed text, because the recast changes the type the mapper sees. The recast Series keeps the source column name. pandas keeps no Arrow index type in a categorical, so both stacks now convert the column to the same result as a signed-index dictionary. A dictionary nested in a list or struct converted on both stacks and is not touched. Behavior change on the 3.10 stack: this source type was refused and now reads. The refusal was a pyarrow 24 limit, not a safety rule. Tests: `tests/unit/internal/test_arrow_to_frame_dictionary_indices.py` (red on 3.10 and 3.12 at head 3543ab452, green on both stacks after). The corpus pin `dict_uint64_indices` in `tests/native/_rev9_support.py` moved from `ArrowTypeError` to `exact`, recorded on both stacks.
3. Writer version in Parquet bytes (`tests/unit/generation/stream/test_take_move.py`, 3 cases, 3.12 only). Class (a). The test hashes the whole Parquet file and the footer carries `parquet-cpp-arrow version <pyarrow version>`. The pinned digests were taken under pyarrow 24.0.0. The check now reads the stamp back as that version and still hashes every other byte, so the digests are unchanged. A new test flips one byte in the file and the digest changes.
4. List views (4 of the 44: `list_view` and `large_list_view`, with and without nulls). Classes (a) and (b). pyarrow 24 cannot write a list view to Parquet, so the test calls the type outside the predicate. pyarrow 26 writes and reads it, and the profile then raised `bounded source profile failed (TypeError)`: it called `nunique` on a column of arrays. Fix: `contracts/column_shape.is_nested_type` takes list views (through `type_kind`), and the test support module `tests/native/_passthrough_nested_support.py` (its only caller) asks the Parquet writer whether it stores them. The 8 resident pins `cat_list_view*-resident` in `tests/unit/profile/arrow_profile/pins/base_profiles.json` recorded the profile failure, which was the bug. They were re-recorded to the success profile, with the fixed source as the recording tree, on both stacks (the 8 resident entries are equal on both). `PARQUET_UNSTORABLE` lost its 4 list view names and a stack-dependent check (all four or none) replaced them. On 3.12 the 8 file-backed list view cases now run and have 8 new pins; the pins file grows by those 8 entries, which 3.10 never reads.
5. Lazy source error text (`tests/fileaccess/test_char_error_text.py::test_r1_lazy_source_to_table_missing_and_malformed`, 3.12 only). Class (a). The test pinned pyarrow 24's "Error creating dataset..." prefix. It now pins the part that names the file and its size (`endswith`), and the exception class is still checked.
6. Companion lane goldens (`tests/fileaccess/test_char_route_corpus.py`, `test_policy_routes.py`, 27 cases, and `test_secret_census_dedicated.py::test_a_closure_cell_is_cleared_by_its_enclosing_frame`). Not a 3.12 difference. These fail the same way on the 3.10 stack with the companion (also in `venv-native-leakrow`, 3.10.22). They fail the same on main's source and on this branch. No CI job runs `tests/fileaccess` with the companion, so the `companion` section of `route_corpus_golden.json` is stale on main. It needs its own fix.

## Result for the acceptance tests

| Id | Result |
|---|---|
| AT-PF1 | Passes on 3.12.16 with the companion, corpus untouched except the one pin `dict_uint64_indices` (re-pinned from `ArrowTypeError` to `exact` under the corpus's own rule, see difference 2). 44 failures before, 0 after. |
| AT-PF1b | The Europe/London, America/New_York and +05:30 `ts_ns` edge columns, run through `run_mask_chunked` (native and oracle routes, configured and unconfigured) and the public oracle entry, give identical output hashes on both stacks: 36 of 36 rows equal. The hash covers the int64 ticks of the valid cells, the null positions and the column type. Before the fix these raised on 3.12. Earlier evidence: the run is from commit e63d519e6, before the zone resolver check of 3543ab452; `_resolve_zone` still returns the pandas tzinfo for every zone pyarrow accepts, and the hold-rule cells for `Europe/London` and `+05:30` pass on both stacks. |
| AT-PF2 | Both files pass on the 3.10.20 stack (910 passed). |
| AT-PF3 | Groups B and C exit 0 on both stacks and B reports the same 68 checks. Group A still fails on both stacks, only in difference 6 and, on 3.12, in differences 7 to 9 below. |

The Mimesis step (`test_p5b_mimesis_real_runs_native_and_equals_full_frame`, "unexpected skip") fails on both stacks because the ad hoc venvs do not carry the Mimesis extra. It is a venv gap, not a stack difference.

Final run of the touched test directories (`tests/native` acceptance files, `tests/unit/contracts`, `internal`, `io`, `profile`, `take_move`, `test_char_error_text`, the source-read, import boundary and module size sentries, `tests/unit/test_pandas_compat.py`), from a working-tree snapshot (G2-fin):

| Stack | Result |
|---|---|
| 3.10 | 5495 passed, 2 skipped |
| 3.12 | 5497 passed, 4 skipped, 12 failed (only differences 7 to 9: 1 + 10 + 1) |

AT-PF1b output hashes (the same on 3.10.20 and 3.12.16; file sha256 `9be5abd5a10a8969...caad032` for both `pf1b-310.txt` and `pf1b-312.txt`). Each row is `case|position|hashes|column type` as `pf1b.py` prints it (`pos0` and `pos2` are the two stream positions of the edge chunk; the three hashes are the harness's per-column output hashes):

| Case | Hashes |
|---|---|
| `ts_ns_Europe/London_edge`, pos0 | `f76a154baad20dd2`, `60e576ce27bad96b`, `60e576ce27bad96b` |
| `ts_ns_Europe/London_edge`, pos2 | `60e576ce27bad96b`, `60e576ce27bad96b`, `f76a154baad20dd2` |
| `ts_ns_America/New_York_edge`, pos0 | `427d2ae25236226f`, `ce8b65477b257a5d`, `ce8b65477b257a5d` |
| `ts_ns_America/New_York_edge`, pos2 | `ce8b65477b257a5d`, `ce8b65477b257a5d`, `427d2ae25236226f` |
| `ts_ns_+05:30_edge`, pos0 | `c3e857f81aa020f8`, `f36cf5c18fdfa7f8`, `f36cf5c18fdfa7f8` |
| `ts_ns_+05:30_edge`, pos2 | `f36cf5c18fdfa7f8`, `f36cf5c18fdfa7f8`, `c3e857f81aa020f8` |

Each case gives the same three hashes on all 6 route rows (native, oracle, public; configured and unconfigured).

After the review rounds (zone strings checked against pyarrow first; uint64 dictionary indices recast to int64 on both stacks; list view helper moved into the test support), the same test selection (acceptance files, every `tests/native` file that uses `_rev9_support`, `tests/physical/test_unified_slice_frame_columns.py`, `tests/unit/contracts`, `internal`, `io`, `take_move`, `test_char_error_text`, and the source-read, import boundary and module size sentries) gave 4346 passed on the 3.10 stack and 4354 passed on the 3.12 stack (the 8 extra are the file-backed list view cases). mypy was clean on the touched modules. The zone cases `+0530`, `-0800`, `dateutil/Nope` and `tzlocal()` were red on both stacks before the zone fix.

## Other 3.12 differences found in `tests/unit/profile` (not fixed)

These are outside groups A, B, C, `tests/native` and `core-companion-present`. They were found by running `tests/unit/profile` on both stacks. 3.10 is clean.

7. `test_at3_parquet_unstorable_set_is_exact` (3.12): `cat_fixed_size_list_null` and `cat_fixed_shape_tensor_null` are now storable, and `shape_timestamp_s_min` is now refused. Class (a), the same kind of pin as the list views. Fix (PF-1b): the three behaviours are grouped as stack-dependent cases (list views, fixed-size nulls, the second-resolution minimum). Each group must be all refused or all storable, as the writer of the stack says, and the exact set holds for the rest. No version check.
8. `test_bounded_profile_base_boundary.py` (10 cases: `at8`, `at3b`, `at3c`): "no pinned base profile for case". The case key hashed the table's IPC bytes, and the pandas footer of these tables carries `creator` (library and version of the writer: pyarrow 24 or 26), which differs on the 3.12 stack. Class (a): the key named the stack, not the case. Fix (PF-1b): the key now drops the `creator` entry before hashing. The 21 pins whose table carries the footer moved to their new keys with their values unchanged (898 entries before and after); no entry was added.
9. `test_duplicate_header_readers.py::test_r7_lazy_source_keeps_the_duplicate_and_cannot_materialize` (3.12): the test expects the `duplicate field names` text and got pyarrow's `Multiple matches for FieldRef.Name(a)`. Class (b): on 3.10 the refusal text came from pyarrow by chance. Fix (PF-1b, engine): `LazySource.to_table` reads with `pq.read_table` first and, after a failed or projected read, checks the footer schema for a repeated field name (every top-level field, whichever columns are requested), and then raises `pyarrow.ArrowInvalid` with a fixed text that carries no field name. Both stacks now give the same refusal.

## Open items

- Differences 7 to 9 are fixed in PF-1b (branch `test/pf-1b-py312-diffs`).
- Difference 6 is a stale golden on main, separate from the 3.12 floor: 27 route-corpus golden cases (`tests/fileaccess/test_char_route_corpus.py::test_route_corpus_job_matches_golden` and the two policy variants in `test_policy_routes.py`, 9 cases each) and `tests/fileaccess/test_secret_census_dedicated.py::test_a_closure_cell_is_cleared_by_its_enclosing_frame`.
- `pyarrow 26` on the 3.12 stack printed `terminate called without an active exception` at interpreter exit in a probe script that wrote a list view to Parquet. It did not fail any test.
