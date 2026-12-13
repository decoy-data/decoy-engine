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

The A, B and C groups of the first compare (`run.sh`), `tests/native/`, and the `core-companion-present` selection of `native-companion.yml`, each on both stacks. Counts are for the final code head, unless a row says "main source".

| Group | 3.12 stack | 3.10 stack |
|---|---|---|
| C (`faker_output_lock`, `determinism_harness`) | 32 passed | 32 passed |
| B (`scripts/test_flight.py`) | verdict PASS, 68 checks, 0 failed | verdict PASS, 68 checks, 0 failed |
| B2 (`testflight -m testflight`) | 168 passed, 2 skipped | 168 passed, 2 skipped |
| `tests/native/` (not serial, `-n 4`) | 8483 passed, 4 failed, 9 skipped, 8 xfailed | 8479 passed, 9 skipped, 8 xfailed |
| `tests/native/` (serial) | 3 passed | 3 passed |
| A | 33 failed, 3184 passed | 29 failed, 3188 passed |
| `core-companion-present` (21 steps) | 19 steps green; the `tests/native` step has the 4 list view failures; the Mimesis step fails | 20 steps green; the Mimesis step fails |

The two named acceptance files, `tests/native/test_unconfigured_passthrough_types.py` and `tests/native/test_chunked_entry_rev9_shapes.py`, were run first on the unchanged tree: 44 failed and 874 passed on the 3.12 stack, 910 passed on the 3.10 stack. After the fixes below, 4 of the 44 still fail on 3.12 (the list view cases, difference 4) and 40 pass. The 3.10 stack still passes all of them.

## Differences and their class

1. Zoned nanosecond timestamps near the 1677 and 2262 edges (36 of the 44 failures: `ts_ns_Europe/London_edge`, `ts_ns_America/New_York_edge`, in four tests). Class (b). Cause: `source_dates._resolve_zone` asked pyarrow for the tzinfo. pyarrow 24 returns a pytz zone and pyarrow 26 returns a zoneinfo zone. Before a zone's first rule the two disagree on the offset (New York local mean time is -4:56 in pytz and -4:56:02 in zoneinfo, London is -0:01 and -0:01:15). The rule keeps the local time inside the nanosecond span, so a cell two seconds inside the edge was refused on 3.12 as `source_date_unrepresentable`. pandas converts the column on both stacks (it resolves a zone name to pytz itself). Fix: ask pandas for the zone (`pd.DatetimeTZDtype(unit="ns", tz=zone).tz`). A probe of 80 cells at each edge, 7 zones and the units `us` and `ns` showed the model equals the real pandas conversion on both stacks (560 of 560 in each unit and stack); the old model disagreed on 3 cells on 3.12 (Sydney, London). The existing hold-rule unit tests `test_new_york_local_mean_time_at_the_low_edge` and `test_band_values_agree_with_the_real_conversion[Australia/Sydney-ns, Europe/London-ns]` were red on 3.12 before the fix and are green on both stacks after it.
2. A dictionary column with unsigned 64-bit indices (4 of the 44: `dict_uint64_indices`). Class (b). Cause: pyarrow 24 raised `ArrowTypeError` in `to_pandas` and the source read turned that into the coded `source_column_unrepresentable`. pyarrow 26 converts the column, so the refusal disappeared. Fix: `internal/pandas_compat._to_pandas` refuses a column of that type with the same exception type, so the existing classification and the coded error are unchanged. A dictionary nested in a list or struct converted on both stacks, and still does. New tests: `tests/unit/internal/test_arrow_to_frame_dictionary_indices.py` (red on 3.12 before the fix, green on both stacks after).
3. Writer version in Parquet bytes (`tests/unit/generation/stream/test_take_move.py`, 3 cases, 3.12 only). Class (a), not fixed here. The test hashes the whole Parquet file and the footer carries `parquet-cpp-arrow version <pyarrow version>`. The pinned digests were captured under pyarrow 24.0.0. The fix is to read the stamp back as the pinned version before hashing, which edits the test. It is left for the owner (see Open items).
4. List views (4 of the 44: `list_view` and `large_list_view`, with and without nulls). Classes (a) and (b), not fixed. pyarrow 24 cannot write a list view to Parquet, so the test calls the type "outside the predicate". pyarrow 26 writes and reads it, so the test expects a source with a list view column to run, and it does not: the profile calls `nunique` on a column of arrays and raises `bounded source profile failed (TypeError)`. The engine fix is `contracts/column_shape.is_nested_type` taking the list views, plus a Parquet capability check in `execution/_fk_keys._rebuilds_with_source_type`. Both were written and tested. The first one changes a pinned 3.10 result: 8 cases in `tests/unit/profile/arrow_profile/test_bounded_parquet_recovery.py` (`cat_list_view*-resident`) pin that a resident table with a list view column fails the profile, and they go red on 3.10. Those pins are expected values, so the change was reverted. See Open items.
5. Lazy source error text (`tests/fileaccess/test_char_error_text.py::test_r1_lazy_source_to_table_missing_and_malformed`, 3.12 only). Class (a), not fixed. The test pins pyarrow 24's "Error creating dataset..." prefix. pyarrow 26 reports the open failure without it. The strict policy never shows this text.
6. Companion lane goldens (`tests/fileaccess/test_char_route_corpus.py`, `test_policy_routes.py`, 27 cases, and `test_secret_census_dedicated.py::test_a_closure_cell_is_cleared_by_its_enclosing_frame`). Not a 3.12 difference. These fail the same way on the 3.10 stack with the companion (also in `venv-native-leakrow`, 3.10.22). They fail the same on main's source and on this branch. No CI job runs `tests/fileaccess` with the companion, so the `companion` section of `route_corpus_golden.json` is stale on main. It needs its own fix.

## Result for the acceptance tests

| Id | Result |
|---|---|
| AT-PF1 | 40 of 44 now pass on 3.12.16 with the companion, corpus untouched. 4 list view cases fail (difference 4, Open items). |
| AT-PF1b | The Europe/London, America/New_York and +05:30 `ts_ns` edge columns, run through `run_mask_chunked` (native and oracle routes, configured and unconfigured) and the public oracle entry, give identical output hashes on both stacks: 36 of 36 rows equal. The hash covers the int64 ticks of the valid cells, the null positions and the column type. Before the fix these raised on 3.12. |
| AT-PF2 | Both files pass on the 3.10.20 stack (910 passed). |
| AT-PF3 | Groups B and C exit 0 on both stacks and B reports the same 68 checks. Group A does not exit 0 on either stack (differences 3, 5 and 6). |

The Mimesis step (`test_p5b_mimesis_real_runs_native_and_equals_full_frame`, "unexpected skip") fails on both stacks because the ad hoc venvs do not carry the Mimesis extra. It is a venv gap, not a stack difference.

After the last change (the uint64 dictionary guard moved to each conversion site, so the source-read sentry sees every `to_pandas` call where it was), the final head ran `tests/sentry/source_read`, the import boundary and module size sentries, `tests/unit/internal`, `tests/unit/io` hold-rule tests and the two acceptance files: 3071 passed on the 3.10 stack, and on the 3.12 stack 3075 passed with only the 4 list view failures.

## Open items for the owner

- Q2 (list views). Two ways to close difference 4: take list views as nested in the profile and re-record the 8 resident pins in `test_bounded_parquet_recovery.py` (plus the unstorable set in `test_at3_parquet_unstorable_set_is_exact`, which is itself stack dependent), or edit the acceptance test's expectation for stacks where Parquet stores a list view. Both change an expected value, so neither was done.
- Differences 3 and 5 are small test edits (read the Parquet writer stamp back as 24.0.0; pin the stable tail of the pyarrow message). Neither was done because they edit expected values.
- Difference 6 is a stale golden on main, separate from the 3.12 floor.
- `pyarrow 26` on the 3.12 stack printed `terminate called without an active exception` at interpreter exit in a probe script that wrote a list view to Parquet. It did not fail any test.
